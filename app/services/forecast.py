"""Deterministic cash-flow forecast engine (doc section 4).

For each scenario s and day t in 0..H:

    B_s(t) = B(0) + sum_{tau<=t} R_s(tau) - sum_{tau<=t} L(tau)
    R_s(tau) = sum over open invoices i of balance_i, if invoice i is expected on day tau under s
    crisis day  t* = min { t : B_s(t) < buffer }
    funding gap gap_s = max_t ( buffer - B_s(t) )   (floored at 0)

Scenarios shift each invoice's due date by the customer's historical delay:
    base     -> median delay
    stressed -> 80th-percentile delay
    severe   -> 80th-percentile delay + severe_extra_days

Each scenario uses a quantile of the customer's days-to-pay distribution, so an invoice lands on a
single expected day per scenario. Customers with fewer than min_history paid invoices use the
organisation-wide distribution (or the configured default prior when there is no history at all),
and the result reports how much of the receivable book rests on such fallbacks (confidence).

No LLM is involved here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

import numpy as np
import pandas as pd

from app.config import ForecastConfig

SCENARIOS = ("base", "stressed", "severe")


@dataclass(frozen=True)
class DelayStats:
    median: float
    p80: float
    n: int
    share_late: float
    is_fallback: bool


@dataclass
class ScenarioResult:
    scenario: str
    balances: pd.Series  # index = day offset 0..H, values = projected balance
    dates: pd.DatetimeIndex
    crisis_day: dict[int, int | None]  # horizon -> first day below buffer (None if never)
    crisis_date: dict[int, pd.Timestamp | None]
    funding_gap: dict[int, float]  # horizon -> largest shortfall below buffer
    driving_invoices: dict[int, list[dict]]  # horizon -> invoices that would close the gap, largest first


@dataclass
class ForecastResult:
    as_of: pd.Timestamp
    buffer: float
    opening_cash: float
    scenarios: dict[str, ScenarioResult]
    confidence: str  # high | medium | low
    covered_share: float  # share of open receivables backed by customer-specific history
    invoice_expectations: pd.DataFrame = field(repr=False, default=None)

    def summary(self) -> dict:
        """JSON-friendly summary for storage and the API."""
        out: dict = {
            "as_of": self.as_of.date().isoformat(),
            "buffer": self.buffer,
            "opening_cash": self.opening_cash,
            "confidence": self.confidence,
            "history_covered_share": round(self.covered_share, 4),
            "scenarios": {},
        }
        for name, sr in self.scenarios.items():
            out["scenarios"][name] = {
                str(h): {
                    "crisis_date": sr.crisis_date[h].date().isoformat() if sr.crisis_date[h] is not None else None,
                    "crisis_day": sr.crisis_day[h],
                    "funding_gap": round(sr.funding_gap[h], 2),
                    "driving_invoices": sr.driving_invoices[h],
                }
                for h in sr.crisis_day
            }
        return out


# --------------------------------------------------------------------------- delay statistics

def compute_delay_stats(history: pd.DataFrame, cfg: ForecastConfig) -> tuple[dict[str, DelayStats], DelayStats]:
    """Per-customer and organisation-wide days-to-pay statistics.

    history columns: customer_id, due_date, paid_date (paid invoices only).
    Delay = paid_date - due_date in days (negative when paid early).
    """
    if history is None or history.empty:
        prior = DelayStats(cfg.default_median_delay, cfg.default_p80_delay, 0, float("nan"), True)
        return {}, prior

    h = history.dropna(subset=["due_date", "paid_date"]).copy()
    h["delay"] = (pd.to_datetime(h["paid_date"]) - pd.to_datetime(h["due_date"])).dt.days.astype(float)

    if h.empty:
        prior = DelayStats(cfg.default_median_delay, cfg.default_p80_delay, 0, float("nan"), True)
        return {}, prior

    org = DelayStats(
        median=float(h["delay"].median()),
        p80=float(h["delay"].quantile(0.8)),
        n=int(len(h)),
        share_late=float((h["delay"] > 0).mean()),
        is_fallback=len(h) < cfg.min_history,
    )
    if org.is_fallback:  # too little data even org-wide: use the configured prior
        org = DelayStats(cfg.default_median_delay, cfg.default_p80_delay, org.n, org.share_late, True)

    per_customer: dict[str, DelayStats] = {}
    for cid, grp in h.groupby("customer_id"):
        d = grp["delay"]
        if len(d) >= cfg.min_history:
            per_customer[str(cid)] = DelayStats(
                median=float(d.median()),
                p80=float(d.quantile(0.8)),
                n=int(len(d)),
                share_late=float((d > 0).mean()),
                is_fallback=False,
            )
    return per_customer, org


# --------------------------------------------------------------------------- expectations

def expected_payment_days(
    invoices: pd.DataFrame,
    per_customer: dict[str, DelayStats],
    org_stats: DelayStats,
    as_of: pd.Timestamp,
    cfg: ForecastConfig,
) -> pd.DataFrame:
    """Per open invoice, the expected payment day offset (from as_of) under each scenario."""
    inv = invoices.copy()
    inv["due_date"] = pd.to_datetime(inv["due_date"]).dt.normalize()
    inv["customer_id"] = inv["customer_id"].astype(str)
    due_offset = (inv["due_date"] - as_of).dt.days.astype(float)

    stats = [per_customer.get(c, org_stats) for c in inv["customer_id"]]
    inv["has_history"] = [not s.is_fallback for s in stats]
    median = np.array([s.median for s in stats], dtype=float)
    p80 = np.array([s.p80 for s in stats], dtype=float)

    raw = {
        "base": due_offset.to_numpy() + median,
        "stressed": due_offset.to_numpy() + p80,
        "severe": due_offset.to_numpy() + p80 + cfg.severe_extra_days,
    }
    for name, days in raw.items():
        days = np.ceil(days)
        # An invoice that should already have been paid is assumed to pay after a grace period from today,
        # never retroactively and never "today" (which would hide the shortfall).
        days = np.where(days <= 0, cfg.overdue_grace_days, days)
        inv[f"day_{name}"] = days.astype(int)
    return inv


# --------------------------------------------------------------------------- engine

def run_forecast(
    *,
    opening_cash: float,
    open_invoices: pd.DataFrame,
    paid_history: pd.DataFrame,
    outflows: pd.DataFrame,
    as_of: pd.Timestamp | str,
    buffer: float = 0.0,
    cfg: ForecastConfig | None = None,
    include_deferrable: bool = True,
) -> ForecastResult:
    """Run base / stressed / severe forecasts and report crisis date and funding gap at each horizon.

    open_invoices: customer_id, invoice_id, due_date, balance      (balance > 0)
    paid_history:  customer_id, due_date, paid_date
    outflows:      date, amount, [description], [deferrable]
    """
    cfg = cfg or ForecastConfig()
    as_of = pd.Timestamp(as_of).normalize()
    H = max(cfg.horizons)

    per_customer, org_stats = compute_delay_stats(paid_history, cfg)

    inv = open_invoices.copy()
    if not inv.empty:
        inv = inv[inv["balance"] > 0]
    if inv.empty:
        inv = pd.DataFrame({
            "customer_id": pd.Series(dtype=str), "invoice_id": pd.Series(dtype=str),
            "due_date": pd.Series(dtype="datetime64[ns]"), "balance": pd.Series(dtype=float),
        })
    exp = expected_payment_days(inv, per_customer, org_stats, as_of, cfg) if len(inv) else inv.assign(
        has_history=pd.Series(dtype=bool), **{f"day_{s}": pd.Series(dtype=int) for s in SCENARIOS}
    )

    # Scheduled outflows by day offset (items before as_of are ignored; they are already in opening cash).
    out = outflows.copy() if outflows is not None else pd.DataFrame(columns=["date", "amount"])
    out_by_day = np.zeros(H + 1)
    if not out.empty:
        out["date"] = pd.to_datetime(out["date"]).dt.normalize()
        if not include_deferrable and "deferrable" in out.columns:
            out = out[~out["deferrable"].fillna(False).astype(bool)]
        offs = (out["date"] - as_of).dt.days
        for off, amt in zip(offs, out["amount"]):
            if 1 <= off <= H:
                out_by_day[int(off)] += float(amt)
            elif off == 0:  # due today: still ahead of us in the day-0 balance
                out_by_day[0] += float(amt)

    dates = pd.date_range(as_of, periods=H + 1, freq="D")
    results: dict[str, ScenarioResult] = {}
    for s in SCENARIOS:
        receipts = np.zeros(H + 1)
        if len(exp):
            for day, bal in zip(exp[f"day_{s}"], exp["balance"]):
                if 0 <= day <= H:
                    receipts[int(day)] += float(bal)
        # B(0) = opening cash. Day-0 items (receipts and outflows) are applied to day 0.
        balance = float(opening_cash) + np.cumsum(receipts) - np.cumsum(out_by_day)
        series = pd.Series(balance, index=range(H + 1), name=s)

        crisis_day: dict[int, int | None] = {}
        crisis_date: dict[int, pd.Timestamp | None] = {}
        gap: dict[int, float] = {}
        driving: dict[int, list[dict]] = {}
        for h in cfg.horizons:
            window = series.iloc[: h + 1]
            below = window[window < buffer]
            if below.empty:
                crisis_day[h], crisis_date[h], gap[h], driving[h] = None, None, 0.0, []
                continue
            t_star = int(below.index[0])
            crisis_day[h] = t_star
            crisis_date[h] = dates[t_star]
            gap[h] = float(max(buffer - window.min(), 0.0))
            driving[h] = _driving_invoices(exp, s, t_star, h)
        results[s] = ScenarioResult(s, series, dates, crisis_day, crisis_date, gap, driving)

    total_bal = float(exp["balance"].sum()) if len(exp) else 0.0
    covered = float(exp.loc[exp["has_history"], "balance"].sum()) / total_bal if total_bal > 0 else 1.0
    confidence = "high" if covered >= 0.8 else "medium" if covered >= 0.5 else "low"

    return ForecastResult(as_of, float(buffer), float(opening_cash), results, confidence, covered, exp)


def _driving_invoices(exp: pd.DataFrame, scenario: str, crisis_day: int, horizon: int) -> list[dict]:
    """Invoices expected to land after the crisis date: the receipts the shortfall is waiting on."""
    if exp is None or exp.empty:
        return []
    col = f"day_{scenario}"
    waiting = exp[(exp[col] > crisis_day) & (exp[col] <= horizon + 90)].sort_values("balance", ascending=False)
    return [
        {
            "invoice_id": str(r.get("invoice_id", "")),
            "customer_id": str(r["customer_id"]),
            "balance": round(float(r["balance"]), 2),
            "expected_day": int(r[col]),
            "customer_history": bool(r["has_history"]),
        }
        for _, r in waiting.head(10).iterrows()
    ]


def build_events(result: ForecastResult, outflows: pd.DataFrame | None, names: dict | None = None, horizon: int = 90) -> dict:
    """Markers for the chart: scheduled outflows and expected receipts (per scenario), as day offsets from as_of."""
    names = names or {}
    outs = []
    if outflows is not None and len(outflows):
        for _, r in outflows.iterrows():
            day = (pd.Timestamp(r["date"]).normalize() - result.as_of).days
            if 0 <= day <= horizon:
                outs.append({
                    "day": int(day), "amount": round(float(r["amount"]), 2),
                    "label": str(r.get("description") or "Outflow"), "deferrable": bool(r.get("deferrable", False)),
                })
    receipts: dict[str, list[dict]] = {}
    exp = result.invoice_expectations
    for sc in SCENARIOS:
        items = []
        if exp is not None and len(exp):
            for _, r in exp.iterrows():
                d = int(r[f"day_{sc}"])
                if 0 <= d <= horizon:
                    items.append({
                        "day": d, "amount": round(float(r["balance"]), 2),
                        "customer": names.get(str(r["customer_id"]), str(r["customer_id"])),
                        "invoice_id": str(r.get("invoice_id", "")),
                    })
        receipts[sc] = sorted(items, key=lambda x: x["day"])
    return {"outflows": sorted(outs, key=lambda x: x["day"]), "receipts": receipts}
