# Cashlight: Cash Flow Crisis Prevention & Bridge Financing Discovery Agent

Implements the design document (FastAPI + SQLAlchemy backend, React + TypeScript frontend, Groq for the LLM).

- **Forecast** cash at 30/60/90 days in base, stressed and severe scenarios; crisis date, funding gap and the invoices driving it.
- **Data**: CSV upload (invoices, bank statement) and Zoho Books (OAuth). Tally and Account Aggregator are planned (see below).
- **Financing**: curated provider registry, hard filters plus weighted score, source-backed rationale, "no suitable provider" when nothing fits, annualised cost calculator.
- **Approvals**: the agent only drafts. Nothing is sent without an approval record, and every approval is logged.
- LinkedIn is never fetched or scraped. Only company-page URLs from search results are stored as references.

## Run it (no virtual environment steps)

Requirements: Python 3.10+ and Node 20+.

```bash
# 1. configure
cp .env.example .env          # then set APP_SECRET and TOKEN_ENCRYPTION_KEY (command inside the file)

# 2. backend (terminal 1), from this folder
pip install -r requirements.txt
uvicorn app.api.main:app --reload --port 8000

# 3. frontend (terminal 2)
cd frontend
npm install
npm run dev                   # http://localhost:5173
```

Open http://localhost:5173, create a workspace, then **Data → Try with sample data**, then **Overview → Run forecast**.

Single-process alternative: `cd frontend && npm run build`, set `FRONTEND_URL=http://localhost:8000` in `.env`, run only uvicorn, and open http://localhost:8000.

Tests (no extra packages needed): `python -m unittest discover -s tests -v`

## What is verified and what is not

I wrote this in a sandbox with no access to PyPI or npm, so the pieces were verified differently.

| Area | Status |
|---|---|
| Forecast engine, CSV import, costing, provider matching, evidence rules, approval gate, Zoho client logic (against a fake transport), auth/tokens/encryption | **54 automated tests pass** (`tests/`), including the hand-computed reference case from the design doc |
| Frontend | Bundled with esbuild and exercised in headless Chromium against a stub API: all five pages, dark and light, mobile layout, no console errors. `npm install` / `vite build` and `tsc` were **not** run |
| FastAPI routes, SQLAlchemy models, background jobs | Written and syntax/name-checked, **never executed** (FastAPI and SQLAlchemy could not be installed). Expect to fix small issues on first run |
| Zoho OAuth and sync against the real service | **Not tested** (needs your credentials). Field names for invoices are confirmed from Zoho's docs; scope names, data-centre domains and pagination fields are from convention and should be checked |
| Groq extraction/explanations, Serper/Tavily search, SMTP sending | **Not tested live** (need keys). Logic is covered by tests with fakes: a fact is kept only if its supporting quote appears verbatim on the page, otherwise it stays "unverified" |
| Dockerfile / docker-compose | **Untested** |

## Before real customers use it

These cannot be done in code alone.

1. **Provider registry**: three providers have no website filled in (DTX, Stride Ventures, StrideOne). Confirm every URL, then let the verifier run. The matcher only trusts verified facts; unverified ones are shown as "verify".
2. **Vendor facts to confirm on vendor pages**: Zoho rate limits, Xero/Intuit API pricing, Account Aggregator per-fetch pricing (the design doc's figures come from secondary sources).
3. **Account Aggregator**: needs a technical service partner (Setu, Finvu, Onemoney) and certification. Not built.
4. **Tally**: needs a small local bridge. Not built.
5. **Legal review** before launch (RBI digital-lending rules if it can resemble a loan marketplace; DPDP Rules obligations apply from 14 May 2027). The UI states the ranking is informational.
6. **Production hardening not included**: database migrations (tables are created with `create_all`), email verification and password reset, rate limiting, monitoring, backups. Use PostgreSQL and HTTPS in production.
7. **Privacy**: customer names are masked before text is sent to the LLM. Review what else you are comfortable sending to a hosted model.

## Layout

```
app/
  api/main.py          REST API (design doc section 8)
  services/forecast.py deterministic forecast engine (section 4)
  services/csv_import.py, zoho.py, store.py   data layer (sections 2-3)
  services/providers.py, discovery.py, llm.py registry, verification, matching (sections 5-6)
  services/costing.py  annualised cost, gap reduction, repayment risk (section 7)
  services/actions.py  drafts and the approval gate
  models/db.py, db.py, auth.py, security.py, config.py
frontend/              Vite + React + TypeScript UI
tests/                 unittest suite
```

Forecast tuning (`app/config.py`): `min_history` (3), default delay prior, `severe_extra_days` (15), `overdue_grace_days` (7). Match weights default to 0.4 / 0.2 / 0.2 / 0.2 and live in `providers.Weights`; they should be calibrated against known cases.
