"""Unified lineage graph of the migration estate (legacy + Databricks), table- and column-level.

Evidence sources (each edge lists which ones support it):

* ``informatica_xml``   parsed PowerCenter exports: staging sources -> mapping -> Oracle targets, lookups, field lineage
* ``sql_script``        parsed Oracle procedures: tables read / written, INSERT ... SELECT column lineage
* ``shell_script`` / ``python_script``  which workflows / procedures / flat files a batch script runs or writes
* ``migration_mapping`` catalog_table_mapping / catalog_column_mapping (legacy target -> migrated table / column)
* ``asset_catalog``     catalog_asset_dependencies (pipelines, notebooks, dashboards, reports read / write)
* ``uc_system_lineage`` live ``system.access.table_lineage`` / ``column_lineage`` (when the caller can read it)
* ``uc_lineage_snapshot`` the lineage-sync job's copy in uc_table_lineage / uc_column_lineage
* ``parsed_migrated_code`` sqlglot over the migrated Databricks SQL (always available, deterministic)
"""
from __future__ import annotations

import logging
import re
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field

from backend.analysis import estate_repo
from backend.core.config import get_settings
from backend.core.warehouse import CACHE, query

log = logging.getLogger("uc07.lineage")

EXCLUDED_LEGACY = re.compile(r"W_ETL_", re.IGNORECASE)


@dataclass
class Node:
    id: str
    kind: str            # source_system | legacy_stage | legacy_target | legacy_mapping | legacy_procedure | legacy_script | table | <asset type>
    label: str
    layer: str           # sap | legacy | bronze | silver | gold | legacy_snapshot | catalog | consumer
    project: str | None = None
    meta: dict = field(default_factory=dict)


@dataclass
class Edge:
    src: str
    dst: str
    kind: str
    evidence: set = field(default_factory=set)
    columns: set = field(default_factory=set)


class Graph:
    def __init__(self) -> None:
        self.nodes: dict[str, Node] = {}
        self.edges: dict[tuple[str, str], Edge] = {}
        self.col_edges: dict[tuple[str, str], set] = defaultdict(set)   # ("tbl.col", "tbl.col") -> evidence
        self.consumers: dict[str, list[dict]] = defaultdict(list)       # uc table -> [{asset, column}]
        self.uc_lineage: dict = {}
        self.built_at = time.time()

    def node(self, nid: str, kind: str, label: str, layer: str, project: str | None = None, **meta) -> None:
        if nid not in self.nodes:
            self.nodes[nid] = Node(nid, kind, label, layer, project, dict(meta))
        else:
            n = self.nodes[nid]
            n.project = n.project or project
            n.meta.update({k: v for k, v in meta.items() if v is not None})

    def edge(self, src: str, dst: str, kind: str, evidence: str, columns: list[str] | None = None) -> None:
        if src == dst or src not in self.nodes or dst not in self.nodes:
            return
        e = self.edges.get((src, dst))
        if e is None:
            e = self.edges[(src, dst)] = Edge(src, dst, kind)
        e.evidence.add(evidence)
        if columns:
            e.columns.update(columns)

    def succ(self, nid: str) -> list[Edge]:
        return [e for (s, _d), e in self.edges.items() if s == nid]

    def pred(self, nid: str) -> list[Edge]:
        return [e for (_s, d), e in self.edges.items() if d == nid]


# ---------------------------------------------------------------------------------------------- UC lineage

