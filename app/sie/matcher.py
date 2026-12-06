"""Hybrid open-source & Superlinked SIE record, vendor-role, and messy-product matcher."""

from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass
from typing import Optional

import numpy as np
from rapidfuzz import fuzz
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sqlalchemy.orm import Session

from app.agent.llm import is_ollama_available
from app.config import settings
from app.db.models import (
    DeliveryRecord,
    Invoice,
    PaymentTransaction,
    Product,
    PurchaseOrder,
    ShopProfile,
    Vendor,
    VendorContact,
)
from app.sie.language import TAMIL_DOMAIN_GLOSSARY
from app.sie.sie_client import sie_client


@dataclass
class ProductMatch:
    sku: str
    canonical_name: str
    unit_price_inr: float
    confidence: float
    matched_alias: str
    method: str


@dataclass
class PartyMatch:
    party_id: str
    name: str
    role: str  # buyer | supplier
    preferred_language: str
    confidence: float


@dataclass
class ContactRoute:
    vendor_id: str
    vendor_name: str
    contact_id: str
    contact_name: str
    role: str
    phone: str
    preferred_language: str


def _normalize_query(text: str) -> str:
    q = (text or "").strip().lower()
    for term, gloss in TAMIL_DOMAIN_GLOSSARY.items():
        if term in text or term in q:
            q = f"{q} {gloss.lower()}"
    return q.strip()


def _ollama_embed(texts: list[str]) -> Optional[np.ndarray]:
    if not is_ollama_available():
        return None
    try:
        url = settings.ollama_base_url.rstrip("/") + "/embeddings"
        payload = json.dumps({"model": settings.ollama_embed_model, "input": texts}).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json", "Authorization": "Bearer ollama"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        vectors = [item["embedding"] for item in body.get("data", [])]
        if len(vectors) == len(texts):
            return np.array(vectors, dtype=np.float32)
    except Exception:
        return None
    return None


def match_product(db: Session, raw_product: str) -> Optional[ProductMatch]:
    """Match a messy, misspelled, or Tamil product string against the Product catalogue."""
    if not raw_product or not raw_product.strip():
        return None

    products = db.query(Product).all()
    if not products:
        return None

    query_norm = _normalize_query(raw_product)
    candidates: list[tuple[Product, str]] = []
    for p in products:
        candidates.append((p, p.canonical_name))
        for alias in p.aliases or []:
            candidates.append((p, str(alias)))

    candidate_texts = [c[1].lower() for c in candidates]
    vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4))
    tfidf_matrix = vectorizer.fit_transform(candidate_texts + [query_norm])
    cos_scores = cosine_similarity(tfidf_matrix[-1], tfidf_matrix[:-1]).flatten()

    # Superlinked SIE encode() embeddings (BAAI/bge-m3) or Ollama embeddings fallback
    embed_scores = None
    embed_source = ""
    sie_vecs = sie_client.encode(candidate_texts + [query_norm])
    if sie_vecs is not None:
        embed_scores = cosine_similarity(sie_vecs[-1:], sie_vecs[:-1]).flatten()
        embed_source = "sie_encode"
    else:
        vecs = _ollama_embed(candidate_texts + [query_norm])
        if vecs is not None:
            embed_scores = cosine_similarity(vecs[-1:], vecs[:-1]).flatten()
            embed_source = "ollama_embed"

    # Superlinked SIE score() cross-encoder reranking (BAAI/bge-reranker-v2-m3)
    rerank_scores = sie_client.score(
        query_norm,
        [(str(idx), txt) for idx, txt in enumerate(candidate_texts)],
    )

    best_by_sku: dict[str, ProductMatch] = {}
    for idx, (product, alias_text) in enumerate(candidates):
        alias_lower = alias_text.lower()
        w_ratio = fuzz.WRatio(query_norm, alias_lower) / 100.0
        tok_set = fuzz.token_set_ratio(query_norm, alias_lower) / 100.0
        fuzzy_score = max(w_ratio, 0.92 * tok_set)
        tfidf_score = float(cos_scores[idx])

        if alias_lower in query_norm or query_norm in alias_lower:
            fuzzy_score = max(fuzzy_score, 0.94)

        if embed_scores is not None and rerank_scores is not None and str(idx) in rerank_scores:
            raw_rr = float(rerank_scores[str(idx)])
            rerank_norm = raw_rr if 0.0 <= raw_rr <= 1.0 else float(1.0 / (1.0 + np.exp(-raw_rr)))
            combined = 0.40 * fuzzy_score + 0.20 * tfidf_score + 0.20 * float(embed_scores[idx]) + 0.20 * rerank_norm
            method = f"rapidfuzz+tfidf+{embed_source}+sie_score"
        elif embed_scores is not None:
            combined = 0.50 * fuzzy_score + 0.30 * tfidf_score + 0.20 * float(embed_scores[idx])
            method = f"rapidfuzz+tfidf+{embed_source}"
        else:
            combined = 0.62 * fuzzy_score + 0.38 * tfidf_score
            method = "rapidfuzz+char_tfidf"

        combined = round(min(0.99, max(0.0, combined)), 3)
        prev = best_by_sku.get(product.sku)
        if prev is None or combined > prev.confidence:
            best_by_sku[product.sku] = ProductMatch(
                sku=product.sku,
                canonical_name=product.canonical_name,
                unit_price_inr=product.unit_price_inr,
                confidence=combined,
                matched_alias=alias_text,
                method=method,
            )

    ranked = sorted(best_by_sku.values(), key=lambda m: m.confidence, reverse=True)
    return ranked[0] if ranked else None


