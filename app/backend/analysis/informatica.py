"""Informatica PowerCenter XML export parser -> transformation graph + field-level lineage.

Reads POWERMART / REPOSITORY / FOLDER / SOURCE / TARGET / MAPPING (TRANSFORMATION, INSTANCE, CONNECTOR,
MAPPINGVARIABLE) / SESSION / WORKFLOW with ``defusedxml`` (no entity expansion, no external DTDs).

The output is plain JSON:

* ``mappings[].nodes / edges``: instance-level graph (sources -> transformations -> targets) with a layered
  layout, for the Legacy logic explorer and the lineage graph;
* ``mappings[].logic``: one business-relevant summary per transformation (filter condition, lookup table +
  condition + default, aggregator group-by, joiner condition, router groups, sequence start, update strategy);
* ``mappings[].field_lineage``: for every target field, the expression chain back to source fields, lookups
  and sequences, plus the row-affecting steps (filters, routers, aggregators, joins) on the target's path.
"""
from __future__ import annotations

import re
from collections import defaultdict, deque
from typing import Any

from defusedxml import ElementTree as SafeET

_FUNCS = {"IIF", "ISNULL", "LTRIM", "RTRIM", "INITCAP", "UPPER", "LOWER", "ROUND", "SUM", "COUNT", "MAX", "MIN", "AVG",
          "TO_DATE", "TO_CHAR", "DECODE", "IN", "NVL", "SUBSTR", "LENGTH", "TRUNC", "ABS", "CONCAT", "LAST_DAY", "ADD_TO_DATE"}
_KEYWORDS = {"AND", "OR", "NOT", "NULL", "TRUE", "FALSE", "DD_INSERT", "DD_UPDATE", "DD_DELETE", "DD_REJECT", "SESSSTARTTIME",
             "SYSDATE", "IS", "LIKE"}
_IDENT = re.compile(r"\$\$\w+|[A-Za-z_][A-Za-z0-9_]*")
_STRING = re.compile(r"'(?:[^']|'')*'")

LOGIC_KIND = {
    "Source Qualifier": "source_qualifier", "Expression": "expression", "Filter": "filter", "Lookup Procedure": "lookup",
    "Aggregator": "aggregate", "Joiner": "join", "Router": "router", "Sequence": "sequence", "Update Strategy": "update_strategy",
    "Sorter": "sort", "Normalizer": "normalize", "Union": "union", "Rank": "rank",
}
ROW_AFFECTING = {"filter", "router", "aggregate", "join", "source_qualifier", "update_strategy"}


def expression_refs(expr: str | None) -> list[str]:
    """Port names an Informatica expression references (string literals, functions and keywords removed)."""
    if not expr:
        return []
    body = _STRING.sub("''", expr)
    out: list[str] = []
    for m in _IDENT.finditer(body):
        tok = m.group(0)
        rest = body[m.end():].lstrip()
        if tok.startswith("$$"):
            out.append(tok)
            continue
        if tok.upper() in _FUNCS and rest.startswith("("):
            continue
        if tok.upper() in _KEYWORDS or tok.isdigit():
            continue
        if tok not in out:
            out.append(tok)
    return out


def _attrs(el) -> dict[str, str]:
    return {a.get("NAME"): a.get("VALUE", "") for a in el.findall("TABLEATTRIBUTE")}


def _field(el, kind: str) -> dict:
    return {"name": el.get("NAME"), "datatype": el.get("DATATYPE"), "precision": el.get("PRECISION"),
            "keytype": el.get("KEYTYPE"), "nullable": el.get("NULLABLE"), "description": el.get("DESCRIPTION") or "",
            "kind": kind}


