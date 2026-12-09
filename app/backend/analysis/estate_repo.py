"""Estate repository: the registered catalog (UC tables catalog_*), table metadata and the artifact files.

Tiers (the read choke point applied to the estate):
  warehouse / Files API (Unity Catalog tables and volumes)  ->  labelled synthetic copy (``backend.estate``).
Every function returns its data plus the tier that answered, so endpoints and tools can label their source.
"""
from __future__ import annotations

import hashlib
import logging
import pathlib
import threading
from dataclasses import dataclass, field
from typing import Any

from backend.core.config import get_settings, workspace_client
from backend.core.warehouse import CACHE, query
from backend.estate import data as estate_data
from backend.estate.migrated_meta import LINEAGE_TABLES, MIGRATED_TABLES

log = logging.getLogger("uc07.estate")

ESTATE_DIR = pathlib.Path(__file__).resolve().parents[1] / "estate"
CATALOG_TABLES = ["catalog_projects", "catalog_artifacts", "catalog_assets", "catalog_asset_dependencies",
                  "catalog_table_mapping", "catalog_column_mapping"]


@dataclass
class Estate:
    projects: list[dict]
    artifacts: list[dict]
    assets: list[dict]
    dependencies: list[dict]
    table_mappings: list[dict]
    column_mappings: list[dict]
    source: str
    degraded_reason: str | None = None
    extra: dict = field(default_factory=dict)

    def asset(self, asset_id: str) -> dict | None:
        return next((a for a in self.assets if a["asset_id"] == asset_id), None)

    def artifact(self, artifact_id: str) -> dict | None:
        return next((a for a in self.artifacts if a["artifact_id"] == artifact_id), None)

    def mapping(self, mapping_id: str) -> dict | None:
        return next((m for m in self.table_mappings if m["mapping_id"] == mapping_id), None)

    def mapping_for_table(self, table: str) -> dict | None:
        t = table.lower()
        return next((m for m in self.table_mappings if m["uc_table"] == t or m["legacy_table"] == t), None)

    def columns_for(self, mapping_id: str) -> list[dict]:
        return [c for c in self.column_mappings if c["mapping_id"] == mapping_id]


def _synthetic_estate(reason: str | None) -> Estate:
    s = get_settings()
    specs = {t.name: t for t in estate_data.catalog_tables(s.volume_root)}
    rows = {name: specs[name].dicts() for name in CATALOG_TABLES}
    return Estate(rows["catalog_projects"], rows["catalog_artifacts"], rows["catalog_assets"], rows["catalog_asset_dependencies"],
                  rows["catalog_table_mapping"], rows["catalog_column_mapping"], "synthetic", reason)


def _warehouse_estate() -> Estate:
    from concurrent.futures import ThreadPoolExecutor

    fq = get_settings().fq_schema
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {name: pool.submit(query, f"SELECT * FROM {fq}.{name}") for name in CATALOG_TABLES}
        rows = {name: f.result() for name, f in futures.items()}
    for r in rows["catalog_projects"]:
        if r.get("go_live_date") is not None:
            r["go_live_date"] = str(r["go_live_date"])
    return Estate(rows["catalog_projects"], rows["catalog_artifacts"], rows["catalog_assets"], rows["catalog_asset_dependencies"],
                  rows["catalog_table_mapping"], rows["catalog_column_mapping"], "warehouse")


_estate_lock = threading.Lock()


def load_estate() -> Estate:
    def loader() -> Estate:
        try:
            return _warehouse_estate()
        except Exception as exc:  # noqa: BLE001 - degrade to the labelled synthetic copy
            log.warning("estate catalog from warehouse failed: %s", exc)
            return _synthetic_estate(f"warehouse: {type(exc).__name__}: {str(exc)[:200]}")

    with _estate_lock:
        est = CACHE.get("estate", loader)
        if est.source == "synthetic":           # retry the live tier sooner than the TTL
            CACHE._data.pop("estate", None)     # noqa: SLF001
        return est


# ---------------------------------------------------------------------------------------------- table metadata

def _synthetic_tables() -> list[dict]:
    out = []
    for spec in estate_data.all_static_tables():
        out.append({"table": spec.name, "layer": spec.layer, "comment": spec.comment, "row_count": len(spec.rows),
                    "columns": [{"name": c.name, "type": c.type, "comment": c.comment} for c in spec.columns]})
    for name, (layer, _p, _a, comment, cols) in MIGRATED_TABLES.items():
        out.append({"table": name, "layer": layer, "comment": comment, "row_count": None,
                    "columns": [{"name": k, "type": None, "comment": v} for k, v in cols.items()]})
    for name, comment in LINEAGE_TABLES.items():
        out.append({"table": name, "layer": "lineage", "comment": comment, "row_count": None,
                    "columns": [{"name": c.name, "type": c.type, "comment": c.comment} for c in estate_data.LINEAGE_SNAPSHOT_COLUMNS]})
    return out


def layer_of(table: str) -> str:
    t = table.lower()
    for prefix in ("bronze", "silver", "gold", "legacy", "catalog"):
        if t.startswith(prefix + "_"):
            return prefix
    return "lineage" if t.startswith("uc_") else "other"


def _warehouse_tables() -> list[dict]:
    s = get_settings()
    cols = query(
        f"SELECT table_name, column_name, full_data_type, comment, ordinal_position FROM {s.catalog}.information_schema.columns "
        "WHERE table_schema = :schema ORDER BY table_name, ordinal_position", {"schema": s.schema})
    tabs = query(f"SELECT table_name, comment FROM {s.catalog}.information_schema.tables WHERE table_schema = :schema",
                 {"schema": s.schema})
    by: dict[str, dict] = {t["table_name"]: {"table": t["table_name"], "layer": layer_of(t["table_name"]), "comment": t["comment"] or "",
                                             "row_count": None, "columns": []} for t in tabs}
    for c in cols:
        if c["table_name"] in by:
            by[c["table_name"]]["columns"].append({"name": c["column_name"], "type": c["full_data_type"], "comment": c["comment"] or ""})
    if not by:
        raise RuntimeError(f"schema {s.fq_schema} has no tables")
    return sorted(by.values(), key=lambda t: t["table"])