def uc_lineage() -> dict:
    """Live system tables -> lineage-sync snapshot -> unavailable (the parsed migrated code still covers it)."""
    def loader() -> dict:
        s = get_settings()
        params = {"cat": s.catalog, "sch": s.schema}
        try:
            t = query(
                "SELECT source_table_full_name AS src, target_table_full_name AS dst, entity_type, MAX(event_time) AS event_time "
                "FROM system.access.table_lineage WHERE event_date >= date_sub(current_date(), 90) "
                "AND source_table_full_name IS NOT NULL AND target_table_full_name IS NOT NULL "
                "AND ((target_table_catalog = :cat AND target_table_schema = :sch) OR (source_table_catalog = :cat AND source_table_schema = :sch)) "
                "GROUP BY ALL LIMIT 500", params)
            c = query(
                "SELECT source_table_full_name AS src, source_column_name AS src_col, target_table_full_name AS dst, "
                "target_column_name AS dst_col, MAX(event_time) AS event_time FROM system.access.column_lineage "
                "WHERE event_date >= date_sub(current_date(), 90) AND target_table_catalog = :cat AND target_table_schema = :sch "
                "AND source_table_full_name IS NOT NULL GROUP BY ALL LIMIT 1000", params)
            if t:
                return {"status": "live", "source": "system.access.table_lineage / column_lineage", "reason": None,
                        "table_edges": t, "column_edges": c}
            live_reason = "system lineage has no events for this schema yet"
        except Exception as exc:  # noqa: BLE001
            live_reason = f"system.access lineage not readable here ({type(exc).__name__}: {str(exc)[:160]})"
        try:
            fq = s.fq_schema
            t = query(f"SELECT source_table AS src, target_table AS dst, entity_type, event_time FROM {fq}.uc_table_lineage")
            c = query(f"SELECT source_table AS src, source_column AS src_col, target_table AS dst, target_column AS dst_col, event_time "
                      f"FROM {fq}.uc_column_lineage")
            if t:
                return {"status": "snapshot", "source": f"{fq}.uc_table_lineage (lineage-sync job)", "reason": live_reason,
                        "table_edges": t, "column_edges": c}
            snap_reason = "lineage snapshot is empty"
        except Exception as exc:  # noqa: BLE001
            snap_reason = f"lineage snapshot unreadable ({type(exc).__name__})"
        return {"status": "unavailable", "source": None, "reason": f"{live_reason}; {snap_reason}; using the parsed graph",
                "table_edges": [], "column_edges": []}

    return CACHE.get("uc_lineage", loader)


def _short(name: str | None) -> str:
    return (name or "").split(".")[-1].lower()


# ---------------------------------------------------------------------------------------------- build

_build_lock = threading.Lock()


def graph() -> Graph:
    with _build_lock:
        return CACHE.get("lineage_graph", _build)


def invalidate() -> None:
    for k in ("lineage_graph", "uc_lineage"):
        CACHE._data.pop(k, None)  # noqa: SLF001


