"""Deterministic Payment Allocation, Reconciliation Engine, and Natural-Language Q&A."""

from __future__ import annotations

import itertools
import re
import uuid
from datetime import datetime, timezone
from typing import Optional

import numpy as np
from rapidfuzz import fuzz
from sklearn.metrics.pairwise import cosine_similarity
from sqlalchemy.orm import Session

from app.db.database import get_session
from app.db.models import (
    DeliveryRecord,
    Invoice,
    PaymentAllocation,
    PaymentAuditLog,
    PaymentEvidence,
    PaymentTransaction,
    PurchaseOrder,
    ShopProfile,
    Vendor,
)
from app.payments.bank_statement import parse_bank_statement
from app.payments.extractor import extract_payment_claim_from_text, extract_payment_from_receipt
from app.payments.normalizer import (
    SUCCESS_STATUSES,
    compute_txn_dedupe_hash,
    mask_sensitive_account,
    normalize_amount,
    normalize_datetime,
    normalize_method,
    normalize_status,
)
from app.sie.matcher import match_party
from app.sie.sie_client import sie_client


def _log_audit(db: Session, entity_type: str, entity_id: str, action: str, details: dict, actor: str = "system") -> None:
    db.add(
        PaymentAuditLog(
            entity_type=entity_type,
            entity_id=entity_id,
            actor=actor,
            action=action,
            details=details,
        )
    )


def _match_vendor_with_sie(db: Session, raw_name: Optional[str]) -> tuple[Optional[Vendor], float]:
    """Match messy counterparty/beneficiary names using RapidFuzz + optional Superlinked SIE encode/score."""
    if not raw_name or not raw_name.strip():
        return None, 0.0
    pm = match_party(db, raw_name, role_hint="supplier")
    if pm and pm.role == "supplier":
        v = db.query(Vendor).filter(Vendor.id == pm.party_id).first()
        if v:
            return v, pm.confidence

    vendors = db.query(Vendor).all()
    if not vendors:
        return None, 0.0

    q = raw_name.strip().lower()
    names = [v.name for v in vendors]
    sie_vecs = sie_client.encode(names + [raw_name])
    rerank = sie_client.score(raw_name, [(v.id, v.name) for v in vendors])

    best_v: Optional[Vendor] = None
    best_score = 0.0
    for idx, v in enumerate(vendors):
        f_score = max(
            fuzz.WRatio(q, v.name.lower()) / 100.0,
            fuzz.token_set_ratio(q, v.name.lower()) / 100.0,
        )
        score = f_score
        if sie_vecs is not None:
            cos = float(cosine_similarity(sie_vecs[-1:], sie_vecs[idx : idx + 1])[0][0])
            score = 0.55 * f_score + 0.45 * cos
        if rerank and v.id in rerank:
            rr = float(rerank[v.id])
            rr_norm = rr if 0.0 <= rr <= 1.0 else float(1.0 / (1.0 + np.exp(-rr)))
            score = 0.65 * score + 0.35 * rr_norm
        score = round(min(0.99, max(0.0, score)), 3)
        if score > best_score:
            best_score = score
            best_v = v

    return (best_v, best_score) if best_v and best_score >= 0.52 else (None, best_score)


def _payment_is_countable(p: PaymentTransaction) -> bool:
    """Only verified, non-duplicate, successful/completed payments count toward paid invoice totals."""
    return (
        bool(p.evidence_verified)
        and not bool(p.is_duplicate)
        and (p.status or "").lower() in SUCCESS_STATUSES
    )


def _invoice_confirmed_paid(db: Session, invoice_number: str) -> float:
    allocs = (
        db.query(PaymentAllocation)
        .filter(
            PaymentAllocation.invoice_number == invoice_number,
            PaymentAllocation.status == "confirmed",
        )
        .all()
    )
    total = 0.0
    for a in allocs:
        p = db.query(PaymentTransaction).filter(PaymentTransaction.payment_id == a.payment_id).first()
        if p and _payment_is_countable(p):
            total += float(a.allocated_amount_inr)
    return round(total, 2)


def _payment_confirmed_allocated(db: Session, payment_id: str) -> float:
    allocs = (
        db.query(PaymentAllocation)
        .filter(
            PaymentAllocation.payment_id == payment_id,
            PaymentAllocation.status == "confirmed",
        )
        .all()
    )
    return round(sum(float(a.allocated_amount_inr) for a in allocs), 2)


def _check_duplicate_payment(
    db: Session,
    utr_reference: str,
    amount_inr: float,
    paid_at: datetime,
    vendor_id: Optional[str],
    invoice_hints: list[str],
) -> tuple[bool, Optional[str]]:
    """Detect duplicate payment by UTR or matching amount+date+vendor/invoice."""
    clean_utr = (utr_reference or "").strip().upper()
    if clean_utr and not clean_utr.startswith("MANUAL-") and not clean_utr.startswith("CHAT-"):
        existing_utr = (
            db.query(PaymentTransaction)
            .filter(
                PaymentTransaction.utr_reference == clean_utr,
                PaymentTransaction.status.notin_(["failed", "reversed"]),
            )
            .first()
        )
        if existing_utr:
            return True, f"Duplicate UTR {clean_utr} already recorded in {existing_utr.payment_id}."

    dedupe_h = compute_txn_dedupe_hash(clean_utr, amount_inr, paid_at.isoformat(), vendor_id)
    # Also check same invoice + same amount already successfully paid
    if invoice_hints:
        for inv_num in invoice_hints:
            inv = db.query(Invoice).filter(Invoice.invoice_number == inv_num).first()
            if inv:
                paid_so_far = _invoice_confirmed_paid(db, inv_num)
                if paid_so_far >= inv.total_amount_inr - 0.01 and abs(amount_inr - inv.total_amount_inr) <= 0.01:
                    return True, f"Invoice {inv_num} already settled for INR {paid_so_far:.2f}; new payment INR {amount_inr:.2f} appears duplicated."

    same_hash = (
        db.query(PaymentTransaction)
        .filter(
            PaymentTransaction.dedupe_hash == dedupe_h,
            PaymentTransaction.status.in_(list(SUCCESS_STATUSES)),
        )
        .first()
    )
    if same_hash:
        return True, f"Matches existing transaction {same_hash.payment_id} (INR {amount_inr:.2f})."
    return False, None


