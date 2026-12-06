"""Structured transaction entity extraction (Local Open-Source LLM + Multilingual Fallback)."""

from __future__ import annotations

import re
from typing import Optional

from pydantic import BaseModel, Field

from app.agent.llm import invoke_structured_llm
from app.sie.language import normalize_spoken_tamil_quantities, normalize_tamil_hints
from app.sie.sie_client import sie_client


class ExtractedEntities(BaseModel):
    party_name: Optional[str] = Field(default=None, description="Buyer or supplier name mentioned")
    counterparty_name: Optional[str] = Field(default=None, description="Other party mentioned")
    invoice_number: Optional[str] = Field(default=None, description="Invoice ID like INV-1024")
    po_number: Optional[str] = Field(default=None, description="Purchase order ID like PO-501")
    utr_reference: Optional[str] = Field(default=None, description="UPI/UTR/bank transaction ref")
    product_raw: Optional[str] = Field(default=None, description="Product name or description")
    ordered_qty: Optional[float] = Field(default=None, description="Ordered quantity if stated")
    invoiced_qty: Optional[float] = Field(default=None, description="Invoiced quantity if stated")
    delivered_qty: Optional[float] = Field(default=None, description="Delivered/received quantity if stated")
    shortage_qty: Optional[float] = Field(default=None, description="Shortage/missing quantity if stated")
    amount_inr: Optional[float] = Field(default=None, description="Monetary amount in INR if stated")
    claim_type: str = Field(
        default="unknown",
        description=(
            "One of: quantity_mismatch, invoice_discrepancy, payment_mismatch, "
            "duplicate_payment, wrong_product, damaged_goods, missing_delivery, "
            "unmatched_transaction, supplier_counter_evidence, unknown"
        ),
    )
    extraction_confidence: float = Field(default=0.75)
    summary: str = Field(default="")


KNOWN_PARTIES = [
    ("Sri Stores", ["sri stores", "ஸ்ரீ ஸ்டோர்ஸ்"]),
    ("ABC Distributors", ["abc distributors", "abc", "ஏபிசி"]),
    ("Kaveri FMCG Wholesale", ["kaveri fmcg", "kaveri", "காவேரி", "காவெரி"]),
    ("Surya Dairy & Beverages", ["surya dairy", "surya", "சூர்யா"]),
]

KNOWN_PRODUCT_PATTERNS = [
    r"(mag+i+\s*(?:12\s*pcs|family\s*pac?k|carton|box|noodles)?)",
    r"(மேகி(?:\s*பாக்ஸ்|\s*பெட்டி|\s*நூடுல்ஸ்)?|மாகி)",
    r"(aashirva+d\s*atta(?:\s*5\s*kg)?|ashirvad\s*atta|ஆசீர்வாத்\s*ஆட்டா|கோதுமை\s*மாவு)",
    r"(tata\s*salt(?:\s*1\s*kg|\s*carton)?|டாடா\s*உப்பு|டாட்டாவுப்)",
    r"(parle[\s-]*g(?:\s*gold|\s*biscuit|\s*case)?|பார்லே\s*ஜி|பார்லேஜி|பார்லைசி)",
    r"(surya\s*milk(?:\s*crate)?|milk\s*crate|பால்\s*கிரேட்)",
]


