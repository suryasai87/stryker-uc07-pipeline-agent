"""Discrepancy tickets: the write boundary for agent findings and failed validation checks.

prepare  -> the server materialises the ticket draft from the governed source (a grounded agent finding or a failed
            check stored in Lakebase), never from client-supplied text, and issues an HMAC confirmation token bound
            to actor, source, the draft fingerprint and an idempotency key (600 s).
confirm  -> verify token -> replay check (same idempotency key returns the recorded ticket) -> re-materialise and
            compare the fingerprint (drift = 409 STALE) -> ONE transaction: ticket + history + outbox. The partial
            UNIQUE indexes enforce one use per token, one ticket per idempotency key and one open ticket per fingerprint.
workflow -> OPEN -> TRIAGED (steward approves the suggested severity / root cause, or overrides them with a reason)
            or REJECTED; TRIAGED -> IN_PROGRESS -> RESOLVED (engineer) -> VERIFIED (steward, only when the related
            validation checks now pass); RESOLVED / VERIFIED / REJECTED -> OPEN (reopen with reason). Every change
            is a ticket_history row; writes use SELECT ... FOR UPDATE + expected_version.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re

import psycopg

from backend import notifications
from backend.agent import confirm, runner
from backend.agent.redaction import redact
from backend.analysis import estate_repo, logic_diff, validation
from backend.core import lakebase
from backend.core.config import get_settings
from backend.core.errors import BadRequest, Conflict, Forbidden, NotFound, StoreUnavailable
from backend.core.identity import Actor

CHECK_FOR_CATEGORY = {"row_count": ["row_count", "key_coverage"], "duplicate_key": ["key_unique_migrated"], "grain": ["key_unique_migrated"],
                      "null_handling": ["null_profile"], "aggregate": ["numeric_totals"], "referential": ["referential:{col}"],
                      "lookup_default": ["column_diff:{col}"], "transformation_change": ["column_diff:{col}", "row_count"]}
CATEGORY_FOR_CHECK = {"count": "row_count", "uniqueness": "duplicate_key", "coverage": "row_count", "nulls": "null_handling",
                      "aggregate": "aggregate", "column_diff": "transformation_change", "referential": "referential"}
TERMINAL = ("VERIFIED", "REJECTED")
SEVERITIES = ("high", "medium", "low")


def _schema() -> str:
    return get_settings().pg_schema


def _fingerprint(table: str, category: str, columns: list[str], mapping_id: str | None) -> str:
    return hashlib.sha256(f"{table}|{category}|{','.join(sorted(c.lower() for c in columns))}|{mapping_id or ''}".encode()).hexdigest()[:20]


def _project_for(table: str) -> tuple[str | None, str | None]:
    est = estate_repo.load_estate()
    m = est.mapping_for_table(table)
    if m:
        return m["project_id"], m["mapping_id"]
    from backend.analysis import lineage
    n = lineage.graph().nodes.get(f"uc:{table}")
    return (n.project if n else None), None


def _related_checks(mapping_id: str | None, category: str, columns: list[str], evidence_ref: str) -> list[str]:
    if re.fullmatch(r"TM-[A-Z0-9]+-\d+:[a-z_]+(:[a-z0-9_]+)?", evidence_ref or ""):
        return [evidence_ref]
    if not mapping_id:
        return []
    out = []
    for pattern in CHECK_FOR_CATEGORY.get(category, []):
        if "{col}" in pattern:
            out += [f"{mapping_id}:{pattern.format(col=c)}" for c in columns]
        else:
            out.append(f"{mapping_id}:{pattern}")
    valid = {c["check_id"] for c in validation.suite(mapping_id)["checks"]}
    return [c for c in out if c in valid]


# ---------------------------------------------------------------------------------------------- drafts

def draft_from_finding(run_id: str, index: int, actor: Actor) -> dict:
    run, f = runner.finding_of(run_id, index, actor.email, actor.is_admin)
    table = f["table"].lower().split(".")[-1]
    real = {c["name"].lower() for c in estate_repo.table_columns(table)}
    if not real:
        raise Conflict(f"table {table} no longer exists", code="stale")
    cols = [c.lower().split(".")[-1] for c in f["columns"] if c.lower().split(".")[-1] in real]
    project, mapping_id = _project_for(table)
    return {
        "source_kind": "agent_finding", "source_run_id": run_id, "source_ref": f"{run_id}#{index}",
        "title": f["title"][:200], "description": f"{f['description']}\n\nRecommended action: {f['recommended_action']}",
        "table_name": table, "column_names": cols, "category": f["category"], "ai_severity": f["severity"],
        "ai_root_cause": f["root_cause"], "project_id": project, "mapping_id": mapping_id,
        "related_check_ids": _related_checks(mapping_id, f["category"], cols, f["evidence_ref"]),
        "evidence": {"source": "agent_finding", "run_id": run_id, "prompt": run["prompt"], "finding": f,
                     "citations": (run["answer"] or {}).get("citations", [])[:20]},
        "fingerprint": _fingerprint(table, f["category"], cols, mapping_id),
    }


def _load_check(vr_id: str, check_id: str) -> tuple[dict, dict]:
    with lakebase.connection() as conn:
        vr = lakebase.fetch_one(conn, f"SELECT * FROM {_schema()}.validation_runs WHERE validation_run_id = %s", (vr_id,))
    if vr is None:
        raise NotFound("validation run not found")
    chk = next((c for c in vr["checks"] if c["check_id"] == check_id), None)
    if chk is None:
        raise NotFound("check not found in this validation run")
    return vr, chk


def draft_from_check(vr_id: str, check_id: str, actor: Actor) -> dict:
    vr, chk = _load_check(vr_id, check_id)
    if chk["status"] != "fail":
        raise Conflict("only failed checks can become tickets", code="check_not_failed")
    table = vr["uc_table"]
    if chk.get("column"):
        cols = [chk["column"]]
    elif chk["category"] in ("nulls", "aggregate"):
        per = (chk.get("metrics") or {}).get("columns", [])
        cols = [p["column"] for p in per if (p.get("migrated_nulls") != p.get("legacy_nulls")) or (p.get("ok") is False)]
    else:
        cols = []
    category = CATEGORY_FOR_CHECK.get(chk["category"], "other")
    if chk["category"] == "column_diff" and "unknown-member" in chk["name"]:
        category = "lookup_default"
    # suggested root cause: the deterministic legacy-vs-migrated comparison of the same mapping (rule-based, human approves)
    root = "No rule in the logic comparison explains this check; investigate the migrated SQL."
    try:
        cmp = logic_diff.compare(vr["mapping_id"])
        best = None
        for fnd in cmp["findings"]:
            hit = set(fnd["affected_columns"]) & set(cols)
            if hit or (not cols and chk["category"] in ("count", "coverage", "uniqueness")
                       and fnd["category"] in ("filter_dropped", "router_not_migrated", "scd1_not_preserved", "aggregation_missing")):
                best = fnd
                break
        if best:
            root = f"{best['title']}: {best['explanation']}"
    except Exception:  # noqa: BLE001 - the suggestion is optional
        pass
    sample = chk.get("sample") or []
    return {
        "source_kind": "validation_check", "source_run_id": vr_id, "source_ref": f"{vr_id}#{check_id}",
        "title": f"{chk['name']} failed on {table}"[:200],
        "description": f"{chk.get('discrepancy') or 'Check failed.'}\n\nCheck {check_id} ({chk['category']}) in validation run {vr_id}.",
        "table_name": table, "column_names": cols, "category": category, "ai_severity": chk.get("severity") or "medium",
        "ai_root_cause": root[:1200], "project_id": _project_for(table)[0], "mapping_id": vr["mapping_id"],
        "related_check_ids": [check_id],
        "evidence": {"source": "validation_check", "validation_run_id": vr_id, "check": {k: chk.get(k) for k in
                     ("check_id", "name", "category", "sql", "metrics", "discrepancy")}, "sample": sample[:5]},
        "fingerprint": _fingerprint(table, category, cols, vr["mapping_id"]),
    }


def _draft(kind: str, source_id: str, ref: str, actor: Actor) -> dict:
    if kind == "agent_finding":
        try:
            idx = int(ref)
        except ValueError as exc:
            raise BadRequest("finding index must be an integer") from exc
        return draft_from_finding(source_id, idx, actor)
    if kind == "validation_check":
        return draft_from_check(source_id, ref, actor)
    raise BadRequest("unknown source kind")


def _open_duplicate(fingerprint: str) -> str | None:
    with lakebase.connection() as conn:
        r = lakebase.fetch_one(conn, f"SELECT ticket_id FROM {_schema()}.tickets WHERE fingerprint = %s AND status NOT IN ('VERIFIED','REJECTED')",
                               (fingerprint,))
    return r["ticket_id"] if r else None


def prepare(kind: str, source_id: str, ref: str, actor: Actor, idempotency_key: str) -> dict:
    actor.require("propose_ticket")
    if not get_settings().allow_mutations:
        raise Forbidden("this deployment is read-only (UC07_ALLOW_MUTATIONS=false)", code="read_only")
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{8,80}", idempotency_key or ""):
        raise BadRequest("Idempotency-Key header (8-80 chars) is required", code="idempotency_key")
    d = _draft(kind, source_id, ref, actor)
    dup = _open_duplicate(d["fingerprint"])
    preview = redact({k: v for k, v in d.items() if k not in ("evidence",)} | {"evidence_summary": _evidence_summary(d)}, actor.role)
    if dup:
        return {"draft": preview, "duplicate_of": dup, "token": None, "expires_at": None}
    token, claims = confirm.issue({"actor": actor.email, "kind": kind, "source_id": source_id, "ref": str(ref),
                                   "fingerprint": d["fingerprint"], "idem": idempotency_key})
    return {"draft": preview, "duplicate_of": None, "token": token,
            "expires_at": dt.datetime.fromtimestamp(claims["exp"], dt.timezone.utc).isoformat()}


def _evidence_summary(d: dict) -> str:
    e = d["evidence"]
    if e["source"] == "agent_finding":
        return f"Agent run {e['run_id']} (finding evidence {e['finding']['evidence_ref']}, {len(e['citations'])} citations)"
    return f"Validation run {e['validation_run_id']}, check {e['check']['check_id']}"


def _row(r: dict) -> dict:
    return {k: (v.isoformat() if isinstance(v, (dt.datetime, dt.date)) else v) for k, v in r.items()}


def confirm_create(token: str, idempotency_key: str, actor: Actor) -> dict:
    actor.require("propose_ticket")
    claims = confirm.verify(token, actor.email)
    if claims.get("idem") != idempotency_key:
        raise BadRequest("Idempotency-Key does not match the confirmation", code="idempotency_mismatch")
    s = _schema()
    with lakebase.connection() as conn:
        prev = lakebase.fetch_one(conn, f"SELECT * FROM {s}.tickets WHERE (created_by = %s AND idempotency_key = %s) OR confirmation_token_id = %s",
                                  (actor.email, idempotency_key, claims["jti"]))
    if prev:
        return {"ticket": _row(prev), "replayed": True}
    d = _draft(claims["kind"], claims["source_id"], claims["ref"], actor)
    if d["fingerprint"] != claims["fingerprint"]:
        raise Conflict("the source changed since you previewed it; prepare the ticket again", code="stale")
    due = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=notifications.SLA_HOURS.get(d["ai_severity"], 72))
    try:
        with lakebase.connection() as conn:
            with conn.transaction():
                tid = "DT-" + str(lakebase.fetch_one(conn, f"SELECT nextval('{s}.ticket_seq') AS n")["n"])
                row = lakebase.fetch_one(conn, f"""INSERT INTO {s}.tickets (ticket_id, title, description, project_id, table_name, column_names,
                        category, ai_severity, ai_root_cause, status, created_by, source_kind, source_run_id, source_ref, fingerprint, evidence,
                        related_check_ids, mapping_id, confirmation_token_id, idempotency_key, due_at)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'OPEN',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
                        (tid, d["title"], d["description"], d["project_id"], d["table_name"], d["column_names"], d["category"], d["ai_severity"],
                         d["ai_root_cause"], actor.email, d["source_kind"], d["source_run_id"], d["source_ref"], d["fingerprint"],
                         json.dumps(redact(d["evidence"], "engineer"), default=str), d["related_check_ids"], d["mapping_id"], claims["jti"],
                         idempotency_key, due))
                conn.execute(f"""INSERT INTO {s}.ticket_history (ticket_id, actor, acting_role, action, from_status, to_status, changes, reason)
                                 VALUES (%s,%s,%s,'created',NULL,'OPEN',%s,%s)""",
                             (tid, actor.email, actor.role, json.dumps({"source": d["source_ref"], "ai_severity": d["ai_severity"]}),
                              "Confirmed from " + _evidence_summary(d)))
                if d["ai_severity"] == "high":
                    est = estate_repo.load_estate()
                    owner = next((p["owner_team"] for p in est.projects if p["project_id"] == d["project_id"]), "data-stewards")
                    notifications.enqueue(conn, "teams", owner, f"New HIGH discrepancy {tid}: {d['title'][:90]}",
                                          f"{d['table_name']} ({', '.join(d['column_names']) or 'table level'}): {d['ai_root_cause'][:300]}",
                                          "ticket_created_high", tid, {"ticket": tid, "table": d["table_name"], "severity": "high",
                                                                       "created_by": actor.email}, f"created:{tid}")
    except psycopg.errors.UniqueViolation as exc:
        name = getattr(getattr(exc, "diag", None), "constraint_name", "") or ""
        with lakebase.connection() as conn:
            if "fingerprint" in name:
                dup = lakebase.fetch_one(conn, f"SELECT ticket_id FROM {s}.tickets WHERE fingerprint = %s AND status NOT IN ('VERIFIED','REJECTED')",
                                         (d["fingerprint"],))
                raise Conflict(f"an open ticket already tracks this discrepancy ({dup['ticket_id'] if dup else 'unknown'})",
                               code="duplicate_open_ticket", extra={"ticket_id": dup["ticket_id"] if dup else None}) from exc
            prev = lakebase.fetch_one(conn, f"SELECT * FROM {s}.tickets WHERE confirmation_token_id = %s OR (created_by = %s AND idempotency_key = %s)",
                                      (claims["jti"], actor.email, idempotency_key))
        if prev:
            return {"ticket": _row(prev), "replayed": True}
        raise Conflict("this confirmation was already used", code="token_used") from exc
    _safe_deliver()
    return {"ticket": _row(row), "replayed": False}