def match_party(db: Session, raw_party: str, role_hint: Optional[str] = None) -> Optional[PartyMatch]:
    """Match a shopkeeper or vendor name against ShopProfile and Vendor tables."""
    if not raw_party or not raw_party.strip():
        return None
    query_norm = _normalize_query(raw_party)
    candidates: list[tuple[str, str, str, str]] = []
    for s in db.query(ShopProfile).all():
        candidates.append((s.id, s.shop_name, "buyer", s.preferred_language))
    for v in db.query(Vendor).all():
        candidates.append((v.id, v.name, "supplier", v.default_language))

    best: Optional[PartyMatch] = None
    for pid, name, role, lang in candidates:
        score = max(
            fuzz.WRatio(query_norm, name.lower()) / 100.0,
            fuzz.token_set_ratio(query_norm, name.lower()) / 100.0,
        )
        if name.lower() in query_norm:
            score = max(score, 0.96)
        if role_hint and role == role_hint:
            score = min(0.99, score + 0.03)
        score = round(score, 3)
        if best is None or score > best.confidence:
            best = PartyMatch(
                party_id=pid,
                name=name,
                role=role,
                preferred_language=lang,
                confidence=score,
            )
    return best if best and best.confidence >= 0.55 else None


def route_vendor_contact(
    db: Session,
    vendor_id: Optional[str],
    category: str,
    explicit_contact_id: Optional[str] = None,
) -> Optional[ContactRoute]:
    """Route a dispute to the appropriate role contact (e.g. supply vs accounts vs sales) at the vendor."""
    if not vendor_id:
        return None
    vendor = db.query(Vendor).filter(Vendor.id == vendor_id).first()
    if not vendor:
        return None

    contacts = db.query(VendorContact).filter(VendorContact.vendor_id == vendor_id).all()
    if not contacts:
        return None

    if explicit_contact_id:
        for c in contacts:
            if c.id == explicit_contact_id:
                return ContactRoute(
                    vendor_id=vendor.id,
                    vendor_name=vendor.name,
                    contact_id=c.id,
                    contact_name=c.contact_name,
                    role=c.role,
                    phone=c.phone,
                    preferred_language=c.preferred_language,
                )

    # Match by handles_categories first
    for c in contacts:
        if category in (c.handles_categories or []):
            return ContactRoute(
                vendor_id=vendor.id,
                vendor_name=vendor.name,
                contact_id=c.id,
                contact_name=c.contact_name,
                role=c.role,
                phone=c.phone,
                preferred_language=c.preferred_language,
            )

    # Role heuristics fallback
    desired_role = (
        "accounts"
        if category in ("invoice_discrepancy", "payment_mismatch", "duplicate_payment")
        else "supply"
    )
    for c in contacts:
        if c.role == desired_role:
            return ContactRoute(
                vendor_id=vendor.id,
                vendor_name=vendor.name,
                contact_id=c.id,
                contact_name=c.contact_name,
                role=c.role,
                phone=c.phone,
                preferred_language=c.preferred_language,
            )

    primary = next((c for c in contacts if c.is_primary), contacts[0])
    return ContactRoute(
        vendor_id=vendor.id,
        vendor_name=vendor.name,
        contact_id=primary.id,
        contact_name=primary.contact_name,
        role=primary.role,
        phone=primary.phone,
        preferred_language=primary.preferred_language,
    )


def link_transaction_records(
    db: Session,
    invoice_number: Optional[str] = None,
    po_number: Optional[str] = None,
    utr_reference: Optional[str] = None,
    vendor_id: Optional[str] = None,
    product_sku: Optional[str] = None,
) -> dict:
    """Retrieve and link PO, Invoice, Delivery, and Payment records across heterogeneous references."""
    invoice: Optional[Invoice] = None
    po: Optional[PurchaseOrder] = None

    if invoice_number:
        invoice = db.query(Invoice).filter(Invoice.invoice_number == invoice_number.upper()).first()
    if po_number and not po:
        po = db.query(PurchaseOrder).filter(PurchaseOrder.po_number == po_number.upper()).first()
    if utr_reference and not invoice:
        pay = db.query(PaymentTransaction).filter(PaymentTransaction.utr_reference == utr_reference).first()
        if pay and pay.invoice_number:
            invoice = db.query(Invoice).filter(Invoice.invoice_number == pay.invoice_number).first()

    # Fallback: link via vendor + product SKU when no explicit invoice/PO number was given
    if not invoice:
        q = db.query(Invoice)
        if vendor_id:
            q = q.filter(Invoice.vendor_id == vendor_id)
        if product_sku:
            q = q.filter(Invoice.product_sku == product_sku)
        matches = q.order_by(Invoice.created_at.desc()).all()
        if matches:
            invoice = matches[0]

    if invoice and not po and invoice.po_number:
        po = db.query(PurchaseOrder).filter(PurchaseOrder.po_number == invoice.po_number).first()
    if po and not invoice:
        invoice = db.query(Invoice).filter(Invoice.po_number == po.po_number).first()

    deliveries: list[DeliveryRecord] = []
    payments: list[PaymentTransaction] = []
    if invoice:
        deliveries = (
            db.query(DeliveryRecord)
            .filter(DeliveryRecord.invoice_number == invoice.invoice_number)
            .all()
        )
        payments = (
            db.query(PaymentTransaction)
            .filter(PaymentTransaction.invoice_number == invoice.invoice_number)
            .all()
        )
    elif po:
        deliveries = db.query(DeliveryRecord).filter(DeliveryRecord.po_number == po.po_number).all()

    return {
        "po": po,
        "invoice": invoice,
        "deliveries": deliveries,
        "payments": payments,
    }
