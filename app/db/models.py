"""SQLAlchemy ORM models for Shopkeeper, Multi-Role Vendors, WhatsApp Chat, Disputes, and Payment Reconciliation."""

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


class ShopProfile(Base):
    """Shopkeeper business profile entered by the user."""

    __tablename__ = "shop_profile"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    shop_name: Mapped[str] = mapped_column(String(128), nullable=False)
    owner_name: Mapped[str] = mapped_column(String(128), nullable=False)
    phone: Mapped[str] = mapped_column(String(32), nullable=False)
    preferred_language: Mapped[str] = mapped_column(String(16), default="ta")  # ta | en
    city: Mapped[str] = mapped_column(String(64), default="Chennai")
    gstin: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)


class Vendor(Base):
    """Vendor / supplier / distributor profile entered by the shopkeeper."""

    __tablename__ = "vendors"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    category: Mapped[str] = mapped_column(String(64), default="FMCG")
    city: Mapped[str] = mapped_column(String(64), default="Chennai")
    gstin: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    default_language: Mapped[str] = mapped_column(String(16), default="en")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    contacts: Mapped[list["VendorContact"]] = relationship(
        back_populates="vendor", cascade="all, delete-orphan"
    )


class VendorContact(Base):
    """Multiple role-based contacts under each vendor (sales, supply, accounts, dispatch, owner)."""

    __tablename__ = "vendor_contacts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), nullable=False)
    contact_name: Mapped[str] = mapped_column(String(128), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)  # sales | supply | accounts | dispatch | owner
    phone: Mapped[str] = mapped_column(String(32), nullable=False)
    preferred_language: Mapped[str] = mapped_column(String(16), default="en")
    handles_categories: Mapped[list] = mapped_column(JSON, default=list)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    vendor: Mapped["Vendor"] = relationship(back_populates="contacts")


