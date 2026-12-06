"""Flask Blueprint APIs for Payment Ingestion, Allocation, Reconciliation, and Agent Q&A."""

from __future__ import annotations

import uuid
from pathlib import Path

from flask import Blueprint, jsonify, request
from werkzeug.utils import secure_filename

from app.config import settings
from app.db.database import get_session, init_db
from app.db.seed import seed_database
from app.payments.reconciler import (
    allocate_payment_explicit,
    answer_payment_question,
    confirm_allocation,
    get_reconciliation_summary,
    ingest_bank_statement,
    ingest_payment_receipt,
    reconcile_all_invoices,
    record_manual_payment,
)

payments_bp = Blueprint("payments", __name__, url_prefix="/api/payments")


def _ensure_ready() -> None:
    init_db()
    seed_database(force_reset=False)


def _save_payment_upload(file_storage) -> str:
    safe = secure_filename(file_storage.filename or "payment_upload.bin")
    dest = settings.upload_dir / f"pay_{uuid.uuid4().hex[:8]}_{safe}"
    file_storage.save(str(dest))
    return str(dest)


def _resolve_safe_path(raw_path: str | None) -> str | None:
    if not raw_path:
        return None
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = (settings.base_dir / candidate).resolve()
    else:
        candidate = candidate.resolve()
    allowed_roots = [settings.upload_dir.resolve(), (settings.sample_dir / "files").resolve()]
    for root in allowed_roots:
        if candidate == root or root in candidate.parents:
            return str(candidate) if candidate.exists() else None
    return None


@payments_bp.route("/summary", methods=["GET"])
def payment_summary():
    _ensure_ready()
    return jsonify(get_reconciliation_summary())


@payments_bp.route("/transactions", methods=["GET"])
def list_transactions():
    _ensure_ready()
    summary = get_reconciliation_summary()
    return jsonify(
        {
            "transactions": summary["transactions"],
            "unmatched_payments": summary["unmatched_payments"],
            "duplicate_alerts": summary["duplicate_alerts"],
        }
    )


@payments_bp.route("/invoices", methods=["GET"])
def list_invoice_statuses():
    _ensure_ready()
    summary = get_reconciliation_summary()
    return jsonify(
        {
            "kpis": summary["kpis"],
            "invoices": summary["invoices"],
            "uncertain_allocations": summary["uncertain_allocations"],
            "discrepancies": summary["discrepancies"],
        }
    )


@payments_bp.route("/upload-receipt", methods=["POST"])
def upload_receipt():
    _ensure_ready()
    vendor_hint = None
    invoice_hint = None
    source_fmt = None
    if request.content_type and "multipart/form-data" in request.content_type:
        uploaded = request.files.get("file")
        sample_file = request.form.get("sample_file")
        vendor_hint = request.form.get("vendor_id") or None
        invoice_hint = request.form.get("invoice_number") or None
        source_fmt = request.form.get("source_format") or None
        if uploaded and uploaded.filename:
            file_path = _save_payment_upload(uploaded)
        elif sample_file:
            file_path = _resolve_safe_path(f"sample_data/files/{Path(sample_file).name}")
        else:
            return jsonify({"error": "Receipt file is required"}), 400
    else:
        data = request.get_json(force=True) or {}
        sample_file = data.get("sample_file")
        raw_fp = f"sample_data/files/{Path(sample_file).name}" if sample_file else data.get("file_path")
        file_path = _resolve_safe_path(raw_fp)
        vendor_hint = data.get("vendor_id")
        invoice_hint = data.get("invoice_number")
        source_fmt = data.get("source_format")

    if not file_path:
        return jsonify({"error": "Invalid or missing receipt file path"}), 400

    res = ingest_payment_receipt(
        file_path=file_path,
        source_format=source_fmt,
        vendor_id_hint=vendor_hint,
        invoice_number_hint=invoice_hint,
    )
    from app.intelligence.scheduler import run_serialized_scan

    run_serialized_scan(trigger="upload")
    code = 200 if res.get("status") == "duplicate_upload" else 201
    return jsonify(res), code


@payments_bp.route("/upload-statement", methods=["POST"])
def upload_statement():
    _ensure_ready()
    if request.content_type and "multipart/form-data" in request.content_type:
        uploaded = request.files.get("file")
        sample_file = request.form.get("sample_file")
        if uploaded and uploaded.filename:
            file_path = _save_payment_upload(uploaded)
        elif sample_file:
            file_path = _resolve_safe_path(f"sample_data/files/{Path(sample_file).name}")
        else:
            return jsonify({"error": "CSV or XLSX statement file is required"}), 400
    else:
        data = request.get_json(force=True) or {}
        sample_file = data.get("sample_file")
        raw_fp = f"sample_data/files/{Path(sample_file).name}" if sample_file else data.get("file_path")
        file_path = _resolve_safe_path(raw_fp)

    if not file_path:
        return jsonify({"error": "Invalid or missing bank statement file path"}), 400

    try:
        res = ingest_bank_statement(file_path)
        from app.intelligence.scheduler import run_serialized_scan

        run_serialized_scan(trigger="upload")
        code = 200 if res.get("status") == "duplicate_statement" else 201
        return jsonify(res), code
    except NotImplementedError as exc:
        return jsonify({"error": str(exc)}), 501
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@payments_bp.route("/manual", methods=["POST"])
def manual_payment():
    _ensure_ready()
    data = request.get_json(force=True) or {}
    try:
        res = record_manual_payment(
            vendor_id=data.get("vendor_id", ""),
            amount_inr=data.get("amount_inr"),
            payment_date=data.get("payment_date"),
            method=data.get("method", "UPI"),
            utr_reference=data.get("utr_reference") or None,
            invoice_number=data.get("invoice_number") or None,
            notes=data.get("notes", ""),
            evidence_verified=bool(data.get("evidence_verified", True)),
            source_type=data.get("source_type", "manual_entry"),
            actor=data.get("actor", "shopkeeper"),
        )
        return jsonify(res), 201
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@payments_bp.route("/allocate", methods=["POST"])
def allocate_payment():
    _ensure_ready()
    data = request.get_json(force=True) or {}
    payment_id = data.get("payment_id")
    allocations = data.get("allocations") or []
    if not payment_id or not allocations:
        return jsonify({"error": "payment_id and allocations list are required"}), 400
    try:
        res = allocate_payment_explicit(
            payment_id=payment_id,
            allocations=allocations,
            replace_existing=bool(data.get("replace_existing", False)),
            actor=data.get("actor", "shopkeeper"),
        )
        return jsonify(res)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@payments_bp.route("/allocations/<int:alloc_id>/confirm", methods=["POST"])
def confirm_payment_allocation(alloc_id: int):
    _ensure_ready()
    data = request.get_json(force=True) or {}
    try:
        res = confirm_allocation(
            allocation_id=alloc_id,
            decision=data.get("decision", "approve"),
            actor=data.get("actor", "shopkeeper"),
            new_invoice_number=data.get("new_invoice_number"),
            new_amount_inr=data.get("new_amount_inr"),
        )
        return jsonify(res)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@payments_bp.route("/reconcile", methods=["POST"])
def run_reconcile():
    _ensure_ready()
    with get_session() as db:
        reconcile_all_invoices(db)
    from app.intelligence.scheduler import run_serialized_scan

    run_serialized_scan(trigger="reconcile")
    return jsonify(get_reconciliation_summary())


@payments_bp.route("/ask", methods=["POST"])
def ask_payment_agent():
    _ensure_ready()
    data = request.get_json(force=True) or {}
    question = data.get("question", "")
    return jsonify(answer_payment_question(question))
