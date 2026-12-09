"""Guarded read-only SQL for the agent and the UI.

sqlglot parses the statement (Databricks dialect); it must be exactly one SELECT / UNION / WITH query, with no DDL,
DML, commands or table-valued functions, and every table must live in the app's own schema (unqualified names are
qualified to it). A LIMIT is enforced (default 100, max 200). Violations raise ``SqlRejected`` with guidance.
"""
from __future__ import annotations

import sqlglot
from sqlglot import exp

from backend.core.config import get_settings

MAX_LIMIT = 200
DEFAULT_LIMIT = 100
_FORBIDDEN = (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Alter, exp.Command, exp.Use,
              exp.Set, exp.Grant, exp.TruncateTable, exp.Copy, exp.Describe, exp.Cache, exp.Uncache, exp.Refresh, exp.LoadData)


class SqlRejected(ValueError):
    def __init__(self, reason: str, guidance: str) -> None:
        super().__init__(reason)
        self.reason, self.guidance = reason, guidance


def guard(sql: str, allowed_tables: set[str] | None = None, limit: int | None = None) -> tuple[str, list[str]]:
    """Return (safe SQL with fully qualified tables and an enforced LIMIT, tables referenced)."""
    s = get_settings()
    text = (sql or "").strip().rstrip(";").strip()
    if not text:
        raise SqlRejected("empty statement", "Send one SELECT statement.")
    try:
        stmts = [x for x in sqlglot.parse(text, read="databricks") if x is not None]
    except sqlglot.errors.ParseError as exc:
        raise SqlRejected(f"could not parse: {str(exc).splitlines()[0][:200]}", "Use Databricks SQL syntax; one SELECT statement.") from exc
    if len(stmts) != 1:
        raise SqlRejected("multiple statements", "Send exactly one SELECT statement (no ';' separated batches).")
    tree = stmts[0]
    if not isinstance(tree, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        raise SqlRejected(f"{type(tree).__name__} is not allowed", "Only read-only SELECT queries are allowed.")
    for node in tree.walk():
        if isinstance(node, _FORBIDDEN):
            raise SqlRejected(f"{type(node).__name__} is not allowed", "Only read-only SELECT queries are allowed.")
        if isinstance(node, exp.Anonymous) and str(node.name).lower() in ("read_files", "reflect", "java_method", "http_request"):
            raise SqlRejected(f"function {node.name} is not allowed", "Query the tables of the estate schema instead.")
    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    tables: list[str] = []
    for t in tree.find_all(exp.Table):
        name = t.name.lower()
        if not t.db and name in ctes:
            continue
        if isinstance(t.this, exp.Anonymous) or not name:
            raise SqlRejected("table-valued functions are not allowed", "Query the tables of the estate schema instead.")
        cat = (t.catalog or s.catalog).lower()
        db = (t.db or s.schema).lower()
        if cat != s.catalog.lower() or db != s.schema.lower():
            raise SqlRejected(f"table {t.sql()} is outside {s.fq_schema}",
                              f"Only tables in {s.fq_schema} may be queried (e.g. gold_sales_order_fact, legacy_w_sales_order_f).")
        if allowed_tables is not None and name not in allowed_tables:
            raise SqlRejected(f"unknown table {name}", "Call search_estate or list the tables first; only existing tables can be queried.")
        t.set("catalog", exp.to_identifier(s.catalog))
        t.set("db", exp.to_identifier(s.schema))
        tables.append(name)
    cap = max(1, min(int(limit or DEFAULT_LIMIT), MAX_LIMIT))
    current = tree.args.get("limit")
    if current is not None:
        try:
            n = int(current.expression.sql()) if hasattr(current, "expression") and current.expression is not None else cap
        except ValueError:
            n = cap
        if n > cap:
            tree = tree.limit(cap)
    else:
        tree = tree.limit(cap)
    return tree.sql(dialect="databricks"), sorted(set(tables))
