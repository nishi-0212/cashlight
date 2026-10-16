"""Provider discovery and verification (doc section 5).

  1. start from the curated registry
  2. expand with a search API (Serper or Tavily) using financing keywords
  3. LinkedIn: company-page URLs from search results are stored as references only; LinkedIn is never fetched
  4. verify: fetch the OFFICIAL site, have the LLM extract facts, keep only facts with a verbatim quote
"""
from __future__ import annotations

import datetime as dt
import os
import urllib.parse
from typing import Callable

from app.services.http import fetch_text, html_to_text, request_json
from app.services import llm as llm_mod
from app.services.providers import OFFICIAL, THIRD_PARTY, Evidence, unverified

SearchFn = Callable[[str], list[dict]]  # query -> [{"title","url","snippet"}]
FetchFn = Callable[[str], str]

QUERIES = [
    "invoice discounting platform for MSMEs India",
    "venture debt India startups",
    "working capital financing SME India invoice financing",
]


def serper_search(query: str, *, api_key: str | None = None, num: int = 10) -> list[dict]:
    key = api_key or os.getenv("SERPER_API_KEY", "")
    if not key:
        raise RuntimeError("SERPER_API_KEY is not set.")
    res = request_json("POST", "https://google.serper.dev/search", headers={"X-API-KEY": key}, json_body={"q": query, "num": num, "gl": "in"})
    return [{"title": r.get("title", ""), "url": r.get("link", ""), "snippet": r.get("snippet", "")} for r in res.get("organic", [])]


