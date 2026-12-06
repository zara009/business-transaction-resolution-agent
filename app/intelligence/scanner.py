"""Proactive Deterministic Transaction Intelligence Scanner, Idempotent Findings Store & History."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.agent.graph import submit_dispute_input
from app.db.database import get_session
from app.db.models import (
    DeliveryRecord,
    Dispute,
    Finding,
    FindingHistory,
    Invoice,
    PaymentAllocation,
    PaymentTransaction,
    PurchaseOrder,
    ResolutionAction,
    ScanRun,
    SupplierAgreement,
    SupplierOrder,
    Vendor,
)
from app.intelligence.prioritizer import score_finding_priority
from app.payments.reconciler import get_reconciliation_summary, reconcile_all_invoices


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def serialize_finding(f: Finding, vendors_map: Optional[dict[str, str]] = None, include_history: bool = False) -> dict[str, Any]:
    vmap = vendors_map or {}
    out: dict[str, Any] = {
        "id": f.id,
        "fingerprint": f.fingerprint,
        "category": f.category,
        "severity": f.severity,
        "priority_score": f.priority_score,
        "priority_reason": f.priority_reason,
        "vendor_id": f.vendor_id,
        "vendor_name": vmap.get(f.vendor_id) if f.vendor_id else None,
        "po_number": f.po_number,
        "so_number": f.so_number,
        "delivery_id": f.delivery_id,
        "invoice_number": f.invoice_number,
        "payment_id": f.payment_id,
        "dispute_id": f.dispute_id,
        "title": f.title,
        "description": f.description,
        "expected_value": f.expected_value,
        "actual_value": f.actual_value,
        "financial_impact_inr": round(float(f.financial_impact_inr or 0.0), 2),
        "confidence_status": f.confidence_status,
        "evidence_refs": f.evidence_refs or [],
        "recommended_action": f.recommended_action,
        "status": f.status,
        "detected_at": f.detected_at.isoformat() if f.detected_at else None,
        "updated_at": f.updated_at.isoformat() if f.updated_at else None,
    }
    if include_history:
        out["history"] = [
            {
                "id": h.id,
                "actor": h.actor,
                "event_type": h.event_type,
                "previous_state": h.previous_state,
                "new_state": h.new_state,
                "notes": h.notes,
                "created_at": h.created_at.isoformat() if h.created_at else None,
            }
            for h in sorted(f.history_entries, key=lambda x: x.id or 0)
        ]
    return out


def _build_candidate_findings(db: Session, now: datetime, pay_summary: dict[str, Any]) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    pos = db.query(PurchaseOrder).all()
    sos_by_po = {s.po_number: s for s in db.query(SupplierOrder).all() if s.po_number}
    invoices = db.query(Invoice).all()
    pos_by_num = {p.po_number: p for p in pos}
    agreements_by_vendor = {a.vendor_id: a for a in db.query(SupplierAgreement).all()}

    pay_inv_map = {r["invoice_number"]: r for r in pay_summary.get("invoices", [])}

    # Pre-index deliveries & disputes
    delivs_by_inv: dict[str, list[DeliveryRecord]] = {}
    delivs_by_po: dict[str, list[DeliveryRecord]] = {}
    for d in db.query(DeliveryRecord).all():
        if d.invoice_number:
            delivs_by_inv.setdefault(d.invoice_number, []).append(d)
        if d.po_number:
            delivs_by_po.setdefault(d.po_number, []).append(d)

    disputes_by_inv: dict[str, list[Dispute]] = {}
    all_disputes = db.query(Dispute).all()
    for disp in all_disputes:
        if disp.invoice_number:
            disputes_by_inv.setdefault(disp.invoice_number, []).append(disp)

    # --- A. Purchase Order vs Supplier Order Confirmation (SO) ---
    for po in pos:
        so = sos_by_po.get(po.po_number)
        if not so:
            continue  # Missing optional SO is tracked cleanly in lifecycle; flag explicit unconfirmed/partial/mismatch below
        st = (so.confirmation_status or "").lower()
        if st == "unconfirmed":
            candidates.append(
                {
                    "fingerprint": f"unconfirmed_supplier_order:{po.po_number}:{so.so_number}",
                    "category": "unconfirmed_supplier_order",
                    "vendor_id": po.vendor_id,
                    "po_number": po.po_number,
                    "so_number": so.so_number,
                    "title": f"Unconfirmed Supplier Order {so.so_number} ({po.po_number})",
                    "description": f"Supplier confirmation {so.so_number} for {po.po_number} ({po.raw_product_name}) is still unconfirmed.",
                    "expected_value": "confirmed",
                    "actual_value": st,
                    "financial_impact_inr": float(po.total_amount_inr),
                    "confidence_status": "needs_verification",
                    "evidence_refs": [{"type": "purchase_order", "id": po.po_number}, {"type": "supplier_order", "id": so.so_number}],
                    "recommended_action": "Follow up with supplier sales contact to confirm dispatch slot and agreed pricing.",
                }
            )
        elif st == "partial":
            diff_val = abs(float(po.ordered_qty) - float(so.confirmed_qty)) * float(po.agreed_unit_price_inr)
            candidates.append(
                {
                    "fingerprint": f"partial_supplier_order:{po.po_number}:{so.so_number}",
                    "category": "partial_supplier_order",
                    "vendor_id": po.vendor_id,
                    "po_number": po.po_number,
                    "so_number": so.so_number,
                    "title": f"Partial Order Confirmation on {so.so_number}",
                    "description": f"Ordered {po.ordered_qty:g} units on {po.po_number}, supplier confirmed {so.confirmed_qty:g} units.",
                    "expected_value": f"{po.ordered_qty:g} units",
                    "actual_value": f"{so.confirmed_qty:g} units",
                    "financial_impact_inr": round(diff_val, 2),
                    "confidence_status": "verified_mismatch",
                    "evidence_refs": [{"type": "purchase_order", "id": po.po_number}, {"type": "supplier_order", "id": so.so_number}],
                    "recommended_action": "Confirm backorder schedule or source remaining units from an alternate vendor.",
                }
            )

        if so.product_sku != po.product_sku:
            candidates.append(
                {
                    "fingerprint": f"po_so_sku_mismatch:{po.po_number}:{so.so_number}",
                    "category": "po_so_sku_mismatch",
                    "vendor_id": po.vendor_id,
                    "po_number": po.po_number,
                    "so_number": so.so_number,
                    "title": f"SKU Mismatch Between {po.po_number} & {so.so_number}",
                    "description": f"PO specifies {po.product_sku}, but supplier confirmation lists {so.product_sku}.",
                    "expected_value": po.product_sku,
                    "actual_value": so.product_sku,
                    "financial_impact_inr": float(po.total_amount_inr),
                    "confidence_status": "verified_mismatch",
                    "evidence_refs": [{"type": "purchase_order", "id": po.po_number}, {"type": "supplier_order", "id": so.so_number}],
                    "recommended_action": "Ask supplier to revise order confirmation to the ordered SKU before dispatch.",
                }
            )
        if abs(float(so.confirmed_qty) - float(po.ordered_qty)) > 0.01 and st != "partial":
            diff_val = abs(float(po.ordered_qty) - float(so.confirmed_qty)) * float(po.agreed_unit_price_inr)
            candidates.append(
                {
                    "fingerprint": f"po_so_qty_mismatch:{po.po_number}:{so.so_number}",
                    "category": "po_so_qty_mismatch",
                    "vendor_id": po.vendor_id,
                    "po_number": po.po_number,
                    "so_number": so.so_number,
                    "title": f"Order Qty Drift on {po.po_number} vs {so.so_number}",
                    "description": f"PO ordered {po.ordered_qty:g} units, supplier confirmed {so.confirmed_qty:g} units.",
                    "expected_value": f"{po.ordered_qty:g}",
                    "actual_value": f"{so.confirmed_qty:g}",
                    "financial_impact_inr": round(diff_val, 2),
                    "confidence_status": "verified_mismatch",
                    "evidence_refs": [{"type": "purchase_order", "id": po.po_number}, {"type": "supplier_order", "id": so.so_number}],
                    "recommended_action": "Verify quantity change with supplier before accepting shipment.",
                }
            )
        if abs(float(so.confirmed_unit_price_inr) - float(po.agreed_unit_price_inr)) > 0.5:
            diff_total = abs(float(so.confirmed_unit_price_inr) - float(po.agreed_unit_price_inr)) * float(so.confirmed_qty)
            candidates.append(
                {
                    "fingerprint": f"po_so_price_mismatch:{po.po_number}:{so.so_number}",
                    "category": "po_so_price_mismatch",
                    "vendor_id": po.vendor_id,
                    "po_number": po.po_number,
                    "so_number": so.so_number,
                    "title": f"Price Change Detected on Confirmation {so.so_number}",
                    "description": f"Agreed unit rate on {po.po_number} was ₹{po.agreed_unit_price_inr:,.2f}, but confirmation {so.so_number} quotes ₹{so.confirmed_unit_price_inr:,.2f}.",
                    "expected_value": f"₹{po.agreed_unit_price_inr:,.2f}/unit",
                    "actual_value": f"₹{so.confirmed_unit_price_inr:,.2f}/unit",
                    "financial_impact_inr": round(diff_total, 2),
                    "confidence_status": "verified_mismatch",
                    "evidence_refs": [{"type": "purchase_order", "id": po.po_number}, {"type": "supplier_order", "id": so.so_number}],
                    "recommended_action": "Challenge unit rate hike against agreed PO terms before invoice settlement.",
                }
            )

    # --- Duplicate Invoice File Hash Tracking ---
    hash_groups: dict[str, list[Invoice]] = {}
    for inv in invoices:
        if inv.file_hash:
            hash_groups.setdefault(inv.file_hash, []).append(inv)

    # --- B & C. Goods Receipt & Invoice Checks ---
    for inv in invoices:
        po = pos_by_num.get(inv.po_number) if inv.po_number else None
        delivs = delivs_by_inv.get(inv.invoice_number) or (delivs_by_po.get(po.po_number, []) if po else [])
        linked_disp = (disputes_by_inv.get(inv.invoice_number) or [None])[0]
        disp_id = linked_disp.id if linked_disp else None
        agr = agreements_by_vendor.get(inv.vendor_id)
        max_var = float(agr.max_price_variance_pct) if agr else 2.0

        # Orphan invoice check
        if not po:
            candidates.append(
                {
                    "fingerprint": f"orphan_invoice:{inv.invoice_number}",
                    "category": "orphan_invoice",
                    "vendor_id": inv.vendor_id,
                    "invoice_number": inv.invoice_number,
                    "dispute_id": disp_id,
                    "title": f"Invoice {inv.invoice_number} Has No Matching Purchase Order",
                    "description": f"Supplier invoice {inv.invoice_number} (₹{inv.total_amount_inr:,.2f}) is not linked to any approved Purchase Order.",
                    "expected_value": "Linked PO",
                    "actual_value": "No PO",
                    "financial_impact_inr": float(inv.total_amount_inr),
                    "confidence_status": "needs_verification",
                    "evidence_refs": [{"type": "invoice", "id": inv.invoice_number}],
                    "recommended_action": "Verify whether this order was authorized by the shopkeeper before approving payment.",
                }
            )

        # Duplicate invoice check
        dup_by_hash = bool(inv.file_hash and len(hash_groups.get(inv.file_hash, [])) > 1)
        if inv.is_duplicate or dup_by_hash:
            candidates.append(
                {
                    "fingerprint": f"duplicate_invoice:{inv.invoice_number}",
                    "category": "duplicate_invoice",
                    "vendor_id": inv.vendor_id,
                    "po_number": inv.po_number,
                    "invoice_number": inv.invoice_number,
                    "dispute_id": disp_id,
                    "title": f"Duplicate Invoice Detected: {inv.invoice_number}",
                    "description": f"Invoice {inv.invoice_number} matches an existing billed document or duplicate flag (₹{inv.total_amount_inr:,.2f}).",
                    "expected_value": "Unique invoice",
                    "actual_value": "Duplicate invoice",
                    "financial_impact_inr": float(inv.total_amount_inr),
                    "confidence_status": "verified_mismatch" if inv.is_duplicate else "needs_verification",
                    "evidence_refs": [{"type": "invoice", "id": inv.invoice_number}],
                    "recommended_action": "Hold payment immediately and confirm with supplier accounts whether this invoice was resubmitted.",
                }
            )

        # Invoice calculation arithmetic check
        calc_total = round(
            float(inv.invoiced_qty) * float(inv.unit_price_inr)
            + float(inv.tax_amount_inr or 0.0)
            - float(inv.discount_inr or 0.0)
            + float(inv.other_charges_inr or 0.0),
            2,
        )
        if abs(calc_total - float(inv.total_amount_inr)) > 1.0:
            diff = abs(calc_total - float(inv.total_amount_inr))
            candidates.append(
                {
                    "fingerprint": f"invoice_calculation_mismatch:{inv.invoice_number}",
                    "category": "invoice_calculation_mismatch",
                    "vendor_id": inv.vendor_id,
                    "po_number": inv.po_number,
                    "invoice_number": inv.invoice_number,
                    "dispute_id": disp_id,
                    "title": f"Calculation Error on Invoice {inv.invoice_number}",
                    "description": f"Line items + tax - discount + charges sum to ₹{calc_total:,.2f}, but invoice total states ₹{inv.total_amount_inr:,.2f}.",
                    "expected_value": f"₹{calc_total:,.2f}",
                    "actual_value": f"₹{inv.total_amount_inr:,.2f}",
                    "financial_impact_inr": round(diff, 2),
                    "confidence_status": "verified_mismatch",
                    "evidence_refs": [{"type": "invoice", "id": inv.invoice_number}],
                    "recommended_action": "Request a corrected tax invoice from supplier accounts.",
                }
            )

        # Invoice vs PO price & quantity
        if po:
            if float(inv.invoiced_qty) > float(po.ordered_qty) + 0.01:
                over_qty = float(inv.invoiced_qty) - float(po.ordered_qty)
                diff_amt = round(over_qty * float(inv.unit_price_inr), 2)
                candidates.append(
                    {
                        "fingerprint": f"invoice_qty_mismatch:{inv.invoice_number}",
                        "category": "invoice_qty_mismatch",
                        "vendor_id": inv.vendor_id,
                        "po_number": po.po_number,
                        "invoice_number": inv.invoice_number,
                        "dispute_id": disp_id,
                        "title": f"Invoiced Quantity Exceeds PO on {inv.invoice_number}",
                        "description": f"PO {po.po_number} ordered {po.ordered_qty:g} units, but {inv.invoice_number} bills {inv.invoiced_qty:g} units.",
                        "expected_value": f"{po.ordered_qty:g} units",
                        "actual_value": f"{inv.invoiced_qty:g} units",
                        "financial_impact_inr": diff_amt,
                        "confidence_status": "verified_mismatch",
                        "evidence_refs": [{"type": "purchase_order", "id": po.po_number}, {"type": "invoice", "id": inv.invoice_number}],
                        "recommended_action": "Hold excess billed amount and request a credit note or revised invoice.",
                    }
                )
            if float(po.agreed_unit_price_inr) > 0:
                var_pct = ((float(inv.unit_price_inr) - float(po.agreed_unit_price_inr)) / float(po.agreed_unit_price_inr)) * 100.0
                if var_pct > max_var:
                    overcharge = round((float(inv.unit_price_inr) - float(po.agreed_unit_price_inr)) * float(inv.invoiced_qty), 2)
                    candidates.append(
                        {
                            "fingerprint": f"invoice_price_mismatch:{inv.invoice_number}",
                            "category": "invoice_price_mismatch",
                            "vendor_id": inv.vendor_id,
                            "po_number": po.po_number,
                            "invoice_number": inv.invoice_number,
                            "dispute_id": disp_id,
                            "title": f"Unit Price Overcharge on {inv.invoice_number} (+{var_pct:.1f}%)",
                            "description": f"Agreed PO unit rate was ₹{po.agreed_unit_price_inr:,.2f}; invoice billed ₹{inv.unit_price_inr:,.2f} (exceeds {max_var:.1f}% limit).",
                            "expected_value": f"₹{po.agreed_unit_price_inr:,.2f}/unit",
                            "actual_value": f"₹{inv.unit_price_inr:,.2f}/unit",
                            "financial_impact_inr": overcharge,
                            "confidence_status": "verified_mismatch",
                            "evidence_refs": [{"type": "purchase_order", "id": po.po_number}, {"type": "invoice", "id": inv.invoice_number}],
                            "recommended_action": "Request credit note for price difference before releasing remaining balance.",
                        }
                    )

        # Goods Receipt Checks
        if not delivs:
            candidates.append(
                {
                    "fingerprint": f"missing_goods_receipt:{inv.invoice_number}",
                    "category": "missing_goods_receipt",
                    "vendor_id": inv.vendor_id,
                    "po_number": inv.po_number,
                    "invoice_number": inv.invoice_number,
                    "dispute_id": disp_id,
                    "title": f"Missing Goods Receipt (GRN) for {inv.invoice_number}",
                    "description": f"Invoice {inv.invoice_number} (₹{inv.total_amount_inr:,.2f}) exists, but no physical delivery / GRN record has been logged yet.",
                    "expected_value": f"{inv.invoiced_qty:g} received",
                    "actual_value": "No GRN recorded",
                    "financial_impact_inr": float(inv.total_amount_inr),
                    "confidence_status": "needs_verification",
                    "evidence_refs": [{"type": "invoice", "id": inv.invoice_number}],
                    "recommended_action": "Confirm with warehouse/receiving staff whether goods actually arrived before paying.",
                }
            )
        else:
            del_id = delivs[0].delivery_id
            total_delivered = sum(float(d.delivered_qty) for d in delivs)
            billed_qty = float(inv.invoiced_qty)
            unit_rate = float(po.agreed_unit_price_inr if po else inv.unit_price_inr)
            conditions = {(d.condition or "").lower() for d in delivs}

            if "wrong_product" in conditions or (inv.grn_status or "").lower() == "wrong_product":
                candidates.append(
                    {
                        "fingerprint": f"wrong_product:{inv.invoice_number}:{del_id}",
                        "category": "wrong_product",
                        "vendor_id": inv.vendor_id,
                        "po_number": inv.po_number,
                        "delivery_id": del_id,
                        "invoice_number": inv.invoice_number,
                        "dispute_id": disp_id,
                        "title": f"Wrong Product Delivered on {inv.invoice_number}",
                        "description": f"Receiving record {del_id} shows wrong SKU delivered instead of ordered {inv.raw_product_name}.",
                        "expected_value": inv.raw_product_name,
                        "actual_value": "Wrong SKU delivered",
                        "financial_impact_inr": float(inv.total_amount_inr),
                        "confidence_status": "verified_mismatch",
                        "evidence_refs": [{"type": "invoice", "id": inv.invoice_number}, {"type": "delivery", "id": del_id}],
                        "recommended_action": "Request pickup of wrong items and dispatch of replacement stock or credit note.",
                    }
                )
            elif "damaged" in conditions:
                damaged_val = round(max(1.0, billed_qty - total_delivered) * unit_rate if billed_qty > total_delivered else float(inv.total_amount_inr), 2)
                candidates.append(
                    {
                        "fingerprint": f"grn_damaged_goods:{inv.invoice_number}:{del_id}",
                        "category": "grn_damaged_goods",
                        "vendor_id": inv.vendor_id,
                        "po_number": inv.po_number,
                        "delivery_id": del_id,
                        "invoice_number": inv.invoice_number,
                        "dispute_id": disp_id,
                        "title": f"Damaged Goods Reported on {inv.invoice_number}",
                        "description": f"Delivery {del_id} logged damaged condition ({delivs[0].notes or 'see GRN notes'}).",
                        "expected_value": "Good condition",
                        "actual_value": "Damaged on arrival",
                        "financial_impact_inr": damaged_val,
                        "confidence_status": "verified_mismatch",
                        "evidence_refs": [{"type": "invoice", "id": inv.invoice_number}, {"type": "delivery", "id": del_id}],
                        "recommended_action": "Verify damage photo evidence and approve replacement or credit note claim.",
                    }
                )
            if total_delivered < billed_qty - 0.01:
                short_qty = round(billed_qty - total_delivered, 2)
                short_val = round(short_qty * unit_rate, 2)
                cat = "partial_delivery" if "partial" in conditions else "grn_shortage"
                candidates.append(
                    {
                        "fingerprint": f"{cat}:{inv.invoice_number}:{del_id}",
                        "category": cat,
                        "vendor_id": inv.vendor_id,
                        "po_number": inv.po_number,
                        "delivery_id": del_id,
                        "invoice_number": inv.invoice_number,
                        "dispute_id": disp_id,
                        "title": f"Quantity Shortage on {inv.invoice_number} ({short_qty:g} units missing)",
                        "description": f"Invoice {inv.invoice_number} billed {billed_qty:g} units, while GRN {del_id} received only {total_delivered:g} units.",
                        "expected_value": f"{billed_qty:g} units",
                        "actual_value": f"{total_delivered:g} units",
                        "financial_impact_inr": short_val,
                        "confidence_status": "verified_mismatch",
                        "evidence_refs": [{"type": "invoice", "id": inv.invoice_number}, {"type": "delivery", "id": del_id}],
                        "recommended_action": "Request credit note or replacement shipment for missing units from supplier Supply contact.",
                    }
                )

        # --- D & E. Payment & Due-Date Intelligence ---
        pinfo = pay_inv_map.get(inv.invoice_number)
        if pinfo:
            out_amt = float(pinfo.get("outstanding_inr", 0.0) or 0.0)
            p_stat = pinfo.get("payment_status", "UNPAID")
            non_succ = pinfo.get("non_successful_attempts") or []

            if p_stat == "OVERPAID":
                candidates.append(
                    {
                        "fingerprint": f"overpayment:{inv.invoice_number}",
                        "category": "overpayment",
                        "vendor_id": inv.vendor_id,
                        "invoice_number": inv.invoice_number,
                        "title": f"Overpayment on {inv.invoice_number}",
                        "description": f"Confirmed payments total ₹{pinfo['successful_paid_inr']:,.2f} against ₹{pinfo['invoice_amount_inr']:,.2f} invoice.",
                        "expected_value": f"₹{pinfo['invoice_amount_inr']:,.2f}",
                        "actual_value": f"₹{pinfo['successful_paid_inr']:,.2f}",
                        "financial_impact_inr": round(abs(out_amt), 2),
                        "confidence_status": "verified_mismatch",
                        "evidence_refs": [{"type": "invoice", "id": inv.invoice_number}],
                        "recommended_action": "Request supplier refund or carry forward overpayment credit to next invoice.",
                    }
                )
            elif p_stat in ("UNPAID", "PARTIALLY_PAID") and out_amt > 0.01:
                due_dt = _as_utc(inv.due_date)
                if due_dt and due_dt < now:
                    days_late = max(1, (now - due_dt).days)
                    candidates.append(
                        {
                            "fingerprint": f"invoice_overdue:{inv.invoice_number}",
                            "category": "invoice_overdue",
                            "vendor_id": inv.vendor_id,
                            "invoice_number": inv.invoice_number,
                            "title": f"Overdue Balance on {inv.invoice_number} ({days_late}d past due)",
                            "description": f"Invoice {inv.invoice_number} had due date {due_dt.date().isoformat()} and still has ₹{out_amt:,.2f} outstanding.",
                            "expected_value": f"Paid by {due_dt.date().isoformat()}",
                            "actual_value": f"₹{out_amt:,.2f} due",
                            "financial_impact_inr": out_amt,
                            "confidence_status": "verified_mismatch",
                            "evidence_refs": [{"type": "invoice", "id": inv.invoice_number}],
                            "recommended_action": "Review GRN/disputes first; settle balance or notify supplier if payment is held due to discrepancy.",
                        }
                    )
                elif due_dt and (due_dt - now).days <= 3:
                    candidates.append(
                        {
                            "fingerprint": f"invoice_approaching_due:{inv.invoice_number}",
                            "category": "invoice_approaching_due",
                            "vendor_id": inv.vendor_id,
                            "invoice_number": inv.invoice_number,
                            "title": f"Payment Due Soon for {inv.invoice_number}",
                            "description": f"₹{out_amt:,.2f} is due on {due_dt.date().isoformat()}.",
                            "expected_value": f"₹{pinfo['invoice_amount_inr']:,.2f}",
                            "actual_value": f"₹{out_amt:,.2f} open",
                            "financial_impact_inr": out_amt,
                            "confidence_status": "needs_verification",
                            "evidence_refs": [{"type": "invoice", "id": inv.invoice_number}],
                            "recommended_action": "Resolve any open price/GRN issues before the due date.",
                        }
                    )
                elif non_succ:
                    candidates.append(
                        {
                            "fingerprint": f"payment_outstanding_after_evidence:{inv.invoice_number}",
                            "category": "payment_outstanding_after_evidence",
                            "vendor_id": inv.vendor_id,
                            "invoice_number": inv.invoice_number,
                            "title": f"Invoice {inv.invoice_number} Still Outstanding After Payment Attempt",
                            "description": f"{len(non_succ)} unverified/non-successful payment record(s) exist, leaving ₹{out_amt:,.2f} unpaid.",
                            "expected_value": "Verified settlement",
                            "actual_value": f"₹{out_amt:,.2f} still open",
                            "financial_impact_inr": out_amt,
                            "confidence_status": "unverified_claim",
                            "evidence_refs": [{"type": "payment", "id": a["payment_id"]} for a in non_succ],
                            "recommended_action": "Upload verified bank/UPI receipt for unverified claims or retry failed transfers.",
                        }
                    )
                else:
                    cat = "invoice_partially_paid" if p_stat == "PARTIALLY_PAID" else "invoice_unpaid"
                    candidates.append(
                        {
                            "fingerprint": f"{cat}:{inv.invoice_number}",
                            "category": cat,
                            "vendor_id": inv.vendor_id,
                            "invoice_number": inv.invoice_number,
                            "title": f"{'Partially Paid' if p_stat == 'PARTIALLY_PAID' else 'Unpaid'} Invoice {inv.invoice_number}",
                            "description": f"Paid ₹{pinfo['successful_paid_inr']:,.2f} of ₹{pinfo['invoice_amount_inr']:,.2f}; remaining balance is ₹{out_amt:,.2f}.",
                            "expected_value": f"₹{pinfo['invoice_amount_inr']:,.2f}",
                            "actual_value": f"₹{pinfo['successful_paid_inr']:,.2f} paid",
                            "financial_impact_inr": out_amt,
                            "confidence_status": "verified_mismatch",
                            "evidence_refs": [{"type": "invoice", "id": inv.invoice_number}],
                            "recommended_action": "Upload payment receipt/bank statement if already paid, or schedule settlement.",
                        }
                    )

    # --- Duplicate, Unallocated, Uncertain, Failed/Reversed Payments ---
    for dup in pay_summary.get("duplicate_alerts", []):
        candidates.append(
            {
                "fingerprint": f"duplicate_payment:{dup['payment_id']}",
                "category": "duplicate_payment",
                "vendor_id": dup.get("vendor_id"),
                "invoice_number": dup.get("invoice_number"),
                "payment_id": dup["payment_id"],
                "title": f"Duplicate Payment Alert ({dup['payment_id']})",
                "description": f"Payment {dup['payment_id']} (₹{dup['amount_inr']:,.2f}, UTR {dup['utr_reference']}) flagged as duplicate.",
                "expected_value": "Single settlement",
                "actual_value": f"Duplicate ₹{dup['amount_inr']:,.2f}",
                "financial_impact_inr": float(dup["amount_inr"]),
                "confidence_status": "verified_mismatch",
                "evidence_refs": [{"type": "payment", "id": dup["payment_id"]}],
                "recommended_action": "Hold duplicate payment and initiate supplier refund via Accounts contact.",
            }
        )

    for unm in pay_summary.get("unmatched_payments", []):
        candidates.append(
            {
                "fingerprint": f"unallocated_payment:{unm['payment_id']}",
                "category": "unallocated_payment",
                "vendor_id": unm.get("vendor_id"),
                "payment_id": unm["payment_id"],
                "title": f"Unallocated Payment {unm['payment_id']} (₹{unm['amount_inr']:,.2f})",
                "description": f"Verified payment {unm['payment_id']} ({unm['utr_reference']}) is not yet allocated to an invoice.",
                "expected_value": "Allocated to invoice",
                "actual_value": "Unallocated",
                "financial_impact_inr": float(unm["amount_inr"]),
                "confidence_status": "needs_verification",
                "evidence_refs": [{"type": "payment", "id": unm["payment_id"]}],
                "recommended_action": "Review supplier invoices and allocate this payment explicitly.",
            }
        )

    for unc in pay_summary.get("uncertain_allocations", []):
        candidates.append(
            {
                "fingerprint": f"uncertain_payment_match:{unc['id']}",
                "category": "uncertain_payment_match",
                "payment_id": unc["payment_id"],
                "invoice_number": unc["invoice_number"],
                "title": f"Uncertain Match: {unc['payment_id']} -> {unc['invoice_number']}",
                "description": f"Possible match ({unc['match_method']}, confidence {(unc['match_confidence']*100):.0f}%) requires shopkeeper confirmation.",
                "expected_value": "Confirmed match",
                "actual_value": f"{(unc['match_confidence']*100):.0f}% confidence",
                "financial_impact_inr": float(unc["allocated_amount_inr"]),
                "confidence_status": "needs_verification",
                "evidence_refs": [{"type": "payment", "id": unc["payment_id"]}, {"type": "invoice", "id": unc["invoice_number"]}],
                "recommended_action": "Confirm or reject/reassign this match in Payment Reconciliation.",
            }
        )

    for txn in pay_summary.get("transactions", []):
        if (txn.get("status") or "").lower() in ("failed", "reversed"):
            candidates.append(
                {
                    "fingerprint": f"failed_or_reversed_payment:{txn['payment_id']}",
                    "category": "failed_or_reversed_payment",
                    "vendor_id": txn.get("vendor_id"),
                    "invoice_number": txn.get("invoice_number"),
                    "payment_id": txn["payment_id"],
                    "title": f"{txn['status'].title()} Payment {txn['payment_id']}",
                    "description": f"Transaction {txn['payment_id']} (₹{txn['amount_inr']:,.2f}) ended with status '{txn['status']}' and is excluded from paid totals.",
                    "expected_value": "successful",
                    "actual_value": txn["status"],
                    "financial_impact_inr": float(txn["amount_inr"]),
                    "confidence_status": "verified_mismatch",
                    "evidence_refs": [{"type": "payment", "id": txn["payment_id"]}],
                    "recommended_action": "Re-initiate payment and confirm bank settlement.",
                }
            )

    # --- Open Commitments, Credits & Unresponsive Suppliers ---
    for disp in all_disputes:
        if disp.status == "RESOLVED":
            continue
        impact = float((disp.findings or {}).get("financial_impact_inr", 0.0) or 0.0)
        pending_acts = [a for a in disp.actions if a.approval_status == "pending" or a.execution_status == "pending"]
        if pending_acts:
            candidates.append(
                {
                    "fingerprint": f"pending_replacement_or_credit:{disp.id}",
                    "category": "pending_replacement_or_credit",
                    "vendor_id": disp.vendor_id,
                    "po_number": disp.po_number,
                    "invoice_number": disp.invoice_number,
                    "dispute_id": disp.id,
                    "title": f"Pending {pending_acts[0].action_type.replace('_', ' ').title()} ({disp.id})",
                    "description": f"Dispute {disp.id} has an unresolved resolution action ({pending_acts[0].action_type}) worth ₹{impact:,.2f}.",
                    "expected_value": "Completed resolution",
                    "actual_value": disp.status,
                    "financial_impact_inr": impact,
                    "confidence_status": "needs_verification",
                    "evidence_refs": [{"type": "dispute", "id": disp.id}],
                    "recommended_action": "Review evidence and approve credit note or replacement, or follow up with supplier.",
                }
            )
        fup = _as_utc(disp.follow_up_at)
        st_up = (disp.status or "").upper()
        if (st_up in ("AWAITING_SUPPLIER", "AWAITING_CLARIFICATION") and not disp.supplier_response) and (
            (fup and fup < now) or (_as_utc(disp.updated_at) and (now - _as_utc(disp.updated_at)).days >= 2)
        ):
            candidates.append(
                {
                    "fingerprint": f"unresponsive_supplier_dispute:{disp.id}",
                    "category": "unresponsive_supplier_dispute",
                    "vendor_id": disp.vendor_id,
                    "po_number": disp.po_number,
                    "invoice_number": disp.invoice_number,
                    "dispute_id": disp.id,
                    "title": f"Supplier Unresponsive on Dispute {disp.id}",
                    "description": f"No supplier reply logged for {disp.id} past follow-up deadline.",
                    "expected_value": "Supplier response",
                    "actual_value": "No reply received",
                    "financial_impact_inr": impact,
                    "confidence_status": "needs_verification",
                    "evidence_refs": [{"type": "dispute", "id": disp.id}],
                    "recommended_action": "Escalate follow-up message to vendor owner/accounts contact.",
                }
            )

    return candidates


def run_proactive_scan(trigger: str = "manual", now_override: Optional[datetime] = None) -> dict[str, Any]:
    """
    Execute an idempotent proactive scan across PO, SO, GRN, Invoice, Payment, and Dispute tables.
    Avoids duplicate findings via deterministic fingerprints while preserving historical audit records.
    """
    now = now_override or datetime.now(timezone.utc)
    created_cnt = 0
    updated_cnt = 0
    resolved_cnt = 0

    # Sync and summarize payments outside the findings write transaction to avoid nested SQLite locks
    pay_summary = get_reconciliation_summary()

    with get_session() as db:
        scan = ScanRun(trigger=trigger, status="running", started_at=now)
        db.add(scan)
        db.flush()

        candidates = _build_candidate_findings(db, now, pay_summary)
        seen_fps = set()

        for c in candidates:
            fp = c["fingerprint"]
            seen_fps.add(fp)
            sev, score, reason = score_finding_priority(
                c["category"],
                c.get("financial_impact_inr", 0.0),
                c.get("confidence_status", "verified_mismatch"),
            )
            existing = db.query(Finding).filter(Finding.fingerprint == fp).first()
            if existing is None:
                fid = f"FND-{uuid.uuid4().hex[:6].upper()}"
                f = Finding(
                    id=fid,
                    fingerprint=fp,
                    category=c["category"],
                    severity=sev,
                    priority_score=score,
                    priority_reason=reason,
                    vendor_id=c.get("vendor_id"),
                    po_number=c.get("po_number"),
                    so_number=c.get("so_number"),
                    delivery_id=c.get("delivery_id"),
                    invoice_number=c.get("invoice_number"),
                    payment_id=c.get("payment_id"),
                    dispute_id=c.get("dispute_id"),
                    title=c["title"],
                    description=c["description"],
                    expected_value=c.get("expected_value"),
                    actual_value=c.get("actual_value"),
                    financial_impact_inr=float(c.get("financial_impact_inr", 0.0)),
                    confidence_status=c.get("confidence_status", "verified_mismatch"),
                    evidence_refs=c.get("evidence_refs", []),
                    recommended_action=c.get("recommended_action", ""),
                    status="disputed" if c.get("dispute_id") else "open",
                    detected_at=now,
                    updated_at=now,
                )
                db.add(f)
                db.flush()
                db.add(
                    FindingHistory(
                        finding_id=fid,
                        actor="intelligence_engine",
                        event_type="detected",
                        previous_state={},
                        new_state={"severity": sev, "actual_value": c.get("actual_value"), "impact": f.financial_impact_inr},
                        notes=f"Detected via proactive scan ({trigger}).",
                    )
                )
                created_cnt += 1
            else:
                changed = (
                    existing.actual_value != c.get("actual_value")
                    or abs(float(existing.financial_impact_inr) - float(c.get("financial_impact_inr", 0.0))) > 0.01
                    or existing.severity != sev
                    or existing.status == "resolved"
                )
                # Preserve shopkeeper_reported contradictions and manually dismissed items
                if existing.status == "dismissed":
                    continue
                if changed:
                    prev = {
                        "severity": existing.severity,
                        "status": existing.status,
                        "actual_value": existing.actual_value,
                        "impact": existing.financial_impact_inr,
                    }
                    existing.severity = sev
                    existing.priority_score = score
                    existing.priority_reason = reason
                    existing.title = c["title"]
                    existing.description = c["description"]
                    existing.expected_value = c.get("expected_value")
                    existing.actual_value = c.get("actual_value")
                    existing.financial_impact_inr = float(c.get("financial_impact_inr", 0.0))
                    existing.evidence_refs = c.get("evidence_refs", [])
                    existing.recommended_action = c.get("recommended_action", "")
                    if c.get("dispute_id"):
                        existing.dispute_id = c["dispute_id"]
                        existing.status = "disputed"
                    elif existing.status == "resolved":
                        existing.status = "open"
                    existing.updated_at = now
                    db.add(
                        FindingHistory(
                            finding_id=existing.id,
                            actor="intelligence_engine",
                            event_type="reassessed",
                            previous_state=prev,
                            new_state={
                                "severity": existing.severity,
                                "status": existing.status,
                                "actual_value": existing.actual_value,
                                "impact": existing.financial_impact_inr,
                            },
                            notes=f"Updated by proactive scan ({trigger}).",
                        )
                    )
                    updated_cnt += 1

        # Auto-resolve findings whose underlying condition cleared (skip shopkeeper contradictions awaiting review)
        active_findings = db.query(Finding).filter(Finding.status.in_(["open", "in_review", "disputed"])).all()
        for af in active_findings:
            if af.category == "shopkeeper_contradiction":
                if af.dispute_id:
                    disp = db.query(Dispute).filter(Dispute.id == af.dispute_id).first()
                    if disp and disp.status == "RESOLVED":
                        af.status = "resolved"
                        af.updated_at = now
                        resolved_cnt += 1
                continue
            if af.fingerprint not in seen_fps:
                prev = {"status": af.status}
                af.status = "resolved"
                af.updated_at = now
                db.add(
                    FindingHistory(
                        finding_id=af.id,
                        actor="intelligence_engine",
                        event_type="auto_resolved",
                        previous_state=prev,
                        new_state={"status": "resolved"},
                        notes=f"Underlying condition no longer present during scan ({trigger}).",
                    )
                )
                resolved_cnt += 1

        scan.status = "completed"
        scan.findings_created = created_cnt
        scan.findings_updated = updated_cnt
        scan.findings_resolved = resolved_cnt
        scan.completed_at = datetime.now(timezone.utc)
        scan.summary = {"total_active_after_scan": db.query(Finding).filter(Finding.status != "resolved").count()}

    return {
        "trigger": trigger,
        "created": created_cnt,
        "updated": updated_cnt,
        "resolved": resolved_cnt,
    }


def list_findings(
    severity: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    vendor_id: Optional[str] = None,
    invoice_number: Optional[str] = None,
) -> list[dict[str, Any]]:
    with get_session() as db:
        vmap = {v.id: v.name for v in db.query(Vendor).all()}
        q = db.query(Finding)
        if severity:
            q = q.filter(Finding.severity == severity)
        if category:
            q = q.filter(Finding.category == category)
        if status and status != "all":
            q = q.filter(Finding.status == status)
        if vendor_id:
            q = q.filter(Finding.vendor_id == vendor_id)
        if invoice_number:
            q = q.filter(Finding.invoice_number == invoice_number.upper())
        rows = q.order_by(Finding.priority_score.desc(), Finding.updated_at.desc()).all()
        return [serialize_finding(r, vmap) for r in rows]


def add_finding_context(
    finding_id: str,
    note: str,
    contradicts_previous: bool = True,
    actor: str = "shopkeeper",
    evidence_file: Optional[str] = None,
) -> dict[str, Any]:
    """Capture shopkeeper context or contradiction on a finding, preserving original history without overwriting facts."""
    with get_session() as db:
        f = db.query(Finding).filter(Finding.id == finding_id).first()
        if not f:
            raise ValueError(f"Finding {finding_id} not found")
        prev = {"status": f.status, "confidence_status": f.confidence_status}
        if evidence_file:
            refs = list(f.evidence_refs or [])
            refs.append({"type": "shopkeeper_upload", "path": evidence_file})
            f.evidence_refs = refs
        if contradicts_previous:
            f.confidence_status = "shopkeeper_reported"
            f.status = "in_review"
        f.updated_at = datetime.now(timezone.utc)
        db.add(
            FindingHistory(
                finding_id=f.id,
                actor=actor,
                event_type="shopkeeper_context",
                previous_state=prev,
                new_state={"status": f.status, "confidence_status": f.confidence_status, "note": note},
                notes=note,
            )
        )
        db.flush()
        vmap = {v.id: v.name for v in db.query(Vendor).all()}
        return serialize_finding(f, vmap, include_history=True)


def record_transaction_contradiction(
    invoice_number: Optional[str],
    po_number: Optional[str],
    vendor_id: Optional[str],
    statement: str,
    previous_conclusion: str,
    file_path: Optional[str] = None,
    dispute_id: Optional[str] = None,
) -> dict[str, Any]:
    """Create or update a persistent shopkeeper_contradiction Finding + FindingHistory for UI & AI traceability."""
    now = datetime.now(timezone.utc)
    key = invoice_number or po_number or vendor_id or uuid.uuid4().hex[:6]
    fp = f"shopkeeper_contradiction:{key}"
    sev, score, reason = score_finding_priority("shopkeeper_contradiction", 0.0, "shopkeeper_reported")
    with get_session() as db:
        inv = db.query(Invoice).filter(Invoice.invoice_number == invoice_number).first() if invoice_number else None
        existing = db.query(Finding).filter(Finding.fingerprint == fp).first()
        ev_refs: list[dict[str, Any]] = []
        if invoice_number:
            ev_refs.append({"type": "invoice", "id": invoice_number})
        if file_path:
            ev_refs.append({"type": "shopkeeper_upload", "path": file_path})
        if not existing:
            fid = f"FND-{uuid.uuid4().hex[:6].upper()}"
            existing = Finding(
                id=fid,
                fingerprint=fp,
                category="shopkeeper_contradiction",
                severity=sev,
                priority_score=score,
                priority_reason=reason,
                vendor_id=vendor_id or (inv.vendor_id if inv else None),
                po_number=po_number or (inv.po_number if inv else None),
                invoice_number=invoice_number,
                dispute_id=dispute_id,
                title=f"Shopkeeper Contradicted Clean Status on {key}",
                description=f"Shopkeeper reported: {statement}",
                expected_value=previous_conclusion[:120],
                actual_value=statement[:120],
                financial_impact_inr=float(inv.total_amount_inr) if inv else 0.0,
                confidence_status="shopkeeper_reported",
                evidence_refs=ev_refs,
                recommended_action="Collect photo/slip evidence if missing and open a human-approved supplier dispute.",
                status="disputed" if dispute_id else "in_review",
                detected_at=now,
                updated_at=now,
            )
            db.add(existing)
            db.flush()
            db.add(
                FindingHistory(
                    finding_id=fid,
                    actor="shopkeeper",
                    event_type="shopkeeper_context",
                    previous_state={"previous_conclusion": previous_conclusion},
                    new_state={"statement": statement, "status": existing.status},
                    notes=statement,
                )
            )
        else:
            prev = {"actual_value": existing.actual_value, "status": existing.status, "dispute_id": existing.dispute_id}
            existing.actual_value = statement[:120]
            existing.description = f"Shopkeeper reported: {statement}"
            if dispute_id:
                existing.dispute_id = dispute_id
                existing.status = "disputed"
            if file_path:
                existing.evidence_refs = list(existing.evidence_refs or []) + [{"type": "shopkeeper_upload", "path": file_path}]
            existing.updated_at = now
            db.add(
                FindingHistory(
                    finding_id=existing.id,
                    actor="shopkeeper",
                    event_type="shopkeeper_context",
                    previous_state=prev,
                    new_state={"statement": statement, "status": existing.status, "dispute_id": dispute_id},
                    notes=statement,
                )
            )
        db.flush()
        vmap = {v.id: v.name for v in db.query(Vendor).all()}
        return serialize_finding(existing, vmap, include_history=True)


def promote_finding_to_dispute(finding_id: str, extra_notes: str = "", file_path: Optional[str] = None) -> dict[str, Any]:
    """Promote a proactive Finding into a tracked LangGraph Dispute without losing finding traceability."""
    with get_session() as db:
        f = db.query(Finding).filter(Finding.id == finding_id).first()
        if not f:
            raise ValueError(f"Finding {finding_id} not found")
        raw = f"{f.invoice_number or ''} {f.po_number or ''} {f.description} {extra_notes}".strip()
        dispute_id = f.dispute_id
        vendor_id = f.vendor_id

    res = submit_dispute_input(
        raw_input=raw,
        input_format="image" if file_path else "text",
        submitted_by="buyer",
        file_path=file_path,
        dispute_id=dispute_id,
        vendor_id=vendor_id,
        record_chat=False,
    )
    with get_session() as db:
        f = db.query(Finding).filter(Finding.id == finding_id).first()
        if f:
            prev = {"status": f.status, "dispute_id": f.dispute_id}
            f.dispute_id = res["id"]
            f.status = "disputed"
            f.updated_at = datetime.now(timezone.utc)
            db.add(
                FindingHistory(
                    finding_id=f.id,
                    actor="shopkeeper",
                    event_type="status_change",
                    previous_state=prev,
                    new_state={"status": "disputed", "dispute_id": res["id"]},
                    notes=f"Promoted finding to Dispute {res['id']}.",
                )
            )
    return res


def get_intelligence_summary() -> dict[str, Any]:
    """Build proactive Overview summary: attention-required items, severity counts, KPIs, and last scan status."""
    with get_session() as db:
        vendors = db.query(Vendor).all()
        vmap = {v.id: v.name for v in vendors}
        total_purchases = round(sum(float(p.total_amount_inr) for p in db.query(PurchaseOrder).all()), 2)
        open_findings = (
            db.query(Finding)
            .filter(Finding.status != "resolved", Finding.status != "dismissed")
            .order_by(Finding.priority_score.desc(), Finding.updated_at.desc())
            .all()
        )
        open_disputes = db.query(Dispute).filter(Dispute.status != "RESOLVED").count()
        last_scan = db.query(ScanRun).order_by(ScanRun.id.desc()).first()

        sev_counts = {"Critical": 0, "High": 0, "Medium": 0, "Low": 0}
        grouped: dict[str, dict[str, Any]] = {}
        txns_needing_attention = set()
        for f in open_findings:
            sev_counts[f.severity] = sev_counts.get(f.severity, 0) + 1
            if f.invoice_number:
                txns_needing_attention.add(f.invoice_number)
            elif f.po_number:
                txns_needing_attention.add(f.po_number)
            g = grouped.setdefault(
                f.category,
                {
                    "category": f.category,
                    "severity": f.severity,
                    "count": 0,
                    "total_impact_inr": 0.0,
                    "sample_finding_id": f.id,
                    "sample_title": f.title,
                    "invoice_numbers": [],
                },
            )
            g["count"] += 1
            g["total_impact_inr"] = round(g["total_impact_inr"] + float(f.financial_impact_inr or 0.0), 2)
            if f.invoice_number and f.invoice_number not in g["invoice_numbers"]:
                g["invoice_numbers"].append(f.invoice_number)

        serialized_open = [serialize_finding(f, vmap) for f in open_findings]

    pay_sum = get_reconciliation_summary()
    pk = pay_sum.get("kpis", {})

    return {
        "kpis": {
            "total_purchases_inr": total_purchases,
            "total_invoiced_inr": pk.get("total_invoiced_inr", 0.0),
            "total_paid_inr": pk.get("total_paid_inr", 0.0),
            "total_outstanding_inr": pk.get("total_outstanding_inr", 0.0),
            "transactions_requiring_attention": len(txns_needing_attention),
            "open_findings": len(serialized_open),
            "open_disputes": open_disputes,
            "unallocated_payments": pk.get("unmatched_transactions", 0),
        },
        "severity_counts": sev_counts,
        "attention_groups": sorted(grouped.values(), key=lambda x: (-x["total_impact_inr"], -x["count"])),
        "findings": serialized_open,
        "last_scan": (
            {
                "id": last_scan.id,
                "trigger": last_scan.trigger,
                "status": last_scan.status,
                "findings_created": last_scan.findings_created,
                "findings_updated": last_scan.findings_updated,
                "findings_resolved": last_scan.findings_resolved,
                "completed_at": last_scan.completed_at.isoformat() if last_scan.completed_at else None,
            }
            if last_scan
            else None
        ),
    }
