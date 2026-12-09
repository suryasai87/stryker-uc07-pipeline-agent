"""Automated validation: generate SQL checks for a legacy -> migrated table pair and run them read-only.

Checks (all generated from catalog_table_mapping + catalog_column_mapping, never hand-written per table):

* ``row_count``            legacy vs migrated row counts
* ``key_unique_*``         natural-key uniqueness on both sides
* ``key_coverage``         keys missing from / extra in the migrated table (with sample keys)
* ``null_profile``         null counts per mapped column, both sides
* ``numeric_totals``       SUM of every numeric column, both sides, with tolerance
* ``column_diff:<col>``    row-level mismatches per mapped column over matched keys (numeric tolerance; surrogate
                           keys are compared on their unknown-member semantics, not their values)
* ``referential:<col>``    orphan foreign keys against the declared dimension

Table and column names are inlined only after they were validated against the estate catalog.
"""
from __future__ import annotations

import time
from typing import Any

from backend.analysis import estate_repo
from backend.core.config import get_settings
from backend.core.warehouse import query

# declared logical FKs checked by the referential check: uc table, column, parent table, parent column, legacy equivalent
FOREIGN_KEYS = [
    ("gold_sales_order_fact", "customer_key", "gold_customer_dim", "customer_key",
     ("legacy_w_sales_order_f", "CUSTOMER_WID", "legacy_w_customer_d", "CUSTOMER_WID")),
]


def _q(c: str) -> str:
    return f"`{c}`"


