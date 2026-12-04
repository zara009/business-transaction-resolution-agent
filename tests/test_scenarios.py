"""End-to-end verification tests for all 5 Hackathon Scenarios, Safety Gates, and Flask API."""

from __future__ import annotations

import unittest

from app.agent.graph import process_approval, submit_dispute_input
from app.db.database import get_session, init_db
from app.db.models import Dispute
from app.db.seed import seed_database
from app.web.server import app as flask_app
from sample_data.generate_fixtures import generate_all_fixtures


class TestResolutionScenarios(unittest.TestCase):
    def setUp(self) -> None:
        init_db()
        with get_session() as db:
            db.query(Dispute).delete()
        seed_database(force_reset=True)
        self.fixtures = generate_all_fixtures()

    def test_case_1_tamil_voice_shortage_and_approval(self) -> None:
        dispute = submit_dispute_input(
            input_format="audio",
            submitted_by="buyer",
            file_path=self.fixtures["tamil_voice_note"],
        )
        self.assertEqual(dispute["language"], "ta")
        self.assertEqual(dispute["invoice_number"], "INV-1024")
        self.assertEqual(dispute["product_sku"], "SKU-MAGGI-12")
        self.assertEqual(dispute["category"], "quantity_mismatch")
        self.assertEqual(dispute["findings"]["shortage_qty"], 2.0)
        self.assertEqual(dispute["findings"]["buyer_asserted_delivered"], 8.0)
        self.assertEqual(dispute["findings"]["financial_impact_inr"], 240.0)
        self.assertEqual(dispute["status"], "AWAITING_APPROVAL")
        self.assertEqual(dispute["actions"][0]["approval_status"], "pending")

        approved = process_approval(dispute["id"], decision="approve", approver_name="Ops Lead")
        self.assertEqual(approved["status"], "RESOLVED")
        self.assertEqual(approved["verification_status"], "verified")
        self.assertEqual(approved["actions"][0]["execution_status"], "executed")
        self.assertTrue(approved["actions"][0]["external_ref"].startswith("CN-"))

    def test_case_2_misspelled_product_whatsapp(self) -> None:
        dispute = submit_dispute_input(
            input_format="text",
            submitted_by="buyer",
            raw_input="Hi ABC Distributors, Lakshmi Super Mart here. Ordered 12 Magi family pak boxes, only 9 delivered.",
        )
        self.assertEqual(dispute["product_sku"], "SKU-MAGGI-12")
        self.assertGreaterEqual(dispute["match_confidence"], 0.72)
        self.assertEqual(dispute["invoice_number"], "INV-1025")
        self.assertEqual(dispute["category"], "quantity_mismatch")
        self.assertEqual(dispute["findings"]["shortage_qty"], 3.0)
        self.assertEqual(dispute["findings"]["financial_impact_inr"], 360.0)
        self.assertEqual(dispute["status"], "AWAITING_APPROVAL")

    def test_case_3_duplicate_payment_hold_and_reject_safety(self) -> None:
        dispute = submit_dispute_input(
            input_format="text",
            submitted_by="buyer",
            raw_input="Lakshmi Super Mart paid INV-1026 Aashirvaad Atta Rs 2400 twice via UPI.",
        )
        self.assertEqual(dispute["category"], "duplicate_payment")
        self.assertEqual(dispute["findings"]["financial_impact_inr"], 2400.0)
        self.assertTrue(any("RULE_DUP_PAY_HOLD" in h for h in dispute["rule_evaluation"]["holds"]))
        self.assertEqual(dispute["proposed_resolution"]["action_type"], "refund_hold")
        self.assertEqual(dispute["status"], "AWAITING_APPROVAL")

        rejected = process_approval(dispute["id"], decision="reject", approver_name="Finance Lead")
        self.assertEqual(rejected["status"], "REJECTED")
        self.assertEqual(rejected["actions"][0]["execution_status"], "blocked")

    def test_case_4_unreadable_receipt_requests_clarification(self) -> None:
        dispute = submit_dispute_input(
            input_format="image",
            submitted_by="buyer",
            file_path=self.fixtures["unreadable_receipt_image"],
        )
        self.assertEqual(dispute["status"], "AWAITING_CLARIFICATION")
        self.assertTrue(bool(dispute["clarification_question"]))
        self.assertLess(dispute["evidence"][0]["readability_score"], 0.45)

    def test_case_5_two_sided_supplier_conflict_escalates(self) -> None:
        d_buyer = submit_dispute_input(
            input_format="image",
            submitted_by="buyer",
            file_path=self.fixtures["clear_receipt_image"],
            raw_input="Sri Stores reporting shortage on INV-1024",
        )
        self.assertEqual(d_buyer["category"], "quantity_mismatch")
        self.assertEqual(d_buyer["status"], "AWAITING_APPROVAL")

        d_conflict = submit_dispute_input(
            dispute_id=d_buyer["id"],
            input_format="text",
            submitted_by="supplier",
            raw_input="ABC Distributors disputes this claim: for INV-1024 we delivered 10 boxes and got full signature.",
        )
        self.assertEqual(d_conflict["status"], "ESCALATED")
        self.assertTrue(d_conflict["findings"]["has_conflicting_evidence"])
        self.assertEqual(d_conflict["proposed_resolution"]["action_type"], "escalate_ops")
        self.assertEqual(len(d_conflict["evidence"]), 2)

    def test_pdf_invoice_extraction_and_flask_api(self) -> None:
        d_pdf = submit_dispute_input(
            input_format="pdf",
            submitted_by="buyer",
            file_path=self.fixtures["invoice_pdf"],
            raw_input="Only 8 delivered against this invoice PDF",
        )
        self.assertEqual(d_pdf["invoice_number"], "INV-1024")
        self.assertEqual(d_pdf["findings"]["shortage_qty"], 2.0)

        client = flask_app.test_client()
        self.assertEqual(client.get("/api/health").status_code, 200)
        self.assertEqual(client.get("/api/records").status_code, 200)
        demo_resp = client.post("/api/demo/2")
        self.assertEqual(demo_resp.status_code, 201)
        self.assertEqual(demo_resp.get_json()["product_sku"], "SKU-MAGGI-12")


if __name__ == "__main__":
    unittest.main()
