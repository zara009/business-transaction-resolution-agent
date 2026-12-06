"""LangGraph state schema for the Business Transaction Resolution Agent."""

from __future__ import annotations

from typing import Any, Optional, TypedDict


class AgentState(TypedDict, total=False):
    dispute_id: str
    thread_id: str

    # Shopkeeper / Vendor / Role context
    shop_id: Optional[str]
    vendor_id: Optional[str]
    contact_id: Optional[str]
    routed_contact: Optional[dict[str, Any]]

    # Input metadata
    input_format: str  # text | audio | image | pdf
    submitted_by: str  # buyer | supplier
    raw_input: str
    file_path: Optional[str]
    language: str

    # SIE outputs
    extracted_text: str
    readability_score: float
    is_readable: bool
    readability_reason: str
    entities: dict[str, Any]

    # Record matching outputs
    party_match: Optional[dict[str, Any]]
    product_match: Optional[dict[str, Any]]
    received_product_match: Optional[dict[str, Any]]
    products_matched: list[dict[str, Any]]
    match_confidence: float
    linked_records: dict[str, Any]

    # Investigation & rules
    needs_clarification: bool
    clarification_question: str
    discrepancy_category: str
    findings: dict[str, Any]
    rule_evaluation: dict[str, Any]
    proposed_resolution: dict[str, Any]

    # Two-sided & workflow status
    status: str  # OPEN | AWAITING_CLARIFICATION | AWAITING_APPROVAL | ESCALATED | ON_HOLD | RESOLVED
    buyer_message: str
    supplier_message: str
    audit_events: list[dict[str, Any]]
