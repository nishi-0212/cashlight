"""Groq LLM client. The LLM is used in exactly three places (doc section 9):
extracting provider facts from official pages, explaining the cash gap, and drafting messages.
It never does forecast arithmetic. Customer names are masked before anything is sent.
"""
from __future__ import annotations

import json
import os
import re
from typing import Callable

from app.services.http import HttpError, request_json

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
# Not a Llama model. Override with GROQ_MODEL; see https://console.groq.com/docs/models for the current list.
DEFAULT_MODEL = os.getenv("GROQ_MODEL") or "openai/gpt-oss-120b"
# Page-fact extraction runs once per provider, so it uses a smaller, faster model. Override with GROQ_EXTRACT_MODEL.
EXTRACT_MODEL = os.getenv("GROQ_EXTRACT_MODEL") or "openai/gpt-oss-20b"

Chat = Callable[[list[dict], bool], str]

EXTRACTION_FIELDS = ["financing_type", "geography", "ticket_size", "eligibility", "pricing", "speed_days"]


class Masker:
    """Replaces customer names with stable placeholders (Customer A, B, ...) and restores them afterwards."""

    def __init__(self, names: list[str]):
        self.forward = {n: f"Customer {chr(65 + i) if i < 26 else i}" for i, n in enumerate(sorted(set(names)))}
        self.back = {v: k for k, v in self.forward.items()}

    def mask(self, text: str) -> str:
        for name in sorted(self.forward, key=len, reverse=True):
            text = re.sub(re.escape(name), self.forward[name], text, flags=re.IGNORECASE)
        return text

    def unmask(self, text: str) -> str:
        for ph, name in self.back.items():
            text = text.replace(ph, name)
        return text


def groq_chat(messages: list[dict], json_mode: bool = False, *, api_key: str | None = None, model: str | None = None,
              max_tokens: int | None = None, fast: bool = False) -> str:
    """One chat completion. `fast` asks reasoning models (gpt-oss) for minimal reasoning, which is much quicker.
    Optional parameters a model rejects (HTTP 400) are dropped and the request is retried once."""
    key = api_key or os.getenv("GROQ_API_KEY", "")
    if not key:
        raise RuntimeError("GROQ_API_KEY is not set.")
    model = model or DEFAULT_MODEL
    body: dict = {"model": model, "messages": messages, "temperature": 0.1}
    optional: dict = {}
    if json_mode:
        optional["response_format"] = {"type": "json_object"}
    if fast and "gpt-oss" in model:
        optional["reasoning_effort"] = "low"
    if max_tokens:
        optional["max_completion_tokens"] = max_tokens
    headers = {"Authorization": f"Bearer {key}"}
    try:
        res = request_json("POST", GROQ_URL, headers=headers, json_body={**body, **optional}, timeout=45, retries=2)
    except HttpError as e:
        if optional and e.status == 400:  # the model rejected an optional parameter: retry with a bare request
            res = request_json("POST", GROQ_URL, headers=headers, json_body=body, timeout=45, retries=2)
        else:
            raise
    return res["choices"][0]["message"]["content"] or ""


def extract_chat(messages: list[dict], json_mode: bool = False) -> str:
    """Chat function used for provider-fact extraction: fast model, low reasoning, capped output."""
    return groq_chat(messages, json_mode, model=EXTRACT_MODEL, fast=True, max_tokens=1500)


def parse_json_lenient(raw: str) -> dict:
    """Parse a JSON object from model output, tolerating code fences or text around it."""
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, TypeError):
        pass
    m = re.search(r"\{.*\}", raw or "", re.DOTALL)
    if m:
        try:
            data = json.loads(m.group(0))
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


