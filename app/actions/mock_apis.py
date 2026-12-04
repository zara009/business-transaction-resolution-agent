"""Mock Business APIs for credit notes, replacement dispatch, refund holds, WhatsApp, and verification."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.db.models import Dispute, Invoice, PaymentTransaction, ResolutionAction


def _ref(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:6].upper()}"


def execute_mock_action(db: Session, action: ResolutionAction) -> dict:
    """Execute an approved ResolutionAction against simulated business APIs."""
    atype = action.action_type
    payload = action.payload or {}
    now = datetime.now(timezone.utc).isoformat()

    if atype == "credit_note":
        ext_ref = _ref("CN")
        inv_num = payload.get("invoice_number")
        if inv_num:
            inv = db.query(Invoice).filter(Invoice.invoice_number == inv_num).first()
            if inv:
                inv.status = "credit_issued"
        result = {
            "api": "mock_erp.credit_notes.create",
            "credit_note_id": ext_ref,
            "invoice_number": inv_num,
            "amount_inr": action.amount_inr,
            "status": "issued",
            "timestamp": now,
        }
    elif atype == "replacement_order":
        ext_ref = _ref("REP")
        result = {
            "api": "mock_oms.replacements.schedule",
            "replacement_order_id": ext_ref,
            "product_sku": payload.get("product_sku"),
            "qty": payload.get("qty"),
            "status": "scheduled_for_dispatch",
            "timestamp": now,
        }
    elif atype == "refund_hold":
        ext_ref = _ref("RFD")
        pay_id = payload.get("duplicate_payment_id")
        if pay_id:
            pay = db.query(PaymentTransaction).filter(PaymentTransaction.payment_id == pay_id).first()
            if pay:
                pay.status = "refunded"
        result = {
            "api": "mock_payments.upi_refund.initiate",
            "refund_ref": ext_ref,
            "payment_id": pay_id,
            "amount_inr": action.amount_inr,
            "status": "refund_initiated",
            "timestamp": now,
        }
    elif atype == "escalate_ops":
        ext_ref = _ref("ESC")
        result = {
            "api": "mock_ops.tickets.create",
            "ticket_id": ext_ref,
            "priority": "high",
            "status": "assigned_to_ops_team",
            "timestamp": now,
        }
    else:
        ext_ref = _ref("ACT")
        result = {
            "api": "mock_business.generic",
            "ref": ext_ref,
            "status": "executed",
            "timestamp": now,
        }

    action.external_ref = ext_ref
    action.execution_status = "executed"
    action.executed_at = datetime.now(timezone.utc)
    action.result = result
    return result


def send_mock_whatsapp(recipient_phone: str, language: str, message: str) -> dict:
    """Simulate sending an approved WhatsApp notification in Tamil or English."""
    return {
        "api": "mock_whatsapp.messages.send",
        "message_id": _ref("WA"),
        "to": recipient_phone,
        "language": language,
        "preview": message[:200],
        "status": "sent",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def verify_resolution(db: Session, dispute: Dispute) -> dict:
    """Verification layer: ensure evidence, approvals, and executed actions match before closing."""
    actions = db.query(ResolutionAction).filter(ResolutionAction.dispute_id == dispute.id).all()
    executed = [a for a in actions if a.execution_status == "executed"]
    pending_financial = [
        a for a in actions if a.requires_approval and a.approval_status == "pending"
    ]

    checks = {
        "has_evidence": len(dispute.evidence_items) > 0,
        "no_pending_financial_approvals": len(pending_financial) == 0,
        "at_least_one_executed_action": len(executed) > 0,
        "external_refs_present": all(bool(a.external_ref) for a in executed) if executed else False,
    }
    verified = all(checks.values())
    return {
        "verified": verified,
        "checks": checks,
        "executed_refs": [a.external_ref for a in executed if a.external_ref],
    }
