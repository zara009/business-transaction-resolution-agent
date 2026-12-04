"""Flask REST API & UI server for the Business Transaction Resolution Agent."""

from __future__ import annotations

import uuid
from pathlib import Path

from flask import Flask, jsonify, render_template, request
from flask_cors import CORS
from werkzeug.utils import secure_filename

from app.agent.graph import process_approval, serialize_dispute, submit_dispute_input
from app.agent.llm import is_ollama_available
from app.config import settings
from app.db.database import get_session, init_db
from app.db.models import (
    DeliveryRecord,
    Dispute,
    Invoice,
    Party,
    PaymentTransaction,
    Product,
    PurchaseOrder,
    SupplierAgreement,
)
from app.db.seed import seed_database
from sample_data.generate_fixtures import generate_all_fixtures

app = Flask(__name__, template_folder="templates")
CORS(app)


def _ensure_bootstrapped() -> None:
    init_db()
    seed_database(force_reset=False)
    generate_all_fixtures()


@app.route("/")
def index():
    _ensure_bootstrapped()
    return render_template("index.html")


@app.route("/api/health")
def health():
    _ensure_bootstrapped()
    ollama_up = is_ollama_available()
    return jsonify(
        {
            "status": "ok",
            "llm_mode": f"ollama ({settings.ollama_model})" if ollama_up else "local_nlp_engine (offline-ready)",
            "ollama_reachable": ollama_up,
            "ocr_engine": "RapidOCR (ONNX PP-OCRv4)",
            "matching_engine": "RapidFuzz + Char-Ngram TF-IDF + Tamil Glossary",
            "orchestrator": "LangGraph StateGraph",
        }
    )


@app.route("/api/records")
def get_records():
    _ensure_bootstrapped()
    with get_session() as db:
        return jsonify(
            {
                "parties": [
                    {
                        "id": p.id,
                        "name": p.name,
                        "role": p.role,
                        "phone": p.phone,
                        "preferred_language": p.preferred_language,
                        "city": p.city,
                    }
                    for p in db.query(Party).all()
                ],
                "products": [
                    {
                        "sku": pr.sku,
                        "canonical_name": pr.canonical_name,
                        "unit_name": pr.unit_name,
                        "unit_price_inr": pr.unit_price_inr,
                        "aliases": pr.aliases,
                    }
                    for pr in db.query(Product).all()
                ],
                "purchase_orders": [
                    {
                        "po_number": po.po_number,
                        "buyer_id": po.buyer_id,
                        "supplier_id": po.supplier_id,
                        "product_sku": po.product_sku,
                        "raw_product_name": po.raw_product_name,
                        "ordered_qty": po.ordered_qty,
                        "total_amount_inr": po.total_amount_inr,
                    }
                    for po in db.query(PurchaseOrder).all()
                ],
                "invoices": [
                    {
                        "invoice_number": inv.invoice_number,
                        "po_number": inv.po_number,
                        "buyer_id": inv.buyer_id,
                        "supplier_id": inv.supplier_id,
                        "raw_product_name": inv.raw_product_name,
                        "invoiced_qty": inv.invoiced_qty,
                        "total_amount_inr": inv.total_amount_inr,
                        "status": inv.status,
                    }
                    for inv in db.query(Invoice).all()
                ],
                "deliveries": [
                    {
                        "delivery_id": d.delivery_id,
                        "invoice_number": d.invoice_number,
                        "raw_product_name": d.raw_product_name,
                        "delivered_qty": d.delivered_qty,
                        "condition": d.condition,
                        "signed_by": d.signed_by,
                        "notes": d.notes,
                    }
                    for d in db.query(DeliveryRecord).all()
                ],
                "payments": [
                    {
                        "payment_id": pay.payment_id,
                        "invoice_number": pay.invoice_number,
                        "amount_inr": pay.amount_inr,
                        "method": pay.method,
                        "utr_reference": pay.utr_reference,
                        "status": pay.status,
                    }
                    for pay in db.query(PaymentTransaction).all()
                ],
                "agreements": [
                    {
                        "id": a.id,
                        "supplier_id": a.supplier_id,
                        "buyer_id": a.buyer_id,
                        "shortage_claim_window_hours": a.shortage_claim_window_hours,
                        "duplicate_payment_auto_hold": a.duplicate_payment_auto_hold,
                        "escalate_on_conflicting_evidence": a.escalate_on_conflicting_evidence,
                        "notes": a.notes,
                    }
                    for a in db.query(SupplierAgreement).all()
                ],
            }
        )


@app.route("/api/disputes")
def list_disputes():
    _ensure_bootstrapped()
    with get_session() as db:
        rows = db.query(Dispute).order_by(Dispute.created_at.desc()).all()
        ids = [r.id for r in rows]
    return jsonify({"disputes": [serialize_dispute(did) for did in ids]})


@app.route("/api/disputes/<dispute_id>")
def get_dispute(dispute_id: str):
    try:
        return jsonify(serialize_dispute(dispute_id))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 404


