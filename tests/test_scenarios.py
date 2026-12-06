"""End-to-end verification tests for Shopkeeper SQLite schema, Multi-Role Vendors, WhatsApp Chat API, SIE & 5 Scenarios."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from app.agent.graph import process_approval, submit_dispute_input
from app.db.seed import seed_database
from app.sie.sie_client import sie_client
from app.web.server import app as flask_app

flask_app.config["LOGIN_DISABLED"] = True  # tests call the API directly, without the demo login
from sample_data.generate_fixtures import generate_all_fixtures


class TestResolutionScenarios(unittest.TestCase):
    def setUp(self) -> None:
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
        self.assertEqual(dispute["assigned_role"], "supply")
        self.assertEqual(dispute["findings"]["shortage_qty"], 2.0)
        self.assertEqual(dispute["findings"]["buyer_asserted_delivered"], 8.0)
        self.assertEqual(dispute["findings"]["financial_impact_inr"], 240.0)
        self.assertEqual(dispute["status"], "AWAITING_APPROVAL")

        approved = process_approval(dispute["id"], decision="approve", approver_name="Karthik")
        self.assertEqual(approved["status"], "RESOLVED")
        self.assertEqual(approved["verification_status"], "verified")
        self.assertEqual(approved["actions"][0]["execution_status"], "executed")
        self.assertTrue(approved["actions"][0]["external_ref"].startswith("CN-"))

    def test_case_2_misspelled_product_whatsapp(self) -> None:
        dispute = submit_dispute_input(
            input_format="text",
            submitted_by="buyer",
            raw_input="Hi ABC Distributors, Sri Stores here. Ordered 12 Magi family pak boxes on INV-1025, only 9 delivered.",
        )
        self.assertEqual(dispute["product_sku"], "SKU-MAGGI-12")
        self.assertGreaterEqual(dispute["match_confidence"], 0.72)
        self.assertEqual(dispute["invoice_number"], "INV-1025")
        self.assertEqual(dispute["category"], "quantity_mismatch")
        self.assertEqual(dispute["findings"]["shortage_qty"], 3.0)
        self.assertEqual(dispute["findings"]["financial_impact_inr"], 360.0)

    def test_case_3_duplicate_payment_routes_to_accounts_and_reject_blocks(self) -> None:
        dispute = submit_dispute_input(
            input_format="text",
            submitted_by="buyer",
            raw_input="Sri Stores paid INV-1026 Aashirvaad Atta Rs 2400 twice via UPI.",
        )
        self.assertEqual(dispute["category"], "duplicate_payment")
        self.assertEqual(dispute["assigned_role"], "accounts")
        self.assertEqual(dispute["findings"]["financial_impact_inr"], 2400.0)
        self.assertTrue(any("RULE_DUP_PAY_HOLD" in h for h in dispute["rule_evaluation"]["holds"]))
        self.assertEqual(dispute["proposed_resolution"]["action_type"], "refund_hold")

        rejected = process_approval(dispute["id"], decision="reject", approver_name="Karthik")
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

    def test_shopkeeper_multi_role_vendor_and_whatsapp_chat_api(self) -> None:
        client = flask_app.test_client()
        self.assertEqual(client.get("/").status_code, 200)
        self.assertEqual(client.get("/api/health").status_code, 200)

        # Shopkeeper creates a new Vendor with a Sales contact, then adds an Accounts contact
        v_resp = client.post(
            "/api/vendors",
            json={
                "name": "Madurai Spice Wholesale",
                "category": "Spices",
                "contact_name": "Velan",
                "role": "sales",
                "default_language": "ta",
                "phone": "+91-98888-11111",
            },
        )
        self.assertEqual(v_resp.status_code, 201)
        vendor = v_resp.get_json()
        self.assertEqual(len(vendor["contacts"]), 1)

        c_resp = client.post(
            f"/api/vendors/{vendor['id']}/contacts",
            json={
                "contact_name": "Meena",
                "role": "accounts",
                "preferred_language": "en",
                "phone": "+91-98888-22222",
            },
        )
        self.assertEqual(c_resp.status_code, 201)
        self.assertEqual(len(c_resp.get_json()["contacts"]), 2)

        # Send WhatsApp chat message inside ABC Distributors Supply thread
        chat_send = client.post(
            "/api/chats/VND-ABC/send",
            json={
                "sender_type": "shopkeeper",
                "input_format": "text",
                "contact_id": "CNT-ABC-SUPPLY",
                "raw_input": "INV-1025 Magi family pak only 9 boxes delivered",
            },
        )
        self.assertEqual(chat_send.status_code, 201)
        chat_hist = client.get("/api/chats/VND-ABC?contact_id=CNT-ABC-SUPPLY").get_json()
        self.assertGreaterEqual(len(chat_hist["messages"]), 2)

        # Pulled WhatsApp fixtures API & path restriction check
        fx_resp = client.get("/api/fixtures")
        self.assertEqual(fx_resp.status_code, 200)
        filenames = [f["filename"] for f in fx_resp.get_json()["fixtures"]]
        self.assertIn("1000260304.pdf", filenames)
        self.assertIn("1000260314.png", filenames)

        from app.web.server import _resolve_allowed_file

        self.assertIsNone(_resolve_allowed_file("app/config.py"))
        self.assertIsNotNone(_resolve_allowed_file("sample_data/files/1000260301.pdf"))

    def test_pulled_synthetic_categories_price_damage_and_wrong_product(self) -> None:
        # 1. PDF invoice price discrepancy (INV-1028: ₹2050 billed vs ₹1800 PO -> 13.89% > 1% max variance)
        d_price = submit_dispute_input(
            input_format="pdf",
            submitted_by="buyer",
            file_path=self.fixtures["invoice_1028_pdf"],
            raw_input="Surya Dairy billed higher rate on INV-1028",
            vendor_id="VND-SUR",
        )
        self.assertEqual(d_price["category"], "invoice_discrepancy")
        self.assertEqual(d_price["findings"]["financial_impact_inr"], 250.0)
        self.assertEqual(d_price["status"], "ON_HOLD")
        self.assertTrue(any("RULE_PRICE_VARIANCE" in v for v in d_price["rule_evaluation"]["violations"]))

        # 2. Damaged goods photo (INV-1029)
        d_dmg = submit_dispute_input(
            input_format="image",
            submitted_by="buyer",
            file_path=self.fixtures["damaged_goods_image"],
            raw_input="3 crates damaged on INV-1029",
            vendor_id="VND-SUR",
        )
        self.assertEqual(d_dmg["category"], "damaged_goods")
        self.assertTrue(d_dmg["findings"]["has_image_evidence"])
        self.assertEqual(d_dmg["status"], "AWAITING_APPROVAL")

        # 3. Wrong product via Tamil voice note (INV-1030)
        d_wrong = submit_dispute_input(
            input_format="audio",
            submitted_by="buyer",
            file_path=self.fixtures["tamil_wrong_product_voice"],
            vendor_id="VND-KAV",
        )
        self.assertEqual(d_wrong["language"], "ta")
        self.assertEqual(d_wrong["invoice_number"], "INV-1030")
        self.assertEqual(d_wrong["category"], "wrong_product")
        self.assertEqual(d_wrong["status"], "AWAITING_APPROVAL")

        # 4. Spoken Tamil transcription normalization for live voice note (1000260343.m4a)
        from app.sie.extractor import extract_transaction_entities

        spoken_ta = (
            "வணக்கம் காவெரி இன்வாயிஸ் நம்பர் ஆரைத்தி முப்பது "
            "அந்த பிள்ள பார்லைசி விஸ்கேட்ட ஆடரு செய்தும் அனா தவரா இருக்கு பொருவில்லாம் "
            "அத்த டாட்டாவுப் போனைப் பிறிக்குங்க"
        )
        ent = extract_transaction_entities(spoken_ta)
        self.assertEqual(ent.party_name, "Kaveri FMCG Wholesale")
        self.assertEqual(ent.invoice_number, "INV-1030")
        self.assertEqual(ent.product_raw, "பார்லைசி")
        self.assertEqual(ent.claim_type, "wrong_product")

        # 5. Spoken Tamil transcription normalization for shopkeeper -> ABC Distributors (1000260345.m4a)
        spoken_maggi = (
            "விடாக்கும் இன்வாயிஸ் நம்பர் ஆயிரத்து இருபத்தி நாளு அதில் பத்து பாக்கேட் மாகி "
            "ஆடர் பண்ணும் அன்னா எட்டு பாக்கேட் மாட்டும்தா வந்திருக்கு ரெண்டு பாக்கேட் குறைவாருக்கு பாருங்க"
        )
        ent_maggi = extract_transaction_entities(spoken_maggi)
        self.assertEqual(ent_maggi.invoice_number, "INV-1024")
        self.assertEqual(ent_maggi.product_raw, "மாகி")
        self.assertEqual(ent_maggi.ordered_qty, 10.0)
        self.assertEqual(ent_maggi.delivered_qty, 8.0)
        self.assertEqual(ent_maggi.shortage_qty, 2.0)
        self.assertEqual(ent_maggi.claim_type, "quantity_mismatch")

    def test_superlinked_sie_primitives_and_guard(self) -> None:
        def fake_post(primitive, model, payload):
            if primitive == "extract" and "Decide" in model:
                labels = (payload.get("params") or {}).get("labels") or []
                if "polite neutral business update" in labels:
                    return {
                        "items": [
                            {
                                "entities": [],
                                "classifications": [{"label": "polite neutral business update", "score": 0.95}],
                            }
                        ]
                    }
                return {
                    "items": [
                        {
                            "entities": [],
                            "classifications": [{"label": "quantity mismatch shortage", "score": 0.91}],
                        }
                    ]
                }
            if primitive == "extract":
                return {
                    "items": [
                        {
                            "entities": [
                                {"label": "company or store", "text": "Sri Stores", "score": 0.92},
                                {"label": "product item", "text": "Maggi", "score": 0.89},
                            ],
                            "classifications": [],
                        }
                    ]
                }
            if primitive == "encode":
                n = len(payload["items"])
                return {"items": [{"dense": {"dims": 4, "values": [0.1, 0.2, 0.3, 0.4]}} for _ in range(n)]}
            if primitive == "score":
                return {
                    "scores": [
                        {"item_id": item["id"], "score": 0.99 if "maggi" in item["text"].lower() else 0.01, "rank": idx}
                        for idx, item in enumerate(payload["items"])
                    ]
                }
            return None

        with patch.object(sie_client, "is_configured", return_value=True), patch.object(
            sie_client, "_post", side_effect=fake_post
        ) as mock_post:
            dispute = submit_dispute_input(
                input_format="text",
                submitted_by="buyer",
                raw_input="Sri Stores: INV-1025 Magi family pak only 9 delivered.",
            )
            called_primitives = [call.args[0] for call in mock_post.call_args_list]
            self.assertIn("extract", called_primitives)
            self.assertIn("encode", called_primitives)
            self.assertIn("score", called_primitives)
            self.assertEqual(dispute["product_sku"], "SKU-MAGGI-12")
            guard_logs = [l for l in dispute["audit_logs"] if l["step_name"] == "communicate"]
            self.assertTrue(guard_logs)
            self.assertEqual(guard_logs[0]["details"]["buyer_guard"]["engine"], "sie_guard+policy")

    def test_saas_ui_routes_and_floating_assistant_modes_and_challenge(self) -> None:
        client = flask_app.test_client()
        self.assertEqual(client.get("/").status_code, 200)
        self.assertEqual(client.get("/static/styles.css").status_code, 200)
        self.assertEqual(client.get("/static/app.js").status_code, 200)

        # Auto-intent routing without requiring user to select mode
        auto_gen = client.post(
            "/api/assistant/chat",
            json={"mode": "auto", "message": "What is a credit note?"},
        )
        self.assertEqual(auto_gen.status_code, 200)
        self.assertEqual(auto_gen.get_json()["mode"], "general")

        auto_biz = client.post(
            "/api/assistant/chat",
            json={
                "mode": "auto",
                "context": {"invoice_number": "INV-1024", "po_number": "PO-501"},
                "message": "Have I paid for this invoice?",
            },
        )
        self.assertEqual(auto_biz.status_code, 200)
        self.assertEqual(auto_biz.get_json()["mode"], "business")

        # Mode B: General AI Assistant
        gen = client.post(
            "/api/assistant/chat",
            json={"mode": "general", "message": "Explain what three-way matching means."},
        )
        self.assertEqual(gen.status_code, 200)
        gen_data = gen.get_json()
        self.assertEqual(gen_data["mode"], "general")
        self.assertTrue(gen_data["answer"])

        # Mode A: Business Context Q&A
        biz = client.post(
            "/api/assistant/chat",
            json={
                "mode": "business",
                "context": {"invoice_number": "INV-1024", "po_number": "PO-501"},
                "message": "Have I paid for this invoice?",
            },
        )
        self.assertEqual(biz.status_code, 200)
        self.assertEqual(biz.get_json()["mode"], "business")
        self.assertIn("INV-1024", biz.get_json()["answer"])

        # Critical Scenario: Shopkeeper challenges an earlier AI conclusion
        ch = client.post(
            "/api/assistant/chat",
            json={
                "mode": "business",
                "context": {"invoice_number": "INV-1024", "po_number": "PO-501"},
                "message": "Your system says everything is correct, but the supplier delivered two damaged units. I cannot accept this.",
            },
        )
        self.assertEqual(ch.status_code, 200)
        ch_data = ch.get_json()
        self.assertEqual(ch_data["intent"], "challenge_reassessment")
        self.assertIn("challenge_card", ch_data)
        self.assertTrue(ch_data["challenge_card"]["requires_approval"])
        self.assertIsNone(ch_data["dispute"])  # Never silently mutates before confirmation or evidence

        # Mock vendor messaging endpoint (uses stored vendor contact phone without external API calls)
        msg_resp = client.post(
            "/api/messages/mock-send",
            json={
                "vendor_id": "VND-ABC",
                "contact_id": "CNT-ABC-SUPPLY",
                "message": "Please send replacement for 2 missing Maggi boxes on INV-1024.",
            },
        )
        self.assertEqual(msg_resp.status_code, 201)
        msg_data = msg_resp.get_json()
        self.assertEqual(msg_data["mode"], "mock_api")
        self.assertEqual(msg_data["status"], "sent")
        self.assertIn("+91-", msg_data["recipient_phone"])
        self.assertEqual(msg_data["mock_receipt"]["api"], "mock_whatsapp.messages.send")


if __name__ == "__main__":
    unittest.main()
