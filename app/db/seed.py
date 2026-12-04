"""Realistic Indian SMB seed dataset for all dispute categories and demo scenarios."""

from __future__ import annotations

from app.db.database import get_session, init_db
from app.db.models import (
    DeliveryRecord,
    Invoice,
    Party,
    PaymentTransaction,
    Product,
    PurchaseOrder,
    SupplierAgreement,
)


def seed_database(force_reset: bool = False) -> dict:
    """Populate initial buyers, suppliers, catalogue, POs, invoices, deliveries, payments, and agreements."""
    init_db()
    with get_session() as db:
        if force_reset:
            for model in (
                PaymentTransaction,
                DeliveryRecord,
                Invoice,
                PurchaseOrder,
                SupplierAgreement,
                Product,
                Party,
            ):
                db.query(model).delete()
            db.flush()

        if db.query(Party).count() > 0:
            return {"status": "already_seeded", "parties": db.query(Party).count()}

        parties = [
            Party(
                id="BUY-SRI",
                name="Sri Stores",
                role="buyer",
                phone="+91-98401-11223",
                preferred_language="ta",
                city="Chennai",
                gstin="33AABCS1429B1Z1",
            ),
            Party(
                id="BUY-LAKSHMI",
                name="Lakshmi Super Mart",
                role="buyer",
                phone="+91-98402-44556",
                preferred_language="en",
                city="Madurai",
                gstin="33AADFL2211C1Z8",
            ),
            Party(
                id="SUP-ABC",
                name="ABC Distributors",
                role="supplier",
                phone="+91-94440-77889",
                preferred_language="en",
                city="Chennai",
                gstin="33AAACA9081D1Z5",
            ),
            Party(
                id="SUP-KAVERI",
                name="Kaveri FMCG Wholesale",
                role="supplier",
                phone="+91-94441-99001",
                preferred_language="ta",
                city="Coimbatore",
                gstin="33AAACK5520E1Z3",
            ),
        ]
        db.add_all(parties)

        products = [
            Product(
                sku="SKU-MAGGI-12",
                canonical_name="Maggi 12 pcs Family Pack Box",
                unit_name="box",
                unit_price_inr=120.0,
                aliases=[
                    "Maggi 12 pcs",
                    "MAGGI FAMILY PACK",
                    "Maggi carton",
                    "Maggi noodles box",
                    "Magi family pak",
                    "Maggi 2-Min Masala Box",
                    "மேகி",
                    "மேகி பாக்ஸ்",
                    "மேகி நூடுல்ஸ்",
                ],
            ),
            Product(
                sku="SKU-ATTA-5KG",
                canonical_name="Aashirvaad Whole Wheat Atta 5kg",
                unit_name="bag",
                unit_price_inr=240.0,
                aliases=[
                    "Aashirvaad Atta 5kg",
                    "AASHIRVAAD ATTA 5 KG",
                    "Ashirvad atta",
                    "Atta 5kg bag",
                    "ஆசீர்வாத் ஆட்டா",
                    "கோதுமை மாவு 5 கிலோ",
                ],
            ),
            Product(
                sku="SKU-SALT-1KG",
                canonical_name="Tata Salt 1kg Pack (Carton of 20)",
                unit_name="carton",
                unit_price_inr=480.0,
                aliases=[
                    "Tata Salt 1kg",
                    "TATA SALT CARTON",
                    "Tata uppu carton",
                    "டாடா உப்பு",
                    "உப்பு கார்டன்",
                ],
            ),
            Product(
                sku="SKU-PARLE-G",
                canonical_name="Parle-G Gold Biscuits Case (24 packs)",
                unit_name="case",
                unit_price_inr=360.0,
                aliases=[
                    "Parle G Gold",
                    "PARLE-G BISCUIT CASE",
                    "Parle G carton",
                    "பார்லே ஜி பிஸ்கட்",
                ],
            ),
        ]
        db.add_all(products)

        agreements = [
            SupplierAgreement(
                id="AGR-SRI-ABC",
                supplier_id="SUP-ABC",
                buyer_id="BUY-SRI",
                shortage_claim_window_hours=48,
                damage_photo_required=True,
                allow_replacement_or_credit_note=True,
                duplicate_payment_auto_hold=True,
                max_price_variance_pct=2.0,
                human_approval_threshold_inr=0.0,
                escalate_on_conflicting_evidence=True,
                notes="Standard 48h shortage reporting; credit note or replacement within 24h after verification.",
            ),
            SupplierAgreement(
                id="AGR-LAK-KAV",
                supplier_id="SUP-KAVERI",
                buyer_id="BUY-LAKSHMI",
                shortage_claim_window_hours=72,
                damage_photo_required=True,
                allow_replacement_or_credit_note=True,
                duplicate_payment_auto_hold=True,
                max_price_variance_pct=1.5,
                human_approval_threshold_inr=0.0,
                escalate_on_conflicting_evidence=True,
                notes="Duplicate payments held automatically pending Ops approval for refund.",
            ),
        ]
        db.add_all(agreements)

        # Scenario 1 & 5: Sri Stores <-> ABC Distributors (INV-1024)
        # Ordered 10 boxes Maggi @ ₹120 = ₹1,200; Invoiced 10; Delivered 8; Paid ₹1,200.
        pos = [
            PurchaseOrder(
                po_number="PO-501",
                buyer_id="BUY-SRI",
                supplier_id="SUP-ABC",
                product_sku="SKU-MAGGI-12",
                raw_product_name="Maggi 12 pcs",
                ordered_qty=10,
                agreed_unit_price_inr=120.0,
                total_amount_inr=1200.0,
                source_channel="whatsapp",
                raw_message="Vanakkam ABC Distributors, please send 10 boxes Maggi 12 pcs tomorrow morning. - Sri Stores",
            ),
            # Scenario 2: Misspelled / messy product in WhatsApp for Lakshmi Super Mart
            PurchaseOrder(
                po_number="PO-502",
                buyer_id="BUY-LAKSHMI",
                supplier_id="SUP-ABC",
                product_sku="SKU-MAGGI-12",
                raw_product_name="Maggi carton",
                ordered_qty=12,
                agreed_unit_price_inr=120.0,
                total_amount_inr=1440.0,
                source_channel="whatsapp",
                raw_message="Need 12 Maggi carton urgent for weekend sale - Lakshmi Super Mart",
            ),
            # Scenario 3: Duplicate payment scenario (Aashirvaad Atta 10 bags @ ₹240 = ₹2,400)
            PurchaseOrder(
                po_number="PO-503",
                buyer_id="BUY-LAKSHMI",
                supplier_id="SUP-KAVERI",
                product_sku="SKU-ATTA-5KG",
                raw_product_name="Aashirvaad Atta 5kg",
                ordered_qty=10,
                agreed_unit_price_inr=240.0,
                total_amount_inr=2400.0,
                source_channel="whatsapp",
                raw_message="Order 10 bags Aashirvaad Atta 5kg - Lakshmi Super Mart",
            ),
            # Scenario 4: Unreadable receipt scenario (Tata Salt 5 cartons @ ₹480 = ₹2,400)
            PurchaseOrder(
                po_number="PO-504",
                buyer_id="BUY-SRI",
                supplier_id="SUP-KAVERI",
                product_sku="SKU-SALT-1KG",
                raw_product_name="Tata Salt 1kg",
                ordered_qty=5,
                agreed_unit_price_inr=480.0,
                total_amount_inr=2400.0,
                source_channel="whatsapp",
                raw_message="5 cartons Tata Salt 1kg venum - Sri Stores",
            ),
        ]
        db.add_all(pos)

        invoices = [
            Invoice(
                invoice_number="INV-1024",
                po_number="PO-501",
                buyer_id="BUY-SRI",
                supplier_id="SUP-ABC",
                product_sku="SKU-MAGGI-12",
                raw_product_name="MAGGI FAMILY PACK",
                invoiced_qty=10,
                unit_price_inr=120.0,
                total_amount_inr=1200.0,
                status="issued",
            ),
            Invoice(
                invoice_number="INV-1025",
                po_number="PO-502",
                buyer_id="BUY-LAKSHMI",
                supplier_id="SUP-ABC",
                product_sku="SKU-MAGGI-12",
                raw_product_name="MAGGI FAMILY PACK",
                invoiced_qty=12,
                unit_price_inr=120.0,
                total_amount_inr=1440.0,
                status="issued",
            ),
            Invoice(
                invoice_number="INV-1026",
                po_number="PO-503",
                buyer_id="BUY-LAKSHMI",
                supplier_id="SUP-KAVERI",
                product_sku="SKU-ATTA-5KG",
                raw_product_name="AASHIRVAAD ATTA 5 KG",
                invoiced_qty=10,
                unit_price_inr=240.0,
                total_amount_inr=2400.0,
                status="issued",
            ),
            Invoice(
                invoice_number="INV-1027",
                po_number="PO-504",
                buyer_id="BUY-SRI",
                supplier_id="SUP-KAVERI",
                product_sku="SKU-SALT-1KG",
                raw_product_name="TATA SALT CARTON",
                invoiced_qty=5,
                unit_price_inr=480.0,
                total_amount_inr=2400.0,
                status="issued",
            ),
        ]
        db.add_all(invoices)

        deliveries = [
            DeliveryRecord(
                delivery_id="DEL-801",
                invoice_number="INV-1024",
                po_number="PO-501",
                product_sku="SKU-MAGGI-12",
                raw_product_name="Maggi carton",
                delivered_qty=8,
                condition="partial",
                signed_by="Karthik (Sri Stores)",
                notes="Driver noted 2 boxes pending due to van capacity.",
            ),
            DeliveryRecord(
                delivery_id="DEL-802",
                invoice_number="INV-1025",
                po_number="PO-502",
                product_sku="SKU-MAGGI-12",
                raw_product_name="Maggi carton",
                delivered_qty=9,
                condition="partial",
                signed_by="Ramesh (Lakshmi Super Mart)",
                notes="Received 9 boxes instead of 12.",
            ),
            DeliveryRecord(
                delivery_id="DEL-803",
                invoice_number="INV-1026",
                po_number="PO-503",
                product_sku="SKU-ATTA-5KG",
                raw_product_name="Aashirvaad Atta 5kg",
                delivered_qty=10,
                condition="good",
                signed_by="Ramesh (Lakshmi Super Mart)",
                notes="All 10 bags received in good condition.",
            ),
        ]
        db.add_all(deliveries)

        payments = [
            PaymentTransaction(
                payment_id="PAY-901",
                invoice_number="INV-1024",
                buyer_id="BUY-SRI",
                supplier_id="SUP-ABC",
                amount_inr=1200.0,
                method="UPI",
                utr_reference="UPI433910248811",
                status="completed",
            ),
            PaymentTransaction(
                payment_id="PAY-902",
                invoice_number="INV-1025",
                buyer_id="BUY-LAKSHMI",
                supplier_id="SUP-ABC",
                amount_inr=1440.0,
                method="UPI",
                utr_reference="UPI433910259900",
                status="completed",
            ),
            # Duplicate payment for INV-1026
            PaymentTransaction(
                payment_id="PAY-903A",
                invoice_number="INV-1026",
                buyer_id="BUY-LAKSHMI",
                supplier_id="SUP-KAVERI",
                amount_inr=2400.0,
                method="UPI",
                utr_reference="UPI433910260001",
                status="completed",
            ),
            PaymentTransaction(
                payment_id="PAY-903B",
                invoice_number="INV-1026",
                buyer_id="BUY-LAKSHMI",
                supplier_id="SUP-KAVERI",
                amount_inr=2400.0,
                method="UPI",
                utr_reference="UPI433910260002",
                status="completed",
            ),
        ]
        db.add_all(payments)

    return {"status": "seeded", "parties": 4, "products": 4, "invoices": 4}
