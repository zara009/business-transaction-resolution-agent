"""Compiled LangGraph investigation workflow, WhatsApp chat integration, and SQLite persistence."""

from __future__ import annotations

import uuid
from typing import Optional

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from app.actions.mock_apis import execute_mock_action, send_mock_whatsapp, verify_resolution
from app.agent.nodes import (
    clarification_node,
    communicate_node,
    evaluate_rules_node,
    intake_node,
    investigate_node,
    match_records_node,
    propose_resolution_node,
    route_after_match,
)
from app.agent.state import AgentState
from app.db.database import get_session, init_db
from app.db.models import (
    AuditLog,
    ChatMessage,
    Dispute,
    DisputeEvidence,
    ResolutionAction,
    ShopProfile,
    Vendor,
    VendorContact,
)

_checkpointer = MemorySaver()


def build_investigation_graph():
    """Build and compile the LangGraph StateGraph for transaction dispute investigation."""
    builder = StateGraph(AgentState)
    builder.add_node("intake", intake_node)
    builder.add_node("match_records", match_records_node)
    builder.add_node("clarify", clarification_node)
    builder.add_node("investigate", investigate_node)
    builder.add_node("evaluate_rules", evaluate_rules_node)
    builder.add_node("propose_resolution", propose_resolution_node)
    builder.add_node("communicate", communicate_node)

    builder.add_edge(START, "intake")
    builder.add_edge("intake", "match_records")
    builder.add_conditional_edges(
        "match_records",
        route_after_match,
        {
            "clarify": "clarify",
            "investigate": "investigate",
        },
    )
    builder.add_edge("clarify", "communicate")
    builder.add_edge("investigate", "evaluate_rules")
    builder.add_edge("evaluate_rules", "propose_resolution")
    builder.add_edge("propose_resolution", "communicate")
    builder.add_edge("communicate", END)

    return builder.compile(checkpointer=_checkpointer)


investigation_graph = build_investigation_graph()