def tavily_search(query: str, *, api_key: str | None = None, num: int = 10) -> list[dict]:
    key = api_key or os.getenv("TAVILY_API_KEY", "")
    if not key:
        raise RuntimeError("TAVILY_API_KEY is not set.")
    res = request_json("POST", "https://api.tavily.com/search", headers={"Authorization": f"Bearer {key}"}, json_body={"query": query, "max_results": num})
    return [{"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("content", "")} for r in res.get("results", [])]


def default_search() -> SearchFn:
    if os.getenv("SERPER_API_KEY"):
        return serper_search
    if os.getenv("TAVILY_API_KEY"):
        return tavily_search
    raise RuntimeError("Set SERPER_API_KEY or TAVILY_API_KEY to enable search-based discovery.")


def _host(url: str) -> str:
    h = urllib.parse.urlparse(url).netloc.lower()
    return h[4:] if h.startswith("www.") else h


# Sites that write ABOUT lenders (news, listicles, data aggregators, forums) are not lenders themselves.
NOT_PROVIDERS = (
    "linkedin.com", "recurclub.com", "cbinsights.com", "tracxn.com", "crunchbase.com", "techgup.org", "yahoo.com",
    "inc42.com", "wework.co.in", "theheadandtale.com", "wikipedia.org", "medium.com", "youtube.com", "quora.com",
    "reddit.com", "economictimes.com", "indiatimes.com", "livemint.com", "business-standard.com", "moneycontrol.com",
    "forbes.com", "bloomberg.com", "yourstory.com", "entrackr.com", "g2.com", "capterra.com", "trustpilot.com",
    "facebook.com", "instagram.com", "x.com", "twitter.com", "bankbazaar.com", "paisabazaar.com", "investopedia.com",
    "wikihow.com", "slideshare.net", "scribd.com", "pdfdrive.com", "clutch.co",
)
_ARTICLE_START = ("top ", "best ", "how ", "what ", "why ", "navigating ", "guide", "list of", "complete guide", "ultimate ")
_ARTICLE_WORDS = ("alternatives", "competitors", "vs ", " vs.", "compared", "comparison", "reviews", "review:", "explained",
                  "startups increasingly", "a guide", "guide to", "funds are", "ranking", "in india (20")


def looks_like_provider(url: str, title: str = "") -> bool:
    """True only for a page that plausibly belongs to a lender itself, not an article, listicle or aggregator."""
    host = _host(url)
    if not host or any(host == d or host.endswith("." + d) for d in NOT_PROVIDERS):
        return False
    t = (title or "").strip().lower()
    if t.startswith(_ARTICLE_START) or any(w in t for w in _ARTICLE_WORDS):
        return False
    path = urllib.parse.urlparse(url).path.strip("/")
    if path.count("/") >= 2 or any(seg.isdigit() and len(seg) == 4 for seg in path.split("/")):  # deep or dated URL = article
        return False
    return True


def brand_name(url: str) -> str:
    """Company name from the web address (credlix.com -> Credlix); article titles make poor names."""
    labels = [x for x in _host(url).split(".") if x]
    while len(labels) > 1 and labels[-1] in {"com", "in", "co", "org", "net", "io", "gov", "nic", "ai"}:
        labels.pop()
    return (labels[-1] if labels else "").replace("-", " ").title()


def discover_candidates(search: SearchFn, known_sites: set[str], queries: list[str] = QUERIES) -> list[dict]:
    """Search-API expansion. Returns new candidate providers (unreviewed) not already in the registry.
    Articles, comparison lists and data aggregators are dropped: only plausible lender sites are kept."""
    found: dict[str, dict] = {}
    for q in queries:
        for r in search(q):
            if not r.get("url") or not looks_like_provider(r["url"], r.get("title", "")):
                continue
            h = _host(r["url"])
            if h in known_sites or h in found:
                continue
            found[h] = {"name": brand_name(r["url"]) or h, "type": "unreviewed", "website": f"https://{h}", "snippet": r["snippet"], "source": "search"}
    return list(found.values())


def linkedin_company_reference(search: SearchFn, provider_name: str) -> str | None:
    """Find a company-page URL via search results only. The page itself is never fetched."""
    for r in search(f'site:linkedin.com/company "{provider_name}"'):
        u = r.get("url", "")
        if "linkedin.com/company/" in u:
            return u.split("?")[0]
    return None


def verify_provider(provider: dict, fetch: FetchFn = fetch_text, chat=llm_mod.extract_chat, now: dt.datetime | None = None) -> list[Evidence]:
    """Fetch the provider's official site and extract evidence. Facts without a verbatim supporting quote
    are returned as 'unverified' rather than guessed."""
    now = now or dt.datetime.now(dt.timezone.utc)
    url = provider.get("website")
    ev: list[Evidence] = []
    facts: dict = {}
    if url:
        try:
            page = html_to_text(fetch(url))
            facts = llm_mod.extract_provider_facts(page, chat) if len(page) > 40 else {}
        except PermissionError:
            raise
        except Exception:  # network or LLM failure: leave everything unverified, never fabricate
            facts = {}
    for field_name in llm_mod.EXTRACTION_FIELDS:
        stored = "geography" if field_name == "geography" else field_name
        if field_name in facts:
            ev.append(Evidence(stored, facts[field_name]["value"], url, now, OFFICIAL))
        else:
            ev.append(unverified(stored))
    return ev


FRESH_VERIFIED = dt.timedelta(days=30)   # re-read a provider's site after this long
FRESH_ATTEMPT = dt.timedelta(days=2)     # an attempt that found nothing is retried after this long


def freshness(rows: list[tuple[dt.datetime | None, str]], now: dt.datetime) -> str:
    """rows = [(retrieved_at, level)]. Returns 'verified' (recent facts), 'tried' (recent attempt that found
    nothing) or 'stale'. retrieved_at doubles as the last-attempt time, so empty attempts are not repeated every run."""
    times = [t for t, _ in rows if t]
    if not times:
        return "stale"
    age = now - max(times)
    if any(level != "unverified" for _, level in rows):
        return "verified" if age < FRESH_VERIFIED else "stale"
    return "tried" if age < FRESH_ATTEMPT else "stale"