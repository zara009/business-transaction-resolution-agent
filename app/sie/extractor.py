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
    product_raw: Optional[str] = Field(default=None, description="Primary product (the ordered item for wrong-product claims)")
    products_mentioned: list[str] = Field(default_factory=list, description="Every product mentioned, in spoken order")
    ordered_product_raw: Optional[str] = Field(default=None, description="Product the buyer ordered")
    received_product_raw: Optional[str] = Field(default=None, description="Product actually received, if different")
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

# Phrases meaning "the product named AFTER this marker is the one that was ordered"
# e.g. "got Tata Salt instead of Parle-G", "Parle-G-க்கு பதிலாக Tata Salt".
_INSTEAD_OF_MARKERS = ("instead of", "in place of", "rather than", "பதிலாக", "பதில்")


def _find_all_products(text: str) -> list[tuple[int, str]]:
    """Return every catalogue product mention as (position, text), in spoken order, without overlaps."""
    hits: list[tuple[int, int, str]] = []
    for pat in KNOWN_PRODUCT_PATTERNS:
        for m in re.finditer(pat, text, re.IGNORECASE):
            val = m.group(1).strip()
            if val:
                hits.append((m.start(), m.end(), val))
    hits.sort(key=lambda h: (h[0], -(h[1] - h[0])))
    result: list[tuple[int, str]] = []
    last_end = -1
    for start, end, val in hits:
        if start < last_end:
            continue  # overlaps a longer/earlier mention of the same span
        result.append((start, val))
        last_end = end
    return result


def _same_product_text(a: str, b: str) -> bool:
    x, y = a.lower().strip(), b.lower().strip()
    return x == y or x in y or y in x


def _assign_ordered_and_received(
    positioned: list[tuple[int, str]], text: str
) -> tuple[Optional[str], Optional[str]]:
    """Decide which mentioned product was ordered and which was actually received."""
    distinct: list[tuple[int, str]] = []
    for pos, val in positioned:
        if not any(_same_product_text(val, d[1]) for d in distinct):
            distinct.append((pos, val))
    if len(distinct) < 2:
        return (distinct[0][1] if distinct else None), None

    lower = text.lower()
    for marker in _INSTEAD_OF_MARKERS:
        idx = lower.find(marker)
        if idx < 0:
            continue
        after = [d for d in distinct if d[0] > idx]
        before = [d for d in distinct if d[0] < idx]
        if marker in ("பதிலாக", "பதில்"):
            # Tamil puts the ordered item BEFORE "பதிலாக": "Parle-G-க்கு பதிலாக Tata Salt"
            if before and after:
                return before[-1][1], after[0][1]
        elif before and after:
            return after[0][1], before[-1][1]

    # Default spoken order: "ordered X ... but received/sent Y"
    return distinct[0][1], distinct[1][1]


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

    positioned_products = _find_all_products(text)
    products_mentioned: list[str] = []
    for _, val in positioned_products:
        if not any(_same_product_text(val, p) for p in products_mentioned):
            products_mentioned.append(val)
    product_raw = products_mentioned[0] if products_mentioned else None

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
    elif any(
        k in lower
        for k in ("wrong product", "wrong item", "instead of", "in place of", "தவறான", "தவறா", "தவரா", "பதிலாக", "thappu")
    ):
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

    ordered_product_raw, received_product_raw = None, None
    if claim_type == "wrong_product":
        ordered_product_raw, received_product_raw = _assign_ordered_and_received(positioned_products, text)
        if ordered_product_raw:
            product_raw = ordered_product_raw  # link the dispute to what was ordered/invoiced

    return ExtractedEntities(
        party_name=party_name,
        counterparty_name=counterparty_name,
        invoice_number=invoice_number,
        po_number=po_number,
        utr_reference=utr_reference,
        product_raw=product_raw,
        products_mentioned=products_mentioned,
        ordered_product_raw=ordered_product_raw,
        received_product_raw=received_product_raw,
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
            elif lbl == "product item":
                if not heuristic.product_raw:
                    heuristic.product_raw = val
                # Keep every product SIE finds, not just the first one
                if not any(_same_product_text(val, p) for p in heuristic.products_mentioned):
                    heuristic.products_mentioned.append(val)

    sie_class = sie_client.classify_dispute(glossed_text)
    if sie_class and heuristic.claim_type == "unknown":
        cat, cat_score = sie_class
        if cat_score >= 0.45:
            heuristic.claim_type = cat

    if heuristic.claim_type == "wrong_product" and not heuristic.received_product_raw:
        positioned = _find_all_products(text)
        if len(positioned) < 2 and len(heuristic.products_mentioned) >= 2:
            # Fall back to SIE-found products in the order they appear in the glossed text
            positioned = sorted(
                ((max(glossed_text.lower().find(p.lower()), 0), p) for p in heuristic.products_mentioned),
                key=lambda t: t[0],
            )
        ordered, received = _assign_ordered_and_received(positioned, glossed_text if positioned else text)
        if ordered:
            heuristic.ordered_product_raw = ordered
            heuristic.product_raw = ordered
        heuristic.received_product_raw = received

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
        "ordered_product_raw",
        "received_product_raw",
        "ordered_qty",
        "invoiced_qty",
        "delivered_qty",
        "shortage_qty",
        "amount_inr",
    ):
        if getattr(merged, field_name) is None and getattr(heuristic, field_name) is not None:
            setattr(merged, field_name, getattr(heuristic, field_name))
    for p in heuristic.products_mentioned:
        if not any(_same_product_text(p, q) for q in merged.products_mentioned):
            merged.products_mentioned.append(p)
    if merged.claim_type == "unknown" and heuristic.claim_type != "unknown":
        merged.claim_type = heuristic.claim_type
    return merged
