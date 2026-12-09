"""'Where it runs' deep links (built at request time from DATABRICKS_HOST + env, never hard-coded) and the dependency
status panel. A failed lookup drops that item; nothing here ever raises to the client."""
from __future__ import annotations

import time
import urllib.parse

from backend.core import lakebase, warehouse
from backend.core.config import get_settings, workspace_client, workspace_host


def resources() -> dict:
    s = get_settings()
    host = workspace_host()

    def link(path: str) -> str | None:
        return f"{host}{path}" if host else None

    groups = [
        {"title": "App", "items": [{"label": "Databricks App", "value": s.app_name, "url": link(f"/apps/{s.app_name}")}]},
        {"title": "Unity Catalog", "items": [
            {"label": "Estate schema", "value": s.fq_schema, "url": link(f"/explore/data/{s.catalog}/{s.schema}")},
            {"label": "Legacy artifacts volume", "value": f"{s.volume_root}/legacy_artifacts",
             "url": link(f"/explore/data/volumes/{s.catalog}/{s.schema}/legacy_artifacts")},
            {"label": "Migrated code volume", "value": f"{s.volume_root}/migrated_code",
             "url": link(f"/explore/data/volumes/{s.catalog}/{s.schema}/migrated_code")},
            {"label": "System lineage", "value": "system.access.table_lineage / column_lineage", "url": link("/explore/data/system/access")},
        ]},
        {"title": "Lakebase", "items": [
            {"label": "Project", "value": s.lakebase_project, "url": link(f"/lakebase/projects/{s.lakebase_project}")},
            {"label": "Branch / endpoint", "value": f"{s.lakebase_branch} / {s.lakebase_endpoint}",
             "url": link(f"/lakebase/projects/{s.lakebase_project}/branches/{s.lakebase_branch}")},
            {"label": "Database / schema", "value": f"{s.lakebase_database} / {s.pg_schema}", "url": None},
        ]},
        {"title": "Compute & AI", "items": [
            {"label": "SQL warehouse", "value": s.warehouse_id or "not configured", "url": link(f"/sql/warehouses/{s.warehouse_id}") if s.warehouse_id else None},
            {"label": "Agent model", "value": s.llm_endpoint, "url": link(f"/ml/endpoints/{urllib.parse.quote(s.llm_endpoint)}")},
        ]},
    ]
    if s.lineage_job_id:
        groups.append({"title": "Jobs", "items": [{"label": "Lineage sync job", "value": f"{s.app_name}-lineage-sync",
                                                   "url": link(f"/jobs/{s.lineage_job_id}")}]})
    for g in groups:
        g["items"] = [i for i in g["items"] if i.get("value")]
    return {"host": host or None, "groups": [g for g in groups if g["items"]],
            "note": "Links open in a new tab and use your own workspace permissions."}


def status() -> dict:
    s = get_settings()
    out = []

    def probe(name: str, fn):
        t0 = time.perf_counter()
        try:
            detail = fn()
            out.append({"name": name, "ok": True, "ms": int((time.perf_counter() - t0) * 1000), "detail": detail})
        except Exception as exc:  # noqa: BLE001
            out.append({"name": name, "ok": False, "ms": int((time.perf_counter() - t0) * 1000), "detail": f"{type(exc).__name__}: {str(exc)[:200]}"})

    probe("Lakebase", lambda: f"SELECT 1 in {lakebase.ping():.0f} ms (schema {s.pg_schema})")
    probe("SQL warehouse", lambda: f"SELECT 1 in {warehouse.ping():.0f} ms ({s.warehouse_id})")
    probe("UC volume", lambda: f"{len(list(workspace_client().files.list_directory_contents(f'{s.volume_root}/legacy_artifacts/informatica')))} XML exports readable")

    def llm_state():
        ep = workspace_client().serving_endpoints.get(s.llm_endpoint)
        return f"{s.llm_endpoint}: {getattr(getattr(ep, 'state', None), 'ready', 'unknown')}"
    probe("Model endpoint", llm_state)

    def lineage_state():
        from backend.analysis.lineage import uc_lineage
        ul = uc_lineage()
        if ul["status"] == "unavailable":
            raise RuntimeError(ul["reason"])
        return f"{ul['status']}: {len(ul['table_edges'])} table / {len(ul['column_edges'])} column edges ({ul['source']})"
    probe("UC lineage", lineage_state)

    def confirm_key():
        if s.confirm_key:
            return "secret-backed HMAC key configured"
        if s.on_databricks_apps:
            raise RuntimeError("UC07_CONFIRM_KEY missing: ticket confirmation is disabled")
        return "local process-private key (development)"
    probe("Confirmation key", confirm_key)

    def indexes():
        from backend.core.migrations import self_check
        with lakebase.connection() as conn:
            missing = self_check(conn, s.pg_schema)
        if missing:
            raise RuntimeError(f"missing indexes {missing}")
        return "one-use token, idempotency and one-open-ticket indexes present"
    probe("Write-boundary indexes", indexes)
    return {"checks": out, "ok": all(c["ok"] for c in out)}


def trigger_lineage_sync() -> dict:
    s = get_settings()
    if not s.lineage_job_id:
        raise RuntimeError("UC07_LINEAGE_JOB_ID is not configured")
    run = workspace_client().jobs.run_now(job_id=int(s.lineage_job_id))
    return {"run_id": run.run_id, "url": f"{workspace_host()}/jobs/{s.lineage_job_id}/runs/{run.run_id}"}


def lineage_sync_runs() -> list[dict]:
    s = get_settings()
    if not s.lineage_job_id:
        return []
    runs = workspace_client().jobs.list_runs(job_id=int(s.lineage_job_id), limit=5)
    out = []
    for r in list(runs)[:5]:
        st = r.state
        out.append({"run_id": r.run_id, "start_time": r.start_time, "life_cycle": str(getattr(st.life_cycle_state, "value", st.life_cycle_state)) if st else None,
                    "result": str(getattr(st.result_state, "value", st.result_state)) if st and st.result_state else None,
                    "url": f"{workspace_host()}/jobs/{s.lineage_job_id}/runs/{r.run_id}"})
    return out
