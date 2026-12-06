"""Context-Aware Floating AI Assistant (Mode A: Business/Transaction Copilot, Mode B: General B2B Assistant)."""

from __future__ import annotations

import re
from typing import Any, Optional

from app.agent.graph import serialize_dispute, submit_dispute_input
from app.db.database import get_session
from app.db.models import (
    ChatMessage,
    DeliveryRecord,
    Dispute,
    Invoice,
    PaymentAllocation,
    PaymentTransaction,
    PurchaseOrder,
    ShopProfile,
    SupplierAgreement,
    Vendor,
)
from app.payments.reconciler import answer_payment_question, get_reconciliation_summary
from app.sie.audio import transcribe_audio
from app.sie.extractor import extract_transaction_entities
from app.sie.language import detect_language
from app.sie.ocr import extract_text_from_image
from app.sie.pdf_reader import extract_text_from_pdf
from app.sie.sie_client import sie_client

_CHALLENGE_PATTERNS = (
    "says everything is correct",
    "system says",
    "this answer is incorrect",
    "incorrect",
    "wrong conclusion",
    "cannot accept",
    "damaged",
    "broken",
    "crushed",
    "leaking",
    "shortage",
    "received only",
    "missing",
    "not delivered",
    "reinvestigate",
    "challenge",
    "discrepancy",
    "never arrived",
    "charged more",
    "overcharged",
    "தவறா",
    "குறைவு",
    "சேதம்",
    "வரவில்லை",
)


def _general_fallback(question: str, lang: str) -> str:
    q = question.lower()
    if "three-way" in q or "3-way" in q or "three way" in q:
        return (
            "Three-way matching verifies three independent documents before approving supplier payment:\n"
            "1. **Purchase Order (PO)**: What your shop ordered (items, quantities, agreed unit rate).\n"
            "2. **Goods Receipt Note (GRN / Delivery Slip)**: What actually arrived at your store and in what condition.\n"
            "3. **Supplier Invoice**: What the supplier billed you for.\n\n"
            "A match passes only when quantities, SKUs, and rates align within agreed tolerances. Even if three-way matching passes, payment reconciliation stays separate so paid vs. unpaid status is never assumed."
        )
    if "credit note" in q:
        return (
            "A **Credit Note** is a formal commercial adjustment document issued by a supplier reducing the amount you owe on an invoice.\n\n"
            "Use it when goods arrive damaged, short-delivered, wrong-SKU, or billed above the agreed PO price. Once approved, it offsets your payable balance or creates an adjustment against the next bill."
        )
    if "neft" in q or "imps" in q or "upi" in q:
        return (
            "**NEFT vs IMPS for B2B Supplier Payments:**\n"
            "- **IMPS**: Real-time 24x7 instant settlement (ideal for urgent stock releases, typically capped at ₹5 lakh per transaction), generates an immediate RRN/UTR reference.\n"
            "- **NEFT**: Batch-settled electronically 24x7 in half-hourly intervals with no RBI minimum/maximum limit — preferred for larger wholesale settlements.\n"
            "- **Always keep the UTR / RRN number** to reconcile against supplier invoices accurately."
        )
    if "late" in q or "supplier" in q or "delay" in q:
        return (
            "When a supplier repeatedly delivers late:\n"
            "1. Log every delivery timestamp vs. PO date in your Goods Receipts.\n"
            "2. Review SLA terms in Supplier Agreements (claim windows and delivery commitments).\n"
            "3. Share an itemized vendor performance summary during monthly settlement rather than ad-hoc calls.\n"
            "4. Split critical fast-moving SKUs across a backup distributor to prevent stockouts."
        )
    if "draft" in q or "message" in q:
        if lang == "ta":
            return (
                "மாதிரி சப்ளையர் செய்தி:\n\n"
                "\"வணக்கம், எங்கள் கொள்முதல் ஆர்டர் மற்றும் இன்வாய்ஸ் விவரங்களை சரிபார்த்து, நிலுவை தொகை / குறைபாடு குறித்த புதுப்பிப்பை பகிரவும். நன்றி.\""
            )
        return (
            "Here is a professional supplier message template:\n\n"
            "\"Hello [Supplier Name], regarding PO [PO-Number] / Invoice [INV-Number], our receiving records show [brief issue]. "
            "Could you please review the attached supporting details and confirm a replacement or credit note by [Date]? Thank you.\""
        )
    if "document" in q or "maintain" in q:
        return (
            "Essential B2B retail audit trail documents:\n"
            "1. **Purchase Orders** (dated with agreed unit price)\n"
            "2. **Signed Delivery Challans / GRNs** (noting shortages or damage on arrival)\n"
            "3. **Tax Invoices** (GSTIN, HSN/SKU, unit rates)\n"
            "4. **Verified Payment Evidence** (UPI screenshots with UTR, NEFT/IMPS advice, bank CSV statements)\n"
            "5. **Credit/Debit Notes & Dispute Approvals**"
        )
    return (
        "Ask me about three-way matching, credit notes, NEFT vs IMPS, supplier escalations, "
        "documentation best practices, or drafting vendor messages — or ask about any specific order, invoice, or payment in your ledger."
    )


