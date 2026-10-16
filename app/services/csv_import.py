"""CSV / bank-statement import (doc section 2: fallback source that works for any company).

Parsing is tolerant of common header names, Indian date formats (day first), and amounts such as
"₹1,25,000.50" or "(500)". Rows that cannot be parsed are returned as errors, never silently dropped.
"""
from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass, field

import pandas as pd

INVOICE_ALIASES = {
    "invoice_id": ["invoice_id", "invoice id", "id"],
    "number": ["invoice_number", "invoice number", "invoice no", "invoice no.", "number", "inv no"],
    "customer": ["customer", "customer_name", "customer name", "client", "party", "party name", "buyer"],
    "issue_date": ["issue_date", "invoice_date", "invoice date", "date", "issued"],
    "due_date": ["due_date", "due date", "due", "payment due"],
    "amount": ["amount", "total", "invoice_amount", "invoice amount", "gross"],
    "balance": ["balance", "outstanding", "balance_due", "balance due", "pending", "amount due"],
    "status": ["status", "invoice_status"],
    "paid_date": ["paid_date", "paid date", "payment_date", "payment date", "date paid", "last_payment_date"],
}
BANK_ALIASES = {
    "date": ["date", "txn_date", "txn date", "transaction date", "value date", "posting date"],
    "description": ["description", "narration", "particulars", "details", "remarks"],
    "debit": ["debit", "withdrawal", "withdrawals", "dr", "debit amount"],
    "credit": ["credit", "deposit", "deposits", "cr", "credit amount"],
    "amount": ["amount", "txn amount"],
    "direction": ["direction", "type", "dr/cr", "cr/dr"],
}


@dataclass
class ImportResult:
    rows: pd.DataFrame
    errors: list[dict] = field(default_factory=list)  # {"row": n, "error": "..."}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s).strip().lower())


def _map_columns(df: pd.DataFrame, aliases: dict[str, list[str]]) -> dict[str, str]:
    lookup = {_norm(c): c for c in df.columns}
    mapping = {}
    for canonical, names in aliases.items():
        for n in names:
            if n in lookup:
                mapping[canonical] = lookup[n]
                break
    return mapping


def parse_amount(value) -> float | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    s = str(value).strip()
    if s == "" or s.lower() in {"nan", "none", "-"}:
        return None
    neg = s.startswith("(") and s.endswith(")") or s.startswith("-")
    s = re.sub(r"(?i)\b(?:rs|inr)\b\.?", "", s)  # "Rs." / "INR" prefixes, so their dot is not read as a decimal point
    s = re.sub(r"[^\d.]", "", s)  # strips ₹, commas (incl. lakh grouping), spaces
    if s in {"", "."}:
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return -v if neg else v


def parse_date(value) -> pd.Timestamp | None:
    if value is None or (isinstance(value, float) and pd.isna(value)) or str(value).strip() == "":
        return None
    s = str(value).strip()
    # ISO first (unambiguous), then day-first for Indian formats.
    for dayfirst in ((False,) if re.match(r"^\d{4}-\d{2}-\d{2}", s) else (True,)):
        try:
            ts = pd.to_datetime(s, dayfirst=dayfirst, errors="raise")
            return pd.Timestamp(ts).normalize()
        except (ValueError, TypeError):
            continue
    return None


def _read(content: bytes | str) -> pd.DataFrame:
    text = content.decode("utf-8-sig", errors="replace") if isinstance(content, bytes) else content
    return pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)


