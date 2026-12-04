"""SQLAlchemy ORM models for simulated SMB transaction and dispute data."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Party(Base):
    """Buyer, Supplier, or Distributor profile."""

    __tablename__ = "parties"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)  # buyer | supplier | distributor
    phone: Mapped[str] = mapped_column(String(32), nullable=False)
    preferred_language: Mapped[str] = mapped_column(String(16), default="en")  # en | ta
    city: Mapped[str] = mapped_column(String(64), default="Chennai")
    gstin: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)


class Product(Base):
    """Product catalogue with canonical SKU and messy/multilingual aliases."""

    __tablename__ = "products"

    sku: Mapped[str] = mapped_column(String(32), primary_key=True)
    canonical_name: Mapped[str] = mapped_column(String(128), nullable=False)
    unit_name: Mapped[str] = mapped_column(String(32), default="box")
    unit_price_inr: Mapped[float] = mapped_column(Float, nullable=False)
    aliases: Mapped[list] = mapped_column(JSON, default=list)  # English, abbreviations, Tamil names


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"

    po_number: Mapped[str] = mapped_column(String(32), primary_key=True)
    buyer_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), nullable=False)
    supplier_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), nullable=False)
    product_sku: Mapped[str] = mapped_column(ForeignKey("products.sku"), nullable=False)
    raw_product_name: Mapped[str] = mapped_column(String(128), nullable=False)
    ordered_qty: Mapped[float] = mapped_column(Float, nullable=False)
    agreed_unit_price_inr: Mapped[float] = mapped_column(Float, nullable=False)
    total_amount_inr: Mapped[float] = mapped_column(Float, nullable=False)
    source_channel: Mapped[str] = mapped_column(String(32), default="whatsapp")
    raw_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Invoice(Base):
    __tablename__ = "invoices"

    invoice_number: Mapped[str] = mapped_column(String(32), primary_key=True)
    po_number: Mapped[Optional[str]] = mapped_column(ForeignKey("purchase_orders.po_number"), nullable=True)
    buyer_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), nullable=False)
    supplier_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), nullable=False)
    product_sku: Mapped[str] = mapped_column(ForeignKey("products.sku"), nullable=False)
    raw_product_name: Mapped[str] = mapped_column(String(128), nullable=False)
    invoiced_qty: Mapped[float] = mapped_column(Float, nullable=False)
    unit_price_inr: Mapped[float] = mapped_column(Float, nullable=False)
    total_amount_inr: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="issued")  # issued | disputed | settled | credit_issued
    pdf_path: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DeliveryRecord(Base):
    __tablename__ = "delivery_records"

    delivery_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    invoice_number: Mapped[Optional[str]] = mapped_column(ForeignKey("invoices.invoice_number"), nullable=True)
    po_number: Mapped[Optional[str]] = mapped_column(ForeignKey("purchase_orders.po_number"), nullable=True)
    product_sku: Mapped[str] = mapped_column(ForeignKey("products.sku"), nullable=False)
    raw_product_name: Mapped[str] = mapped_column(String(128), nullable=False)
    delivered_qty: Mapped[float] = mapped_column(Float, nullable=False)
    condition: Mapped[str] = mapped_column(String(32), default="good")  # good | damaged | partial | unreadable
    signed_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    receipt_image_path: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PaymentTransaction(Base):
    __tablename__ = "payment_transactions"

    payment_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    invoice_number: Mapped[Optional[str]] = mapped_column(ForeignKey("invoices.invoice_number"), nullable=True)
    buyer_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), nullable=False)
    supplier_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), nullable=False)
    amount_inr: Mapped[float] = mapped_column(Float, nullable=False)
    method: Mapped[str] = mapped_column(String(32), default="UPI")
    utr_reference: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="completed")  # completed | on_hold | refunded
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SupplierAgreement(Base):
    """Business rules and SLA agreements governing a buyer-supplier relationship."""

    __tablename__ = "supplier_agreements"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    supplier_id: Mapped[str] = mapped_column(ForeignKey("parties.id"), nullable=False)
    buyer_id: Mapped[Optional[str]] = mapped_column(ForeignKey("parties.id"), nullable=True)
    shortage_claim_window_hours: Mapped[int] = mapped_column(Integer, default=48)
    damage_photo_required: Mapped[bool] = mapped_column(Boolean, default=True)
    allow_replacement_or_credit_note: Mapped[bool] = mapped_column(Boolean, default=True)
    duplicate_payment_auto_hold: Mapped[bool] = mapped_column(Boolean, default=True)
    max_price_variance_pct: Mapped[float] = mapped_column(Float, default=2.0)
    human_approval_threshold_inr: Mapped[float] = mapped_column(Float, default=0.0)
    escalate_on_conflicting_evidence: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class Dispute(Base):
    """Core dispute record tracked across investigation, approval, and verification."""

    __tablename__ = "disputes"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    thread_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="OPEN")
    # OPEN | AWAITING_CLARIFICATION | AWAITING_APPROVAL | ESCALATED | RESOLVED | REJECTED | ON_HOLD
    category: Mapped[str] = mapped_column(String(64), default="unknown")
    raised_by_role: Mapped[str] = mapped_column(String(32), default="buyer")  # buyer | supplier
    raised_by_party_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    counterparty_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    language: Mapped[str] = mapped_column(String(16), default="en")

    po_number: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    invoice_number: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    product_sku: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    match_confidence: Mapped[float] = mapped_column(Float, default=0.0)

    summary: Mapped[str] = mapped_column(Text, default="")
    findings: Mapped[dict] = mapped_column(JSON, default=dict)
    rule_evaluation: Mapped[dict] = mapped_column(JSON, default=dict)
    proposed_resolution: Mapped[dict] = mapped_column(JSON, default=dict)
    buyer_message: Mapped[str] = mapped_column(Text, default="")
    supplier_message: Mapped[str] = mapped_column(Text, default="")
    clarification_question: Mapped[str] = mapped_column(Text, default="")
    verification_status: Mapped[str] = mapped_column(String(32), default="pending")

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    evidence_items: Mapped[list["DisputeEvidence"]] = relationship(
        back_populates="dispute", cascade="all, delete-orphan"
    )
    actions: Mapped[list["ResolutionAction"]] = relationship(
        back_populates="dispute", cascade="all, delete-orphan"
    )
    audit_logs: Mapped[list["AuditLog"]] = relationship(
        back_populates="dispute", cascade="all, delete-orphan"
    )


class DisputeEvidence(Base):
    __tablename__ = "dispute_evidence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dispute_id: Mapped[str] = mapped_column(ForeignKey("disputes.id"), nullable=False)
    submitted_by: Mapped[str] = mapped_column(String(32), nullable=False)  # buyer | supplier | system
    input_format: Mapped[str] = mapped_column(String(32), nullable=False)  # text | audio | image | pdf
    language: Mapped[str] = mapped_column(String(16), default="en")
    raw_content: Mapped[str] = mapped_column(Text, default="")
    extracted_text: Mapped[str] = mapped_column(Text, default="")
    file_path: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    readability_score: Mapped[float] = mapped_column(Float, default=1.0)
    extracted_entities: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    dispute: Mapped["Dispute"] = relationship(back_populates="evidence_items")


class ResolutionAction(Base):
    __tablename__ = "resolution_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dispute_id: Mapped[str] = mapped_column(ForeignKey("disputes.id"), nullable=False)
    action_type: Mapped[str] = mapped_column(String(64), nullable=False)
    # credit_note | replacement_order | refund_hold | escalate_ops | request_clarification | whatsapp_notify
    amount_inr: Mapped[float] = mapped_column(Float, default=0.0)
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=True)
    approval_status: Mapped[str] = mapped_column(String(32), default="pending")  # pending | approved | rejected | auto
    approved_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    execution_status: Mapped[str] = mapped_column(String(32), default="pending")  # pending | executed | blocked | failed
    external_ref: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    executed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    dispute: Mapped["Dispute"] = relationship(back_populates="actions")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dispute_id: Mapped[str] = mapped_column(ForeignKey("disputes.id"), nullable=False)
    step_name: Mapped[str] = mapped_column(String(64), nullable=False)
    actor: Mapped[str] = mapped_column(String(64), default="agent")
    decision: Mapped[str] = mapped_column(String(128), nullable=False)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    dispute: Mapped["Dispute"] = relationship(back_populates="audit_logs")
