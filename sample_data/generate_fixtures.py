"""Synthetic multimodal fixture generator (PDF invoices, delivery slips, UPI receipt, damage photo, Tamil voice notes)."""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas


def generate_all_fixtures(output_dir: str | Path | None = None) -> dict[str, str]:
    base = Path(output_dir) if output_dir else Path(__file__).resolve().parent / "files"
    base.mkdir(parents=True, exist_ok=True)

    # 1. PDF Invoices
    inv_1024_pdf = base / "inv_1024_abc_distributors.pdf"
    _create_invoice_pdf(
        inv_1024_pdf,
        supplier="ABC DISTRIBUTORS",
        gstin="33AAACA9081D1Z5",
        city="Chennai, Tamil Nadu",
        invoice_num="INV-1024",
        po_num="PO-501",
        buyer="Sri Stores (SHOP-SRI)",
        item_desc="MAGGI FAMILY PACK (12 pcs/box)",
        qty_str="10 boxes",
        rate_str="120.00",
        total_str="1200.00",
    )

    inv_1025_pdf = base / "inv_1025_abc_distributors.pdf"
    _create_invoice_pdf(
        inv_1025_pdf,
        supplier="ABC DISTRIBUTORS",
        gstin="33AAACA9081D1Z5",
        city="Chennai, Tamil Nadu",
        invoice_num="INV-1025",
        po_num="PO-502",
        buyer="Sri Stores (SHOP-SRI)",
        item_desc="MAGGI FAMILY PACK (12 pcs/box)",
        qty_str="12 boxes",
        rate_str="120.00",
        total_str="1440.00",
    )

    inv_1026_pdf = base / "inv_1026_kaveri_fmcg.pdf"
    _create_invoice_pdf(
        inv_1026_pdf,
        supplier="KAVERI FMCG WHOLESALE",
        gstin="33AAACK5520E1Z3",
        city="Coimbatore, Tamil Nadu",
        invoice_num="INV-1026",
        po_num="PO-503",
        buyer="Sri Stores (SHOP-SRI)",
        item_desc="AASHIRVAAD ATTA 5 KG",
        qty_str="10 bags",
        rate_str="240.00",
        total_str="2400.00",
    )

    # Price discrepancy invoice (PO-505 agreed ₹180/crate = ₹1800, invoice charges ₹205/crate = ₹2050)
    inv_1028_pdf = base / "inv_1028_surya_dairy.pdf"
    _create_invoice_pdf(
        inv_1028_pdf,
        supplier="SURYA DAIRY & BEVERAGES",
        gstin="33AAACS7712F1Z9",
        city="Chennai, Tamil Nadu",
        invoice_num="INV-1028",
        po_num="PO-505",
        buyer="Sri Stores (SHOP-SRI)",
        item_desc="SURYA MILK CRATE (12L)",
        qty_str="10 crates",
        rate_str="205.00",
        total_str="2050.00",
    )

    # 2. Receipt, Damage & UPI Images
    clear_img = base / "delivery_slip_1024_clear.png"
    _create_delivery_slip_image(
        clear_img,
        supplier="ABC DISTRIBUTORS",
        inv_num="INV-1024",
        po_num="PO-501",
        item="Maggi carton",
        qty_line="Delivered Qty: 8 boxes only (2 short)",
        signed_by="Karthik (Sri Stores)",
        note="Note: 2 boxes pending in next van",
    )

    clear_1025_img = base / "delivery_slip_1025_clear.png"
    _create_delivery_slip_image(
        clear_1025_img,
        supplier="ABC DISTRIBUTORS",
        inv_num="INV-1025",
        po_num="PO-502",
        item="Maggi carton",
        qty_line="Delivered Qty: 9 boxes only (3 short)",
        signed_by="Karthik (Sri Stores)",
        note="Note: Short loaded at warehouse",
    )

    blurry_img = base / "delivery_slip_unreadable.png"
    _create_unreadable_receipt(blurry_img)

    damaged_img = base / "damaged_goods_surya_1029.png"
    _create_damaged_goods_image(damaged_img)

    upi_dup_img = base / "upi_receipt_1026_dup.png"
    _create_upi_duplicate_image(upi_dup_img)

    # 3. Tamil & Tanglish Voice Note Fixtures
    wav_shortage = base / "complaint_sri_stores_ta.wav"
    _create_voice_note_fixture(
        wav_shortage,
        "வணக்கம், ஸ்ரீ ஸ்டோர்ஸ் பேசுகிறேன். INV-1024 பில்லில் 10 மேகி பாக்ஸ் ஆர்டர் செய்தோம், ஆனால் 8 பாக்ஸ் மட்டுமே வந்தது. 2 பாக்ஸ் குறைவு.",
    )

    wav_wrong = base / "complaint_wrong_product_ta.wav"
    _create_voice_note_fixture(
        wav_wrong,
        "வணக்கம் காவேரி, INV-1030 பில்லில் பார்லே ஜி பிஸ்கட் ஆர்டர் செய்தோம், ஆனால் தவறான பொருள் டாடா உப்பு வந்துள்ளது.",
    )

    return {
        "invoice_pdf": str(inv_1024_pdf),
        "invoice_1025_pdf": str(inv_1025_pdf),
        "invoice_1026_pdf": str(inv_1026_pdf),
        "invoice_1028_pdf": str(inv_1028_pdf),
        "clear_receipt_image": str(clear_img),
        "clear_1025_receipt_image": str(clear_1025_img),
        "unreadable_receipt_image": str(blurry_img),
        "damaged_goods_image": str(damaged_img),
        "upi_duplicate_image": str(upi_dup_img),
        "tamil_voice_note": str(wav_shortage),
        "tamil_wrong_product_voice": str(wav_wrong),
    }


