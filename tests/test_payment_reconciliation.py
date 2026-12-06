"""Comprehensive verification suite for Payment Reconciliation (all 14 required scenarios + APIs)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pandas as pd

from app.db.database import get_session
from app.db.models import Invoice, PaymentAllocation, PaymentTransaction, PurchaseOrder
from app.db.seed import seed_database
from app.payments.normalizer import mask_sensitive_account
from app.payments.reconciler import (
    allocate_payment_explicit,
    answer_payment_question,
    confirm_allocation,
    get_reconciliation_summary,
    ingest_bank_statement,
    ingest_payment_receipt,
    record_manual_payment,
)
from app.web.server import app as flask_app

flask_app.config["LOGIN_DISABLED"] = True  # tests call the API directly, without the demo login
from sample_data.generate_fixtures import generate_all_fixtures


class TestPaymentReconciliation(unittest.TestCase):
    def setUp(self) -> None:
        seed_database(force_reset=True)
        self.fixtures = generate_all_fixtures(force=True)
        # Add clean test invoices INV-2001 (₹10,000) and INV-2002 (₹5,000) for ABC Distributors
        with get_session() as db:
            db.add_all(
                [
                    PurchaseOrder(
                        po_number="PO-601",
                        shop_id="SHOP-SRI",
                        vendor_id="VND-ABC",
                        product_sku="SKU-MAGGI-12",
                        raw_product_name="Maggi 12 pcs",
                        ordered_qty=100,
                        agreed_unit_price_inr=100.0,
                        total_amount_inr=10000.0,
                    ),
                    Invoice(
                        invoice_number="INV-2001",
                        po_number="PO-601",
                        shop_id="SHOP-SRI",
                        vendor_id="VND-ABC",
                        product_sku="SKU-MAGGI-12",
                        raw_product_name="MAGGI FAMILY PACK",
                        invoiced_qty=100,
                        unit_price_inr=100.0,
                        total_amount_inr=10000.0,
                        status="issued",
                        grn_status="received",
                    ),
                    Invoice(
                        invoice_number="INV-2002",
                        po_number="PO-601",
                        shop_id="SHOP-SRI",
                        vendor_id="VND-ABC",
                        product_sku="SKU-MAGGI-12",
                        raw_product_name="MAGGI FAMILY PACK",
                        invoiced_qty=50,
                        unit_price_inr=100.0,
                        total_amount_inr=5000.0,
                        status="issued",
                        grn_status="received",
                    ),
                ]
            )

    def _inv_status(self, inv_num: str) -> dict:
        s = get_reconciliation_summary()
        return next(r for r in s["invoices"] if r["invoice_number"] == inv_num)

    def test_01_one_invoice_one_payment_paid(self) -> None:
        inv = self._inv_status("INV-1024")
        self.assertEqual(inv["payment_status"], "PAID")
        self.assertEqual(inv["outstanding_inr"], 0.0)
        # Three-way GRN status remains partial independently of payment status!
        self.assertEqual(inv["grn_status"], "partial")

    def test_02_and_04_one_invoice_multiple_partial_payments_and_qa(self) -> None:
        record_manual_payment(
            vendor_id="VND-ABC",
            amount_inr=6000.0,
            payment_date="2026-12-05",
            method="UPI",
            utr_reference="UPI6000A",
            invoice_number="INV-2001",
        )
        record_manual_payment(
            vendor_id="VND-ABC",
            amount_inr=2000.0,
            payment_date="2026-12-06",
            method="NEFT",
            utr_reference="NEFT2000B",
            invoice_number="INV-2001",
        )
        inv = self._inv_status("INV-2001")
        self.assertEqual(inv["invoice_amount_inr"], 10000.0)
        self.assertEqual(inv["successful_paid_inr"], 8000.0)
        self.assertEqual(inv["outstanding_inr"], 2000.0)
        self.assertEqual(inv["payment_status"], "PARTIALLY_PAID")

        qa = answer_payment_question("Have I paid ABC Distributors for invoice INV-2001?")
        self.assertIn("partially paid", qa["answer"].lower())
        self.assertIn("8,000.00", qa["answer"])
        self.assertIn("2,000.00", qa["answer"])

    def test_03_one_payment_against_multiple_invoices_and_prevent_over_allocation(self) -> None:
        p = record_manual_payment(
            vendor_id="VND-ABC",
            amount_inr=15000.0,
            method="NEFT",
            utr_reference="NEFT15000SPLIT",
        )
        # Split 10,000 to INV-2001 and 5,000 to INV-2002
        allocate_payment_explicit(
            p["payment_id"],
            [
                {"invoice_number": "INV-2001", "amount_inr": 10000.0},
                {"invoice_number": "INV-2002", "amount_inr": 5000.0},
            ],
            replace_existing=True,
        )
        self.assertEqual(self._inv_status("INV-2001")["payment_status"], "PAID")
        self.assertEqual(self._inv_status("INV-2002")["payment_status"], "PAID")

        # Over-allocation must be blocked
        with self.assertRaises(ValueError):
            allocate_payment_explicit(
                p["payment_id"],
                [{"invoice_number": "INV-1027", "amount_inr": 100.0}],
                replace_existing=False,
            )

    def test_05_overpayment(self) -> None:
        record_manual_payment(
            vendor_id="VND-ABC",
            amount_inr=6200.0,
            method="UPI",
            utr_reference="UPI6200OVER",
            invoice_number="INV-2002",
        )
        inv = self._inv_status("INV-2002")
        self.assertEqual(inv["payment_status"], "OVERPAID")
        self.assertEqual(inv["outstanding_inr"], -1200.0)
        s = get_reconciliation_summary()
        self.assertTrue(any(d["type"] == "overpayment" and d["invoice_number"] == "INV-2002" for d in s["discrepancies"]))

    def test_06_duplicate_payment_and_duplicate_utr(self) -> None:
        # Seeded PAY-903B is already flagged duplicate on INV-1026
        s = get_reconciliation_summary()
        self.assertTrue(any(d["payment_id"] == "PAY-903B" for d in s["duplicate_alerts"]))
        # Repeating an existing UTR creates a duplicate payment alert and is not counted twice
        dup = record_manual_payment(
            vendor_id="VND-ABC",
            amount_inr=1200.0,
            method="UPI",
            utr_reference="UPI433910248811",  # Same UTR as PAY-901
            invoice_number="INV-1024",
        )
        self.assertTrue(dup["is_duplicate"])
        self.assertEqual(self._inv_status("INV-1024")["successful_paid_inr"], 1200.0)

    def test_07_and_08_failed_and_reversed_payments_not_counted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "stmt_fail_rev.csv"
            csv_path.write_text(
                "Date,Description,Debit,Credit,UTR,Counterparty,Balance,Status\n"
                "05-12-2026,UPI/ABC Distributors/INV-2001,10000.00,0,UPIFAIL999,ABC Distributors,50000,Failed\n"
                "06-12-2026,NEFT/ABC Distributors/INV-2002,5000.00,0,NEFTREV888,ABC Distributors,50000,Reversed\n",
                encoding="utf-8",
            )
            res = ingest_bank_statement(str(csv_path))
            self.assertEqual(res["imported_count"], 2)

        self.assertEqual(self._inv_status("INV-2001")["successful_paid_inr"], 0.0)
        self.assertEqual(self._inv_status("INV-2001")["payment_status"], "UNPAID")
        self.assertEqual(self._inv_status("INV-2002")["successful_paid_inr"], 0.0)
        self.assertEqual(self._inv_status("INV-2002")["payment_status"], "UNPAID")

    def test_09_and_13_unmatched_bank_txn_and_duplicate_statement_upload(self) -> None:
        res1 = ingest_bank_statement(self.fixtures["bank_statement_csv"])
        self.assertEqual(res1["status"], "imported")
        self.assertEqual(res1["imported_count"], 4)

        s = get_reconciliation_summary()
        # Unknown Logistics 750 should be unmatched
        self.assertTrue(any(u["utr_reference"] == "UPI9900112233" for u in s["unmatched_payments"]))
        # INV-1028 (2050 total) had 1800 seeded + 250 from CSV -> now PAID!
        self.assertEqual(self._inv_status("INV-1028")["payment_status"], "PAID")

        # Duplicate upload of same CSV must be blocked
        res2 = ingest_bank_statement(self.fixtures["bank_statement_csv"])
        self.assertEqual(res2["status"], "duplicate_statement")
        self.assertEqual(res2["imported_count"], 0)

        # Also test Excel (.xlsx) bank statement ingestion
        with tempfile.TemporaryDirectory() as tmp:
            xlsx_path = Path(tmp) / "stmt.xlsx"
            pd.DataFrame(
                [
                    {
                        "Date": "06-12-2026",
                        "Description": "UPI/ABC Distrbutors/INV-2002",
                        "Debit": 5000.0,
                        "Credit": 0.0,
                        "UTR": "UPIXLSX5000",
                        "Counterparty": "ABC Distrbutors",  # Test 10: supplier name variation
                        "Status": "Successful",
                    }
                ]
            ).to_excel(xlsx_path, index=False)
            res_x = ingest_bank_statement(str(xlsx_path))
            self.assertEqual(res_x["imported_count"], 1)
            self.assertEqual(self._inv_status("INV-2002")["payment_status"], "PAID")

    def test_10_and_11_supplier_variation_and_missing_invoice_reference(self) -> None:
        # Missing invoice ref, misspelled vendor "ABC Distrbutors", exact amount matching INV-2002 (5000)
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "missing_ref.csv"
            csv_path.write_text(
                "Date,Description,Debit,Credit,UTR,Counterparty,Status\n"
                "06-12-2026,NEFT transfer to ABC Distrbutors,5000.00,0,NEFTNOINV5000,ABC Distrbutors,Successful\n",
                encoding="utf-8",
            )
            res = ingest_bank_statement(str(csv_path))
            self.assertEqual(res["imported_count"], 1)
        # Should match INV-2002 automatically because 5000 matches INV-2002 uniquely & vendor matched
        self.assertEqual(self._inv_status("INV-2002")["payment_status"], "PAID")

    def test_12_incorrect_beneficiary_held_uncertain(self) -> None:
        # Payee is Kaveri FMCG Wholesale, but invoice reference says INV-2001 (which belongs to ABC Distributors!)
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "wrong_ben.csv"
            csv_path.write_text(
                "Date,Description,Debit,Credit,UTR,Counterparty,Status\n"
                "06-12-2026,UPI/Kaveri FMCG Wholesale/INV-2001,10000.00,0,UPIWRONGBEN1,Kaveri FMCG Wholesale,Successful\n",
                encoding="utf-8",
            )
            ingest_bank_statement(str(csv_path))

        inv = self._inv_status("INV-2001")
        # Must NOT auto-confirm wrong beneficiary as PAID
        self.assertEqual(inv["payment_status"], "UNPAID")
        s = get_reconciliation_summary()
        self.assertTrue(any(d["type"] == "wrong_beneficiary" for d in s["discrepancies"]))

    def test_14_manual_correction_and_conversational_claim_and_receipt_ocr(self) -> None:
        # Unverified conversational claim must NEVER count as confirmed payment
        qa = answer_payment_question("I paid ₹8,000 to ABC Distributors yesterday.")
        self.assertEqual(qa["intent"], "payment_claim_recorded_unverified")
        self.assertFalse(qa["payment"]["evidence_verified"])
        self.assertEqual(self._inv_status("INV-2001")["successful_paid_inr"], 0.0)

        # Receipt image ingestion (1000260322.png -> INV-1027 ₹1,200 + masked A/C)
        rcpt = ingest_payment_receipt(self.fixtures["upi_single_receipt_image"])
        self.assertEqual(rcpt["status"], "ingested")
        self.assertEqual(rcpt["payment"]["beneficiary_account_masked"], "********9012")
        self.assertEqual(self._inv_status("INV-1027")["successful_paid_inr"], 1200.0)
        self.assertEqual(self._inv_status("INV-1027")["payment_status"], "PARTIALLY_PAID")

        # Manual correction: reassign an allocation from INV-1027 to INV-2002
        alloc_id = rcpt["payment"]["allocations"][0]["id"]
        confirm_allocation(alloc_id, decision="reassign", new_invoice_number="INV-2002", new_amount_inr=1200.0)
        self.assertEqual(self._inv_status("INV-1027")["successful_paid_inr"], 0.0)
        self.assertEqual(self._inv_status("INV-2002")["successful_paid_inr"], 1200.0)

        # Verify sensitive account masking helper
        self.assertEqual(mask_sensitive_account("123456789012"), "********9012")

        # Verify Flask Payment APIs & UI
        client = flask_app.test_client()
        self.assertEqual(client.get("/api/payments/summary").status_code, 200)
        self.assertEqual(client.get("/api/payments/transactions").status_code, 200)
        self.assertEqual(client.get("/api/payments/invoices").status_code, 200)
        ask_r = client.post("/api/payments/ask", json={"question": "Have I paid ABC Distributors for invoice INV-1024?"})
        self.assertEqual(ask_r.status_code, 200)
        self.assertIn("INV-1024", ask_r.get_json()["answer"])


if __name__ == "__main__":
    unittest.main()
