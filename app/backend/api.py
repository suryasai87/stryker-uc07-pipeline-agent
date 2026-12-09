"""HTTP API. Reads return the Envelope via the reader choke point (never 500); writes fail loudly (400/403/404/409/503)."""
from __future__ import annotations

import datetime as dt
import re
import uuid

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field

from backend import datamodel, explain, notifications, platform, tickets
from backend.agent import redaction, runner
from backend.agent.redaction import redact
from backend.analysis import estate_repo, impact, keys, lineage, logic_diff, validation
from backend.core import lakebase
from backend.core.config import get_settings
from backend.core.errors import BadRequest, Conflict, NotFound, StoreUnavailable, UpstreamUnavailable
from backend.core.identity import ROLES, Actor, current_actor, invalidate_roles
from backend.core.reader import envelope, read

router = APIRouter(prefix="/api")


def _schema() -> str:
    return get_settings().pg_schema


def _iso(v):
    return v.isoformat() if isinstance(v, (dt.datetime, dt.date)) else str(v) if isinstance(v, uuid.UUID) else v


def _rows(rows: list[dict]) -> list[dict]:
    return [{k: _iso(v) for k, v in r.items()} for r in rows]


def _est_env(data, est: estate_repo.Estate, actor: Actor) -> dict:
    return envelope(redact(data, actor.role), est.source, est.degraded_reason)


def _unavailable(name: str, exc: Exception) -> dict:
    return envelope({"status": "unavailable", "reason": f"{type(exc).__name__}: {str(exc)[:240]}"}, "synthetic",
                    f"{name} needs the SQL warehouse: {type(exc).__name__}")


# ---------------------------------------------------------------------------------------------- identity

@router.get("/health")
def health():
    return {"ok": True, "app": get_settings().app_name, "time": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "durable_runs": "lakebase", "worker": runner.WORKER_ID}


@router.get("/me")
def me(actor: Actor = Depends(current_actor)):
    return {**actor.public(), "available_roles": list(ROLES), "app": get_settings().app_name,
            "allow_mutations": get_settings().allow_mutations}


# ---------------------------------------------------------------------------------------------- overview

@router.get("/overview")
def overview(actor: Actor = Depends(current_actor)):
    est = estate_repo.load_estate()
    data = {"projects": est.projects, "counts": estate_repo.summary_counts(est), "mappings": est.table_mappings,
            "validation": [], "tickets": {}, "runs": {}}
    ops_source, reason = "lakebase", None
    try:
        with lakebase.connection() as conn:
            data["validation"] = _rows(lakebase.fetch_all(conn, f"""SELECT DISTINCT ON (mapping_id) mapping_id, validation_run_id, status, checks_total,
                checks_passed, checks_failed, created_at FROM {_schema()}.validation_runs ORDER BY mapping_id, created_at DESC"""))
            data["tickets"] = {r["status"]: r["n"] for r in lakebase.fetch_all(conn, f"SELECT status, COUNT(*) AS n FROM {_schema()}.tickets GROUP BY status")}
            data["runs"] = {r["status"]: r["n"] for r in lakebase.fetch_all(conn, f"SELECT status, COUNT(*) AS n FROM {_schema()}.agent_runs GROUP BY status")}
    except Exception as exc:  # noqa: BLE001
        ops_source, reason = "synthetic", f"lakebase: {type(exc).__name__}"
    source = "synthetic" if "synthetic" in (est.source, ops_source) else "lakebase"
    return envelope(redact(data, actor.role), source, "; ".join(x for x in (est.degraded_reason, reason) if x) or None)


# ---------------------------------------------------------------------------------------------- legacy logic

@router.get("/artifacts")
def artifacts(actor: Actor = Depends(current_actor)):
    est = estate_repo.load_estate()
    items = []
    for a in est.artifacts:
        item = dict(a)
        try:
            p = estate_repo.parsed_artifact(a["artifact_id"])
            item.update(stats=p["analysis"].get("stats"), content_source=p["content_source"], sha256=p["sha256"][:12], line_count=p["line_count"])
        except Exception as exc:  # noqa: BLE001
            item.update(stats=None, parse_error=f"{type(exc).__name__}: {str(exc)[:160]}")
        items.append(item)
    return _est_env({"artifacts": items, "projects": est.projects}, est, actor)


