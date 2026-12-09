"""Legacy-vs-migrated logic comparison: Informatica mapping (parsed XML) against the migrated Databricks SQL.

Deterministic rules, each producing a typed finding with the legacy evidence and the migrated SQL fragment:

* ``filter_dropped`` / ``router_not_migrated`` / ``source_filter_dropped``: a legacy row filter whose columns are
  never referenced by any WHERE / JOIN of the migrated chain;
* ``aggregation_missing`` / ``grain_changed``: a legacy Aggregator with no (or a different) GROUP BY;
* ``scd1_not_preserved``: a legacy Update Strategy (insert-else-update) with no de-duplication in the migrated chain;
* ``lookup_condition_changed``: constants or date functions in the lookup condition differ from the migrated join;
* ``lookup_multiple_match``: the legacy lookup returns one row per match policy; the migrated join returns all;
* ``lookup_default_changed``: ``IIF(ISNULL(lookup), <const>, ...)`` vs ``COALESCE(..., <other const>)``;
* ``null_handling_dropped``: legacy ``IIF(ISNULL(x), 0, x)`` / NVL on a column the migrated SQL leaves nullable;
* ``unknown_member_missing``: the legacy session pre-SQL seeds a -1 member the migrated code never creates.
"""
from __future__ import annotations

import re

from backend.analysis import estate_repo
from backend.analysis.informatica import expression_refs

# legacy staging / lookup table -> migrated equivalent (bronze_sap_bseg carries the BKPF header fields joined on)
EQUIV = {"STG_TCURR": "bronze_fx_rates", "W_CUSTOMER_D": "gold_customer_dim", "STG_BKPF": "bronze_sap_bseg"}
_NULL_SAFE_LEGACY = re.compile(r"IIF\s*\(\s*ISNULL\s*\(|NVL\s*\(", re.IGNORECASE)
_NULL_SAFE_SQL = re.compile(r"COALESCE\s*\(|NVL\s*\(|IFNULL\s*\(|NVL2\s*\(|IS\s+NULL\s+THEN", re.IGNORECASE)
_DEFAULT = re.compile(r"IIF\s*\(\s*ISNULL\s*\(\s*(\w+)\s*\)\s*,\s*('[^']*'|-?\d+(?:\.\d+)?)\s*,", re.IGNORECASE)
_COALESCE_CONST = re.compile(r"COALESCE\s*\((.+),\s*('[^']*'|-?\d+(?:\.\d+)?)\s*\)\s*$", re.IGNORECASE)
_DATE_FUNCS = ("LAST_DAY", "DATE_TRUNC", "TRUNC", "ADD_MONTHS", "DATE_ADD", "DATE_SUB")


def migrated_for(table: str) -> str:
    return EQUIV.get(table) or "bronze_sap_" + table.replace("STG_", "").lower()


def _consts(text: str | None) -> set[str]:
    return {m.strip("'").upper() for m in re.findall(r"'[^']*'", text or "")}


def _word(name: str, text: str) -> bool:
    return re.search(rf"(?<![\w]){re.escape(name.lower())}(?![\w])", (text or "").lower()) is not None


def _chain(uc_table: str) -> list[dict]:
    """Migrated statements that build ``uc_table`` and its migrated upstream tables (target first)."""
    out, seen, todo = [], set(), [uc_table]
    while todo:
        t = todo.pop(0)
        if t in seen:
            continue
        seen.add(t)
        hit = estate_repo.migrated_statement(t)
        if not hit:
            continue
        parsed, st = hit
        out.append({"table": t, "artifact_id": parsed["artifact"]["artifact_id"], "statement": st})
        for src in st.get("sources", []):
            short = src.split(".")[-1].lower()
            if short.startswith(("silver_", "gold_")):
                todo.append(short)
    return out


def _aliases(chain: list[dict], stg_table: str, field: str) -> set[str]:
    """Names a legacy staging field goes by in the migrated chain (bronze column + derived column names)."""
    bronze = migrated_for(stg_table)
    names = {field.lower()}
    frontier = {f"{bronze}.{field.lower()}"}
    for _ in range(4):
        new = set()
        for link in chain:
            for c in link["statement"].get("columns", []):
                if any(s.lower() in frontier for s in c["sources"]):
                    new.add(f"{link['table']}.{c['column'].lower()}")
                    names.add(c["column"].lower())
        if new <= frontier:
            break
        frontier |= new
    return names


def _source_field(mapping: dict, parsed: dict, port: str) -> tuple[str, str] | None:
    for s in parsed["sources"]:
        if any(f["name"] == port for f in s["fields"]):
            return s["name"], port
    return None