def _build() -> Graph:
    from concurrent.futures import ThreadPoolExecutor

    g = Graph()
    with ThreadPoolExecutor(max_workers=3) as pool:
        f_est = pool.submit(estate_repo.load_estate)
        f_tab = pool.submit(estate_repo.load_tables)
        f_ul = pool.submit(uc_lineage)
        est = f_est.result()
        tables, _src, _reason = f_tab.result()
        f_ul.result()
    estate_repo.prefetch_artifacts()
    s = get_settings()
    for t in tables:
        g.node(f"uc:{t['table']}", "table", t["table"], estate_repo.layer_of(t["table"]),
               comment=t.get("comment"), full_name=f"{s.fq_schema}.{t['table']}")
    for m in est.table_mappings:
        for key in ("uc_table", "legacy_table"):
            if f"uc:{m[key]}" in g.nodes:
                g.nodes[f"uc:{m[key]}"].project = m["project_id"]
    for a in est.assets:
        g.node(f"asset:{a['asset_id']}", a["asset_type"], f"{a['asset_id']} {a['asset_name']}", "consumer", a["project_id"],
               asset_id=a["asset_id"], name=a["asset_name"], criticality=a["criticality"], owner=a["owner_team"],
               description=a["description"], legacy_equivalent=a.get("legacy_equivalent"))

    # SAP source systems behind bronze
    for t in tables:
        mt = re.match(r"bronze_sap_(\w+)", t["table"])
        if mt:
            sap = mt.group(1).upper()
            g.node(f"sap:{sap}", "source_system", f"SAP ECC {sap}", "sap", None, system="SAP ECC")
    # legacy artifacts
    for art in est.artifacts:
        try:
            p = estate_repo.parsed_artifact(art["artifact_id"])
        except Exception as exc:  # noqa: BLE001 - one bad file never breaks the graph
            log.warning("artifact %s not parsed: %s", art["artifact_id"], exc)
            continue
        a = p["analysis"]
        proj = art["project_id"]
        if art["artifact_type"] == "informatica_xml":
            for src in a["sources"]:
                stg = src["name"]
                g.node(f"stg:{stg}", "legacy_stage", stg, "legacy", proj, db=src["db"], description=src["description"])
                sap = stg.replace("STG_", "")
                g.node(f"sap:{sap}", "source_system", f"SAP ECC {sap}", "sap", None, system="SAP ECC")
                g.edge(f"sap:{sap}", f"stg:{stg}", "staged", "informatica_xml")
            for m in a["mappings"]:
                mid = f"infa:{m['name']}"
                wf = next((w["name"] for w in a["workflows"]), None)
                g.node(mid, "legacy_mapping", m["name"], "legacy", proj, artifact_id=art["artifact_id"], workflow=wf,
                       description=m["description"])
                for src in a["sources"]:
                    g.edge(f"stg:{src['name']}", mid, "reads", "informatica_xml")
                for lg in m["logic"]:
                    if lg["kind"] == "lookup" and lg["details"].get("table"):
                        lt = lg["details"]["table"]
                        nid = f"stg:{lt}" if lt.startswith("STG_") else f"ora:{lt}"
                        g.node(nid, "legacy_stage" if lt.startswith("STG_") else "legacy_target", lt, "legacy", proj)
                        g.edge(nid, mid, "lookup", "informatica_xml")
                for tgt in a["targets"]:
                    g.node(f"ora:{tgt['name']}", "legacy_target", tgt["name"], "legacy", proj, description=tgt["description"])
                    g.edge(mid, f"ora:{tgt['name']}", "writes", "informatica_xml")
                    for fname, fl in m["field_lineage"].get(tgt["name"], {}).get("fields", {}).items():
                        for leaf in fl["sources"]:
                            if ":" in leaf:
                                continue
                            g.col_edges[(f"STG:{leaf}", f"ORA:{tgt['name']}.{fname}")].add("informatica_xml")
        elif art["artifact_type"] == "sql_script":
            proc = (a.get("procedure") or {}).get("name") or art["legacy_object"]
            pid = f"proc:{proc}"
            g.node(pid, "legacy_procedure", proc, "legacy", proj, artifact_id=art["artifact_id"])
            for r in a["reads"]:
                if EXCLUDED_LEGACY.search(r):
                    continue
                g.node(f"ora:{_short(r).upper()}", "legacy_target", _short(r).upper(), "legacy", proj)
                g.edge(f"ora:{_short(r).upper()}", pid, "reads", "sql_script")
            for w in a["writes"]:
                if EXCLUDED_LEGACY.search(w):
                    continue
                g.node(f"ora:{_short(w).upper()}", "legacy_target", _short(w).upper(), "legacy", proj)
                g.edge(pid, f"ora:{_short(w).upper()}", "writes", "sql_script")
        elif art["artifact_type"] == "shell_script":
            sid = f"script:{art['file_name']}"
            g.node(sid, "legacy_script", art["file_name"], "legacy", proj, artifact_id=art["artifact_id"], cron=(a.get("cron") or {}).get("expression"))
            for wf in a["workflows"]:
                for mid, n in list(g.nodes.items()):
                    if n.kind == "legacy_mapping" and n.meta.get("workflow") == wf:
                        g.edge(sid, mid, "runs", "shell_script")
            for proc in a["procedures"]:
                g.node(f"proc:{proc}", "legacy_procedure", proc, "legacy", proj)
                g.edge(sid, f"proc:{proc}", "runs", "shell_script")
        elif art["artifact_type"] == "python_script":
            sid = f"script:{art['file_name']}"
            g.node(sid, "legacy_script", art["file_name"], "legacy", proj, artifact_id=art["artifact_id"])
            if any("tcurr" in f["path"].lower() or "fx" in (a.get("docstring") or "").lower() for f in a["files_written"]) or "STG_TCURR" in (a.get("docstring") or ""):
                g.node("stg:STG_TCURR", "legacy_stage", "STG_TCURR", "legacy", proj)
                g.edge(sid, "stg:STG_TCURR", "writes", "python_script")
        elif art["artifact_type"] == "databricks_sql":
            for st in a["statements"]:
                tgt = _short(st.get("target"))
                if not tgt or f"uc:{tgt}" not in g.nodes:
                    continue
                for srct in st.get("sources", []):
                    if f"uc:{_short(srct)}" in g.nodes:
                        g.edge(f"uc:{_short(srct)}", f"uc:{tgt}", "derives", "parsed_migrated_code")
                for c in st.get("columns", []):
                    for srcc in c["sources"]:
                        st_, col = srcc.split(".", 1)
                        if f"uc:{st_.lower()}" in g.nodes:
                            g.col_edges[(f"{st_.lower()}.{col.lower()}", f"{tgt}.{c['column'].lower()}")].add("parsed_migrated_code")
    # orchestration / consumers from the asset catalog
    for d in est.dependencies:
        aid = f"asset:{d['asset_id']}"
        if d["direction"] == "reads_asset":
            g.edge(f"asset:{d['object_name']}", aid, "feeds", "asset_catalog")
            continue
        tid = f"uc:{d['object_name']}"
        if d["direction"] == "writes":
            g.edge(aid, tid, "writes", "asset_catalog")
        else:
            g.edge(tid, aid, "reads", "asset_catalog", [d["column_name"]] if d.get("column_name") else None)
            g.consumers[d["object_name"]].append({"asset_id": d["asset_id"], "column": d.get("column_name")})
    ingest = next((a for a in est.assets if a["asset_id"] == "JOB-ING-01"), None)
    if ingest:
        for nid, n in g.nodes.items():
            if n.kind == "source_system":
                g.edge(nid, "asset:JOB-ING-01", "reads", "asset_catalog")
    # legacy -> migrated
    for m in est.table_mappings:
        legacy_ora = f"ora:{m['legacy_table'].replace('legacy_', '').upper()}"
        if legacy_ora in g.nodes:
            g.edge(legacy_ora, f"uc:{m['legacy_table']}", "snapshot_export", "migration_mapping")
            g.edge(legacy_ora, f"uc:{m['uc_table']}", "replaced_by", "migration_mapping")
        g.edge(f"infa:{m['legacy_mapping']}", f"asset:{m['migrated_by']}", "migrated_to", "migration_mapping")
        for c in est.columns_for(m["mapping_id"]):
            g.col_edges[(f"ORA:{legacy_ora[4:]}.{c['legacy_column']}", f"{m['uc_table']}.{c['uc_column']}")].add("migration_mapping")
    for a in est.assets:
        leq = (a.get("legacy_equivalent") or "").upper()
        for nid, n in g.nodes.items():
            if n.kind == "legacy_procedure" and n.label.split(".")[-1].upper() in leq:
                g.edge(nid, f"asset:{a['asset_id']}", "migrated_to", "migration_mapping")
    # Unity Catalog lineage
    ul = uc_lineage()
    g.uc_lineage = {k: ul[k] for k in ("status", "source", "reason")} | {"table_edges": len(ul["table_edges"]),
                                                                         "column_edges": len(ul["column_edges"])}
    ev = "uc_system_lineage" if ul["status"] == "live" else "uc_lineage_snapshot"
    for r in ul["table_edges"]:
        a, b = _short(r["src"]), _short(r["dst"])
        if f"uc:{a}" in g.nodes and f"uc:{b}" in g.nodes:
            g.edge(f"uc:{a}", f"uc:{b}", "derives", ev)
    for r in ul["column_edges"]:
        a, b = _short(r["src"]), _short(r["dst"])
        if f"uc:{a}" in g.nodes and f"uc:{b}" in g.nodes and r.get("src_col") and r.get("dst_col"):
            g.col_edges[(f"{a}.{r['src_col'].lower()}", f"{b}.{r['dst_col'].lower()}")].add(ev)
    return g


