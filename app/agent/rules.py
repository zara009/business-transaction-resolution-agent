"""Deterministic Business Rules & Supplier Agreements evaluator."""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import SupplierAgreement


def evaluate_business_rules(
    db: Session,
    supplier_id: Optional[str],
    buyer_id: Optional[str],
    category: str,
    findings: dict,
    has_conflicting_evidence: bool = False,
) -> dict:
    """Evaluate supplier agreements and safety rules before proposing any financial action."""
    agreement: Optional[SupplierAgreement] = None
    if supplier_id and buyer_id:
        agreement = (
            db.query(SupplierAgreement)
            .filter(
                SupplierAgreement.supplier_id == supplier_id,
                SupplierAgreement.buyer_id == buyer_id,
            )
            .first()
        )
    if not agreement and supplier_id:
        agreement = (
            db.query(SupplierAgreement)
            .filter(SupplierAgreement.supplier_id == supplier_id)
            .first()
        )

    violations: list[str] = []
    holds: list[str] = []
    requires_human_approval = True
    escalation_required = False

    financial_impact = float(findings.get("financial_impact_inr", 0.0) or 0.0)
    threshold = agreement.human_approval_threshold_inr if agreement else settings.auto_approve_max_inr

    if financial_impact > threshold:
        requires_human_approval = True

    if category == "duplicate_payment":
        if not agreement or agreement.duplicate_payment_auto_hold:
            holds.append("RULE_DUP_PAY_HOLD: Duplicate payment detected; funds placed on hold pending Ops approval.")

    if category == "damaged_goods" and agreement and agreement.damage_photo_required:
        if not findings.get("has_image_evidence"):
            violations.append("RULE_DAMAGE_PHOTO_REQUIRED: Damaged goods claims require photo evidence.")

    if has_conflicting_evidence:
        if not agreement or agreement.escalate_on_conflicting_evidence:
            escalation_required = True
            holds.append(
                "RULE_CONFLICT_ESCALATE: Buyer and supplier evidence conflict; escalated to Operations team."
            )

    if category == "invoice_discrepancy":
        variance_pct = float(findings.get("price_variance_pct", 0.0) or 0.0)
        max_pct = agreement.max_price_variance_pct if agreement else 2.0
        if variance_pct > max_pct:
            violations.append(
                f"RULE_PRICE_VARIANCE: Price variance {variance_pct:.1f}% exceeds agreed limit {max_pct:.1f}%."
            )

    return {
        "agreement_id": agreement.id if agreement else "DEFAULT_POLICY",
        "violations": violations,
        "holds": holds,
        "requires_human_approval": requires_human_approval,
        "escalation_required": escalation_required,
        "allow_replacement_or_credit_note": (
            agreement.allow_replacement_or_credit_note if agreement else True
        ),
        "notes": agreement.notes if agreement else "Default platform safety rules applied.",
    }
