"""Flask Blueprint APIs for Proactive Transaction Intelligence, Lifecycle, Sales Orders & Dispute Transitions."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import Blueprint, jsonify, request
from werkzeug.utils import secure_filename

from app.agent.graph import serialize_dispute
from app.config import settings
from app.db.database import get_session, init_db
from app.db.models import (
    AuditLog,
    Dispute,
    Finding,
    Invoice,
    Product,
    PurchaseOrder,
    ScanRun,
    ShopProfile,
    SupplierOrder,
    Vendor,
)
from app.db.seed import seed_database
from app.intelligence.lifecycle import build_transaction_lifecycle
from app.intelligence.scanner import (
    add_finding_context,
    get_intelligence_summary,
    list_findings,
    promote_finding_to_dispute,
    serialize_finding,
)
from app.intelligence.scheduler import run_serialized_scan
from app.payments.reconciler import get_reconciliation_summary

intelligence_bp = Blueprint("intelligence", __name__)

ALLOWED_DISPUTE_TRANSITIONS = {
    "OPEN",
    "AWAITING_SHOPKEEPER",
    "AWAITING_SUPPLIER",
    "AWAITING_APPROVAL",
    "AWAITING_CLARIFICATION",
    "UNDER_REVIEW",
    "RESOLUTION_PROPOSED",
    "ON_HOLD",
    "ESCALATED",
    "RESOLVED",
    "REJECTED",
}


def _ensure_ready(auto_scan: bool = False) -> None:
    init_db()
    seed_database(force_reset=False)
    if auto_scan:
        with get_session() as db:
            has_scan = db.query(ScanRun).count() > 0
        if not has_scan:
            run_serialized_scan(trigger="startup")


def _save_upload(file_storage) -> str:
    safe = secure_filename(file_storage.filename or "evidence.bin")
    dest = settings.upload_dir / f"intel_{uuid.uuid4().hex[:8]}_{safe}"
    file_storage.save(str(dest))
    return str(dest)


@intelligence_bp.route("/api/intelligence/summary", methods=["GET"])
def intelligence_summary():
    _ensure_ready(auto_scan=True)
    return jsonify(get_intelligence_summary())


@intelligence_bp.route("/api/intelligence/findings", methods=["GET"])
def intelligence_findings():
    _ensure_ready(auto_scan=True)
    rows = list_findings(
        severity=request.args.get("severity") or None,
        category=request.args.get("category") or None,
        status=request.args.get("status") or None,
        vendor_id=request.args.get("vendor_id") or None,
        invoice_number=request.args.get("invoice_number") or None,
    )
    return jsonify({"findings": rows})


@intelligence_bp.route("/api/intelligence/findings/<finding_id>", methods=["GET"])
def intelligence_finding_detail(finding_id: str):
    _ensure_ready(auto_scan=True)
    with get_session() as db:
        f = db.query(Finding).filter(Finding.id == finding_id).first()
        if not f:
            return jsonify({"error": f"Finding {finding_id} not found"}), 404
        vmap = {v.id: v.name for v in db.query(Vendor).all()}
        return jsonify(serialize_finding(f, vmap, include_history=True))


@intelligence_bp.route("/api/intelligence/scan", methods=["POST"])
def trigger_scan():
    _ensure_ready(auto_scan=False)
    data = request.get_json(silent=True) or {}
    trigger = str(data.get("trigger") or "manual")
    stats = run_serialized_scan(trigger=trigger)
    summary = get_intelligence_summary()
    return jsonify({"scan": stats, **summary})


@intelligence_bp.route("/api/intelligence/findings/<finding_id>/context", methods=["POST"])
def add_context_to_finding(finding_id: str):
    _ensure_ready(auto_scan=False)
    if request.content_type and "multipart/form-data" in request.content_type:
        note = request.form.get("note", "").strip()
        contradicts = request.form.get("contradicts_previous", "true").lower() == "true"
        actor = request.form.get("actor", "shopkeeper")
        uploaded = request.files.get("file")
        file_path = _save_upload(uploaded) if uploaded and uploaded.filename else None
    else:
        data = request.get_json(force=True) or {}
        note = str(data.get("note") or "").strip()
        contradicts = bool(data.get("contradicts_previous", True))
        actor = str(data.get("actor") or "shopkeeper")
        file_path = None
    if not note:
        return jsonify({"error": "note is required"}), 400
    try:
        res = add_finding_context(
            finding_id=finding_id,
            note=note,
            contradicts_previous=contradicts,
            actor=actor,
            evidence_file=file_path,
        )
        return jsonify(res)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 404


@intelligence_bp.route("/api/intelligence/findings/<finding_id>/create-dispute", methods=["POST"])
def create_dispute_from_finding(finding_id: str):
    _ensure_ready(auto_scan=False)
    data = request.get_json(silent=True) or {}
    try:
        disp = promote_finding_to_dispute(finding_id, extra_notes=str(data.get("notes") or ""))
        run_serialized_scan(trigger="mutation")
        return jsonify(disp), 201
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 404


@intelligence_bp.route("/api/intelligence/lifecycle", methods=["GET"])
def intelligence_lifecycle():
    _ensure_ready(auto_scan=True)
    with get_session() as db:
        rows = build_transaction_lifecycle(
            db,
            invoice_number=request.args.get("invoice_number") or None,
            po_number=request.args.get("po_number") or None,
        )
    return jsonify({"transactions": rows})


@intelligence_bp.route("/api/intelligence/vendors/<vendor_id>", methods=["GET"])
def vendor_intelligence(vendor_id: str):
    _ensure_ready(auto_scan=True)
    pay_summary = get_reconciliation_summary()
    with get_session() as db:
        v = db.query(Vendor).filter(Vendor.id == vendor_id).first()
        if not v:
            return jsonify({"error": "Vendor not found"}), 404
        pos = db.query(PurchaseOrder).filter(PurchaseOrder.vendor_id == vendor_id).all()
        invs = db.query(Invoice).filter(Invoice.vendor_id == vendor_id).all()
        findings = (
            db.query(Finding)
            .filter(Finding.vendor_id == vendor_id, Finding.status != "resolved")
            .order_by(Finding.priority_score.desc())
            .all()
        )
        disputes = db.query(Dispute).filter(Dispute.vendor_id == vendor_id).all()
        cat_counts: dict[str, int] = {}
        for f in findings:
            cat_counts[f.category] = cat_counts.get(f.category, 0) + 1
        v_pay_invs = [r for r in pay_summary.get("invoices", []) if r.get("vendor_id") == vendor_id]
        total_paid = round(sum(float(r.get("successful_paid_inr", 0.0)) for r in v_pay_invs), 2)
        outstanding = round(sum(max(0.0, float(r.get("outstanding_inr", 0.0))) for r in v_pay_invs), 2)
        pending_credits = round(
            sum(
                float((d.findings or {}).get("financial_impact_inr", 0.0) or 0.0)
                for d in disputes
                if d.status != "RESOLVED"
            ),
            2,
        )
        return jsonify(
            {
                "vendor_id": v.id,
                "vendor_name": v.name,
                "total_purchases_inr": round(sum(float(p.total_amount_inr) for p in pos), 2),
                "total_invoiced_inr": round(sum(float(i.total_amount_inr) for i in invs), 2),
                "total_paid_inr": total_paid,
                "outstanding_balance_inr": outstanding,
                "pending_credits_inr": pending_credits,
                "unresolved_findings_count": len(findings),
                "open_disputes_count": sum(1 for d in disputes if d.status != "RESOLVED"),
                "recurring_discrepancies": cat_counts if len(invs) >= 2 else {},
                "insufficient_history_note": None if len(invs) >= 2 else "Insufficient historical invoices for recurring pattern analysis.",
                "findings": [serialize_finding(f, {v.id: v.name}) for f in findings],
            }
        )


@intelligence_bp.route("/api/sales-orders", methods=["GET", "POST"])
def sales_orders_endpoint():
    _ensure_ready(auto_scan=False)
    if request.method == "POST":
        data = request.get_json(force=True) or {}
        po_number = (data.get("po_number") or "").strip().upper() or None
        vendor_id = (data.get("vendor_id") or "").strip()
        product_sku = (data.get("product_sku") or "").strip().upper()
        so_num = (data.get("so_number") or f"SO-{uuid.uuid4().hex[:4].upper()}").upper()
        with get_session() as db:
            shop = db.query(ShopProfile).first()
            po = db.query(PurchaseOrder).filter(PurchaseOrder.po_number == po_number).first() if po_number else None
            if po:
                vendor_id = vendor_id or po.vendor_id
                product_sku = product_sku or po.product_sku
            if not vendor_id or not db.query(Product).filter(Product.sku == product_sku).first():
                return jsonify({"error": "Valid vendor_id (or po_number) and product_sku are required"}), 400
            so = SupplierOrder(
                so_number=so_num,
                po_number=po.po_number if po else po_number,
                shop_id=shop.id if shop else "SHOP-SRI",
                vendor_id=vendor_id,
                product_sku=product_sku,
                confirmed_qty=float(data.get("confirmed_qty", po.ordered_qty if po else 10)),
                confirmed_unit_price_inr=float(data.get("confirmed_unit_price_inr", po.agreed_unit_price_inr if po else 100.0)),
                discount_inr=float(data.get("discount_inr", 0.0)),
                delivery_terms=data.get("delivery_terms") or "Standard",
                confirmation_status=str(data.get("confirmation_status") or "confirmed").lower(),
                notes=data.get("notes"),
            )
            db.merge(so)
        run_serialized_scan(trigger="mutation")
        return jsonify({"so_number": so_num, "po_number": po_number, "confirmation_status": so.confirmation_status}), 201

    with get_session() as db:
        vendors = {v.id: v.name for v in db.query(Vendor).all()}
        pos = {p.po_number: p for p in db.query(PurchaseOrder).all()}
        sos = db.query(SupplierOrder).order_by(SupplierOrder.so_number.asc()).all()
        items = []
        for s in sos:
            po = pos.get(s.po_number)
            qty_diff = round(float(s.confirmed_qty) - float(po.ordered_qty), 2) if po else 0.0
            price_diff = round(float(s.confirmed_unit_price_inr) - float(po.agreed_unit_price_inr), 2) if po else 0.0
            items.append(
                {
                    "so_number": s.so_number,
                    "po_number": s.po_number,
                    "vendor_id": s.vendor_id,
                    "vendor_name": vendors.get(s.vendor_id, s.vendor_id),
                    "product_sku": s.product_sku,
                    "confirmed_qty": s.confirmed_qty,
                    "po_qty": po.ordered_qty if po else None,
                    "qty_diff": qty_diff,
                    "confirmed_unit_price_inr": s.confirmed_unit_price_inr,
                    "po_unit_price_inr": po.agreed_unit_price_inr if po else None,
                    "price_diff": price_diff,
                    "delivery_terms": s.delivery_terms,
                    "confirmation_status": s.confirmation_status,
                    "notes": s.notes,
                }
            )
        return jsonify({"sales_orders": items})


@intelligence_bp.route("/api/disputes/<dispute_id>/supplier-response", methods=["POST"])
def record_supplier_response(dispute_id: str):
    _ensure_ready(auto_scan=False)
    data = request.get_json(force=True) or {}
    response_text = str(data.get("supplier_response") or "").strip()
    if not response_text:
        return jsonify({"error": "supplier_response is required"}), 400
    next_status = str(data.get("next_status") or "UNDER_REVIEW").upper()
    if next_status not in ALLOWED_DISPUTE_TRANSITIONS:
        next_status = "UNDER_REVIEW"
    follow_days = data.get("follow_up_days")

    with get_session() as db:
        disp = db.query(Dispute).filter(Dispute.id == dispute_id).first()
        if not disp:
            return jsonify({"error": f"Dispute {dispute_id} not found"}), 404
        disp.supplier_response = response_text
        disp.status = next_status
        if follow_days is not None:
            disp.follow_up_at = datetime.now(timezone.utc) + timedelta(days=int(follow_days))
        db.add(
            AuditLog(
                dispute_id=dispute_id,
                step_name="supplier_response",
                actor="supplier",
                decision=next_status,
                details={"response": response_text},
            )
        )
    run_serialized_scan(trigger="mutation")
    return jsonify(serialize_dispute(dispute_id))


@intelligence_bp.route("/api/disputes/<dispute_id>/transition", methods=["POST"])
def transition_dispute_status(dispute_id: str):
    _ensure_ready(auto_scan=False)
    data = request.get_json(force=True) or {}
    target = str(data.get("status") or "").strip().upper()
    if target not in ALLOWED_DISPUTE_TRANSITIONS:
        return jsonify({"error": f"Invalid status '{target}'"}), 400
    notes = str(data.get("notes") or "").strip()
    follow_days = data.get("follow_up_days")

    with get_session() as db:
        disp = db.query(Dispute).filter(Dispute.id == dispute_id).first()
        if not disp:
            return jsonify({"error": f"Dispute {dispute_id} not found"}), 404
        prev = disp.status
        disp.status = target
        if notes:
            disp.shopkeeper_notes = notes
        if follow_days is not None:
            disp.follow_up_at = datetime.now(timezone.utc) + timedelta(days=int(follow_days))
        if target == "RESOLVED":
            disp.resolution_date = datetime.now(timezone.utc)
        db.add(
            AuditLog(
                dispute_id=dispute_id,
                step_name="status_transition",
                actor=str(data.get("actor") or "shopkeeper"),
                decision=f"{prev} -> {target}",
                details={"notes": notes},
            )
        )
    run_serialized_scan(trigger="mutation")
    return jsonify(serialize_dispute(dispute_id))