def _save_uploaded_file(file_storage) -> str:
    safe = secure_filename(file_storage.filename or "upload.bin")
    dest = settings.upload_dir / f"{uuid.uuid4().hex[:8]}_{safe}"
    file_storage.save(str(dest))
    return str(dest)


@app.route("/api/disputes/submit", methods=["POST"])
def submit_dispute():
    _ensure_bootstrapped()
    if request.content_type and "multipart/form-data" in request.content_type:
        raw_input = request.form.get("raw_input", "")
        input_format = request.form.get("input_format", "text")
        submitted_by = request.form.get("submitted_by", "buyer")
        language = request.form.get("language") or None
        uploaded = request.files.get("file")
        file_path = _save_uploaded_file(uploaded) if uploaded and uploaded.filename else None
    else:
        data = request.get_json(force=True) or {}
        raw_input = data.get("raw_input", "")
        input_format = data.get("input_format", "text")
        submitted_by = data.get("submitted_by", "buyer")
        language = data.get("language")
        file_path = data.get("file_path")

    res = submit_dispute_input(
        raw_input=raw_input,
        input_format=input_format,
        submitted_by=submitted_by,
        file_path=file_path,
        language=language,
    )
    return jsonify(res), 201


@app.route("/api/disputes/<dispute_id>/evidence", methods=["POST"])
def add_evidence(dispute_id: str):
    _ensure_bootstrapped()
    if request.content_type and "multipart/form-data" in request.content_type:
        raw_input = request.form.get("raw_input", "")
        input_format = request.form.get("input_format", "text")
        submitted_by = request.form.get("submitted_by", "supplier")
        uploaded = request.files.get("file")
        file_path = _save_uploaded_file(uploaded) if uploaded and uploaded.filename else None
    else:
        data = request.get_json(force=True) or {}
        raw_input = data.get("raw_input", "")
        input_format = data.get("input_format", "text")
        submitted_by = data.get("submitted_by", "supplier")
        file_path = data.get("file_path")

    try:
        res = submit_dispute_input(
            raw_input=raw_input,
            input_format=input_format,
            submitted_by=submitted_by,
            file_path=file_path,
            dispute_id=dispute_id,
        )
        return jsonify(res)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 404


@app.route("/api/disputes/<dispute_id>/approve", methods=["POST"])
def approve_dispute(dispute_id: str):
    data = request.get_json(force=True) or {}
    decision = data.get("decision", "approve")
    approver = data.get("approver_name", "Ops Manager")
    action_type = data.get("chosen_action_type")
    try:
        res = process_approval(
            dispute_id=dispute_id,
            decision=decision,
            approver_name=approver,
            chosen_action_type=action_type,
        )
        return jsonify(res)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/demo/<int:case_num>", methods=["POST"])
def run_demo_case(case_num: int):
    _ensure_bootstrapped()
    fixtures = generate_all_fixtures()

    if case_num == 1:
        # Case 1: Tamil Voice Note -> Invoice 10, Delivered 8 -> Shortage identified
        res = submit_dispute_input(
            input_format="audio",
            submitted_by="buyer",
            file_path=fixtures["tamil_voice_note"],
            raw_input="",
        )
    elif case_num == 2:
        # Case 2: Misspelled product name in WhatsApp ("Magi family pak") -> matches SKU-MAGGI-12
        res = submit_dispute_input(
            input_format="text",
            submitted_by="buyer",
            raw_input="Hi ABC Distributors, Lakshmi Super Mart here. We ordered 12 Magi family pak boxes but only 9 delivered today. Please check!",
        )
    elif case_num == 3:
        # Case 3: Duplicate payment on INV-1026
        res = submit_dispute_input(
            input_format="text",
            submitted_by="buyer",
            raw_input="Vanakkam Kaveri FMCG, Lakshmi Super Mart paid INV-1026 Aashirvaad Atta ₹2400 two times by mistake via UPI. Please refund duplicate payment!",
        )
    elif case_num == 4:
        # Case 4: Unreadable blurry delivery receipt -> asks clarification
        res = submit_dispute_input(
            input_format="image",
            submitted_by="buyer",
            file_path=fixtures["unreadable_receipt_image"],
            raw_input="",
        )
    elif case_num == 5:
        # Case 5: Buyer reports shortage with clear delivery slip, then Supplier disputes with counter-evidence
        d1 = submit_dispute_input(
            input_format="image",
            submitted_by="buyer",
            file_path=fixtures["clear_receipt_image"],
            raw_input="Sri Stores reporting shortage on INV-1024",
        )
        res = submit_dispute_input(
            dispute_id=d1["id"],
            input_format="text",
            submitted_by="supplier",
            raw_input="ABC Distributors disputes this claim: for INV-1024 we actually delivered 10 boxes of Maggi and driver got full delivery signed.",
        )
    else:
        return jsonify({"error": "Demo case must be 1..5"}), 400

    return jsonify(res), 201


@app.route("/api/reset", methods=["POST"])
def reset_demo():
    init_db()
    with get_session() as db:
        db.query(Dispute).delete()
    seed_database(force_reset=True)
    generate_all_fixtures()
    return jsonify({"status": "reset_complete"})