def load_tables() -> tuple[list[dict], str, str | None]:
    def loader():
        try:
            return _warehouse_tables(), "warehouse", None
        except Exception as exc:  # noqa: BLE001
            return _synthetic_tables(), "synthetic", f"warehouse: {type(exc).__name__}: {str(exc)[:200]}"

    res = CACHE.get("tables", loader)
    if res[1] == "synthetic":
        CACHE._data.pop("tables", None)  # noqa: SLF001
    return res


def table_names() -> set[str]:
    return {t["table"] for t in load_tables()[0]}


def table_columns(table: str) -> list[dict]:
    t = next((x for x in load_tables()[0] if x["table"] == table), None)
    return t["columns"] if t else []


# ---------------------------------------------------------------------------------------------- artifacts

def _bundled_path(artifact: dict) -> pathlib.Path:
    if artifact["artifact_type"] == "databricks_sql":
        return ESTATE_DIR / "migrated" / artifact["file_name"]
    folder = {"informatica_xml": "informatica", "sql_script": "sql"}.get(artifact["artifact_type"], "scripts")
    return ESTATE_DIR / "artifacts" / folder / artifact["file_name"]


def _render(text: str) -> str:
    s = get_settings()
    return text.replace("{{catalog}}", s.catalog).replace("{{schema}}", s.schema)


def artifact_text(artifact: dict) -> tuple[str, str, str | None]:
    """(text, source, degraded_reason): the UC volume file, else the bundled copy (labelled synthetic)."""
    def loader():
        try:
            resp = workspace_client().files.download(artifact["volume_path"])
            raw = resp.contents.read()
            return raw.decode("utf-8"), "volume", None
        except Exception as exc:  # noqa: BLE001
            log.warning("volume read failed for %s: %s", artifact["artifact_id"], exc)
            text = _bundled_path(artifact).read_text(encoding="utf-8")
            return _render(text), "synthetic", f"volume: {type(exc).__name__}: {str(exc)[:160]}"

    res = CACHE.get(f"artifact:{artifact['artifact_id']}", loader)
    if res[1] == "synthetic":
        CACHE._data.pop(f"artifact:{artifact['artifact_id']}", None)  # noqa: SLF001
    return res


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


_parsed: dict[str, dict] = {}
_parsed_lock = threading.Lock()


def prefetch_artifacts() -> None:
    """Download every artifact in parallel (warms the cache before the lineage graph parses them)."""
    from concurrent.futures import ThreadPoolExecutor

    arts = load_estate().artifacts
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(lambda a: artifact_text(a), arts))


def parsed_artifact(artifact_id: str) -> dict:
    """Deterministic parse of one artifact (cached by content hash). Raises KeyError for unknown ids."""
    from backend.analysis import informatica, scripts, sqlscript

    est = load_estate()
    art = est.artifact(artifact_id)
    if art is None:
        raise KeyError(artifact_id)
    text, source, reason = artifact_text(art)
    digest = sha(text)
    with _parsed_lock:
        hit = _parsed.get(f"{artifact_id}:{digest}")
    if hit is None:
        t = art["artifact_type"]
        if t == "informatica_xml":
            body = informatica.parse(text, artifact_id)
        elif t == "sql_script":
            body = sqlscript.analyze(text, "oracle", artifact_id)
        elif t == "databricks_sql":
            body = sqlscript.analyze(text, "databricks", artifact_id)
        elif t == "shell_script":
            body = scripts.analyze_shell(text, artifact_id)
        elif t == "python_script":
            body = scripts.analyze_python(text, artifact_id)
        else:
            body = {"kind": t, "note": "no analyser for this artifact type"}
        hit = {"artifact": art, "sha256": digest, "content_source": source, "degraded_reason": reason, "analysis": body,
               "line_count": text.count("\n") + 1, "size_bytes": len(text.encode("utf-8"))}
        with _parsed_lock:
            _parsed[f"{artifact_id}:{digest}"] = hit
    return hit


def informatica_mapping(mapping_name: str) -> tuple[dict, dict] | None:
    """(parsed artifact, mapping) for an Informatica mapping name, searching every XML artifact."""
    for art in load_estate().artifacts:
        if art["artifact_type"] != "informatica_xml":
            continue
        p = parsed_artifact(art["artifact_id"])
        for m in p["analysis"].get("mappings", []):
            if m["name"].lower() == mapping_name.lower():
                return p, m
    return None


def migrated_statement(table: str) -> tuple[dict, dict] | None:
    """(parsed artifact, statement) of the migrated Databricks SQL that creates ``table``."""
    from backend.analysis.sqlscript import statement_for_target

    for art in load_estate().artifacts:
        if art["artifact_type"] != "databricks_sql":
            continue
        p = parsed_artifact(art["artifact_id"])
        st = statement_for_target(p["analysis"], table)
        if st:
            return p, st
    return None


def summary_counts(est: Estate) -> dict[str, Any]:
    by_type: dict[str, int] = {}
    for a in est.assets:
        by_type[a["asset_type"]] = by_type.get(a["asset_type"], 0) + 1
    return {"projects": len(est.projects), "artifacts": len(est.artifacts), "assets": len(est.assets),
            "assets_by_type": by_type, "table_mappings": len(est.table_mappings)}