def _handle_general_mode(message: str, language: str) -> dict[str, Any]:
    lang = language if language in ("en", "ta") else detect_language(message)
    sys_prompt = (
        "You are an expert B2B retail & wholesale operations advisor for Indian shopkeepers (English & Tamil). "
        "Answer clearly, concisely, and practically using markdown bullet points or tables when useful. "
        "Do NOT invent fake account numbers or fake database transactions. Respond in Tamil if the user writes in Tamil or requests 'ta'."
    )
    llm_reply = sie_client.chat_complete(
        [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": f"Language preference: {lang}\nQuestion: {message}"},
        ],
        max_tokens=450,
        temperature=0.25,
    )
    reply = llm_reply or _general_fallback(message, lang)
    return {
        "mode": "general",
        "intent": "general_advisory",
        "language": lang,
        "answer": reply,
        "used_sie_llm": bool(llm_reply),
        "suggested_actions": [
            {"label": "View Transactions", "type": "navigate", "page": "transactions"},
            {"label": "Open Reports & Analytics", "type": "navigate", "page": "reports"},
        ],
    }


def _detect_assistant_intent(
    msg: str,
    ctx: dict[str, Any],
    file_path: Optional[str],
    action_hint: Optional[str],
) -> str:
    """Automatically infer whether the user expects 'business' ledger context or 'general' advisory."""
    if file_path or action_hint in (
        "challenge",
        "missing_info",
        "report_discrepancy",
        "add_evidence",
        "reinvestigate",
    ):
        return "business"

    q = (msg or "").lower()
    if any(pat in q for pat in _CHALLENGE_PATTERNS):
        return "business"

    # Explicit record or vendor references always route to business context
    if re.search(r"\b(INV|PO|PAY|DSP|DEL)[-_]?\d+\b", msg, re.I):
        return "business"

    business_cues = (
        "this invoice",
        "this order",
        "this po",
        "this payment",
        "this dispute",
        "this vendor",
        "my invoice",
        "my payment",
        "my order",
        "my dispute",
        "our order",
        "have i paid",
        "already paid",
        "outstanding",
        "unpaid",
        "unresolved",
        "summarize workspace",
        "open disputes",
        "flagged",
        "need my attention",
        "needs attention",
        "what happened",
        "abc",
        "kaveri",
        "surya",
        "maggi",
        "parle",
        "salt",
        "atta",
    )
    if any(cue in q for cue in business_cues):
        return "business"

    general_cues = (
        "what is ",
        "explain ",
        "difference between",
        "how should i",
        "what documents",
        "meaning of",
        "credit note",
        "three-way matching",
        "3-way matching",
        "neft",
        "imps",
        "help me draft",
    )
    if any(cue in q for cue in general_cues):
        return "general"

    # If user has an active record in context and asks a follow-up ("why is it...", "how much..."), use business
    if ctx and any(ctx.get(k) for k in ("invoice_number", "po_number", "payment_id", "dispute_id", "vendor_id")):
        if any(w in q for w in ("why", "status", "paid", "pending", "match", "balance", "charged", "it", "this")):
            return "business"

    return "general" if len(q.split()) <= 10 and "?" in q and not ctx else "business"


