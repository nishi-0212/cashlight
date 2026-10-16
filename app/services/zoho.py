"""Zoho Books API v3 client (OAuth 2.0 authorization-code flow, paginated invoice sync).

Confirmed from Zoho's invoice docs: list item fields invoice_id, invoice_number, customer_id, customer_name,
date, due_date, total, balance, status, last_payment_date; status filter values include sent, overdue, paid,
void, unpaid, partially_paid.

To verify against a real Zoho account before relying on it (could not be tested without credentials):
  * the OAuth scope names, the per-data-centre domains, and page/per_page/page_context.has_more_page.
Zoho's rate limits are strict, so requests are paced and retried with backoff on HTTP 429.
"""
from __future__ import annotations

import time
import urllib.parse
from typing import Callable

import pandas as pd

from app.services.http import request_json

# data-centre suffix -> (accounts domain, API domain)
DATA_CENTRES = {
    "in": ("https://accounts.zoho.in", "https://www.zohoapis.in"),
    "com": ("https://accounts.zoho.com", "https://www.zohoapis.com"),
    "eu": ("https://accounts.zoho.eu", "https://www.zohoapis.eu"),
    "com.au": ("https://accounts.zoho.com.au", "https://www.zohoapis.com.au"),
}
SCOPES = "ZohoBooks.invoices.READ,ZohoBooks.contacts.READ,ZohoBooks.customerpayments.READ,ZohoBooks.banking.READ"

RequestFn = Callable[..., dict]


class ZohoClient:
    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        dc: str = "in",
        request: RequestFn = request_json,
        sleep: Callable[[float], None] = time.sleep,
        min_interval: float = 0.6,
    ):
        if dc not in DATA_CENTRES:
            raise ValueError(f"Unknown Zoho data centre '{dc}'. Use one of {sorted(DATA_CENTRES)}")
        self.client_id, self.client_secret, self.redirect_uri = client_id, client_secret, redirect_uri
        self.accounts, self.api = DATA_CENTRES[dc]
        self._request, self._sleep, self._min_interval = request, sleep, min_interval
        self._access_token: str | None = None
        self._expires_at = 0.0

    # ---- OAuth
    def authorize_url(self, state: str) -> str:
        q = urllib.parse.urlencode({
            "scope": SCOPES, "client_id": self.client_id, "response_type": "code",
            "redirect_uri": self.redirect_uri, "access_type": "offline", "prompt": "consent", "state": state,
        })
        return f"{self.accounts}/oauth/v2/auth?{q}"

    def exchange_code(self, code: str) -> dict:
        """Returns {access_token, refresh_token, expires_in, ...}. Store only the refresh token (encrypted)."""
        res = self._request("POST", f"{self.accounts}/oauth/v2/token", form={
            "grant_type": "authorization_code", "client_id": self.client_id, "client_secret": self.client_secret,
            "redirect_uri": self.redirect_uri, "code": code,
        })
        if "refresh_token" not in res:
            raise RuntimeError(f"Zoho did not return a refresh token: {res}")
        self._set_token(res)
        return res

    def use_refresh_token(self, refresh_token: str) -> None:
        res = self._request("POST", f"{self.accounts}/oauth/v2/token", form={
            "grant_type": "refresh_token", "client_id": self.client_id, "client_secret": self.client_secret,
            "refresh_token": refresh_token,
        })
        if "access_token" not in res:
            raise RuntimeError(f"Zoho token refresh failed: {res}")
        self._set_token(res)

    def _set_token(self, res: dict) -> None:
        self._access_token = res.get("access_token")
        self._expires_at = time.time() + float(res.get("expires_in", 3600)) - 60

    # ---- API
    def _get(self, path: str, params: dict) -> dict:
        if not self._access_token or time.time() >= self._expires_at:
            raise RuntimeError("Zoho access token missing or expired; call use_refresh_token() first.")
        self._sleep(self._min_interval)  # stay well under Zoho's per-minute limits
        res = self._request("GET", f"{self.api}/books/v3/{path}", params=params,
                            headers={"Authorization": f"Zoho-oauthtoken {self._access_token}"}, sleep=self._sleep)
        if isinstance(res, dict) and res.get("code") not in (None, 0):
            raise RuntimeError(f"Zoho API error {res.get('code')}: {res.get('message')}")
        return res

    def list_organizations(self) -> list[dict]:
        return self._get("organizations", {}).get("organizations", [])

    def _paged(self, path: str, key: str, params: dict, per_page: int = 200, max_pages: int = 200):
        for page in range(1, max_pages + 1):
            res = self._get(path, {**params, "page": page, "per_page": per_page})
            yield from res.get(key, [])
            if not res.get("page_context", {}).get("has_more_page"):
                return

    def fetch_invoices(self, organization_id: str) -> pd.DataFrame:
        """All invoices, normalised to the importer's shape (same columns as csv_import.import_invoices)."""
        rows = []
        for inv in self._paged("invoices", "invoices", {"organization_id": organization_id}):
            status_raw = str(inv.get("status", "")).lower()
            total = float(inv.get("total") or 0)
            balance = float(inv.get("balance") or 0)
            if status_raw in {"void", "draft"}:
                status, balance = "void", 0.0
            elif balance <= 0 or status_raw == "paid":
                status, balance = "paid", 0.0
            else:
                status = "open"
            paid_date = pd.to_datetime(inv.get("last_payment_date")) if inv.get("last_payment_date") and status == "paid" else pd.NaT
            rows.append({
                "invoice_id": str(inv["invoice_id"]),
                "number": inv.get("invoice_number") or str(inv["invoice_id"]),
                "customer": inv.get("customer_name", ""),
                "customer_id": str(inv.get("customer_id", "")),
                "issue_date": pd.to_datetime(inv.get("date"), errors="coerce"),
                "due_date": pd.to_datetime(inv.get("due_date"), errors="coerce"),
                "amount": total, "balance": balance, "status": status, "paid_date": paid_date,
            })
        df = pd.DataFrame(rows)
        if not df.empty:
            df = df.dropna(subset=["due_date"])
        return df
