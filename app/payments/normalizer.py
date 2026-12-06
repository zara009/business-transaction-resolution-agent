"""Deterministic normalization, sensitive account masking, and hashing for payment records."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from dateutil import parser as date_parser

SUCCESS_STATUSES = {"successful", "completed"}
NON_SUCCESS_STATUSES = {"failed", "pending", "reversed", "duplicate", "on_hold", "refunded"}

METHOD_ALIASES = {
    "upi": "UPI",
    "gpay": "UPI",
    "google pay": "UPI",
    "phonepe": "UPI",
    "paytm": "UPI",
    "bhim": "UPI",
    "neft": "NEFT",
    "imps": "IMPS",
    "rtgs": "RTGS",
    "bank transfer": "BANK_TRANSFER",
    "netbanking": "BANK_TRANSFER",
    "bank": "BANK_TRANSFER",
    "cash": "CASH",
    "cheque": "CHEQUE",
}


def mask_sensitive_account(raw: Optional[str]) -> Optional[str]:
    """Mask bank account numbers or card digits, keeping only the last 4 characters."""
    if not raw or not str(raw).strip():
        return None
    s = str(raw).strip()
    if "@" in s:
        # Mask UPI VPA local-part middle chars while preserving domain
        user, domain = s.split("@", 1)
        if len(user) <= 3:
            return f"***@{domain}"
        return f"{user[:2]}***{user[-2:]}@{domain}"
    digits = re.sub(r"\D", "", s)
    if len(digits) >= 6:
        return "*" * max(4, len(digits) - 4) + digits[-4:]
    return s


def mask_description_accounts(text: str) -> str:
    """Mask any 9-18 digit bank account numbers embedded in statement descriptions."""
    if not text:
        return ""
    return re.sub(r"\b(\d{5,14})(\d{4})\b", lambda m: "*" * len(m.group(1)) + m.group(2), text)


def normalize_amount(val) -> Optional[float]:
    """Parse INR/currency strings cleanly into a rounded float."""
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        try:
            f = float(val)
            return None if f != f else round(f, 2)  # NaN guard
        except (TypeError, ValueError):
            return None
    cleaned = re.sub(r"[₹,\s]|rs\.?|inr", "", str(val), flags=re.IGNORECASE).strip()
    if not cleaned:
        return None
    try:
        return round(float(cleaned), 2)
    except ValueError:
        return None


def normalize_method(raw: Optional[str]) -> str:
    if not raw:
        return "UPI"
    low = raw.strip().lower()
    for k, canonical in METHOD_ALIASES.items():
        if k in low:
            return canonical
    return raw.strip().upper()[:24]


def normalize_status(raw: Optional[str]) -> str:
    if not raw:
        return "pending"
    low = raw.strip().lower()
    if any(w in low for w in ("fail", "declin", "error", "reject", "unsuccessful")):
        return "failed"
    if any(w in low for w in ("revers", "bounc", "return", "chargeback")):
        return "reversed"
    if any(w in low for w in ("refund",)):
        return "refunded"
    if any(w in low for w in ("pend", "process", "initiat", "await", "hold")):
        return "pending"
    if any(w in low for w in ("succ", "complet", "paid", "credit", "settled", "done")):
        return "successful"
    return "pending"


def normalize_datetime(raw: Optional[str], reference_dt: Optional[datetime] = None) -> datetime:
    """Parse common Indian date/time formats or relative words ('today', 'yesterday')."""
    now = reference_dt or datetime.now(timezone.utc)
    if not raw or not str(raw).strip():
        return now
    txt = str(raw).strip().lower()
    if txt == "today":
        return now
    if txt == "yesterday":
        return now - timedelta(days=1)
    if re.match(r"^\d{4}-\d{2}-\d{2}", str(raw).strip()):
        try:
            dt = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    try:
        dt = date_parser.parse(str(raw), dayfirst=True, fuzzy=True, default=now.replace(tzinfo=None))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return now


def compute_file_hash(file_path: str | Path) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_txn_dedupe_hash(
    utr_reference: Optional[str],
    amount_inr: float,
    date_iso: str,
    vendor_id: Optional[str] = None,
) -> str:
    key = "|".join(
        [
            (utr_reference or "").strip().upper(),
            f"{round(float(amount_inr), 2):.2f}",
            date_iso[:10],
            (vendor_id or "").strip().upper(),
        ]
    )
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