def _auto_allocate_payment(
    db: Session,
    payment: PaymentTransaction,
    invoice_hints: list[str],
    vendor_confidence: float,
) -> list[PaymentAllocation]:
    """Deterministically allocate payment to invoice(s) or flag uncertain matches for human confirmation."""
    created: list[PaymentAllocation] = []

    if payment.is_duplicate:
        _log_audit(db, "payment", payment.payment_id, "skipped_auto_allocation_duplicate", {"utr": payment.utr_reference})
        return created

    if (payment.status or "").lower() in ("failed", "reversed"):
        _log_audit(db, "payment", payment.payment_id, f"skipped_auto_allocation_{payment.status}", {"status": payment.status})
        return created

    if not payment.evidence_verified:
        # Never auto-confirm unverified conversational claims
        for inv_num in invoice_hints:
            inv = db.query(Invoice).filter(Invoice.invoice_number == inv_num).first()
            if inv:
                alloc = PaymentAllocation(
                    payment_id=payment.payment_id,
                    invoice_number=inv_num,
                    allocated_amount_inr=payment.amount_inr,
                    match_confidence=0.45,
                    match_method="unverified_chat_claim",
                    status="uncertain_pending_confirmation",
                    notes="Conversational claim without bank/receipt evidence.",
                )
                db.add(alloc)
                created.append(alloc)
        return created

    # 1. Explicit invoice hints present
    valid_invoices: list[Invoice] = []
    invalid_hints: list[str] = []
    for h in invoice_hints:
        inv = db.query(Invoice).filter(Invoice.invoice_number == h.upper()).first()
        if inv:
            valid_invoices.append(inv)
        else:
            invalid_hints.append(h)

    if invalid_hints and not valid_invoices:
        payment.notes = ((payment.notes or "") + f" | Unknown invoice ref(s): {', '.join(invalid_hints)}").strip(" |")
        _log_audit(db, "payment", payment.payment_id, "wrong_invoice_reference", {"invalid_hints": invalid_hints})
        return created

    if valid_invoices:
        # Check beneficiary mismatch across referenced invoices
        wrong_beneficiary = any(
            payment.vendor_id and inv.vendor_id != payment.vendor_id for inv in valid_invoices
        )
        remaining_pay = float(payment.amount_inr)

        if len(valid_invoices) == 1:
            inv = valid_invoices[0]
            status = "uncertain_pending_confirmation" if wrong_beneficiary else "confirmed"
            method = "wrong_beneficiary_alert" if wrong_beneficiary else "explicit_invoice_ref"
            note = (
                f"Beneficiary mismatch: payee matched vendor {payment.vendor_id} != invoice vendor {inv.vendor_id}"
                if wrong_beneficiary
                else "Matched by explicit invoice reference."
            )
            alloc = PaymentAllocation(
                payment_id=payment.payment_id,
                invoice_number=inv.invoice_number,
                allocated_amount_inr=round(remaining_pay, 2),
                match_confidence=0.40 if wrong_beneficiary else 0.98,
                match_method=method,
                status=status,
                confirmed_by="auto_matcher" if status == "confirmed" else None,
                notes=note,
            )
            db.add(alloc)
            created.append(alloc)
            if not payment.invoice_number and not wrong_beneficiary:
                payment.invoice_number = inv.invoice_number
                if not payment.vendor_id:
                    payment.vendor_id = inv.vendor_id
            return created

        # Multiple invoices referenced in one payment (1 -> many)
        for idx, inv in enumerate(valid_invoices):
            if remaining_pay <= 0.01:
                break
            inv_paid = _invoice_confirmed_paid(db, inv.invoice_number)
            inv_out = max(0.0, round(inv.total_amount_inr - inv_paid, 2))
            slice_amt = remaining_pay if idx == len(valid_invoices) - 1 else min(remaining_pay, inv_out or inv.total_amount_inr)
            slice_amt = round(slice_amt, 2)
            if slice_amt <= 0:
                continue
            status = "uncertain_pending_confirmation" if wrong_beneficiary else "confirmed"
            alloc = PaymentAllocation(
                payment_id=payment.payment_id,
                invoice_number=inv.invoice_number,
                allocated_amount_inr=slice_amt,
                match_confidence=0.45 if wrong_beneficiary else 0.95,
                match_method="wrong_beneficiary_alert" if wrong_beneficiary else "multi_invoice_explicit",
                status=status,
                confirmed_by="auto_matcher" if status == "confirmed" else None,
                notes="Multi-invoice payment split.",
            )
            db.add(alloc)
            created.append(alloc)
            remaining_pay = round(remaining_pay - slice_amt, 2)
        return created

    # 2. Missing invoice reference -> match by vendor + open invoice amount / subset sum
    if not payment.vendor_id:
        _log_audit(db, "payment", payment.payment_id, "unmatched_no_vendor_or_invoice", {"amount": payment.amount_inr})
        return created

    vendor_invoices = (
        db.query(Invoice)
        .filter(Invoice.vendor_id == payment.vendor_id)
        .order_by(Invoice.created_at.asc())
        .all()
    )
    open_invoices: list[tuple[Invoice, float]] = []
    for inv in vendor_invoices:
        out = round(inv.total_amount_inr - _invoice_confirmed_paid(db, inv.invoice_number), 2)
        if out > 0.01:
            open_invoices.append((inv, out))

    if not open_invoices:
        _log_audit(db, "payment", payment.payment_id, "no_open_invoices_for_vendor", {"vendor_id": payment.vendor_id})
        return created

    # 2a. Exact single open invoice amount match
    exact_matches = [(inv, out) for inv, out in open_invoices if abs(out - payment.amount_inr) <= 0.01]
    if len(exact_matches) == 1:
        inv, out = exact_matches[0]
        confident = vendor_confidence >= 0.72
        alloc = PaymentAllocation(
            payment_id=payment.payment_id,
            invoice_number=inv.invoice_number,
            allocated_amount_inr=round(payment.amount_inr, 2),
            match_confidence=round(min(0.92, vendor_confidence), 3),
            match_method="vendor_exact_amount",
            status="confirmed" if confident else "uncertain_pending_confirmation",
            confirmed_by="auto_matcher" if confident else None,
            notes="Matched by vendor + exact outstanding amount (invoice ref missing).",
        )
        db.add(alloc)
        created.append(alloc)
        if confident:
            payment.invoice_number = inv.invoice_number
        return created

    # 2b. Subset sum match across 2..4 open invoices (1 payment covering multiple invoices without ref)
    for k in range(2, min(5, len(open_invoices) + 1)):
        for combo in itertools.combinations(open_invoices, k):
            if abs(sum(out for _, out in combo) - payment.amount_inr) <= 0.01:
                for inv, out in combo:
                    alloc = PaymentAllocation(
                        payment_id=payment.payment_id,
                        invoice_number=inv.invoice_number,
                        allocated_amount_inr=round(out, 2),
                        match_confidence=round(min(0.70, vendor_confidence), 3),
                        match_method="multi_invoice_amount_sum",
                        status="uncertain_pending_confirmation",
                        notes="Suggested multi-invoice split by total amount; confirm allocation.",
                    )
                    db.add(alloc)
                    created.append(alloc)
                return created

    # 2c. Single open invoice partial/overpayment candidate -> flag uncertain for user confirmation
    if len(open_invoices) == 1:
        inv, out = open_invoices[0]
        alloc = PaymentAllocation(
            payment_id=payment.payment_id,
            invoice_number=inv.invoice_number,
            allocated_amount_inr=round(payment.amount_inr, 2),
            match_confidence=round(min(0.68, vendor_confidence), 3),
            match_method="vendor_single_open_invoice",
            status="uncertain_pending_confirmation",
            notes=f"No invoice reference; suggested against single open invoice {inv.invoice_number} (outstanding INR {out:.2f}).",
        )
        db.add(alloc)
        created.append(alloc)
        return created

    # Multiple open invoices with ambiguous partial amount -> leave uncertain / unmatched
    _log_audit(
        db,
        "payment",
        payment.payment_id,
        "ambiguous_open_invoices",
        {"vendor_id": payment.vendor_id, "open_count": len(open_invoices)},
    )
    return created