def _persist_dispute_state(
    dispute_id: str,
    thread_id: str,
    result_state: AgentState,
    raw_input: str,
    input_format: str,
    submitted_by: str,
    file_path: Optional[str],
    record_chat: bool = True,
) -> dict:
    """Persist LangGraph run results, evidence, actions, WhatsApp chat messages, and audit logs."""
    linked = result_state.get("linked_records") or {}
    inv = linked.get("invoice") or {}
    po = linked.get("po") or {}
    product_match = result_state.get("product_match") or {}
    routed = result_state.get("routed_contact") or {}
    proposal = result_state.get("proposed_resolution") or {}

    with get_session() as db:
        dispute = db.query(Dispute).filter(Dispute.id == dispute_id).first()
        if not dispute:
            dispute = Dispute(id=dispute_id, thread_id=thread_id)
            db.add(dispute)

        dispute.status = result_state.get("status", "OPEN")
        dispute.category = result_state.get("discrepancy_category", "unknown")
        if not dispute.raised_by_role:
            dispute.raised_by_role = submitted_by

        shop_row = db.query(ShopProfile).first()
        dispute.shop_id = (
            result_state.get("shop_id")
            or inv.get("shop_id")
            or po.get("shop_id")
            or (shop_row.id if shop_row else "SHOP-SRI")
        )
        dispute.vendor_id = (
            result_state.get("vendor_id")
            or inv.get("vendor_id")
            or po.get("vendor_id")
            or routed.get("vendor_id")
        )
        dispute.contact_id = result_state.get("contact_id") or routed.get("contact_id")
        dispute.assigned_role = routed.get("role")
        dispute.language = result_state.get("language", "en")
        dispute.po_number = po.get("po_number") or inv.get("po_number")
        dispute.invoice_number = inv.get("invoice_number")
        dispute.product_sku = product_match.get("sku") or inv.get("product_sku")
        dispute.match_confidence = float(result_state.get("match_confidence", 0.0) or 0.0)
        dispute.summary = proposal.get("summary") or result_state.get("extracted_text", "")[:240]
        dispute.findings = result_state.get("findings") or {}
        dispute.rule_evaluation = result_state.get("rule_evaluation") or {}
        dispute.proposed_resolution = proposal
        dispute.buyer_message = result_state.get("buyer_message", "")
        dispute.supplier_message = result_state.get("supplier_message", "")
        dispute.clarification_question = result_state.get("clarification_question", "")
        dispute.verification_status = (
            "awaiting_clarification"
            if dispute.status == "AWAITING_CLARIFICATION"
            else "pending_approval"
        )

        ev = DisputeEvidence(
            dispute_id=dispute_id,
            submitted_by=submitted_by,
            input_format=input_format,
            language=result_state.get("language", "en"),
            raw_content=raw_input,
            extracted_text=result_state.get("extracted_text", ""),
            file_path=file_path,
            readability_score=float(result_state.get("readability_score", 1.0)),
            extracted_entities=result_state.get("entities") or {},
        )
        db.add(ev)

        db.query(ResolutionAction).filter(
            ResolutionAction.dispute_id == dispute_id,
            ResolutionAction.approval_status == "pending",
        ).delete()

        if proposal and proposal.get("action_type"):
            action = ResolutionAction(
                dispute_id=dispute_id,
                action_type=proposal["action_type"],
                amount_inr=float(proposal.get("amount_inr", 0.0) or 0.0),
                requires_approval=bool(proposal.get("requires_approval", True)),
                approval_status="pending" if proposal.get("requires_approval", True) else "auto",
                execution_status="pending",
                payload=proposal,
            )
            db.add(action)

        for evt in result_state.get("audit_events") or []:
            db.add(
                AuditLog(
                    dispute_id=dispute_id,
                    step_name=evt["step_name"],
                    actor="langgraph_agent",
                    decision=evt["decision"],
                    details=evt.get("details") or {},
                )
            )

        # Mirror into WhatsApp-style chat_messages if vendor context exists
        target_vendor_id = dispute.vendor_id
        if not target_vendor_id:
            first_v = db.query(Vendor).first()
            target_vendor_id = first_v.id if first_v else None

        if record_chat and target_vendor_id:
            incoming_body = raw_input.strip() or result_state.get("extracted_text", "").strip() or f"[{input_format.upper()} attachment]"
            db.add(
                ChatMessage(
                    vendor_id=target_vendor_id,
                    contact_id=dispute.contact_id,
                    dispute_id=dispute_id,
                    sender_type="shopkeeper" if submitted_by == "buyer" else "vendor_contact",
                    message_type=input_format,
                    body=incoming_body,
                    attachment_path=file_path,
                    language=dispute.language,
                    sie_guard_status="n/a",
                )
            )
            agent_reply = (
                dispute.clarification_question
                if dispute.status == "AWAITING_CLARIFICATION"
                else (dispute.buyer_message or dispute.summary)
            )
            if agent_reply:
                db.add(
                    ChatMessage(
                        vendor_id=target_vendor_id,
                        contact_id=dispute.contact_id,
                        dispute_id=dispute_id,
                        sender_type="agent",
                        message_type="resolution_card",
                        body=agent_reply,
                        language=dispute.language,
                        sie_guard_status="passed",
                    )
                )

    return serialize_dispute(dispute_id)


def submit_dispute_input(
    raw_input: str = "",
    input_format: str = "text",
    submitted_by: str = "buyer",
    file_path: Optional[str] = None,
    language: Optional[str] = None,
    dispute_id: Optional[str] = None,
    vendor_id: Optional[str] = None,
    contact_id: Optional[str] = None,
    record_chat: bool = True,
) -> dict:
    """Create a new dispute or add evidence to an existing dispute and run LangGraph."""
    init_db()
    is_followup = bool(dispute_id)
    if not dispute_id:
        dispute_id = f"DSP-{uuid.uuid4().hex[:6].upper()}"
        thread_id = f"thread-{dispute_id}"
    else:
        with get_session() as db:
            existing = db.query(Dispute).filter(Dispute.id == dispute_id).first()
            if not existing:
                raise ValueError(f"Dispute {dispute_id} not found")
            thread_id = existing.thread_id
            vendor_id = vendor_id or existing.vendor_id
            contact_id = contact_id or existing.contact_id

    initial_state: AgentState = {
        "dispute_id": dispute_id,
        "thread_id": thread_id,
        "vendor_id": vendor_id,
        "contact_id": contact_id,
        "input_format": input_format,
        "submitted_by": submitted_by,
        "raw_input": raw_input,
        "file_path": file_path,
        "language": language or "",
        "audit_events": [],
    }
    if is_followup:
        initial_state["audit_events"] = [
            {
                "step_name": "followup_received",
                "decision": f"evidence_submitted_by_{submitted_by}",
                "details": {"input_format": input_format},
            }
        ]

    config = {"configurable": {"thread_id": thread_id}}
    result_state = investigation_graph.invoke(initial_state, config=config)
    return _persist_dispute_state(
        dispute_id=dispute_id,
        thread_id=thread_id,
        result_state=result_state,
        raw_input=raw_input,
        input_format=input_format,
        submitted_by=submitted_by,
        file_path=file_path,
        record_chat=record_chat,
    )