def suite(mapping_id: str) -> dict:
    est = estate_repo.load_estate()
    m = est.mapping(mapping_id)
    if m is None:
        raise KeyError(mapping_id)
    s = get_settings()
    L, M = f"{s.fq_schema}.{m['legacy_table']}", f"{s.fq_schema}.{m['uc_table']}"
    cols = est.columns_for(mapping_id)
    legacy_cols = {c["name"] for c in estate_repo.table_columns(m["legacy_table"])}
    uc_cols = {c["name"] for c in estate_repo.table_columns(m["uc_table"])}
    cols = [c for c in cols if c["legacy_column"] in legacy_cols and c["uc_column"] in uc_cols] if legacy_cols and uc_cols else cols
    keys = [c for c in cols if c["compare_mode"] == "key"]
    compared = [c for c in cols if c["compare_mode"] in ("exact", "numeric", "exact_surrogate")]
    numeric = [c for c in cols if c["compare_mode"] == "numeric"]
    lk = ", ".join(_q(k["legacy_column"]) for k in keys)
    mk = ", ".join(_q(k["uc_column"]) for k in keys)
    on = " AND ".join(f"l.{_q(k['legacy_column'])} <=> m.{_q(k['uc_column'])}" for k in keys)
    checks: list[dict] = []

    def add(cid: str, name: str, category: str, sql: str, severity: str, column: str | None = None, extra: dict | None = None):
        checks.append({"check_id": f"{mapping_id}:{cid}", "name": name, "category": category, "column": column, "sql": sql,
                       "severity": severity, **(extra or {})})

    add("row_count", "Row count legacy vs migrated", "count",
        f"SELECT (SELECT COUNT(*) FROM {L}) AS legacy_rows, (SELECT COUNT(*) FROM {M}) AS migrated_rows", "high")
    plain_m = ", ".join(k["uc_column"] for k in keys)
    plain_l = ", ".join(k["legacy_column"] for k in keys)
    add("key_unique_migrated", f"Natural key ({plain_m}) is unique in {m['uc_table']}", "uniqueness",
        f"SELECT COUNT(*) AS rows, COUNT(DISTINCT {mk}) AS distinct_keys FROM {M}", "high")
    add("key_unique_legacy", f"Natural key ({plain_l}) is unique in {m['legacy_table']}", "uniqueness",
        f"SELECT COUNT(*) AS rows, COUNT(DISTINCT {lk}) AS distinct_keys FROM {L}", "medium")
    sel_l = ", ".join(f"{_q(k['legacy_column'])} AS k{i}" for i, k in enumerate(keys))
    sel_m = ", ".join(f"{_q(k['uc_column'])} AS k{i}" for i, k in enumerate(keys))
    on_k = " AND ".join(f"l.k{i} <=> m.k{i}" for i in range(len(keys)))
    add("key_coverage", "Every legacy key exists in the migrated table and vice versa", "coverage",
        f"SELECT SUM(CASE WHEN m.k0 IS NULL THEN 1 ELSE 0 END) AS missing_in_migrated, "
        f"SUM(CASE WHEN l.k0 IS NULL THEN 1 ELSE 0 END) AS extra_in_migrated "
        f"FROM (SELECT DISTINCT {sel_l} FROM {L}) l FULL OUTER JOIN (SELECT DISTINCT {sel_m} FROM {M}) m ON {on_k}", "high",
        extra={"sample_sql": (f"SELECT CASE WHEN m.k0 IS NULL THEN 'missing_in_migrated' ELSE 'extra_in_migrated' END AS side, "
                              + ", ".join(f"COALESCE(l.k{i}, m.k{i}) AS {_q(k['uc_column'])}" for i, k in enumerate(keys))
                              + f" FROM (SELECT DISTINCT {sel_l} FROM {L}) l FULL OUTER JOIN (SELECT DISTINCT {sel_m} FROM {M}) m ON {on_k} "
                              f"WHERE l.k0 IS NULL OR m.k0 IS NULL ORDER BY 1, 2 LIMIT 8")})
    if compared:
        lsel = ", ".join(f"SUM(CASE WHEN {_q(c['legacy_column'])} IS NULL THEN 1 ELSE 0 END) AS l_{i}" for i, c in enumerate(compared))
        msel = ", ".join(f"SUM(CASE WHEN {_q(c['uc_column'])} IS NULL THEN 1 ELSE 0 END) AS m_{i}" for i, c in enumerate(compared))
        add("null_profile", "Null counts per mapped column match", "nulls",
            f"SELECT * FROM (SELECT {lsel} FROM {L}) CROSS JOIN (SELECT {msel} FROM {M})", "medium",
            extra={"columns": [c["uc_column"] for c in compared]})
    if numeric:
        lsel = ", ".join(f"SUM({_q(c['legacy_column'])}) AS l_{i}" for i, c in enumerate(numeric))
        msel = ", ".join(f"SUM({_q(c['uc_column'])}) AS m_{i}" for i, c in enumerate(numeric))
        add("numeric_totals", "Totals of numeric columns match within tolerance", "aggregate",
            f"SELECT * FROM (SELECT {lsel} FROM {L}) CROSS JOIN (SELECT {msel} FROM {M})", "high",
            extra={"columns": [c["uc_column"] for c in numeric], "tolerances": [float(c["tolerance"] or 0) for c in numeric]})
    if compared and keys:
        parts = []
        for i, c in enumerate(compared):
            lc, mc = f"l.{_q(c['legacy_column'])}", f"m.{_q(c['uc_column'])}"
            if c["compare_mode"] == "numeric":
                tol = float(c["tolerance"] or 0)
                cond = f"(NOT ({lc} <=> {mc}) AND ({lc} IS NULL OR {mc} IS NULL OR ABS({lc} - {mc}) > {tol}))"
            elif c["compare_mode"] == "exact_surrogate":
                cond = f"NOT (({lc} = -1) <=> ({mc} = -1))"
            else:
                cond = f"NOT ({lc} <=> {mc})"
            parts.append(f"SUM(CASE WHEN {cond} THEN 1 ELSE 0 END) AS x_{i}")
            c["_cond"] = cond
        diff_sql = f"SELECT COUNT(*) AS matched_pairs, {', '.join(parts)} FROM {L} l JOIN {M} m ON {on}"
        for i, c in enumerate(compared):
            sample = (f"SELECT {', '.join('l.' + _q(k['legacy_column']) for k in keys)}, l.{_q(c['legacy_column'])} AS legacy_value, "
                      f"m.{_q(c['uc_column'])} AS migrated_value FROM {L} l JOIN {M} m ON {on} WHERE {c['_cond']} LIMIT 5")
            add(f"column_diff:{c['uc_column']}", f"{c['legacy_column']} = {c['uc_column']} "
                f"({'unknown-member semantics' if c['compare_mode'] == 'exact_surrogate' else c['compare_mode']})",
                "column_diff", diff_sql, "high" if c["compare_mode"] in ("numeric", "exact_surrogate") else "medium",
                column=c["uc_column"], extra={"index": i, "sample_sql": sample, "legacy_column": c["legacy_column"],
                                               "legacy_rule": c["legacy_rule"]})
    for t, col, parent, pcol, legacy in FOREIGN_KEYS:
        if t == m["uc_table"]:
            lt, lc, lp, lpc = legacy
            add(f"referential:{col}", f"{t}.{col} resolves to {parent}.{pcol}", "referential",
                f"SELECT (SELECT COUNT(*) FROM {M} f LEFT ANTI JOIN {s.fq_schema}.{parent} d ON f.{_q(col)} = d.{_q(pcol)}) AS migrated_orphans, "
                f"(SELECT COUNT(*) FROM {s.fq_schema}.{lt} f LEFT ANTI JOIN {s.fq_schema}.{lp} d ON f.{_q(lc)} = d.{_q(lpc)}) AS legacy_orphans",
                "high", column=col)
    return {"mapping": m, "checks": checks, "legacy_table": m["legacy_table"], "uc_table": m["uc_table"],
            "keys": [k["uc_column"] for k in keys]}