def ingest_payment_receipt(
    file_path: str,
    source_format: Optional[str] = None,
    vendor_id_hint: Optional[str] = None,
    invoice_number_hint: Optional[str] = None,
) -> dict:
    """Ingest an uploaded UPI/bank receipt image or PDF, extract fields, deduplicate, and allocate."""
    extracted = extract_payment_from_receipt(file_path, source_format=source_format)
    f = extracted["fields"]
    file_hash = extracted.get("file_hash")

    with get_session() as db:
        if file_hash:
            dup_ev = db.query(PaymentEvidence).filter(PaymentEvidence.file_hash == file_hash).first()
            if dup_ev:
                return {
                    "status": "duplicate_upload",
                    "message": "This exact receipt document was already uploaded.",
                    "evidence_id": dup_ev.id,
                    "extracted": f,
                }

        ev = PaymentEvidence(
            file_path=file_path,
            file_hash=file_hash,
            source_format=extracted["source_format"],
            extracted_text=extracted["extracted_text"],
            extracted_fields=f,
            missing_fields=f.get("missing_fields") or [],
            readability_score=float(extracted.get("readability_score", 1.0)),
        )
        db.add(ev)
        db.flush()

        amount = normalize_amount(f.get("amount_inr"))
        if amount is None or amount <= 0:
            _log_audit(db, "payment", f"EV-{ev.id}", "receipt_missing_amount", f)
            return {
                "status": "needs_clarification",
                "message": "Could not extract a valid payment amount from the receipt.",
                "evidence_id": ev.id,
                "missing_fields": f.get("missing_fields") or ["amount_inr"],
                "extracted": f,
            }

        shop = db.query(ShopProfile).first()
        shop_id = shop.id if shop else "SHOP-SRI"

        matched_vendor, v_conf = _match_vendor_with_sie(db, f.get("payee_name"))
        resolved_vendor_id = matched_vendor.id if matched_vendor else vendor_id_hint
        if matched_vendor and v_conf < 0.72:
            v_conf = v_conf
        elif matched_vendor:
            v_conf = max(v_conf, 0.85)
        elif vendor_id_hint:
            v_conf = 0.80

        inv_hints = list(f.get("invoice_hints") or [])
        if invoice_number_hint and invoice_number_hint.upper() not in inv_hints:
            inv_hints.insert(0, invoice_number_hint.upper())

        paid_dt = normalize_datetime(f.get("transaction_datetime"))
        utr = (f.get("utr_reference") or f"RCPT-{uuid.uuid4().hex[:8].upper()}").upper()
        is_dup, dup_reason = _check_duplicate_payment(db, utr, amount, paid_dt, resolved_vendor_id, inv_hints)

        pay_id = f"PAY-{uuid.uuid4().hex[:6].upper()}"
        dedupe_h = compute_txn_dedupe_hash(utr, amount, paid_dt.isoformat(), resolved_vendor_id)
        txn = PaymentTransaction(
            payment_id=pay_id,
            invoice_number=inv_hints[0] if len(inv_hints) == 1 and db.query(Invoice).filter(Invoice.invoice_number == inv_hints[0]).first() else None,
            shop_id=shop_id,
            vendor_id=resolved_vendor_id,
            evidence_id=ev.id,
            amount_inr=amount,
            currency="INR",
            method=f.get("method") or "UPI",
            utr_reference=utr,
            payment_ref=f.get("payment_ref"),
            payer_name=f.get("payer_name") or (shop.shop_name if shop else None),
            payee_name=f.get("payee_name"),
            beneficiary_account_masked=mask_sensitive_account(f.get("beneficiary_account")),
            provider_bank=f.get("provider_bank"),
            source_type="receipt_upload",
            evidence_verified=True,
            status="duplicate" if is_dup else normalize_status(f.get("status")),
            is_duplicate=is_dup,
            dedupe_hash=dedupe_h,
            notes=dup_reason,
            raw_metadata=f,
            paid_at=paid_dt,
        )
        db.add(txn)
        db.flush()

        allocs = _auto_allocate_payment(db, txn, inv_hints, v_conf)
        _log_audit(
            db,
            "payment",
            pay_id,
            "ingested_receipt",
            {"amount": amount, "utr": utr, "status": txn.status, "is_duplicate": is_dup, "allocations": len(allocs)},
        )
        reconcile_all_invoices(db)

    return {
        "status": "ingested",
        "payment": serialize_payment(pay_id),
        "extracted": f,
    }


