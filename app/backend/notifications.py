"""Notification service: an outbox table + adapters.

* Teams adapter: POSTs an Adaptive Card to ``TEAMS_WEBHOOK_URL`` (only when configured).
* Email adapter: SMTP (``SMTP_HOST`` / ``SMTP_PORT`` / ``SMTP_FROM`` / optional ``SMTP_USER`` + ``SMTP_PASSWORD``), only when configured.
* Otherwise the message is marked ``SIMULATED`` and shown on the in-app Outbox tab.

Rules (computed, never hard-coded): a new HIGH ticket notifies the owning team; an assignment notifies the assignee;
SLA reminders / escalations by severity and age (high 24 h, medium 72 h, low 168 h; escalation at 2x) for tickets
that are not RESOLVED / VERIFIED / REJECTED. Dedupe keys make the rules idempotent.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
import smtplib
import urllib.request
from email.message import EmailMessage

from backend.core import lakebase
from backend.core.config import get_settings

log = logging.getLogger("uc07.notify")
SLA_HOURS = {"high": 24, "medium": 72, "low": 168}
OPEN_STATES = ("OPEN", "TRIAGED", "IN_PROGRESS")


def _schema() -> str:
    return get_settings().pg_schema


def enqueue(conn, channel: str, recipient: str, subject: str, body: str, rule: str, ticket_id: str | None = None,
            payload: dict | None = None, dedupe_key: str | None = None) -> int:
    cur = conn.execute(f"""INSERT INTO {_schema()}.outbox (channel, recipient, subject, body, payload, rule, ticket_id, dedupe_key, status)
                     VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'PENDING') ON CONFLICT (dedupe_key) DO NOTHING""",
                 (channel, recipient, subject[:300], body[:4000], json.dumps(payload or {}, default=str), rule, ticket_id, dedupe_key))
    return cur.rowcount or 0


def _teams(webhook: str, subject: str, body: str, payload: dict) -> None:
    card = {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard", "version": "1.4",
        "body": [{"type": "TextBlock", "size": "Medium", "weight": "Bolder", "text": subject},
                 {"type": "TextBlock", "wrap": True, "text": body},
                 {"type": "FactSet", "facts": [{"title": k, "value": str(v)} for k, v in list(payload.items())[:8]]}]}}]}
    req = urllib.request.Request(webhook, data=json.dumps(card).encode(), headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310 - configured webhook URL
        if resp.status >= 300:
            raise RuntimeError(f"Teams webhook returned {resp.status}")


def _email(recipient: str, subject: str, body: str) -> None:
    msg = EmailMessage()
    msg["From"] = os.environ.get("SMTP_FROM", "pipeline-agent@noreply.local")
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", "587")), timeout=10) as smtp:
        smtp.starttls()
        if os.environ.get("SMTP_USER"):
            smtp.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
        smtp.send_message(msg)


def deliver() -> dict:
    """Send PENDING messages through the configured adapters; mark SIMULATED when no adapter is configured."""
    sent = simulated = failed = 0
    with lakebase.connection() as conn:
        rows = lakebase.fetch_all(conn, f"SELECT * FROM {_schema()}.outbox WHERE status = 'PENDING' ORDER BY message_id LIMIT 50")
        for r in rows:
            status, err = "SIMULATED", None
            try:
                if r["channel"] == "teams" and os.environ.get("TEAMS_WEBHOOK_URL"):
                    _teams(os.environ["TEAMS_WEBHOOK_URL"], r["subject"], r["body"], r["payload"] or {})
                    status = "SENT"
                elif r["channel"] == "email" and os.environ.get("SMTP_HOST") and "@" in r["recipient"]:
                    _email(r["recipient"], r["subject"], r["body"])
                    status = "SENT"
            except Exception as exc:  # noqa: BLE001
                status, err = "FAILED", f"{type(exc).__name__}: {str(exc)[:200]}"
            conn.execute(f"UPDATE {_schema()}.outbox SET status = %s, sent_at = now(), error = %s WHERE message_id = %s",
                         (status, err, r["message_id"]))
            sent += status == "SENT"
            simulated += status == "SIMULATED"
            failed += status == "FAILED"
        conn.execute(f"DELETE FROM {_schema()}.outbox WHERE message_id IN (SELECT message_id FROM {_schema()}.outbox "
                     f"ORDER BY created_at DESC OFFSET 100)")
    return {"sent": sent, "simulated": simulated, "failed": failed}


def evaluate_sla(now: dt.datetime | None = None) -> dict:
    """Reminder at 1x SLA, escalation to the owning team at 2x SLA, per ticket / status / day."""
    now = now or dt.datetime.now(dt.timezone.utc)
    created = 0
    with lakebase.connection() as conn:
        tickets = lakebase.fetch_all(conn, f"SELECT t.*, (SELECT MAX(h.at) FROM {_schema()}.ticket_history h WHERE h.ticket_id = t.ticket_id "
                                           f"AND h.to_status = t.status) AS status_since FROM {_schema()}.tickets t WHERE t.status = ANY(%s)",
                                     (list(OPEN_STATES),))
        for t in tickets:
            sev = (t["severity"] or t["ai_severity"] or "medium").lower()
            since = t["status_since"] or t["created_at"]
            age_h = (now - since).total_seconds() / 3600
            sla = SLA_HOURS.get(sev, 72)
            if age_h < sla:
                continue
            rule = "sla_escalation" if age_h >= 2 * sla else "sla_reminder"
            who = t["assignee"] or "data-stewards"
            channel = "email" if "@" in who else "in_app"
            day = now.date().isoformat()
            created += enqueue(conn, channel, who, f"[{rule.replace('_', ' ')}] {t['ticket_id']} {t['title'][:80]}",
                    f"{t['ticket_id']} has been {t['status']} for {age_h:.0f} h (SLA {sla} h for {sev}).", rule, t["ticket_id"],
                    {"ticket": t["ticket_id"], "status": t["status"], "severity": sev, "age_hours": round(age_h)},
                    f"{rule}:{t['ticket_id']}:{t['status']}:{day}")
            if rule == "sla_escalation":
                created += enqueue(conn, "teams", f"owner:{t['project_id'] or 'unknown'}", f"[escalation] {t['ticket_id']} overdue",
                        f"{t['ticket_id']} ({sev}) exceeded twice its SLA in status {t['status']}.", rule, t["ticket_id"],
                        {"ticket": t["ticket_id"], "project": t["project_id"]}, f"{rule}:teams:{t['ticket_id']}:{t['status']}:{day}")
    delivered = deliver()
    return {"evaluated": len(tickets), "created": created, **delivered}


def outbox(limit: int = 100) -> list[dict]:
    with lakebase.connection() as conn:
        rows = lakebase.fetch_all(conn, f"SELECT * FROM {_schema()}.outbox ORDER BY created_at DESC LIMIT %s", (limit,))
    return [{k: (v.isoformat() if isinstance(v, dt.datetime) else v) for k, v in r.items()} for r in rows]


def adapters() -> dict:
    return {"teams": bool(os.environ.get("TEAMS_WEBHOOK_URL")), "email": bool(os.environ.get("SMTP_HOST"))}