class ChatMessage(Base):
    """WhatsApp-style message thread per vendor/contact for the shopkeeper demo."""

    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), nullable=False)
    contact_id: Mapped[Optional[str]] = mapped_column(ForeignKey("vendor_contacts.id"), nullable=True)
    dispute_id: Mapped[Optional[str]] = mapped_column(ForeignKey("disputes.id"), nullable=True)
    sender_type: Mapped[str] = mapped_column(String(32), nullable=False)  # shopkeeper | vendor_contact | agent
    message_type: Mapped[str] = mapped_column(String(32), default="text")  # text | audio | image | pdf | resolution_card
    body: Mapped[str] = mapped_column(Text, default="")
    attachment_path: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    language: Mapped[str] = mapped_column(String(16), default="en")
    sie_guard_status: Mapped[str] = mapped_column(String(32), default="n/a")  # passed | blocked | n/a
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Product(Base):
    """Product catalogue with canonical SKU and messy/multilingual aliases."""

    __tablename__ = "products"

    sku: Mapped[str] = mapped_column(String(32), primary_key=True)
    canonical_name: Mapped[str] = mapped_column(String(128), nullable=False)
    unit_name: Mapped[str] = mapped_column(String(32), default="box")
    unit_price_inr: Mapped[float] = mapped_column(Float, nullable=False)
    aliases: Mapped[list] = mapped_column(JSON, default=list)


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"

    po_number: Mapped[str] = mapped_column(String(32), primary_key=True)
    shop_id: Mapped[str] = mapped_column(ForeignKey("shop_profile.id"), nullable=False)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), nullable=False)
    contact_id: Mapped[Optional[str]] = mapped_column(ForeignKey("vendor_contacts.id"), nullable=True)
    product_sku: Mapped[str] = mapped_column(ForeignKey("products.sku"), nullable=False)
    raw_product_name: Mapped[str] = mapped_column(String(128), nullable=False)
    ordered_qty: Mapped[float] = mapped_column(Float, nullable=False)
    agreed_unit_price_inr: Mapped[float] = mapped_column(Float, nullable=False)
    total_amount_inr: Mapped[float] = mapped_column(Float, nullable=False)
    discount_inr: Mapped[float] = mapped_column(Float, default=0.0)
    delivery_terms: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    expected_delivery_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    source_channel: Mapped[str] = mapped_column(String(32), default="whatsapp")
    raw_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SupplierOrder(Base):
    """Supplier Sales Order (SO) confirmation compared independently against Purchase Order."""

    __tablename__ = "supplier_orders"

    so_number: Mapped[str] = mapped_column(String(32), primary_key=True)
    po_number: Mapped[Optional[str]] = mapped_column(ForeignKey("purchase_orders.po_number"), nullable=True)
    shop_id: Mapped[str] = mapped_column(ForeignKey("shop_profile.id"), nullable=False)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), nullable=False)
    product_sku: Mapped[str] = mapped_column(ForeignKey("products.sku"), nullable=False)
    confirmed_qty: Mapped[float] = mapped_column(Float, nullable=False)
    confirmed_unit_price_inr: Mapped[float] = mapped_column(Float, nullable=False)
    discount_inr: Mapped[float] = mapped_column(Float, default=0.0)
    delivery_terms: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    confirmation_status: Mapped[str] = mapped_column(String(32), default="confirmed")
    # confirmed | partial | modified | unconfirmed | rejected
    promised_delivery_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Invoice(Base):
    __tablename__ = "invoices"

    invoice_number: Mapped[str] = mapped_column(String(32), primary_key=True)
    po_number: Mapped[Optional[str]] = mapped_column(ForeignKey("purchase_orders.po_number"), nullable=True)
    shop_id: Mapped[str] = mapped_column(ForeignKey("shop_profile.id"), nullable=False)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), nullable=False)
    contact_id: Mapped[Optional[str]] = mapped_column(ForeignKey("vendor_contacts.id"), nullable=True)
    product_sku: Mapped[str] = mapped_column(ForeignKey("products.sku"), nullable=False)
    raw_product_name: Mapped[str] = mapped_column(String(128), nullable=False)
    invoiced_qty: Mapped[float] = mapped_column(Float, nullable=False)
    unit_price_inr: Mapped[float] = mapped_column(Float, nullable=False)
    tax_amount_inr: Mapped[float] = mapped_column(Float, default=0.0)
    discount_inr: Mapped[float] = mapped_column(Float, default=0.0)
    other_charges_inr: Mapped[float] = mapped_column(Float, default=0.0)
    total_amount_inr: Mapped[float] = mapped_column(Float, nullable=False)
    due_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    file_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    is_duplicate: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(32), default="issued")  # issued | disputed | settled | credit_issued
    order_status: Mapped[str] = mapped_column(String(32), default="confirmed")
    grn_status: Mapped[str] = mapped_column(String(32), default="pending")  # received | partial | damaged | wrong_product | pending
    payment_status: Mapped[str] = mapped_column(String(32), default="UNPAID")  # UNPAID | PARTIALLY_PAID | PAID | OVERPAID
    pdf_path: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DeliveryRecord(Base):
    __tablename__ = "delivery_records"

    delivery_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    invoice_number: Mapped[Optional[str]] = mapped_column(ForeignKey("invoices.invoice_number"), nullable=True)
    po_number: Mapped[Optional[str]] = mapped_column(ForeignKey("purchase_orders.po_number"), nullable=True)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), nullable=False)
    contact_id: Mapped[Optional[str]] = mapped_column(ForeignKey("vendor_contacts.id"), nullable=True)
    product_sku: Mapped[str] = mapped_column(ForeignKey("products.sku"), nullable=False)
    raw_product_name: Mapped[str] = mapped_column(String(128), nullable=False)
    delivered_qty: Mapped[float] = mapped_column(Float, nullable=False)
    condition: Mapped[str] = mapped_column(String(32), default="good")  # good | damaged | partial | unreadable
    signed_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    receipt_image_path: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PaymentEvidence(Base):
    """Original uploaded payment receipt or bank statement evidence + extraction metadata."""

    __tablename__ = "payment_evidence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    file_path: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    file_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    source_format: Mapped[str] = mapped_column(String(32), nullable=False)  # image | pdf | csv | xlsx | manual | chat
    extracted_text: Mapped[str] = mapped_column(Text, default="")
    extracted_fields: Mapped[dict] = mapped_column(JSON, default=dict)
    missing_fields: Mapped[list] = mapped_column(JSON, default=list)
    readability_score: Mapped[float] = mapped_column(Float, default=1.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PaymentTransaction(Base):
    __tablename__ = "payment_transactions"

    payment_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    invoice_number: Mapped[Optional[str]] = mapped_column(ForeignKey("invoices.invoice_number"), nullable=True)
    shop_id: Mapped[str] = mapped_column(ForeignKey("shop_profile.id"), nullable=False)
    vendor_id: Mapped[Optional[str]] = mapped_column(ForeignKey("vendors.id"), nullable=True)
    evidence_id: Mapped[Optional[int]] = mapped_column(ForeignKey("payment_evidence.id"), nullable=True)
    amount_inr: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String(8), default="INR")
    method: Mapped[str] = mapped_column(String(32), default="UPI")
    utr_reference: Mapped[str] = mapped_column(String(64), nullable=False)
    payment_ref: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    payer_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    payee_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    beneficiary_account_masked: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    provider_bank: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    source_type: Mapped[str] = mapped_column(String(32), default="receipt_upload")
    # receipt_upload | bank_statement | manual_entry | whatsapp_claim | seeded
    evidence_verified: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(32), default="successful")
    # successful | completed | pending | failed | reversed | duplicate | on_hold | refunded
    is_duplicate: Mapped[bool] = mapped_column(Boolean, default=False)
    dedupe_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    raw_metadata: Mapped[dict] = mapped_column(JSON, default=dict)
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    allocations: Mapped[list["PaymentAllocation"]] = relationship(
        back_populates="payment", cascade="all, delete-orphan"
    )


