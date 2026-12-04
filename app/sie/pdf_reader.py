"""PDF invoice/PO text extractor with automatic RapidOCR fallback for scanned PDFs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import fitz  # PyMuPDF

from app.sie.ocr import extract_text_from_image


@dataclass
class PDFExtractResult:
    text: str
    page_count: int
    used_ocr_fallback: bool
    readability_score: float


def extract_text_from_pdf(pdf_path: str | Path) -> PDFExtractResult:
    """Extract text from PDF pages using PyMuPDF, falling back to RapidOCR if scanned."""
    path = Path(pdf_path)
    if not path.exists():
        return PDFExtractResult(text="", page_count=0, used_ocr_fallback=False, readability_score=0.0)

    doc = fitz.open(str(path))
    pages_text: list[str] = []
    used_ocr = False
    ocr_scores: list[float] = []

    try:
        for idx, page in enumerate(doc):
            txt = (page.get_text("text") or "").strip()
            if len(txt) >= 20:
                pages_text.append(txt)
            else:
                # Scanned page -> render at 200 DPI and run RapidOCR
                used_ocr = True
                pix = page.get_pixmap(dpi=200)
                tmp_png = path.with_suffix(f".page{idx}.tmp.png")
                try:
                    pix.save(str(tmp_png))
                    ocr_res = extract_text_from_image(tmp_png)
                    if ocr_res.text:
                        pages_text.append(ocr_res.text)
                    ocr_scores.append(ocr_res.readability_score)
                finally:
                    if tmp_png.exists():
                        tmp_png.unlink()
    finally:
        page_count = len(doc)
        doc.close()

    combined = "\n\n".join(pages_text).strip()
    if used_ocr and ocr_scores:
        readability = round(sum(ocr_scores) / len(ocr_scores), 3)
    elif combined:
        readability = 0.98
    else:
        readability = 0.0

    return PDFExtractResult(
        text=combined,
        page_count=page_count,
        used_ocr_fallback=used_ocr,
        readability_score=readability,
    )
