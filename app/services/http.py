"""Tiny stdlib HTTP helper (no third-party dependency) with retry/backoff for 429 and 5xx."""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

Sleep = Callable[[float], None]


class HttpError(RuntimeError):
    def __init__(self, status: int, body: str, url: str):
        super().__init__(f"HTTP {status} from {url}: {body[:300]}")
        self.status, self.body, self.url = status, body, url


def request_json(
    method: str,
    url: str,
    *,
    params: dict | None = None,
    headers: dict | None = None,
    form: dict | None = None,
    json_body: Any = None,
    timeout: float = 30,
    retries: int = 4,
    sleep: Sleep = time.sleep,
) -> Any:
    if params:
        url = f"{url}{'&' if '?' in url else '?'}{urllib.parse.urlencode(params)}"
    data = None
    hdrs = {"Accept": "application/json", "User-Agent": "cashflow-agent/1.0", **(headers or {})}
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        hdrs["Content-Type"] = "application/x-www-form-urlencoded"
    elif json_body is not None:
        data = json.dumps(json_body).encode()
        hdrs["Content-Type"] = "application/json"

    delay = 1.0
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                retry_after = e.headers.get("Retry-After")
                sleep(float(retry_after) if retry_after and retry_after.isdigit() else delay)
                delay = min(delay * 2, 30)
                continue
            raise HttpError(e.code, body, url) from e
        except urllib.error.URLError as e:
            if attempt < retries:
                sleep(delay)
                delay = min(delay * 2, 30)
                continue
            raise RuntimeError(f"Network error calling {url}: {e.reason}") from e
    raise RuntimeError("unreachable")


def fetch_text(url: str, *, timeout: float = 12, max_bytes: int = 400_000) -> str:
    """Fetch a public web page as text (used only for official provider sites, never LinkedIn)."""
    host = urllib.parse.urlparse(url).netloc.lower()
    if "linkedin.com" in host:
        raise PermissionError("LinkedIn pages are never fetched (terms of use). Store the URL as a reference only.")
    req = urllib.request.Request(url, headers={"User-Agent": "cashflow-agent/1.0 (+informational)"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(max_bytes).decode("utf-8", errors="replace")


from html.parser import HTMLParser


class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "head", "template", "iframe"}
    BLOCK = {"p", "div", "li", "br", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article", "td", "th"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0
        self.title = ""
        self.description = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag == "meta":
            a = dict(attrs)
            if (a.get("name") or a.get("property") or "").lower() in ("description", "og:description") and a.get("content"):
                self.description = self.description or a["content"]
        if tag in self.SKIP and tag != "head":
            self.skip += 1
        if tag in self.BLOCK:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in self.SKIP and tag != "head" and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self.skip:
            self.parts.append(data)


def html_to_text(html: str, max_chars: int = 9000) -> str:
    """Visible text of a page (title, description, body) without scripts/styles. Far smaller and cleaner than raw
    HTML, which makes the LLM both faster and more accurate."""
    p = _TextExtractor()
    try:
        p.feed(html)
        p.close()
    except Exception:
        pass
    body = re.sub(r"\s+", " ", "".join(p.parts)).strip()
    head = " ".join(x.strip() for x in (p.title, p.description) if x.strip())
    return (head + ". " + body if head else body)[:max_chars]