def import_invoices(content: bytes | str, *, as_of: pd.Timestamp | None = None) -> ImportResult:
    df = _read(content)
    m = _map_columns(df, INVOICE_ALIASES)
    missing = [c for c in ("customer", "due_date", "amount") if c not in m]
    if missing:
        raise ValueError(
            f"Missing required column(s): {', '.join(missing)}. Found: {', '.join(map(str, df.columns))}"
        )
    rows, errors = [], []
    for i, r in df.iterrows():
        line = int(i) + 2  # header is line 1
        customer = str(r[m["customer"]]).strip()
        due = parse_date(r[m["due_date"]])
        amount = parse_amount(r[m["amount"]])
        if not customer:
            errors.append({"row": line, "error": "customer is empty"}); continue
        if due is None:
            errors.append({"row": line, "error": f"unreadable due date '{r[m['due_date']]}'"}); continue
        if amount is None or amount <= 0:
            errors.append({"row": line, "error": f"unreadable or non-positive amount '{r[m['amount']]}'"}); continue
        paid = parse_date(r[m["paid_date"]]) if "paid_date" in m else None
        status_raw = _norm(r[m["status"]]) if "status" in m else ""
        if "balance" in m and parse_amount(r[m["balance"]]) is not None:
            balance = max(parse_amount(r[m["balance"]]), 0.0)
        elif paid is not None or status_raw in {"paid", "closed", "settled"}:
            balance = 0.0
        else:
            balance = amount
        if status_raw in {"void", "cancelled", "canceled", "draft"}:
            status = "void"; balance = 0.0
        elif balance <= 0:
            status = "paid"
        else:
            status = "open"
        number = str(r[m["number"]]).strip() if "number" in m else ""
        ext = str(r[m["invoice_id"]]).strip() if "invoice_id" in m and str(r[m["invoice_id"]]).strip() else (
            number or hashlib.sha1(f"{customer}|{due.date()}|{amount}".encode()).hexdigest()[:16]
        )
        rows.append({
            "invoice_id": ext, "number": number or ext, "customer": customer,
            "customer_id": hashlib.sha1(customer.lower().encode()).hexdigest()[:16],
            "issue_date": parse_date(r[m["issue_date"]]) if "issue_date" in m else None,
            "due_date": due, "amount": amount, "balance": balance, "status": status, "paid_date": paid,
        })
    out = pd.DataFrame(rows, columns=[
        "invoice_id", "number", "customer", "customer_id", "issue_date", "due_date", "amount", "balance", "status", "paid_date",
    ])
    # A paid invoice without a payment date has no usable days-to-pay; flag it rather than guess.
    for idx, r in out[(out["status"] == "paid") & out["paid_date"].isna()].iterrows():
        errors.append({"row": None, "error": f"invoice {r['invoice_id']} is paid but has no paid date; excluded from payment-history statistics", "level": "warning"})
    return ImportResult(out, errors)


def import_bank_statement(content: bytes | str) -> ImportResult:
    df = _read(content)
    m = _map_columns(df, BANK_ALIASES)
    if "date" not in m:
        raise ValueError(f"Missing required column: date. Found: {', '.join(map(str, df.columns))}")
    if not (("debit" in m or "credit" in m) or ("amount" in m)):
        raise ValueError("Need either debit/credit columns or an amount column.")
    rows, errors = [], []
    for i, r in df.iterrows():
        line = int(i) + 2
        d = parse_date(r[m["date"]])
        if d is None:
            errors.append({"row": line, "error": f"unreadable date '{r[m['date']]}'"}); continue
        debit = parse_amount(r[m["debit"]]) if "debit" in m else None
        credit = parse_amount(r[m["credit"]]) if "credit" in m else None
        if debit or credit:
            if debit and credit:
                errors.append({"row": line, "error": "both debit and credit are set"}); continue
            amount, direction = (credit, "in") if credit else (debit, "out")
        elif "amount" in m:
            a = parse_amount(r[m["amount"]])
            if a is None or a == 0:
                errors.append({"row": line, "error": "no amount"}); continue
            dir_raw = _norm(r[m["direction"]]) if "direction" in m else ""
            if dir_raw in {"cr", "credit", "in"}: direction = "in"
            elif dir_raw in {"dr", "debit", "out"}: direction = "out"
            else: direction = "in" if a > 0 else "out"
            amount = abs(a)
        else:
            errors.append({"row": line, "error": "no amount"}); continue
        desc = str(r[m["description"]]).strip() if "description" in m else ""
        key = hashlib.sha1(f"{d.date()}|{amount}|{direction}|{desc}|{line}".encode()).hexdigest()[:20]
        rows.append({"external_id": key, "date": d, "amount": abs(float(amount)), "direction": direction, "description": desc})
    return ImportResult(pd.DataFrame(rows, columns=["external_id", "date", "amount", "direction", "description"]), errors)


def invoice_frames(imported: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split imported invoices into (open invoices, paid history) in the shapes the forecast engine expects."""
    open_inv = imported[imported["status"] == "open"][["invoice_id", "customer_id", "due_date", "balance"]].copy()
    hist = imported[(imported["status"] == "paid") & imported["paid_date"].notna()][["customer_id", "due_date", "paid_date"]].copy()
    return open_inv.reset_index(drop=True), hist.reset_index(drop=True)