def ingest_bank_statement(file_path: str) -> dict:
    """Ingest a CSV/XLSX bank statement, reject duplicate files/rows, and reconcile debits against invoices."""
    parsed = parse_bank_statement(file_path)
    file_hash = parsed["file_hash"]

    with get_session() as db:
        existing_ev = db.query(PaymentEvidence).filter(PaymentEvidence.file_hash == file_hash).first()
        if existing_ev:
            _log_audit(db, "statement", f"EV-{existing_ev.id}", "duplicate_statement_blocked", {"file_hash": file_hash})
            return {
                "status": "duplicate_statement",
                "message": "This bank statement file was already uploaded and processed.",
                "evidence_id": existing_ev.id,
                "imported_count": 0,
                "skipped_duplicate_rows": parsed["row_count"],
            }

        ev = PaymentEvidence(
            file_path=str(file_path),
            file_hash=file_hash,
            source_format=parsed["source_format"],
            extracted_text=f"Bank statement ({parsed['source_format'].upper()}) with {parsed['row_count']} rows.",
            extracted_fields={"row_count": parsed["row_count"]},
            readability_score=1.0,
        )
        db.add(ev)
        db.flush()

        shop = db.query(ShopProfile).first()
        shop_id = shop.id if shop else "SHOP-SRI"

        imported_ids: list[str] = []
        skipped_rows = 0

        for row in parsed["rows"]:
            amt = float(row.get("debit_amount") or 0.0)
            if amt <= 0:
                # Reversal/credit rows can mark original transaction or be ignored if non-vendor debit
                if float(row.get("credit_amount") or 0.0) > 0 and row.get("status") == "reversed":
                    amt = float(row["credit_amount"])
                else:
                    continue

            paid_dt = normalize_datetime(row.get("transaction_date"))
            utr = (row.get("utr_reference") or f"STMT-{uuid.uuid4().hex[:8].upper()}").upper()
            matched_vendor, v_conf = _match_vendor_with_sie(db, row.get("counterparty_name") or row.get("description"))
            vendor_id = matched_vendor.id if matched_vendor else None

            dedupe_h = compute_txn_dedupe_hash(utr, amt, paid_dt.isoformat(), vendor_id)
            if db.query(PaymentTransaction).filter(PaymentTransaction.dedupe_hash == dedupe_h).first():
                skipped_rows += 1
                continue

            is_dup, dup_reason = _check_duplicate_payment(db, utr, amt, paid_dt, vendor_id, row.get("invoice_hints") or [])
            pay_id = f"PAY-{uuid.uuid4().hex[:6].upper()}"
            txn = PaymentTransaction(
                payment_id=pay_id,
                shop_id=shop_id,
                vendor_id=vendor_id,
                evidence_id=ev.id,
                amount_inr=amt,
                currency="INR",
                method=row.get("method") or "BANK_TRANSFER",
                utr_reference=utr,
                payer_name=shop.shop_name if shop else "Shopkeeper",
                payee_name=row.get("counterparty_name"),
                source_type="bank_statement",
                evidence_verified=True,
                status="duplicate" if is_dup else row.get("status", "successful"),
                is_duplicate=is_dup,
                dedupe_hash=dedupe_h,
                notes=dup_reason or row.get("description"),
                raw_metadata=row,
                paid_at=paid_dt,
            )
            db.add(txn)
            db.flush()
            _auto_allocate_payment(db, txn, row.get("invoice_hints") or [], v_conf)
            imported_ids.append(pay_id)

        _log_audit(
            db,
            "statement",
            f"EV-{ev.id}",
            "imported_bank_statement",
            {"imported": len(imported_ids), "skipped_duplicate_rows": skipped_rows},
        )
        reconcile_all_invoices(db)

    return {
        "status": "imported",
        "evidence_id": ev.id,
        "imported_count": len(imported_ids),
        "skipped_duplicate_rows": skipped_rows,
        "payments": [serialize_payment(pid) for pid in imported_ids],
    }


def record_manual_payment(
    vendor_id: str,
    amount_inr: float,
    payment_date: Optional[str] = None,
    method: str = "UPI",
    utr_reference: Optional[str] = None,
    invoice_number: Optional[str] = None,
    notes: str = "",
    evidence_verified: bool = True,
    source_type: str = "manual_entry",
    actor: str = "shopkeeper",
) -> dict:
    """Record a manual payment entry (or unverified WhatsApp/voice payment claim)."""
    amt = normalize_amount(amount_inr)
    if amt is None or amt <= 0:
        raise ValueError("amount_inr must be a positive number")

    with get_session() as db:
        shop = db.query(ShopProfile).first()
        shop_id = shop.id if shop else "SHOP-SRI"
        vendor = db.query(Vendor).filter(Vendor.id == vendor_id).first() if vendor_id else None
        paid_dt = normalize_datetime(payment_date)
        utr = (utr_reference or f"{'CHAT' if source_type == 'whatsapp_claim' else 'MANUAL'}-{uuid.uuid4().hex[:6].upper()}").upper()
        inv_hints = [invoice_number.upper()] if invoice_number else []

        is_dup, dup_reason = (
            _check_duplicate_payment(db, utr, amt, paid_dt, vendor_id, inv_hints)
            if evidence_verified
            else (False, None)
        )
        status = "pending" if not evidence_verified else ("duplicate" if is_dup else "successful")
        pay_id = f"PAY-{uuid.uuid4().hex[:6].upper()}"
        ev = PaymentEvidence(
            source_format="chat" if source_type == "whatsapp_claim" else "manual",
            extracted_text=notes or f"{source_type}: INR {amt:.2f} to {vendor.name if vendor else vendor_id}",
            extracted_fields={
                "vendor_id": vendor_id,
                "amount_inr": amt,
                "utr_reference": utr,
                "invoice_number": invoice_number,
                "evidence_verified": evidence_verified,
            },
            missing_fields=["receipt_or_utr"] if not evidence_verified else [],
        )
        db.add(ev)
        db.flush()

        txn = PaymentTransaction(
            payment_id=pay_id,
            invoice_number=invoice_number.upper() if invoice_number and evidence_verified else None,
            shop_id=shop_id,
            vendor_id=vendor_id or None,
            evidence_id=ev.id,
            amount_inr=amt,
            currency="INR",
            method=normalize_method(method),
            utr_reference=utr,
            payer_name=shop.shop_name if shop else "Shopkeeper",
            payee_name=vendor.name if vendor else None,
            source_type=source_type,
            evidence_verified=evidence_verified,
            status=status,
            is_duplicate=is_dup,
            dedupe_hash=compute_txn_dedupe_hash(utr, amt, paid_dt.isoformat(), vendor_id),
            notes=dup_reason or notes,
            paid_at=paid_dt,
        )
        db.add(txn)
        db.flush()

        _auto_allocate_payment(db, txn, inv_hints, 0.95 if vendor else 0.5)
        _log_audit(
            db,
            "payment",
            pay_id,
            f"recorded_{source_type}",
            {"amount_inr": amt, "evidence_verified": evidence_verified, "invoice_number": invoice_number},
            actor=actor,
        )
        reconcile_all_invoices(db)

    return serialize_payment(pay_id)