def _create_invoice_pdf(
    path: Path,
    supplier: str,
    gstin: str,
    city: str,
    invoice_num: str,
    po_num: str,
    buyer: str,
    item_desc: str,
    qty_str: str,
    rate_str: str,
    total_str: str,
) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, 780, f"TAX INVOICE - {supplier}")
    c.setFont("Helvetica", 11)
    c.drawString(50, 755, f"GSTIN: {gstin} | {city}")
    c.drawString(50, 730, f"Invoice Number: {invoice_num}")
    c.drawString(50, 712, f"Purchase Order: {po_num}")
    c.drawString(50, 694, f"Buyer: {buyer}")
    c.line(50, 678, 540, 678)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(50, 655, "Item Description")
    c.drawString(280, 655, "Invoiced Qty")
    c.drawString(380, 655, "Rate (INR)")
    c.drawString(470, 655, "Total (INR)")
    c.setFont("Helvetica", 11)
    c.drawString(50, 632, item_desc)
    c.drawString(295, 632, qty_str)
    c.drawString(390, 632, rate_str)
    c.drawString(475, 632, total_str)
    c.line(50, 610, 540, 610)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(350, 585, f"Grand Total: INR {total_str}")
    c.save()


def _load_font(size: int):
    for name in ("arial.ttf", "DejaVuSans.ttf", "calibri.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _create_delivery_slip_image(
    path: Path,
    supplier: str,
    inv_num: str,
    po_num: str,
    item: str,
    qty_line: str,
    signed_by: str,
    note: str,
) -> None:
    img = Image.new("RGB", (760, 420), color=(250, 249, 244))
    draw = ImageDraw.Draw(img)
    title_font = _load_font(28)
    body_font = _load_font(22)

    draw.rectangle([20, 20, 740, 400], outline=(40, 40, 40), width=3)
    draw.text((40, 38), f"DELIVERY SLIP - {supplier}", fill=(15, 25, 60), font=title_font)
    draw.line([(40, 82), (720, 82)], fill=(80, 80, 80), width=2)
    draw.text((40, 105), f"Invoice Ref: {inv_num}   |   PO: {po_num}", fill=(20, 20, 20), font=body_font)
    draw.text((40, 148), "Buyer: Sri Stores, Chennai", fill=(20, 20, 20), font=body_font)
    draw.text((40, 195), f"Item: {item}", fill=(20, 20, 20), font=body_font)
    draw.text((40, 240), qty_line, fill=(160, 20, 20), font=body_font)
    draw.text((40, 295), f"Signed: {signed_by}", fill=(20, 20, 20), font=body_font)
    draw.text((40, 340), note, fill=(60, 60, 60), font=body_font)
    img.save(path)


