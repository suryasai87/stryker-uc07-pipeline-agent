"""SQL analysis with sqlglot: legacy Oracle stored procedures and the migrated Databricks SQL.

For every statement: the operation, target table, source tables, and, for INSERT ... SELECT / CREATE TABLE AS
SELECT, a column map (target column -> expression SQL + resolved source columns through aliases and derived
tables), plus the row logic (WHERE predicates, JOIN conditions, GROUP BY) that decides which rows land.
"""
from __future__ import annotations

import re
from typing import Any

import sqlglot
from sqlglot import exp

_PROC_HEADER = re.compile(r"CREATE\s+(?:OR\s+REPLACE\s+)?PROCEDURE\s+([\w.$#]+)\s*(\([^)]*\))?\s*(?:AS|IS)\s+BEGIN",
                          re.IGNORECASE | re.DOTALL)
_SKIP = re.compile(r"^\s*(COMMIT|ROLLBACK|RAISE|NULL|EXCEPTION\b|WHEN\s+OTHERS|END\b|/)", re.IGNORECASE)


def _strip_comments(sql: str) -> str:
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    return "\n".join(line.split("--", 1)[0] if "--" in line and "'" not in line.split("--", 1)[0][-1:] else line
                     for line in sql.splitlines())


def split_procedure(sql: str) -> tuple[dict | None, list[str]]:
    """(procedure header, body statements). Plain scripts return (None, statements)."""
    text = _strip_comments(sql)
    m = _PROC_HEADER.search(text)
    header = None
    if m:
        params = []
        if m.group(2):
            for p in m.group(2).strip("()").split(","):
                bits = p.split()
                if bits:
                    params.append({"name": bits[0], "mode": bits[1] if len(bits) > 2 else "IN", "type": bits[-1]})
        header = {"name": m.group(1), "parameters": params}
        text = text[m.end():]
        text = re.split(r"\n\s*EXCEPTION\b", text, flags=re.IGNORECASE)[0]
        text = re.sub(r"\bEND\s+[\w$#]*\s*;\s*/?\s*$", "", text.strip(), flags=re.IGNORECASE)
    stmts = [s.strip() for s in text.split(";")]
    return header, [s for s in stmts if s and not _SKIP.match(s)]


def _table_name(t: exp.Table) -> str:
    return ".".join(p for p in (t.catalog, t.db, t.name) if p)


def _short(name: str) -> str:
    return name.split(".")[-1]


def _scope_aliases(select: exp.Select) -> dict[str, Any]:
    """alias -> table name (str) or the derived-table Select, for the FROM/JOIN items of one SELECT."""
    out: dict[str, Any] = {}
    items = []
    frm = select.args.get("from_") or select.args.get("from")
    if frm is not None:
        items.append(frm.this)
    for j in select.args.get("joins") or []:
        items.append(j.this)
    for it in items:
        if isinstance(it, exp.Table):
            out[(it.alias or it.name).lower()] = _table_name(it)
        elif isinstance(it, exp.Subquery):
            inner = it.this
            if isinstance(inner, exp.Select):
                out[(it.alias or "").lower()] = inner
    return out


def _resolve_column(col: exp.Column, select: exp.Select, depth: int = 0) -> list[str]:
    aliases = _scope_aliases(select)
    qual = (col.table or "").lower()
    name = col.name
    targets = []
    if qual and qual in aliases:
        targets = [aliases[qual]]
    elif not qual:
        targets = list(aliases.values())
    out: list[str] = []
    for tgt in targets:
        if isinstance(tgt, str):
            if not qual and len(targets) > 1:
                out.append(f"?.{name}")
                break
            out.append(f"{_short(tgt)}.{name}")
        elif isinstance(tgt, exp.Select) and depth < 5:
            for e in tgt.expressions:
                if (e.alias_or_name or "").lower() == name.lower():
                    for c in e.find_all(exp.Column):
                        out.extend(_resolve_column(c, tgt, depth + 1))
    return sorted(set(out))


def _select_of(node: exp.Expression) -> exp.Select | None:
    if isinstance(node, exp.Select):
        return node
    sel = node.find(exp.Select)
    return sel