# ---------------------------------------------------------------------------------------------- query

def resolve(ref: str) -> str | None:
    """Accepts a node id, a table name, an asset id, a mapping / procedure / script name or a legacy table name."""
    g = graph()
    r = (ref or "").strip()
    if r in g.nodes:
        return r
    low = r.lower()
    for prefix in ("uc:", "asset:", "infa:", "proc:", "script:", "ora:", "stg:", "sap:"):
        cand = prefix + (r if prefix in ("asset:", "infa:", "proc:", "script:") else low if prefix == "uc:" else r.upper())
        if cand in g.nodes:
            return cand
    tail = low.split(".")[-1]
    for nid, n in g.nodes.items():
        if n.label.lower() == low or n.label.lower().split(" ")[0] == low or nid.lower().endswith(":" + tail):
            return nid
    return None


def node_dict(n: Node) -> dict:
    return {"id": n.id, "kind": n.kind, "label": n.label, "layer": n.layer, "project": n.project, **{k: v for k, v in n.meta.items() if v is not None}}


def edge_dict(e: Edge) -> dict:
    return {"from": e.src, "to": e.dst, "kind": e.kind, "evidence": sorted(e.evidence), "columns": sorted(e.columns)}


def subgraph(ref: str, direction: str = "both", depth: int = 4) -> dict:
    g = graph()
    start = resolve(ref)
    if start is None:
        raise KeyError(ref)
    depth = max(1, min(int(depth), 8))
    rank = {start: 0}
    keep_edges: list[Edge] = []
    for sign, step in ((-1, "up"), (1, "down")):
        if direction not in ("both", step):
            continue
        q = deque([(start, 0)])
        seen = {start}
        while q:
            nid, d = q.popleft()
            if d >= depth:
                continue
            nxt = g.pred(nid) if step == "up" else g.succ(nid)
            for e in nxt:
                other = e.src if step == "up" else e.dst
                keep_edges.append(e)
                if other not in seen:
                    seen.add(other)
                    rank.setdefault(other, sign * (d + 1))
                    q.append((other, d + 1))
    ids = set(rank)
    edges = [edge_dict(e) for e in {(e.src, e.dst): e for e in keep_edges if e.src in ids and e.dst in ids}.values()]
    by_rank: dict[int, list[str]] = defaultdict(list)
    for nid, r in rank.items():
        by_rank[r].append(nid)
    nodes = []
    for r in sorted(by_rank):
        for i, nid in enumerate(sorted(by_rank[r], key=lambda x: (g.nodes[x].layer, x))):
            nd = node_dict(g.nodes[nid])
            nd.update({"rank": r, "x": (r - min(by_rank)) * 260, "y": i * 92})
            nodes.append(nd)
    up = [n for n in nodes if n["rank"] < 0]
    down = [n for n in nodes if n["rank"] > 0]
    evidence = sorted({ev for e in edges for ev in e["evidence"]})
    return {"focus": node_dict(g.nodes[start]), "direction": direction, "depth": depth, "nodes": nodes, "edges": edges,
            "upstream": [{"id": n["id"], "kind": n["kind"], "label": n["label"], "hops": -n["rank"]} for n in up],
            "downstream": [{"id": n["id"], "kind": n["kind"], "label": n["label"], "hops": n["rank"]} for n in down],
            "evidence_sources": evidence, "uc_lineage": g.uc_lineage}


