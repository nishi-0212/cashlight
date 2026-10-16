"""SQLAlchemy models for the tables in doc section 3 (data model).

Every business table carries org_id for tenant isolation. Imported rows are keyed by
(org_id, source, external_id) so re-syncing a source is idempotent.
"""
from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import (
    JSON, Boolean, Date, DateTime, Float, ForeignKey, Index, String, Text, UniqueConstraint, func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _uuid() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class Organisation(Base):
    __tablename__ = "organisation"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200))
    country: Mapped[str] = mapped_column(String(2), default="IN")
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    min_cash_buffer: Mapped[float] = mapped_column(Float, default=0.0)
    opening_cash: Mapped[float] = mapped_column(Float, default=0.0)


class Connection(Base):
    __tablename__ = "connection"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisation.id"), index=True)
    source: Mapped[str] = mapped_column(String(20))  # zoho | tally | csv
    external_org_id: Mapped[str | None] = mapped_column(String(100), nullable=True)  # Zoho organization_id
    encrypted_refresh_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_sync_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    __table_args__ = (UniqueConstraint("org_id", "source", "external_org_id"),)


class Customer(Base):
    __tablename__ = "customer"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisation.id"), index=True)
    source: Mapped[str] = mapped_column(String(20))
    external_id: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(300))
    payment_terms_days: Mapped[int | None] = mapped_column(nullable=True)
    __table_args__ = (UniqueConstraint("org_id", "source", "external_id"),)


class Invoice(Base):
    __tablename__ = "invoice"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisation.id"), index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customer.id"), index=True)
    source: Mapped[str] = mapped_column(String(20))
    external_id: Mapped[str] = mapped_column(String(100))
    number: Mapped[str | None] = mapped_column(String(100), nullable=True)
    issue_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    due_date: Mapped[dt.date] = mapped_column(Date)
    amount: Mapped[float] = mapped_column(Float)
    balance: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(20))  # open | paid | void
    paid_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    customer: Mapped[Customer] = relationship()
    __table_args__ = (
        UniqueConstraint("org_id", "source", "external_id"),
        Index("ix_invoice_org_status", "org_id", "status"),
    )


class Payment(Base):
    __tablename__ = "payment"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisation.id"), index=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoice.id"), index=True)
    source: Mapped[str] = mapped_column(String(20))
    external_id: Mapped[str] = mapped_column(String(100))
    date: Mapped[dt.date] = mapped_column(Date)
    amount: Mapped[float] = mapped_column(Float)
    __table_args__ = (UniqueConstraint("org_id", "source", "external_id"),)


class BankTxn(Base):
    __tablename__ = "bank_txn"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisation.id"), index=True)
    source: Mapped[str] = mapped_column(String(20))
    external_id: Mapped[str] = mapped_column(String(100))  # content hash for CSV rows
    date: Mapped[dt.date] = mapped_column(Date)
    amount: Mapped[float] = mapped_column(Float)  # always positive
    direction: Mapped[str] = mapped_column(String(3))  # in | out
    description: Mapped[str] = mapped_column(Text, default="")
    __table_args__ = (UniqueConstraint("org_id", "source", "external_id"),)


class Liability(Base):
    __tablename__ = "liability"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisation.id"), index=True)
    type: Mapped[str] = mapped_column(String(30))  # payroll | rent | tax | loan | other
    description: Mapped[str] = mapped_column(String(300), default="")
    amount: Mapped[float] = mapped_column(Float)
    due_date: Mapped[dt.date] = mapped_column(Date)
    deferrable: Mapped[bool] = mapped_column(Boolean, default=False)


class ForecastRun(Base):
    __tablename__ = "forecast_run"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisation.id"), index=True)
    run_at: Mapped[dt.datetime] = mapped_column(DateTime, server_default=func.now())
    as_of: Mapped[dt.date] = mapped_column(Date)
    horizon: Mapped[int] = mapped_column()
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | done | failed
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # summary incl. crisis date, gap, confidence


class ForecastPoint(Base):
    __tablename__ = "forecast_point"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(ForeignKey("forecast_run.id"), index=True)
    scenario: Mapped[str] = mapped_column(String(10))
    date: Mapped[dt.date] = mapped_column(Date)
    balance: Mapped[float] = mapped_column(Float)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisation.id"), index=True)
    actor: Mapped[str] = mapped_column(String(200))
    action: Mapped[str] = mapped_column(String(100))
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    timestamp: Mapped[dt.datetime] = mapped_column(DateTime, server_default=func.now())

class User(Base):
    __tablename__ = "app_user"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisation.id"), index=True)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str] = mapped_column(String(300))


class Provider(Base):
    __tablename__ = "provider"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    type: Mapped[str] = mapped_column(String(30))
    website: Mapped[str | None] = mapped_column(String(300), nullable=True)
    linkedin_url: Mapped[str | None] = mapped_column(String(300), nullable=True)  # reference only, never fetched
    geography: Mapped[str] = mapped_column(String(10), default="IN")
    reviewed: Mapped[bool] = mapped_column(Boolean, default=True)  # search-found candidates start unreviewed


class ProviderEvidence(Base):
    __tablename__ = "provider_evidence"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    provider_id: Mapped[str] = mapped_column(ForeignKey("provider.id"), index=True)
    field: Mapped[str] = mapped_column(String(40))
    value: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # {"v": ...}
    source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    retrieved_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    level: Mapped[str] = mapped_column(String(12))  # official | third_party | unverified


class DiscoveryRun(Base):
    __tablename__ = "discovery_run"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisation.id"), index=True)
    run_at: Mapped[dt.datetime] = mapped_column(DateTime, server_default=func.now())
    status: Mapped[str] = mapped_column(String(20), default="pending")
    requirement: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # ranked, rejected, message, notes


class DraftAction(Base):
    __tablename__ = "draft_action"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    org_id: Mapped[str] = mapped_column(ForeignKey("organisation.id"), index=True)
    type: Mapped[str] = mapped_column(String(30))
    to: Mapped[str | None] = mapped_column(String(320), nullable=True)
    subject: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default="pending")
    approved_by: Mapped[str | None] = mapped_column(String(320), nullable=True)
    approved_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, server_default=func.now())
    forecast_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)  # forecast it was drafted from