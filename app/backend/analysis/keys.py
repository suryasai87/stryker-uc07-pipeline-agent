"""Key validation: natural / composite candidate keys, duplicates and table grain, profiled with SQL on the warehouse.

Candidates = the declared grain / natural key (catalog_table_mapping, or the generator's primary key for bronze,
legacy and catalog tables) + every single key-like column (``*_number``, ``*_key``, ``*_code``, SAP key fields ...).
For a candidate that is not unique the profile also shows the duplicate groups and *which other columns vary
inside them*, which is what explains a grain problem (CDC versions, batches, fan-out from a join).
"""
from __future__ import annotations

import re
import time

from backend.analysis import estate_repo
from backend.core.config import get_settings
from backend.core.warehouse import query
from backend.estate import data as estate_data
from backend.estate.migrated_meta import MIGRATED_GRAIN

KEYLIKE = re.compile(r"(_number|_num|_key|_wid|_code|_id|_date|_dt|_item|_location|_period|_year|_account)$|^(vbeln|posnr|kunnr|matnr|"
                     r"belnr|buzei|bukrs|gjahr|werks|lgort|charg|hkont|from_currency|rate_type|valid_date|snapshot_date)$", re.IGNORECASE)
NON_KEY_TYPES = ("DECIMAL", "DOUBLE", "FLOAT")


def declared_grain(table: str) -> tuple[list[str], str]:
    est = estate_repo.load_estate()
    m = next((x for x in est.table_mappings if x["uc_table"] == table), None)
    if m:
        return [c.strip() for c in m["grain"].split(",")], f"catalog_table_mapping {m['mapping_id']} (grain)"
    lm = next((x for x in est.table_mappings if x["legacy_table"] == table), None)
    spec = next((t for t in estate_data.all_static_tables() if t.name == table), None)
    if lm and spec:
        return spec.primary_key, f"legacy target primary key ({lm['legacy_mapping']})"
    if spec and spec.primary_key:
        return spec.primary_key, "declared primary key of the extract"
    if table in MIGRATED_GRAIN:
        return MIGRATED_GRAIN[table], "migration design (declared grain of the migrated table)"
    return [], "none declared"


def _q(c: str) -> str:
    return f"`{c}`"


def profile(table: str, extra_candidates: list[list[str]] | None = None, sample_limit: int = 5) -> dict:
    s = get_settings()
    cols = estate_repo.table_columns(table)
    if not cols:
        raise KeyError(table)
    names = [c["name"] for c in cols]
    lower = {n.lower(): n for n in names}
    grain, grain_source = declared_grain(table)
    grain = [lower.get(g.lower(), g) for g in grain if g.lower() in lower]
    candidates: list[list[str]] = []
    if grain:
        candidates.append(grain)
    for c in cols:
        if KEYLIKE.search(c["name"]) and not str(c.get("type") or "").upper().startswith(NON_KEY_TYPES) and [c["name"]] not in candidates:
            candidates.append([c["name"]])
    for ex in extra_candidates or []:
        fixed = [lower[x.lower()] for x in ex if x.lower() in lower]
        if fixed and fixed not in candidates:
            candidates.insert(0, fixed)
    candidates = candidates[:10]
    fq = f"{s.fq_schema}.{table}"
    parts = ["COUNT(*) AS row_count"]
    for i, cand in enumerate(candidates):
        cl = ", ".join(_q(c) for c in cand)
        parts.append(f"COUNT(DISTINCT {cl}) AS d{i}")
        parts.append("SUM(CASE WHEN " + " OR ".join(f"{_q(c)} IS NULL" for c in cand) + " THEN 1 ELSE 0 END) AS n" + str(i))
    sql_profile = f"SELECT {', '.join(parts)} FROM {fq}"
    t0 = time.perf_counter()
    r = query(sql_profile)[0]
    total = int(r["row_count"] or 0)
    sqls = [{"purpose": "candidate key profile", "sql": sql_profile}]
    out_c = []
    for i, cand in enumerate(candidates):
        distinct, nulls = int(r[f"d{i}"] or 0), int(r[f"n{i}"] or 0)
        non_null = total - nulls
        out_c.append({"columns": cand, "distinct": distinct, "null_rows": nulls, "rows": total,
                      "duplicate_rows": max(0, non_null - distinct), "unique": nulls == 0 and distinct == total,
                      "uniqueness_pct": round(100.0 * distinct / total, 1) if total else None,
                      "declared": cand == grain})
    target = next((c for c in out_c if c["declared"]), None)
    detail = None
    if target and not target["unique"]:
        detail = _duplicates(fq, table, target["columns"], names, sample_limit, sqls)
    elif not target:
        worst = next((c for c in out_c if len(c["columns"]) > 1 and not c["unique"]), None)
        if worst:
            detail = _duplicates(fq, table, worst["columns"], names, sample_limit, sqls)
    unique = [c for c in out_c if c["unique"]]
    inferred = min(unique, key=lambda c: (len(c["columns"]), not c["declared"]))["columns"] if unique else None
    if target:
        verdict = ("holds" if target["unique"] else "violated")
    else:
        verdict = "undeclared"
    return {"table": table, "row_count": total, "declared_grain": grain, "declared_grain_source": grain_source,
            "grain_status": verdict, "inferred_key": inferred, "candidates": out_c, "duplicates": detail, "sql": sqls,
            "duration_ms": int((time.perf_counter() - t0) * 1000)}