def compare(mapping_id: str) -> dict:
    est = estate_repo.load_estate()
    m = est.mapping(mapping_id)
    if m is None:
        raise KeyError(mapping_id)
    hit = estate_repo.informatica_mapping(m["legacy_mapping"])
    if hit is None:
        raise KeyError(m["legacy_mapping"])
    parsed_art, mp = hit
    parsed = parsed_art["analysis"]
    target = m["legacy_table"].replace("legacy_", "").upper()
    fl = mp["field_lineage"].get(target, {"fields": {}, "row_path": []})
    chain = _chain(m["uc_table"])
    final = chain[0]["statement"] if chain else {}
    predicates = []
    for link in chain:
        rl = link["statement"].get("row_logic") or {}
        if rl.get("where"):
            predicates.append(rl["where"])
        predicates += [j["condition"] for j in rl.get("joins", [])]
    pred_text = " \n ".join(predicates)
    findings: list[dict] = []
    cols = est.columns_for(mapping_id)
    by_legacy = {c["legacy_column"]: c for c in cols}

    def add(category: str, severity: str, title: str, legacy: dict, migrated: dict, explanation: str, columns: list[str]):
        findings.append({"finding_id": f"{mapping_id}:{category}:{len(findings) + 1}", "category": category, "severity": severity,
                         "title": title, "legacy": legacy, "migrated": migrated, "explanation": explanation,
                         "affected_columns": columns, "uc_table": m["uc_table"], "legacy_mapping": m["legacy_mapping"]})

    logic = {lg["transformation"]: lg for lg in mp["logic"]}
    # 1. row filters
    for step in fl["row_path"]:
        lg = logic.get(step["transformation"])
        if not lg:
            continue
        conds = []
        if lg["kind"] == "filter":
            conds = [("filter_dropped", lg["details"].get("condition", ""), "high")]
        elif lg["kind"] == "router":
            conds = [("router_not_migrated", g["condition"], "medium") for g in lg["details"].get("groups", []) if g["condition"]]
        elif lg["kind"] == "source_qualifier" and lg["details"].get("source_filter"):
            conds = [("source_filter_dropped", lg["details"]["source_filter"], "medium")]
        for category, cond, sev in conds:
            refs = [r for r in expression_refs(cond) if not r.startswith("STG_") and not r.startswith("$$")]
            fields = [sf for sf in (_source_field(mp, parsed, r) for r in refs) if sf]
            names = set()
            for stg, f in fields:
                names |= _aliases(chain, stg, f)
            present = any(_word(n, pred_text) for n in names) if names else False
            if not present and fields:
                what = {"filter_dropped": f"Legacy filter {lg['transformation']} is not applied in the migrated SQL",
                        "router_not_migrated": f"Legacy router {lg['transformation']} (rows failing '{cond}' go to an error target) is not migrated",
                        "source_filter_dropped": f"Legacy source filter on {lg['transformation']} is not applied"}[category]
                add(category, sev, what, {"transformation": lg["transformation"], "condition": cond, "type": lg["type"]},
                    {"table": m["uc_table"], "predicates": predicates or ["(no WHERE clause)"]},
                    f"The legacy mapping drops rows unless {cond}. No WHERE or JOIN predicate in the migrated chain references "
                    f"{', '.join(sorted(names))}, so those rows now reach {m['uc_table']}.", [])
    # 2. aggregation / grain
    agg = next((logic[s["transformation"]] for s in fl["row_path"] if logic.get(s["transformation"], {}).get("kind") == "aggregate"), None)
    if agg:
        gb = final.get("row_logic", {}).get("group_by", []) if final else []
        if not gb:
            add("aggregation_missing", "high", f"Legacy aggregator {agg['transformation']} has no GROUP BY in the migrated SQL",
                {"transformation": agg["transformation"], "group_by": agg["details"]["group_by"], "aggregates": agg["details"]["aggregates"]},
                {"table": m["uc_table"], "group_by": []},
                f"The legacy load rolls rows up by {', '.join(agg['details']['group_by'])}. The migrated SELECT has no GROUP BY, so "
                f"{m['uc_table']} keeps one row per detail record (finer than its declared grain {m['grain']}).",
                [c["uc_column"] for c in cols if c["compare_mode"] == "numeric"])
        else:
            legacy_names = set()
            for port in agg["details"]["group_by"]:
                sf = _source_field(mp, parsed, port)
                legacy_names |= _aliases(chain, *sf) if sf else {port.lower()}
            missing = [p for p in agg["details"]["group_by"] if not any(_word(n, " ".join(gb)) for n in
                                                                         (_aliases(chain, *_source_field(mp, parsed, p)) if _source_field(mp, parsed, p) else {p.lower()}))]
            if missing:
                add("grain_changed", "high", f"Migrated GROUP BY differs from legacy aggregator {agg['transformation']}",
                    {"transformation": agg["transformation"], "group_by": agg["details"]["group_by"]}, {"table": m["uc_table"], "group_by": gb},
                    f"Legacy groups by {', '.join(agg['details']['group_by'])}; the migrated query does not group by {', '.join(missing)}.", [])
    # 3. update strategy (SCD type 1)
    upd = next((lg for lg in mp["logic"] if lg["kind"] == "update_strategy" and "DD_UPDATE" in (lg["details"].get("expression") or "")), None)
    if upd:
        dedup = any(re.search(r"QUALIFY|PARTITION\s+BY|GROUP\s+BY|SELECT\s+DISTINCT", link["statement"]["sql"], re.IGNORECASE) for link in chain)
        if not dedup:
            add("scd1_not_preserved", "high", f"Insert-else-update ({upd['transformation']}) became an append of every version",
                {"transformation": upd["transformation"], "expression": upd["details"]["expression"]},
                {"table": m["uc_table"], "statements": [link["table"] for link in chain]},
                f"The legacy mapping overwrites a changed customer in place (SCD type 1), keeping one row per {m['natural_key']}. "
                "The migrated chain keeps every CDC version (no QUALIFY / ROW_NUMBER partition / GROUP BY), so the natural key repeats.",
                [k.strip() for k in m["natural_key"].split(",")])
    # 4. lookups
    for lg in mp["logic"]:
        if lg["kind"] != "lookup":
            continue
        ltab = lg["details"]["table"]
        if ltab == target:
            continue        # self-lookup of an SCD load: covered by the update-strategy rule
        eq = migrated_for(ltab)
        join = None
        for link in chain:
            for j in (link["statement"].get("row_logic") or {}).get("joins", []):
                if j["table"].lower() == eq:
                    join = {**j, "in": link["table"]}
        if join is None:
            add("lookup_not_migrated", "medium", f"Lookup {lg['transformation']} on {ltab} has no join to {eq}",
                {"transformation": lg["transformation"], "table": ltab, "condition": lg["details"]["condition"]}, {"table": m["uc_table"]},
                f"The legacy lookup on {ltab} has no equivalent join in the migrated SQL.", [])
            continue
        legacy_c = _consts(lg["details"].get("sql_override")) | _consts(lg["details"].get("condition"))
        mig_c = _consts(join["condition"])
        added_funcs = [f for f in _DATE_FUNCS if f in join["condition"].upper() and f not in (lg["details"].get("condition") or "").upper()]
        if (legacy_c - mig_c and mig_c - legacy_c) or added_funcs:
            parts = []
            if legacy_c - mig_c:
                parts.append(f"legacy filters the lookup on {sorted(legacy_c - mig_c)} while the migrated join uses {sorted(mig_c - legacy_c)}")
            if added_funcs:
                parts.append(f"the migrated join wraps its date in {', '.join(added_funcs)}()")
            affected = [c["uc_column"] for c in cols if any(lg["transformation"] in s for s in
                                                            fl["fields"].get(c["legacy_column"], {}).get("transformations", []))]
            add("lookup_condition_changed", "high", f"Lookup {lg['transformation']} matches different rows than the migrated join to {eq}",
                {"transformation": lg["transformation"], "table": ltab, "condition": lg["details"]["condition"],
                 "sql_override": lg["details"].get("sql_override")},
                {"table": join["in"], "join": join["condition"]},
                "; ".join(parts) + f". Values derived from {ltab} ({', '.join(affected) or 'see lineage'}) will differ.", affected)
        policy = (lg["details"].get("multiple_match") or "")
        if policy.startswith("Use ") and join["kind"] in ("LEFT", "INNER"):
            add("lookup_multiple_match", "medium", f"Lookup {lg['transformation']} returns one row per match; the migrated {join['kind']} JOIN returns all",
                {"transformation": lg["transformation"], "policy": policy, "condition": lg["details"]["condition"]},
                {"table": join["in"], "join": join["condition"]},
                f"PowerCenter's '{policy}' policy guarantees one {ltab} row per input row. The migrated join to {eq} multiplies rows "
                f"whenever {eq} repeats the join key, so check {eq} for duplicate keys.", [])
    # 5. lookup defaults + null handling, per column
    expr_ports = {}
    for t in mp["transformations"]:
        for p in t["ports"]:
            if p["expression"]:
                expr_ports[(t["name"], p["name"])] = p["expression"]
    lookup_return = {c["to_field"] for c in mp["connectors"] if logic.get(c["from_instance"], {}).get("kind") == "lookup"}
    null_cols = []
    for legacy_col, fld in fl["fields"].items():
        cm = by_legacy.get(legacy_col)
        if not cm or cm["compare_mode"] in ("ignore",):
            continue
        mexpr = next((c for c in final.get("columns", []) if c["column"].lower() == cm["uc_column"].lower()), None)
        if mexpr is None:
            continue
        upstream_exprs = [mexpr["expression"]]
        for src in mexpr["sources"]:
            t, col = src.split(".", 1)
            up = estate_repo.migrated_statement(t)
            if up:
                uc = next((c for c in up[1].get("columns", []) if c["column"].lower() == col.lower()), None)
                if uc:
                    upstream_exprs.append(uc["expression"])
        legacy_exprs = [c["expression"] for c in fld["chain"]]
        for e in legacy_exprs:
            d = _DEFAULT.search(e or "")
            if d and d.group(1) in lookup_return:
                legacy_default = d.group(2).strip("'")
                mc = _COALESCE_CONST.search(mexpr["expression"])
                mig_default = mc.group(2).strip("'") if mc else None
                if mig_default != legacy_default:
                    add("lookup_default_changed", "high",
                        f"{cm['uc_column']}: no-match default changed from {legacy_default} to {mig_default if mig_default is not None else 'NULL'}",
                        {"expression": e, "column": legacy_col}, {"table": m["uc_table"], "expression": mexpr["expression"]},
                        f"When the lookup finds no match the legacy load writes {legacy_default} (the unspecified member); the migrated SQL writes "
                        f"{mig_default if mig_default is not None else 'NULL'}. Reports that filter on {legacy_default} lose these rows and the "
                        f"value has no matching dimension row.", [cm["uc_column"]])
        legacy_safe = any(_NULL_SAFE_LEGACY.search(e or "") and not (_DEFAULT.search(e or "") and _DEFAULT.search(e).group(1) in lookup_return)
                          for e in legacy_exprs)
        if legacy_safe and not any(_NULL_SAFE_SQL.search(e) for e in upstream_exprs):
            null_cols.append((cm["uc_column"], [e for e in legacy_exprs if _NULL_SAFE_LEGACY.search(e or "")][0], mexpr["expression"]))
    if null_cols:
        add("null_handling_dropped", "high" if len(null_cols) > 1 else "medium",
            f"Null handling dropped on {', '.join(c[0] for c in null_cols)}",
            {"expressions": {c[0]: c[1] for c in null_cols}}, {"table": m["uc_table"], "expressions": {c[0]: c[2] for c in null_cols}},
            "The legacy mapping replaces missing source values with 0 before aggregating; the migrated SQL keeps NULL, so totals, "
            "derived columns (an addition with a NULL operand is NULL) and null counts differ.", [c[0] for c in null_cols])
    # 6. unknown member seeded by session pre-SQL
    for sess in parsed.get("sessions", []):
        for w in sess["writers"]:
            if w["target"] == target and w.get("pre_sql") and re.search(r"SELECT\s+-1", w["pre_sql"], re.IGNORECASE):
                if not any("-1" in link["statement"]["sql"] for link in chain):
                    add("unknown_member_missing", "medium", f"Unspecified member -1 of {target} is not created",
                        {"session": sess["name"], "pre_sql": w["pre_sql"]}, {"table": m["uc_table"]},
                        f"The legacy session seeds a -1 'unspecified' row before loading {target}; fact rows with an unknown customer point "
                        f"to it. {m['uc_table']} has no such row.", ["customer_key"])
    flagged = {c for f in findings for c in f["affected_columns"]}
    columns = []
    for cm in cols:
        fld = fl["fields"].get(cm["legacy_column"], {})
        mexpr = next((c for c in final.get("columns", []) if c["column"].lower() == cm["uc_column"].lower()), None)
        columns.append({"legacy_column": cm["legacy_column"], "uc_column": cm["uc_column"], "legacy_rule": cm["legacy_rule"],
                        "legacy_chain": [c["expression"] for c in fld.get("chain", [])], "legacy_sources": fld.get("sources", []),
                        "migrated_expression": mexpr["expression"] if mexpr else None,
                        "migrated_sources": mexpr["sources"] if mexpr else [],
                        "status": "discrepancy" if cm["uc_column"] in flagged else "consistent"})
    sev_rank = {"high": 0, "medium": 1, "low": 2}
    findings.sort(key=lambda f: (sev_rank.get(f["severity"], 3), f["finding_id"]))
    return {"mapping_id": mapping_id, "project_id": m["project_id"], "legacy_mapping": m["legacy_mapping"], "legacy_target": target,
            "uc_table": m["uc_table"], "legacy_artifact_id": parsed_art["artifact"]["artifact_id"],
            "migrated_chain": [{"table": c["table"], "artifact_id": c["artifact_id"], "sql": c["statement"]["sql"],
                                "row_logic": c["statement"].get("row_logic")} for c in chain],
            "legacy_row_path": fl["row_path"], "findings": findings, "columns": columns,
            "summary": {"findings": len(findings), "high": sum(1 for f in findings if f["severity"] == "high"),
                        "columns_compared": len(columns), "columns_with_discrepancy": len(flagged)}}