EXTRACT_SYSTEM = (
    "You extract facts about a financing provider from the text of its official web page. "
    "Return a JSON object with the keys: " + ", ".join(EXTRACTION_FIELDS) + ". "
    "Each key maps to an object {\"value\": ..., \"quote\": ...} where quote is a short passage copied EXACTLY "
    "from the page that supports the value. If the page does not state a fact, set value to null and quote to null. "
    "Never guess or use outside knowledge. geography is a list of ISO country codes; ticket_size is "
    "{\"min\": number|null, \"max\": number|null} in INR; speed_days is a number; pricing is "
    "{\"published\": true|false, \"text\": string}."
)


def extract_provider_facts(page_text: str, chat: Chat = extract_chat) -> dict:
    """Ask the LLM for facts, then keep only those whose supporting quote really occurs in the page.
    Anything else is dropped so it ends up 'unverified' instead of guessed."""
    snippet = page_text[:9000]
    raw = chat([{"role": "system", "content": EXTRACT_SYSTEM}, {"role": "user", "content": snippet}], True)
    data = parse_json_lenient(raw)
    norm_page = re.sub(r"\s+", " ", snippet).lower()
    kept = {}
    for key in EXTRACTION_FIELDS:
        item = data.get(key)
        if not isinstance(item, dict) or item.get("value") in (None, "", [], {}):
            continue
        quote = re.sub(r"\s+", " ", str(item.get("quote") or "")).strip().lower()
        if len(quote) >= 8 and quote in norm_page:
            kept[key] = {"value": item["value"], "quote": item["quote"]}
    return kept


_UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)


def clean_plain(text: str) -> str:
    """Make model output safe to show as plain text: no markdown, no ids, rupee sign instead of dollar, short paragraphs."""
    t = _UUID.sub("", text or "")
    t = re.sub(r"\(\s*(invoice\s*)?\)", "", t, flags=re.I)
    t = t.replace("**", "").replace("__", "").replace("`", "")
    t = re.sub(r"^\s{0,3}#{1,6}\s*", "", t, flags=re.M)
    t = re.sub(r"^\s*[-*\u2022]\s+", "", t, flags=re.M)
    t = t.replace("$", "\u20b9")
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\s+([,.;:])", r"\1", t)
    t = re.sub(r"\n{3,}", "\n\n", t).strip()
    return t


EXPLAIN_SYSTEM = (
    "You explain a cash-flow forecast to the owner of a small Indian business in plain, calm language. "
    "Use ONLY the facts in the JSON and copy every amount exactly as written (they already include the rupee sign). "
    "Never compute, convert or invent figures, and never use dollars. "
    "Write two short paragraphs of plain text, no lists, no markdown, no asterisks, no ids. "
    "Paragraph 1: when cash is expected to fall below the minimum buffer and by how much in each case (or say it stays above it). "
    "Paragraph 2: which customers' payments it is waiting on, and how confident the forecast is. Under 110 words."
)


def explain_gap(brief: dict, masker: Masker | None = None, chat: Chat = groq_chat) -> str:
    """`brief` is a small, already-formatted summary (see build_brief in the API). Output is cleaned to plain text."""
    text = json.dumps(brief, default=str, ensure_ascii=False)
    if masker:
        text = masker.mask(text)
    out = chat([{"role": "system", "content": EXPLAIN_SYSTEM}, {"role": "user", "content": text}], False)
    out = masker.unmask(out) if masker else out
    return clean_plain(out)


def draft_message(kind: str, context: dict, masker: Masker | None = None, chat: Chat = groq_chat) -> str:
    """kind: 'collection_reminder' | 'financing_enquiry'. Drafts only; nothing is sent here."""
    text = json.dumps(context, default=str)
    if masker:
        text = masker.mask(text)
    prompt = {
        "collection_reminder": "Write a short, polite payment reminder email for an overdue invoice. Use only the facts given.",
        "financing_enquiry": "Write a short, professional enquiry email to a financing provider asking about eligibility and pricing for the requirement given. Do not state facts that are not given.",
    }[kind]
    out = chat([{"role": "system", "content": prompt}, {"role": "user", "content": text}], False)
    return masker.unmask(out) if masker else out