def _collect_context_bundle(
    db,
    context: dict[str, Any],
    message: str,
) -> dict[str, Any]:
    """Gather exact PO, Invoice, Delivery, Payment, Dispute, and Vendor records matching context or message."""
    entities = extract_transaction_entities(message)
    inv_num = (
        (context.get("invoice_number") or "").strip().upper()
        or entities.invoice_number
    )
    po_num = (
        (context.get("po_number") or "").strip().upper()
        or entities.po_number
    )
    dispute_id = (context.get("dispute_id") or "").strip().upper() or None
    payment_id = (context.get("payment_id") or "").strip().upper() or None
    vendor_id = (context.get("vendor_id") or "").strip() or None

    # Resolve payment mention in message (PAY-xxx)
    if not payment_id:
        m_pay = re.search(r"\b(PAY[-_]?[A-Z0-9]+)\b", message, re.I)
        if m_pay:
            payment_id = m_pay.group(1).upper().replace("_", "-")

    # Resolve dispute mention in message (DSP-xxx)
    if not dispute_id:
        m_dsp = re.search(r"\b(DSP[-_]?[A-Z0-9]+)\b", message, re.I)
        if m_dsp:
            dispute_id = m_dsp.group(1).upper().replace("_", "-")

    inv_row = db.query(Invoice).filter(Invoice.invoice_number == inv_num).first() if inv_num else None
    if inv_row and not po_num and inv_row.po_number:
        po_num = inv_row.po_number
    if inv_row and not vendor_id:
        vendor_id = inv_row.vendor_id

    po_row = db.query(PurchaseOrder).filter(PurchaseOrder.po_number == po_num).first() if po_num else None
    if po_row and not inv_row:
        inv_row = db.query(Invoice).filter(Invoice.po_number == po_row.po_number).first()
        if inv_row:
            inv_num = inv_row.invoice_number
    if po_row and not vendor_id:
        vendor_id = po_row.vendor_id

    pay_row = db.query(PaymentTransaction).filter(PaymentTransaction.payment_id == payment_id).first() if payment_id else None
    if pay_row:
        if not inv_num and pay_row.invoice_number:
            inv_num = pay_row.invoice_number
            inv_row = db.query(Invoice).filter(Invoice.invoice_number == inv_num).first()
        if not vendor_id and pay_row.vendor_id:
            vendor_id = pay_row.vendor_id

    disp_row = db.query(Dispute).filter(Dispute.id == dispute_id).first() if dispute_id else None
    if disp_row:
        if not inv_num and disp_row.invoice_number:
            inv_num = disp_row.invoice_number
            inv_row = db.query(Invoice).filter(Invoice.invoice_number == inv_num).first()
        if not po_num and disp_row.po_number:
            po_num = disp_row.po_number
            po_row = db.query(PurchaseOrder).filter(PurchaseOrder.po_number == po_num).first()
        if not vendor_id and disp_row.vendor_id:
            vendor_id = disp_row.vendor_id

    # Vendor name fuzzy resolution if vendor_id still unknown
    vendor_row = db.query(Vendor).filter(Vendor.id == vendor_id).first() if vendor_id else None
    if not vendor_row:
        candidate_name = entities.party_name or entities.counterparty_name or ""
        if candidate_name:
            for v in db.query(Vendor).all():
                if candidate_name.lower() in v.name.lower() or v.name.lower() in candidate_name.lower():
                    vendor_row = v
                    vendor_id = v.id
                    break
        if not vendor_row:
            q_lower = message.lower()
            for v in db.query(Vendor).all():
                first_tok = v.name.split()[0].lower()
                if v.name.lower() in q_lower or (len(first_tok) >= 3 and first_tok in q_lower):
                    vendor_row = v
                    vendor_id = v.id
                    break

    deliveries = []
    if inv_num:
        deliveries = db.query(DeliveryRecord).filter(DeliveryRecord.invoice_number == inv_num).all()
    elif po_num:
        deliveries = db.query(DeliveryRecord).filter(DeliveryRecord.po_number == po_num).all()

    linked_disputes = []
    if disp_row:
        linked_disputes = [serialize_dispute(disp_row.id)]
    elif inv_num:
        linked_disputes = [
            serialize_dispute(d.id)
            for d in db.query(Dispute).filter(Dispute.invoice_number == inv_num).order_by(Dispute.created_at.desc()).all()
        ]
    elif vendor_id:
        linked_disputes = [
            serialize_dispute(d.id)
            for d in db.query(Dispute).filter(Dispute.vendor_id == vendor_id).order_by(Dispute.created_at.desc()).all()
        ]

    return {
        "invoice": inv_row,
        "po": po_row,
        "payment": pay_row,
        "dispute": disp_row,
        "vendor": vendor_row,
        "deliveries": deliveries,
        "disputes": linked_disputes,
        "entities": entities,
    }