def _row_logic(select: exp.Select) -> dict:
    where = select.args.get("where")
    joins = []
    for j in select.args.get("joins") or []:
        on = j.args.get("on")
        joins.append({"table": _short(_table_name(j.this)) if isinstance(j.this, exp.Table) else (j.this.alias or "subquery"),
                      "alias": j.this.alias if hasattr(j.this, "alias") else None,
                      "kind": (j.side or j.kind or "INNER").upper(), "condition": on.sql(dialect="databricks") if on else ""})
    group = select.args.get("group")
    return {"where": where.this.sql(dialect="databricks") if where else None,
            "joins": joins,
            "group_by": [g.sql(dialect="databricks") for g in group.expressions] if group else [],
            "has_window": bool(list(select.find_all(exp.Window)))}


def analyze_statement(stmt_sql: str, dialect: str) -> dict:
    try:
        tree = sqlglot.parse_one(re.sub(r":(\d+)\b", r":p\1", stmt_sql), read=dialect)
    except sqlglot.errors.ParseError as exc:
        return {"sql": stmt_sql, "operation": "UNPARSED", "target": None, "sources": [],
                "error": str(exc).splitlines()[0][:240]}
    op = type(tree).__name__.upper()
    target = None
    target_cols: list[str] = []
    if isinstance(tree, exp.Insert):
        tt = tree.this
        if isinstance(tt, exp.Schema):
            target = _table_name(tt.this)
            target_cols = [c.name for c in tt.expressions]
        elif isinstance(tt, exp.Table):
            target = _table_name(tt)
    elif isinstance(tree, exp.Create):
        op = "CREATE_TABLE_AS" if tree.expression is not None else "CREATE"
        tt = tree.this
        target = _table_name(tt.this if isinstance(tt, exp.Schema) else tt)
    elif isinstance(tree, (exp.Delete, exp.Update, exp.Merge)):
        tt = tree.this
        target = _table_name(tt) if isinstance(tt, exp.Table) else None
    sources = sorted({_table_name(t) for t in tree.find_all(exp.Table) if _table_name(t) != target})
    out: dict[str, Any] = {"sql": stmt_sql, "operation": op, "target": target, "sources": sources}
    if isinstance(tree, exp.Delete) and tree.args.get("where"):
        out["where"] = tree.args["where"].this.sql(dialect="databricks")
    if isinstance(tree, exp.Update):
        out["set"] = [e.sql(dialect="databricks") for e in tree.expressions]
        if tree.args.get("where"):
            out["where"] = tree.args["where"].this.sql(dialect="databricks")
    sel = _select_of(tree.expression) if isinstance(tree, (exp.Insert, exp.Create)) and tree.expression is not None else None
    if sel is not None:
        cols = []
        for i, e in enumerate(sel.expressions):
            name = target_cols[i] if i < len(target_cols) else e.alias_or_name
            inner = e.this if isinstance(e, exp.Alias) else e
            srcs: list[str] = []
            for c in inner.find_all(exp.Column):
                srcs.extend(_resolve_column(c, sel))
            cols.append({"column": name, "expression": inner.sql(dialect="databricks"), "sources": sorted(set(srcs)),
                         "functions": sorted({type(f).__name__.upper() for f in inner.find_all(exp.Func)
                                              if not isinstance(f, (exp.Column,))})})
        out["columns"] = cols
        out["row_logic"] = _row_logic(sel)
    return out


def analyze(sql_text: str, dialect: str, artifact_id: str = "") -> dict:
    header, stmts = split_procedure(sql_text)
    analyzed = [analyze_statement(s, dialect) for s in stmts]
    params = {p["name"].lower() for p in (header or {}).get("parameters", [])}
    if params:
        for a in analyzed:
            for c in a.get("columns", []):
                c["parameters"] = sorted({src.split(".")[-1] for src in c["sources"] if src.split(".")[-1].lower() in params})
                c["sources"] = [src for src in c["sources"] if src.split(".")[-1].lower() not in params]
    reads = sorted({s for a in analyzed for s in a.get("sources", [])})
    writes = sorted({a["target"] for a in analyzed if a.get("target") and a["operation"] not in ("SELECT",)})
    return {"artifact_id": artifact_id, "kind": "sql", "dialect": dialect, "procedure": header,
            "statements": analyzed, "reads": reads, "writes": writes,
            "stats": {"statements": len(analyzed), "unparsed": sum(1 for a in analyzed if a["operation"] == "UNPARSED")}}


def statement_for_target(parsed: dict, table: str) -> dict | None:
    for s in parsed.get("statements", []):
        if s.get("target") and _short(s["target"]).lower() == table.lower():
            return s
    return None
