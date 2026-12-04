"""LangGraph node implementations for Smart Intake, Matching, Investigation, Rules, and Communication."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.agent.llm import invoke_text_llm
from app.agent.rules import evaluate_business_rules
from app.agent.state import AgentState
from app.config import settings
from app.db.database import get_session
from app.db.models import Dispute, DisputeEvidence, Party, Product
from app.sie.audio import transcribe_audio
from app.sie.extractor import extract_transaction_entities
from app.sie.language import detect_language
from app.sie.matcher import link_transaction_records, match_party, match_product
from app.sie.ocr import extract_text_from_image
from app.sie.pdf_reader import extract_text_from_pdf


def _audit(state: AgentState, step: str, decision: str, details: dict[str, Any]) -> list[dict[str, Any]]:
    events = list(state.get("audit_events") or [])
    events.append(
        {
            "step_name": step,
            "decision": decision,
            "details": details,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    )
    return events


def intake_node(state: AgentState) -> AgentState:
    """Smart Intake: process text, voice audio, receipt image, or PDF and extract entities."""
    fmt = state.get("input_format", "text")
    raw_input = state.get("raw_input", "") or ""
    file_path = state.get("file_path")
    submitted_by = state.get("submitted_by", "buyer")

    extracted_text = raw_input.strip()
    readability_score = 1.0
    is_readable = True
    readability_reason = "Direct text input."
    lang_hint = state.get("language") or ""

    if fmt == "image" and file_path:
        ocr_res = extract_text_from_image(file_path)
        extracted_text = "\n".join(p for p in [raw_input.strip(), ocr_res.text] if p).strip()
        readability_score = ocr_res.readability_score
        is_readable = ocr_res.is_readable
        readability_reason = ocr_res.reason
    elif fmt == "pdf" and file_path:
        pdf_res = extract_text_from_pdf(file_path)
        extracted_text = "\n".join(p for p in [raw_input.strip(), pdf_res.text] if p).strip()
        readability_score = pdf_res.readability_score
        is_readable = readability_score >= settings.ocr_min_readability_score and len(extracted_text) >= 15
        readability_reason = (
            "PDF parsed via RapidOCR fallback." if pdf_res.used_ocr_fallback else "PDF text extracted cleanly."
        )
    elif fmt == "audio" and file_path:
        asr_res = transcribe_audio(file_path, language_hint=lang_hint or None)
        extracted_text = "\n".join(p for p in [raw_input.strip(), asr_res.text] if p).strip()
        readability_score = asr_res.confidence if asr_res.success else 0.0
        is_readable = asr_res.success and len(extracted_text) >= 5
        readability_reason = (
            f"Transcribed via {asr_res.engine}." if asr_res.success else asr_res.error
        )

    detected_lang = detect_language(extracted_text) if extracted_text else (lang_hint or "en")
    entities = extract_transaction_entities(extracted_text, role=submitted_by).model_dump()

    events = _audit(
        state,
        "intake",
        f"processed_{fmt}_input",
        {
            "language": detected_lang,
            "readability_score": readability_score,
            "is_readable": is_readable,
            "reason": readability_reason,
            "entities": entities,
        },
    )

    return {
        "language": detected_lang,
        "extracted_text": extracted_text,
        "readability_score": readability_score,
        "is_readable": is_readable,
        "readability_reason": readability_reason,
        "entities": entities,
        "audit_events": events,
    }


def match_records_node(state: AgentState) -> AgentState:
    """Transaction Intelligence: match messy product/party names and link PO/Invoice/Delivery/Payment."""
    entities = state.get("entities") or {}
    dispute_id = state.get("dispute_id")
    submitted_by = state.get("submitted_by", "buyer")

    with get_session() as db:
        # Check if this is a follow-up on an existing dispute
        existing_dispute = (
            db.query(Dispute).filter(Dispute.id == dispute_id).first() if dispute_id else None
        )

        party_match_obj = None
        if entities.get("party_name"):
            pm = match_party(db, entities["party_name"], role_hint=submitted_by)
            if pm:
                party_match_obj = {
                    "party_id": pm.party_id,
                    "name": pm.name,
                    "role": pm.role,
                    "preferred_language": pm.preferred_language,
                    "confidence": pm.confidence,
                }

        product_match_obj = None
        if entities.get("product_raw"):
            prod_m = match_product(db, entities["product_raw"])
            if prod_m:
                product_match_obj = {
                    "sku": prod_m.sku,
                    "canonical_name": prod_m.canonical_name,
                    "unit_price_inr": prod_m.unit_price_inr,
                    "confidence": prod_m.confidence,
                    "matched_alias": prod_m.matched_alias,
                    "method": prod_m.method,
                }

        inv_num = entities.get("invoice_number") or (existing_dispute.invoice_number if existing_dispute else None)
        po_num = entities.get("po_number") or (existing_dispute.po_number if existing_dispute else None)
        sku = (
            product_match_obj["sku"]
            if product_match_obj and product_match_obj["confidence"] >= settings.match_clarify_threshold
            else (existing_dispute.product_sku if existing_dispute else None)
        )
        pid = party_match_obj["party_id"] if party_match_obj else (
            existing_dispute.raised_by_party_id if existing_dispute else None
        )

        linked = link_transaction_records(
            db,
            invoice_number=inv_num,
            po_number=po_num,
            utr_reference=entities.get("utr_reference"),
            party_id=pid,
            product_sku=sku,
        )

        po = linked["po"]
        inv = linked["invoice"]
        deliveries = linked["deliveries"]
        payments = linked["payments"]

        # Serialize linked records for state
        linked_dict: dict[str, Any] = {
            "po": (
                {
                    "po_number": po.po_number,
                    "buyer_id": po.buyer_id,
                    "supplier_id": po.supplier_id,
                    "product_sku": po.product_sku,
                    "raw_product_name": po.raw_product_name,
                    "ordered_qty": po.ordered_qty,
                    "agreed_unit_price_inr": po.agreed_unit_price_inr,
                    "total_amount_inr": po.total_amount_inr,
                }
                if po
                else None
            ),
            "invoice": (
                {
                    "invoice_number": inv.invoice_number,
                    "po_number": inv.po_number,
                    "buyer_id": inv.buyer_id,
                    "supplier_id": inv.supplier_id,
                    "product_sku": inv.product_sku,
                    "raw_product_name": inv.raw_product_name,
                    "invoiced_qty": inv.invoiced_qty,
                    "unit_price_inr": inv.unit_price_inr,
                    "total_amount_inr": inv.total_amount_inr,
                    "status": inv.status,
                }
                if inv
                else None
            ),
            "deliveries": [
                {
                    "delivery_id": d.delivery_id,
                    "product_sku": d.product_sku,
                    "raw_product_name": d.raw_product_name,
                    "delivered_qty": d.delivered_qty,
                    "condition": d.condition,
                    "signed_by": d.signed_by,
                    "notes": d.notes,
                }
                for d in deliveries
            ],
            "payments": [
                {
                    "payment_id": p.payment_id,
                    "amount_inr": p.amount_inr,
                    "method": p.method,
                    "utr_reference": p.utr_reference,
                    "status": p.status,
                }
                for p in payments
            ],
        }

        # Populate product_match from linked invoice if input didn't name the product
        if not product_match_obj and inv:
            prod = db.query(Product).filter(Product.sku == inv.product_sku).first()
            if prod:
                product_match_obj = {
                    "sku": prod.sku,
                    "canonical_name": prod.canonical_name,
                    "unit_price_inr": prod.unit_price_inr,
                    "confidence": 0.96,
                    "matched_alias": inv.raw_product_name,
                    "method": "linked_invoice_sku",
                }

        # Overall match confidence
        conf_parts = []
        if product_match_obj:
            conf_parts.append(product_match_obj["confidence"])
        if party_match_obj:
            conf_parts.append(party_match_obj["confidence"])
        if inv:
            conf_parts.append(0.95)
        match_confidence = round(sum(conf_parts) / len(conf_parts), 3) if conf_parts else 0.0

        # Check safety clarification gates:
        # 1. Unreadable image/audio/PDF
        # 2. Product match uncertain (< 0.50) when product was mentioned
        # 3. No linked invoice/PO found at all
        needs_clarification = False
        clarification_question = ""
        lang = state.get("language", "en")

        if not state.get("is_readable", True):
            needs_clarification = True
            reason = state.get("readability_reason", "Unreadable document.")
            if lang == "ta":
                clarification_question = (
                    f"படம்/ஆவணம் தெளிவாக இல்லை ({reason}). "
                    "தயவுசெய்து தெளிவான புகைப்படம் அல்லது Invoice எண் மற்றும் அளவை அனுப்பவும்."
                )
            else:
                clarification_question = (
                    f"We could not read the uploaded document clearly ({reason}). "
                    "Could you please share a clearer photo or confirm the Invoice/PO number and delivered quantity?"
                )
        elif product_match_obj and product_match_obj["confidence"] < settings.match_clarify_threshold:
            needs_clarification = True
            if lang == "ta":
                clarification_question = (
                    f"'{entities.get('product_raw')}' என்ற பொருளை உறுதியாக அடையாளம் காண முடியவில்லை "
                    f"(நம்பிக்கை: {product_match_obj['confidence']:.0%}). சரியான பொருள் பெயர் அல்லது Invoice எண்ணை தெரிவிக்கவும்."
                )
            else:
                clarification_question = (
                    f"We could not confidently match product '{entities.get('product_raw')}' "
                    f"(confidence {product_match_obj['confidence']:.0%}). Please confirm the exact item name or Invoice number."
                )
        elif not inv and not po:
            needs_clarification = True
            if lang == "ta":
                clarification_question = (
                    "இந்தப் புகாருடன் தொடர்புடைய Invoice அல்லது PO எண்ணை கண்டறிய முடியவில்லை. "
                    "தயவுசெய்து Invoice எண் (உதா: INV-1024) அல்லது PO எண்ணை பகிரவும்."
                )
            else:
                clarification_question = (
                    "We could not locate a matching Invoice or Purchase Order for this message. "
                    "Please share the Invoice number (e.g., INV-1024), PO number, or UPI UTR reference."
                )

    events = _audit(
        state,
        "match_records",
        "clarification_needed" if needs_clarification else "records_linked",
        {
            "match_confidence": match_confidence,
            "product_match": product_match_obj,
            "party_match": party_match_obj,
            "invoice_number": inv.invoice_number if linked.get("invoice") else None,
            "po_number": po.po_number if linked.get("po") else None,
        },
    )

    return {
        "party_match": party_match_obj,
        "product_match": product_match_obj,
        "match_confidence": match_confidence,
        "linked_records": linked_dict,
        "needs_clarification": needs_clarification,
        "clarification_question": clarification_question,
        "audit_events": events,
    }


def route_after_match(state: AgentState) -> str:
    return "clarify" if state.get("needs_clarification") else "investigate"


def clarification_node(state: AgentState) -> AgentState:
    """Hold safely and ask for clarification instead of guessing missing/unreadable facts."""
    question = state.get("clarification_question", "Please clarify your transaction details.")
    submitted_by = state.get("submitted_by", "buyer")

    buyer_msg = question if submitted_by == "buyer" else ""
    supplier_msg = question if submitted_by == "supplier" else ""

    events = _audit(
        state,
        "clarification",
        "requested_clarification",
        {"question": question, "target": submitted_by},
    )

    return {
        "status": "AWAITING_CLARIFICATION",
        "discrepancy_category": state.get("entities", {}).get("claim_type", "unreadable_or_ambiguous"),
        "findings": {
            "readability_score": state.get("readability_score", 0.0),
            "reason": state.get("readability_reason", ""),
            "financial_impact_inr": 0.0,
        },
        "proposed_resolution": {
            "action_type": "request_clarification",
            "requires_approval": False,
            "amount_inr": 0.0,
            "summary": question,
        },
        "buyer_message": buyer_msg,
        "supplier_message": supplier_msg,
        "audit_events": events,
    }


def investigate_node(state: AgentState) -> AgentState:
    """Compare PO, Invoice, Delivery, Payments, and both parties' submitted evidence."""
    linked = state.get("linked_records") or {}
    entities = state.get("entities") or {}
    submitted_by = state.get("submitted_by", "buyer")
    dispute_id = state.get("dispute_id")

    po = linked.get("po")
    inv = linked.get("invoice")
    deliveries = linked.get("deliveries") or []
    payments = linked.get("payments") or []

    ordered_qty = po["ordered_qty"] if po else None
    invoiced_qty = inv["invoiced_qty"] if inv else None
    unit_price = (
        inv["unit_price_inr"]
        if inv
        else (po["agreed_unit_price_inr"] if po else (state.get("product_match") or {}).get("unit_price_inr", 0.0))
    )
    invoice_total = inv["total_amount_inr"] if inv else (po["total_amount_inr"] if po else 0.0)
    po_total = po["total_amount_inr"] if po else invoice_total

    delivered_qty_db = sum(d["delivered_qty"] for d in deliveries) if deliveries else None
    paid_total = sum(p["amount_inr"] for p in payments if p.get("status") != "refunded")

    # Inspect prior evidence in DB for two-sided comparison (Scenario 5)
    prior_buyer_claims: list[dict] = []
    prior_supplier_claims: list[dict] = []
    has_image_evidence = state.get("input_format") == "image"

    if dispute_id:
        with get_session() as db:
            ev_rows = (
                db.query(DisputeEvidence)
                .filter(DisputeEvidence.dispute_id == dispute_id)
                .all()
            )
            for ev in ev_rows:
                if ev.input_format == "image":
                    has_image_evidence = True
                if ev.submitted_by == "buyer":
                    prior_buyer_claims.append(ev.extracted_entities or {})
                elif ev.submitted_by == "supplier":
                    prior_supplier_claims.append(ev.extracted_entities or {})

    # Add current submission into perspective tracking
    if submitted_by == "buyer":
        prior_buyer_claims.append(entities)
    elif submitted_by == "supplier":
        prior_supplier_claims.append(entities)

    # Determine buyer-asserted delivered qty vs supplier-asserted delivered qty
    buyer_delivered = None
    for c in prior_buyer_claims:
        if c.get("delivered_qty") is not None:
            buyer_delivered = c["delivered_qty"]
        elif c.get("shortage_qty") is not None and invoiced_qty is not None:
            buyer_delivered = max(0.0, invoiced_qty - float(c["shortage_qty"]))

    supplier_delivered = None
    for c in prior_supplier_claims:
        if c.get("delivered_qty") is not None:
            supplier_delivered = c["delivered_qty"]

    has_conflicting_evidence = False
    if (
        buyer_delivered is not None
        and supplier_delivered is not None
        and abs(buyer_delivered - supplier_delivered) > 0.01
    ):
        has_conflicting_evidence = True
    elif (
        submitted_by == "supplier"
        and prior_buyer_claims
        and entities.get("claim_type") == "supplier_counter_evidence"
    ):
        has_conflicting_evidence = True

    effective_delivered = (
        delivered_qty_db
        if delivered_qty_db is not None
        else (buyer_delivered if buyer_delivered is not None else invoiced_qty)
    )

    # Identify discrepancy category & compute numbers deterministically
    claim_hint = entities.get("claim_type", "unknown")
    category = "unknown"
    financial_impact = 0.0
    details_list: list[str] = []
    shortage_qty = 0.0

    # Check duplicate / overpayment first if multiple payments or hint
    if len(payments) > 1 and paid_total > invoice_total + 0.01:
        category = "duplicate_payment"
        overpaid = round(paid_total - invoice_total, 2)
        financial_impact = overpaid
        details_list.append(
            f"Invoice {inv['invoice_number']} total is INR {invoice_total:.2f}, "
            f"but {len(payments)} payments totalling INR {paid_total:.2f} were recorded (overpayment INR {overpaid:.2f})."
        )
    elif claim_hint == "damaged_goods" or any(d["condition"] == "damaged" for d in deliveries):
        category = "damaged_goods"
        dmg_qty = entities.get("shortage_qty") or entities.get("delivered_qty") or 1.0
        shortage_qty = float(dmg_qty)
        financial_impact = round(shortage_qty * unit_price, 2)
        details_list.append(f"Damaged goods reported for {shortage_qty:g} units (est. INR {financial_impact:.2f}).")
    elif claim_hint == "wrong_product":
        category = "wrong_product"
        shortage_qty = float(invoiced_qty or ordered_qty or 1.0)
        financial_impact = round(invoice_total, 2)
        details_list.append("Delivered item does not match ordered/invoiced product SKU.")
    elif inv and not deliveries and claim_hint == "missing_delivery":
        category = "missing_delivery"
        shortage_qty = float(invoiced_qty or 0.0)
        financial_impact = round(invoice_total, 2)
        details_list.append(f"Invoice {inv['invoice_number']} issued for INR {invoice_total:.2f} with no delivery record.")
    elif po and inv and abs(invoice_total - po_total) > 0.01:
        category = "invoice_discrepancy"
        financial_impact = round(abs(invoice_total - po_total), 2)
        details_list.append(
            f"Invoice amount INR {invoice_total:.2f} differs from PO agreed amount INR {po_total:.2f}."
        )
    elif invoiced_qty is not None and effective_delivered is not None and effective_delivered < invoiced_qty:
        category = "quantity_mismatch"
        shortage_qty = round(invoiced_qty - effective_delivered, 2)
        financial_impact = round(shortage_qty * unit_price, 2)
        details_list.append(
            f"Ordered {ordered_qty:g}, Invoiced {invoiced_qty:g}, Delivered {effective_delivered:g} "
            f"-> Shortage of {shortage_qty:g} units (INR {financial_impact:.2f})."
        )
    elif inv and paid_total < invoice_total - 0.01:
        category = "payment_mismatch"
        financial_impact = round(invoice_total - paid_total, 2)
        details_list.append(
            f"Invoice {inv['invoice_number']} is INR {invoice_total:.2f}, recorded payments total INR {paid_total:.2f}."
        )
    else:
        category = claim_hint if claim_hint != "unknown" else "quantity_mismatch"
        details_list.append("Records inspected; awaiting additional discrepancy evidence or ops review.")

    if has_conflicting_evidence:
        details_list.append(
            f"CONFLICT: Buyer evidence indicates {buyer_delivered if buyer_delivered is not None else delivered_qty_db} delivered; "
            f"Supplier counter-evidence asserts {supplier_delivered if supplier_delivered is not None else invoiced_qty} delivered."
        )

    findings = {
        "ordered_qty": ordered_qty,
        "invoiced_qty": invoiced_qty,
        "delivered_qty": effective_delivered,
        "shortage_qty": shortage_qty,
        "unit_price_inr": unit_price,
        "po_total_inr": po_total,
        "invoice_total_inr": invoice_total,
        "paid_total_inr": paid_total,
        "payment_count": len(payments),
        "financial_impact_inr": financial_impact,
        "has_image_evidence": has_image_evidence,
        "has_conflicting_evidence": has_conflicting_evidence,
        "buyer_asserted_delivered": buyer_delivered,
        "supplier_asserted_delivered": supplier_delivered,
        "summary_points": details_list,
    }

    events = _audit(
        state,
        "investigate",
        f"identified_{category}",
        findings,
    )

    return {
        "discrepancy_category": category,
        "findings": findings,
        "audit_events": events,
    }


