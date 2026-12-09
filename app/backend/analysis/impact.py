"""Impact analysis: given a changed column, table, legacy transformation or asset, list every affected table,
pipeline / job, notebook and reporting asset (dashboard, report, Genie space) with the path that connects them.

Column changes walk the column graph (Unity Catalog column lineage + parsed migrated SQL + legacy->migrated column
mapping) and then the consumers that read those exact columns; table changes walk the table graph. A consumer that
reads the table but none of the changed columns is listed as low risk ("reads other columns"), never dropped.
"""
from __future__ import annotations

from collections import deque

from backend.analysis import estate_repo, lineage

TRAVERSE = {"derives", "reads", "writes", "feeds"}
REPORTING = {"dashboard", "report", "genie_space"}
PIPELINES = {"pipeline", "job"}
TIER_WEIGHT = {"TIER_1": 3, "TIER_2": 2, "TIER_3": 1}


def _legacy_transformation_start(ref: str) -> tuple[list[str], list[str], dict]:
    """``m_MAPPING.TRANSFORMATION`` -> (uc columns 'table.col', uc tables, context)."""
    if "." not in ref:
        raise KeyError(ref)
    mname, tname = ref.split(".", 1)
    hit = estate_repo.informatica_mapping(mname)
    if hit is None:
        raise KeyError(ref)
    _parsed, mp = hit
    lg = next((x for x in mp["logic"] if x["transformation"].lower() == tname.lower()), None)
    if lg is None:
        raise KeyError(ref)
    est = estate_repo.load_estate()
    cols, tables = [], []
    for target, fl in mp["field_lineage"].items():
        tm = next((m for m in est.table_mappings if m["legacy_table"] == f"legacy_{target.lower()}"), None)
        if tm is None:
            continue
        row_level = any(s["transformation"] == lg["transformation"] for s in fl["row_path"])
        cmap = {c["legacy_column"]: c["uc_column"] for c in est.columns_for(tm["mapping_id"])}
        hit_fields = [f for f, d in fl["fields"].items() if lg["transformation"] in d["transformations"]]
        if row_level:
            tables.append(tm["uc_table"])
        for f in hit_fields:
            if f in cmap:
                cols.append(f"{tm['uc_table']}.{cmap[f]}")
        if hit_fields and tm["uc_table"] not in tables:
            tables.append(tm["uc_table"])
    ctx = {"transformation": lg["transformation"], "mapping": mp["name"], "logic": lg["summary"], "row_affecting": lg["row_affecting"]}
    return sorted(set(cols)), tables, ctx