@router.get("/artifacts/{artifact_id}")
def artifact(artifact_id: str, actor: Actor = Depends(current_actor)):
    est = estate_repo.load_estate()
    if est.artifact(artifact_id) is None:
        raise NotFound("artifact not found")
    p = estate_repo.parsed_artifact(artifact_id)
    text, src, reason = estate_repo.artifact_text(p["artifact"])
    expl = None
    try:
        expl = explain.cached(artifact_id)
    except Exception:  # noqa: BLE001 - explanation cache is optional
        pass
    data = {**p, "content": redaction.redact_text(text, actor.role), "explanation": expl}
    return envelope(redact(data, actor.role), "warehouse" if src == "volume" and est.source != "synthetic" else "synthetic",
                    reason or est.degraded_reason)


@router.post("/artifacts/{artifact_id}/explain")
def artifact_explain(artifact_id: str, actor: Actor = Depends(current_actor)):
    actor.require("explain_artifact")
    if estate_repo.load_estate().artifact(artifact_id) is None:
        raise NotFound("artifact not found")
    return redact(explain.explain(artifact_id, actor.email, actor.role), actor.role)


@router.get("/mappings")
def mappings(actor: Actor = Depends(current_actor)):
    est = estate_repo.load_estate()
    return _est_env({"mappings": est.table_mappings, "columns": est.column_mappings}, est, actor)


@router.get("/mappings/{mapping_id}/compare")
def mapping_compare(mapping_id: str, actor: Actor = Depends(current_actor)):
    est = estate_repo.load_estate()
    if est.mapping(mapping_id) is None:
        raise NotFound("mapping not found")
    return _est_env(logic_diff.compare(mapping_id), est, actor)


# ---------------------------------------------------------------------------------------------- lineage

@router.get("/lineage/overview")
def lineage_overview(actor: Actor = Depends(current_actor)):
    est = estate_repo.load_estate()
    return _est_env(lineage.overview(), est, actor)


@router.get("/lineage/graph")
def lineage_graph(ref: str, direction: str = "both", depth: int = 3, actor: Actor = Depends(current_actor)):
    est = estate_repo.load_estate()
    if direction not in ("up", "down", "both"):
        raise BadRequest("direction must be up, down or both")
    try:
        return _est_env(lineage.subgraph(ref, direction, depth), est, actor)
    except KeyError as exc:
        raise NotFound(f"no lineage node matches {ref}") from exc


@router.get("/lineage/column")
def lineage_column(table: str, column: str, direction: str = "both", actor: Actor = Depends(current_actor)):
    est = estate_repo.load_estate()
    return _est_env(lineage.column_lineage(table, column, direction), est, actor)


# ---------------------------------------------------------------------------------------------- keys

@router.get("/keys/tables")
def key_tables(actor: Actor = Depends(current_actor)):
    tables, src, reason = estate_repo.load_tables()
    out = [{"table": t["table"], "layer": t["layer"], "comment": t["comment"], "columns": [c["name"] for c in t["columns"]],
            "declared_grain": keys.declared_grain(t["table"])[0]} for t in tables if t["layer"] in ("bronze", "silver", "gold", "legacy")]
    return envelope(out, src, reason)


@router.get("/keys/profile")
def key_profile(table: str, candidate: str | None = None, actor: Actor = Depends(current_actor)):
    if table not in estate_repo.table_names():
        raise NotFound(f"unknown table {table}")
    extra = [[c.strip() for c in candidate.split(",") if c.strip()]] if candidate else None
    try:
        return envelope(redact(keys.profile(table, extra), actor.role), "warehouse")
    except Exception as exc:  # noqa: BLE001
        return _unavailable("key profiling", exc)


# ---------------------------------------------------------------------------------------------- impact

@router.get("/impact/targets")
def impact_targets(actor: Actor = Depends(current_actor)):
    est = estate_repo.load_estate()
    tables, _src, _r = estate_repo.load_tables()
    cols = [f"{t['table']}.{c['name']}" for t in tables if t["layer"] in ("bronze", "silver", "gold") for c in t["columns"]]
    trans = []
    for a in est.artifacts:
        if a["artifact_type"] == "informatica_xml":
            p = estate_repo.parsed_artifact(a["artifact_id"])
            for m in p["analysis"]["mappings"]:
                trans += [{"id": f"{m['name']}.{lg['transformation']}", "type": lg["type"], "summary": lg["summary"][:120]} for lg in m["logic"]]
    data = {"columns": cols, "tables": [t["table"] for t in tables if t["layer"] in ("bronze", "silver", "gold")],
            "transformations": trans, "assets": [{"id": a["asset_id"], "name": a["asset_name"], "type": a["asset_type"]} for a in est.assets],
            "scenarios": [
                {"label": "Fix the unknown-customer default (0 -> -1)", "kind": "column", "target": "gold_sales_order_fact.customer_key"},
                {"label": "Switch FX conversion to month-end rates", "kind": "column", "target": "bronze_fx_rates.rate"},
                {"label": "Deduplicate customer CDC versions", "kind": "table", "target": "silver_customer"},
                {"label": "Restore the cancelled-order filter", "kind": "transformation", "target": "m_O2C_W_SALES_ORDER_F.FIL_VALID_ORDERS"},
                {"label": "Change the GL FX lookup", "kind": "transformation", "target": "m_FGL_W_GL_BALANCE_F.LKP_FX_DAILY"},
                {"label": "Change nettable stock logic", "kind": "column", "target": "gold_inventory_daily.nettable_qty"},
            ]}
    return _est_env(data, est, actor)