def allocate_payment_explicit(
    payment_id: str,
    allocations: list[dict],
    replace_existing: bool = False,
    actor: str = "shopkeeper",
) -> dict:
    """
    Explicitly allocate one payment across one or more invoices (1->1 or 1->many),
    or correct an existing allocation while preventing double/over-allocation.
    """
    with get_session() as db:
        payment = db.query(PaymentTransaction).filter(PaymentTransaction.payment_id == payment_id).first()
        if not payment:
            raise ValueError(f"Payment {payment_id} not found")
        if not payment.evidence_verified:
            raise ValueError("Cannot confirm allocation for unverified conversational claim without receipt/bank evidence.")
        if (payment.status or "").lower() in ("failed", "reversed"):
            raise ValueError(f"Cannot allocate {payment.status} payment {payment_id}.")

        if replace_existing:
            old = db.query(PaymentAllocation).filter(PaymentAllocation.payment_id == payment_id).all()
            for a in old:
                a.status = "rejected"
                a.notes = ((a.notes or "") + f" | Reassigned by {actor}").strip(" |")

        already_allocated = _payment_confirmed_allocated(db, payment_id)
        requested_total = round(sum(float(item["amount_inr"]) for item in allocations), 2)
        if already_allocated + requested_total > float(payment.amount_inr) + 0.01:
            raise ValueError(
                f"Over-allocation blocked: payment {payment_id} is INR {payment.amount_inr:.2f}, "
                f"already allocated INR {already_allocated:.2f}, requested INR {requested_total:.2f}."
            )

        for item in allocations:
            inv_num = str(item["invoice_number"]).strip().upper()
            amt = round(float(item["amount_inr"]), 2)
            if amt <= 0:
                raise ValueError("Allocated amount must be positive")
            inv = db.query(Invoice).filter(Invoice.invoice_number == inv_num).first()
            if not inv:
                raise ValueError(f"Invoice {inv_num} not found")
            db.add(
                PaymentAllocation(
                    payment_id=payment_id,
                    invoice_number=inv_num,
                    allocated_amount_inr=amt,
                    match_confidence=1.0,
                    match_method="manual_allocation" if not replace_existing else "manual_correction",
                    status="confirmed",
                    confirmed_by=actor,
                    notes=item.get("notes") or "Explicitly allocated by user.",
                )
            )

        if len(allocations) == 1:
            payment.invoice_number = str(allocations[0]["invoice_number"]).upper()
        _log_audit(
            db,
            "allocation",
            payment_id,
            "manual_correction" if replace_existing else "explicit_allocation",
            {"allocations": allocations},
            actor=actor,
        )
        reconcile_all_invoices(db)

    return serialize_payment(payment_id)


def confirm_allocation(
    allocation_id: int,
    decision: str,
    actor: str = "shopkeeper",
    new_invoice_number: Optional[str] = None,
    new_amount_inr: Optional[float] = None,
) -> dict:
    """Confirm, reject, or reassign an uncertain payment allocation."""
    dec = decision.lower().strip()
    if dec not in ("approve", "reject", "reassign"):
        raise ValueError("decision must be 'approve', 'reject', or 'reassign'")

    with get_session() as db:
        alloc = db.query(PaymentAllocation).filter(PaymentAllocation.id == allocation_id).first()
        if not alloc:
            raise ValueError(f"Allocation {allocation_id} not found")
        payment = db.query(PaymentTransaction).filter(PaymentTransaction.payment_id == alloc.payment_id).first()
        if not payment:
            raise ValueError("Parent payment missing")

        if dec == "reject":
            alloc.status = "rejected"
            alloc.confirmed_by = actor
            _log_audit(db, "allocation", str(allocation_id), "rejected_allocation", {"payment_id": alloc.payment_id}, actor=actor)
        elif dec == "reassign":
            if not new_invoice_number:
                raise ValueError("new_invoice_number required for reassign")
            inv = db.query(Invoice).filter(Invoice.invoice_number == new_invoice_number.upper()).first()
            if not inv:
                raise ValueError(f"Invoice {new_invoice_number} not found")
            target_amt = round(float(new_amount_inr if new_amount_inr is not None else alloc.allocated_amount_inr), 2)
            # Check remaining unallocated balance
            other_confirmed = sum(
                float(a.allocated_amount_inr)
                for a in db.query(PaymentAllocation).filter(
                    PaymentAllocation.payment_id == payment.payment_id,
                    PaymentAllocation.status == "confirmed",
                    PaymentAllocation.id != alloc.id,
                ).all()
            )
            if other_confirmed + target_amt > payment.amount_inr + 0.01:
                raise ValueError("Reassignment exceeds payment amount.")
            alloc.invoice_number = inv.invoice_number
            alloc.allocated_amount_inr = target_amt
            alloc.status = "confirmed"
            alloc.match_method = "manual_correction"
            alloc.match_confidence = 1.0
            alloc.confirmed_by = actor
            payment.invoice_number = inv.invoice_number
            _log_audit(
                db,
                "allocation",
                str(allocation_id),
                "reassigned_allocation",
                {"invoice_number": inv.invoice_number, "amount_inr": target_amt},
                actor=actor,
            )
        else:
            if not payment.evidence_verified:
                raise ValueError("Cannot approve allocation without verified bank/receipt evidence.")
            other_confirmed = _payment_confirmed_allocated(db, payment.payment_id)
            if other_confirmed + alloc.allocated_amount_inr > payment.amount_inr + 0.01:
                raise ValueError("Confirmation would exceed payment amount.")
            alloc.status = "confirmed"
            alloc.confirmed_by = actor
            if not payment.invoice_number:
                payment.invoice_number = alloc.invoice_number
            _log_audit(
                db,
                "allocation",
                str(allocation_id),
                "confirmed_allocation",
                {"invoice_number": alloc.invoice_number, "amount_inr": alloc.allocated_amount_inr},
                actor=actor,
            )

        reconcile_all_invoices(db)

    return serialize_payment(alloc.payment_id)


