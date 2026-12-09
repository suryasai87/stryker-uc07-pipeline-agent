"""The agent's READ-ONLY tools: typed JSON schemas, per-run budgets, condensed model-facing results and the ids each
result grounds. Every result carries ``"write_performed": false``. Bad arguments come back as retryable JSON with
guidance; a valid empty result says "no match" so the model does not silently broaden.
"""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from backend.agent.redaction import redact
from backend.analysis import estate_repo, impact, keys, lineage, logic_diff, validation
from backend.analysis.sqlguard import SqlRejected, guard
from backend.core.warehouse import query_with_meta

MAX_RESULT_CHARS = 14000
BUDGETS = {"search_estate": 6, "run_sql": 4, "run_validation": 3, "analyze_legacy_artifact": 5, "get_lineage": 5, "profile_keys": 5,
           "analyze_impact": 4, "compare_legacy_vs_migrated": 4, "describe_table": 6, "list_artifacts": 2}


@dataclass
class RunContext:
    run_id: str
    actor: str
    role: str
    max_tool_calls: int = 14
    grounded: set = field(default_factory=set)
    used: dict = field(default_factory=dict)
    tool_calls: int = 0
    persist_validation: Callable[[dict, str], str] | None = None


def _norm(x: str) -> str:
    return str(x).strip().strip("`").lower()


