"""Build the synthetic migration estate in Unity Catalog (idempotent, deterministic).

1. schema + volumes (legacy_artifacts, migrated_code) with comments
2. upload the legacy artifacts (Informatica XML, SQL, scripts) and the migrated Databricks SQL to the volumes
3. bronze / legacy snapshot / estate catalog tables from app/backend/estate/data.py (<= 100 rows each, with comments)
4. run the migrated Databricks SQL on the SQL warehouse -> silver / gold (Unity Catalog records real lineage)
5. column + table comments on silver / gold, then row counts

    uv run --python 3.11 --with databricks-sdk==0.173.0 python scripts/build_estate.py \
        --profile fevm-serverless-stable-bico5u --catalog serverless_stable_bico5u_catalog \
        --schema stryker_uc07_pipeline_agent --warehouse caa78c73ee203340
"""
from __future__ import annotations

import argparse
import datetime as dt
import io
import pathlib
import re
import sys
import time
from decimal import Decimal

def _root() -> pathlib.Path:
    """Repo root: ``--root`` (bundle jobs pass ${workspace.file_path}: serverless Python tasks have no __file__), else this file."""
    if "--root" in sys.argv:
        return pathlib.Path(sys.argv[sys.argv.index("--root") + 1])
    return pathlib.Path(__file__).resolve().parents[1]


ROOT = _root()
sys.path.insert(0, str(ROOT / "app"))

from backend.estate import data as estate  # noqa: E402
from backend.estate.migrated_meta import LINEAGE_TABLES, MIGRATED_TABLES  # noqa: E402

ART_DIR = ROOT / "app" / "backend" / "estate" / "artifacts"
MIG_DIR = ROOT / "app" / "backend" / "estate" / "migrated"


def lit(v) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, Decimal)):
        return str(v)
    if isinstance(v, float):
        return repr(v)
    if isinstance(v, dt.datetime):
        return f"TIMESTAMP'{v:%Y-%m-%d %H:%M:%S}'"
    if isinstance(v, dt.date):
        return f"DATE'{v:%Y-%m-%d}'"
    s = str(v).replace("\\", "\\\\").replace("'", "\\'")
    return f"'{s}'"


def esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("'", "\\'")


class Runner:
    def __init__(self, w, warehouse: str) -> None:
        self.w, self.warehouse = w, warehouse

    def sql(self, statement: str) -> list[list]:
        from databricks.sdk.service.sql import StatementState
        r = self.w.statement_execution.execute_statement(warehouse_id=self.warehouse, statement=statement, wait_timeout="50s")
        while r.status.state in (StatementState.PENDING, StatementState.RUNNING):
            time.sleep(1)
            r = self.w.statement_execution.get_statement(r.statement_id)
        if r.status.state != StatementState.SUCCEEDED:
            raise RuntimeError(f"{r.status.state}: {r.status.error.message if r.status.error else ''}\n{statement[:400]}")
        return (r.result.data_array or []) if r.result else []


def render(sql: str, catalog: str, schema: str) -> str:
    return sql.replace("{{catalog}}", catalog).replace("{{schema}}", schema)


def split_statements(sql: str) -> list[str]:
    body = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
    return [s.strip() for s in body.split(";") if s.strip()]


def create_table(run: Runner, fq: str, spec: estate.TableSpec) -> None:
    cols = ",\n  ".join(f"`{c.name}` {c.type} COMMENT '{esc(c.comment)}'" for c in spec.columns)
    run.sql(f"CREATE OR REPLACE TABLE {fq}.{spec.name} (\n  {cols}\n) COMMENT '{esc(spec.comment)}'")
    if spec.rows:
        values = ",\n".join("(" + ", ".join(lit(v) for v in row) + ")" for row in spec.rows)
        run.sql(f"INSERT INTO {fq}.{spec.name} VALUES\n{values}")


