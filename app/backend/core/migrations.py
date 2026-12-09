"""Idempotent Lakebase migrations + seed-if-empty, run at app startup AS THE APP SERVICE PRINCIPAL so the SP
creates and owns the schema. Also a startup self-check that the one-use / idempotency / one-open-ticket
indexes the write boundary relies on exist (the app refuses ticket writes if they do not).
"""
from __future__ import annotations

import datetime as dt
import json
import logging

from backend.core import lakebase
from backend.core.config import get_settings

log = logging.getLogger("uc07.migrations")

VERSION = 4


def ddl(schema: str) -> list[str]:
    s = schema
    return [
        f"CREATE SCHEMA IF NOT EXISTS {s}",
        f"""CREATE TABLE IF NOT EXISTS {s}.schema_migrations (version INT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
        f"""CREATE TABLE IF NOT EXISTS {s}.role_grants (
              email TEXT NOT NULL, role TEXT NOT NULL CHECK (role IN ('viewer','engineer','steward','admin')),
              granted_by TEXT NOT NULL, granted_at TIMESTAMPTZ NOT NULL DEFAULT now(), reason TEXT,
              PRIMARY KEY (email, role))""",
        f"""CREATE TABLE IF NOT EXISTS {s}.role_audit (
              audit_id BIGSERIAL PRIMARY KEY, at TIMESTAMPTZ NOT NULL DEFAULT now(), actor TEXT NOT NULL,
              action TEXT NOT NULL CHECK (action IN ('grant','revoke','bootstrap')), email TEXT NOT NULL, role TEXT NOT NULL, reason TEXT)""",
        f"""CREATE TABLE IF NOT EXISTS {s}.agent_runs (
              run_id UUID PRIMARY KEY, actor TEXT NOT NULL, view_role TEXT NOT NULL, prompt TEXT NOT NULL, body_hash TEXT NOT NULL,
              capability TEXT, status TEXT NOT NULL CHECK (status IN ('queued','running','completed','failed','cancelled')),
              created_at TIMESTAMPTZ NOT NULL DEFAULT now(), started_at TIMESTAMPTZ, finished_at TIMESTAMPTZ,
              heartbeat_at TIMESTAMPTZ, worker_id TEXT, attempts INT NOT NULL DEFAULT 0, cancel_requested BOOLEAN NOT NULL DEFAULT false,
              model TEXT, tool_calls INT NOT NULL DEFAULT 0, llm_turns INT NOT NULL DEFAULT 0, repair_used BOOLEAN NOT NULL DEFAULT false,
              grounded BOOLEAN, answer JSONB, error TEXT, steps JSONB NOT NULL DEFAULT '[]'::jsonb, step_count INT NOT NULL DEFAULT 0,
              grounded_ids JSONB NOT NULL DEFAULT '[]'::jsonb, usage JSONB NOT NULL DEFAULT '{{}}'::jsonb)""",
        f"CREATE INDEX IF NOT EXISTS agent_runs_actor_idx ON {s}.agent_runs (actor, created_at DESC)",
        f"""CREATE TABLE IF NOT EXISTS {s}.validation_runs (
              validation_run_id TEXT PRIMARY KEY, mapping_id TEXT NOT NULL, legacy_table TEXT NOT NULL, uc_table TEXT NOT NULL,
              origin TEXT NOT NULL CHECK (origin IN ('ui','agent','ticket_verify')), agent_run_id UUID, actor TEXT NOT NULL,
              created_at TIMESTAMPTZ NOT NULL DEFAULT now(), status TEXT NOT NULL, checks_total INT NOT NULL, checks_passed INT NOT NULL,
              checks_failed INT NOT NULL, checks_error INT NOT NULL, duration_ms INT, checks JSONB NOT NULL)""",
        f"CREATE INDEX IF NOT EXISTS validation_runs_created_idx ON {s}.validation_runs (created_at DESC)",
        f"""CREATE TABLE IF NOT EXISTS {s}.tickets (
              ticket_id TEXT PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL, project_id TEXT, table_name TEXT NOT NULL,
              column_names TEXT[] NOT NULL DEFAULT '{{}}', category TEXT NOT NULL, ai_severity TEXT NOT NULL, ai_root_cause TEXT NOT NULL,
              severity TEXT, root_cause TEXT, triage_decision TEXT NOT NULL DEFAULT 'pending'
                CHECK (triage_decision IN ('pending','approved','overridden','rejected')), triage_reason TEXT,
              status TEXT NOT NULL CHECK (status IN ('OPEN','TRIAGED','IN_PROGRESS','RESOLVED','VERIFIED','REJECTED')),
              assignee TEXT, created_by TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
              source_kind TEXT NOT NULL CHECK (source_kind IN ('agent_finding','validation_check','seed')),
              source_run_id TEXT, source_ref TEXT, fingerprint TEXT NOT NULL, evidence JSONB NOT NULL DEFAULT '{{}}'::jsonb,
              related_check_ids TEXT[] NOT NULL DEFAULT '{{}}', mapping_id TEXT,
              confirmation_token_id TEXT, idempotency_key TEXT, version INT NOT NULL DEFAULT 1, resolution_note TEXT,
              due_at TIMESTAMPTZ)""",
        f"CREATE UNIQUE INDEX IF NOT EXISTS tickets_confirmation_token_uq ON {s}.tickets (confirmation_token_id) WHERE confirmation_token_id IS NOT NULL",
        f"CREATE UNIQUE INDEX IF NOT EXISTS tickets_idempotency_uq ON {s}.tickets (created_by, idempotency_key) WHERE idempotency_key IS NOT NULL",
        f"CREATE UNIQUE INDEX IF NOT EXISTS tickets_open_fingerprint_uq ON {s}.tickets (fingerprint) WHERE status NOT IN ('VERIFIED','REJECTED')",
        f"CREATE SEQUENCE IF NOT EXISTS {s}.ticket_seq START 1001",
        f"""CREATE TABLE IF NOT EXISTS {s}.ticket_history (
              history_id BIGSERIAL PRIMARY KEY, ticket_id TEXT NOT NULL REFERENCES {s}.tickets(ticket_id) ON DELETE CASCADE,
              at TIMESTAMPTZ NOT NULL DEFAULT now(), actor TEXT NOT NULL, acting_role TEXT, action TEXT NOT NULL,
              from_status TEXT, to_status TEXT, changes JSONB NOT NULL DEFAULT '{{}}'::jsonb, reason TEXT)""",
        f"CREATE INDEX IF NOT EXISTS ticket_history_ticket_idx ON {s}.ticket_history (ticket_id, at)",
        f"""CREATE TABLE IF NOT EXISTS {s}.artifact_explanations (
              artifact_id TEXT NOT NULL, sha256 TEXT NOT NULL, model TEXT NOT NULL, explanation JSONB NOT NULL,
              created_by TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY (artifact_id, sha256))""",
        f"""CREATE TABLE IF NOT EXISTS {s}.outbox (
              message_id BIGSERIAL PRIMARY KEY, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), channel TEXT NOT NULL,
              recipient TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL, payload JSONB NOT NULL DEFAULT '{{}}'::jsonb,
              rule TEXT NOT NULL, ticket_id TEXT, dedupe_key TEXT UNIQUE,
              status TEXT NOT NULL CHECK (status IN ('PENDING','SENT','SIMULATED','FAILED')), sent_at TIMESTAMPTZ, error TEXT)""",
    ]


REQUIRED_INDEXES = ("tickets_confirmation_token_uq", "tickets_idempotency_uq", "tickets_open_fingerprint_uq")


def migrate() -> dict:
    s = get_settings()
    schema = s.pg_schema
    with lakebase.connection() as conn:
        for stmt in ddl(schema):
            conn.execute(stmt)
        conn.execute(f"INSERT INTO {schema}.schema_migrations (version) VALUES (%s) ON CONFLICT DO NOTHING", (VERSION,))
        seeded = _seed(conn, schema)
        _seed_aged_ticket(conn, schema)
        _bootstrap_admins(conn, schema)
        missing = self_check(conn, schema)
    return {"schema": schema, "version": VERSION, "seeded": seeded, "missing_indexes": missing}


def self_check(conn, schema: str) -> list[str]:
    rows = lakebase.fetch_all(conn, "SELECT indexname FROM pg_indexes WHERE schemaname = %s", (schema,))
    have = {r["indexname"] for r in rows}
    return [i for i in REQUIRED_INDEXES if i not in have]


def _bootstrap_admins(conn, schema: str) -> None:
    for email in get_settings().bootstrap_admins:
        cur = conn.execute(f"INSERT INTO {schema}.role_grants (email, role, granted_by, reason) VALUES (%s, 'admin', 'bootstrap', "
                           f"'deployer / UC07_BOOTSTRAP_ADMINS') ON CONFLICT DO NOTHING", (email,))
        if cur.rowcount:
            conn.execute(f"INSERT INTO {schema}.role_audit (actor, action, email, role, reason) VALUES ('bootstrap', 'bootstrap', %s, 'admin', "
                         f"'deployer / UC07_BOOTSTRAP_ADMINS')", (email,))


SEED_TICKETS = [
    # ticket_id, title, table, columns, category, ai_sev, ai_root, sev, root, decision, status, project, mapping, hours ago, history
    ("DT-0901", "Material description truncated to 30 characters in bronze_sap_mara", "bronze_sap_mara", ["maktx"], "column_diff",
     "medium", "Ingest connector mapped MAKTX as VARCHAR(30); SAP length is 40.", "medium",
     "Connector schema override fixed to 40 characters and the table re-ingested.", "approved", "VERIFIED", "INV", None, 400,
     [("system:seed", "steward", "created", None, "OPEN", "Raised during wave-1 parallel run"),
      ("system:seed", "steward", "triage_approve", "OPEN", "TRIAGED", "Confirmed against SAP data dictionary"),
      ("system:seed", "engineer", "start", "TRIAGED", "IN_PROGRESS", None),
      ("system:seed", "engineer", "resolve", "IN_PROGRESS", "RESOLVED", "Re-ingested with the corrected schema"),
      ("system:seed", "steward", "verify", "RESOLVED", "VERIFIED", "Column diff re-run passed")]),
    ("DT-0902", "Fiscal period off by one for 2026-10 postings", "silver_gl_line", ["fiscal_period"], "column_diff",
     "high", "Period derived from the calendar month instead of MONAT.", "low",
     "Only affected a test company code that is out of scope for the cut-over.", "rejected", "REJECTED", "FGL", "TM-FGL-01", 300,
     [("system:seed", "steward", "created", None, "OPEN", "Found by an early validation run"),
      ("system:seed", "steward", "triage_reject", "OPEN", "REJECTED", "Test company code 9900 is out of migration scope")]),
]


def _seed_aged_ticket(conn, schema: str) -> None:
    """v4: one triaged ticket that has waited 4 days (medium SLA 72 h), so the SLA reminder rule has a real case.
    Idempotent by ticket id; unassigned, so the reminder goes to the steward group (no email in seeds)."""
    if lakebase.fetch_one(conn, f"SELECT 1 AS x FROM {schema}.tickets WHERE ticket_id = 'DT-0903'"):
        return
    created = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=100)
    with conn.transaction():
        conn.execute(
            f"""INSERT INTO {schema}.tickets (ticket_id, title, description, project_id, table_name, column_names, category, ai_severity,
                ai_root_cause, severity, root_cause, triage_decision, triage_reason, status, created_by, created_at, updated_at, source_kind,
                source_ref, fingerprint, evidence, mapping_id, related_check_ids, due_at)
                VALUES ('DT-0903', %s, %s, 'O2C', 'gold_sales_order_fact', %s, 'row_count', 'medium', %s, 'medium', %s, 'approved', %s,
                'TRIAGED', 'system:seed', %s, %s, 'seed', 'seed:DT-0903', 'seed:DT-0903', %s, 'TM-O2C-02', %s, %s)
                ON CONFLICT (ticket_id) DO NOTHING""",
            ("Order lines without a material are no longer routed to an error table",
             "Wave-2 parallel run: legacy RTR_VALIDATE_LINE sends lines with a null MATNR to W_SALES_ORDER_ERR; the migrated fact keeps them.",
             ["material_number"], "Router RTR_VALIDATE_LINE was not migrated to the Databricks SQL.",
             "Router RTR_VALIDATE_LINE was not migrated; add a quarantine table for lines without a material.",
             "Confirmed against legacy_w_sales_order_err", created, created + dt.timedelta(hours=6),
             json.dumps({"note": "seeded history (wave-2 parallel run)"}), ["TM-O2C-02:null_profile"], created + dt.timedelta(hours=72)))
        for i, (action, frm, to, reason) in enumerate([("created", None, "OPEN", "Raised during wave-2 parallel run"),
                                                        ("triage_approve", "OPEN", "TRIAGED", "Confirmed against legacy_w_sales_order_err")]):
            conn.execute(f"""INSERT INTO {schema}.ticket_history (ticket_id, at, actor, acting_role, action, from_status, to_status, reason)
                             VALUES ('DT-0903', %s, 'system:seed', 'steward', %s, %s, %s, %s)""",
                         (created + dt.timedelta(hours=i * 4), action, frm, to, reason))


def _seed(conn, schema: str) -> bool:
    n = lakebase.fetch_one(conn, f"SELECT COUNT(*) AS n FROM {schema}.tickets")["n"]
    if n:
        return False
    now = dt.datetime.now(dt.timezone.utc)
    with conn.transaction():
        for (tid, title, table, cols, cat, ai_sev, ai_root, sev, root, decision, status, proj, mapping, hours, hist) in SEED_TICKETS:
            created = now - dt.timedelta(hours=hours)
            conn.execute(
                f"""INSERT INTO {schema}.tickets (ticket_id, title, description, project_id, table_name, column_names, category,
                    ai_severity, ai_root_cause, severity, root_cause, triage_decision, triage_reason, status, created_by, created_at,
                    updated_at, source_kind, source_ref, fingerprint, evidence, mapping_id, resolution_note)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'system:seed',%s,%s,'seed',%s,%s,%s,%s,%s)""",
                (tid, title, f"Historical ticket from the wave-1 parallel run: {title}.", proj, table, cols, cat, ai_sev, ai_root, sev, root,
                 decision, hist[1][5], status, created, created + dt.timedelta(hours=len(hist) * 6), f"seed:{tid}",
                 f"seed:{tid}", json.dumps({"note": "seeded history (wave-1 parallel run)"}), mapping,
                 hist[-1][5] if status == "VERIFIED" else None))
            for i, (actor, role, action, frm, to, reason) in enumerate(hist):
                conn.execute(f"""INSERT INTO {schema}.ticket_history (ticket_id, at, actor, acting_role, action, from_status, to_status, reason)
                                 VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                             (tid, created + dt.timedelta(hours=i * 6), actor, role, action, frm, to, reason))
    return True