def _fn(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {"type": "function", "function": {"name": name, "description": description,
                                             "parameters": {"type": "object", "properties": properties, "required": required,
                                                            "additionalProperties": False}}}


TOOL_SPECS = [
    _fn("search_estate", "Find tables, columns, assets (pipelines, notebooks, dashboards, reports), legacy artifacts, Informatica "
        "mappings / transformations and table mappings by keyword. <= 6 terms. Use it first when you do not know an exact id.",
        {"query": {"type": "string", "description": "keywords, e.g. 'customer key' or 'fx rate'"},
         "kinds": {"type": "array", "items": {"type": "string", "enum": ["table", "column", "asset", "artifact", "transformation", "mapping"]}}},
        ["query"]),
    _fn("list_artifacts", "List the legacy artifacts (Informatica XML, Oracle SQL procedures, shell / Python scripts) and the migrated "
        "Databricks SQL, optionally for one project (O2C, INV, FGL).",
        {"project_id": {"type": "string"}, "artifact_type": {"type": "string",
                                                             "enum": ["informatica_xml", "sql_script", "shell_script", "python_script", "databricks_sql"]}}, []),
    _fn("analyze_legacy_artifact", "Parse one legacy artifact deterministically: for Informatica XML the transformations with their logic, "
        "field-level lineage of every target field (expression chain back to source fields) and the row path (filters, "
        "routers, aggregators, joins); for SQL the statements, tables read / written and column expressions; for scripts the "
        "workflows / procedures they run.", {"artifact_id": {"type": "string", "description": "e.g. ART-INFA-002"},
                                             "target": {"type": "string", "description": "optional legacy target to focus on, e.g. W_SALES_ORDER_F"}},
        ["artifact_id"]),
    _fn("compare_legacy_vs_migrated", "Compare the legacy Informatica mapping of a table mapping with the migrated Databricks SQL: "
        "dropped filters, missing aggregation, SCD handling, lookup conditions / defaults, null handling, unknown members, and a "
        "column-by-column rule comparison.", {"mapping_id": {"type": "string", "description": "TM-O2C-01, TM-O2C-02, TM-INV-01 or TM-FGL-01"}},
        ["mapping_id"]),
    _fn("get_lineage", "Upstream sources and downstream dependents of a node (table, asset id, Informatica mapping, procedure, script, "
        "legacy Oracle table) from parsed artifacts + Unity Catalog lineage + the asset catalog. With 'column' it returns column "
        "lineage of table.column instead.",
        {"ref": {"type": "string", "description": "e.g. gold_sales_order_fact, PL-O2C-01, m_O2C_W_SALES_ORDER_F, W_GL_BALANCE_F"},
         "direction": {"type": "string", "enum": ["up", "down", "both"]}, "depth": {"type": "integer", "minimum": 1, "maximum": 5},
         "column": {"type": "string", "description": "optional column of ref (a table) for column-level lineage"}}, ["ref"]),
    _fn("describe_table", "Columns (type, comment) of one table in the estate schema. Call it before writing SQL against a table.",
        {"table": {"type": "string"}}, ["table"]),
    _fn("profile_keys", "Profile natural / composite candidate keys of a table on the warehouse: uniqueness, null keys, duplicate "
        "groups and which columns vary inside them (explains grain problems).",
        {"table": {"type": "string"}, "candidate_columns": {"type": "array", "items": {"type": "string"},
                                                            "description": "optional extra composite candidate to test"}}, ["table"]),
    _fn("analyze_impact", "Impact of a change: affected tables, pipelines / jobs, notebooks and reporting assets with the path and "
        "whether the dependency is column-confirmed. kind=column takes table.column; kind=transformation takes mapping.TRANSFORMATION.",
        {"kind": {"type": "string", "enum": ["column", "table", "transformation", "asset"]}, "target": {"type": "string"},
         "change": {"type": "string", "description": "short description of the change"}}, ["kind", "target"]),
    _fn("run_validation", "Generate and run the read-only validation suite for a table mapping (row counts, key uniqueness, key "
        "coverage, null profile, numeric totals, column-level diffs legacy vs migrated, referential checks). Returns pass / fail per "
        "check with the SQL and a validation_run_id.", {"mapping_id": {"type": "string"}}, ["mapping_id"]),
    _fn("run_sql", "Run ONE read-only SELECT against tables of the estate schema (others are rejected; LIMIT <= 200 enforced; "
        "you see at most 50 rows). For targeted follow-ups only; prefer the validation and key tools.",
        {"sql": {"type": "string"}, "purpose": {"type": "string"}}, ["sql", "purpose"]),
]

FINAL_SPEC = _fn(
    "final_answer", "Return the final answer. Call exactly once, after the tools. Only cite ids returned by tools in this run.",
    {"answer_markdown": {"type": "string", "description": "Business-first answer in markdown: what is wrong, the legacy rule vs the "
                         "migrated logic, the impact, and the fix. Technical names in backticks."},
     "citations": {"type": "array", "items": {"type": "object", "properties": {
         "kind": {"type": "string", "enum": ["table", "column", "asset", "artifact", "transformation", "mapping", "check", "validation_run", "finding"]},
         "id": {"type": "string"}}, "required": ["kind", "id"], "additionalProperties": False}},
     "findings": {"type": "array", "maxItems": 6, "items": {"type": "object", "properties": {
         "title": {"type": "string"}, "severity": {"type": "string", "enum": ["high", "medium", "low"]},
         "category": {"type": "string", "enum": ["row_count", "duplicate_key", "grain", "transformation_change", "lookup_default",
                                                 "null_handling", "referential", "aggregate", "lineage_gap", "other"]},
         "table": {"type": "string"}, "columns": {"type": "array", "items": {"type": "string"}},
         "evidence_ref": {"type": "string", "description": "check id, finding id or validation run id returned by a tool"},
         "description": {"type": "string"}, "root_cause": {"type": "string"}, "recommended_action": {"type": "string"}},
         "required": ["title", "severity", "category", "table", "columns", "evidence_ref", "description", "root_cause", "recommended_action"],
         "additionalProperties": False}},
     "follow_up_prompts": {"type": "array", "maxItems": 4, "items": {"type": "string"}}},
    ["answer_markdown", "citations", "findings", "follow_up_prompts"])


def all_specs() -> list[dict]:
    return TOOL_SPECS + [FINAL_SPEC]


def _cap(obj: Any) -> str:
    text = json.dumps(obj, default=str)
    if len(text) <= MAX_RESULT_CHARS:
        return text
    return text[:MAX_RESULT_CHARS] + '..."[truncated: narrow the request]"'


def execute(ctx: RunContext, name: str, args: dict) -> dict:
    """Run one tool. Returns {content (model-facing JSON string), display (dict), refs (list), sql (list), ok (bool)}."""
    t0 = time.perf_counter()
    if name not in {s["function"]["name"] for s in TOOL_SPECS}:
        return _err(f"unknown tool {name}", "Use one of the listed tools.", t0)
    if ctx.tool_calls >= ctx.max_tool_calls:
        return _err("tool budget exhausted", f"You used {ctx.tool_calls} tool calls. Call final_answer now with what you have.", t0, retryable=False)
    used = ctx.used.get(name, 0)
    if used >= BUDGETS.get(name, 4):
        return _err(f"{name} budget exhausted", f"{name} may be called {BUDGETS.get(name, 4)} times per run; use the results you have "
                    "or another tool.", t0, retryable=False)
    ctx.used[name] = used + 1
    ctx.tool_calls += 1
    try:
        result, refs, sql = HANDLERS[name](ctx, args)
    except KeyError as exc:
        return _err(f"not found: {exc}", "Call search_estate or list_artifacts to find a valid id; do not guess ids.", t0)
    except (ValueError, SqlRejected) as exc:
        guidance = exc.guidance if isinstance(exc, SqlRejected) else "Fix the arguments and retry."
        return _err(str(exc), guidance, t0)
    except Exception as exc:  # noqa: BLE001 - never a stack trace to the model
        return _err(f"tool temporarily unavailable ({type(exc).__name__})",
                    "The governed tool is temporarily unavailable. Do not infer or fabricate its data; say what could not be checked.", t0,
                    retryable=False, detail=str(exc)[:300])
    result = redact({"write_performed": False, **result}, ctx.role)
    content = _cap(result)
    # every identifier-shaped token literally present in the tool output was, by definition, returned by a tool
    from backend.agent.grounding import ID_PATTERNS
    refs = list(refs) + [m.group(0) for pat in ID_PATTERNS for m in pat.finditer(content)]
    for r in refs:
        ctx.grounded.add(_norm(r))
    return {"content": content, "display": result, "refs": sorted({_norm(r) for r in refs}), "sql": sql, "ok": True,
            "duration_ms": int((time.perf_counter() - t0) * 1000)}


def _err(message: str, guidance: str, t0: float, retryable: bool = True, detail: str | None = None) -> dict:
    body = {"write_performed": False, "error": message, "guidance": guidance, "retryable": retryable}
    return {"content": json.dumps(body), "display": {**body, **({"detail": detail} if detail else {})}, "refs": [], "sql": [],
            "ok": False, "duration_ms": int((time.perf_counter() - t0) * 1000)}


# ---------------------------------------------------------------------------------------------- handlers

def _search(ctx: RunContext, a: dict):
    q = str(a.get("query") or "").strip()
    if not q:
        raise ValueError("query is empty")
    terms = [t.lower() for t in q.replace(",", " ").split()][:6]
    kinds = set(a.get("kinds") or ["table", "column", "asset", "artifact", "transformation", "mapping"])
    est = estate_repo.load_estate()
    tables, _src, _r = estate_repo.load_tables()
    hits: list[tuple[int, dict]] = []

    def score(*texts: str) -> int:
        blob = " ".join(t or "" for t in texts).lower()
        return sum(1 for t in terms if t in blob)

    if "table" in kinds:
        for t in tables:
            sc = score(t["table"], t.get("comment"))
            if sc:
                hits.append((sc + 1, {"kind": "table", "id": t["table"], "layer": t["layer"], "detail": (t.get("comment") or "")[:140]}))
    if "column" in kinds:
        for t in tables:
            for c in t["columns"]:
                sc = score(c["name"], c.get("comment"))
                if sc:
                    hits.append((sc, {"kind": "column", "id": f"{t['table']}.{c['name']}", "detail": (c.get("comment") or "")[:100]}))
    if "asset" in kinds:
        for x in est.assets:
            sc = score(x["asset_id"], x["asset_name"], x["description"], x["asset_type"])
            if sc:
                hits.append((sc + 1, {"kind": "asset", "id": x["asset_id"], "type": x["asset_type"], "name": x["asset_name"],
                                      "project": x["project_id"], "criticality": x["criticality"]}))
    if "artifact" in kinds:
        for x in est.artifacts:
            sc = score(x["artifact_id"], x["file_name"], x["description"], x["legacy_object"])
            if sc:
                hits.append((sc + 1, {"kind": "artifact", "id": x["artifact_id"], "type": x["artifact_type"], "file": x["file_name"],
                                      "project": x["project_id"]}))
    if "mapping" in kinds:
        for m in est.table_mappings:
            sc = score(m["mapping_id"], m["legacy_table"], m["uc_table"], m["legacy_mapping"])
            if sc:
                hits.append((sc + 2, {"kind": "mapping", "id": m["mapping_id"], "legacy_table": m["legacy_table"], "uc_table": m["uc_table"],
                                      "legacy_mapping": m["legacy_mapping"]}))
    if "transformation" in kinds:
        for art in est.artifacts:
            if art["artifact_type"] != "informatica_xml":
                continue
            p = estate_repo.parsed_artifact(art["artifact_id"])
            for mp in p["analysis"]["mappings"]:
                for lg in mp["logic"]:
                    sc = score(lg["transformation"], lg["summary"], lg["type"])
                    if sc:
                        hits.append((sc, {"kind": "transformation", "id": f"{mp['name']}.{lg['transformation']}", "type": lg["type"],
                                          "summary": lg["summary"][:140], "artifact_id": art["artifact_id"]}))
    hits.sort(key=lambda h: -h[0])
    items = [h[1] for h in hits[:25]]
    refs = [i["id"] for i in items] + [i.get("uc_table") for i in items if i.get("uc_table")] + \
           [i.get("legacy_table") for i in items if i.get("legacy_table")] + [i.get("legacy_mapping") for i in items if i.get("legacy_mapping")]
    return {"query": q, "results": items, "note": None if items else "no match: do not broaden silently; try other terms"}, refs, []


def _list_artifacts(ctx: RunContext, a: dict):
    est = estate_repo.load_estate()
    arts = [x for x in est.artifacts if (not a.get("project_id") or x["project_id"] == str(a["project_id"]).upper())
            and (not a.get("artifact_type") or x["artifact_type"] == a["artifact_type"])]
    items = [{k: x[k] for k in ("artifact_id", "project_id", "artifact_type", "file_name", "legacy_object", "description")} for x in arts]
    return {"artifacts": items, "projects": [p["project_id"] for p in est.projects]}, [x["artifact_id"] for x in arts], []


def _legacy_refs(p: dict) -> list[str]:
    a = p["analysis"]
    refs = [p["artifact"]["artifact_id"]]
    for s in a.get("sources", []):
        refs.append(s["name"])
        refs += [f"{s['name']}.{f['name']}" for f in s["fields"]]
    for t in a.get("targets", []):
        refs.append(t["name"])
        refs += [f"{t['name']}.{f['name']}" for f in t["fields"]]
    for s in a.get("sources", []) + a.get("targets", []):
        refs += [f["name"] for f in s["fields"]]
    for m in a.get("mappings", []):
        refs.append(m["name"])
        for lg in m["logic"]:
            refs += [lg["transformation"], f"{m['name']}.{lg['transformation']}"]
        for t in m["transformations"]:
            refs += [pt["name"] for pt in t["ports"]]
        refs += [v["name"] for v in m.get("variables", [])]
    for w in a.get("workflows", []):
        refs.append(w["name"] if isinstance(w, dict) else w)
    for s in a.get("sessions", []):
        refs.append(s["name"])
    for st in a.get("statements", []):
        for t in [st.get("target")] + st.get("sources", []):
            if t:
                refs += [t, t.split(".")[-1]]
        for c in st.get("columns", []):
            if st.get("target"):
                refs.append(f"{st['target'].split('.')[-1]}.{c['column']}")
            refs += c["sources"]
    if a.get("procedure"):
        refs += [a["procedure"]["name"], a["procedure"]["name"].split(".")[-1]]
    refs += a.get("procedures", []) or []
    return [r for r in refs if isinstance(r, str)]


def _analyze_artifact(ctx: RunContext, a: dict):
    aid = str(a.get("artifact_id") or "").strip().upper()
    p = estate_repo.parsed_artifact(aid)
    an = p["analysis"]
    focus = (a.get("target") or "").upper() or None
    out: dict[str, Any] = {"artifact": {k: p["artifact"][k] for k in ("artifact_id", "project_id", "artifact_type", "file_name", "legacy_object")},
                           "content_source": p["content_source"], "sha256": p["sha256"][:12]}
    if an["kind"] == "informatica_xml":
        out.update(folder=an["folder"], exported=an["exported"],
                   workflows=[{"name": w["name"], "schedule": w["scheduler"], "tasks": [t["name"] for t in w["tasks"]]} for w in an["workflows"]],
                   sessions=[{"name": s["name"], "writers": s["writers"], "treat_rows_as": s["treat_source_rows_as"]} for s in an["sessions"]],
                   sources=[{"name": s["name"], "fields": [f["name"] for f in s["fields"]]} for s in an["sources"]],
                   targets=[{"name": t["name"], "fields": [f["name"] for f in t["fields"]]} for t in an["targets"]])
        maps = []
        for m in an["mappings"]:
            fl = {}
            for tgt, d in m["field_lineage"].items():
                if focus and tgt != focus:
                    continue
                fl[tgt] = {"row_path": [r["summary"] for r in d["row_path"]],
                           "fields": {f: {"sources": v["sources"], "logic": v["chain"] and [c["expression"] for c in v["chain"]]}
                                      for f, v in d["fields"].items()}}
            maps.append({"name": m["name"], "description": m["description"], "variables": m["variables"],
                         "transformations": [{"name": lg["transformation"], "type": lg["type"], "logic": lg["summary"]} for lg in m["logic"]],
                         "target_lineage": fl})
        out["mappings"] = maps
    elif an["kind"] == "sql":
        out.update(procedure=an["procedure"], reads=an["reads"], writes=an["writes"],
                   statements=[{k: st.get(k) for k in ("operation", "target", "sources", "columns", "row_logic", "where", "error")} for st in an["statements"]])
    else:
        out["analysis"] = {k: v for k, v in an.items() if k not in ("artifact_id",)}
    return out, _legacy_refs(p), []


def _compare(ctx: RunContext, a: dict):
    mid = str(a.get("mapping_id") or "").strip().upper()
    r = logic_diff.compare(mid)
    out = {k: r[k] for k in ("mapping_id", "project_id", "legacy_mapping", "legacy_target", "uc_table", "legacy_artifact_id", "summary")}
    out["findings"] = r["findings"]
    out["columns"] = [{k: c[k] for k in ("legacy_column", "uc_column", "legacy_rule", "migrated_expression", "status")} for c in r["columns"]]
    out["legacy_row_path"] = [s["summary"] for s in r["legacy_row_path"]]
    out["migrated_chain"] = [{"table": c["table"], "artifact_id": c["artifact_id"], "row_logic": c["row_logic"]} for c in r["migrated_chain"]]
    refs = [mid, r["legacy_mapping"], r["uc_table"], r["legacy_target"], r["legacy_artifact_id"]]
    refs += [f["finding_id"] for f in r["findings"]]
    for f in r["findings"]:
        if f["legacy"].get("transformation"):
            refs += [f["legacy"]["transformation"], f"{r['legacy_mapping']}.{f['legacy']['transformation']}"]
        refs += [f"{r['uc_table']}.{c}" for c in f["affected_columns"]]
    for c in r["columns"]:
        refs += [f"{r['uc_table']}.{c['uc_column']}", f"{r['legacy_target']}.{c['legacy_column']}", c["legacy_column"]]
    for c in r["migrated_chain"]:
        refs += [c["table"], c["artifact_id"]]
    return out, refs, [c["sql"] for c in r["migrated_chain"]]


def _lineage(ctx: RunContext, a: dict):
    ref = str(a.get("ref") or "").strip()
    if a.get("column"):
        table = ref.split(":")[-1]
        cl = lineage.column_lineage(table, str(a["column"]), a.get("direction") or "both")
        refs = [cl["column"]] + [x["column"] for x in cl["upstream"] + cl["downstream"] if not x["column"].startswith(("STG:", "ORA:"))]
        refs += [x["column"].split(":", 1)[1] for x in cl["upstream"] + cl["downstream"] if x["column"].startswith(("STG:", "ORA:"))]
        refs += [c["asset_id"] for c in cl["consumers"]] + [table]
        return cl, refs, []
    sg = lineage.subgraph(ref, a.get("direction") or "both", int(a.get("depth") or 3))
    out = {"focus": sg["focus"], "upstream": sg["upstream"], "downstream": sg["downstream"],
           "edges": [{"from": e["from"], "to": e["to"], "kind": e["kind"], "evidence": e["evidence"]} for e in sg["edges"][:80]],
           "evidence_sources": sg["evidence_sources"], "uc_lineage": sg["uc_lineage"]}
    refs = []
    for n in [sg["focus"]] + sg["upstream"] + sg["downstream"]:
        refs.append(n["id"].split(":", 1)[1])
        refs.append(n["label"].split(" ")[0])
    return out, refs, []


def _describe(ctx: RunContext, a: dict):
    t = str(a.get("table") or "").strip().lower().split(".")[-1]
    cols = estate_repo.table_columns(t)
    if not cols:
        raise KeyError(t)
    m = estate_repo.load_estate().mapping_for_table(t)
    return {"table": t, "layer": estate_repo.layer_of(t), "columns": cols, "table_mapping": m["mapping_id"] if m else None,
            "declared_grain": keys.declared_grain(t)[0]}, [t] + [f"{t}.{c['name']}" for c in cols] + ([m["mapping_id"]] if m else []), []


def _profile(ctx: RunContext, a: dict):
    t = str(a.get("table") or "").strip().lower().split(".")[-1]
    extra = [a["candidate_columns"]] if a.get("candidate_columns") else None
    p = keys.profile(t, extra)
    out = {k: p[k] for k in ("table", "row_count", "declared_grain", "declared_grain_source", "grain_status", "inferred_key", "candidates")}
    if p["duplicates"]:
        d = p["duplicates"]
        out["duplicates"] = {"key": d["key"], "duplicate_groups": d["duplicate_groups"], "top_groups": d["top_groups"][:5],
                             "varying_columns": d["varying_columns"][:8], "sample_rows": d["sample_rows"][:8], "explanation": d["explanation"]}
    refs = [t] + [f"{t}.{c}" for cand in p["candidates"] for c in cand["columns"]]
    if p["duplicates"]:
        refs += [f"{t}.{v['column']}" for v in p["duplicates"]["varying_columns"]]
    return out, refs, [s["sql"] for s in p["sql"]]


def _impact(ctx: RunContext, a: dict):
    r = impact.analyze(str(a.get("kind") or ""), str(a.get("target") or ""), a.get("change"))
    slim = lambda lst: [{k: x[k] for k in ("id", "name", "type", "project", "criticality", "severity", "confidence", "cross_project", "explanation")} for x in lst]
    out = {"change": r["change"], "summary": r["summary"], "projects": r["projects"], "cross_project": r["cross_project"],
           "affected_columns": r["affected_columns"][:40],
           "tables": [{k: x[k] for k in ("id", "layer", "project", "hops", "affected_columns", "explanation")} for x in r["tables"]],
           "pipelines": slim(r["pipelines"]), "notebooks": slim(r["notebooks"]), "reporting": slim(r["reporting"])}
    refs = [t["id"] for t in r["tables"]] + [x["id"] for x in r["pipelines"] + r["notebooks"] + r["reporting"]] + r["affected_columns"]
    refs.append(str(a.get("target") or ""))
    if r["change"].get("transformation"):
        refs += [r["change"]["transformation"], r["change"]["mapping"]]
    return out, refs, []


def _validate(ctx: RunContext, a: dict):
    mid = str(a.get("mapping_id") or "").strip().upper()
    r = validation.run(mid)
    vr_id = ctx.persist_validation(r, ctx.run_id) if ctx.persist_validation else f"VR-{uuid.uuid4().hex[:8].upper()}"
    out = {"validation_run_id": vr_id, "mapping_id": mid, "legacy_table": r["legacy_table"], "uc_table": r["uc_table"], "keys": r["keys"],
           "status": r["status"], "summary": r["summary"],
           "checks": [{"check_id": c["check_id"], "name": c["name"], "category": c["category"], "status": c["status"],
                       "metrics": c.get("metrics"), "discrepancy": c.get("discrepancy"),
                       "sample": (c.get("sample") or [])[:5], **({"sql": c["sql"]} if c["status"] != "pass" else {})} for c in r["checks"]]}
    refs = [vr_id, mid, r["legacy_table"], r["uc_table"]] + [c["check_id"] for c in r["checks"]]
    refs += [f"{r['uc_table']}.{c['column']}" for c in r["checks"] if c.get("column")]
    for c in r["checks"]:
        if c["category"] in ("nulls", "aggregate"):
            refs += [f"{r['uc_table']}.{x}" for x in c.get("columns", [])]
        if c.get("legacy_column"):
            refs.append(f"{r['legacy_table']}.{c['legacy_column']}")
    refs += [f"{r['uc_table']}.{k}" for k in r["keys"]]
    return out, refs, [c["sql"] for c in r["checks"]]


def _sql(ctx: RunContext, a: dict):
    safe, tables = guard(str(a.get("sql") or ""), estate_repo.table_names())
    rows, cols = query_with_meta(safe, timeout_s=50)
    out = {"purpose": a.get("purpose"), "sql": safe, "columns": cols, "row_count": len(rows), "rows": rows[:50],
           "truncated": len(rows) > 50}
    refs = list(tables)
    for t in tables:
        tcols = {c["name"].lower() for c in estate_repo.table_columns(t)}
        refs += [f"{t}.{c['name']}" for c in cols if c["name"].lower() in tcols]
    return out, refs, [safe]


HANDLERS: dict[str, Callable] = {
    "search_estate": _search, "list_artifacts": _list_artifacts, "analyze_legacy_artifact": _analyze_artifact,
    "compare_legacy_vs_migrated": _compare, "get_lineage": _lineage, "describe_table": _describe, "profile_keys": _profile,
    "analyze_impact": _impact, "run_validation": _validate, "run_sql": _sql,
}

TOOL_LABELS = {
    "search_estate": "Searching the estate catalog", "list_artifacts": "Listing legacy artifacts",
    "analyze_legacy_artifact": "Parsing legacy logic", "compare_legacy_vs_migrated": "Comparing legacy vs migrated logic",
    "get_lineage": "Tracing lineage", "describe_table": "Reading table metadata", "profile_keys": "Profiling keys and grain",
    "analyze_impact": "Analysing impact", "run_validation": "Running validation SQL", "run_sql": "Running read-only SQL",
    "final_answer": "Writing the grounded answer",
}