def parse(xml_text: str, artifact_id: str = "") -> dict:
    root = SafeET.fromstring(xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text)
    if root.tag != "POWERMART":
        raise ValueError(f"not a PowerCenter export (root element {root.tag})")
    repo = root.find("REPOSITORY")
    folder = repo.find("FOLDER") if repo is not None else None
    if folder is None:
        raise ValueError("export has no FOLDER")
    sources = [{"name": s.get("NAME"), "db": s.get("DBDNAME"), "description": s.get("DESCRIPTION") or "",
                "fields": [_field(f, "source") for f in s.findall("SOURCEFIELD")]} for s in folder.findall("SOURCE")]
    targets = [{"name": t.get("NAME"), "description": t.get("DESCRIPTION") or "",
                "fields": [_field(f, "target") for f in t.findall("TARGETFIELD")]} for t in folder.findall("TARGET")]
    mappings = [_parse_mapping(m, sources, targets) for m in folder.findall("MAPPING")]
    sessions = []
    for s in folder.findall("SESSION"):
        writers = []
        for ext in s.findall("SESSIONEXTENSION"):
            if ext.get("TYPE") != "WRITER":
                continue
            conn = ext.find("CONNECTIONREFERENCE")
            at = {a.get("NAME"): a.get("VALUE", "") for a in ext.findall("ATTRIBUTE")}
            writers.append({"target": ext.get("SINSTANCENAME"), "connection": conn.get("CONNECTIONNAME") if conn is not None else None,
                            "pre_sql": at.get("Pre SQL") or None, "truncate": at.get("Truncate target table option") == "YES",
                            "load_type": at.get("Target load type")})
        at = {a.get("NAME"): a.get("VALUE", "") for a in s.findall("ATTRIBUTE")}
        sessions.append({"name": s.get("NAME"), "mapping": s.get("MAPPINGNAME"), "description": s.get("DESCRIPTION") or "",
                         "writers": writers, "treat_source_rows_as": at.get("Treat source rows as"),
                         "parameter_file": at.get("Parameter Filename") or None, "source_connection": at.get("Source connection")})
    schedulers = {}
    for sc in folder.findall("SCHEDULER"):
        start = sc.find("SCHEDULEINFO/STARTOPTIONS")
        rec = sc.find("SCHEDULEINFO/SCHEDULEOPTIONS/RECURRING")
        schedulers[sc.get("NAME")] = {"name": sc.get("NAME"), "start_time": start.get("STARTTIME") if start is not None else None,
                                      "every_days": rec.get("DAYS") if rec is not None else None}
    workflows = []
    for wf in folder.findall("WORKFLOW"):
        workflows.append({
            "name": wf.get("NAME"), "description": wf.get("DESCRIPTION") or "", "server": wf.get("SERVERNAME"),
            "scheduler": schedulers.get(wf.get("SCHEDULERNAME"), {"name": wf.get("SCHEDULERNAME")}),
            "tasks": [{"name": t.get("NAME"), "type": t.get("TASKTYPE"), "task": t.get("TASKNAME")} for t in wf.findall("TASKINSTANCE")],
            "links": [{"from": l.get("FROMTASK"), "to": l.get("TOTASK"), "condition": l.get("CONDITION") or ""} for l in wf.findall("WORKFLOWLINK")],
        })
    by_type: dict[str, int] = defaultdict(int)
    for m in mappings:
        for t in m["transformations"]:
            by_type[t["type"]] += 1
    return {
        "artifact_id": artifact_id, "kind": "informatica_xml",
        "exported": root.get("CREATION_DATE"), "repository": repo.get("NAME"), "folder": folder.get("NAME"),
        "folder_description": folder.get("DESCRIPTION") or "",
        "sources": sources, "targets": targets, "mappings": mappings, "sessions": sessions, "workflows": workflows,
        "stats": {"transformations": sum(by_type.values()), "by_type": dict(by_type),
                  "connectors": sum(len(m["connectors"]) for m in mappings), "sources": len(sources), "targets": len(targets)},
    }


