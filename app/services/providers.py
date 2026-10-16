"""Provider registry, evidence, hard filters and weighted scoring (doc sections 5 and 6).

Design rules taken from the doc:
  * Seed registry is curated and human-reviewed; it holds names, types and official sites only.
    No eligibility, pricing or ticket-size facts are hard-coded: those come from verified evidence.
  * Every stored fact has a source URL, retrieval time and confidence. A fact without a source is rejected.
  * A provider failing any hard filter scores 0. The matcher can (and does) return "no suitable provider".
  * score = w1*fit + w2*speed + w3*cost_transparency + w4*evidence_confidence, weights sum to 1.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Iterable

# --------------------------------------------------------------------------- seed registry

SEED_REGISTRY: list[dict] = [
    # TReDS platforms authorised by the RBI (invoice discounting; reverse factoring on the buyer's credit)
    {"name": "RXIL (Receivables Exchange of India)", "type": "treds", "website": "https://www.rxil.in"},
    {"name": "M1xchange", "type": "treds", "website": "https://www.m1xchange.com"},
    {"name": "Invoicemart (A.TREDS)", "type": "treds", "website": "https://www.invoicemart.com"},
    {"name": "C2FO Factoring Solutions", "type": "treds", "website": "https://c2fo.com"},
    {"name": "DTX (Digital Trade Exchange)", "type": "treds", "website": None},
    # Venture debt
    {"name": "Alteria Capital", "type": "venture_debt", "website": "https://www.alteriacapital.com"},
    {"name": "BlackSoil", "type": "venture_debt", "website": "https://www.blacksoil.co.in"},
    {"name": "InnoVen Capital", "type": "venture_debt", "website": "https://www.innovencapital.com"},
    {"name": "Stride Ventures", "type": "venture_debt", "website": None},
    {"name": "Trifecta Capital", "type": "venture_debt", "website": "https://www.trifectacapital.com"},
    # SME lending / invoice financing fintechs
    {"name": "StrideOne", "type": "invoice_fintech", "website": None},
    {"name": "Vayana Network", "type": "invoice_fintech", "website": "https://www.vayana.com"},
]
# Websites left as None are filled in during the human review of the registry (and then verified by the pipeline).

# What each provider type structurally requires (doc section 6). Applied as hard filters.
TYPE_RULES = {
    "treds": "Seller must be an MSME with invoices raised on a registered corporate/PSU/government buyer (reverse factoring).",
    "venture_debt": "Typically VC-backed startups; bootstrapped businesses are filtered out.",
    "invoice_fintech": "Invoice/SME financing; eligibility must be confirmed from the provider's own site.",
    "nbfc": "SME lending NBFC; registration confirmed against the RBI NBFC list.",
}


# --------------------------------------------------------------------------- evidence

OFFICIAL, THIRD_PARTY, UNVERIFIED = "official", "third_party", "unverified"
LEVEL_CONFIDENCE = {OFFICIAL: 1.0, THIRD_PARTY: 0.6, UNVERIFIED: 0.0}


@dataclass(frozen=True)
class Evidence:
    field: str
    value: object
    source_url: str | None
    retrieved_at: dt.datetime | None
    level: str

    def __post_init__(self):
        if self.level not in LEVEL_CONFIDENCE:
            raise ValueError(f"bad evidence level {self.level}")
        if self.level != UNVERIFIED and not self.source_url:
            raise ValueError(f"Evidence for '{self.field}' has no source URL; a field without a source is not stored.")

    @property
    def confidence(self) -> float:
        return LEVEL_CONFIDENCE[self.level]


def unverified(field_name: str) -> Evidence:
    return Evidence(field_name, None, None, None, UNVERIFIED)


# --------------------------------------------------------------------------- profile and matching

@dataclass
class Profile:
    """The business and the requirement, as entered or derived from the forecast."""
    amount_needed: float
    needed_within_days: int = 30
    country: str = "IN"
    entity_type: str = "company"  # company | llp | proprietorship | partnership
    is_msme: bool = True
    vc_backed: bool = False
    has_invoices_on_large_buyers: bool = False  # TReDS needs buyers registered on the platform
    has_invoices: bool = True


@dataclass
class Weights:
    fit: float = 0.40
    speed: float = 0.20
    cost_transparency: float = 0.20
    evidence_confidence: float = 0.20

    def __post_init__(self):
        total = self.fit + self.speed + self.cost_transparency + self.evidence_confidence
        if abs(total - 1.0) > 1e-9:
            raise ValueError(f"weights must sum to 1, got {total}")


@dataclass
class Match:
    provider: dict
    passed: bool
    score: float
    components: dict
    rejected_because: list[str] = field(default_factory=list)
    needs_check: list[str] = field(default_factory=list)
    rationale: list[str] = field(default_factory=list)


def _ev(evidence: Iterable[Evidence]) -> dict[str, Evidence]:
    return {e.field: e for e in evidence}


def hard_filters(provider: dict, evidence: dict[str, Evidence], profile: Profile) -> tuple[list[str], list[str]]:
    """Returns (rejections, needs_check). Unverified facts never reject a provider on their own; they are
    surfaced as 'needs check' and lower the evidence-confidence component."""
    reject, check = [], []
    ptype = provider["type"]

    if ptype == "treds":
        if not profile.is_msme:
            reject.append("TReDS is for MSME sellers; the business is not marked as an MSME.")
        if not profile.has_invoices:
            reject.append("TReDS finances invoices; the business has no invoices to upload.")
        elif not profile.has_invoices_on_large_buyers:
            reject.append("TReDS funds invoices on buyers registered on the platform (corporates, PSUs, government); none identified.")
    if ptype == "venture_debt" and not profile.vc_backed:
        reject.append("Venture debt typically goes to VC-backed startups; the business is not VC-backed.")

    geo = evidence.get("geography")
    if geo and geo.level != UNVERIFIED:
        geos = {str(g).upper() for g in (geo.value if isinstance(geo.value, (list, tuple, set)) else [geo.value])}
        if profile.country.upper() not in geos and "ALL" not in geos:
            reject.append(f"Provider geography {sorted(geos)} does not include {profile.country}.")
    else:
        check.append("geography")

    lo, hi = _ticket(evidence)
    if lo is None and hi is None:
        check.append("ticket size")
    else:
        if hi is not None and profile.amount_needed > hi:
            reject.append(f"Need of {profile.amount_needed:,.0f} exceeds the provider's maximum ticket of {hi:,.0f}.")
        if lo is not None and profile.amount_needed < lo:
            reject.append(f"Need of {profile.amount_needed:,.0f} is below the provider's minimum ticket of {lo:,.0f}.")

    elig = evidence.get("eligibility")
    if not elig or elig.level == UNVERIFIED:
        check.append("eligibility")
    return reject, check


def _ticket(evidence: dict[str, Evidence]) -> tuple[float | None, float | None]:
    t = evidence.get("ticket_size")
    if not t or t.level == UNVERIFIED or not isinstance(t.value, dict):
        return None, None
    return t.value.get("min"), t.value.get("max")


def score_components(provider: dict, evidence: dict[str, Evidence], profile: Profile, needs_check: list[str]) -> dict:
    # fit: share of criteria that are verified (1.0) or unverified-but-not-contradicted (0.5)
    criteria = ["geography", "ticket size", "eligibility"]
    fit = sum(0.5 if c in needs_check else 1.0 for c in criteria) / len(criteria)
    # speed: verified time-to-funds in days -> 1.0 (same day) .. 0.0 (30+ days); unknown = 0.3
    sp = evidence.get("speed_days")
    if sp and sp.level != UNVERIFIED and isinstance(sp.value, (int, float)):
        speed = max(0.0, min(1.0, 1 - sp.value / 30))
        if sp.value > profile.needed_within_days:
            speed *= 0.5
    else:
        speed = 0.3
    # cost transparency: published pricing 1.0, indicative range 0.6, none 0
    pr = evidence.get("pricing")
    if pr and pr.level != UNVERIFIED and pr.value:
        cost = 1.0 if isinstance(pr.value, dict) and pr.value.get("published") else 0.6
    else:
        cost = 0.0
    # evidence confidence: mean confidence over the facts the matcher relies on
    keys = ["geography", "ticket_size", "eligibility", "pricing", "speed_days"]
    conf = sum(evidence[k].confidence if k in evidence else 0.0 for k in keys) / len(keys)
    return {"fit": fit, "speed": speed, "cost_transparency": cost, "evidence_confidence": conf}


def match_provider(provider: dict, evidence_rows: Iterable[Evidence], profile: Profile, weights: Weights | None = None) -> Match:
    weights = weights or Weights()
    evidence = _ev(evidence_rows)
    reject, check = hard_filters(provider, evidence, profile)
    if reject:
        return Match(provider, False, 0.0, {}, reject, check, [])
    comp = score_components(provider, evidence, profile, check)
    score = (weights.fit * comp["fit"] + weights.speed * comp["speed"]
             + weights.cost_transparency * comp["cost_transparency"] + weights.evidence_confidence * comp["evidence_confidence"])
    return Match(provider, True, round(score, 4), {k: round(v, 4) for k, v in comp.items()}, [], check, _rationale(evidence, check))


def _money(v) -> str:
    v = float(v)
    if v >= 1e7:
        return f"₹{v / 1e7:g} Cr"
    if v >= 1e5:
        return f"₹{v / 1e5:g} L"
    return f"₹{v:,.0f}"


def _fmt_value(field_name: str, value) -> str:
    """Human-readable form of an evidence value for the rationale shown to the owner."""
    if isinstance(value, (list, tuple, set)):
        return ", ".join(str(v) for v in value)
    if isinstance(value, dict):
        if field_name == "ticket_size":
            lo, hi = value.get("min"), value.get("max")
            if lo is not None and hi is not None:
                return f"{_money(lo)} to {_money(hi)}"
            if hi is not None:
                return f"up to {_money(hi)}"
            if lo is not None:
                return f"from {_money(lo)}"
        if field_name == "pricing":
            return value.get("text") or ("published" if value.get("published") else "not published")
        return ", ".join(f"{k}: {v}" for k, v in value.items())
    if field_name == "speed_days" and isinstance(value, (int, float)):
        return f"funds in about {value:g} day{'s' if value != 1 else ''}"
    return str(value)


def _rationale(evidence: dict[str, Evidence], needs_check: list[str]) -> list[str]:
    """Every claim shown to the owner traces back to a source URL."""
    lines = []
    for key, e in evidence.items():
        if e.level == UNVERIFIED:
            continue
        lines.append(f"{key.replace('_', ' ')}: {_fmt_value(key, e.value)} (source: {e.source_url}, {e.level}, retrieved {e.retrieved_at:%Y-%m-%d})")
    if needs_check:
        lines.append("Not yet verified: " + ", ".join(needs_check) + ". Confirm with the provider before relying on it.")
    return lines


def rank(providers: list[dict], evidence_by_provider: dict[str, list[Evidence]], profile: Profile,
         weights: Weights | None = None) -> dict:
    """Rank all providers. Returns {'ranked': [...], 'rejected': [...], 'message': str|None}.
    When nothing passes, the answer is explicitly 'no suitable provider found'."""
    matches = [match_provider(p, evidence_by_provider.get(p["name"], []), profile, weights) for p in providers]
    ok = sorted((m for m in matches if m.passed), key=lambda m: m.score, reverse=True)
    rejected = [m for m in matches if not m.passed]
    msg = None if ok else "No suitable provider found for this requirement. See the rejection reasons for each provider."
    return {"ranked": ok, "rejected": rejected, "message": msg}