def run(mapping_id: str, only: list[str] | None = None) -> dict:
    """Generate and execute the suite; returns checks with status pass / fail / error and metrics."""
    sp = suite(mapping_id)
    t0 = time.perf_counter()
    cache: dict[str, Any] = {}
    results = []
    for c in sp["checks"]:
        if only and c["check_id"] not in only and c["check_id"].split(":", 1)[1] not in only:
            continue
        r = dict(c)
        try:
            if c["sql"] not in cache:
                cache[c["sql"]] = query(c["sql"], timeout_s=50)
            row = cache[c["sql"]][0] if cache[c["sql"]] else {}
            _evaluate(r, row, sp)
            if r["status"] == "fail" and c.get("sample_sql"):
                r["sample"] = query(c["sample_sql"], timeout_s=50)
        except Exception as exc:  # noqa: BLE001 - a broken check is reported, never raised
            r.update(status="error", discrepancy=f"{type(exc).__name__}: {str(exc)[:240]}", metrics={})
        r.pop("_cond", None)
        results.append(r)
    passed = sum(1 for r in results if r["status"] == "pass")
    failed = sum(1 for r in results if r["status"] == "fail")
    errors = sum(1 for r in results if r["status"] == "error")
    return {"mapping_id": mapping_id, "legacy_table": sp["legacy_table"], "uc_table": sp["uc_table"], "keys": sp["keys"],
            "checks": results, "summary": {"total": len(results), "passed": passed, "failed": failed, "errors": errors},
            "status": "passed" if failed == 0 and errors == 0 else "failed" if failed else "error",
            "duration_ms": int((time.perf_counter() - t0) * 1000)}


def _f(v) -> float:
    return float(v) if v is not None else 0.0


def _evaluate(r: dict, row: dict, sp: dict) -> None:
    cat = r["category"]
    if cat == "count":
        lr, mr = int(row["legacy_rows"]), int(row["migrated_rows"])
        r["metrics"] = {"legacy": lr, "migrated": mr, "difference": mr - lr}
        r["status"] = "pass" if lr == mr else "fail"
        r["discrepancy"] = None if lr == mr else f"{sp['uc_table']} has {mr} rows vs {lr} in {sp['legacy_table']} ({mr - lr:+d})."
    elif cat == "uniqueness":
        rows, keys = int(row["rows"]), int(row["distinct_keys"])
        r["metrics"] = {"rows": rows, "distinct_keys": keys, "duplicate_rows": rows - keys}
        r["status"] = "pass" if rows == keys else "fail"
        r["discrepancy"] = None if rows == keys else f"{rows - keys} row(s) share a natural key with another row."
    elif cat == "coverage":
        miss, extra = int(row["missing_in_migrated"] or 0), int(row["extra_in_migrated"] or 0)
        r["metrics"] = {"missing_in_migrated": miss, "extra_in_migrated": extra}
        r["status"] = "pass" if miss == 0 and extra == 0 else "fail"
        r["discrepancy"] = None if r["status"] == "pass" else f"{miss} legacy key(s) missing from the migrated table, {extra} key(s) only in the migrated table."
    elif cat == "nulls":
        per = []
        for i, col in enumerate(r["columns"]):
            lv, mv = int(row.get(f"l_{i}") or 0), int(row.get(f"m_{i}") or 0)
            per.append({"column": col, "legacy_nulls": lv, "migrated_nulls": mv})
        bad = [p for p in per if p["migrated_nulls"] != p["legacy_nulls"]]
        r["metrics"] = {"columns": per}
        r["status"] = "pass" if not bad else "fail"
        r["discrepancy"] = None if not bad else "; ".join(f"{p['column']}: {p['migrated_nulls']} nulls vs {p['legacy_nulls']} in legacy" for p in bad)
    elif cat == "aggregate":
        per = []
        for i, col in enumerate(r["columns"]):
            lv, mv = _f(row.get(f"l_{i}")), _f(row.get(f"m_{i}"))
            tol = max(r["tolerances"][i] * 50, 0.01)
            per.append({"column": col, "legacy_total": round(lv, 4), "migrated_total": round(mv, 4), "difference": round(mv - lv, 4),
                        "ok": abs(mv - lv) <= tol})
        bad = [p for p in per if not p["ok"]]
        r["metrics"] = {"columns": per}
        r["status"] = "pass" if not bad else "fail"
        r["discrepancy"] = None if not bad else "; ".join(f"{p['column']} total {p['migrated_total']:,.2f} vs {p['legacy_total']:,.2f} ({p['difference']:+,.2f})" for p in bad)
    elif cat == "column_diff":
        n = int(row.get(f"x_{r['index']}") or 0)
        pairs = int(row.get("matched_pairs") or 0)
        r["metrics"] = {"matched_pairs": pairs, "mismatches": n}
        r["status"] = "pass" if n == 0 else "fail"
        r["discrepancy"] = None if n == 0 else f"{n} of {pairs} matched rows differ on {r['column']} (legacy rule: {r.get('legacy_rule')})."
    elif cat == "referential":
        mo, lo = int(row["migrated_orphans"] or 0), int(row["legacy_orphans"] or 0)
        r["metrics"] = {"migrated_orphans": mo, "legacy_orphans": lo}
        r["status"] = "pass" if mo <= lo else "fail"
        r["discrepancy"] = None if mo <= lo else f"{mo} row(s) point to a {r['column']} that does not exist in the dimension (legacy: {lo})."
    else:
        r["status"], r["metrics"], r["discrepancy"] = "error", {}, f"unknown check category {cat}"