def evaluate_rules_node(state: AgentState) -> AgentState:
    """Apply Supplier Agreements & Safety Rules."""
    linked = state.get("linked_records") or {}
    inv = linked.get("invoice") or {}
    po = linked.get("po") or {}
    supplier_id = inv.get("supplier_id") or po.get("supplier_id")
    buyer_id = inv.get("buyer_id") or po.get("buyer_id")
    category = state.get("discrepancy_category", "unknown")
    findings = state.get("findings") or {}
    has_conflict = bool(findings.get("has_conflicting_evidence"))

    with get_session() as db:
        rule_eval = evaluate_business_rules(
            db,
            supplier_id=supplier_id,
            buyer_id=buyer_id,
            category=category,
            findings=findings,
            has_conflicting_evidence=has_conflict,
        )

    events = _audit(
        state,
        "evaluate_rules",
        "escalate" if rule_eval["escalation_required"] else "rules_evaluated",
        rule_eval,
    )
    return {
        "rule_evaluation": rule_eval,
        "audit_events": events,
    }


def propose_resolution_node(state: AgentState) -> AgentState:
    """Prepare concrete resolution action and enforce Human-in-the-Loop approval gate."""
    category = state.get("discrepancy_category", "unknown")
    findings = state.get("findings") or {}
    rule_eval = state.get("rule_evaluation") or {}
    linked = state.get("linked_records") or {}
    inv = linked.get("invoice") or {}
    payments = linked.get("payments") or []
    product = state.get("product_match") or {}

    impact = float(findings.get("financial_impact_inr", 0.0) or 0.0)
    shortage_qty = float(findings.get("shortage_qty", 0.0) or 0.0)

    if rule_eval.get("escalation_required"):
        status = "ESCALATED"
        proposal = {
            "action_type": "escalate_ops",
            "amount_inr": impact,
            "requires_approval": True,
            "invoice_number": inv.get("invoice_number"),
            "product_sku": product.get("sku"),
            "qty": shortage_qty,
            "summary": (
                "Conflicting buyer and supplier delivery evidence detected. "
                "Escalated to Operations team for manual reconciliation before any financial settlement."
            ),
        }
    elif rule_eval.get("violations"):
        status = "ON_HOLD"
        proposal = {
            "action_type": "request_clarification",
            "amount_inr": impact,
            "requires_approval": False,
            "invoice_number": inv.get("invoice_number"),
            "summary": "Held by business rules: " + "; ".join(rule_eval["violations"]),
        }
    elif category == "duplicate_payment":
        dup_payment_id = payments[-1]["payment_id"] if len(payments) > 1 else None
        status = "AWAITING_APPROVAL"
        proposal = {
            "action_type": "refund_hold",
            "amount_inr": impact,
            "requires_approval": True,
            "invoice_number": inv.get("invoice_number"),
            "duplicate_payment_id": dup_payment_id,
            "summary": (
                f"Duplicate payment of INR {impact:.2f} on {inv.get('invoice_number')} placed on hold. "
                f"Approve refund initiation for {dup_payment_id}."
            ),
        }
    elif category in ("quantity_mismatch", "damaged_goods", "wrong_product", "missing_delivery"):
        status = "AWAITING_APPROVAL"
        proposal = {
            "action_type": "credit_note",
            "alternative_action_type": "replacement_order",
            "amount_inr": impact,
            "requires_approval": True,
            "invoice_number": inv.get("invoice_number"),
            "product_sku": product.get("sku"),
            "qty": shortage_qty,
            "summary": (
                f"Verified {category.replace('_', ' ')} of {shortage_qty:g} units "
                f"(INR {impact:.2f}) on {inv.get('invoice_number')}. "
                "Requires human approval to issue Credit Note or schedule Replacement Order."
            ),
        }
    else:
        status = "AWAITING_APPROVAL"
        proposal = {
            "action_type": "credit_note",
            "amount_inr": impact,
            "requires_approval": True,
            "invoice_number": inv.get("invoice_number"),
            "summary": f"Proposed financial adjustment of INR {impact:.2f} pending human approval.",
        }

    events = _audit(
        state,
        "propose_resolution",
        f"status_{status}",
        proposal,
    )

    return {
        "status": status,
        "proposed_resolution": proposal,
        "audit_events": events,
    }


