"""Funding gap reduction and cost comparison (doc section 7).

annualised cost = (fees + discount) / amount advanced * (365 / days financed)
"""
from __future__ import annotations

from dataclasses import dataclass


def annualised_cost(fees: float, discount: float, advance: float, days_financed: int) -> float:
    """Annualised cost of financing as a fraction (0.125 == 12.5%)."""
    if advance <= 0:
        raise ValueError("amount advanced must be positive")
    if days_financed <= 0:
        raise ValueError("days financed must be positive")
    return (fees + discount) / advance * (365 / days_financed)


def invoice_discounting_cost(invoice_value: float, advance_rate: float, days: int, fees: float = 0.0) -> dict:
    """Cost of discounting one invoice where the financier advances `advance_rate` of its value.

    Example from the design doc: Rs 10 lakh at 97% for 90 days -> 3.1% of the advance, ~12.5% annualised.
    """
    advance = invoice_value * advance_rate
    discount = invoice_value - advance
    return {
        "advance": round(advance, 2),
        "discount": round(discount, 2),
        "cost_of_advance_pct": round((discount + fees) / advance * 100, 2),
        "annualised_pct": round(annualised_cost(fees, discount, advance, days) * 100, 2),
    }


@dataclass
class GapPlan:
    gap: float
    from_collections: float
    from_deferrals: float
    financing_need: float


def reduce_gap(gap: float, *, collectible_early: float = 0.0, deferrable: float = 0.0) -> GapPlan:
    """The gap is first reduced through collections and deferred spend; only the rest is a financing need."""
    c = min(max(collectible_early, 0.0), gap)
    d = min(max(deferrable, 0.0), gap - c)
    return GapPlan(gap, c, d, max(gap - c - d, 0.0))


def repayment_risk(repayment_invoices: list[dict], loan_due_day: int, *, delay_p80_by_customer: dict[str, float]) -> dict:
    """Stress-test the repayment source: do the named invoices still arrive by the loan due day if each
    slips by its customer's 80th-percentile delay? Also flags customer concentration."""
    total = sum(i["balance"] for i in repayment_invoices) or 0.0
    on_time = 0.0
    by_cust: dict[str, float] = {}
    for inv in repayment_invoices:
        slip = delay_p80_by_customer.get(inv["customer_id"], 0.0)
        by_cust[inv["customer_id"]] = by_cust.get(inv["customer_id"], 0.0) + inv["balance"]
        if inv["expected_day"] + max(slip, 0) <= loan_due_day:
            on_time += inv["balance"]
    top = max(by_cust.values()) / total if total else 0.0
    return {
        "repayment_source_total": round(total, 2),
        "arrives_in_time_when_stressed": round(on_time, 2),
        "stressed_coverage": round(on_time / total, 4) if total else 0.0,
        "top_customer_share": round(top, 4),
        "concentration_flag": top > 0.5,
    }
