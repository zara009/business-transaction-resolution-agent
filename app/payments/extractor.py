"""Structured payment receipt and conversational payment-claim extractor."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field

from app.agent.llm import invoke_structured_llm
from app.payments.normalizer import (
    compute_file_hash,
    mask_sensitive_account,
    normalize_amount,
    normalize_datetime,
    normalize_method,
    normalize_status,
)
from app.sie.language import normalize_tamil_hints
from app.sie.ocr import extract_text_from_image
from app.sie.pdf_reader import extract_text_from_pdf
from app.sie.sie_client import sie_client


class ExtractedPaymentFields(BaseModel):
    utr_reference: Optional[str] = Field(default=None)
    payment_ref: Optional[str] = Field(default=None)
    transaction_datetime: Optional[str] = Field(default=None)
    payer_name: Optional[str] = Field(default=None)
    payee_name: Optional[str] = Field(default=None)
    beneficiary_account: Optional[str] = Field(default=None)
    amount_inr: Optional[float] = Field(default=None)
    method: str = Field(default="UPI")
    status: str = Field(default="pending")
    provider_bank: Optional[str] = Field(default=None)
    invoice_hints: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    readability_score: float = Field(default=1.0)
    confidence: float = Field(default=0.75)
    raw_text: str = Field(default="")


def _extract_fields_regex(text: str, is_conversational_claim: bool = False) -> ExtractedPaymentFields:
    glossed = normalize_tamil_hints(text)
    low = glossed.lower()

    # Invoice references (supports multiple invoices in one receipt, even when OCR omits spaces)
    inv_hints = sorted(set(m.upper().replace("_", "-") for m in re.findall(r"\b(INV[-_]?\d+)", text, re.I)))

    # UTR / Transaction ID / Payment reference
    utr = None
    m_utr = re.search(
        r"(?:utr(?:\s*(?:no|num|number|ref))?|txn(?:\s*id)?|transaction\s*(?:id|ref|no)|upi\s*ref(?:erence)?)\s*[:#-]?\s*([A-Z0-9]{6,32})",
        text,
        re.IGNORECASE,
    )
    if m_utr:
        utr = m_utr.group(1).upper()
    else:
        m_upi = re.search(r"\b((?:UPI|NEFT|IMPS|UTR|TXN)[A-Z0-9]{5,24})\b", text, re.IGNORECASE)
        if m_upi:
            utr = m_upi.group(1).upper()

    m_pref = re.search(r"(?:payment\s*ref(?:erence)?|ref(?:erence)?\s*no)\s*[:#-]?\s*([A-Z0-9-]{5,32})", text, re.I)
    payment_ref = m_pref.group(1).upper() if m_pref else None

    # Amount
    amount = None
    m_amt = re.search(r"(?:amount|paid|total|debited|rs\.?|inr|₹)\s*[:#-]?\s*[₹]?\s*(\d[\d,]*(?:\.\d{1,2})?)", low)
    if m_amt:
        amount = normalize_amount(m_amt.group(1))

    # Date / time
    txn_dt = None
    m_dt = re.search(
        r"(?:date(?:\s*&\s*time)?|paid\s*on|on)\s*[:#-]?\s*(\d{1,2}[-/]\d{1,2}[-/]\d{2,4}(?:\s+\d{1,2}:\d{2}(?:\s*[ap]m)?)?|\d{4}-\d{2}-\d{2}|\d{1,2}\s+[A-Za-z]{3,9}(?:\s+\d{4})?)",
        text,
        re.IGNORECASE,
    )
    if m_dt:
        txn_dt = m_dt.group(1).strip()
    else:
        m_dt2 = re.search(
            r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*(?:\s+\d{4})?|yesterday|today)\b",
            text,
            re.IGNORECASE,
        )
        if m_dt2:
            txn_dt = m_dt2.group(1).strip()

    # Payer & Payee
    m_payer = re.search(r"(?:payer|from|paid\s*by|debited\s*from)\s*[:#-]?\s*([A-Za-z0-9 &.\-]{2,48})", text, re.I)
    payer = m_payer.group(1).strip().splitlines()[0].strip() if m_payer else None

    m_payee = re.search(r"(?:payee|beneficiary|to|paid\s*to|credited\s*to)\s*[:#-]?\s*([A-Za-z0-9 &.\-]{2,48})", text, re.I)
    payee = m_payee.group(1).strip().splitlines()[0].strip() if m_payee else None
    if payee:
        # Trim trailing preposition like "yesterday" or "on ..."
        payee = re.split(r"\b(?:yesterday|today|on|for|via|through|inv)\b", payee, flags=re.I)[0].strip() or None

    # Beneficiary account / VPA
    m_acc = re.search(r"(?:a/c|acct|account|upi\s*id|vpa)\s*[:#-]?\s*([A-Za-z0-9.*@_-]{6,40})", text, re.I)
    beneficiary_acc = mask_sensitive_account(m_acc.group(1)) if m_acc else None

    # Bank / Provider
    m_bank = re.search(
        r"(HDFC(?:\s*(?:BANK|UPI))?|ICICI(?:\s*(?:BANK|UPI))?|SBI(?:\s*YONO(?:\s*UPI)?)?|AXIS\s*BANK|KOTAK|INDIAN\s*BANK|GOOGLE\s*PAY|GPAY|PHONEPE|PAYTM)",
        text,
        re.I,
    )
    provider_bank = m_bank.group(1).upper() if m_bank else None

    # Method & Status
    method = normalize_method(text)
    if is_conversational_claim:
        # Business Rule 11: Never mark a conversational claim as confirmed successful bank payment
        status = "pending"
    else:
        m_status = re.search(r"(?:status|state)\s*[:#-]?\s*([A-Za-z]+)", text, re.I)
        status_src = m_status.group(1) if m_status else text
        status = normalize_status(status_src)

    missing: list[str] = []
    if amount is None:
        missing.append("amount_inr")
    if not utr and not is_conversational_claim:
        missing.append("utr_reference")
    elif not utr and is_conversational_claim:
        missing.append("utr_reference_or_receipt")
    if not payee:
        missing.append("payee_name")
    if not inv_hints:
        missing.append("invoice_number")

    signals = sum(1 for x in (amount, utr, payee, txn_dt, inv_hints) if x)
    conf = round(min(0.96, 0.35 + 0.12 * signals), 3)

    return ExtractedPaymentFields(
        utr_reference=utr,
        payment_ref=payment_ref,
        transaction_datetime=normalize_datetime(txn_dt).isoformat() if txn_dt else None,
        payer_name=payer,
        payee_name=payee,
        beneficiary_account=beneficiary_acc,
        amount_inr=amount,
        method=method,
        status=status,
        provider_bank=provider_bank,
        invoice_hints=inv_hints,
        missing_fields=missing,
        confidence=conf,
        raw_text=text,
    )


def extract_payment_from_receipt(file_path: str | Path, source_format: Optional[str] = None) -> dict:
    """Extract normalized payment fields from an uploaded image or PDF receipt."""
    path = Path(file_path)
    ext = path.suffix.lower()
    fmt = source_format or ("pdf" if ext == ".pdf" else "image")
    file_hash = compute_file_hash(path) if path.exists() else None

    if fmt == "pdf":
        pdf_res = extract_text_from_pdf(path)
        raw_text = pdf_res.text
        readability = pdf_res.readability_score
    else:
        ocr_res = extract_text_from_image(path)
        raw_text = ocr_res.text
        readability = ocr_res.readability_score

    fields = _extract_fields_regex(raw_text, is_conversational_claim=False)
    fields.readability_score = readability

    # Use Superlinked SIE extract() to catch payee/payer/bank names if regex missed them
    sie_ents = sie_client.extract(
        raw_text,
        labels=["payer company", "payee beneficiary company", "bank or payment provider"],
    )
    if sie_ents:
        for ent in sie_ents:
            lbl = str(ent.get("label", ""))
            val = str(ent.get("text", "")).strip()
            score = float(ent.get("score", 0.0))
            if not val or score < 0.45:
                continue
            if lbl == "payee beneficiary company" and not fields.payee_name:
                fields.payee_name = val
            elif lbl == "payer company" and not fields.payer_name:
                fields.payer_name = val
            elif lbl == "bank or payment provider" and not fields.provider_bank:
                fields.provider_bank = val

    # Optional local LLM enrichment without overriding deterministic numbers
    llm_res = invoke_structured_llm(
        "Extract Indian B2B payment receipt fields verbatim. Never invent amounts, UTRs, or statuses.",
        f"Receipt text:\n{raw_text}",
        ExtractedPaymentFields,
    )
    if llm_res is not None:
        if not fields.payee_name and llm_res.payee_name:
            fields.payee_name = llm_res.payee_name
        if not fields.payer_name and llm_res.payer_name:
            fields.payer_name = llm_res.payer_name
        if not fields.provider_bank and llm_res.provider_bank:
            fields.provider_bank = llm_res.provider_bank
        if fields.amount_inr is None and llm_res.amount_inr is not None:
            fields.amount_inr = normalize_amount(llm_res.amount_inr)

    # Recompute missing fields after enrichment
    missing = []
    if fields.amount_inr is None:
        missing.append("amount_inr")
    if not fields.utr_reference:
        missing.append("utr_reference")
    if not fields.payee_name:
        missing.append("payee_name")
    fields.missing_fields = missing

    return {
        "file_hash": file_hash,
        "source_format": fmt,
        "extracted_text": raw_text,
        "fields": fields.model_dump(),
        "readability_score": readability,
    }


def extract_payment_claim_from_text(text: str) -> dict:
    """Parse conversational payment statement (e.g. 'I paid Rs 8,000 to ABC Distributors yesterday')."""
    fields = _extract_fields_regex(text, is_conversational_claim=True)
    # Enforce security rule 11: conversational claims are unverified and stay pending
    fields.status = "pending"
    return {
        "source_format": "chat",
        "evidence_verified": False,
        "fields": fields.model_dump(),
    }
