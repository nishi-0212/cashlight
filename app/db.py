from __future__ import annotations

from contextlib import contextmanager

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.models.db import Base, Provider
from app.services.providers import SEED_REGISTRY

_settings = get_settings()
_connect_args = {"check_same_thread": False} if _settings.database_url.startswith("sqlite") else {}
engine = create_engine(_settings.database_url, connect_args=_connect_args, pool_pre_ping=True)

if _settings.database_url.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _):  # enforce foreign keys in SQLite
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def _add_missing_columns() -> None:
    """create_all never alters an existing table, so columns added later are added here (idempotent)."""
    insp = inspect(engine)
    if "draft_action" in insp.get_table_names() and "forecast_run_id" not in {c["name"] for c in insp.get_columns("draft_action")}:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE draft_action ADD COLUMN forecast_run_id VARCHAR(36)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_draft_action_forecast_run_id ON draft_action (forecast_run_id)"))


def init_db() -> None:
    Base.metadata.create_all(engine)
    _add_missing_columns()
    with session_scope() as s:  # seed the curated registry once
        existing = {p.name for p in s.query(Provider).all()}
        for p in SEED_REGISTRY:
            if p["name"] not in existing:
                s.add(Provider(name=p["name"], type=p["type"], website=p["website"], reviewed=True))


@contextmanager
def session_scope():
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def get_session():
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()