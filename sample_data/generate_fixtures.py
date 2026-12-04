"""Synthetic multimodal fixture generator (PDFs, receipt images, and Tamil voice note)."""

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

    pdf_path = base / "inv_1024_abc_distributors.pdf"
    _create_invoice_pdf(pdf_path)

    clear_img = base / "delivery_slip_1024_clear.png"
    _create_clear_delivery_receipt(clear_img)

    blurry_img = base / "delivery_slip_unreadable.png"
    _create_unreadable_receipt(blurry_img)

    wav_path = base / "complaint_sri_stores_ta.wav"
    _create_voice_note_fixture(wav_path)

    return {
        "invoice_pdf": str(pdf_path),
        "clear_receipt_image": str(clear_img),
        "unreadable_receipt_image": str(blurry_img),
        "tamil_voice_note": str(wav_path),
    }


def _create_invoice_pdf(path: Path) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, 780, "TAX INVOICE - ABC DISTRIBUTORS")
    c.setFont("Helvetica", 11)
    c.drawString(50, 755, "GSTIN: 33AAACA9081D1Z5 | Chennai, Tamil Nadu")
    c.drawString(50, 730, "Invoice Number: INV-1024")
    c.drawString(50, 712, "Purchase Order: PO-501")
    c.drawString(50, 694, "Buyer: Sri Stores (BUY-SRI)")
    c.line(50, 678, 540, 678)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(50, 655, "Item Description")
    c.drawString(280, 655, "Invoiced Qty")
    c.drawString(380, 655, "Rate (INR)")
    c.drawString(470, 655, "Total (INR)")
    c.setFont("Helvetica", 11)
    c.drawString(50, 632, "MAGGI FAMILY PACK (12 pcs/box)")
    c.drawString(295, 632, "10 boxes")
    c.drawString(390, 632, "120.00")
    c.drawString(475, 632, "1200.00")
    c.line(50, 610, 540, 610)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(350, 585, "Grand Total: INR 1200.00")
    c.save()


def _load_font(size: int):
    for name in ("arial.ttf", "DejaVuSans.ttf", "calibri.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _create_clear_delivery_receipt(path: Path) -> None:
    img = Image.new("RGB", (760, 420), color=(250, 249, 244))
    draw = ImageDraw.Draw(img)
    title_font = _load_font(28)
    body_font = _load_font(22)

    draw.rectangle([20, 20, 740, 400], outline=(40, 40, 40), width=3)
    draw.text((40, 38), "DELIVERY SLIP - ABC DISTRIBUTORS", fill=(15, 25, 60), font=title_font)
    draw.line([(40, 82), (720, 82)], fill=(80, 80, 80), width=2)
    draw.text((40, 105), "Invoice Ref: INV-1024   |   PO: PO-501", fill=(20, 20, 20), font=body_font)
    draw.text((40, 148), "Buyer: Sri Stores, Chennai", fill=(20, 20, 20), font=body_font)
    draw.text((40, 195), "Item: Maggi carton", fill=(20, 20, 20), font=body_font)
    draw.text((40, 240), "Delivered Qty: 8 boxes only (2 short)", fill=(160, 20, 20), font=body_font)
    draw.text((40, 295), "Signed: Karthik (Sri Stores)", fill=(20, 20, 20), font=body_font)
    draw.text((40, 340), "Note: 2 boxes pending in next van", fill=(60, 60, 60), font=body_font)
    img.save(path)


def _create_unreadable_receipt(path: Path) -> None:
    img = Image.new("RGB", (600, 340), color=(190, 185, 175))
    draw = ImageDraw.Draw(img)
    font = _load_font(20)
    # Faint, low-contrast, smudged scribbles then heavy Gaussian blur
    draw.text((50, 70), "Recpt ##??", fill=(165, 160, 152), font=font)
    draw.text((55, 125), "Tta Slt ?? bgs", fill=(160, 158, 150), font=font)
    draw.line([(30, 90), (420, 190)], fill=(120, 118, 110), width=14)
    draw.line([(90, 210), (350, 80)], fill=(135, 130, 125), width=10)
    blurred = img.filter(ImageFilter.GaussianBlur(radius=9.5))
    blurred.save(path)


def _create_voice_note_fixture(path: Path) -> None:
    # Create a valid 1-second 16kHz mono WAV tone + sidecar Tamil transcript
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
    sidecar.write_text(
        "வணக்கம், ஸ்ரீ ஸ்டோர்ஸ் பேசுகிறேன். INV-1024 பில்லில் 10 மேகி பாக்ஸ் ஆர்டர் செய்தோம், ஆனால் 8 பாக்ஸ் மட்டுமே வந்தது. 2 பாக்ஸ் குறைவு.",
        encoding="utf-8",
    )


if __name__ == "__main__":
    print(generate_all_fixtures())