def _suggested_actions_for_bundle(bundle: dict[str, Any]) -> list[dict[str, Any]]:
    actions: list[dict[str, Any]] = []
    inv = bundle.get("invoice")
    po = bundle.get("po")
    pay = bundle.get("payment")
    disp = bundle.get("dispute")
    vendor = bundle.get("vendor")

    if inv:
        actions.append({"label": f"View {inv.invoice_number}", "type": "open_transaction", "invoice_number": inv.invoice_number})
        if po:
            actions.append({"label": f"Compare with {po.po_number}", "type": "open_transaction", "invoice_number": inv.invoice_number, "tab": "matching"})
        actions.append({"label": "Check Payments", "type": "navigate", "page": "reconciliation", "invoice_number": inv.invoice_number})
        actions.append({"label": "Open Dispute", "type": "open_dispute_modal", "invoice_number": inv.invoice_number, "vendor_id": inv.vendor_id})
    if pay:
        actions.append({"label": f"View {pay.payment_id}", "type": "navigate", "page": "payment-history", "payment_id": pay.payment_id})
        if pay.invoice_number:
            actions.append({"label": f"Related Invoice {pay.invoice_number}", "type": "open_transaction", "invoice_number": pay.invoice_number})
    if disp:
        actions.append({"label": f"Inspect {disp.id}", "type": "open_dispute", "dispute_id": disp.id})
        actions.append({"label": "Draft & Send Message", "type": "draft_message", "dispute_id": disp.id, "vendor_id": disp.vendor_id, "contact_id": disp.contact_id, "invoice_number": disp.invoice_number})
    if vendor:
        actions.append({"label": f"Vendor: {vendor.name}", "type": "open_vendor", "vendor_id": vendor.id})
        actions.append({"label": "Send Message to Vendor", "type": "send_vendor_message", "vendor_id": vendor.id, "invoice_number": inv.invoice_number if inv else None, "dispute_id": disp.id if disp else None})

    # Deduplicate by label while preserving order
    seen = set()
    uniq = []
    for a in actions:
        if a["label"] not in seen:
            seen.add(a["label"])
            uniq.append(a)
    return uniq[:4]


def _extract_attachment_text(file_path: Optional[str]) -> tuple[str, str]:
    """Return (extracted_text, detected_format) from an uploaded image/audio/PDF attachment."""
    if not file_path:
        return "", "text"
    low = file_path.lower()
    if low.endswith((".wav", ".mp3", ".ogg", ".m4a", ".webm")):
        res = transcribe_audio(file_path)
        return (res.text or ""), "audio"
    if low.endswith(".pdf"):
        res = extract_text_from_pdf(file_path)
        return res.text or "", "pdf"
    res = extract_text_from_image(file_path)
    return res.text or "", "image"