def _parse_mapping(m, sources: list[dict], targets: list[dict]) -> dict:
    transformations = []
    for t in m.findall("TRANSFORMATION"):
        transformations.append({
            "name": t.get("NAME"), "type": t.get("TYPE"), "description": t.get("DESCRIPTION") or "",
            "ports": [{"name": f.get("NAME"), "porttype": f.get("PORTTYPE"), "datatype": f.get("DATATYPE"),
                       "expression": f.get("EXPRESSION"), "expression_type": f.get("EXPRESSIONTYPE"), "group": f.get("GROUP"),
                       "default": f.get("DEFAULTVALUE") or ""} for f in t.findall("TRANSFORMFIELD")],
            "attributes": _attrs(t),
            "groups": [{"name": g.get("NAME"), "type": g.get("TYPE"), "expression": g.get("EXPRESSION") or ""} for g in t.findall("GROUP")],
        })
    instances = [{"name": i.get("NAME"), "transformation_name": i.get("TRANSFORMATION_NAME"),
                  "transformation_type": i.get("TRANSFORMATION_TYPE"), "type": i.get("TYPE"),
                  "associated_sources": [a.get("NAME") for a in i.findall("ASSOCIATED_SOURCE_INSTANCE")]}
                 for i in m.findall("INSTANCE")]
    connectors = [{"from_instance": c.get("FROMINSTANCE"), "from_field": c.get("FROMFIELD"),
                   "to_instance": c.get("TOINSTANCE"), "to_field": c.get("TOFIELD")} for c in m.findall("CONNECTOR")]
    variables = [{"name": v.get("NAME"), "default": v.get("DEFAULTVALUE"), "description": v.get("DESCRIPTION") or ""}
                 for v in m.findall("MAPPINGVARIABLE")]
    mapping = {"name": m.get("NAME"), "description": m.get("DESCRIPTION") or "", "variables": variables,
               "transformations": transformations, "instances": instances, "connectors": connectors}
    tmap = {t["name"]: t for t in transformations}
    mapping["logic"] = [_logic(t) for t in transformations]
    mapping["nodes"], mapping["edges"] = _graph(instances, connectors, tmap, sources, targets)
    mapping["field_lineage"] = _field_lineage(instances, connectors, tmap, targets)
    return mapping


def _logic(t: dict) -> dict:
    kind = LOGIC_KIND.get(t["type"], "other")
    a = t["attributes"]
    outputs = [p for p in t["ports"] if p["expression"] and "OUTPUT" in (p["porttype"] or "") and p["expression"] != p["name"]]
    details: dict[str, Any] = {}
    if kind == "filter":
        details["condition"] = a.get("Filter Condition", "")
        summary = f"Keeps rows where {details['condition']}"
    elif kind == "source_qualifier":
        details = {k: v for k, v in (("join", a.get("User Defined Join")), ("source_filter", a.get("Source Filter")),
                                     ("sql_override", a.get("Sql Query")), ("distinct", a.get("Select Distinct"))) if v}
        parts = []
        if details.get("join"):
            parts.append(f"joins on {details['join']}")
        if details.get("source_filter"):
            parts.append(f"filters {details['source_filter']}")
        if details.get("sql_override"):
            parts.append("uses a SQL override")
        summary = "Reads the source" + (" and " + ", ".join(parts) if parts else " as-is")
    elif kind == "lookup":
        details = {"table": a.get("Lookup table name"), "condition": a.get("Lookup condition"),
                   "sql_override": a.get("Lookup Sql Override") or None, "multiple_match": a.get("Lookup policy on multiple match"),
                   "return_ports": [p["name"] for p in t["ports"] if "LOOKUP/OUTPUT" in (p["porttype"] or "")]}
        summary = f"Looks up {details['table']} where {details['condition']}"
        if details["sql_override"]:
            summary += f" (override: {details['sql_override']})"
    elif kind == "aggregate":
        details = {"group_by": [p["name"] for p in t["ports"] if p["expression_type"] == "GROUPBY"],
                   "aggregates": {p["name"]: p["expression"] for p in outputs if p["expression_type"] != "GROUPBY"}}
        summary = f"Groups by {', '.join(details['group_by'])} and computes " + ", ".join(f"{k} = {v}" for k, v in details["aggregates"].items())
    elif kind == "join":
        details = {"condition": a.get("Join Condition"), "join_type": a.get("Join Type"),
                   "master_ports": [p["name"] for p in t["ports"] if "MASTER" in (p["porttype"] or "")]}
        summary = f"{details['join_type'] or 'Join'} on {details['condition']}"
    elif kind == "router":
        details = {"groups": [{"name": g["name"], "condition": g["expression"], "type": g["type"]} for g in t["groups"] if g["type"] != "INPUT"]}
        summary = "Routes rows: " + "; ".join(f"{g['name']} when {g['condition'] or 'no other group matches'}" for g in details["groups"])
    elif kind == "sequence":
        details = {"start": a.get("Start Value"), "increment": a.get("Increment By"), "current": a.get("Current Value")}
        summary = f"Generates surrogate keys from {details['start']} (step {details['increment']})"
    elif kind == "update_strategy":
        details = {"expression": a.get("Update Strategy Expression")}
        summary = f"Flags rows for insert/update with {details['expression']}"
    else:
        details = {"expressions": {p["name"]: p["expression"] for p in outputs}}
        summary = "Derives " + ", ".join(f"{k} = {v}" for k, v in details["expressions"].items()) if outputs else "Passes fields through"
    if kind == "expression":
        details = {"expressions": {p["name"]: p["expression"] for p in outputs}}
    return {"transformation": t["name"], "type": t["type"], "kind": kind, "description": t["description"],
            "summary": summary, "details": details, "row_affecting": kind in ROW_AFFECTING}


