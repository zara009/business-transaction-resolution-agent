"""Continuous 7-Stage Transaction Lifecycle builder (PO -> SO -> GRN -> Invoice -> Payment -> Reconciliation -> Resolution)."""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.db.models import (
    DeliveryRecord,
    Dispute,
    Finding,
    Invoice,
    PaymentAllocation,
    PaymentTransaction,
    PurchaseOrder,
    SupplierOrder,
    Vendor,
)


def _invoice_paid_breakdown(db: Session, invoice_number: str) -> tuple[float, list[dict]]:
    allocs = (
        db.query(PaymentAllocation)
        .filter(PaymentAllocation.invoice_number == invoice_number)
        .all()
    )
    paid = 0.0
    items: list[dict] = []
    for a in allocs:
        p = db.query(PaymentTransaction).filter(PaymentTransaction.payment_id == a.payment_id).first()
        if not p:
            continue
        is_countable = (
            a.status == "confirmed"
            and bool(p.evidence_verified)
            and not bool(p.is_duplicate)
            and (p.status or "").lower() in ("successful", "completed")
        )
        if is_countable:
            paid += float(a.allocated_amount_inr)
        items.append(
            {
                "payment_id": p.payment_id,
                "amount_inr": round(float(a.allocated_amount_inr), 2),
                "total_payment_inr": round(float(p.amount_inr), 2),
                "method": p.method,
                "utr_reference": p.utr_reference,
                "status": p.status,
                "is_duplicate": bool(p.is_duplicate),
                "evidence_verified": bool(p.evidence_verified),
                "allocation_status": a.status,
                "paid_at": p.paid_at.isoformat() if p.paid_at else None,
            }
        )
    return round(paid, 2), items