def _safe_deliver() -> None:
    try:
        notifications.deliver()
    except Exception:  # noqa: BLE001 - delivery is retried by the next evaluation
        pass


# ---------------------------------------------------------------------------------------------- reads

def list_tickets(status: str | None = None) -> list[dict]:
    s = _schema()
    with lakebase.connection() as conn:
        rows = lakebase.fetch_all(conn, f"""SELECT t.*, (SELECT COUNT(*) FROM {s}.ticket_history h WHERE h.ticket_id = t.ticket_id) AS history_count
                                            FROM {s}.tickets t WHERE (%s::text IS NULL OR t.status = %s) ORDER BY t.created_at DESC""",
                                  (status, status))
    now = dt.datetime.now(dt.timezone.utc)
    out = []
    for r in rows:
        x = _row(r)
        x["overdue"] = bool(r["due_at"] and r["status"] in notifications.OPEN_STATES and r["due_at"] < now)
        x.pop("evidence", None)
        out.append(x)
    return out


def get_ticket(ticket_id: str) -> dict:
    s = _schema()
    with lakebase.connection() as conn:
        t = lakebase.fetch_one(conn, f"SELECT * FROM {s}.tickets WHERE ticket_id = %s", (ticket_id,))
        if t is None:
            raise NotFound("ticket not found")
        hist = lakebase.fetch_all(conn, f"SELECT * FROM {s}.ticket_history WHERE ticket_id = %s ORDER BY at, history_id", (ticket_id,))
        msgs = lakebase.fetch_all(conn, f"SELECT * FROM {s}.outbox WHERE ticket_id = %s ORDER BY created_at", (ticket_id,))
    return {"ticket": _row(t), "history": [_row(h) for h in hist], "notifications": [_row(m) for m in msgs],
            "allowed_actions": None}


