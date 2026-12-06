"""Flask REST API & Shopkeeper WhatsApp-style Dashboard server."""

from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import uuid
from pathlib import Path
from urllib.parse import urlparse

from flask import Flask, jsonify, redirect, render_template, request, send_from_directory, session, url_for
from flask_cors import CORS
from werkzeug.utils import secure_filename

from app.agent.graph import process_approval, serialize_dispute, submit_dispute_input
from app.agent.llm import is_ollama_available
from app.config import settings
from app.db.database import get_session, init_db
from app.db.models import (
    ChatMessage,
    DeliveryRecord,
    Dispute,
    Invoice,
    PaymentTransaction,
    Product,
    PurchaseOrder,
    ShopProfile,
    SupplierAgreement,
    Vendor,
    VendorContact,
)
from app.db.seed import seed_database
from app.intelligence.routes import intelligence_bp
from app.intelligence.scheduler import run_serialized_scan, start_periodic_scheduler
from app.payments.routes import payments_bp
from app.sie.sie_client import sie_client
from sample_data.generate_fixtures import generate_all_fixtures

app = Flask(__name__, template_folder="templates")
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024  # 16 MB upload cap
# Session signing key: set FLASK_SECRET_KEY in .env to keep logins across restarts.
app.secret_key = os.getenv("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# Set LOGIN_DISABLED=True (e.g. in automated tests) to bypass the demo login gate.
app.config["LOGIN_DISABLED"] = os.getenv("TRUSTFLOW_REQUIRE_LOGIN", "1") == "0"
CORS(app)
app.register_blueprint(payments_bp)
app.register_blueprint(intelligence_bp)

# Demo credentials (hackathon judges). Override with DEMO_USERNAME / DEMO_PASSWORD in .env.
DEMO_USERNAME = os.getenv("DEMO_USERNAME", "karthick")
DEMO_PASSWORD = os.getenv("DEMO_PASSWORD", "test")

_PUBLIC_PATHS = ("/login", "/logout", "/static/", "/favicon.ico")


def _safe_next_url(raw: str | None) -> str:
    """Only allow same-site relative redirects after login."""
    if not raw:
        return "/"
    parsed = urlparse(raw)
    if parsed.scheme or parsed.netloc or not raw.startswith("/") or raw.startswith("//"):
        return "/"
    return raw


@app.before_request
def _require_login():
    if app.config.get("LOGIN_DISABLED") or session.get("user"):
        return None
    if request.path in _PUBLIC_PATHS or request.path.startswith("/static/"):
        return None
    if request.path.startswith("/api/"):
        return jsonify({"error": "authentication_required"}), 401
    return redirect(url_for("login", next=request.full_path.rstrip("?")))


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user"):
        return redirect("/")
    error = None
    username = ""
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user_ok = hmac.compare_digest(username.lower().encode(), DEMO_USERNAME.lower().encode())
        pass_ok = hmac.compare_digest(password.encode(), DEMO_PASSWORD.encode())
        if user_ok and pass_ok:
            session.clear()
            session["user"] = DEMO_USERNAME
            return redirect(_safe_next_url(request.args.get("next")))
        error = "Incorrect username or password."
    return render_template(
        "login.html",
        error=error,
        username=username,
        demo_username=DEMO_USERNAME,
        demo_password=DEMO_PASSWORD,
    ), (401 if error else 200)


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


# --- Privacy masking for demos: never expose phone numbers, city or GSTIN in API responses ---
_PHONE_KEYS = {"phone", "recipient_phone"}
_HIDDEN_KEYS = {"city"}
_GSTIN_KEYS = {"gstin"}


def _mask_phone(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    if len(digits) < 4:
        return "Hidden"
    prefix = "+91-" if value.strip().startswith("+91") else ""
    return f"{prefix}XXXXX-XXX{digits[-2:]}"


def _mask_gstin(value: str) -> str:
    v = (value or "").strip()
    return f"{v[:2]}XXXXXXXXXX{v[-3:]}" if len(v) >= 6 else ("Hidden" if v else v)


def _redact(obj):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in _PHONE_KEYS and isinstance(v, str):
                out[k] = _mask_phone(v)
            elif k in _HIDDEN_KEYS and isinstance(v, str):
                out[k] = ""
            elif k in _GSTIN_KEYS and isinstance(v, str):
                out[k] = _mask_gstin(v)
            else:
                out[k] = _redact(v)
        return out
    if isinstance(obj, list):
        return [_redact(x) for x in obj]
    if isinstance(obj, str) and "Chennai" in obj:
        return obj.replace(", Chennai", "").replace(" Chennai", "").replace("Chennai", "")
    return obj


@app.after_request
def _apply_privacy_mask(response):
    if response.mimetype == "application/json" and request.path.startswith("/api/") and not response.direct_passthrough:
        try:
            payload = response.get_json(silent=True)
            if payload is not None:
                response.set_data(json.dumps(_redact(payload), ensure_ascii=False))
        except Exception:
            pass
    return response


def _resolve_allowed_file(raw_path: str | None) -> str | None:
    """Allow file paths only inside upload_dir or sample_dir/files."""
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


@app.route("/api/fixtures")
def list_fixtures():
    _ensure_bootstrapped()
    files_dir = settings.sample_dir / "files"
    items = []
    for p in sorted(files_dir.iterdir()):
        if not p.is_file() or p.name.endswith(".transcript.txt"):
            continue
        ext = p.suffix.lower()
        # Hide synthetic audio tone files that rely on .transcript.txt sidecars so UI uses real user recordings
        if ext in (".wav", ".mp3", ".ogg", ".m4a") and p.with_suffix(p.suffix + ".transcript.txt").exists():
            continue
        fmt = "pdf" if ext == ".pdf" else ("audio" if ext in (".wav", ".mp3", ".ogg", ".m4a") else "image")
        items.append({"filename": p.name, "format": fmt})
    return jsonify({"fixtures": items})


@app.route("/api/sample-file/<path:filename>")
def serve_sample_file(filename: str):
    _ensure_bootstrapped()
    files_dir = (settings.sample_dir / "files").resolve()
    safe_name = Path(filename).name
    return send_from_directory(str(files_dir), safe_name)


@app.route("/api/upload-file/<path:filename>")
def serve_upload_file(filename: str):
    _ensure_bootstrapped()
    up_dir = settings.upload_dir.resolve()
    safe_name = Path(filename).name
    return send_from_directory(str(up_dir), safe_name)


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
    sie_status = sie_client.health_status()
    return jsonify(
        {
            "status": "ok",
            "sie": {
                "configured": sie_status.configured,
                "mode": sie_status.mode,
                "endpoint": sie_status.endpoint,
                "reachable": sie_status.reachable,
                "models": sie_status.models,
            },
            "llm_mode": f"ollama ({settings.ollama_model})" if ollama_up else "local_nlp_engine (offline-ready)",
            "ollama_reachable": ollama_up,
            "ocr_engine": "RapidOCR (ONNX PP-OCRv4)",
            "matching_engine": "Superlinked SIE (encode/score/extract) + RapidFuzz + Char-Ngram TF-IDF",
            "orchestrator": "LangGraph StateGraph",
        }
    )


@app.route("/api/shop", methods=["GET", "PUT"])
def shop_profile():
    _ensure_bootstrapped()
    with get_session() as db:
        shop = db.query(ShopProfile).first()
        if request.method == "PUT":
            data = request.get_json(force=True) or {}
            if not shop:
                shop = ShopProfile(
                    id="SHOP-SRI",
                    shop_name=data.get("shop_name", "Sri Stores"),
                    owner_name=data.get("owner_name", "Karthik"),
                    phone=data.get("phone", "+91-98401-11223"),
                )
                db.add(shop)
            for field in ("shop_name", "owner_name", "phone", "preferred_language", "city", "gstin"):
                if field in data and data[field] is not None:
                    setattr(shop, field, data[field])
            db.flush()
        return jsonify(
            {
                "id": shop.id,
                "shop_name": shop.shop_name,
                "owner_name": shop.owner_name,
                "phone": shop.phone,
                "preferred_language": shop.preferred_language,
                "city": shop.city,
                "gstin": shop.gstin,
            }
            if shop
            else {}
        )


@app.route("/api/vendors", methods=["GET", "POST"])
def vendors_endpoint():
    _ensure_bootstrapped()
    if request.method == "POST":
        data = request.get_json(force=True) or {}
        name = (data.get("name") or "").strip()
        if not name:
            return jsonify({"error": "Vendor name is required"}), 400
        vendor_id = f"VND-{uuid.uuid4().hex[:5].upper()}"
        with get_session() as db:
            shop = db.query(ShopProfile).first()
            v = Vendor(
                id=vendor_id,
                name=name,
                category=data.get("category", "General Wholesale"),
                city=data.get("city", ""),
                gstin=data.get("gstin") or None,
                default_language=data.get("default_language", "en"),
            )
            db.add(v)
            # Optional initial contact supplied by the shopkeeper
            if data.get("contact_name"):
                cid = f"CNT-{uuid.uuid4().hex[:5].upper()}"
                db.add(
                    VendorContact(
                        id=cid,
                        vendor_id=vendor_id,
                        contact_name=data["contact_name"].strip(),
                        role=data.get("role", "sales"),
                        phone=data.get("phone", "+91-90000-00000"),
                        preferred_language=data.get("contact_language", v.default_language),
                        handles_categories=data.get("handles_categories") or [],
                        is_primary=True,
                    )
                )
            # Create default supplier agreement for this vendor
            db.add(
                SupplierAgreement(
                    id=f"AGR-{uuid.uuid4().hex[:5].upper()}",
                    vendor_id=vendor_id,
                    shop_id=shop.id if shop else "SHOP-SRI",
                    shortage_claim_window_hours=int(data.get("shortage_claim_window_hours", 48)),
                    damage_photo_required=bool(data.get("damage_photo_required", True)),
                    allow_replacement_or_credit_note=True,
                    duplicate_payment_auto_hold=True,
                    notes=data.get("agreement_notes", "Added by shopkeeper."),
                )
            )
        return jsonify(_serialize_vendor(vendor_id)), 201

    with get_session() as db:
        v_ids = [v.id for v in db.query(Vendor).order_by(Vendor.created_at.asc()).all()]
    return jsonify({"vendors": [_serialize_vendor(vid) for vid in v_ids]})


def _serialize_vendor(vendor_id: str) -> dict:
    with get_session() as db:
        v = db.query(Vendor).filter(Vendor.id == vendor_id).first()
        if not v:
            return {}
        contacts = (
            db.query(VendorContact)
            .filter(VendorContact.vendor_id == v.id)
            .order_by(VendorContact.is_primary.desc(), VendorContact.created_at.asc())
            .all()
        )
        agreements = db.query(SupplierAgreement).filter(SupplierAgreement.vendor_id == v.id).all()
        open_disputes = (
            db.query(Dispute)
            .filter(Dispute.vendor_id == v.id, Dispute.status != "RESOLVED")
            .count()
        )
        return {
            "id": v.id,
            "name": v.name,
            "category": v.category,
            "city": v.city,
            "gstin": v.gstin,
            "default_language": v.default_language,
            "open_disputes": open_disputes,
            "contacts": [
                {
                    "id": c.id,
                    "vendor_id": c.vendor_id,
                    "contact_name": c.contact_name,
                    "role": c.role,
                    "phone": c.phone,
                    "preferred_language": c.preferred_language,
                    "handles_categories": c.handles_categories,
                    "is_primary": c.is_primary,
                }
                for c in contacts
            ],
            "agreements": [
                {
                    "id": a.id,
                    "shortage_claim_window_hours": a.shortage_claim_window_hours,
                    "damage_photo_required": a.damage_photo_required,
                    "duplicate_payment_auto_hold": a.duplicate_payment_auto_hold,
                    "notes": a.notes,
                }
                for a in agreements
            ],
        }


@app.route("/api/vendors/<vendor_id>/contacts", methods=["POST"])
def add_vendor_contact(vendor_id: str):
    _ensure_bootstrapped()
    data = request.get_json(force=True) or {}
    contact_name = (data.get("contact_name") or "").strip()
    role = (data.get("role") or "supply").strip().lower()
    if not contact_name:
        return jsonify({"error": "contact_name is required"}), 400
    role_defaults = {
        "sales": ["order_placement"],
        "supply": ["quantity_mismatch", "damaged_goods", "wrong_product", "missing_delivery"],
        "accounts": ["invoice_discrepancy", "payment_mismatch", "duplicate_payment"],
        "dispatch": ["missing_delivery", "quantity_mismatch"],
        "owner": [],
    }
    with get_session() as db:
        v = db.query(Vendor).filter(Vendor.id == vendor_id).first()
        if not v:
            return jsonify({"error": "Vendor not found"}), 404
        cid = f"CNT-{uuid.uuid4().hex[:5].upper()}"
        cnt = VendorContact(
            id=cid,
            vendor_id=vendor_id,
            contact_name=contact_name,
            role=role,
            phone=data.get("phone", "+91-90000-00000"),
            preferred_language=data.get("preferred_language", v.default_language),
            handles_categories=data.get("handles_categories") or role_defaults.get(role, []),
            is_primary=bool(data.get("is_primary", False)),
        )
        db.add(cnt)
    return jsonify(_serialize_vendor(vendor_id)), 201


@app.route("/api/products", methods=["POST"])
def add_product():
    _ensure_bootstrapped()
    data = request.get_json(force=True) or {}
    sku = (data.get("sku") or f"SKU-{uuid.uuid4().hex[:4].upper()}").strip().upper()
    name = (data.get("canonical_name") or "").strip()
    if not name:
        return jsonify({"error": "canonical_name is required"}), 400
    aliases = data.get("aliases") or []
    if isinstance(aliases, str):
        aliases = [a.strip() for a in aliases.split(",") if a.strip()]
    with get_session() as db:
        p = Product(
            sku=sku,
            canonical_name=name,
            unit_name=data.get("unit_name", "box"),
            unit_price_inr=float(data.get("unit_price_inr", 100.0)),
            aliases=aliases,
        )
        db.merge(p)
    return jsonify({"sku": sku, "canonical_name": name}), 201


@app.route("/api/transactions", methods=["POST"])
def add_transaction_record():
    """Allow shopkeeper to record a new PO + Invoice (+ optional Payment) for live custom demos."""
    _ensure_bootstrapped()
    data = request.get_json(force=True) or {}
    vendor_id = data.get("vendor_id")
    product_sku = data.get("product_sku")
    qty = float(data.get("qty", 10))
    unit_price = float(data.get("unit_price_inr", 100))
    total = round(qty * unit_price, 2)
    po_num = (data.get("po_number") or f"PO-{uuid.uuid4().hex[:4].upper()}").upper()
    inv_num = (data.get("invoice_number") or f"INV-{uuid.uuid4().hex[:4].upper()}").upper()

    with get_session() as db:
        shop = db.query(ShopProfile).first()
        shop_id = shop.id if shop else "SHOP-SRI"
        prod = db.query(Product).filter(Product.sku == product_sku).first()
        if not vendor_id or not prod:
            return jsonify({"error": "Valid vendor_id and product_sku are required"}), 400

        db.add(
            PurchaseOrder(
                po_number=po_num,
                shop_id=shop_id,
                vendor_id=vendor_id,
                product_sku=prod.sku,
                raw_product_name=prod.canonical_name,
                ordered_qty=qty,
                agreed_unit_price_inr=unit_price,
                total_amount_inr=total,
                source_channel="whatsapp",
                raw_message=f"Ordered {qty:g} {prod.unit_name} {prod.canonical_name}",
            )
        )
        db.add(
            Invoice(
                invoice_number=inv_num,
                po_number=po_num,
                shop_id=shop_id,
                vendor_id=vendor_id,
                product_sku=prod.sku,
                raw_product_name=prod.canonical_name.upper(),
                invoiced_qty=qty,
                unit_price_inr=unit_price,
                total_amount_inr=total,
                status="issued",
            )
        )
        if data.get("paid_amount_inr"):
            db.add(
                PaymentTransaction(
                    payment_id=f"PAY-{uuid.uuid4().hex[:4].upper()}",
                    invoice_number=inv_num,
                    shop_id=shop_id,
                    vendor_id=vendor_id,
                    amount_inr=float(data["paid_amount_inr"]),
                    method=data.get("method", "UPI"),
                    utr_reference=f"UPI{uuid.uuid4().hex[:10].upper()}",
                    status="completed",
                )
            )
    run_serialized_scan(trigger="mutation")
    return jsonify({"po_number": po_num, "invoice_number": inv_num, "total_amount_inr": total}), 201


@app.route("/api/chats/<vendor_id>")
def get_vendor_chat(vendor_id: str):
    _ensure_bootstrapped()
    contact_id = request.args.get("contact_id")
    with get_session() as db:
        q = db.query(ChatMessage).filter(ChatMessage.vendor_id == vendor_id)
        if contact_id:
            q = q.filter((ChatMessage.contact_id == contact_id) | (ChatMessage.contact_id.is_(None)))
        msgs = q.order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc()).all()
        disputes = (
            db.query(Dispute)
            .filter(Dispute.vendor_id == vendor_id)
            .order_by(Dispute.updated_at.desc())
            .all()
        )
        dispute_ids = [d.id for d in disputes]
        serialized_msgs = [
            {
                "id": m.id,
                "vendor_id": m.vendor_id,
                "contact_id": m.contact_id,
                "dispute_id": m.dispute_id,
                "sender_type": m.sender_type,
                "message_type": m.message_type,
                "body": m.body,
                "attachment_path": m.attachment_path,
                "language": m.language,
                "sie_guard_status": m.sie_guard_status,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in msgs
        ]
    return jsonify(
        {
            "messages": serialized_msgs,
            "disputes": [serialize_dispute(did) for did in dispute_ids],
        }
    )


@app.route("/api/chats/<vendor_id>/send", methods=["POST"])
def send_chat_message(vendor_id: str):
    """Send a WhatsApp message from Shopkeeper (or simulated Vendor Contact) & run LangGraph + SIE."""
    _ensure_bootstrapped()
    if request.content_type and "multipart/form-data" in request.content_type:
        body = request.form.get("raw_input", "")
        input_format = request.form.get("input_format", "text")
        sender_type = request.form.get("sender_type", "shopkeeper")
        contact_id = request.form.get("contact_id") or None
        dispute_id = request.form.get("dispute_id") or None
        uploaded = request.files.get("file")
        sample_file = request.form.get("sample_file") or None
        if uploaded and uploaded.filename:
            file_path = _save_uploaded_file(uploaded)
        elif sample_file:
            file_path = _resolve_allowed_file(f"sample_data/files/{Path(sample_file).name}")
        else:
            file_path = None
    else:
        data = request.get_json(force=True) or {}
        body = data.get("raw_input", "")
        input_format = data.get("input_format", "text")
        sender_type = data.get("sender_type", "shopkeeper")
        contact_id = data.get("contact_id")
        dispute_id = data.get("dispute_id")
        sample_file = data.get("sample_file")
        raw_fp = f"sample_data/files/{Path(sample_file).name}" if sample_file else data.get("file_path")
        file_path = _resolve_allowed_file(raw_fp)

    submitted_by = "supplier" if sender_type == "vendor_contact" else "buyer"
    res = submit_dispute_input(
        raw_input=body,
        input_format=input_format,
        submitted_by=submitted_by,
        file_path=file_path,
        dispute_id=dispute_id,
        vendor_id=vendor_id,
        contact_id=contact_id,
        record_chat=True,
    )
    return jsonify(res), 201


@app.route("/api/records")
def get_records():
    _ensure_bootstrapped()
    with get_session() as db:
        shop = db.query(ShopProfile).first()
        return jsonify(
            {
                "shop": (
                    {
                        "id": shop.id,
                        "shop_name": shop.shop_name,
                        "owner_name": shop.owner_name,
                        "phone": shop.phone,
                        "preferred_language": shop.preferred_language,
                        "city": shop.city,
                    }
                    if shop
                    else None
                ),
                "vendors": [_serialize_vendor(v.id) for v in db.query(Vendor).all()],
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
                        "vendor_id": po.vendor_id,
                        "contact_id": po.contact_id,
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
                        "vendor_id": inv.vendor_id,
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
                        "vendor_id": d.vendor_id,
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
                        "vendor_id": pay.vendor_id,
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
                        "vendor_id": a.vendor_id,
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
        vendor_id = request.form.get("vendor_id") or None
        contact_id = request.form.get("contact_id") or None
        uploaded = request.files.get("file")
        file_path = _save_uploaded_file(uploaded) if uploaded and uploaded.filename else None
    else:
        data = request.get_json(force=True) or {}
        raw_input = data.get("raw_input", "")
        input_format = data.get("input_format", "text")
        submitted_by = data.get("submitted_by", "buyer")
        language = data.get("language")
        vendor_id = data.get("vendor_id")
        contact_id = data.get("contact_id")
        file_path = _resolve_allowed_file(data.get("file_path"))

    res = submit_dispute_input(
        raw_input=raw_input,
        input_format=input_format,
        submitted_by=submitted_by,
        file_path=file_path,
        language=language,
        vendor_id=vendor_id,
        contact_id=contact_id,
    )
    run_serialized_scan(trigger="upload" if file_path else "mutation")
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
        file_path = _resolve_allowed_file(data.get("file_path"))

    try:
        res = submit_dispute_input(
            raw_input=raw_input,
            input_format=input_format,
            submitted_by=submitted_by,
            file_path=file_path,
            dispute_id=dispute_id,
        )
        run_serialized_scan(trigger="upload" if file_path else "mutation")
        return jsonify(res)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 404


@app.route("/api/disputes/<dispute_id>/approve", methods=["POST"])
def approve_dispute(dispute_id: str):
    data = request.get_json(force=True) or {}
    decision = data.get("decision", "approve")
    approver = data.get("approver_name", "Karthik (Shopkeeper)")
    action_type = data.get("chosen_action_type")
    try:
        res = process_approval(
            dispute_id=dispute_id,
            decision=decision,
            approver_name=approver,
            chosen_action_type=action_type,
        )
        run_serialized_scan(trigger="mutation")
        return jsonify(res)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/demo/<int:case_num>", methods=["POST"])
def run_demo_case(case_num: int):
    _ensure_bootstrapped()
    fixtures = generate_all_fixtures()

    if case_num == 1:
        real_audio = settings.sample_dir / "files" / "1000260345.m4a"
        audio_path = str(real_audio) if real_audio.exists() else fixtures["tamil_voice_note"]
        res = submit_dispute_input(
            input_format="audio",
            submitted_by="buyer",
            file_path=audio_path,
            vendor_id="VND-ABC",
            contact_id="CNT-ABC-SUPPLY",
        )
    elif case_num == 2:
        res = submit_dispute_input(
            input_format="text",
            submitted_by="buyer",
            raw_input="Hi ABC Distributors, Sri Stores here. We ordered 12 Magi family pak boxes on INV-1025 but only 9 delivered today.",
            vendor_id="VND-ABC",
            contact_id="CNT-ABC-SUPPLY",
        )
    elif case_num == 3:
        res = submit_dispute_input(
            input_format="text",
            submitted_by="buyer",
            raw_input="Vanakkam Kaveri FMCG, Sri Stores paid INV-1026 Aashirvaad Atta ₹2400 two times by mistake via UPI. Please refund duplicate payment!",
            vendor_id="VND-KAV",
            contact_id="CNT-KAV-ACCTS",
        )
    elif case_num == 4:
        res = submit_dispute_input(
            input_format="image",
            submitted_by="buyer",
            file_path=fixtures["unreadable_receipt_image"],
            vendor_id="VND-KAV",
            contact_id="CNT-KAV-SUPPLY",
        )
    elif case_num == 5:
        d1 = submit_dispute_input(
            input_format="image",
            submitted_by="buyer",
            file_path=fixtures["clear_receipt_image"],
            raw_input="Sri Stores reporting shortage on INV-1024",
            vendor_id="VND-ABC",
            contact_id="CNT-ABC-SUPPLY",
        )
        res = submit_dispute_input(
            dispute_id=d1["id"],
            input_format="text",
            submitted_by="supplier",
            raw_input="Murugan (ABC Supply) disputes this claim: for INV-1024 we delivered 10 boxes of Maggi and driver got full signature.",
            vendor_id="VND-ABC",
            contact_id="CNT-ABC-SUPPLY",
        )
    else:
        return jsonify({"error": "Demo case must be 1..5"}), 400

    return jsonify(res), 201


@app.route("/api/reset", methods=["POST"])
def reset_demo():
    seed_database(force_reset=True)
    generate_all_fixtures()
    run_serialized_scan(trigger="startup")
    return jsonify({"status": "reset_complete"})


@app.route("/api/assistant/chat", methods=["POST"])
def assistant_chat():
    """Context-aware Floating AI Assistant endpoint (Mode A: Business Context, Mode B: General AI)."""
    _ensure_bootstrapped()
    import json
    from app.agent.assistant import handle_assistant_message

    if request.content_type and "multipart/form-data" in request.content_type:
        message = request.form.get("message", "")
        mode = request.form.get("mode", "auto")
        language = request.form.get("language", "en")
        action_hint = request.form.get("action_hint") or None
        confirm_challenge = request.form.get("confirm_challenge", "false").lower() == "true"
        raw_ctx = request.form.get("context") or "{}"
        try:
            context = json.loads(raw_ctx)
        except Exception:
            context = {}
        uploaded = request.files.get("file")
        sample_file = request.form.get("sample_file") or None
        if uploaded and uploaded.filename:
            file_path = _save_uploaded_file(uploaded)
        elif sample_file:
            file_path = _resolve_allowed_file(f"sample_data/files/{Path(sample_file).name}")
        else:
            file_path = None
    else:
        data = request.get_json(force=True) or {}
        message = data.get("message", "")
        mode = data.get("mode", "auto")
        language = data.get("language", "en")
        context = data.get("context") or {}
        action_hint = data.get("action_hint")
        confirm_challenge = bool(data.get("confirm_challenge", False))
        sample_file = data.get("sample_file")
        raw_fp = f"sample_data/files/{Path(sample_file).name}" if sample_file else data.get("file_path")
        file_path = _resolve_allowed_file(raw_fp)

    res = handle_assistant_message(
        message=message,
        mode=mode,
        context=context,
        language=language,
        file_path=file_path,
        action_hint=action_hint,
        confirm_challenge=confirm_challenge,
    )
    return jsonify(res)


@app.route("/api/messages/mock-send", methods=["POST"])
def mock_send_vendor_message():
    """Send a simulated message to a vendor contact's phone number via mock API (no external API calls)."""
    _ensure_bootstrapped()
    from app.actions.mock_apis import send_mock_whatsapp
    from app.db.models import AuditLog

    data = request.get_json(force=True) or {}
    vendor_id = (data.get("vendor_id") or "").strip()
    contact_id = (data.get("contact_id") or "").strip() or None
    dispute_id = (data.get("dispute_id") or "").strip() or None
    message = (data.get("message") or "").strip()
    if not message:
        return jsonify({"error": "Message body is required"}), 400

    with get_session() as db:
        cnt = None
        if contact_id:
            cnt = db.query(VendorContact).filter(VendorContact.id == contact_id).first()
        if not cnt and vendor_id:
            cnt = (
                db.query(VendorContact)
                .filter(VendorContact.vendor_id == vendor_id)
                .order_by(VendorContact.is_primary.desc(), VendorContact.created_at.asc())
                .first()
            )
        if not cnt and dispute_id:
            disp = db.query(Dispute).filter(Dispute.id == dispute_id).first()
            if disp:
                vendor_id = vendor_id or (disp.vendor_id or "")
                if disp.contact_id:
                    cnt = db.query(VendorContact).filter(VendorContact.id == disp.contact_id).first()
                elif vendor_id:
                    cnt = (
                        db.query(VendorContact)
                        .filter(VendorContact.vendor_id == vendor_id)
                        .order_by(VendorContact.is_primary.desc(), VendorContact.created_at.asc())
                        .first()
                    )

        recipient_phone = cnt.phone if cnt else (data.get("phone") or "+91-90000-00000")
        recipient_name = cnt.contact_name if cnt else "Vendor Contact"
        recipient_role = cnt.role if cnt else "general"
        lang = (cnt.preferred_language if cnt else None) or data.get("language") or "en"
        target_vendor_id = (cnt.vendor_id if cnt else vendor_id) or None

        mock_receipt = send_mock_whatsapp(recipient_phone, lang, message)

        if target_vendor_id:
            db.add(
                ChatMessage(
                    vendor_id=target_vendor_id,
                    contact_id=cnt.id if cnt else None,
                    dispute_id=dispute_id,
                    sender_type="shopkeeper",
                    message_type="outbound_mock",
                    body=message,
                    language=lang,
                    sie_guard_status="passed",
                )
            )
        if dispute_id:
            db.add(
                AuditLog(
                    dispute_id=dispute_id,
                    step_name="mock_vendor_message",
                    actor="shopkeeper",
                    decision="sent_via_mock_api",
                    details={"to": recipient_phone, "recipient": recipient_name, "mock_receipt": mock_receipt},
                )
            )

    return jsonify(
        {
            "status": "sent",
            "mode": "mock_api",
            "recipient_name": recipient_name,
            "recipient_role": recipient_role,
            "recipient_phone": recipient_phone,
            "message": message,
            "mock_receipt": mock_receipt,
        }
    ), 201
