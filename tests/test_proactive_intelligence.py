"""Comprehensive 15-Scenario Test Suite for Proactive Transaction Intelligence & Resolution."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from app.agent.graph import submit_dispute_input
from app.db.database import get_session
from app.db.models import (
    DeliveryRecord,
    Dispute,
    Finding,
    Invoice,
    PaymentTransaction,
    PurchaseOrder,
    SupplierOrder,
)
from app.db.seed import seed_database
from app.intelligence.lifecycle import build_transaction_lifecycle
from app.intelligence.scanner import (
    add_finding_context,
    get_intelligence_summary,
    list_findings,
    run_proactive_scan,
)
from app.payments.reconciler import allocate_payment_explicit, record_manual_payment
from app.web.server import app as flask_app

flask_app.config["LOGIN_DISABLED"] = True  # tests call the API directly, without the demo login


class TestProactiveIntelligence(unittest.TestCase):
    def setUp(self) -> None:
        seed_database(force_reset=True)

    def test_01_full_po_so_grn_invoice_payment_match_has_zero_findings(self) -> None:
        # INV-1026: PO-503 (10 @ 240 = 2400), SO-603 confirmed, DEL-803 good 10, Paid 2400 (with duplicate PAY-9002 excluded)
        # Create a brand new completely clean transaction PO-901 -> SO-901 -> INV-901 -> DEL-901 -> PAY-901
        with get_session() as db:
            db.add(PurchaseOrder(
                po_number="PO-901", shop_id="SHOP-SRI", vendor_id="VND-ABC",
                product_sku="SKU-MAGGI-12", raw_product_name="Maggi 12 pcs",
                ordered_qty=5, agreed_unit_price_inr=120.0, total_amount_inr=600.0,
            ))
            db.add(SupplierOrder(
                so_number="SO-901", po_number="PO-901", shop_id="SHOP-SRI", vendor_id="VND-ABC",
                product_sku="SKU-MAGGI-12", confirmed_qty=5, confirmed_unit_price_inr=120.0, confirmation_status="confirmed",
            ))
            db.add(Invoice(
                invoice_number="INV-901", po_number="PO-901", shop_id="SHOP-SRI", vendor_id="VND-ABC",
                product_sku="SKU-MAGGI-12", raw_product_name="Maggi 12 pcs",
                invoiced_qty=5, unit_price_inr=120.0, total_amount_inr=600.0,
            ))
            db.add(DeliveryRecord(
                delivery_id="DEL-901", invoice_number="INV-901", po_number="PO-901", vendor_id="VND-ABC",
                product_sku="SKU-MAGGI-12", raw_product_name="Maggi 12 pcs",
                delivered_qty=5, condition="good", signed_by="Karthik",
            ))
        record_manual_payment(
            vendor_id="VND-ABC", amount_inr=600.0, method="UPI",
            invoice_number="INV-901", utr_reference="UTR901CLEAN", evidence_verified=True,
        )
        run_proactive_scan(trigger="test")
        f_inv901 = [f for f in list_findings(invoice_number="INV-901") if f["status"] != "resolved"]
        self.assertEqual(f_inv901, [])
        with get_session() as db:
            lc = build_transaction_lifecycle(db, invoice_number="INV-901")[0]
        self.assertEqual(lc["stages"]["purchase_order"]["status"], "issued")
        self.assertEqual(lc["stages"]["supplier_order"]["status"], "confirmed")
        self.assertEqual(lc["stages"]["goods_receipt"]["status"], "received")
        self.assertEqual(lc["stages"]["payment"]["status"], "PAID")
        self.assertEqual(lc["stages"]["reconciliation"]["status"], "clean")

    def test_02_03_04_05_shortage_partial_missing_grn_price_and_duplicate_invoice(self) -> None:
        # Add a duplicate hash invoice & calculation mismatch + price variance
        with get_session() as db:
            db.add(Invoice(
                invoice_number="INV-902A", po_number="PO-501", shop_id="SHOP-SRI", vendor_id="VND-ABC",
                product_sku="SKU-MAGGI-12", raw_product_name="Maggi",
                invoiced_qty=10, unit_price_inr=120.0, total_amount_inr=1200.0, file_hash="SAMEHASH123",
            ))
            db.add(Invoice(
                invoice_number="INV-902B", po_number="PO-501", shop_id="SHOP-SRI", vendor_id="VND-ABC",
                product_sku="SKU-MAGGI-12", raw_product_name="Maggi",
                invoiced_qty=10, unit_price_inr=120.0, total_amount_inr=1200.0, file_hash="SAMEHASH123", is_duplicate=True,
            ))
            db.add(Invoice(
                invoice_number="INV-903", po_number="PO-501", shop_id="SHOP-SRI", vendor_id="VND-ABC",
                product_sku="SKU-MAGGI-12", raw_product_name="Maggi",
                invoiced_qty=12, unit_price_inr=150.0, tax_amount_inr=100.0, total_amount_inr=1700.0,
            ))
        run_proactive_scan(trigger="test")
        cats = {f["category"] for f in list_findings()}
        # Seeded partial delivery (INV-1024/1025), missing GRN (INV-1027/1028), price mismatch (INV-1028/903), duplicate & calc mismatch
        self.assertIn("partial_delivery", cats)
        self.assertIn("missing_goods_receipt", cats)
        self.assertIn("invoice_price_mismatch", cats)
        self.assertIn("invoice_qty_mismatch", cats)
        self.assertIn("invoice_calculation_mismatch", cats)
        self.assertIn("duplicate_invoice", cats)
        self.assertIn("po_so_price_mismatch", cats)
        self.assertIn("unconfirmed_supplier_order", cats)

    def test_06_07_08_09_10_payment_scenarios_overdue_unpaid_partial_split_multi_unmatched(self) -> None:
        # 6: INV-1027 is seeded unpaid with past due_date -> invoice_overdue
        # Create INV-904 & INV-905 paid by 1 split payment; INV-906 paid by 2 payments; plus 1 unmatched payment
        with get_session() as db:
            for num, amt in (("INV-904", 500.0), ("INV-905", 700.0), ("INV-906", 1000.0)):
                db.add(Invoice(
                    invoice_number=num, po_number="PO-501", shop_id="SHOP-SRI", vendor_id="VND-ABC",
                    product_sku="SKU-MAGGI-12", raw_product_name="Maggi",
                    invoiced_qty=5, unit_price_inr=amt / 5, total_amount_inr=amt,
                ))
        p_split = record_manual_payment(
            vendor_id="VND-ABC", amount_inr=1200.0, method="NEFT",
            utr_reference="NEFT904SPLIT", evidence_verified=True,
        )
        allocate_payment_explicit(
            p_split["payment_id"],
            [{"invoice_number": "INV-904", "amount_inr": 500.0}, {"invoice_number": "INV-905", "amount_inr": 700.0}],
        )
        # Multiple payments on INV-906 (400 + 300 = 700 -> partial, 300 outstanding)
        record_manual_payment(vendor_id="VND-ABC", amount_inr=400.0, method="UPI", invoice_number="INV-906", utr_reference="UPI906A", evidence_verified=True)
        record_manual_payment(vendor_id="VND-ABC", amount_inr=300.0, method="UPI", invoice_number="INV-906", utr_reference="UPI906B", evidence_verified=True)
        # Unallocated payment
        p_unmatched = record_manual_payment(vendor_id="VND-KAV", amount_inr=950.0, method="IMPS", utr_reference="IMPS999UNMATCH", evidence_verified=True)

        run_proactive_scan(trigger="test")
        all_f = list_findings(status="open")
        cats = {f["category"] for f in all_f}
        self.assertIn("invoice_overdue", cats)
        self.assertIn("unallocated_payment", cats)

        f_906 = [f for f in all_f if f["invoice_number"] == "INV-906" and f["category"] == "invoice_partially_paid"]
        self.assertTrue(f_906)
        self.assertEqual(f_906[0]["financial_impact_inr"], 300.0)
        f_unm = [f for f in all_f if f["payment_id"] == p_unmatched["payment_id"]]
        self.assertTrue(f_unm)

    def test_11_12_13_14_contradiction_supplier_response_unresponsive_and_evidence_update(self) -> None:
        client = flask_app.test_client()
        # Scenario 11: Shopkeeper contradicts an earlier clean status on INV-1026
        ch = client.post(
            "/api/assistant/chat",
            json={
                "mode": "auto",
                "context": {"invoice_number": "INV-1026", "po_number": "PO-503"},
                "message": "Actually, two packets were damaged when they arrived. The supplier promised to replace them.",
            },
        )
        self.assertEqual(ch.status_code, 200)
        ch_data = ch.get_json()
        fnd_id = ch_data["challenge_card"]["finding_id"]
        self.assertTrue(fnd_id)
        detail = client.get(f"/api/intelligence/findings/{fnd_id}").get_json()
        self.assertEqual(detail["confidence_status"], "shopkeeper_reported")
        self.assertGreaterEqual(len(detail["history"]), 1)

        # Scenario 14: Adding context / new evidence preserves previous history cleanly
        upd = add_finding_context(fnd_id, note="Uploaded delivery slip photo showing damaged corner", contradicts_previous=True)
        self.assertGreaterEqual(len(upd["history"]), 2)

        # Scenario 12: Supplier promises a replacement on an open dispute
        disp = submit_dispute_input(
            input_format="text", submitted_by="buyer",
            raw_input="INV-1025 Magi family pak only 9 delivered", vendor_id="VND-ABC",
        )
        sr = client.post(
            f"/api/disputes/{disp['id']}/supplier-response",
            json={"supplier_response": "Murugan promised replacement of 3 Maggi boxes by tomorrow.", "next_status": "RESOLUTION_PROPOSED"},
        )
        self.assertEqual(sr.status_code, 200)
        self.assertEqual(sr.get_json()["status"], "RESOLUTION_PROPOSED")
        self.assertIn("replacement", sr.get_json()["supplier_response"].lower())

        # Scenario 13: Supplier does not respond past follow-up deadline -> proactive unresponsive finding
        with get_session() as db:
            d_row = db.query(Dispute).filter(Dispute.id == disp["id"]).first()
            d_row.status = "AWAITING_SUPPLIER"
            d_row.supplier_response = None
            d_row.follow_up_at = datetime.now(timezone.utc) - timedelta(days=3)
        run_proactive_scan(trigger="scheduled")
        unresp = list_findings(category="unresponsive_supplier_dispute")
        self.assertTrue(any(f["dispute_id"] == disp["id"] for f in unresp))

    def test_15_idempotent_repeated_scans_create_zero_duplicates(self) -> None:
        r1 = run_proactive_scan(trigger="startup")
        count1 = len(list_findings())
        self.assertGreater(r1["created"], 0)
        r2 = run_proactive_scan(trigger="scheduled")
        count2 = len(list_findings())
        self.assertEqual(r2["created"], 0)
        self.assertEqual(count1, count2)

        # Verify API routes & vendor intelligence endpoint
        client = flask_app.test_client()
        self.assertEqual(client.get("/api/intelligence/summary").status_code, 200)
        self.assertEqual(client.get("/api/intelligence/lifecycle").status_code, 200)
        self.assertEqual(client.get("/api/sales-orders").status_code, 200)
        vi = client.get("/api/intelligence/vendors/VND-SUR")
        self.assertEqual(vi.status_code, 200)
        self.assertIn("recurring_discrepancies", vi.get_json())


if __name__ == "__main__":
    unittest.main()