def _regex_extract(text: str, role: str = "buyer") -> ExtractedEntities:
    glossed = normalize_tamil_hints(text)
    lower = glossed.lower()

    inv_match = re.search(r"\b(INV[-_]?\d+)\b", glossed, re.IGNORECASE)
    po_match = re.search(r"\b(PO[-_]?\d+)\b", glossed, re.IGNORECASE)
    utr_match = re.search(r"\b(UPI[A-Z0-9]{6,}|UTR[A-Z0-9]{4,})\b", glossed, re.IGNORECASE)

    invoice_number = inv_match.group(1).upper().replace("_", "-") if inv_match else None
    po_number = po_match.group(1).upper().replace("_", "-") if po_match else None
    utr_reference = utr_match.group(1).upper() if utr_match else None

    party_name = None
    counterparty_name = None
    for canonical, triggers in KNOWN_PARTIES:
        if any(t in lower or t in text for t in triggers):
            if party_name is None:
                party_name = canonical
            elif counterparty_name is None and canonical != party_name:
                counterparty_name = canonical

    product_raw = None
    earliest_pos: int | None = None
    for pat in KNOWN_PRODUCT_PATTERNS:
        m = re.search(pat, text, re.IGNORECASE)
        if m and (earliest_pos is None or m.start() < earliest_pos):
            earliest_pos = m.start()
            product_raw = m.group(1).strip()

    # Extract quantities tied to ordered / invoiced / delivered / shortage / received
    qty_text = normalize_spoken_tamil_quantities(text).lower()
    ordered_qty = None
    invoiced_qty = None
    delivered_qty = None
    shortage_qty = None

    m_ord = re.search(r"(?:order(?:ed)?|po)\b[^\d.!,\n]{0,18}(\d+(?:\.\d+)?)", lower)
    if not m_ord:
        m_ord = re.search(
            r"(\d+(?:\.\d+)?)\s*(?:boxes?|bags?|packs?|packets?|cartons?|pcs|பாக்ஸ்|பாக்கேட்|பெட்டி)?\s*(?:மேகி|மாகி|ஆட்டா|உப்பு|பார்லே)?\s*(?:ஆடர்|order(?:ed)?)",
            qty_text,
        )
    if m_ord:
        ordered_qty = float(m_ord.group(1))

    m_inv = re.search(r"(?:invoic(?:e|ed)|billed?)\b[^\d.!,\n]{0,18}(\d+(?:\.\d+)?)", lower)
    if m_inv:
        invoiced_qty = float(m_inv.group(1))

    m_del = re.search(r"(?:deliver(?:ed)?|receiv(?:ed)?|got)\b[^\d.!,\n]{0,18}(\d+(?:\.\d+)?)", lower)
    if m_del:
        delivered_qty = float(m_del.group(1))
    else:
        m_del_rev = re.search(
            r"(\d+(?:\.\d+)?)[ \t]*(?:boxes?|bags?|packs?|packets?|cartons?|pcs|பாக்ஸ்|பாக்கேட்|பெட்டி)?[ \t]*(?:only[ \t]*|மட்டும்[ \t]*|மட்டும்தான்[ \t]*|மாட்டும்தா[ \t]*)?(?:delivered|received|வந்தது|கிடைத்தது|வந்திருக்கு)",
            qty_text,
        )
        if m_del_rev:
            delivered_qty = float(m_del_rev.group(1))

    m_short = re.search(
        r"(\d+(?:\.\d+)?)[ \t]*(?:boxes?|bags?|packs?|packets?|cartons?|pcs|பாக்ஸ்|பாக்கேட்|பெட்டி)?[ \t]*(?:short(?:age)?|missing|less|குறைவு|குறைவாக|குறைவாருக்கு)",
        qty_text,
    )
    if not m_short:
        m_short = re.search(r"(?:short(?:age)?|missing|less|குறைவு|குறைவாக|குறைவாருக்கு)\b[^\d.!,\n]{0,18}(\d+(?:\.\d+)?)", lower)
    if m_short:
        shortage_qty = float(m_short.group(1))

    amount_inr = None
    m_amt = re.search(r"(?:₹|\b(?:rs\.?|inr))\s*(\d[\d,]*(?:\.\d+)?)", lower)
    if m_amt:
        amount_inr = float(m_amt.group(1).replace(",", ""))

    # Classify claim_type
    claim_type = "unknown"
    if role == "supplier" and any(k in lower for k in ("dispute", "actually delivered", "all", "signed", "full delivery", "wrong claim")):
        claim_type = "supplier_counter_evidence"
    elif any(k in lower for k in ("duplicate", "paid twice", "two times", "double payment", "இரண்டு முறை", "ரெண்டு தடவை", "rendu thadava")):
        claim_type = "duplicate_payment"
    elif any(k in lower for k in ("damaged", "broken", "torn", "leaking", "சேதம்", "சேதமடைந்துள்ளது")):
        claim_type = "damaged_goods"
    elif any(k in lower for k in ("wrong product", "wrong item", "instead of", "தவறான", "thappu")):
        claim_type = "wrong_product"
    elif any(k in lower for k in ("not delivered", "never arrived", "missing delivery", "வரவில்லை", "varala")):
        claim_type = "missing_delivery"
    elif any(k in lower for k in ("short", "shortage", "missing", "less", "only", "குறைவு", "kurai", "kuraivu")) or shortage_qty is not None or delivered_qty is not None:
        claim_type = "quantity_mismatch"
    elif any(k in lower for k in ("price", "overcharged", "invoice amount", "விலை")):
        claim_type = "invoice_discrepancy"
    elif any(k in lower for k in ("paid", "payment", "upi", "utr", "பணம்", "panam")):
        claim_type = "payment_mismatch"

    # Compute honest confidence
    signals = sum(
        1
        for x in (invoice_number, po_number, product_raw, party_name, delivered_qty, shortage_qty, amount_inr)
        if x is not None
    )
    conf = round(min(0.95, 0.40 + 0.12 * signals), 3) if text.strip() else 0.0

    return ExtractedEntities(
        party_name=party_name,
        counterparty_name=counterparty_name,
        invoice_number=invoice_number,
        po_number=po_number,
        utr_reference=utr_reference,
        product_raw=product_raw,
        ordered_qty=ordered_qty,
        invoiced_qty=invoiced_qty,
        delivered_qty=delivered_qty,
        shortage_qty=shortage_qty,
        amount_inr=amount_inr,
        claim_type=claim_type,
        extraction_confidence=conf,
        summary=text.strip()[:240],
    )