def communicate_node(state: AgentState) -> AgentState:
    """Generate clear, neutral Tamil & English messages for Buyer and Supplier."""
    status = state.get("status", "OPEN")
    if status == "AWAITING_CLARIFICATION":
        return {}

    linked = state.get("linked_records") or {}
    inv = linked.get("invoice") or {}
    inv_num = inv.get("invoice_number", "N/A")
    findings = state.get("findings") or {}
    proposal = state.get("proposed_resolution") or {}
    category = state.get("discrepancy_category", "dispute")
    impact = float(findings.get("financial_impact_inr", 0.0) or 0.0)
    shortage = float(findings.get("shortage_qty", 0.0) or 0.0)
    lang = state.get("language", "en")

    # Fetch party preferred languages from DB
    buyer_lang = lang
    supplier_lang = "en"
    with get_session() as db:
        if inv.get("buyer_id"):
            b = db.query(Party).filter(Party.id == inv["buyer_id"]).first()
            if b:
                buyer_lang = b.preferred_language
        if inv.get("supplier_id"):
            s = db.query(Party).filter(Party.id == inv["supplier_id"]).first()
            if s:
                supplier_lang = s.preferred_language

    # Try local open-source LLM for natural wording, else crisp bilingual templates
    llm_buyer = invoke_text_llm(
        f"Write a concise, polite WhatsApp update to the buyer in {'Tamil' if buyer_lang == 'ta' else 'English'}. "
        "Include only the exact verified numbers provided.",
        f"Invoice: {inv_num}, Category: {category}, Status: {status}, Shortage: {shortage}, Amount INR: {impact}, Summary: {proposal.get('summary')}",
    )

    if llm_buyer:
        buyer_msg = llm_buyer
    elif buyer_lang == "ta":
        if status == "ESCALATED":
            buyer_msg = (
                f"வணக்கம். {inv_num} பில் தொடர்பாக வாங்குபவர் மற்றும் விநியோகஸ்தர் சான்றுகள் வேறுபடுகின்றன. "
                f"விசாரணைக்காக Operations குழுவிற்கு மாற்றப்பட்டுள்ளது. (தொகை: ₹{impact:.2f})"
            )
        elif category == "duplicate_payment":
            buyer_msg = (
                f"வணக்கம். {inv_num} பில்லுக்கு ₹{impact:.2f} இரண்டு முறை செலுத்தப்பட்டுள்ளது உறுதி செய்யப்பட்டது. "
                "மீதித் தொகையைத் திரும்பப் பெற Ops ஒப்புதலுக்கு அனுப்பப்பட்டுள்ளது."
            )
        else:
            buyer_msg = (
                f"வணக்கம். {inv_num} பில்லில் {shortage:g} யூனிட் குறைவு (₹{impact:.2f}) கண்டறியப்பட்டுள்ளது. "
                "Credit Note அல்லது மாற்று சரக்கு அனுப்ப மனித ஒப்புதலுக்காக காத்திருக்கிறது."
            )
    else:
        if status == "ESCALATED":
            buyer_msg = (
                f"Update on {inv_num}: Conflicting delivery evidence was submitted by both parties. "
                f"This case has been escalated to our Operations team for review."
            )
        else:
            buyer_msg = f"Update on {inv_num}: {proposal.get('summary', 'Investigation complete, pending approval.')}"

    if supplier_lang == "ta":
        supplier_msg = (
            f"வணக்கம். {inv_num} பில் குறித்து {category} விசாரணை பதிவு செய்யப்பட்டுள்ளது "
            f"(மதிப்பு: ₹{impact:.2f}, நிலை: {status}). ஆட்சேபனை இருந்தால் சான்றுகளைப் பதிவேற்றவும்."
        )
    else:
        if status == "ESCALATED":
            supplier_msg = (
                f"Update on {inv_num}: Thank you for submitting counter-evidence. Because buyer and supplier records conflict, "
                f"the dispute (INR {impact:.2f}) is escalated to Operations before any debit/credit is issued."
            )
        else:
            supplier_msg = (
                f"Notice on {inv_num}: Evidence shows {category.replace('_', ' ')} (INR {impact:.2f}). "
                f"Current status: {status}. You may submit delivery proof or counter-evidence if you dispute this finding."
            )

    events = _audit(
        state,
        "communicate",
        "drafted_bilingual_responses",
        {"buyer_lang": buyer_lang, "supplier_lang": supplier_lang},
    )

    return {
        "buyer_message": buyer_msg,
        "supplier_message": supplier_msg,
        "audit_events": events,
    }