# ---------------------------------------------------------------------------------------------- workflow

ACTIONS = {
    # action: (capability, from states, to state or None)
    "triage_approve": ("triage", ("OPEN",), "TRIAGED"),
    "triage_override": ("triage", ("OPEN",), "TRIAGED"),
    "triage_reject": ("triage", ("OPEN",), "REJECTED"),
    "assign": ("assign", ("OPEN", "TRIAGED", "IN_PROGRESS", "RESOLVED"), None),
    "start": ("ticket_work", ("TRIAGED",), "IN_PROGRESS"),
    "resolve": ("ticket_work", ("IN_PROGRESS",), "RESOLVED"),
    "verify": ("verify", ("RESOLVED",), "VERIFIED"),
    "reopen": ("triage", ("RESOLVED", "VERIFIED", "REJECTED"), "OPEN"),
    "comment": ("ticket_work", ("OPEN", "TRIAGED", "IN_PROGRESS", "RESOLVED", "VERIFIED", "REJECTED"), None),
}


def allowed_actions(status: str, actor: Actor) -> list[str]:
    return [a for a, (cap, frm, _to) in ACTIONS.items() if status in frm and actor.can(cap)]


def transition(ticket_id: str, action: str, body: dict, actor: Actor) -> dict:
    if action not in ACTIONS:
        raise BadRequest(f"unknown action {action}")
    cap, frm, to = ACTIONS[action]
    actor.require(cap)
    if not get_settings().allow_mutations:
        raise Forbidden("this deployment is read-only", code="read_only")
    reason = (body.get("reason") or "").strip()
    expected = body.get("expected_version")
    if expected is None:
        raise BadRequest("expected_version is required", code="expected_version")
    if action in ("triage_override", "triage_reject", "reopen", "comment") and len(reason) < 5:
        raise BadRequest("a reason (5+ characters) is required for this action", code="reason_required")
    s = _schema()
    verify_result = None
    with lakebase.connection() as conn:
        cur = lakebase.fetch_one(conn, f"SELECT * FROM {s}.tickets WHERE ticket_id = %s", (ticket_id,))
    if cur is None:
        raise NotFound("ticket not found")
    if action == "verify":
        verify_result = _verify_checks(cur, actor)
        if not verify_result["passed"]:
            with lakebase.connection() as conn:
                conn.execute(f"""INSERT INTO {s}.ticket_history (ticket_id, actor, acting_role, action, from_status, to_status, changes, reason)
                                 VALUES (%s,%s,%s,'verify_failed',%s,%s,%s,%s)""",
                             (ticket_id, actor.email, actor.role, cur["status"], cur["status"], json.dumps(verify_result, default=str),
                              "Related checks still failing"))
            raise Conflict("cannot verify: the related validation checks still fail", code="checks_failing", extra={"verification": verify_result})
    with lakebase.connection() as conn:
        with conn.transaction():
            t = lakebase.fetch_one(conn, f"SELECT * FROM {s}.tickets WHERE ticket_id = %s FOR UPDATE", (ticket_id,))
            if int(t["version"]) != int(expected):
                raise Conflict(f"ticket changed (version {t['version']}, you had {expected}); reload it", code="stale",
                               extra={"version": t["version"]})
            if t["status"] not in frm:
                raise Conflict(f"cannot {action} a ticket in status {t['status']}", code="bad_transition")
            changes: dict = {}
            sets: dict = {}
            if action == "triage_approve":
                sets = {"severity": t["ai_severity"], "root_cause": t["ai_root_cause"], "triage_decision": "approved", "triage_reason": reason or None}
            elif action == "triage_override":
                sev = (body.get("severity") or "").lower()
                root = (body.get("root_cause") or "").strip()
                if sev not in SEVERITIES or len(root) < 5:
                    raise BadRequest("override needs a severity (high/medium/low) and a root cause", code="override_fields")
                sets = {"severity": sev, "root_cause": root, "triage_decision": "overridden", "triage_reason": reason}
            elif action == "triage_reject":
                sets = {"triage_decision": "rejected", "triage_reason": reason}
            elif action == "assign":
                who = (body.get("assignee") or "").strip().lower()
                if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", who):
                    raise BadRequest("assignee must be an email address", code="assignee")
                sets = {"assignee": who}
            elif action == "resolve":
                note = (body.get("resolution_note") or "").strip()
                if len(note) < 5:
                    raise BadRequest("a resolution note is required", code="resolution_note")
                sets = {"resolution_note": note}
            elif action == "reopen":
                sets = {"triage_decision": "pending"}
            for k, v in sets.items():
                if t.get(k) != v:
                    changes[k] = {"from": t.get(k), "to": v}
            if to:
                sets["status"] = to
            sets["version"] = int(t["version"]) + 1
            cols = ", ".join(f"{k} = %s" for k in sets)
            row = lakebase.fetch_one(conn, f"UPDATE {s}.tickets SET {cols}, updated_at = now() WHERE ticket_id = %s RETURNING *",
                                     (*sets.values(), ticket_id))
            if verify_result:
                changes["verification"] = verify_result
            conn.execute(f"""INSERT INTO {s}.ticket_history (ticket_id, actor, acting_role, action, from_status, to_status, changes, reason)
                             VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                         (ticket_id, actor.email, actor.role, action, t["status"], to or t["status"], json.dumps(changes, default=str),
                          reason or body.get("resolution_note") or None))
            if action == "assign":
                notifications.enqueue(conn, "email", sets["assignee"], f"{ticket_id} assigned to you: {t['title'][:90]}",
                                      f"{actor.email} assigned discrepancy {ticket_id} on {t['table_name']} to you.", "ticket_assigned",
                                      ticket_id, {"ticket": ticket_id, "table": t["table_name"]}, f"assign:{ticket_id}:{sets['version']}")
    _safe_deliver()
    return {"ticket": _row(row), "verification": verify_result}


def _verify_checks(t: dict, actor: Actor) -> dict:
    checks = list(t["related_check_ids"] or [])
    if not checks or not t["mapping_id"]:
        return {"passed": True, "checks": [], "note": "no related validation check; verified on the steward's judgement"}
    try:
        r = validation.run(t["mapping_id"], only=checks)
    except Exception as exc:  # noqa: BLE001
        raise StoreUnavailable(f"verification checks could not run: {type(exc).__name__}") from exc
    vr_id = runner.persist_validation(r, None, actor.email, "ticket_verify")
    res = [{"check_id": c["check_id"], "status": c["status"], "discrepancy": c.get("discrepancy")} for c in r["checks"]]
    return {"passed": all(c["status"] == "pass" for c in res) and bool(res), "validation_run_id": vr_id, "checks": res}