def reconcile_invoice(db: Session, invoice: Invoice) -> dict:
    """Deterministic reconciliation for a single invoice keeping Order/GRN/Invoice/Payment statuses distinct."""
    vendor = db.query(Vendor).filter(Vendor.id == invoice.vendor_id).first()
    po = db.query(PurchaseOrder).filter(PurchaseOrder.po_number == invoice.po_number).first() if invoice.po_number else None
    deliveries = db.query(DeliveryRecord).filter(DeliveryRecord.invoice_number == invoice.invoice_number).all()

    # Keep GRN status independent of payment status
    if not deliveries:
        invoice.grn_status = invoice.grn_status or "pending"
    elif any(d.product_sku != invoice.product_sku for d in deliveries):
        invoice.grn_status = "wrong_product"
    elif any(d.condition == "damaged" for d in deliveries):
        invoice.grn_status = "damaged"
    elif sum(d.delivered_qty for d in deliveries) < invoice.invoiced_qty:
        invoice.grn_status = "partial"
    else:
        invoice.grn_status = "received"

    allocs = db.query(PaymentAllocation).filter(PaymentAllocation.invoice_number == invoice.invoice_number).all()
    confirmed_paid = 0.0
    allocated_items: list[dict] = []
    non_successful_items: list[dict] = []

    for a in allocs:
        p = db.query(PaymentTransaction).filter(PaymentTransaction.payment_id == a.payment_id).first()
        if not p:
            continue
        item = {
            "allocation_id": a.id,
            "payment_id": p.payment_id,
            "amount_inr": round(float(a.allocated_amount_inr), 2),
            "payment_total_inr": p.amount_inr,
            "method": p.method,
            "utr_reference": p.utr_reference,
            "payment_status": p.status,
            "evidence_verified": p.evidence_verified,
            "is_duplicate": p.is_duplicate,
            "allocation_status": a.status,
            "match_confidence": a.match_confidence,
            "match_method": a.match_method,
            "paid_at": p.paid_at.isoformat() if p.paid_at else None,
            "notes": a.notes,
        }
        allocated_items.append(item)
        if a.status == "confirmed" and _payment_is_countable(p):
            confirmed_paid = round(confirmed_paid + float(a.allocated_amount_inr), 2)
        elif p.status in ("failed", "reversed", "pending") or not p.evidence_verified:
            non_successful_items.append(item)

    outstanding = round(float(invoice.total_amount_inr) - confirmed_paid, 2)
    if confirmed_paid > float(invoice.total_amount_inr) + 0.01:
        pay_status = "OVERPAID"
    elif abs(outstanding) <= 0.01 and confirmed_paid > 0:
        pay_status = "PAID"
        outstanding = 0.0
    elif confirmed_paid > 0:
        pay_status = "PARTIALLY_PAID"
    else:
        pay_status = "UNPAID"

    invoice.payment_status = pay_status

    # Also find duplicate payments referencing this invoice
    dup_txns = (
        db.query(PaymentTransaction)
        .filter(
            PaymentTransaction.invoice_number == invoice.invoice_number,
            PaymentTransaction.is_duplicate.is_(True),
        )
        .all()
    )

    return {
        "invoice_number": invoice.invoice_number,
        "po_number": invoice.po_number,
        "vendor_id": invoice.vendor_id,
        "vendor_name": vendor.name if vendor else invoice.vendor_id,
        "product": invoice.raw_product_name,
        "invoice_amount_inr": round(float(invoice.total_amount_inr), 2),
        "successful_paid_inr": confirmed_paid,
        "outstanding_inr": outstanding,
        "order_status": invoice.order_status if po else "unlinked",
        "grn_status": invoice.grn_status,
        "invoice_status": invoice.status,
        "payment_status": pay_status,
        "allocations": allocated_items,
        "non_successful_attempts": non_successful_items,
        "duplicate_payments": [
            {
                "payment_id": dp.payment_id,
                "amount_inr": dp.amount_inr,
                "utr_reference": dp.utr_reference,
                "notes": dp.notes,
            }
            for dp in dup_txns
        ],
    }


def reconcile_all_invoices(db: Session) -> list[dict]:
    invoices = db.query(Invoice).order_by(Invoice.created_at.asc()).all()
    return [reconcile_invoice(db, inv) for inv in invoices]