def _duplicates(fq: str, table: str, key: list[str], names: list[str], limit: int, sqls: list) -> dict:
    kl = ", ".join(_q(c) for c in key)
    sql_groups = (f"SELECT {kl}, COUNT(*) AS dup_count FROM {fq} GROUP BY {kl} HAVING COUNT(*) > 1 "
                  f"ORDER BY dup_count DESC, {kl} LIMIT {int(limit)}")
    groups = query(sql_groups)
    sqls.append({"purpose": "duplicate groups on the declared grain", "sql": sql_groups})
    others = [c for c in names if c not in key][:24]
    varying = []
    if others:
        inner = ", ".join(f"COUNT(DISTINCT {_q(c)}) AS v_{i}" for i, c in enumerate(others))
        outer = ", ".join(f"SUM(CASE WHEN v_{i} > 1 THEN 1 ELSE 0 END) AS g_{i}" for i in range(len(others)))
        sql_vary = (f"SELECT COUNT(*) AS dup_groups, {outer} FROM (SELECT {kl}, {inner} FROM {fq} GROUP BY {kl} "
                    f"HAVING COUNT(*) > 1) d")
        r = query(sql_vary)[0]
        sqls.append({"purpose": "columns that vary inside duplicate groups", "sql": sql_vary})
        n = int(r["dup_groups"] or 0)
        varying = sorted([{"column": c, "groups_varying": int(r[f"g_{i}"] or 0), "of_groups": n}
                          for i, c in enumerate(others) if int(r[f"g_{i}"] or 0) > 0], key=lambda x: -x["groups_varying"])
        total_groups = n
    else:
        total_groups = len(groups)
    sample = []
    if groups:
        cond = " OR ".join("(" + " AND ".join(f"{_q(c)} <=> :k{gi}_{ci}" for ci, c in enumerate(key)) + ")" for gi in range(len(groups)))
        params = {f"k{gi}_{ci}": g[c] for gi, g in enumerate(groups) for ci, c in enumerate(key)}
        sql_sample = f"SELECT * FROM {fq} WHERE {cond} ORDER BY {kl} LIMIT 20"
        sample = query(sql_sample, params)
        sqls.append({"purpose": "rows of the top duplicate groups", "sql": sql_sample})
    explanation = _explain(table, key, varying, total_groups)
    return {"key": key, "duplicate_groups": total_groups, "top_groups": groups, "varying_columns": varying,
            "sample_rows": sample, "explanation": explanation}


def _explain(table: str, key: list[str], varying: list[dict], groups: int) -> str:
    if not groups:
        return "No duplicate groups."
    names = [v["column"] for v in varying]
    if not names:
        return f"{groups} key value(s) repeat with identical rows: exact duplicates (a replayed load or a join fan-out)."
    lead = ", ".join(names[:4])
    hint = ""
    low = [n.lower() for n in names]
    if any(n in low for n in ("valid_from", "_ingest_ts", "ingested_at")):
        hint = " The rows differ by ingest / version timestamp, i.e. several CDC versions of the same record were kept instead of the latest one."
    elif "batch_number" in low or "charg" in low:
        hint = " The rows differ by batch, i.e. the table is at batch grain and was not aggregated to the declared grain."
    elif "customer_key" in low:
        hint = " The rows differ by the customer surrogate key: the dimension join fans out because the dimension has duplicate natural keys."
    elif all(any(n.endswith(sfx) for sfx in ("_qty", "_amount", "_value", "_usd", "_lc")) for n in low):
        hint = (" Only measures differ, so the table holds several detail rows per declared key: an aggregation "
                "to the declared grain is missing.")
    return f"{groups} value(s) of ({', '.join(key)}) repeat; inside those groups the columns {lead} differ.{hint}"