def _graph(instances, connectors, tmap, sources, targets) -> tuple[list[dict], list[dict]]:
    inst = {i["name"]: i for i in instances}
    pair_fields: dict[tuple[str, str], list[str]] = defaultdict(list)
    for c in connectors:
        pair_fields[(c["from_instance"], c["to_instance"])].append(f"{c['from_field']}->{c['to_field']}")
    succ: dict[str, set[str]] = defaultdict(set)
    indeg: dict[str, int] = {n: 0 for n in inst}
    for (a, b) in pair_fields:
        if b not in succ[a]:
            succ[a].add(b)
            indeg[b] = indeg.get(b, 0) + 1
    layer = {n: 0 for n in inst}
    q = deque([n for n, d in indeg.items() if d == 0])
    seen = set()
    while q:
        n = q.popleft()
        seen.add(n)
        for s in succ[n]:
            layer[s] = max(layer[s], layer[n] + 1)
            indeg[s] -= 1
            if indeg[s] == 0:
                q.append(s)
    max_layer = max(layer.values()) if layer else 0
    for n, i in inst.items():               # targets in the last column
        if i["type"] == "TARGET":
            layer[n] = max_layer
    rows: dict[int, int] = defaultdict(int)
    nodes = []
    for name in sorted(inst, key=lambda n: (layer[n], n)):
        i = inst[name]
        t = tmap.get(i["transformation_name"])
        kind = "source" if i["type"] == "SOURCE" else "target" if i["type"] == "TARGET" else "transformation"
        summary = _logic(t)["summary"] if t else ""
        fields = (next((s["fields"] for s in sources if s["name"] == name), None) if kind == "source"
                  else next((x["fields"] for x in targets if x["name"] == name), None) if kind == "target"
                  else t["ports"] if t else [])
        nodes.append({"id": name, "label": name, "type": i["transformation_type"], "kind": kind,
                      "logic_kind": LOGIC_KIND.get(i["transformation_type"], kind), "summary": summary,
                      "port_count": len(fields or []), "layer": layer[name], "row": rows[layer[name]],
                      "x": 40 + layer[name] * 250, "y": 30 + rows[layer[name]] * 110})
        rows[layer[name]] += 1
    edges = [{"id": f"{a}->{b}", "from": a, "to": b, "fields": f, "field_count": len(f)} for (a, b), f in pair_fields.items()]
    return nodes, edges