@router.get("/impact")
def impact_analysis(kind: str, target: str, change: str | None = None, actor: Actor = Depends(current_actor)):
    est = estate_repo.load_estate()
    try:
        return _est_env(impact.analyze(kind, target, change), est, actor)
    except KeyError as exc:
        raise NotFound(f"unknown {kind} {target}") from exc
    except ValueError as exc:
        raise BadRequest(str(exc)) from exc


# ---------------------------------------------------------------------------------------------- validation

@router.get("/validation/suites/{mapping_id}")
def validation_suite(mapping_id: str, actor: Actor = Depends(current_actor)):
    est = estate_repo.load_estate()
    if est.mapping(mapping_id) is None:
        raise NotFound("mapping not found")
    sp = validation.suite(mapping_id)
    return _est_env({"mapping": sp["mapping"], "keys": sp["keys"],
                     "checks": [{k: c.get(k) for k in ("check_id", "name", "category", "column", "severity", "sql", "sample_sql")} for c in sp["checks"]]},
                    est, actor)


class ValidationRequest(BaseModel):
    mapping_id: str = Field(min_length=3, max_length=40)


@router.post("/validation/runs")
def validation_run(body: ValidationRequest, actor: Actor = Depends(current_actor)):
    actor.require("run_validation")
    if estate_repo.load_estate().mapping(body.mapping_id) is None:
        raise NotFound("mapping not found")
    try:
        r = validation.run(body.mapping_id)
    except Exception as exc:  # noqa: BLE001
        raise UpstreamUnavailable(f"validation could not run: {type(exc).__name__}: {str(exc)[:200]}") from exc
    vr_id = runner.persist_validation(r, None, actor.email, "ui")
    return redact({"validation_run_id": vr_id, **r}, actor.role)


@router.get("/validation/runs")
def validation_runs(mapping_id: str | None = None, actor: Actor = Depends(current_actor)):
    def lb():
        with lakebase.connection() as conn:
            return _rows(lakebase.fetch_all(conn, f"""SELECT validation_run_id, mapping_id, legacy_table, uc_table, origin, agent_run_id, actor,
                created_at, status, checks_total, checks_passed, checks_failed, checks_error, duration_ms FROM {_schema()}.validation_runs
                WHERE (%s::text IS NULL OR mapping_id = %s) ORDER BY created_at DESC LIMIT 100""", (mapping_id, mapping_id)))
    return read("validation_runs", lakebase=lb, synthetic=lambda: [])


@router.get("/validation/runs/{vr_id}")
def validation_run_detail(vr_id: str, actor: Actor = Depends(current_actor)):
    with lakebase.connection() as conn:
        r = lakebase.fetch_one(conn, f"SELECT * FROM {_schema()}.validation_runs WHERE validation_run_id = %s", (vr_id,))
    if r is None:
        raise NotFound("validation run not found")
    return envelope(redact({k: _iso(v) for k, v in r.items()}, actor.role), "lakebase")


def _idem(key: str | None) -> str:
    if not key or not re.fullmatch(r"[A-Za-z0-9_.:-]{8,80}", key):
        raise BadRequest("Idempotency-Key header (8-80 chars) is required", code="idempotency_key")
    return key