def _create_damaged_goods_image(path: Path) -> None:
    img = Image.new("RGB", (760, 420), color=(248, 245, 240))
    draw = ImageDraw.Draw(img)
    title_font = _load_font(26)
    body_font = _load_font(21)

    draw.rectangle([20, 20, 740, 400], outline=(160, 30, 30), width=4)
    draw.text((40, 36), "DAMAGED GOODS INSPECTION - SURYA DAIRY", fill=(140, 20, 20), font=title_font)
    draw.line([(40, 80), (720, 80)], fill=(140, 40, 40), width=2)
    draw.text((40, 105), "Invoice Ref: INV-1029   |   PO: PO-506", fill=(20, 20, 20), font=body_font)
    draw.text((40, 148), "Item: Surya Milk Crate (12L)", fill=(20, 20, 20), font=body_font)
    draw.text((40, 195), "Condition: DAMAGED - 3 crates crushed & leaking", fill=(170, 15, 15), font=body_font)
    draw.text((40, 245), "Photo tag: Shopkeeper intake photo attached", fill=(30, 30, 30), font=body_font)
    draw.text((40, 295), "Signed: Karthik (Sri Stores)", fill=(30, 30, 30), font=body_font)
    img.save(path)


def _create_upi_duplicate_image(path: Path) -> None:
    img = Image.new("RGB", (720, 420), color=(240, 247, 255))
    draw = ImageDraw.Draw(img)
    title_font = _load_font(26)
    body_font = _load_font(20)

    draw.rectangle([20, 20, 700, 400], outline=(30, 80, 160), width=3)
    draw.text((40, 36), "UPI PAYMENT LEDGER EXPORT - SRI STORES", fill=(20, 50, 120), font=title_font)
    draw.line([(40, 78), (680, 78)], fill=(60, 100, 180), width=2)
    draw.text((40, 105), "Vendor: Kaveri FMCG Wholesale | Inv: INV-1026", fill=(20, 20, 20), font=body_font)
    draw.text((40, 155), "TXN 1: Rs 2400.00 | UTR: UPI433910260001 | SUCCESS", fill=(20, 110, 40), font=body_font)
    draw.text((40, 205), "TXN 2: Rs 2400.00 | UTR: UPI433910260002 | SUCCESS", fill=(170, 25, 25), font=body_font)
    draw.text((40, 265), "Alert: Duplicate payment detected for INV-1026", fill=(170, 25, 25), font=body_font)
    img.save(path)


def _create_unreadable_receipt(path: Path) -> None:
    img = Image.new("RGB", (600, 340), color=(190, 185, 175))
    draw = ImageDraw.Draw(img)
    font = _load_font(20)
    draw.text((50, 70), "Recpt ##??", fill=(165, 160, 152), font=font)
    draw.text((55, 125), "Tta Slt ?? bgs", fill=(160, 158, 150), font=font)
    draw.line([(30, 90), (420, 190)], fill=(120, 118, 110), width=14)
    draw.line([(90, 210), (350, 80)], fill=(135, 130, 125), width=10)
    blurred = img.filter(ImageFilter.GaussianBlur(radius=9.5))
    blurred.save(path)


def _create_voice_note_fixture(path: Path, transcript_text: str) -> None:
    sample_rate = 16000
    duration_s = 1.0
    freq = 440.0
    n_samples = int(sample_rate * duration_s)
    with wave.open(str(path), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n_samples):
            val = int(4000 * math.sin(2.0 * math.pi * freq * i / sample_rate))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))

    sidecar = path.with_suffix(path.suffix + ".transcript.txt")
    sidecar.write_text(transcript_text, encoding="utf-8")


if __name__ == "__main__":
    print(generate_all_fixtures())
