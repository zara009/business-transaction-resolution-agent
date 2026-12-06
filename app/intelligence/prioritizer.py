"""Configurable, deterministic finding severity and priority scoring."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PriorityConfig:
    critical_impact_inr: float = 1500.0
    high_impact_inr: float = 200.0


DEFAULT_PRIORITY_CONFIG = PriorityConfig()

CRITICAL_CATEGORIES = {
    "duplicate_payment",
    "duplicate_invoice",
    "overpayment",
    "wrong_product",
}

HIGH_CATEGORIES = {
    "invoice_price_mismatch",
    "invoice_qty_mismatch",
    "invoice_calculation_mismatch",
    "grn_shortage",
    "grn_damaged_goods",
    "missing_goods_receipt",
    "invoice_overdue",
    "po_so_price_mismatch",
    "po_so_qty_mismatch",
    "po_so_sku_mismatch",
    "payment_outstanding_after_evidence",
    "orphan_invoice",
    "shopkeeper_contradiction",
}

MEDIUM_CATEGORIES = {
    "partial_delivery",
    "unconfirmed_supplier_order",
    "partial_supplier_order",
    "invoice_unpaid",
    "invoice_partially_paid",
    "invoice_approaching_due",
    "unallocated_payment",
    "uncertain_payment_match",
    "failed_or_reversed_payment",
    "pending_replacement_or_credit",
    "unresponsive_supplier_dispute",
}


def score_finding_priority(
    category: str,
    financial_impact_inr: float = 0.0,
    confidence_status: str = "verified_mismatch",
    config: PriorityConfig = DEFAULT_PRIORITY_CONFIG,
) -> tuple[str, int, str]:
    """
    Deterministically classify severity ('Critical' | 'High' | 'Medium' | 'Low'), numeric score (0-100),
    and human-readable explanation without treating unverified claims as confirmed financial loss.
    """
    impact = max(0.0, float(financial_impact_inr or 0.0))

    if category in CRITICAL_CATEGORIES or (
        category in HIGH_CATEGORIES and impact >= config.critical_impact_inr and confidence_status == "verified_mismatch"
    ):
        score = min(99, 85 + int(min(14, impact / 500)))
        reason = f"Critical risk ({category.replace('_', ' ')}; exposure ₹{impact:,.2f}; status={confidence_status})."
        return "Critical", score, reason

    if category in HIGH_CATEGORIES or impact >= config.high_impact_inr and category not in ("invoice_unpaid", "invoice_partially_paid"):
        score = min(84, 65 + int(min(18, impact / 250)))
        reason = f"High priority ({category.replace('_', ' ')}; exposure ₹{impact:,.2f})."
        return "High", score, reason

    if category in MEDIUM_CATEGORIES:
        score = min(64, 40 + int(min(20, impact / 300)))
        reason = f"Medium priority operational or cashflow follow-up ({category.replace('_', ' ')})."
        return "Medium", score, reason

    return "Low", 20, f"Low priority informational or missing optional metadata ({category.replace('_', ' ')})."