@router.post("/validation/runs/{vr_id}/checks/{check_id:path}/prepare-ticket")
def prepare_from_check(vr_id: str, check_id: str, actor: Actor = Depends(current_actor),
                       idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    return tickets.prepare("validation_check", vr_id, check_id, actor, _idem(idempotency_key))


# ---------------------------------------------------------------------------------------------- agent

@router.get("/agent/suggestions")
def agent_suggestions(actor: Actor = Depends(current_actor)):
    return {"capabilities": [
        {"id": "legacy_logic", "label": "Legacy logic analysis", "prompts": runner.SUGGESTIONS["legacy_logic"]},
        {"id": "lineage", "label": "Data lineage", "prompts": runner.SUGGESTIONS["lineage"]},
        {"id": "key_validation", "label": "Key validation", "prompts": runner.SUGGESTIONS["key_validation"]},
        {"id": "impact", "label": "Impact analysis", "prompts": runner.SUGGESTIONS["impact"]},
        {"id": "validation", "label": "Automated validation", "prompts": runner.SUGGESTIONS["validation"]},
    ], "model": get_settings().llm_endpoint, "max_tool_calls": get_settings().agent_max_tool_calls}


class RunRequest(BaseModel):
    run_id: str = Field(min_length=32, max_length=40)
    prompt: str = Field(min_length=3, max_length=2000)
    capability: str | None = Field(default=None, max_length=40)


@router.post("/agent/runs")
def agent_start(body: RunRequest, actor: Actor = Depends(current_actor)):
    actor.require("run_agent")
    run, created = runner.create(body.run_id, actor.email, actor.role, body.prompt, body.capability)
    return {"run": run, "created": created}


@router.get("/agent/runs")
def agent_runs(actor: Actor = Depends(current_actor)):
    return read("agent_runs", lakebase=lambda: redact(runner.list_runs(actor.email, actor.is_admin), actor.role), synthetic=lambda: [])


@router.get("/agent/runs/{run_id}")
def agent_run(run_id: str, after: int | None = Query(default=None, ge=0), actor: Actor = Depends(current_actor)):
    try:
        uuid.UUID(run_id)
    except ValueError as exc:
        raise NotFound("run not found") from exc
    return redact(runner.get(run_id, actor.email, actor.is_admin, after), actor.role)


@router.post("/agent/runs/{run_id}/cancel")
def agent_cancel(run_id: str, actor: Actor = Depends(current_actor)):
    actor.require("run_agent")
    return runner.cancel(run_id, actor.email, actor.is_admin)


@router.post("/agent/runs/{run_id}/findings/{index}/prepare-ticket")
def prepare_from_finding(run_id: str, index: int, actor: Actor = Depends(current_actor),
                         idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    return tickets.prepare("agent_finding", run_id, str(index), actor, _idem(idempotency_key))


# ---------------------------------------------------------------------------------------------- tickets

@router.get("/tickets")
def ticket_list(status: str | None = None, actor: Actor = Depends(current_actor)):
    return read("tickets", lakebase=lambda: redact(tickets.list_tickets(status), actor.role), synthetic=lambda: [])


@router.get("/tickets/{ticket_id}")
def ticket_detail(ticket_id: str, actor: Actor = Depends(current_actor)):
    d = tickets.get_ticket(ticket_id)
    d["allowed_actions"] = tickets.allowed_actions(d["ticket"]["status"], actor)
    return envelope(redact(d, actor.role), "lakebase")


class ConfirmRequest(BaseModel):
    token: str = Field(min_length=20, max_length=4000)


@router.post("/tickets/confirm")
def ticket_confirm(body: ConfirmRequest, actor: Actor = Depends(current_actor),
                   idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    return redact(tickets.confirm_create(body.token, _idem(idempotency_key), actor), actor.role)


class ActionRequest(BaseModel):
    expected_version: int
    reason: str | None = Field(default=None, max_length=2000)
    severity: str | None = None
    root_cause: str | None = Field(default=None, max_length=2000)
    assignee: str | None = Field(default=None, max_length=200)
    resolution_note: str | None = Field(default=None, max_length=2000)


@router.post("/tickets/{ticket_id}/actions/{action}")
def ticket_action(ticket_id: str, action: str, body: ActionRequest, actor: Actor = Depends(current_actor)):
    return redact(tickets.transition(ticket_id, action, body.model_dump(), actor), actor.role)


@router.get("/notifications/outbox")
def outbox(actor: Actor = Depends(current_actor)):
    return read("outbox", lakebase=lambda: {"messages": redact(notifications.outbox(), actor.role), "adapters": notifications.adapters(),
                                            "sla_hours": notifications.SLA_HOURS}, synthetic=lambda: {"messages": [], "adapters": notifications.adapters()})


@router.post("/notifications/evaluate")
def outbox_evaluate(actor: Actor = Depends(current_actor)):
    actor.require("triage")
    return notifications.evaluate_sla()


# ---------------------------------------------------------------------------------------------- admin

class GrantRequest(BaseModel):
    email: str = Field(min_length=5, max_length=200)
    role: str
    reason: str = Field(min_length=3, max_length=500)


@router.get("/admin/users")
def admin_users(actor: Actor = Depends(current_actor)):
    def lb():
        with lakebase.connection() as conn:
            grants = _rows(lakebase.fetch_all(conn, f"SELECT * FROM {_schema()}.role_grants ORDER BY email, role"))
        return {"grants": grants, "bootstrap_admins": list(get_settings().bootstrap_admins) if actor.is_admin else []}
    return read("admin_users", lakebase=lb, synthetic=lambda: {"grants": [], "bootstrap_admins": []})


@router.post("/admin/grants")
def admin_grant(body: GrantRequest, actor: Actor = Depends(current_actor)):
    actor.require("admin")
    email = body.email.strip().lower()
    if body.role not in ROLES or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise BadRequest("a valid email and role (viewer/engineer/steward/admin) are required")
    with lakebase.connection() as conn:
        with conn.transaction():
            cur = conn.execute(f"INSERT INTO {_schema()}.role_grants (email, role, granted_by, reason) VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                               (email, body.role, actor.email, body.reason))
            if cur.rowcount:
                conn.execute(f"INSERT INTO {_schema()}.role_audit (actor, action, email, role, reason) VALUES (%s,'grant',%s,%s,%s)",
                             (actor.email, email, body.role, body.reason))
    invalidate_roles(email)
    return {"granted": bool(cur.rowcount), "email": email, "role": body.role}


@router.post("/admin/revoke")
def admin_revoke(body: GrantRequest, actor: Actor = Depends(current_actor)):
    actor.require("admin")
    email = body.email.strip().lower()
    with lakebase.connection() as conn:
        with conn.transaction():
            if body.role == "admin":
                admins = lakebase.fetch_all(conn, f"SELECT email FROM {_schema()}.role_grants WHERE role = 'admin' FOR UPDATE")
                remaining = {a["email"] for a in admins} - {email}
                if not remaining:
                    raise Conflict("cannot revoke the last admin", code="last_admin")
            cur = conn.execute(f"DELETE FROM {_schema()}.role_grants WHERE email = %s AND role = %s", (email, body.role))
            if not cur.rowcount:
                raise NotFound("grant not found")
            conn.execute(f"INSERT INTO {_schema()}.role_audit (actor, action, email, role, reason) VALUES (%s,'revoke',%s,%s,%s)",
                         (actor.email, email, body.role, body.reason))
    invalidate_roles(email)
    return {"revoked": True, "email": email, "role": body.role}


@router.get("/admin/audit")
def admin_audit(actor: Actor = Depends(current_actor)):
    def lb():
        with lakebase.connection() as conn:
            return _rows(lakebase.fetch_all(conn, f"SELECT * FROM {_schema()}.role_audit ORDER BY at DESC LIMIT 100"))
    return read("role_audit", lakebase=lb, synthetic=lambda: [])


@router.get("/admin/status")
def admin_status(actor: Actor = Depends(current_actor)):
    return platform.status()


@router.get("/admin/lineage-sync")
def lineage_sync_status(actor: Actor = Depends(current_actor)):
    try:
        return {"runs": platform.lineage_sync_runs(), "job_id": get_settings().lineage_job_id or None}
    except Exception as exc:  # noqa: BLE001
        return {"runs": [], "job_id": get_settings().lineage_job_id or None, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}


@router.post("/admin/lineage-sync")
def lineage_sync(actor: Actor = Depends(current_actor)):
    actor.require("admin")
    try:
        res = platform.trigger_lineage_sync()
    except Exception as exc:  # noqa: BLE001
        raise UpstreamUnavailable(f"could not start the lineage-sync job: {type(exc).__name__}: {str(exc)[:200]}") from exc
    lineage.invalidate()
    return res


@router.post("/admin/refresh-cache")
def refresh_cache(actor: Actor = Depends(current_actor)):
    actor.require("admin")
    from backend.core.warehouse import CACHE
    CACHE.clear()
    return {"cleared": True}


# ---------------------------------------------------------------------------------------------- platform / data model

@router.get("/platform/resources")
def platform_resources(actor: Actor = Depends(current_actor)):
    try:
        return platform.resources()
    except Exception:  # noqa: BLE001
        return {"host": None, "groups": [], "note": None}


@router.get("/data-model")
def data_model(actor: Actor = Depends(current_actor)):
    data, source = datamodel.payload()
    return envelope(redact(data, actor.role), source)


def require_store() -> None:
    try:
        lakebase.ping()
    except Exception as exc:  # noqa: BLE001
        raise StoreUnavailable(f"Lakebase unavailable: {exc}") from exc