def analyze(kind: str, target: str, change: str | None = None, max_hops: int = 8) -> dict:
    g = lineage.graph()
    est = estate_repo.load_estate()
    kind = (kind or "").lower()
    start_cols: list[str] = []
    start_nodes: list[str] = []
    context: dict = {}
    if kind == "column":
        if "." not in target:
            raise KeyError(target)
        t, c = target.lower().split(".", 1)
        if f"uc:{t}" not in g.nodes:
            raise KeyError(target)
        start_cols = [f"{t}.{c}"]
        start_nodes = [f"uc:{t}"]
    elif kind == "table":
        nid = lineage.resolve(target)
        if nid is None:
            raise KeyError(target)
        start_nodes = [nid]
    elif kind == "transformation":
        start_cols, tables, context = _legacy_transformation_start(target)
        start_nodes = [f"uc:{t}" for t in tables] or [f"uc:{c.split('.')[0]}" for c in start_cols]
        mig = next((m for m in est.table_mappings if m["legacy_mapping"] == context["mapping"]), None)
        if mig:
            context["migrated_by"] = mig["migrated_by"]
    elif kind == "asset":
        nid = lineage.resolve(target)
        if nid is None or not nid.startswith("asset:"):
            raise KeyError(target)
        start_nodes = [nid]
    else:
        raise ValueError("kind must be column, table, transformation or asset")

    # column walk
    fwd: dict[str, list[str]] = {}
    for (a, b), _ev in g.col_edges.items():
        if a.startswith(("STG:", "ORA:")):
            continue
        fwd.setdefault(a.lower(), []).append(b.lower())
    col_parent: dict[str, str | None] = {c: None for c in start_cols}
    q = deque(start_cols)
    while q:
        c = q.popleft()
        for nxt in fwd.get(c, []):
            if nxt not in col_parent:
                col_parent[nxt] = c
                q.append(nxt)
    affected_cols = set(col_parent)

    # table / asset walk
    parent: dict[str, str | None] = {n: None for n in start_nodes}
    hops: dict[str, int] = {n: 0 for n in start_nodes}
    for c in affected_cols:
        tn = f"uc:{c.split('.')[0]}"
        if tn not in parent:
            src = col_parent.get(c)
            parent[tn] = f"uc:{src.split('.')[0]}" if src else None
            hops[tn] = hops.get(parent[tn], 0) + 1 if parent[tn] else 0
    q = deque(list(parent))
    while q:
        n = q.popleft()
        if hops[n] >= max_hops:
            continue
        for e in g.succ(n):
            if e.kind not in TRAVERSE or e.dst in parent:
                continue
            if kind == "column" and e.kind == "derives" and not any(c.startswith(e.dst[3:] + ".") for c in affected_cols):
                continue        # column change: only follow table lineage the changed columns actually flow through
            parent[e.dst] = n
            hops[e.dst] = hops[n] + 1
            q.append(e.dst)

    def path_of(nid: str) -> list[str]:
        out = [nid]
        while parent.get(out[-1]) is not None and len(out) < 20:
            out.append(parent[out[-1]])
        return list(reversed(out))

    start_projects = {g.nodes[n].project for n in start_nodes if n in g.nodes and g.nodes[n].project}
    tables, pipelines, notebooks, reporting = [], [], [], []
    for nid in parent:
        if nid in start_nodes and g.nodes.get(nid) is not None and g.nodes[nid].kind != "table":
            continue
        n = g.nodes.get(nid)
        if n is None:
            continue
        p = path_of(nid)
        labels = [g.nodes[x].label.split(" ")[0] for x in p if x in g.nodes]
        if n.kind == "table":
            tcols = sorted(c.split(".", 1)[1] for c in affected_cols if c.split(".")[0] == n.label)
            if kind == "column" and not tcols and nid not in start_nodes:
                continue
            tables.append({"id": n.label, "layer": n.layer, "project": n.project, "hops": hops[nid], "path": labels,
                           "affected_columns": tcols, "explanation": " -> ".join(labels) +
                           (f" (columns {', '.join(tcols)})" if tcols else "")})
            continue
        asset = est.asset(n.meta.get("asset_id", ""))
        if asset is None:
            continue
        reads = [d for d in est.dependencies if d["asset_id"] == asset["asset_id"] and d["direction"] == "reads"]
        hit_cols = sorted({f"{d['object_name']}.{d['column_name']}" for d in reads
                           if d.get("column_name") and f"{d['object_name']}.{d['column_name']}".lower() in affected_cols})
        whole_table = [d["object_name"] for d in reads if not d.get("column_name") and f"uc:{d['object_name']}" in parent]
        if hit_cols:
            confidence = "column"
        elif whole_table or not affected_cols:
            confidence = "table"
        elif any(d["direction"] == "reads_asset" for d in est.dependencies if d["asset_id"] == asset["asset_id"]):
            confidence = "upstream_asset"
        else:
            confidence = "other_columns"
        weight = TIER_WEIGHT.get(asset["criticality"], 1) + {"column": 2, "table": 1, "upstream_asset": 1, "other_columns": -2}[confidence]
        severity = "high" if weight >= 5 else "medium" if weight >= 3 else "low"
        why = {"column": f"reads {', '.join(hit_cols)}",
               "table": f"reads the whole table{'s' if len(whole_table) > 1 else ''} {', '.join(sorted(set(whole_table)))}" if whole_table else "reads an affected table",
               "upstream_asset": "consumes the output of an affected asset",
               "other_columns": "reads the table but none of the changed columns"}[confidence]
        item = {"id": asset["asset_id"], "name": asset["asset_name"], "type": asset["asset_type"], "project": asset["project_id"],
                "owner": asset["owner_team"], "criticality": asset["criticality"], "hops": hops[nid], "path": labels,
                "confidence": confidence, "severity": severity, "cross_project": bool(start_projects) and asset["project_id"] not in start_projects,
                "explanation": f"{' -> '.join(labels)}: {asset['asset_name']} ({asset['asset_type']}, {asset['criticality']}) {why}."}
        if asset["asset_type"] in PIPELINES:
            pipelines.append(item)
        elif asset["asset_type"] == "notebook":
            notebooks.append(item)
        elif asset["asset_type"] in REPORTING:
            reporting.append(item)
    order = {"high": 0, "medium": 1, "low": 2}
    for lst in (pipelines, notebooks, reporting):
        lst.sort(key=lambda x: (order[x["severity"]], x["hops"], x["id"]))
    tables.sort(key=lambda x: (x["hops"], x["id"]))
    projects = sorted({x["project"] for x in tables + pipelines + notebooks + reporting if x.get("project")})
    return {"change": {"kind": kind, "target": target, "description": change, **context},
            "start_columns": start_cols, "affected_columns": sorted(affected_cols),
            "tables": tables, "pipelines": pipelines, "notebooks": notebooks, "reporting": reporting,
            "projects": projects, "cross_project": len(projects) > 1,
            "summary": {"tables": len(tables), "pipelines": len(pipelines), "notebooks": len(notebooks), "reporting": len(reporting),
                        "high": sum(1 for x in pipelines + notebooks + reporting if x["severity"] == "high")},
            "evidence": {"uc_lineage": g.uc_lineage, "column_edges": len(g.col_edges)}}