def column_lineage(table: str, column: str, direction: str = "both", depth: int = 6) -> dict:
    g = graph()
    key = f"{table.lower()}.{column.lower()}"
    fwd: dict[str, list[tuple[str, set]]] = defaultdict(list)
    back: dict[str, list[tuple[str, set]]] = defaultdict(list)
    for (a, b), ev in g.col_edges.items():
        fwd[a.lower() if not a.startswith(("STG:", "ORA:")) else a].append((b, ev))
        back[b.lower() if not b.startswith(("STG:", "ORA:")) else b].append((a, ev))
    out = {"column": key, "upstream": [], "downstream": [], "consumers": []}
    for step, adj in (("upstream", back), ("downstream", fwd)):
        if direction not in ("both", step):
            continue
        q, seen = deque([(key, 0)]), {key}
        while q:
            c, d = q.popleft()
            if d >= depth:
                continue
            for nxt, ev in adj.get(c, []):
                if nxt not in seen:
                    seen.add(nxt)
                    out[step].append({"column": nxt, "from": c, "hops": d + 1, "evidence": sorted(ev)})
                    q.append((nxt, d + 1))
    cols = {key} | {x["column"] for x in out["downstream"]}
    for c in cols:
        if c.startswith(("STG:", "ORA:")):
            continue
        t, col = c.split(".", 1)
        for cons in g.consumers.get(t, []):
            if cons["column"] is None or cons["column"].lower() == col:
                out["consumers"].append({"asset_id": cons["asset_id"], "via": c, "column_specific": cons["column"] is not None})
    return out


def overview() -> dict:
    g = graph()
    kinds: dict[str, int] = defaultdict(int)
    for n in g.nodes.values():
        kinds[n.kind] += 1
    ev: dict[str, int] = defaultdict(int)
    for e in g.edges.values():
        for x in e.evidence:
            ev[x] += 1
    return {"nodes": len(g.nodes), "edges": len(g.edges), "column_edges": len(g.col_edges), "by_kind": dict(kinds),
            "edges_by_evidence": dict(ev), "uc_lineage": g.uc_lineage,
            "focusable": sorted([{"id": n.id, "label": n.label, "kind": n.kind, "layer": n.layer, "project": n.project}
                                 for n in g.nodes.values()], key=lambda x: (x["layer"], x["id"]))}
