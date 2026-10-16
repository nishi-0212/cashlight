"""FastAPI application (doc section 8). Every endpoint except health/sample/auth is scoped to the
authenticated organisation. Forecast and discovery runs are asynchronous: POST returns a run id and the
client polls GET until status is 'done'."""
from __future__ import annotations

import datetime as dt
import os
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, TimeoutError, as_completed
from pathlib import Path

import pandas as pd
from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import auth
from app.config import get_settings
from app.db import get_session, init_db, session_scope
from app.models.db import (
    AuditLog, Connection, Customer, DiscoveryRun, DraftAction, ForecastPoint, ForecastRun, Invoice, Liability, Organisation,
    Provider, ProviderEvidence, User, Payment, BankTxn,
)
from app.security import TokenCipher
from app.services import actions as act
from app.services import costing, csv_import, discovery, llm, store
from app.services.providers import Evidence, Profile, UNVERIFIED, rank
from app.services.sample import make_sample_invoices_csv
from app.services.zoho import ZohoClient

settings = get_settings()
app = FastAPI(title="Cash Flow Crisis & Bridge Financing Agent", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=[o.strip().rstrip("/") for o in os.getenv("ALLOWED_ORIGINS", os.getenv("CORS_ORIGINS", "http://localhost:5173")).split(",") if o.strip()],
                   allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


@app.on_event("startup")
def _startup() -> None:
    init_db()


# --------------------------------------------------------------------------- auth plumbing

class Ctx:
    def __init__(self, user: User, org: Organisation):
        self.user, self.org = user, org


def current(authorization: str | None = Header(default=None), s: Session = Depends(get_session)) -> Ctx:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Not signed in.")
    try:
        data = auth.parse_token(authorization[7:])
    except PermissionError as e:
        raise HTTPException(401, str(e))
    user, org = s.get(User, data["u"]), s.get(Organisation, data["o"])
    if not user or not org or user.org_id != org.id:
        raise HTTPException(401, "Account not found.")
    return Ctx(user, org)


def audit(s: Session, ctx: Ctx, action: str, **detail) -> None:
    s.add(AuditLog(org_id=ctx.org.id, actor=ctx.user.email, action=action, detail=detail))


def org_json(o: Organisation) -> dict:
    return {"id": o.id, "name": o.name, "currency": o.currency, "country": o.country,
            "min_cash_buffer": o.min_cash_buffer, "opening_cash": o.opening_cash}


# --------------------------------------------------------------------------- public

@app.get("/api/health")
def health():
    return {"ok": True, "groq": bool(os.getenv("GROQ_API_KEY")), "search": bool(os.getenv("SERPER_API_KEY") or os.getenv("TAVILY_API_KEY")),
            "zoho": bool(settings.zoho_client_id), "smtp": bool(os.getenv("SMTP_HOST"))}


@app.get("/api/sample/invoices.csv", response_class=PlainTextResponse)
def sample_csv():
    return PlainTextResponse(make_sample_invoices_csv(), media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="sample-invoices.csv"'})


class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    org_name: str = Field(min_length=1, max_length=200)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


@app.post("/api/auth/signup")
def signup(body: SignupIn, s: Session = Depends(get_session)):
    email = body.email.lower()
    if s.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "An account with this email already exists.")
    org = Organisation(name=body.org_name)
    s.add(org); s.flush()
    user = User(org_id=org.id, email=email, password_hash=auth.hash_password(body.password))
    s.add(user); s.flush()
    return {"token": auth.make_token(user.id, org.id), "email": email, "org": org_json(org)}


@app.post("/api/auth/login")
def login(body: LoginIn, s: Session = Depends(get_session)):
    user = s.scalar(select(User).where(User.email == body.email.lower()))
    if not user or not auth.verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Incorrect email or password.")
    return {"token": auth.make_token(user.id, user.org_id), "email": user.email, "org": org_json(s.get(Organisation, user.org_id))}


# --------------------------------------------------------------------------- organisation

class OrgIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    min_cash_buffer: float | None = Field(default=None, ge=0)
    opening_cash: float | None = None


@app.get("/api/me")
def me(ctx: Ctx = Depends(current)):
    return {"email": ctx.user.email, "org": org_json(ctx.org)}


@app.patch("/api/org")
def update_org(body: OrgIn, ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    org = s.get(Organisation, ctx.org.id)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(org, k, v)
    audit(s, ctx, "org.update", **body.model_dump(exclude_none=True))
    return org_json(org)


# --------------------------------------------------------------------------- data connections

@app.get("/api/connections")
def list_connections(ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    conns = s.scalars(select(Connection).where(Connection.org_id == ctx.org.id)).all()
    n_inv = len(s.scalars(select(Invoice.id).where(Invoice.org_id == ctx.org.id)).all())
    return {
        "connections": [{"id": c.id, "source": c.source, "external_org_id": c.external_org_id,
                         "last_sync_at": c.last_sync_at.isoformat() if c.last_sync_at else None} for c in conns],
        "invoice_count": n_inv,
        "zoho_configured": bool(settings.zoho_client_id and settings.zoho_client_secret),
    }


def _csv_connection(s: Session, org_id: str) -> Connection:
    c = s.scalar(select(Connection).where(Connection.org_id == org_id, Connection.source == "csv"))
    if not c:
        c = Connection(org_id=org_id, source="csv")
        s.add(c); s.flush()
    return c


@app.post("/api/connections/csv")
async def upload_csv(kind: str = Form(...), file: UploadFile = File(...), ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    if kind not in ("invoices", "bank"):
        raise HTTPException(400, "kind must be 'invoices' or 'bank'.")
    content = await file.read()
    if len(content) > 10_000_000:
        raise HTTPException(413, "File is larger than 10 MB.")
    try:
        res = csv_import.import_invoices(content) if kind == "invoices" else csv_import.import_bank_statement(content)
    except ValueError as e:
        raise HTTPException(422, str(e))
    stats = store.upsert_invoices(s, ctx.org.id, "csv", res.rows) if kind == "invoices" else store.upsert_bank(s, ctx.org.id, "csv", res.rows)
    conn = _csv_connection(s, ctx.org.id)
    conn.last_sync_at = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    audit(s, ctx, f"csv.import.{kind}", rows=len(res.rows), errors=len(res.errors), filename=file.filename)
    return {"imported": len(res.rows), **stats, "errors": res.errors[:50], "error_count": len(res.errors)}


def _zoho() -> ZohoClient:
    if not (settings.zoho_client_id and settings.zoho_client_secret):
        raise HTTPException(503, "Zoho Books is not configured on this server (set ZOHO_CLIENT_ID and ZOHO_CLIENT_SECRET).")
    return ZohoClient(client_id=settings.zoho_client_id, client_secret=settings.zoho_client_secret,
                      redirect_uri=settings.zoho_redirect_uri, dc=settings.zoho_dc)


@app.post("/api/connections/zoho/oauth/start")
def zoho_start(ctx: Ctx = Depends(current)):
    state = auth.make_token(ctx.user.id, ctx.org.id, ttl_seconds=600)
    return {"url": _zoho().authorize_url(state)}


@app.get("/api/connections/zoho/oauth/callback")
def zoho_callback(code: str, state: str, s: Session = Depends(get_session)):
    front = os.getenv("FRONTEND_URL", "http://localhost:5173")
    try:
        data = auth.parse_token(state)
    except PermissionError:
        return RedirectResponse(f"{front}/#/data?zoho=error")
    client = _zoho()
    try:
        res = client.exchange_code(code)
        orgs = client.list_organizations()
    except Exception:
        traceback.print_exc()
        return RedirectResponse(f"{front}/#/data?zoho=error")
    if not orgs:
        return RedirectResponse(f"{front}/#/data?zoho=error")
    cipher = TokenCipher(settings.token_encryption_key)
    conn = s.scalar(select(Connection).where(Connection.org_id == data["o"], Connection.source == "zoho"))
    if not conn:
        conn = Connection(org_id=data["o"], source="zoho")
        s.add(conn)
    conn.external_org_id = str(orgs[0]["organization_id"])
    conn.encrypted_refresh_token = cipher.encrypt(res["refresh_token"])
    s.add(AuditLog(org_id=data["o"], actor=data["u"], action="zoho.connected", detail={"organization": orgs[0].get("name")}))
    return RedirectResponse(f"{front}/#/data?zoho=connected")


@app.post("/api/connections/{conn_id}/sync")
def sync_connection(conn_id: str, ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    conn = s.get(Connection, conn_id)
    if not conn or conn.org_id != ctx.org.id:
        raise HTTPException(404, "Connection not found.")
    if conn.source != "zoho":
        raise HTTPException(400, "Only Zoho Books connections can be synced. Re-upload a CSV to refresh CSV data.")
    client = _zoho()
    try:
        client.use_refresh_token(TokenCipher(settings.token_encryption_key).decrypt(conn.encrypted_refresh_token))
        df = client.fetch_invoices(conn.external_org_id)
    except Exception as e:
        raise HTTPException(502, f"Zoho sync failed: {e}")
    stats = store.upsert_invoices(s, ctx.org.id, "zoho", df)
    conn.last_sync_at = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    audit(s, ctx, "zoho.sync", **stats)
    return {"fetched": len(df), **stats}


# --------------------------------------------------------------------------- invoices and obligations

@app.get("/api/invoices")
def list_invoices(status: str | None = None, ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    q = select(Invoice, Customer.name).join(Customer, Customer.id == Invoice.customer_id).where(Invoice.org_id == ctx.org.id)
    if status:
        q = q.where(Invoice.status == status)
    rows = s.execute(q.order_by(Invoice.due_date)).all()
    today = dt.date.today()
    return [{"id": i.id, "number": i.number, "customer": name, "due_date": i.due_date.isoformat(), "amount": i.amount,
             "balance": i.balance, "status": i.status, "days_overdue": max((today - i.due_date).days, 0) if i.status == "open" else 0}
            for i, name in rows]


def _clear_org_data(s: Session, oid: str, *, obligations: bool, forecasts: bool) -> dict:
    """Remove an organisation's inputs (invoices, payments, customers, bank rows, optionally obligations) and,
    optionally, every forecast with its financing searches and unsent drafts. Other organisations are untouched."""
    counts: dict = {}
    if forecasts:
        run_ids = list(s.scalars(select(ForecastRun.id).where(ForecastRun.org_id == oid)).all())
        for pt in (s.scalars(select(ForecastPoint).where(ForecastPoint.run_id.in_(run_ids))).all() if run_ids else []):
            s.delete(pt)
        for r in s.scalars(select(ForecastRun).where(ForecastRun.org_id == oid)).all():
            s.delete(r)
        for d in s.scalars(select(DiscoveryRun).where(DiscoveryRun.org_id == oid)).all():
            s.delete(d)
        drafts = [d for d in s.scalars(select(DraftAction).where(DraftAction.org_id == oid)).all() if d.status != "sent"]
        for d in drafts:
            s.delete(d)
        s.flush()
        counts["forecasts"], counts["drafts"] = len(run_ids), len(drafts)
    for model, key in ((Payment, "payments"), (BankTxn, "bank_rows"), (Invoice, "invoices"), (Customer, "customers")) + (((Liability, "obligations"),) if obligations else ()):
        rows = s.scalars(select(model).where(model.org_id == oid)).all()
        for r in rows:
            s.delete(r)
        s.flush()  # children before parents, so foreign keys are never violated
        counts[key] = len(rows)
    return counts


@app.delete("/api/data")
def clear_data(obligations: bool = True, forecasts: bool = True, ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    """Start over with an empty workspace. Cash and minimum-buffer settings stay."""
    counts = _clear_org_data(s, ctx.org.id, obligations=obligations, forecasts=forecasts)
    audit(s, ctx, "data.clear", **counts)
    return {"ok": True, "removed": counts}


class LiabilityIn(BaseModel):
    type: str = Field(pattern="^(payroll|rent|tax|loan|other)$")
    description: str = Field(default="", max_length=300)
    amount: float = Field(gt=0)
    due_date: dt.date
    deferrable: bool = False


def _lib_json(l: Liability) -> dict:
    return {"id": l.id, "type": l.type, "description": l.description, "amount": l.amount, "due_date": l.due_date.isoformat(), "deferrable": l.deferrable}


@app.get("/api/liabilities")
def list_liabilities(ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    return [_lib_json(l) for l in s.scalars(select(Liability).where(Liability.org_id == ctx.org.id).order_by(Liability.due_date)).all()]


@app.post("/api/liabilities")
def add_liability(body: LiabilityIn, ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    l = Liability(org_id=ctx.org.id, **body.model_dump())
    s.add(l); s.flush()
    audit(s, ctx, "liability.add", type=body.type, amount=body.amount)
    return _lib_json(l)


@app.delete("/api/liabilities/{lid}")
def delete_liability(lid: str, ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    l = s.get(Liability, lid)
    if not l or l.org_id != ctx.org.id:
        raise HTTPException(404, "Not found.")
    s.delete(l)
    return {"ok": True}


# --------------------------------------------------------------------------- forecast

class ForecastIn(BaseModel):
    horizon: int = Field(default=90, ge=30, le=90)


def _run_json(r: ForecastRun) -> dict:
    return {"id": r.id, "status": r.status, "run_at": r.run_at.isoformat() if r.run_at else None, "as_of": r.as_of.isoformat(),
            "horizon": r.horizon, "result": r.result}


def _forecast_job(run_id: str) -> None:
    with session_scope() as s:
        run = s.get(ForecastRun, run_id)
        try:
            store.execute_forecast(s, run)
        except Exception as e:
            traceback.print_exc()
            run.status, run.result = "failed", {"error": str(e)}


@app.post("/api/forecast/runs")
def start_forecast(body: ForecastIn, bg: BackgroundTasks, ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    if not s.scalar(select(Invoice.id).where(Invoice.org_id == ctx.org.id)):
        raise HTTPException(422, "No invoices yet. Upload a CSV or connect Zoho Books first.")
    run = ForecastRun(org_id=ctx.org.id, as_of=dt.date.today(), horizon=body.horizon, status="pending", params=body.model_dump())
    s.add(run); s.flush()
    s.commit()  # make the run visible to the background task
    bg.add_task(_forecast_job, run.id)
    audit(s, ctx, "forecast.start", horizon=body.horizon)
    return {"id": run.id, "status": "pending"}


@app.get("/api/forecast/runs/{run_id}")
def get_forecast(run_id: str, ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    run = s.get(ForecastRun, run_id)
    if not run or run.org_id != ctx.org.id:
        raise HTTPException(404, "Run not found.")
    return _run_json(run)


@app.get("/api/forecast/latest")
def latest_forecast(ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    run = s.scalar(select(ForecastRun).where(ForecastRun.org_id == ctx.org.id, ForecastRun.status == "done").order_by(ForecastRun.run_at.desc()))
    return _run_json(run) if run else None


def _inr(n: float) -> str:
    """Indian digit grouping, e.g. 520000 -> 5,20,000."""
    n = int(round(n)); sign = "-" if n < 0 else ""; d = str(abs(n))
    if len(d) > 3:
        head, tail = d[:-3], d[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:]); head = head[:-2]
        if head:
            parts.insert(0, head)
        d = ",".join(parts + [tail])
    return f"{sign}\u20b9{d}"


def _scn(res: dict, name: str, key: str = "90") -> dict:
    sc = res["scenarios"][name]
    return sc.get(key) or sc.get("90") or next(iter(sc.values()))


def _plain_explanation(res: dict, key: str = "90") -> str:
    """Deterministic explanation (used when no LLM is configured or it fails). Uses only numbers from the run."""
    lines = []
    for name in ("base", "stressed", "severe"):
        h = _scn(res, name, key)
        if h["crisis_date"]:
            lines.append(f"In the {name} case, cash falls below your minimum of {_inr(res['buffer'])} on {h['crisis_date']}, a shortfall of up to {_inr(h['funding_gap'])}.")
        else:
            lines.append(f"In the {name} case, cash stays above your minimum of {_inr(res['buffer'])}.")
    waiting = ", ".join(f"{i.get('customer') or 'a customer'} ({_inr(i['balance'])})" for i in _top_waiting(res, key))
    tail = f"The forecast is waiting on payments from {waiting}. " if waiting else ""
    return " ".join(lines[:2]) + " " + lines[2] + "\n\n" + tail + f"Confidence is {res['confidence']}: {res['history_covered_share']*100:.0f}% of open receivables belong to customers with enough payment history."


def _top_waiting(res: dict, key: str = "90", n: int = 3) -> list[dict]:
    inv = list(_scn(res, "stressed", key).get("driving_invoices") or _scn(res, "base", key).get("driving_invoices") or [])
    return sorted(inv, key=lambda i: -i["balance"])[:n]


def build_brief(res: dict, key: str = "90") -> dict:
    """What the language model gets to see: a few short facts, amounts pre-formatted, no ids."""
    brief: dict = {"minimum_cash_buffer": _inr(res["buffer"]), "cash_today": _inr(res["opening_cash"]), "confidence": res["confidence"],
                   "share_of_receivables_with_payment_history": f"{res['history_covered_share']*100:.0f}%", "cases": {}}
    for name in ("base", "stressed", "severe"):
        h = _scn(res, name, key)
        brief["cases"][name] = (f"falls below the buffer on {h['crisis_date']} (day {h['crisis_day']}), shortfall up to {_inr(h['funding_gap'])}"
                                if h["crisis_date"] else "stays above the buffer")
    brief["waiting_on"] = [{"customer": i.get("customer") or "a customer", "amount": _inr(i["balance"]), "expected_in_days": i["expected_day"]} for i in _top_waiting(res, key)]
    return brief


@app.post("/api/forecast/runs/{run_id}/explain")
def explain_forecast(run_id: str, refresh: bool = False, ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    run = s.get(ForecastRun, run_id)
    if not run or run.org_id != ctx.org.id or run.status != "done":
        raise HTTPException(404, "Completed run not found.")
    res = run.result
    cached = (res or {}).get("explanation")
    if cached and not refresh:
        return cached
    out = None
    if os.getenv("GROQ_API_KEY"):
        try:
            text = llm.explain_gap(build_brief(res), llm.Masker(list(store.customer_names(s, ctx.org.id).values())))
            if text and "\u20b9" in text:
                out = {"text": text, "source": "llm"}
        except Exception:
            traceback.print_exc()
    out = out or {"text": _plain_explanation(res), "source": "template"}
    run.result = {**res, "explanation": out}  # saved with the run, so it is still there after a reload
    return out


@app.get("/api/forecast/runs")
def list_forecasts(limit: int = 20, ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    """Recent forecast runs, newest first, each with a one-line outcome so the list is useful without opening them."""
    rows = s.scalars(select(ForecastRun).where(ForecastRun.org_id == ctx.org.id).order_by(ForecastRun.run_at.desc()).limit(max(1, min(limit, 50)))).all()
    out = []
    for r in rows:
        item = {"id": r.id, "status": r.status, "run_at": r.run_at.isoformat() if r.run_at else None, "as_of": r.as_of.isoformat(), "horizon": r.horizon}
        if r.status == "done" and r.result:
            item["confidence"] = r.result.get("confidence")
            item["cases"] = {n: {"crisis_date": _scn(r.result, n)["crisis_date"], "funding_gap": _scn(r.result, n)["funding_gap"]} for n in ("base", "stressed", "severe")}
        elif r.status == "failed":
            item["error"] = (r.result or {}).get("error")
        out.append(item)
    return out


@app.delete("/api/forecast/runs/{run_id}")
def delete_forecast(run_id: str, with_data: bool = False, ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    """Delete a forecast together with what was derived from it: its financing search and its unsent drafts.
    Invoices and obligations are shared by every forecast, so they go only when `with_data` is set."""
    run = s.get(ForecastRun, run_id)
    if not run or run.org_id != ctx.org.id:
        raise HTTPException(404, "Run not found.")
    oid = ctx.org.id
    for pt in s.scalars(select(ForecastPoint).where(ForecastPoint.run_id == run.id)).all():
        s.delete(pt)
    for d in s.scalars(select(DiscoveryRun).where(DiscoveryRun.org_id == oid)).all():
        if (d.requirement or {}).get("forecast_run_id") == run_id:
            s.delete(d)
    for dr in s.scalars(select(DraftAction).where(DraftAction.org_id == oid, DraftAction.forecast_run_id == run_id)).all():
        if dr.status != "sent":
            s.delete(dr)
    s.delete(run)
    s.flush()
    counts = _clear_org_data(s, oid, obligations=True, forecasts=True) if with_data else {}
    audit(s, ctx, "forecast.delete", run_id=run_id, with_data=with_data, **counts)
    return {"ok": True, "removed": counts}


# --------------------------------------------------------------------------- financing discovery

class DiscoveryIn(BaseModel):
    amount_needed: float = Field(gt=0)
    needed_within_days: int = Field(default=30, ge=1, le=365)
    is_msme: bool = True
    vc_backed: bool = False
    has_invoices_on_large_buyers: bool = False
    entity_type: str = "company"
    force: bool = False  # re-read provider sites even if checked recently
    forecast_run_id: str | None = None  # the forecast this search belongs to, so it can be shown again later


def _evidence_for(s: Session, provider: Provider) -> list[Evidence]:
    rows = s.scalars(select(ProviderEvidence).where(ProviderEvidence.provider_id == provider.id)).all()
    out = []
    for r in rows:
        v = (r.value or {}).get("v")
        out.append(Evidence(r.field, v, r.source_url, r.retrieved_at, r.level) if r.level != UNVERIFIED else Evidence(r.field, None, None, None, UNVERIFIED))
    return out


MAX_PARALLEL = 6                         # provider sites are fetched and read concurrently
JOB_BUDGET_SECONDS = 90                  # stop waiting for slow sites after this long; rank with what we have


def _freshness(rows: list[ProviderEvidence], now: dt.datetime) -> str:
    return discovery.freshness([(r.retrieved_at, r.level) for r in rows], now)


def _store_evidence(s: Session, provider: Provider, evs: list[Evidence], now: dt.datetime) -> int:
    for old in s.scalars(select(ProviderEvidence).where(ProviderEvidence.provider_id == provider.id)).all():
        s.delete(old)
    kept = 0
    for e in evs:
        # retrieved_at doubles as the "last attempted" time, so empty attempts are not repeated on every run
        s.add(ProviderEvidence(provider_id=provider.id, field=e.field, value={"v": e.value}, source_url=e.source_url, retrieved_at=now, level=e.level))
        kept += e.level != UNVERIFIED
    return kept


def _publish(s: Session, run: DiscoveryRun, providers: list[Provider], notes: list[str], progress: list[dict], candidates: list[dict], status: str) -> None:
    """Rank with the evidence stored so far and save it, so the UI can show results while checks continue."""
    req = run.requirement
    profile = Profile(amount_needed=req["amount_needed"], needed_within_days=req["needed_within_days"], is_msme=req["is_msme"],
                      vc_backed=req["vc_backed"], has_invoices_on_large_buyers=req["has_invoices_on_large_buyers"], entity_type=req["entity_type"])
    dicts = [{"name": p.name, "type": p.type, "website": p.website, "linkedin_url": p.linkedin_url} for p in providers]
    res = rank(dicts, {p.name: _evidence_for(s, p) for p in providers}, profile)
    run.result = {
        "message": res["message"], "notes": notes, "progress": progress,
        "ranked": [{**m.provider, "score": m.score, "components": m.components, "needs_check": m.needs_check, "rationale": m.rationale} for m in res["ranked"]],
        "rejected": [{**m.provider, "reasons": m.rejected_because} for m in res["rejected"]],
        "candidates_to_review": candidates,
    }
    run.status = status
    s.commit()


def _search_candidates() -> list[dict] | None:
    try:
        search = discovery.default_search()
    except RuntimeError:
        return None  # no search key configured
    return discovery.discover_candidates(search, set())


def _discovery_job(run_id: str) -> None:
    with session_scope() as s:
        run = s.get(DiscoveryRun, run_id)
        try:
            force = bool(run.requirement.get("force"))
            now = dt.datetime.utcnow()
            have_llm = bool(os.getenv("GROQ_API_KEY"))
            notes: list[str] = []
            if not have_llm:
                notes.append("Provider websites were not read because GROQ_API_KEY is not set. Matches use registry rules only and every fact is marked as unconfirmed.")
            providers = list(s.scalars(select(Provider).where(Provider.reviewed == True)).all())  # noqa: E712
            known = {discovery._host(p.website) for p in providers if p.website}
            existing_names = {p.name for p in s.scalars(select(Provider)).all()}

            progress: list[dict] = []
            todo: list[Provider] = []
            for p in providers:
                rows = list(s.scalars(select(ProviderEvidence).where(ProviderEvidence.provider_id == p.id)).all())
                fresh = _freshness(rows, now)
                if not p.website:
                    st, note = "skipped", "No website in the registry yet"
                elif not have_llm:
                    st, note = "skipped", "Needs a Groq key to read the site"
                elif fresh in ("verified", "tried") and not force:
                    st, note = "cached", "Checked recently"
                else:
                    st, note = "checking", "Reading the official site"
                    todo.append(p)
                progress.append({"name": p.name, "state": st, "note": note})
            candidates = [{"name": p.name, "website": p.website} for p in s.scalars(select(Provider).where(Provider.reviewed == False)).all()  # noqa: E712
                          if p.website and discovery.looks_like_provider(p.website)]  # older runs stored article pages too
            by_name = {p.name: p for p in providers}
            item = {x["name"]: x for x in progress}

            _publish(s, run, providers, notes, progress, candidates, "pending")  # instant first answer from cached evidence

            if True:
                ex = ThreadPoolExecutor(max_workers=MAX_PARALLEL)
                futs = {ex.submit(discovery.verify_provider, {"name": p.name, "website": p.website}): p.name for p in todo}
                search_fut = ex.submit(_search_candidates)
                deadline = time.monotonic() + JOB_BUDGET_SECONDS
                pending = set(futs) | {search_fut}
                try:
                    for fut in as_completed(list(pending), timeout=max(deadline - time.monotonic(), 1)):
                        if fut is search_fut:
                            found = None
                            try:
                                found = fut.result()
                            except Exception:
                                traceback.print_exc()
                            for c in found or []:
                                if c["name"] not in existing_names and discovery._host(c["website"]) not in known and discovery.looks_like_provider(c["website"]):
                                    existing_names.add(c["name"])
                                    known.add(discovery._host(c["website"]))
                                    s.add(Provider(name=c["name"], type="unreviewed", website=c["website"], reviewed=False))
                                    candidates.append({"name": c["name"], "website": c["website"]})
                            continue
                        name = futs[fut]
                        try:
                            n = _store_evidence(s, by_name[name], fut.result(), dt.datetime.utcnow())
                            item[name].update(state="verified" if n else "unverified",
                                              note=f"{n} fact{'s' if n != 1 else ''} confirmed on the site" if n else "Nothing could be confirmed on the site")
                        except PermissionError:
                            item[name].update(state="skipped", note="Not fetched (terms of use)")
                        except Exception as e:
                            traceback.print_exc()
                            item[name].update(state="failed", note=f"Could not check ({type(e).__name__})")
                        _publish(s, run, providers, notes, progress, candidates, "pending")
                except TimeoutError:
                    for x in progress:
                        if x["state"] == "checking":
                            x.update(state="timeout", note="Site was too slow; try again later")
                finally:
                    ex.shutdown(wait=False, cancel_futures=True)

            _publish(s, run, providers, notes, progress, candidates, "done")
        except Exception as e:
            traceback.print_exc()
            run.status, run.result = "failed", {"error": str(e)}


@app.post("/api/discovery/runs")
def start_discovery(body: DiscoveryIn, bg: BackgroundTasks, ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    run = DiscoveryRun(org_id=ctx.org.id, requirement=body.model_dump(), status="pending")
    s.add(run); s.flush()
    s.commit()
    bg.add_task(_discovery_job, run.id)
    audit(s, ctx, "discovery.start", amount=body.amount_needed)
    return {"id": run.id, "status": "pending"}


@app.get("/api/discovery/runs/{run_id}/providers")
def get_discovery(run_id: str, ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    run = s.get(DiscoveryRun, run_id)
    if not run or run.org_id != ctx.org.id:
        raise HTTPException(404, "Run not found.")
    return {"id": run.id, "status": run.status, "requirement": run.requirement, "result": run.result}


@app.get("/api/discovery/latest")
def latest_discovery(forecast_run_id: str | None = None, ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    """The most recent financing search for a forecast (or the most recent overall when no forecast is given).
    Returns {} when there is none, so the page can start empty."""
    rows = s.scalars(select(DiscoveryRun).where(DiscoveryRun.org_id == ctx.org.id).order_by(DiscoveryRun.run_at.desc())).all()
    for run in rows:
        if forecast_run_id is None or (run.requirement or {}).get("forecast_run_id") == forecast_run_id:
            return {"id": run.id, "status": run.status, "requirement": run.requirement, "result": run.result}
    return {}


class CostIn(BaseModel):
    invoice_value: float = Field(gt=0)
    advance_rate: float = Field(gt=0, le=1)
    days: int = Field(gt=0, le=365)
    fees: float = Field(default=0, ge=0)


@app.post("/api/costing/invoice-discounting")
def cost_calc(body: CostIn, ctx: Ctx = Depends(current)):
    return costing.invoice_discounting_cost(body.invoice_value, body.advance_rate, body.days, body.fees)


class GapIn(BaseModel):
    gap: float = Field(gt=0)
    collectible_early: float = Field(default=0, ge=0)
    deferrable: float = Field(default=0, ge=0)


@app.post("/api/costing/reduce-gap")
def reduce_gap(body: GapIn, ctx: Ctx = Depends(current)):
    p = costing.reduce_gap(body.gap, collectible_early=body.collectible_early, deferrable=body.deferrable)
    return p.__dict__


# --------------------------------------------------------------------------- draft actions and approval

class DraftIn(BaseModel):
    kind: str = Field(pattern="^(collection_reminder|financing_enquiry)$")
    invoice_id: str | None = None
    provider_name: str | None = None
    amount_needed: float | None = None
    to: str | None = None
    forecast_run_id: str | None = None


def _draft_json(d: DraftAction) -> dict:
    return {"id": d.id, "type": d.type, "to": d.to, "subject": d.subject, "body": d.body, "status": d.status,
            "approved_by": d.approved_by, "approved_at": d.approved_at.isoformat() if d.approved_at else None,
            "created_at": d.created_at.isoformat() if d.created_at else None}


@app.post("/api/actions/draft")
def create_draft(body: DraftIn, ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    org = ctx.org
    # Drafts are fixed templates filled with exact figures. A language model is not used here: it previously
    # produced markdown, masked placeholder names and wrong tenses ("was due" for an invoice not yet due).
    if body.kind == "collection_reminder":
        inv = s.get(Invoice, body.invoice_id) if body.invoice_id else None
        if not inv or inv.org_id != org.id:
            raise HTTPException(404, "Invoice not found.")
        cust = s.get(Customer, inv.customer_id)
        due = f"{inv.due_date.day} {inv.due_date:%b %Y}"
        amt = _inr(inv.balance)
        if inv.due_date >= dt.date.today():
            subject = f"Upcoming payment: invoice {inv.number}, due {due}"
            line = f"This is a friendly reminder that invoice {inv.number} for {amt} falls due on {due}."
        else:
            subject = f"Payment overdue: invoice {inv.number}, was due {due}"
            line = f"Our records show that invoice {inv.number} for {amt}, due on {due}, is still outstanding."
        body_text = (f"Dear {cust.name} team,\n\n{line}\n\n"
                     "Please let us know the expected payment date, or share the remittance details if it has already been paid.\n\n"
                     f"Thank you,\n{org.name}")
    else:
        if not body.provider_name or not body.amount_needed:
            raise HTTPException(422, "provider_name and amount_needed are required.")
        subject = f"Working-capital financing enquiry from {org.name}"
        body_text = (f"Hello {body.provider_name} team,\n\n{org.name} is looking at working-capital financing of about {_inr(body.amount_needed)}. "
                     "Please share the eligibility criteria, indicative pricing, typical time to disbursal and the documents required.\n\n"
                     f"Thank you,\n{org.name}")
    to = body.to
    d = DraftAction(org_id=org.id, type=body.kind, to=to, subject=subject, body=body_text, forecast_run_id=body.forecast_run_id)
    s.add(d); s.flush()
    audit(s, ctx, "draft.create", kind=body.kind)
    return _draft_json(d)


@app.get("/api/actions")
def list_actions(ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    rows = s.scalars(select(DraftAction).where(DraftAction.org_id == ctx.org.id).order_by(DraftAction.created_at.desc())).all()
    return [_draft_json(d) for d in rows]


def _owned_draft(s: Session, ctx: Ctx, did: str) -> DraftAction:
    d = s.get(DraftAction, did)
    if not d or d.org_id != ctx.org.id:
        raise HTTPException(404, "Draft not found.")
    return d


class ApproveIn(BaseModel):
    body: str | None = None
    to: str | None = None


@app.post("/api/actions/{did}/approve")
def approve_action(did: str, payload: ApproveIn, ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    d = _owned_draft(s, ctx, did)
    if d.status in ("rejected", "sent"):
        raise HTTPException(409, f"Draft is already {d.status}.")
    if payload.to:
        d.to = payload.to
    draft = act.Draft(d.id, d.org_id, d.type, d.to, d.subject, d.body, d.status)
    act.approve(draft, ctx.user.email, edited_body=payload.body)
    d.body, d.status, d.approved_by, d.approved_at = draft.body, draft.status, draft.approved_by, draft.approved_at.replace(tzinfo=None)
    sent, note = False, "Approved. Copy the message and send it yourself, or configure SMTP to send from here."
    if os.getenv("SMTP_HOST") and d.to:
        try:
            act.send_approved(draft)
            d.status, sent, note = "sent", True, "Approved and sent."
        except Exception as e:
            note = f"Approved, but sending failed: {e}"
    audit(s, ctx, "draft.approve", draft_id=d.id, sent=sent)
    return {**_draft_json(d), "sent": sent, "note": note}


@app.post("/api/actions/{did}/reject")
def reject_action(did: str, ctx: Ctx = Depends(current), s: Session = Depends(get_session)):
    d = _owned_draft(s, ctx, did)
    if d.status == "sent":
        raise HTTPException(409, "Draft was already sent.")
    d.status = "rejected"
    audit(s, ctx, "draft.reject", draft_id=d.id)
    return _draft_json(d)


# --------------------------------------------------------------------------- serve the built frontend (single-process deploy)

_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _dist.exists():
    app.mount("/", StaticFiles(directory=str(_dist), html=True), name="frontend")