def get_reconciliation_summary() -> dict:
    """Compute complete payment reconciliation dashboard KPIs, discrepancies, unmatched & duplicate alerts."""
    with get_session() as db:
        inv_results = reconcile_all_invoices(db)
        all_txns = db.query(PaymentTransaction).order_by(PaymentTransaction.paid_at.desc()).all()
        vendors = {v.id: v.name for v in db.query(Vendor).all()}

        total_invoiced = round(sum(r["invoice_amount_inr"] for r in inv_results), 2)
        total_paid = round(sum(r["successful_paid_inr"] for r in inv_results), 2)
        total_outstanding = round(sum(max(0.0, r["outstanding_inr"]) for r in inv_results), 2)

        paid_count = sum(1 for r in inv_results if r["payment_status"] == "PAID")
        partial_count = sum(1 for r in inv_results if r["payment_status"] == "PARTIALLY_PAID")
        unpaid_count = sum(1 for r in inv_results if r["payment_status"] == "UNPAID")
        overpaid_count = sum(1 for r in inv_results if r["payment_status"] == "OVERPAID")

        discrepancies: list[dict] = []
        for r in inv_results:
            if r["duplicate_payments"]:
                dup_amt = round(sum(d["amount_inr"] for d in r["duplicate_payments"]), 2)
                discrepancies.append(
                    {
                        "type": "duplicate_payment",
                        "severity": "high",
                        "invoice_number": r["invoice_number"],
                        "vendor_name": r["vendor_name"],
                        "payment_evidence": [d["utr_reference"] for d in r["duplicate_payments"]],
                        "expected_amount": r["invoice_amount_inr"],
                        "actual_amount": round(r["successful_paid_inr"] + dup_amt, 2),
                        "difference": dup_amt,
                        "reason": f"Duplicate payment detected on {r['invoice_number']} ({len(r['duplicate_payments'])} duplicate charge).",
                        "recommended_action": "Place duplicate payment on hold and request supplier refund or credit adjustment.",
                    }
                )
            if r["payment_status"] == "OVERPAID":
                diff = round(r["successful_paid_inr"] - r["invoice_amount_inr"], 2)
                discrepancies.append(
                    {
                        "type": "overpayment",
                        "severity": "high",
                        "invoice_number": r["invoice_number"],
                        "vendor_name": r["vendor_name"],
                        "payment_evidence": [a["utr_reference"] for a in r["allocations"] if a["allocation_status"] == "confirmed"],
                        "expected_amount": r["invoice_amount_inr"],
                        "actual_amount": r["successful_paid_inr"],
                        "difference": diff,
                        "reason": f"Allocated successful payments exceed invoice total by INR {diff:.2f}.",
                        "recommended_action": "Request credit note or refund for excess amount from supplier accounts.",
                    }
                )
            elif r["payment_status"] == "PARTIALLY_PAID":
                discrepancies.append(
                    {
                        "type": "partially_paid",
                        "severity": "medium",
                        "invoice_number": r["invoice_number"],
                        "vendor_name": r["vendor_name"],
                        "payment_evidence": [a["utr_reference"] for a in r["allocations"] if a["allocation_status"] == "confirmed"],
                        "expected_amount": r["invoice_amount_inr"],
                        "actual_amount": r["successful_paid_inr"],
                        "difference": r["outstanding_inr"],
                        "reason": f"Only INR {r['successful_paid_inr']:.2f} paid against INR {r['invoice_amount_inr']:.2f}.",
                        "recommended_action": f"Pay remaining INR {r['outstanding_inr']:.2f} or verify if a price/shortage credit note applies.",
                    }
                )
            elif r["payment_status"] == "UNPAID":
                discrepancies.append(
                    {
                        "type": "unpaid_invoice",
                        "severity": "low",
                        "invoice_number": r["invoice_number"],
                        "vendor_name": r["vendor_name"],
                        "payment_evidence": [],
                        "expected_amount": r["invoice_amount_inr"],
                        "actual_amount": 0.0,
                        "difference": r["invoice_amount_inr"],
                        "reason": f"No verified successful payments allocated to {r['invoice_number']}.",
                        "recommended_action": "Verify GRN/delivery status before releasing payment.",
                    }
                )

        unmatched_payments: list[dict] = []
        uncertain_allocations: list[dict] = []
        duplicate_alerts: list[dict] = []
        txn_list: list[dict] = []

        for p in all_txns:
            p_dict = _serialize_payment_row(db, p, vendors)
            txn_list.append(p_dict)

            if p.is_duplicate:
                duplicate_alerts.append(p_dict)

            confirmed_amt = sum(a["allocated_amount_inr"] for a in p_dict["allocations"] if a["status"] == "confirmed")
            if p.status in ("failed", "reversed"):
                discrepancies.append(
                    {
                        "type": f"{p.status}_transaction",
                        "severity": "high",
                        "invoice_number": p.invoice_number or "N/A",
                        "vendor_name": p_dict["vendor_name"] or "Unknown",
                        "payment_evidence": [p.utr_reference],
                        "expected_amount": p.amount_inr,
                        "actual_amount": 0.0,
                        "difference": p.amount_inr,
                        "reason": f"Transaction {p.utr_reference} has status '{p.status}' and was excluded from paid totals.",
                        "recommended_action": "Retry payment or confirm reversal in bank statement.",
                    }
                )
            elif not p.is_duplicate and confirmed_amt < p.amount_inr - 0.01 and not p_dict["allocations"]:
                unmatched_payments.append(p_dict)
                discrepancies.append(
                    {
                        "type": "unmatched_payment",
                        "severity": "medium",
                        "invoice_number": "Unidentified",
                        "vendor_name": p_dict["vendor_name"] or p.payee_name or "Unknown",
                        "payment_evidence": [p.utr_reference],
                        "expected_amount": p.amount_inr,
                        "actual_amount": p.amount_inr,
                        "difference": p.amount_inr,
                        "reason": f"Payment {p.utr_reference} (INR {p.amount_inr:.2f}) could not be matched to any open invoice.",
                        "recommended_action": "Review description/payee and manually allocate to the right invoice.",
                    }
                )

            for a in p_dict["allocations"]:
                if a["status"] == "uncertain_pending_confirmation":
                    uncertain_allocations.append(
                        {
                            **a,
                            "payment_id": p.payment_id,
                            "payment_amount_inr": p.amount_inr,
                            "utr_reference": p.utr_reference,
                            "payee_name": p.payee_name,
                            "vendor_name": p_dict["vendor_name"],
                        }
                    )
                    if a["match_method"] == "wrong_beneficiary_alert":
                        discrepancies.append(
                            {
                                "type": "wrong_beneficiary",
                                "severity": "high",
                                "invoice_number": a["invoice_number"],
                                "vendor_name": p_dict["vendor_name"] or p.payee_name or "Different Payee",
                                "payment_evidence": [p.utr_reference],
                                "expected_amount": p.amount_inr,
                                "actual_amount": p.amount_inr,
                                "difference": p.amount_inr,
                                "reason": a["notes"] or "Payment made to a different beneficiary than the invoice vendor.",
                                "recommended_action": "Verify bank account beneficiary before confirming allocation.",
                            }
                        )

        audit_rows = (
            db.query(PaymentAuditLog)
            .order_by(PaymentAuditLog.created_at.desc())
            .limit(40)
            .all()
        )

    return {
        "kpis": {
            "total_invoiced_inr": total_invoiced,
            "total_paid_inr": total_paid,
            "total_outstanding_inr": total_outstanding,
            "fully_paid_invoices": paid_count,
            "partially_paid_invoices": partial_count,
            "unpaid_invoices": unpaid_count,
            "overpaid_invoices": overpaid_count,
            "unmatched_transactions": len(unmatched_payments),
            "uncertain_allocations": len(uncertain_allocations),
            "duplicate_alerts": len(duplicate_alerts),
        },
        "invoices": inv_results,
        "transactions": txn_list,
        "unmatched_payments": unmatched_payments,
        "uncertain_allocations": uncertain_allocations,
        "duplicate_alerts": duplicate_alerts,
        "discrepancies": discrepancies,
        "audit_logs": [
            {
                "id": log.id,
                "entity_type": log.entity_type,
                "entity_id": log.entity_id,
                "actor": log.actor,
                "action": log.action,
                "details": log.details,
                "created_at": log.created_at.isoformat() if log.created_at else None,
            }
            for log in audit_rows
        ],
    }


def _serialize_payment_row(db: Session, p: PaymentTransaction, vendors_map: Optional[dict] = None) -> dict:
    if vendors_map is None:
        vendors_map = {v.id: v.name for v in db.query(Vendor).all()}
    allocs = db.query(PaymentAllocation).filter(PaymentAllocation.payment_id == p.payment_id).all()
    return {
        "payment_id": p.payment_id,
        "invoice_number": p.invoice_number,
        "vendor_id": p.vendor_id,
        "vendor_name": vendors_map.get(p.vendor_id) if p.vendor_id else None,
        "amount_inr": round(float(p.amount_inr), 2),
        "currency": p.currency,
        "method": p.method,
        "utr_reference": p.utr_reference,
        "payment_ref": p.payment_ref,
        "payer_name": p.payer_name,
        "payee_name": p.payee_name,
        "beneficiary_account_masked": p.beneficiary_account_masked,
        "provider_bank": p.provider_bank,
        "source_type": p.source_type,
        "evidence_verified": p.evidence_verified,
        "status": p.status,
        "is_duplicate": p.is_duplicate,
        "notes": p.notes,
        "paid_at": p.paid_at.isoformat() if p.paid_at else None,
        "allocations": [
            {
                "id": a.id,
                "invoice_number": a.invoice_number,
                "allocated_amount_inr": round(float(a.allocated_amount_inr), 2),
                "match_confidence": a.match_confidence,
                "match_method": a.match_method,
                "status": a.status,
                "confirmed_by": a.confirmed_by,
                "notes": a.notes,
            }
            for a in allocs
        ],
    }


