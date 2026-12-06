"""Bank statement ingestion (CSV and Excel initially, structured for future PDF statements)."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import pandas as pd

from app.payments.normalizer import (
    compute_file_hash,
    mask_description_accounts,
    normalize_amount,
    normalize_datetime,
    normalize_method,
    normalize_status,
)


@dataclass
class StatementRow:
    transaction_date: str
    description: str
    debit_amount: float
    credit_amount: float
    utr_reference: str
    counterparty_name: Optional[str]
    running_balance: Optional[float]
    method: str
    status: str
    invoice_hints: list[str]


def _pick_col(columns: list[str], candidates: tuple[str, ...]) -> Optional[str]:
    low_map = {c.strip().lower(): c for c in columns}
    for cand in candidates:
        for low, orig in low_map.items():
            if cand in low:
                return orig
    return None


def _extract_utr_from_desc(desc: str) -> str:
    m = re.search(r"\b((?:UPI|NEFT|IMPS|RTGS|UTR|TXN)[A-Z0-9/-]{4,24})\b", desc or "", re.I)
    if m:
        return m.group(1).upper().replace("/", "")
    m_num = re.search(r"\b(\d{10,16})\b", desc or "")
    return f"TXN{m_num.group(1)}" if m_num else ""


def _extract_counterparty(desc: str) -> Optional[str]:
    if not desc:
        return None
    # Common Indian bank narration patterns: "UPI/12345/ABC Distributors/INV-1024" or "NEFT-ABC Distributors-INV1024"
    parts = [p.strip() for p in re.split(r"[|/\-]", desc) if p.strip()]
    for part in parts:
        low = part.lower()
        if any(tok in low for tok in ("upi", "neft", "imps", "rtgs", "inv", "po-", "utr", "paid", "failed", "reversed")):
            continue
        if re.fullmatch(r"[\d*]+", part):
            continue
        if len(part) >= 3:
            return part
    return None


def _normalize_dataframe(df: pd.DataFrame) -> list[StatementRow]:
    cols = [str(c) for c in df.columns]
    date_col = _pick_col(cols, ("date", "txn date", "value date"))
    desc_col = _pick_col(cols, ("description", "narration", "particulars", "remarks"))
    debit_col = _pick_col(cols, ("debit", "withdrawal", "dr"))
    credit_col = _pick_col(cols, ("credit", "deposit", "cr"))
    amt_col = _pick_col(cols, ("amount",))
    utr_col = _pick_col(cols, ("utr", "reference", "ref", "txn id", "chq"))
    party_col = _pick_col(cols, ("counterparty", "party", "payee", "beneficiary", "vendor"))
    bal_col = _pick_col(cols, ("balance", "bal"))
    status_col = _pick_col(cols, ("status", "state"))

    rows: list[StatementRow] = []
    for _, row in df.iterrows():
        raw_desc = str(row.get(desc_col, "") or "").strip() if desc_col else ""
        if raw_desc.lower() == "nan":
            raw_desc = ""
        masked_desc = mask_description_accounts(raw_desc)

        debit = normalize_amount(row.get(debit_col)) if debit_col else None
        credit = normalize_amount(row.get(credit_col)) if credit_col else None
        if debit is None and credit is None and amt_col:
            amt = normalize_amount(row.get(amt_col))
            debit = abs(amt) if amt is not None else 0.0
            credit = 0.0
        debit = debit or 0.0
        credit = credit or 0.0
        if debit == 0.0 and credit == 0.0:
            continue

        raw_utr = str(row.get(utr_col, "") or "").strip() if utr_col else ""
        if raw_utr.lower() == "nan":
            raw_utr = ""
        utr = raw_utr.upper() if raw_utr else _extract_utr_from_desc(raw_desc)

        raw_party = str(row.get(party_col, "") or "").strip() if party_col else ""
        if raw_party.lower() == "nan":
            raw_party = ""
        counterparty = raw_party or _extract_counterparty(raw_desc)

        raw_date = str(row.get(date_col, "") or "").strip() if date_col else ""
        dt_iso = normalize_datetime(None if raw_date.lower() == "nan" else raw_date).isoformat()

        bal = normalize_amount(row.get(bal_col)) if bal_col else None

        raw_status = str(row.get(status_col, "") or "").strip() if status_col else ""
        if raw_status.lower() == "nan":
            raw_status = ""
        status_src = raw_status or raw_desc
        # Bank statement debits without failed/reversed/pending keywords are successful settled outflows
        if any(w in status_src.lower() for w in ("fail", "declin", "revers", "bounc", "pend", "hold", "refund")):
            status = normalize_status(status_src)
        else:
            status = "successful"

        inv_hints = sorted(
            set(m.upper().replace("_", "-") for m in re.findall(r"\b(INV[-_]?\d+)\b", raw_desc, re.I))
        )
        rows.append(
            StatementRow(
                transaction_date=dt_iso,
                description=masked_desc,
                debit_amount=debit,
                credit_amount=credit,
                utr_reference=utr,
                counterparty_name=counterparty,
                running_balance=bal,
                method=normalize_method(raw_desc),
                status=status,
                invoice_hints=inv_hints,
            )
        )
    return rows


def parse_bank_statement(file_path: str | Path) -> dict:
    """Parse CSV or Excel bank statement into normalized rows; designed cleanly for future PDF support."""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Bank statement not found: {path}")

    ext = path.suffix.lower()
    file_hash = compute_file_hash(path)

    if ext == ".csv":
        df = pd.read_csv(path)
        source_format = "csv"
    elif ext in (".xlsx", ".xls"):
        df = pd.read_excel(path)
        source_format = "xlsx"
    elif ext == ".pdf":
        raise NotImplementedError("PDF bank statement parsing hook reserved for future extension; use CSV or XLSX.")
    else:
        raise ValueError(f"Unsupported bank statement format: {ext}. Please upload CSV or XLSX.")

    rows = _normalize_dataframe(df)
    return {
        "file_hash": file_hash,
        "source_format": source_format,
        "row_count": len(rows),
        "rows": [
            {
                "transaction_date": r.transaction_date,
                "description": r.description,
                "debit_amount": r.debit_amount,
                "credit_amount": r.credit_amount,
                "utr_reference": r.utr_reference,
                "counterparty_name": r.counterparty_name,
                "running_balance": r.running_balance,
                "method": r.method,
                "status": r.status,
                "invoice_hints": r.invoice_hints,
            }
            for r in rows
        ],
    }
