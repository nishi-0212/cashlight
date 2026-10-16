"""Draft actions and the approval gate (doc sections 9 and 10).

Nothing is ever sent unless a draft has an approval record. `send_approved` is the only function that sends,
and it refuses unapproved drafts. Sending uses SMTP when configured; otherwise the draft is marked
'approved' for the owner to send manually.
"""
from __future__ import annotations

import datetime as dt
import os
import smtplib
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Callable

PENDING, APPROVED, REJECTED, SENT = "pending", "approved", "rejected", "sent"


class NotApproved(PermissionError):
    pass


@dataclass
class Draft:
    id: str
    org_id: str
    type: str  # collection_reminder | financing_enquiry
    to: str | None
    subject: str
    body: str
    status: str = PENDING
    approved_by: str | None = None
    approved_at: dt.datetime | None = None
    audit: list[dict] = field(default_factory=list)

    def log(self, actor: str, action: str) -> None:
        self.audit.append({"actor": actor, "action": action, "at": dt.datetime.now(dt.timezone.utc).isoformat()})


def approve(draft: Draft, approver: str, *, edited_body: str | None = None) -> Draft:
    if draft.status in (REJECTED, SENT):
        raise ValueError(f"Draft is already {draft.status}.")
    if edited_body is not None:
        draft.body = edited_body
        draft.log(approver, "edited")
    draft.status, draft.approved_by, draft.approved_at = APPROVED, approver, dt.datetime.now(dt.timezone.utc)
    draft.log(approver, "approved")
    return draft


def reject(draft: Draft, actor: str) -> Draft:
    if draft.status == SENT:
        raise ValueError("Draft was already sent.")
    draft.status = REJECTED
    draft.log(actor, "rejected")
    return draft


def smtp_sender(msg: EmailMessage) -> None:
    host = os.getenv("SMTP_HOST")
    if not host:
        raise RuntimeError("SMTP_HOST is not configured.")
    with smtplib.SMTP(host, int(os.getenv("SMTP_PORT", "587")), timeout=30) as s:
        s.starttls()
        if os.getenv("SMTP_USER"):
            s.login(os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD", ""))
        s.send_message(msg)


def send_approved(draft: Draft, sender: Callable[[EmailMessage], None] = smtp_sender) -> Draft:
    """The only path that sends. Requires an approval record."""
    if draft.status != APPROVED or not draft.approved_by or not draft.approved_at:
        raise NotApproved("Draft has no approval record; refusing to send.")
    if not draft.to:
        raise ValueError("Draft has no recipient.")
    msg = EmailMessage()
    msg["To"], msg["Subject"] = draft.to, draft.subject
    msg["From"] = os.getenv("SMTP_FROM", os.getenv("SMTP_USER", "no-reply@localhost"))
    msg.set_content(draft.body)
    sender(msg)
    draft.status = SENT
    draft.log(draft.approved_by, "sent")
    return draft
