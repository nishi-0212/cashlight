"""Glue between normalised data frames, the database and the forecast engine (idempotent upserts)."""
from __future__ import annotations

import datetime as dt

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import ForecastConfig
from app.models.db import BankTxn, Customer, ForecastPoint, ForecastRun, Invoice, Liability, Organisation
from app.services.forecast import build_events, run_forecast


def _d(v):
    return None if v is None or pd.isna(v) else pd.Timestamp(v).date()


def upsert_invoices(s: Session, org_id: str, source: str, df: pd.DataFrame) -> dict:
    """Insert or update by (org, source, external id). Re-importing the same file creates no duplicates."""
    created = updated = 0
    cust_cache: dict[str, Customer] = {}
    for _, r in df.iterrows():
        ext_c = str(r["customer_id"])
        c = cust_cache.get(ext_c) or s.scalar(select(Customer).where(Customer.org_id == org_id, Customer.source == source, Customer.external_id == ext_c))
        if c is None:
            c = Customer(org_id=org_id, source=source, external_id=ext_c, name=str(r["customer"]) or ext_c)
            s.add(c)
            s.flush()
        cust_cache[ext_c] = c
        inv = s.scalar(select(Invoice).where(Invoice.org_id == org_id, Invoice.source == source, Invoice.external_id == str(r["invoice_id"])))
        vals = dict(customer_id=c.id, number=str(r["number"]), issue_date=_d(r["issue_date"]), due_date=_d(r["due_date"]),
                    amount=float(r["amount"]), balance=float(r["balance"]), status=str(r["status"]), paid_date=_d(r["paid_date"]))
        if inv is None:
            s.add(Invoice(org_id=org_id, source=source, external_id=str(r["invoice_id"]), **vals))
            created += 1
        else:
            for k, v in vals.items():
                setattr(inv, k, v)
            updated += 1
    return {"created": created, "updated": updated}


def upsert_bank(s: Session, org_id: str, source: str, df: pd.DataFrame) -> dict:
    created = skipped = 0
    for _, r in df.iterrows():
        if s.scalar(select(BankTxn.id).where(BankTxn.org_id == org_id, BankTxn.source == source, BankTxn.external_id == r["external_id"])):
            skipped += 1
            continue
        s.add(BankTxn(org_id=org_id, source=source, external_id=r["external_id"], date=_d(r["date"]), amount=float(r["amount"]),
                      direction=r["direction"], description=r["description"]))
        created += 1
    return {"created": created, "skipped": skipped}


def load_inputs(s: Session, org_id: str):
    invs = s.scalars(select(Invoice).where(Invoice.org_id == org_id)).all()
    open_df = pd.DataFrame([{"invoice_id": i.id, "customer_id": i.customer_id, "due_date": pd.Timestamp(i.due_date), "balance": i.balance}
                            for i in invs if i.status == "open" and i.balance > 0])
    hist_df = pd.DataFrame([{"customer_id": i.customer_id, "due_date": pd.Timestamp(i.due_date), "paid_date": pd.Timestamp(i.paid_date)}
                            for i in invs if i.status == "paid" and i.paid_date])
    libs = s.scalars(select(Liability).where(Liability.org_id == org_id)).all()
    out_df = pd.DataFrame([{"date": pd.Timestamp(l.due_date), "amount": l.amount, "description": l.description or l.type, "deferrable": l.deferrable}
                           for l in libs], columns=["date", "amount", "description", "deferrable"])
    return open_df, hist_df, out_df


def customer_names(s: Session, org_id: str) -> dict[str, str]:
    return {c.id: c.name for c in s.scalars(select(Customer).where(Customer.org_id == org_id)).all()}


def execute_forecast(s: Session, run: ForecastRun, cfg: ForecastConfig | None = None) -> ForecastRun:
    org = s.get(Organisation, run.org_id)
    open_df, hist_df, out_df = load_inputs(s, run.org_id)
    as_of = pd.Timestamp(run.as_of)
    result = run_forecast(opening_cash=org.opening_cash, open_invoices=open_df, paid_history=hist_df, outflows=out_df,
                          as_of=as_of, buffer=org.min_cash_buffer, cfg=cfg)
    names = customer_names(s, run.org_id)
    summary = result.summary()
    for sc in summary["scenarios"].values():  # attach readable customer names for the UI
        for h in sc.values():
            for d in h["driving_invoices"]:
                d["customer"] = names.get(d["customer_id"], d["customer_id"])
    summary["daily"] = {
        name: [round(float(v), 2) for v in sr.balances.iloc[: run.horizon + 1]] for name, sr in result.scenarios.items()
    }
    summary["horizon"] = run.horizon
    summary["events"] = build_events(result, out_df, names, run.horizon)
    run.result, run.status = summary, "done"
    for name, sr in result.scenarios.items():
        for day, bal in sr.balances.iloc[: run.horizon + 1].items():
            s.add(ForecastPoint(run_id=run.id, scenario=name, date=(as_of + pd.Timedelta(days=int(day))).date(), balance=float(bal)))
    return run