class PaymentAllocation(Base):
    """Many-to-many allocation linking payments to invoices (supports 1->many and many->1)."""

    __tablename__ = "payment_allocations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    payment_id: Mapped[str] = mapped_column(ForeignKey("payment_transactions.payment_id"), nullable=False)
    invoice_number: Mapped[str] = mapped_column(ForeignKey("invoices.invoice_number"), nullable=False)
    allocated_amount_inr: Mapped[float] = mapped_column(Float, nullable=False)
    match_confidence: Mapped[float] = mapped_column(Float, default=1.0)
    match_method: Mapped[str] = mapped_column(String(64), default="explicit_ref")
    status: Mapped[str] = mapped_column(String(32), default="confirmed")
    # confirmed | uncertain_pending_confirmation | rejected
    confirmed_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    payment: Mapped["PaymentTransaction"] = relationship(back_populates="allocations")


class PaymentAuditLog(Base):
    """Immutable audit log for payment ingestion, allocations, confirmations, and corrections."""

    __tablename__ = "payment_audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)  # payment | allocation | statement | invoice
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    actor: Mapped[str] = mapped_column(String(64), default="system")
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SupplierAgreement(Base):
    """Business rules and SLA agreements per vendor entered by the shopkeeper."""

    __tablename__ = "supplier_agreements"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), nullable=False)
    shop_id: Mapped[Optional[str]] = mapped_column(ForeignKey("shop_profile.id"), nullable=True)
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
    category: Mapped[str] = mapped_column(String(64), default="unknown")
    raised_by_role: Mapped[str] = mapped_column(String(32), default="buyer")  # buyer | supplier
    shop_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    vendor_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    contact_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    assigned_role: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)  # sales | supply | accounts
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
    supplier_response: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    shopkeeper_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    follow_up_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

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
    amount_inr: Mapped[float] = mapped_column(Float, default=0.0)
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=True)
    approval_status: Mapped[str] = mapped_column(String(32), default="pending")
    approved_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    execution_status: Mapped[str] = mapped_column(String(32), default="pending")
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


class Finding(Base):
    """Structured proactive discrepancy / risk finding detected by the Intelligence Engine."""

    __tablename__ = "findings"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), default="Medium")  # Critical | High | Medium | Low
    priority_score: Mapped[int] = mapped_column(Integer, default=50)
    priority_reason: Mapped[str] = mapped_column(Text, default="")

    vendor_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    po_number: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    so_number: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    delivery_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    invoice_number: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    payment_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    dispute_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)

    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    expected_value: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    actual_value: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    financial_impact_inr: Mapped[float] = mapped_column(Float, default=0.0)
    confidence_status: Mapped[str] = mapped_column(String(32), default="verified_mismatch")
    # verified_mismatch | needs_verification | shopkeeper_reported | unverified_claim
    evidence_refs: Mapped[list] = mapped_column(JSON, default=list)
    recommended_action: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(32), default="open")
    # open | in_review | disputed | resolved | dismissed
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    history_entries: Mapped[list["FindingHistory"]] = relationship(
        back_populates="finding", cascade="all, delete-orphan"
    )


class FindingHistory(Base):
    """Immutable history of finding detections, reassessments, shopkeeper contradictions, and status updates."""

    __tablename__ = "finding_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    finding_id: Mapped[str] = mapped_column(ForeignKey("findings.id"), nullable=False)
    actor: Mapped[str] = mapped_column(String(64), default="intelligence_engine")
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    # detected | reassessed | shopkeeper_context | status_change | auto_resolved
    previous_state: Mapped[dict] = mapped_column(JSON, default=dict)
    new_state: Mapped[dict] = mapped_column(JSON, default=dict)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    finding: Mapped["Finding"] = relationship(back_populates="history_entries")


class ScanRun(Base):
    """Tracks automated, upload-triggered, and scheduled reconciliation intelligence scans."""

    __tablename__ = "scan_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trigger: Mapped[str] = mapped_column(String(32), default="manual")
    status: Mapped[str] = mapped_column(String(32), default="completed")
    findings_created: Mapped[int] = mapped_column(Integer, default=0)
    findings_updated: Mapped[int] = mapped_column(Integer, default=0)
    findings_resolved: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