def process_approval(
    dispute_id: str,
    decision: str,
    approver_name: str = "Karthik (Shopkeeper)",
    chosen_action_type: Optional[str] = None,
) -> dict:
    """Human-in-the-Loop approval gate before executing Mock Business APIs."""
    decision_norm = decision.lower().strip()
    if decision_norm not in ("approve", "reject"):
        raise ValueError("decision must be 'approve' or 'reject'")

    with get_session() as db:
        dispute = db.query(Dispute).filter(Dispute.id == dispute_id).first()
        if not dispute:
            raise ValueError(f"Dispute {dispute_id} not found")

        pending_actions = (
            db.query(ResolutionAction)
            .filter(
                ResolutionAction.dispute_id == dispute_id,
                ResolutionAction.approval_status == "pending",
            )
            .all()
        )
        if not pending_actions:
            raise ValueError(f"No pending actions awaiting approval for {dispute_id}")

        for act in pending_actions:
            if decision_norm == "reject":
                act.approval_status = "rejected"
                act.approved_by = approver_name
                act.execution_status = "blocked"
                act.result = {"reason": f"Rejected by {approver_name}"}
            else:
                if chosen_action_type and act.action_type in ("credit_note", "replacement_order"):
                    act.action_type = chosen_action_type
                act.approval_status = "approved"
                act.approved_by = approver_name
                execute_mock_action(db, act)

        if decision_norm == "reject":
            dispute.status = "REJECTED"
            dispute.verification_status = "rejected_by_human"
            db.add(
                AuditLog(
                    dispute_id=dispute_id,
                    step_name="human_approval_gate",
                    actor=approver_name,
                    decision="rejected_financial_action",
                    details={"actions_blocked": len(pending_actions)},
                )
            )
            if dispute.vendor_id:
                db.add(
                    ChatMessage(
                        vendor_id=dispute.vendor_id,
                        contact_id=dispute.contact_id,
                        dispute_id=dispute_id,
                        sender_type="agent",
                        message_type="resolution_card",
                        body=f"[{dispute_id}] Action rejected and blocked by {approver_name}.",
                        language=dispute.language,
                        sie_guard_status="passed",
                    )
                )
        else:
            wa_logs = []
            if dispute.shop_id:
                shop = db.query(ShopProfile).filter(ShopProfile.id == dispute.shop_id).first()
                if shop and dispute.buyer_message:
                    wa_logs.append(
                        send_mock_whatsapp(shop.phone, shop.preferred_language, dispute.buyer_message)
                    )
            if dispute.contact_id:
                cnt = db.query(VendorContact).filter(VendorContact.id == dispute.contact_id).first()
                if cnt and dispute.supplier_message:
                    wa_logs.append(
                        send_mock_whatsapp(cnt.phone, cnt.preferred_language, dispute.supplier_message)
                    )

            verification = verify_resolution(db, dispute)
            dispute.verification_status = "verified" if verification["verified"] else "verification_failed"
            if any(a.action_type == "escalate_ops" for a in pending_actions):
                dispute.status = "ESCALATED"
            elif verification["verified"]:
                dispute.status = "RESOLVED"

            db.add(
                AuditLog(
                    dispute_id=dispute_id,
                    step_name="human_approval_and_verification",
                    actor=approver_name,
                    decision="approved_and_executed",
                    details={"verification": verification, "whatsapp_notifications": wa_logs},
                )
            )
            if dispute.vendor_id:
                refs = ", ".join(verification.get("executed_refs") or [])
                db.add(
                    ChatMessage(
                        vendor_id=dispute.vendor_id,
                        contact_id=dispute.contact_id,
                        dispute_id=dispute_id,
                        sender_type="agent",
                        message_type="resolution_card",
                        body=f"[{dispute_id}] Approved by {approver_name}. Executed & Verified ({refs}).",
                        language=dispute.language,
                        sie_guard_status="passed",
                    )
                )

    return serialize_dispute(dispute_id)


