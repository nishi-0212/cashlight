# 💸 Cashlight: Cash Flow Crisis Prevention & Bridge Financing Discovery Agent

![Python](https://img.shields.io/badge/Python-blue?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-20232A?logo=react&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&logoColor=white)
![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-D71F00?logo=sqlalchemy&logoColor=white)
![Groq](https://img.shields.io/badge/Groq-f55036)

Forecasts cash-flow gaps before they happen and helps find suitable bridge financing. FastAPI + SQLAlchemy backend, React + TypeScript frontend, Groq for the LLM.

---

## ✨ Features

- **Forecast** cash at 30/60/90 days in base, stressed and severe scenarios; crisis date, funding gap and the invoices driving it.
- **Data**: CSV upload (invoices, bank statement) and Zoho Books (OAuth). Tally and Account Aggregator are planned.
- **Financing**: curated provider registry, hard filters plus weighted score, source-backed rationale, "no suitable provider" when nothing fits, annualised cost calculator.
- **Approvals**: the agent only drafts. Nothing is sent without an approval record, and every approval is logged.
- LinkedIn is never fetched or scraped. Only company-page URLs from search results are stored as references.

---

## 📁 Project Structure

```
app/
  api/main.py          REST API
  services/forecast.py deterministic forecast engine
  services/csv_import.py, zoho.py, store.py   data layer
  services/providers.py, discovery.py, llm.py registry, verification, matching
  services/costing.py  annualised cost, gap reduction, repayment risk
  services/actions.py  drafts and the approval gate
  models/db.py, db.py, auth.py, security.py, config.py
frontend/              Vite + React + TypeScript UI
tests/                 unittest suite
```

Forecast tuning (`app/config.py`): `min_history` (3), default delay prior, `severe_extra_days` (15), `overdue_grace_days` (7). Match weights default to 0.4 / 0.2 / 0.2 / 0.2 and live in `providers.Weights`; they should be calibrated against known cases.

---

## 🚀 Run Locally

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

---

## ✅ Testing

```bash
python -m unittest discover -s tests -v
```

The **62 automated tests** cover the forecast engine, CSV import, costing, provider matching, evidence rules, the approval gate, the Zoho client and auth.

---

## 🔧 Tech Stack

### 🧩 Languages
![Python](https://img.shields.io/badge/Python-blue?logo=python&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&logoColor=white)

### ⚙️ Backend
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Uvicorn](https://img.shields.io/badge/Uvicorn-499848)
![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-D71F00?logo=sqlalchemy&logoColor=white)
![Pydantic](https://img.shields.io/badge/Pydantic-E92063?logo=pydantic&logoColor=white)

### 🎨 Frontend
![React](https://img.shields.io/badge/React-20232A?logo=react&logoColor=white)
![Vite](https://img.shields.io/badge/Vite-646CFF?logo=vite&logoColor=white)

### 🧠 AI & LLMs
![Groq](https://img.shields.io/badge/Groq-f55036)

### 📊 Data & Storage
![Pandas](https://img.shields.io/badge/Pandas-purple?logo=pandas&logoColor=white)
![NumPy](https://img.shields.io/badge/NumPy-013243?logo=numpy&logoColor=white)
![Zoho Books](https://img.shields.io/badge/Zoho%20Books-red?logo=zoho&logoColor=white)

### 🧰 Tools & Deployment
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)
![Render](https://img.shields.io/badge/Render-46E3B7?logo=render&logoColor=white)

---

## 🗺️ Roadmap

- **Provider registry**: add the remaining provider websites
- **Account Aggregator** integration through a technical service partner
- **Tally** integration through a local bridge
- **Compliance review** (RBI digital lending, DPDP Rules) before a commercial launch
- **Production hardening**: database migrations, email verification, password reset, rate limiting, monitoring and backups