def build_transaction_lifecycle(
    db: Session,
    invoice_number: Optional[str] = None,
    po_number: Optional[str] = None,
) -> list[dict]:
    """
    Build independent lifecycle stage statuses for each transaction without conflating
    order confirmation, three-way goods/invoice matching, payment verification, or dispute resolution.
    """
    vendors = {v.id: v for v in db.query(Vendor).all()}
    q = db.query(Invoice)
    if invoice_number:
        q = q.filter(Invoice.invoice_number == invoice_number.upper())
    elif po_number:
        q = q.filter(Invoice.po_number == po_number.upper())

    invoices = q.order_by(Invoice.invoice_number.asc()).all()
    seen_pos = set()
    rows: list[dict] = []

    for idx, inv in enumerate(invoices):
        po = db.query(PurchaseOrder).filter(PurchaseOrder.po_number == inv.po_number).first() if inv.po_number else None
        if po:
            seen_pos.add(po.po_number)
        so = db.query(SupplierOrder).filter(SupplierOrder.po_number == inv.po_number).first() if inv.po_number else None
        delivs = db.query(DeliveryRecord).filter(DeliveryRecord.invoice_number == inv.invoice_number).all()
        if not delivs and po:
            delivs = db.query(DeliveryRecord).filter(DeliveryRecord.po_number == po.po_number).all()

        paid_inr, pay_items = _invoice_paid_breakdown(db, inv.invoice_number)
        outstanding_inr = round(float(inv.total_amount_inr) - paid_inr, 2)
        disps = (
            db.query(Dispute)
            .filter(Dispute.invoice_number == inv.invoice_number)
            .order_by(Dispute.created_at.desc())
            .all()
        )
        open_findings = (
            db.query(Finding)
            .filter(Finding.invoice_number == inv.invoice_number, Finding.status != "resolved")
            .order_by(Finding.priority_score.desc())
            .all()
        )

        # Stage 1: PO
        po_stage = {
            "status": "issued" if po else "missing_po",
            "po_number": po.po_number if po else None,
            "ordered_qty": po.ordered_qty if po else None,
            "agreed_unit_price_inr": po.agreed_unit_price_inr if po else None,
            "total_amount_inr": po.total_amount_inr if po else None,
        }

        # Stage 2: Supplier Order Confirmation (PO vs SO)
        if not so:
            so_stage = {"status": "missing_so", "so_number": None, "note": "No supplier order confirmation recorded."}
        else:
            variance = bool(
                po
                and (
                    so.product_sku != po.product_sku
                    or abs(float(so.confirmed_qty) - float(po.ordered_qty)) > 0.01
                    or abs(float(so.confirmed_unit_price_inr) - float(po.agreed_unit_price_inr)) > 0.01
                )
            )
            so_stage = {
                "status": "variance" if variance else so.confirmation_status,
                "so_number": so.so_number,
                "confirmed_qty": so.confirmed_qty,
                "confirmed_unit_price_inr": so.confirmed_unit_price_inr,
                "delivery_terms": so.delivery_terms,
                "notes": so.notes,
            }

        # Stage 3: Goods Receipt (never assume received if missing)
        delivered_qty = sum(float(d.delivered_qty) for d in delivs) if delivs else None
        if not delivs:
            grn_stage = {"status": "missing_grn", "delivered_qty": None, "records": []}
        else:
            has_issue = any((d.condition or "").lower() in ("damaged", "partial", "wrong_product", "rejected", "unreadable") for d in delivs)
            shortage = bool(po and delivered_qty is not None and delivered_qty < float(po.ordered_qty) - 0.01)
            grn_stage = {
                "status": "discrepancy" if (has_issue or shortage) else "received",
                "delivered_qty": delivered_qty,
                "records": [
                    {
                        "delivery_id": d.delivery_id,
                        "delivered_qty": d.delivered_qty,
                        "condition": d.condition,
                        "signed_by": d.signed_by,
                        "notes": d.notes,
                    }
                    for d in delivs
                ],
            }

        # Stage 4: Invoice vs PO & Arithmetic
        calc_expected = round(float(inv.invoiced_qty) * float(inv.unit_price_inr) + float(inv.tax_amount_inr or 0) - float(inv.discount_inr or 0) + float(inv.other_charges_inr or 0), 2)
        calc_mismatch = abs(calc_expected - float(inv.total_amount_inr)) > 1.0
        po_mismatch = bool(
            po
            and (
                abs(float(inv.invoiced_qty) - float(po.ordered_qty)) > 0.01
                or abs(float(inv.unit_price_inr) - float(po.agreed_unit_price_inr)) > 0.5
            )
        )
        inv_stage = {
            "status": "duplicate" if inv.is_duplicate else ("discrepancy" if (calc_mismatch or po_mismatch) else inv.status),
            "invoice_number": inv.invoice_number,
            "invoiced_qty": inv.invoiced_qty,
            "unit_price_inr": inv.unit_price_inr,
            "tax_amount_inr": inv.tax_amount_inr or 0.0,
            "discount_inr": inv.discount_inr or 0.0,
            "other_charges_inr": inv.other_charges_inr or 0.0,
            "total_amount_inr": inv.total_amount_inr,
            "due_date": inv.due_date.isoformat() if inv.due_date else None,
            "is_duplicate": bool(inv.is_duplicate),
            "pdf_path": inv.pdf_path,
        }

        # Stage 5: Payment (strictly independent of 3-way match)
        if outstanding_inr < -0.01:
            pay_stat = "OVERPAID"
        elif paid_inr <= 0:
            pay_stat = "UNPAID"
        elif outstanding_inr > 0.01:
            pay_stat = "PARTIALLY_PAID"
        else:
            pay_stat = "PAID"
        pay_stage = {
            "status": pay_stat,
            "paid_inr": paid_inr,
            "outstanding_inr": outstanding_inr,
            "payments": pay_items,
        }

        # Stage 6: Proactive Reconciliation Findings
        recon_status = "clean"
        if open_findings:
            severities = [f.severity for f in open_findings]
            if "Critical" in severities:
                recon_status = "critical_risk"
            elif "High" in severities:
                recon_status = "attention_required"
            else:
                recon_status = "review_needed"
        recon_stage = {
            "status": recon_status,
            "open_finding_count": len(open_findings),
            "finding_ids": [f.id for f in open_findings],
        }

        # Stage 7: Resolution / Dispute
        if not disps:
            res_stage = {"status": "none_needed" if recon_status == "clean" else "pending_action", "disputes": []}
        else:
            latest = disps[0]
            res_stage = {
                "status": latest.status,
                "dispute_id": latest.id,
                "disputes": [{"id": d.id, "status": d.status, "category": d.category} for d in disps],
            }

        vendor = vendors.get(inv.vendor_id)
        rows.append(
            {
                "txn_id": f"TXN-{1001 + idx}",
                "vendor_id": inv.vendor_id,
                "vendor_name": vendor.name if vendor else inv.vendor_id,
                "product_sku": inv.product_sku,
                "product_name": inv.raw_product_name,
                "po_number": po.po_number if po else None,
                "so_number": so.so_number if so else None,
                "invoice_number": inv.invoice_number,
                "amount_inr": round(float(inv.total_amount_inr), 2),
                "paid_inr": paid_inr,
                "outstanding_inr": outstanding_inr,
                "due_date": inv.due_date.isoformat() if inv.due_date else None,
                "stages": {
                    "purchase_order": po_stage,
                    "supplier_order": so_stage,
                    "goods_receipt": grn_stage,
                    "invoice": inv_stage,
                    "payment": pay_stage,
                    "reconciliation": recon_stage,
                    "resolution": res_stage,
                },
            }
        )

    # Include POs that don't yet have an Invoice (if unfiltered or filtering by PO)
    if not invoice_number:
        po_q = db.query(PurchaseOrder)
        if po_number:
            po_q = po_q.filter(PurchaseOrder.po_number == po_number.upper())
        for po in po_q.all():
            if po.po_number in seen_pos:
                continue
            so = db.query(SupplierOrder).filter(SupplierOrder.po_number == po.po_number).first()
            delivs = db.query(DeliveryRecord).filter(DeliveryRecord.po_number == po.po_number).all()
            vendor = vendors.get(po.vendor_id)
            rows.append(
                {
                    "txn_id": f"PO-{po.po_number}",
                    "vendor_id": po.vendor_id,
                    "vendor_name": vendor.name if vendor else po.vendor_id,
                    "product_sku": po.product_sku,
                    "product_name": po.raw_product_name,
                    "po_number": po.po_number,
                    "so_number": so.so_number if so else None,
                    "invoice_number": None,
                    "amount_inr": round(float(po.total_amount_inr), 2),
                    "paid_inr": 0.0,
                    "outstanding_inr": 0.0,
                    "due_date": None,
                    "stages": {
                        "purchase_order": {"status": "issued", "po_number": po.po_number, "ordered_qty": po.ordered_qty, "total_amount_inr": po.total_amount_inr},
                        "supplier_order": {"status": so.confirmation_status if so else "missing_so", "so_number": so.so_number if so else None},
                        "goods_receipt": {"status": "received" if delivs else "missing_grn", "delivered_qty": sum(d.delivered_qty for d in delivs) if delivs else None},
                        "invoice": {"status": "awaiting_invoice"},
                        "payment": {"status": "UNPAID", "paid_inr": 0.0, "outstanding_inr": 0.0, "payments": []},
                        "reconciliation": {"status": "clean" if so and so.confirmation_status == "confirmed" else "review_needed", "open_finding_count": 0, "finding_ids": []},
                        "resolution": {"status": "none_needed", "disputes": []},
                    },
                }
            )
    return rows
