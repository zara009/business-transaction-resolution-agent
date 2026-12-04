"""Hybrid open-source record and messy-product matcher (RapidFuzz + Char-Ngram TF-IDF + Tamil aliases)."""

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
from app.db.models import DeliveryRecord, Invoice, Party, PaymentTransaction, Product, PurchaseOrder
from app.sie.language import TAMIL_DOMAIN_GLOSSARY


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
    role: str
    preferred_language: str
    confidence: float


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
    # Char n-gram TF-IDF cosine similarity captures typos & partial pack descriptions
    vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4))
    tfidf_matrix = vectorizer.fit_transform(candidate_texts + [query_norm])
    cos_scores = cosine_similarity(tfidf_matrix[-1], tfidf_matrix[:-1]).flatten()

    # Optional local Ollama embeddings boost if available
    embed_scores = None
    vecs = _ollama_embed(candidate_texts + [query_norm])
    if vecs is not None:
        q_vec = vecs[-1:]
        c_vecs = vecs[:-1]
        embed_scores = cosine_similarity(q_vec, c_vecs).flatten()

    best_by_sku: dict[str, ProductMatch] = {}
    for idx, (product, alias_text) in enumerate(candidates):
        alias_lower = alias_text.lower()
        w_ratio = fuzz.WRatio(query_norm, alias_lower) / 100.0
        tok_set = fuzz.token_set_ratio(query_norm, alias_lower) / 100.0
        fuzzy_score = max(w_ratio, 0.92 * tok_set)
        tfidf_score = float(cos_scores[idx])

        # Exact substring match on Tamil or canonical brand token boosts confidence
        if alias_lower in query_norm or query_norm in alias_lower:
            fuzzy_score = max(fuzzy_score, 0.94)

        if embed_scores is not None:
            combined = 0.50 * fuzzy_score + 0.30 * tfidf_score + 0.20 * float(embed_scores[idx])
            method = "rapidfuzz+tfidf+ollama_embed"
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
    """Match a buyer or supplier name (including Tamil glosses) to a Party profile."""
    if not raw_party or not raw_party.strip():
        return None
    query_norm = _normalize_query(raw_party)
    parties = db.query(Party).all()
    best: Optional[PartyMatch] = None
    for party in parties:
        score = max(
            fuzz.WRatio(query_norm, party.name.lower()) / 100.0,
            fuzz.token_set_ratio(query_norm, party.name.lower()) / 100.0,
        )
        if party.name.lower() in query_norm:
            score = max(score, 0.96)
        if role_hint and party.role == role_hint:
            score = min(0.99, score + 0.03)
        score = round(score, 3)
        if best is None or score > best.confidence:
            best = PartyMatch(
                party_id=party.id,
                name=party.name,
                role=party.role,
                preferred_language=party.preferred_language,
                confidence=score,
            )
    return best if best and best.confidence >= 0.55 else None


def link_transaction_records(
    db: Session,
    invoice_number: Optional[str] = None,
    po_number: Optional[str] = None,
    utr_reference: Optional[str] = None,
    party_id: Optional[str] = None,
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

    # Fallback: link via party + product SKU when no explicit invoice/PO number was given
    if not invoice:
        q = db.query(Invoice)
        if party_id:
            q = q.filter((Invoice.buyer_id == party_id) | (Invoice.supplier_id == party_id))
        if product_sku:
            q = q.filter(Invoice.product_sku == product_sku)
        matches = q.order_by(Invoice.created_at.desc()).all()
        if len(matches) == 1:
            invoice = matches[0]
        elif len(matches) > 1 and product_sku:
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