def _field_lineage(instances, connectors, tmap, targets) -> dict:
    inst = {i["name"]: i for i in instances}
    incoming: dict[tuple[str, str], tuple[str, str]] = {}
    preds: dict[str, set[str]] = defaultdict(set)
    for c in connectors:
        incoming[(c["to_instance"], c["to_field"])] = (c["from_instance"], c["from_field"])
        preds[c["to_instance"]].add(c["from_instance"])

    def port_of(i_name: str, field: str) -> dict | None:
        t = tmap.get(inst[i_name]["transformation_name"]) if i_name in inst else None
        return next((p for p in t["ports"] if p["name"] == field), None) if t else None

    def trace(i_name: str, field: str, depth: int, chain: list, leaves: set, seen: set) -> None:
        key = (i_name, field)
        if depth > 40 or key in seen:
            return
        seen.add(key)
        i = inst.get(i_name)
        if i is None:
            return
        if i["type"] == "SOURCE":
            leaves.add(f"{i_name}.{field}")
            return
        t = tmap.get(i["transformation_name"])
        port = port_of(i_name, field)
        if i["type"] == "TARGET" or port is None:
            src = incoming.get(key)
            if src:
                trace(src[0], src[1], depth + 1, chain, leaves, seen)
            return
        ptype = port["porttype"] or ""
        expr = port["expression"]
        if t["type"] == "Lookup Procedure" and "LOOKUP" in ptype:
            cond = t["attributes"].get("Lookup condition", "")
            chain.append({"instance": i_name, "type": t["type"], "port": field,
                          "expression": f"LOOKUP {t['attributes'].get('Lookup table name')}.{field} WHERE {cond}"})
            leaves.add(f"LOOKUP:{t['attributes'].get('Lookup table name')}.{field}")
            for ref in expression_refs(cond):
                rp = port_of(i_name, ref)
                if rp and "INPUT" in (rp["porttype"] or "") and "LOOKUP" not in (rp["porttype"] or ""):
                    src = incoming.get((i_name, ref))
                    if src:
                        trace(src[0], src[1], depth + 1, chain, leaves, seen)
            return
        if t["type"] == "Sequence":
            chain.append({"instance": i_name, "type": t["type"], "port": field,
                          "expression": f"{field} from {t['attributes'].get('Start Value')} step {t['attributes'].get('Increment By')}"})
            leaves.add(f"SEQUENCE:{i_name}.{field}")
            return
        if t["type"] == "Router" and port.get("group") and port["group"] != "INPUT":
            base = re.sub(r"\d+$", "", field)
            grp = next((g for g in t["groups"] if g["name"] == port["group"]), None)
            if grp and grp["expression"]:
                chain.append({"instance": i_name, "type": t["type"], "port": field, "expression": f"group {grp['name']}: {grp['expression']}"})
            src = incoming.get((i_name, base))
            if src:
                trace(src[0], src[1], depth + 1, chain, leaves, seen)
            return
        if expr and expr != field and "OUTPUT" in ptype:
            chain.append({"instance": i_name, "type": t["type"], "port": field, "expression": expr})
            for ref in expression_refs(expr):
                if ref.startswith("$$"):
                    leaves.add(f"PARAMETER:{ref}")
                    continue
                src = incoming.get((i_name, ref))
                if src:
                    trace(src[0], src[1], depth + 1, chain, leaves, seen)
                else:
                    rp = port_of(i_name, ref)
                    if rp and rp["expression"] and rp["name"] != field:
                        trace(i_name, ref, depth + 1, chain, leaves, seen)
            return
        src = incoming.get(key)
        if src:
            trace(src[0], src[1], depth + 1, chain, leaves, seen)

    def upstream(i_name: str) -> list[str]:
        out, q, seen = [], deque([i_name]), {i_name}
        while q:
            n = q.popleft()
            for p in sorted(preds.get(n, ())):
                if p not in seen:
                    seen.add(p)
                    out.append(p)
                    q.append(p)
        return out

    result: dict[str, dict] = {}
    for tgt in targets:
        tname = tgt["name"]
        if tname not in inst:
            continue
        row_path = []
        for u in upstream(tname):
            t = tmap.get(inst[u]["transformation_name"])
            if t:
                lg = _logic(t)
                if lg["row_affecting"]:
                    row_path.append({"transformation": u, "kind": lg["kind"], "summary": lg["summary"]})
        fields = {}
        for f in tgt["fields"]:
            chain: list = []
            leaves: set = set()
            trace(tname, f["name"], 0, chain, leaves, set())
            fields[f["name"]] = {"chain": list(reversed(chain)), "sources": sorted(leaves),
                                 "transformations": sorted({c["instance"] for c in chain}),
                                 "connected": (tname, f["name"]) in incoming}
        result[tname] = {"fields": fields, "row_path": row_path}
    return result


def transformation_index(parsed: dict) -> dict[str, dict]:
    """``mapping.transformation`` -> {mapping, transformation, type, kind, summary} for grounding and search."""
    out = {}
    for m in parsed.get("mappings", []):
        for lg in m["logic"]:
            out[f"{m['name']}.{lg['transformation']}"] = {"mapping": m["name"], **lg}
    return out