def upload(w, volume_path: str, content: bytes) -> None:
    parent = volume_path.rsplit("/", 1)[0]
    w.files.create_directory(parent)
    w.files.upload(volume_path, io.BytesIO(content), overwrite=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default=None)
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--schema", required=True)
    ap.add_argument("--warehouse", required=True)
    ap.add_argument("--skip-upload", action="store_true")
    ap.add_argument("--root", default=None, help="repo root (bundle file path)")
    args = ap.parse_args()

    from databricks.sdk import WorkspaceClient
    w = WorkspaceClient(profile=args.profile) if args.profile else WorkspaceClient()
    run = Runner(w, args.warehouse)
    fq = f"{args.catalog}.{args.schema}"
    t0 = time.time()

    run.sql(f"CREATE SCHEMA IF NOT EXISTS {fq} COMMENT 'Stryker UC07 pipeline agent: synthetic Informatica-to-Databricks migration estate "
            f"(O2C, INV, FGL) the agent analyses. Owned by app stryker-uc07-pipeline-agent.'")
    run.sql(f"CREATE VOLUME IF NOT EXISTS {fq}.legacy_artifacts COMMENT 'Legacy Informatica PowerCenter XML exports, Oracle stored procedures and batch scripts (read by the agent).'")
    run.sql(f"CREATE VOLUME IF NOT EXISTS {fq}.migrated_code COMMENT 'Migrated Databricks SQL for the silver / gold tables (read by the agent and run by the estate build).'")
    print(f"schema + volumes ready ({time.time() - t0:.0f}s)")

    if not args.skip_upload:
        for folder in ("informatica", "sql", "scripts"):
            for f in sorted((ART_DIR / folder).iterdir()):
                upload(w, f"/Volumes/{args.catalog}/{args.schema}/legacy_artifacts/{folder}/{f.name}", f.read_bytes())
                print(f"  uploaded legacy_artifacts/{folder}/{f.name}")
        for f in sorted(MIG_DIR.glob("*.sql")):
            upload(w, f"/Volumes/{args.catalog}/{args.schema}/migrated_code/{f.name}",
                   render(f.read_text(), args.catalog, args.schema).encode())
            print(f"  uploaded migrated_code/{f.name}")

    for spec in estate.all_static_tables(f"/Volumes/{args.catalog}/{args.schema}"):
        assert len(spec.rows) <= 100, f"{spec.name} has {len(spec.rows)} rows"
        create_table(run, fq, spec)
        print(f"  {spec.layer:8} {spec.name:30} {len(spec.rows):3} rows")

    for f in ("o2c_medallion.sql", "inv_medallion.sql", "fgl_medallion.sql"):
        for stmt in split_statements(render((MIG_DIR / f).read_text(), args.catalog, args.schema)):
            target = re.search(r"TABLE\s+\S+\.(\w+)", stmt).group(1)
            run.sql(stmt)
            print(f"  migrated {target} ({f})")

    for table, (_layer, _proj, _art, comment, cols) in MIGRATED_TABLES.items():
        run.sql(f"COMMENT ON TABLE {fq}.{table} IS '{esc(comment)}'")
        for col, c in cols.items():
            run.sql(f"ALTER TABLE {fq}.{table} ALTER COLUMN `{col}` COMMENT '{esc(c)}'")

    for table, comment in LINEAGE_TABLES.items():
        cols = ",\n  ".join(f"`{c.name}` {c.type} COMMENT '{esc(c.comment)}'" for c in estate.LINEAGE_SNAPSHOT_COLUMNS)
        run.sql(f"CREATE TABLE IF NOT EXISTS {fq}.{table} (\n  {cols}\n) COMMENT '{esc(comment)}'")

    rows = run.sql(
        f"SELECT table_name FROM {args.catalog}.information_schema.tables WHERE table_schema = '{args.schema}' ORDER BY table_name")
    print("\nrow counts:")
    for (name,) in rows:
        n = run.sql(f"SELECT COUNT(*) FROM {fq}.`{name}`")[0][0]
        print(f"  {name:32} {n}")
    print(f"done in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