def handle_assistant_message(
    message: str,
    mode: str = "auto",
    context: Optional[dict[str, Any]] = None,
    language: str = "en",
    file_path: Optional[str] = None,
    action_hint: Optional[str] = None,
    confirm_challenge: bool = False,
) -> dict[str, Any]:
    """
    Context-aware assistant router:
    Automatically detects business-context Q&A, AI decision challenges, or general B2B advisory
    unless an explicit mode ('business' or 'general') is requested.
    """
    ctx = context or {}
    msg = (message or "").strip()

    attachment_text, attachment_fmt = _extract_attachment_text(file_path)
    combined_input = f"{msg}\n{attachment_text}".strip() if attachment_text else msg

    resolved_mode = mode if mode in ("business", "general") else _detect_assistant_intent(
        combined_input or msg, ctx, file_path, action_hint
    )

    if resolved_mode == "general" and not file_path and action_hint not in (
        "challenge",
        "missing_info",
        "report_discrepancy",
        "add_evidence",
        "reinvestigate",
    ):
        return _handle_general_mode(msg, language)

    lang = language if language in ("en", "ta") else detect_language(combined_input or msg)
    pay_summary = get_reconciliation_summary()

    with get_session() as db:
        bundle = _collect_context_bundle(db, ctx, combined_input or msg)
        inv = bundle["invoice"]
        po = bundle["po"]
        vendor = bundle["vendor"]
        deliveries = bundle["deliveries"]
        disputes = bundle["disputes"]
        inv_pay_info = (
            next((r for r in pay_summary["invoices"] if r["invoice_number"] == inv.invoice_number), None)
            if inv
            else None
        )

        q_lower = (combined_input or msg).lower()
        is_challenge = (
            action_hint in ("challenge", "missing_info", "report_discrepancy", "add_evidence", "reinvestigate")
            or any(pat in q_lower for pat in _CHALLENGE_PATTERNS)
            or bool(file_path)
        )

        # --- CRITICAL SCENARIO: Shopkeeper challenges an earlier AI / system conclusion or reports discrepancy ---
        if is_challenge and (inv or po or bundle["dispute"] or vendor or file_path):
            prev_conclusion = "No prior discrepancy recorded."
            if bundle["dispute"]:
                d_ser = serialize_dispute(bundle["dispute"].id)
                prev_conclusion = f"Dispute {d_ser['id']} currently status={d_ser['status']}: {d_ser.get('summary') or ''}"
            elif inv and po:
                if po.ordered_qty == inv.invoiced_qty and po.total_amount_inr == inv.total_amount_inr:
                    prev_conclusion = (
                        f"{po.po_number} and {inv.invoice_number} ({inv.raw_product_name}) previously matched cleanly on quantity "
                        f"({inv.invoiced_qty:g} units) and amount (₹{inv.total_amount_inr:,.2f}); GRN status: {inv.grn_status}, Payment status: {inv.payment_status}."
                    )
                else:
                    prev_conclusion = (
                        f"PO {po.po_number} (qty {po.ordered_qty:g}, ₹{po.total_amount_inr:,.2f}) vs Invoice {inv.invoice_number} "
                        f"(qty {inv.invoiced_qty:g}, ₹{inv.total_amount_inr:,.2f}); GRN status: {inv.grn_status}."
                    )
            elif inv:
                prev_conclusion = f"Invoice {inv.invoice_number} (₹{inv.total_amount_inr:,.2f}, GRN: {inv.grn_status}, Payment: {inv.payment_status})."

            ev_list = []
            for deliv in deliveries:
                ev_list.append(f"GRN {deliv.delivery_id}: delivered {deliv.delivered_qty:g}, condition={deliv.condition}")
            if inv_pay_info and inv_pay_info.get("successful_paid_inr"):
                ev_list.append(f"Verified payments: ₹{inv_pay_info['successful_paid_inr']:,.2f} ({inv_pay_info['payment_status']})")
            if file_path:
                ev_list.append(f"Uploaded shopkeeper attachment ({attachment_fmt}): {attachment_text[:140] or 'Attached file ready for inspection'}")

            created_dispute = None
            # Only trigger/mutate a dispute workflow when user explicitly confirms OR attached new supporting evidence
            if confirm_challenge or file_path:
                target_disp_id = bundle["dispute"].id if bundle["dispute"] else None
                created_dispute = submit_dispute_input(
                    raw_input=combined_input or "Shopkeeper reported discrepancy and requested reinvestigation.",
                    input_format=attachment_fmt if file_path else "text",
                    submitted_by="buyer",
                    file_path=file_path,
                    dispute_id=target_disp_id,
                    vendor_id=vendor.id if vendor else (inv.vendor_id if inv else None),
                    record_chat=False,
                )

            rec_action = (
                created_dispute.get("proposed_resolution", {}).get("summary")
                if created_dispute
                else (
                    "Open a formal dispute for human review & request replacement/credit note from supplier"
                    + (" (attach delivery photo or damaged goods slip for faster supplier sign-off)." if not file_path else ".")
                )
            )
            from app.intelligence.scanner import record_transaction_contradiction

            recorded_finding = record_transaction_contradiction(
                invoice_number=inv.invoice_number if inv else None,
                po_number=po.po_number if po else None,
                vendor_id=vendor.id if vendor else (inv.vendor_id if inv else None),
                statement=msg or attachment_text[:200],
                previous_conclusion=prev_conclusion,
                file_path=file_path,
                dispute_id=created_dispute["id"] if created_dispute else (bundle["dispute"].id if bundle["dispute"] else None),
            )
            challenge_card = {
                "finding_id": recorded_finding.get("id"),
                "previous_conclusion": prev_conclusion,
                "shopkeeper_statement": msg or attachment_text[:200],
                "evidence_available": ev_list or ["Shopkeeper verbal statement only (no photo/slip uploaded yet)"],
                "updated_findings": (
                    f"Reassessment logged as Finding {recorded_finding.get('id')} for {(inv.invoice_number if inv else (po.po_number if po else 'transaction'))}: "
                    f"earlier document match cannot override physical receiving condition or shopkeeper report."
                    + (f" Dispute {created_dispute['id']} updated/created -> {created_dispute['status']}." if created_dispute else " Original approved records remain unchanged until you submit/approve.")
                ),
                "recommended_resolution": rec_action,
                "requires_approval": True,
                "dispute_id": created_dispute["id"] if created_dispute else (bundle["dispute"].id if bundle["dispute"] else None),
            }
            ans = (
                f"**Transaction Reassessment**\n\n"
                f"Earlier records showed no discrepancy, so I have preserved existing records untouched and logged your challenge context.\n\n"
                + (
                    f"A dispute record (**{created_dispute['id']}**, status: `{created_dispute['status']}`) has been prepared for your human approval."
                    if created_dispute
                    else "Would you like to submit this challenge to open a dispute for human approval or attach supporting photos/slips?"
                )
            )
            suggested = []
            if created_dispute:
                suggested.append({"label": f"Review Dispute {created_dispute['id']}", "type": "open_dispute", "dispute_id": created_dispute["id"]})
            else:
                suggested.append({
                    "label": "Confirm & Reinvestigate Transaction",
                    "type": "confirm_challenge",
                    "message": msg or "Shopkeeper challenges previous match and requests reinvestigation.",
                    "invoice_number": inv.invoice_number if inv else None,
                    "vendor_id": vendor.id if vendor else None,
                })
            suggested.append({"label": "Attach Supporting Photo / Slip", "type": "trigger_attach"})
            suggested.extend(_suggested_actions_for_bundle(bundle)[:2])
            return {
                "mode": "business",
                "intent": "challenge_reassessment",
                "language": lang,
                "answer": ans,
                "challenge_card": challenge_card,
                "dispute": created_dispute,
                "suggested_actions": suggested,
            }

        # --- Payment / Outstanding / "Already paid" Q&A ---
        if any(k in q_lower for k in ("paid", "payment", "outstanding", "balance", "upi", "utr", "neft", "imps", "duplicate", "overpaid", "i paid", "we paid")):
            pay_query = msg
            if inv and inv.invoice_number not in msg.upper():
                pay_query = f"{msg} (regarding {inv.invoice_number})"
            elif vendor and vendor.name.lower() not in q_lower:
                pay_query = f"{msg} for {vendor.name}"
            p_res = answer_payment_question(pay_query)
            # If user asked "I already paid why outstanding", enrich with pending/unverified/duplicate context
            extra_note = ""
            if inv_pay_info and inv_pay_info.get("non_successful_attempts"):
                extra_note = "\n\nNote: Non-successful / unverified payment records exist on this invoice and are excluded from confirmed paid totals until verified."
            return {
                "mode": "business",
                "intent": p_res.get("intent", "payment_qa"),
                "language": lang,
                "answer": (p_res.get("answer") or "") + extra_note,
                "payment_data": p_res,
                "suggested_actions": _suggested_actions_for_bundle(bundle) or [
                    {"label": "Open Payment Reconciliation", "type": "navigate", "page": "reconciliation"}
                ],
            }

        # --- Unresolved disputes query ---
        if "dispute" in q_lower or "unresolved" in q_lower or "pending approval" in q_lower:
            open_disps = [
                serialize_dispute(d.id)
                for d in db.query(Dispute).filter(Dispute.status != "RESOLVED").order_by(Dispute.created_at.desc()).all()
            ]
            if vendor:
                open_disps = [d for d in open_disps if d.get("vendor_id") == vendor.id]
            if not open_disps:
                ans = f"There are currently **0 unresolved disputes**{' for ' + vendor.name if vendor else ''}."
            else:
                lines = [f"Found **{len(open_disps)} unresolved dispute(s)**{' for ' + vendor.name if vendor else ''}:", ""]
                for d in open_disps[:6]:
                    impact = (d.get("findings") or {}).get("financial_impact_inr", 0)
                    lines.append(
                        f"- **{d['id']}** ({d.get('vendor_name')}) · {d.get('invoice_number') or 'Unlinked'} · "
                        f"`{d.get('category')}` · `{d.get('status')}` · Impact ₹{impact:,.2f}"
                    )
                ans = "\n".join(lines)
            actions = [{"label": f"Inspect {d['id']}", "type": "open_dispute", "dispute_id": d["id"]} for d in open_disps[:3]]
            return {
                "mode": "business",
                "intent": "disputes_lookup",
                "language": lang,
                "answer": ans,
                "suggested_actions": actions or [{"label": "Go to Disputes", "type": "navigate", "page": "disputes"}],
            }

        # --- Attention-required / Flagged findings query ---
        if any(k in q_lower for k in ("need my attention", "needs attention", "flagged", "proactive", "attention required", "risks")):
            from app.intelligence.scanner import get_intelligence_summary, list_findings

            if inv or po:
                target_inv = inv.invoice_number if inv else None
                f_rows = [
                    r for r in list_findings(status="open", invoice_number=target_inv)
                ] + [r for r in list_findings(status="in_review", invoice_number=target_inv)] + [
                    r for r in list_findings(status="disputed", invoice_number=target_inv)
                ]
                if not f_rows:
                    ans = f"No open proactive findings are currently flagged for **{target_inv or (po.po_number if po else 'this record')}**."
                else:
                    lines = [f"**Proactive Findings for {target_inv or (po.po_number if po else '')}:**", ""]
                    for r in f_rows[:5]:
                        lines.append(f"- **[{r['severity']}] {r['id']}**: {r['title']} — {r['description']} (Impact ₹{r['financial_impact_inr']:,.2f})")
                    ans = "\n".join(lines)
                return {
                    "mode": "business",
                    "intent": "proactive_findings_lookup",
                    "language": lang,
                    "answer": ans,
                    "suggested_actions": _suggested_actions_for_bundle(bundle),
                }

            intel = get_intelligence_summary()
            sevs = intel.get("severity_counts", {})
            top_f = intel.get("findings", [])[:5]
            lines = [
                f"**Proactive Attention Summary ({intel['kpis']['open_findings']} active findings across {intel['kpis']['transactions_requiring_attention']} transactions):**",
                f"- Severity: **{sevs.get('Critical', 0)} Critical**, **{sevs.get('High', 0)} High**, **{sevs.get('Medium', 0)} Medium**, **{sevs.get('Low', 0)} Low**",
                "",
            ]
            for r in top_f:
                lines.append(f"- **[{r['severity']}]** {r['title']} — ₹{r['financial_impact_inr']:,.2f}")
            return {
                "mode": "business",
                "intent": "proactive_attention_summary",
                "language": lang,
                "answer": "\n".join(lines),
                "suggested_actions": [
                    {"label": "Open Overview Triage", "type": "navigate", "page": "overview"},
                    {"label": "Inspect All Findings", "type": "navigate", "page": "ai-insights"},
                ],
            }

        # --- Specific Invoice / PO / Delivery / Price explanation ---
        if inv or po:
            facts_lines = []
            if po:
                facts_lines.append(f"PO `{po.po_number}`: {po.ordered_qty:g} units of {po.raw_product_name} @ ₹{po.agreed_unit_price_inr:,.2f} = ₹{po.total_amount_inr:,.2f}")
            if inv:
                facts_lines.append(
                    f"Invoice `{inv.invoice_number}`: {inv.invoiced_qty:g} units @ ₹{inv.unit_price_inr:,.2f} = ₹{inv.total_amount_inr:,.2f} "
                    f"(Status: {inv.status}, Order: {inv.order_status}, GRN: {inv.grn_status}, Payment: {inv.payment_status})"
                )
            if deliveries:
                for d in deliveries:
                    facts_lines.append(f"GRN `{d.delivery_id}`: delivered {d.delivered_qty:g} units, condition=`{d.condition}` ({d.notes or 'No notes'})")
            else:
                facts_lines.append("GRN: No goods receipt recorded yet.")
            if inv_pay_info:
                facts_lines.append(
                    f"Payments: Paid ₹{inv_pay_info['successful_paid_inr']:,.2f} / ₹{inv_pay_info['invoice_amount_inr']:,.2f} "
                    f"(Outstanding ₹{inv_pay_info['outstanding_inr']:,.2f}, Status: {inv_pay_info['payment_status']})"
                )
            if disputes:
                for ds in disputes[:2]:
                    facts_lines.append(f"Dispute `{ds['id']}`: category=`{ds['category']}`, status=`{ds['status']}` — {ds.get('summary')}")

            facts_block = "\n".join(f"- {l}" for l in facts_lines)
            llm_explain = sie_client.chat_complete(
                [
                    {
                        "role": "system",
                        "content": (
                            "You are VyaparLedger AI Business Assistant. Answer the shopkeeper's question strictly using ONLY the verified database facts provided. "
                            "Never change numbers or invent records. Highlight any price variance, GRN pending/shortage gap, or payment mismatch clearly."
                        ),
                    },
                    {"role": "user", "content": f"Question: {msg}\n\nVerified Database Facts:\n{facts_block}"},
                ],
                max_tokens=360,
                temperature=0.1,
            )
            answer = llm_explain or f"**Verified Record Summary:**\n\n{facts_block}"
            return {
                "mode": "business",
                "intent": "transaction_context_qa",
                "language": lang,
                "answer": answer,
                "used_sie_llm": bool(llm_explain),
                "suggested_actions": _suggested_actions_for_bundle(bundle),
            }

        # --- Vendor overview fallback ---
        if vendor:
            v_invs = [r for r in pay_summary["invoices"] if r["vendor_id"] == vendor.id]
            tot_val = sum(r["invoice_amount_inr"] for r in v_invs)
            tot_out = sum(max(0.0, r["outstanding_inr"]) for r in v_invs)
            ans = (
                f"**{vendor.name}** ({vendor.category}, {vendor.city})\n\n"
                f"- Invoices: **{len(v_invs)}** · Total Invoiced: **₹{tot_val:,.2f}**\n"
                f"- Total Outstanding: **₹{tot_out:,.2f}**\n"
                f"- Disputes Linked: **{len(disputes)}**"
            )
            return {
                "mode": "business",
                "intent": "vendor_overview",
                "language": lang,
                "answer": ans,
                "suggested_actions": _suggested_actions_for_bundle(bundle),
            }

        # --- Portfolio summary ---
        k = pay_summary["kpis"]
        open_count = db.query(Dispute).filter(Dispute.status != "RESOLVED").count()
        ans = (
            f"**Sri Stores — Live Transaction Overview**\n\n"
            f"- Invoices tracked: **{k['total_invoices']}** (Total ₹{k['total_invoiced_inr']:,.2f})\n"
            f"- Successfully Paid: **₹{k['total_paid_inr']:,.2f}** · Outstanding: **₹{k['total_outstanding_inr']:,.2f}**\n"
            f"- Active Disputes / Pending Review: **{open_count}** · Duplicate Alerts: **{k['duplicate_alerts']}**\n\n"
            "Select any invoice, transaction, payment, or vendor in the app to lock context, or ask a question about a specific vendor/invoice."
        )
        return {
            "mode": "business",
            "intent": "workspace_summary",
            "language": lang,
            "answer": ans,
            "suggested_actions": [
                {"label": "View Transactions", "type": "navigate", "page": "transactions"},
                {"label": "Pending Approvals", "type": "navigate", "page": "approvals"},
                {"label": "Payment Reconciliation", "type": "navigate", "page": "reconciliation"},
            ],
        }
