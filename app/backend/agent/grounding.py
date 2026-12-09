"""Grounding invariants, enforced in code on the agent's final answer.

The answer may only reference ids returned by a tool in this run (or the app-owned estate index given in the prompt).
Checked: every citation id, every finding's table / columns / evidence_ref, and every identifier-shaped token in the
markdown (tables, table.column, asset / artifact / mapping / check / validation-run ids, Informatica mappings,
transformations, legacy Oracle tables). A table.column is also accepted when its table was returned by a tool and the
column really exists in that table. Violations produce a repair message; the runner allows one repair round.
"""
from __future__ import annotations

import re

from backend.analysis import estate_repo

ID_PATTERNS = [
    re.compile(r"\b(?:bronze|silver|gold|legacy|catalog|uc)_[a-z0-9_]+(?:\.[a-z0-9_]+)?\b"),
    re.compile(r"\b(?:NB|RPT|PL|JOB|GEN)-[A-Z0-9]+-\d+\b"),
    re.compile(r"\bART-[A-Z]+-\d+\b"),
    re.compile(r"\bTM-[A-Z0-9]+-\d+(?::[a-z_]+(?::[a-z0-9_]+)?)?"),
    re.compile(r"\bVR-[A-Z0-9]{6,}\b"),
    re.compile(r"\bm_[A-Z0-9]+_[A-Z0-9_]+\b(?:\.[A-Z0-9_]+)?"),
    re.compile(r"\b(?:FIL|LKP|EXP|AGG|RTR|SEQ|JNR|UPD|SQ)_[A-Z0-9_]+\b"),
    re.compile(r"\bW_[A-Z0-9_]+\b(?:\.[A-Z0-9_]+)?"),
    re.compile(r"\bSTG_[A-Z0-9]+\b(?:\.[A-Z0-9_]+)?"),
    re.compile(r"\bwf_[A-Za-z0-9_]+\b"),
]
_CODE = re.compile(r"`([^`\n]{2,80})`")
_FENCE = re.compile(r"```.*?```", re.DOTALL)
_SQL_WORDS = {"coalesce", "last_day", "row_number", "group_by", "left_join", "is_null", "date_trunc", "count_distinct",
              # tool names are not data ids
              "search_estate", "list_artifacts", "analyze_legacy_artifact", "compare_legacy_vs_migrated", "get_lineage", "describe_table",
              "profile_keys", "analyze_impact", "run_validation", "run_sql", "final_answer"}


def _known_column(token: str, grounded: set[str]) -> bool:
    t = token.lower()
    if t in grounded:
        return True
    if "." in t:
        table, col = t.split(".", 1)
        if table in grounded:
            return any(c["name"].lower() == col for c in estate_repo.table_columns(table))
        return False
    return False


def ok_id(token: str, grounded: set[str]) -> bool:
    t = token.strip().strip("`").lower()
    if not t:
        return True
    if t in grounded:
        return True
    if "." in t and _known_column(t, grounded):
        return True
    return False


def validate(answer: dict, grounded: set[str]) -> list[str]:
    problems: list[str] = []
    for c in answer.get("citations") or []:
        if not ok_id(c.get("id", ""), grounded):
            problems.append(f"citation {c.get('kind')}:{c.get('id')} was not returned by any tool in this run")
    for i, f in enumerate(answer.get("findings") or []):
        table = str(f.get("table") or "").lower().split(".")[-1]
        if not ok_id(table, grounded):
            problems.append(f"finding {i + 1} table '{f.get('table')}' was not returned by any tool")
        elif not estate_repo.table_columns(table):
            problems.append(f"finding {i + 1} table '{table}' does not exist in the estate schema")
        else:
            real = {c["name"].lower() for c in estate_repo.table_columns(table)}
            for col in f.get("columns") or []:
                c = str(col).lower().split(".")[-1]
                if c not in real:
                    problems.append(f"finding {i + 1} column '{col}' does not exist in {table}")
        if not ok_id(str(f.get("evidence_ref") or ""), grounded):
            problems.append(f"finding {i + 1} evidence_ref '{f.get('evidence_ref')}' was not returned by any tool")
    text = _FENCE.sub(" ", answer.get("answer_markdown") or "")
    seen: set[str] = set()
    for pat in ID_PATTERNS:
        for m in pat.finditer(text):
            tok = m.group(0).rstrip(".")
            if tok.lower() in seen:
                continue
            seen.add(tok.lower())
            if not ok_id(tok, grounded):
                problems.append(f"'{tok}' in the answer text was not returned by any tool in this run")
    for m in _CODE.finditer(text):
        tok = m.group(1).strip()
        if re.fullmatch(r"[a-z][a-z0-9_]*_[a-z0-9_]+", tok) and tok not in _SQL_WORDS and tok.lower() not in seen:
            seen.add(tok.lower())
            if not ok_id(tok, grounded) and not any(g.endswith("." + tok.lower()) for g in grounded):
                problems.append(f"`{tok}` in the answer text was not returned by any tool in this run")
    return problems[:20]


def repair_message(problems: list[str]) -> str:
    return ("final_answer REJECTED by the grounding validator. These references were not returned by a tool in this run:\n- "
            + "\n- ".join(problems)
            + "\nEither call a tool that returns them, or remove / correct them. Then call final_answer again. This is the only repair round.")