def extract_transaction_entities(text: str, role: str = "buyer") -> ExtractedEntities:
    """Extract structured transaction fields using Superlinked SIE extract() + local LLM + regex verification."""
    heuristic = _regex_extract(text, role=role)
    if not text or not text.strip():
        return heuristic

    glossed_text = normalize_tamil_hints(text)

    # 1. Superlinked SIE extract() (GLiNER multilingual NER + GLiNER2.5-Decide classification)
    sie_entities = sie_client.extract(
        glossed_text,
        labels=["company or store", "product item", "invoice or order reference", "money amount"],
    )
    if sie_entities:
        for ent in sie_entities:
            lbl = str(ent.get("label", ""))
            val = str(ent.get("text", "")).strip()
            score = float(ent.get("score", 0.0))
            if not val or score < 0.45:
                continue
            if lbl == "company or store" and not heuristic.party_name:
                heuristic.party_name = val
            elif lbl == "product item" and not heuristic.product_raw:
                heuristic.product_raw = val

    sie_class = sie_client.classify_dispute(glossed_text)
    if sie_class and heuristic.claim_type == "unknown":
        cat, cat_score = sie_class
        if cat_score >= 0.45:
            heuristic.claim_type = cat

    # 2. Local open-source LLM (Ollama) structured extraction if reachable
    system_prompt = (
        "You extract structured Indian B2B transaction dispute details from English, Tamil, or Tanglish text. "
        "Never invent numbers or invoice IDs that are not in the text."
    )
    user_prompt = f"Sender role: {role}\nInput text:\n{glossed_text}"
    llm_res = invoke_structured_llm(system_prompt, user_prompt, ExtractedEntities)
    if llm_res is None:
        return heuristic

    # Merge deterministic regex/SIE hits with LLM output so exact IDs & numbers are never lost
    merged = llm_res.model_copy()
    for field_name in (
        "invoice_number",
        "po_number",
        "utr_reference",
        "party_name",
        "counterparty_name",
        "product_raw",
        "ordered_qty",
        "invoiced_qty",
        "delivered_qty",
        "shortage_qty",
        "amount_inr",
    ):
        if getattr(merged, field_name) is None and getattr(heuristic, field_name) is not None:
            setattr(merged, field_name, getattr(heuristic, field_name))
    if merged.claim_type == "unknown" and heuristic.claim_type != "unknown":
        merged.claim_type = heuristic.claim_type
    return merged