def serialize_dispute(dispute_id: str) -> dict:
    """Return full JSON-serializable view of a dispute with routed contact, evidence, actions, and audit trail."""
    with get_session() as db:
        d = db.query(Dispute).filter(Dispute.id == dispute_id).first()
        if not d:
            raise ValueError(f"Dispute {dispute_id} not found")
        vendor_name = None
        contact_info = None
        if d.vendor_id:
            v = db.query(Vendor).filter(Vendor.id == d.vendor_id).first()
            vendor_name = v.name if v else None
        if d.contact_id:
            c = db.query(VendorContact).filter(VendorContact.id == d.contact_id).first()
            if c:
                contact_info = {
                    "id": c.id,
                    "contact_name": c.contact_name,
                    "role": c.role,
                    "phone": c.phone,
                    "preferred_language": c.preferred_language,
                }
        return {
            "id": d.id,
            "thread_id": d.thread_id,
            "status": d.status,
            "category": d.category,
            "raised_by_role": d.raised_by_role,
            "shop_id": d.shop_id,
            "vendor_id": d.vendor_id,
            "vendor_name": vendor_name,
            "contact_id": d.contact_id,
            "assigned_role": d.assigned_role,
            "routed_contact": contact_info,
            "language": d.language,
            "po_number": d.po_number,
            "invoice_number": d.invoice_number,
            "product_sku": d.product_sku,
            "match_confidence": d.match_confidence,
            "summary": d.summary,
            "findings": d.findings,
            "rule_evaluation": d.rule_evaluation,
            "proposed_resolution": d.proposed_resolution,
            "buyer_message": d.buyer_message,
            "supplier_message": d.supplier_message,
            "clarification_question": d.clarification_question,
            "verification_status": d.verification_status,
            "supplier_response": d.supplier_response,
            "shopkeeper_notes": d.shopkeeper_notes,
            "follow_up_at": d.follow_up_at.isoformat() if d.follow_up_at else None,
            "resolution_date": d.resolution_date.isoformat() if d.resolution_date else None,
            "created_at": d.created_at.isoformat() if d.created_at else None,
            "updated_at": d.updated_at.isoformat() if d.updated_at else None,
            "evidence": [
                {
                    "id": e.id,
                    "submitted_by": e.submitted_by,
                    "input_format": e.input_format,
                    "language": e.language,
                    "raw_content": e.raw_content,
                    "extracted_text": e.extracted_text,
                    "file_path": e.file_path,
                    "readability_score": e.readability_score,
                    "extracted_entities": e.extracted_entities,
                    "created_at": e.created_at.isoformat() if e.created_at else None,
                }
                for e in d.evidence_items
            ],
            "actions": [
                {
                    "id": a.id,
                    "action_type": a.action_type,
                    "amount_inr": a.amount_inr,
                    "requires_approval": a.requires_approval,
                    "approval_status": a.approval_status,
                    "approved_by": a.approved_by,
                    "execution_status": a.execution_status,
                    "external_ref": a.external_ref,
                    "payload": a.payload,
                    "result": a.result,
                }
                for a in d.actions
            ],
            "audit_logs": [
                {
                    "id": log.id,
                    "step_name": log.step_name,
                    "actor": log.actor,
                    "decision": log.decision,
                    "details": log.details,
                    "created_at": log.created_at.isoformat() if log.created_at else None,
                }
                for log in d.audit_logs
            ],
        }