def serialize_payment(payment_id: str) -> dict:
    with get_session() as db:
        p = db.query(PaymentTransaction).filter(PaymentTransaction.payment_id == payment_id).first()
        if not p:
            raise ValueError(f"Payment {payment_id} not found")
        return _serialize_payment_row(db, p)


def answer_payment_question(question: str) -> dict:
    """Natural-language Payment Reconciliation Q&A grounded strictly in deterministic DB calculations."""
    q = (question or "").strip()
    if not q:
        return {"answer": "Please ask a question about an invoice, vendor payment, or outstanding balance."}

    # Check if user is making a conversational payment claim ("I paid Rs 8,000 to ABC Distributors yesterday")
    if re.search(r"\b(i\s+paid|we\s+paid|sent\s+(?:rs|₹|inr)|transferred)\b", q, re.I) and "?" not in q:
        claim = extract_payment_claim_from_text(q)
        f = claim["fields"]
        with get_session() as db:
            v, _ = _match_vendor_with_sie(db, f.get("payee_name"))
            v_id = v.id if v else None
        saved = None
        if f.get("amount_inr"):
            saved = record_manual_payment(
                vendor_id=v_id or "",
                amount_inr=float(f["amount_inr"]),
                payment_date=f.get("transaction_datetime"),
                method=f.get("method") or "UPI",
                invoice_number=(f.get("invoice_hints") or [None])[0],
                notes=q,
                evidence_verified=False,
                source_type="whatsapp_claim",
                actor="shopkeeper_chat",
            )
        missing = f.get("missing_fields") or ["UTR/receipt"]
        msg = (
            f"I recorded your payment statement (₹{f.get('amount_inr') or '?'} to {f.get('payee_name') or 'vendor'}) "
            f"as UNVERIFIED/PENDING — conversational statements are not counted as confirmed bank payment evidence. "
            f"Please upload a UPI/bank receipt or share the UTR & invoice number (missing: {', '.join(missing)})."
        )
        guard = sie_client.guard_message(msg, "en")
        return {
            "intent": "payment_claim_recorded_unverified",
            "answer": msg,
            "payment": saved,
            "guard": guard,
        }

    summary = get_reconciliation_summary()
    m_inv = re.search(r"\b(INV[-_]?\d+)\b", q, re.I)
    if m_inv:
        inv_num = m_inv.group(1).upper().replace("_", "-")
        inv = next((r for r in summary["invoices"] if r["invoice_number"] == inv_num), None)
        if not inv:
            return {"intent": "invoice_not_found", "answer": f"Invoice {inv_num} was not found in the ledger."}

        status_word = inv["payment_status"].replace("_", " ").lower()
        lines = [
            f"Invoice {inv['invoice_number']} ({inv['vendor_name']}) is {status_word}.",
            "",
            f"Invoice amount: ₹{inv['invoice_amount_inr']:,.2f}",
        ]
        confirmed_allocs = [a for a in inv["allocations"] if a["allocation_status"] == "confirmed" and a["evidence_verified"] and not a["is_duplicate"]]
        if confirmed_allocs:
            lines.append("")
            lines.append("Payments identified:")
            for a in confirmed_allocs:
                dt_str = (a.get("paid_at") or "")[:10] or "Recorded"
                lines.append(f"- {dt_str}: ₹{a['amount_inr']:,.2f} ({a['method']} · {a['utr_reference']})")
        else:
            lines.append("\nNo confirmed successful payments identified yet.")

        if inv["duplicate_payments"]:
            dup_str = ", ".join(f"₹{d['amount_inr']:,.2f} ({d['utr_reference']})" for d in inv["duplicate_payments"])
            lines.append(f"\nDuplicate payment alert: {dup_str}")

        if inv["non_successful_attempts"]:
            for na in inv["non_successful_attempts"]:
                lines.append(f"- Excluded ({na['payment_status']} / verified={na['evidence_verified']}): ₹{na['amount_inr']:,.2f} ({na['utr_reference']})")

        lines.extend(
            [
                "",
                f"Total paid: ₹{inv['successful_paid_inr']:,.2f}",
                f"Outstanding: ₹{inv['outstanding_inr']:,.2f}",
                f"Goods receipt (GRN) status: {inv['grn_status']} | Payment status: {inv['payment_status']}",
                "",
                "Would you like me to draft a payment confirmation or outstanding balance message to the supplier?",
            ]
        )
        ans = "\n".join(lines)
        guard = sie_client.guard_message(ans, "en")
        return {"intent": "invoice_status", "invoice": inv, "answer": ans, "guard": guard}

    # Vendor-level query
    with get_session() as db:
        vendor, conf = _match_vendor_with_sie(db, q)
    if vendor and conf >= 0.55:
        v_invs = [r for r in summary["invoices"] if r["vendor_id"] == vendor.id]
        tot_inv = round(sum(r["invoice_amount_inr"] for r in v_invs), 2)
        tot_paid = round(sum(r["successful_paid_inr"] for r in v_invs), 2)
        tot_out = round(sum(max(0.0, r["outstanding_inr"]) for r in v_invs), 2)
        lines = [f"Payment summary for {vendor.name}:", f"- Total Invoiced: ₹{tot_inv:,.2f}", f"- Total Paid: ₹{tot_paid:,.2f}", f"- Total Outstanding: ₹{tot_out:,.2f}", ""]
        for r in v_invs:
            lines.append(f"• {r['invoice_number']}: ₹{r['invoice_amount_inr']:,.2f} | Paid ₹{r['successful_paid_inr']:,.2f} | Outstanding ₹{r['outstanding_inr']:,.2f} [{r['payment_status']}]")
        ans = "\n".join(lines)
        guard = sie_client.guard_message(ans, "en")
        return {"intent": "vendor_summary", "vendor": vendor.name, "answer": ans, "guard": guard}

    # Overall summary fallback
    k = summary["kpis"]
    ans = (
        f"Overall Payment Reconciliation Summary:\n"
        f"- Total Invoiced: ₹{k['total_invoiced_inr']:,.2f}\n"
        f"- Total Successfully Paid: ₹{k['total_paid_inr']:,.2f}\n"
        f"- Total Outstanding: ₹{k['total_outstanding_inr']:,.2f}\n"
        f"- Invoices: {k['fully_paid_invoices']} Paid, {k['partially_paid_invoices']} Partially Paid, "
        f"{k['unpaid_invoices']} Unpaid, {k['overpaid_invoices']} Overpaid\n"
        f"- Alerts: {k['duplicate_alerts']} duplicate payment(s), {k['unmatched_transactions']} unmatched payment(s), "
        f"{k['uncertain_allocations']} uncertain allocation(s) awaiting confirmation."
    )
    return {"intent": "overall_summary", "answer": ans, "kpis": k}
