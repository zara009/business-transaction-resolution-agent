"""Local image OCR and readability scoring using RapidOCR (ONNX) + OpenCV."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from app.config import settings

_ocr_instance = None


def _find_local_font() -> Optional[str]:
    candidates: list[Path] = []
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot")
    if windir:
        fonts_dir = Path(windir) / "Fonts"
        candidates.extend([fonts_dir / "arial.ttf", fonts_dir / "calibri.ttf"])
    candidates.extend(
        [
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            Path("/System/Library/Fonts/Helvetica.ttc"),
        ]
    )
    for p in candidates:
        if p.exists():
            return str(p)
    return None


def _get_ocr():
    global _ocr_instance
    if _ocr_instance is None:
        from rapidocr import RapidOCR

        font_path = _find_local_font()
        params = {"Global.font_path": font_path, "Rec.font_path": font_path} if font_path else {}
        _ocr_instance = RapidOCR(params=params)
    return _ocr_instance


@dataclass
class OCRResult:
    text: str
    mean_ocr_confidence: float
    sharpness_score: float
    readability_score: float
    is_readable: bool
    line_count: int
    reason: str


def _compute_image_sharpness(image_path: Path) -> float:
    """Estimate sharpness via Laplacian variance, normalized to [0, 1]."""
    img = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
    if img is None:
        return 0.0
    lap_var = float(cv2.Laplacian(img, cv2.CV_64F).var())
    # Sharp scanned/printed receipts typically have variance >= 150; blurred ones < 40.
    return min(1.0, lap_var / 180.0)


def extract_text_from_image(image_path: str | Path) -> OCRResult:
    """Run RapidOCR on an image and compute an honest readability score."""
    path = Path(image_path)
    if not path.exists():
        return OCRResult(
            text="",
            mean_ocr_confidence=0.0,
            sharpness_score=0.0,
            readability_score=0.0,
            is_readable=False,
            line_count=0,
            reason=f"Image file not found: {path}",
        )

    sharpness = _compute_image_sharpness(path)
    ocr = _get_ocr()
    raw_result = ocr(str(path))

    lines: list[str] = []
    scores: list[float] = []

    # RapidOCR v3 returns a RapidOCROutput object with .txts and .scores (or tuple/list)
    txts = getattr(raw_result, "txts", None)
    confs = getattr(raw_result, "scores", None)
    if txts is not None:
        lines = [str(t).strip() for t in txts if str(t).strip()]
        scores = [float(s) for s in (confs or [])]
    elif isinstance(raw_result, (list, tuple)) and len(raw_result) > 0:
        items = raw_result[0] if isinstance(raw_result[0], list) else raw_result
        for item in items or []:
            if isinstance(item, (list, tuple)) and len(item) >= 3:
                lines.append(str(item[1]).strip())
                try:
                    scores.append(float(item[2]))
                except (TypeError, ValueError):
                    pass

    text = "\n".join(lines).strip()
    mean_conf = float(np.mean(scores)) if scores else 0.0
    alnum_chars = sum(1 for c in text if c.isalnum())

    # Combine OCR confidence, image sharpness, and meaningful text yield
    text_yield_factor = min(1.0, alnum_chars / 25.0)
    readability = round(
        0.50 * mean_conf + 0.30 * sharpness + 0.20 * text_yield_factor,
        3,
    )

    is_readable = (
        readability >= settings.ocr_min_readability_score
        and alnum_chars >= 12
        and mean_conf >= 0.50
    )

    if is_readable:
        reason = "Image text extracted clearly."
        # Enhance handwritten/printed receipt transcription via Superlinked SIE Vision OCR when configured
        try:
            from app.sie.sie_client import sie_client

            vision_text = sie_client.ocr_vision(str(path))
            if vision_text:
                text = vision_text
                reason = "Image text extracted clearly via RapidOCR + Superlinked SIE Vision."
        except Exception:
            pass
    elif alnum_chars < 12:
        reason = "Very few readable characters detected on the receipt image."
    elif sharpness < 0.25:
        reason = "Image appears heavily blurred or low-resolution."
    else:
        reason = "OCR confidence is below the safety threshold; text may be smudged or handwritten."

    return OCRResult(
        text=text,
        mean_ocr_confidence=round(mean_conf, 3),
        sharpness_score=round(sharpness, 3),
        readability_score=readability,
        is_readable=is_readable,
        line_count=len(lines),
        reason=reason,
    )
