"""GET /api/data-model payload for the ER explorer: UC tables by layer (comments = descriptions), Lakebase tables, declared
domains (every table in exactly one), declared logical relationships, primary keys and the architecture model."""
from __future__ import annotations

from backend.analysis import estate_repo, keys
from backend.core import lakebase
from backend.core.config import get_settings
from backend.core.migrations import ddl
from backend.estate import data as estate_data

LAYER_META = {
    "bronze": "SAP ECC extracts as landed by the CDC ingest (system of record stays in SAP).",
    "silver": "Conformed tables produced by the migrated Databricks SQL.",
    "gold": "Migrated targets that replace the Oracle DW tables; consumed by notebooks, dashboards and reports.",
    "legacy": "Read-only snapshot export of the legacy Oracle DW targets, taken for parallel-run validation.",
    "catalog": "Estate catalog: projects, artifacts, registered consumers and legacy-to-migrated mappings.",
    "lineage": "Snapshot of Unity Catalog system lineage for this schema (lineage-sync job).",
}

DOMAINS = [
    ("o2c", "Order-to-Cash", "Customers, sales orders and returns: SAP KNA1 / VBAK / VBAP to the customer dimension and sales order fact.",
     ["bronze_sap_kna1", "bronze_sap_vbak", "bronze_sap_vbap", "silver_customer", "silver_sales_order_line", "gold_customer_dim",
      "gold_sales_order_fact", "legacy_w_customer_d", "legacy_w_sales_order_f", "legacy_w_sales_order_err"]),
    ("inv", "Inventory & Supply", "Batch stock and material master to daily on-hand by plant / material / storage location.",
     ["bronze_sap_mara", "bronze_sap_mchb", "silver_batch_stock", "gold_inventory_daily", "legacy_w_inventory_daily_f"]),
    ("fgl", "Finance General Ledger", "Accounting lines and exchange rates to monthly GL balances in local currency and USD.",
     ["bronze_sap_bseg", "bronze_fx_rates", "silver_gl_line", "gold_gl_balance", "legacy_w_gl_balance_f"]),
    ("estate", "Estate catalog & lineage", "What the agent reasons over: projects, artifacts, consumers, mappings and the lineage snapshot.",
     ["catalog_projects", "catalog_artifacts", "catalog_assets", "catalog_asset_dependencies", "catalog_table_mapping",
      "catalog_column_mapping", "uc_table_lineage", "uc_column_lineage"]),
    ("agent_ops", "Agent runs & validation", "Durable agent runs with their step trace, validation runs and cached explanations (Lakebase).",
     ["agent_runs", "validation_runs", "artifact_explanations"]),
    ("tickets", "Discrepancy tickets", "Confirmed discrepancy tickets, their governed workflow history and the notification outbox (Lakebase).",
     ["tickets", "ticket_history", "outbox"]),
    ("access", "Access & audit", "In-app role grants and their audit trail (Lakebase).", ["role_grants", "role_audit", "schema_migrations"]),
]

# from (many) -> to (one), logical FKs (Delta does not enforce them); validated against the real columns by the tests
RELATIONSHIPS = [
    ("bronze.bronze_sap_vbap.vbeln", "bronze.bronze_sap_vbak.vbeln", "order header"),
    ("bronze.bronze_sap_vbak.kunnr", "bronze.bronze_sap_kna1.kunnr", "sold-to"),
    ("bronze.bronze_sap_vbap.matnr", "bronze.bronze_sap_mara.matnr", "material"),
    ("bronze.bronze_sap_mchb.matnr", "bronze.bronze_sap_mara.matnr", "material"),
    ("silver.silver_sales_order_line.customer_number", "silver.silver_customer.customer_number", "customer"),
    ("gold.gold_sales_order_fact.customer_key", "gold.gold_customer_dim.customer_key", "customer key"),
    ("gold.gold_sales_order_fact.(order_number,line_number)", "silver.silver_sales_order_line.(order_number,line_number)", "order line"),
    ("gold.gold_inventory_daily.material_number", "bronze.bronze_sap_mara.matnr", "material"),
    ("legacy.legacy_w_sales_order_f.CUSTOMER_WID", "legacy.legacy_w_customer_d.CUSTOMER_WID", "legacy customer WID"),
    ("catalog.catalog_artifacts.project_id", "catalog.catalog_projects.project_id", "project"),
    ("catalog.catalog_assets.project_id", "catalog.catalog_projects.project_id", "project"),
    ("catalog.catalog_asset_dependencies.asset_id", "catalog.catalog_assets.asset_id", "asset"),
    ("catalog.catalog_table_mapping.project_id", "catalog.catalog_projects.project_id", "project"),
    ("catalog.catalog_table_mapping.legacy_artifact_id", "catalog.catalog_artifacts.artifact_id", "legacy artifact"),
    ("catalog.catalog_table_mapping.migrated_by", "catalog.catalog_assets.asset_id", "migrated by"),
    ("catalog.catalog_column_mapping.mapping_id", "catalog.catalog_table_mapping.mapping_id", "table mapping"),
    ("{pg}.ticket_history.ticket_id", "{pg}.tickets.ticket_id", "ticket"),
    ("{pg}.outbox.ticket_id", "{pg}.tickets.ticket_id", "ticket"),
    ("{pg}.tickets.source_run_id", "{pg}.agent_runs.run_id", "agent run (agent findings)"),
    ("{pg}.validation_runs.agent_run_id", "{pg}.agent_runs.run_id", "agent run"),
    ("{pg}.tickets.mapping_id", "catalog.catalog_table_mapping.mapping_id", "table mapping"),
]

PG_KEYS = {"role_grants": ["email", "role"], "role_audit": ["audit_id"], "agent_runs": ["run_id"], "validation_runs": ["validation_run_id"],
           "tickets": ["ticket_id"], "ticket_history": ["history_id"], "artifact_explanations": ["artifact_id", "sha256"],
           "outbox": ["message_id"], "schema_migrations": ["version"]}
PG_COMMENTS = {
    "role_grants": "In-app role grants (viewer / engineer / steward / admin); the deployer is the bootstrap admin.",
    "role_audit": "Every grant / revoke / bootstrap with actor and reason.",
    "agent_runs": "Durable agent runs: prompt, status, heartbeat, the append-only step trace (JSONB) and the grounded answer.",
    "validation_runs": "Validation suite executions (UI, agent or ticket verification) with every check's SQL, status and metrics.",
    "tickets": "Discrepancy tickets confirmed from grounded agent findings or failed checks; governed status workflow.",
    "ticket_history": "Every ticket change: actor, role, action, from / to status, field changes and reason.",
    "artifact_explanations": "Cached LLM explanations of legacy artifacts per content hash.",
    "outbox": "Notification outbox (Teams / email adapters; SIMULATED when not configured).",
    "schema_migrations": "Applied migration versions.",
}


def _pg_tables() -> tuple[list[dict], str]:
    s = get_settings()
    try:
        with lakebase.connection() as conn:
            cols = lakebase.fetch_all(conn, "SELECT table_name, column_name, data_type, is_nullable FROM information_schema.columns "
                                            "WHERE table_schema = %s ORDER BY table_name, ordinal_position", (s.pg_schema,))
            counts = {}
            for t in PG_KEYS:
                try:
                    counts[t] = lakebase.fetch_one(conn, f"SELECT COUNT(*) AS n FROM {s.pg_schema}.{t}")["n"]
                except Exception:  # noqa: BLE001
                    counts[t] = None
        by: dict[str, dict] = {}
        for c in cols:
            t = by.setdefault(c["table_name"], {"name": c["table_name"], "columns": [], "primary_key": PG_KEYS.get(c["table_name"], []),
                                                "comment": PG_COMMENTS.get(c["table_name"], ""), "row_count": counts.get(c["table_name"])})
            t["columns"].append({"name": c["column_name"], "type": c["data_type"], "nullable": c["is_nullable"] == "YES"})
        if by:
            return list(by.values()), "lakebase"
    except Exception:  # noqa: BLE001
        pass
    # declared DDL (labelled): parse column names from the migration statements
    out = []
    for stmt in ddl(s.pg_schema):
        if not stmt.startswith("CREATE TABLE"):
            continue
        name = stmt.split(f"{s.pg_schema}.")[1].split(" ")[0]
        body = stmt[stmt.index("(") + 1: stmt.rindex(")")]
        parts, depth, cur = [], 0, ""
        for ch in body:                       # split on top-level commas only
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            if ch == "," and depth == 0:
                parts.append(cur)
                cur = ""
            else:
                cur += ch
        parts.append(cur)
        cols = []
        for part in parts:
            tok = part.strip().split()
            if tok and tok[0].islower() and tok[0] not in ("primary", "check", "unique"):
                cols.append({"name": tok[0], "type": tok[1].lower() if len(tok) > 1 else "?", "nullable": "NOT NULL" not in part})
        out.append({"name": name, "columns": cols, "primary_key": PG_KEYS.get(name, []), "comment": PG_COMMENTS.get(name, ""), "row_count": None})
    return out, "synthetic"


def payload() -> tuple[dict, str]:
    s = get_settings()
    tables, uc_source, _reason = estate_repo.load_tables()
    pg, pg_source = _pg_tables()
    specs = {t.name: t for t in estate_data.all_static_tables()}
    schemas = []
    for layer in ("bronze", "silver", "gold", "legacy", "catalog", "lineage"):
        ts = [t for t in tables if t["layer"] == layer]
        if not ts:
            continue
        out_t = []
        for t in ts:
            pk, src = keys.declared_grain(t["table"])
            out_t.append({"table": f"{layer}.{t['table']}", "name": t["table"], "full_name": f"{s.fq_schema}.{t['table']}", "layer": layer,
                          "comment": t["comment"], "row_count": len(specs[t["table"]].rows) if t["table"] in specs else t.get("row_count"),
                          "columns": t["columns"], "primary_key": pk, "primary_key_source": "declared" if pk else None})
        schemas.append({"name": layer, "layer": layer, "full_name": s.fq_schema, "comment": LAYER_META[layer], "tables": out_t})
    known = {t["table"] for sc in schemas for t in sc["tables"]} | {f"{s.pg_schema}.{t['name']}" for t in pg}
    short = {t.split(".", 1)[1]: t for t in known}
    domains = []
    for did, name, summary, members in DOMAINS:
        ids = [short[m] for m in members if m in short]
        domains.append({"id": did, "name": name, "summary": summary, "tables": ids})
    rels = []
    for i, (f, t, label) in enumerate(RELATIONSHIPS):
        rels.append({"id": f"rel-{i + 1}", "from": f.replace("{pg}", s.pg_schema), "to": t.replace("{pg}", s.pg_schema), "label": label,
                     "kind": "logical"})
    bronze = [f"bronze.{t['table']}" for t in tables if t["layer"] == "bronze"]
    legacy = [f"legacy.{t['table']}" for t in tables if t["layer"] == "legacy"]
    arch = {
        "title": "Pipeline agent: Informatica-to-Databricks migration estate", "boundary": "Databricks",
        "nodes": [
            {"id": "sap", "label": "SAP ECC", "vendor": "system of record", "kind": "external", "zone": "outside", "mono": "SA",
             "summary": "Customer master, sales documents, batch stock and accounting documents. Referenced, never copied back.",
             "targets": bronze, "facts": [{"label": "Tables", "value": "KNA1 VBAK VBAP MARA MCHB BKPF/BSEG TCURR"}]},
            {"id": "infa", "label": "Informatica PowerCenter", "vendor": "legacy ETL (read-only export)", "kind": "external", "zone": "outside",
             "mono": "IN", "summary": "Repository REP_STRYKER_PROD exported as XML, plus Oracle procedures and batch scripts, into the UC volume.",
             "targets": ["catalog.catalog_artifacts"]},
            {"id": "oracle", "label": "Oracle DW", "vendor": "legacy targets", "kind": "external", "zone": "outside", "mono": "OR",
             "summary": "O2C_DW / INV_DW / FIN_DW targets, snapshot-exported once for parallel-run validation (read-only link, no write-back).",
             "targets": legacy},
            {"id": "volume", "label": "UC volumes", "vendor": "legacy_artifacts · migrated_code", "kind": "service", "zone": "inside", "col": 1, "row": 0,
             "products": ["unity-catalog"], "summary": "Informatica XML, SQL and scripts the agent parses; the migrated Databricks SQL."},
            {"id": "bronze", "label": "Bronze", "kind": "layer", "zone": "inside", "col": 1, "row": 1, "lane": "bronze", "products": ["unity-catalog", "delta-lake"]},
            {"id": "silver", "label": "Silver", "kind": "layer", "zone": "inside", "col": 2, "row": 1, "lane": "silver", "products": ["unity-catalog", "delta-lake"]},
            {"id": "gold", "label": "Gold", "kind": "layer", "zone": "inside", "col": 3, "row": 1, "lane": "gold", "products": ["unity-catalog", "delta-lake"]},
            {"id": "legacy", "label": "Legacy snapshot", "kind": "layer", "zone": "inside", "col": 3, "row": 2, "lane": "legacy", "products": ["unity-catalog"]},
            {"id": "catalog", "label": "Estate catalog", "kind": "layer", "zone": "inside", "col": 2, "row": 0, "lane": "catalog", "products": ["unity-catalog"]},
            {"id": "lineage", "label": "UC lineage", "vendor": "system.access + snapshot", "kind": "service", "zone": "inside", "col": 2, "row": 2,
             "lane": "lineage", "products": ["unity-catalog"]},
            {"id": "lakebase", "label": "Lakebase", "vendor": s.pg_schema, "kind": "store", "zone": "inside", "col": 4, "row": 2, "lane": "lakebase",
             "products": ["lakebase"], "summary": "Agent runs + steps, validation runs, tickets, history, outbox, roles."},
            {"id": "agent", "label": "Pipeline agent app", "vendor": "FastAPI + React", "kind": "service", "zone": "inside", "col": 4, "row": 1,
             "products": ["databricks-apps"], "summary": "Read-only tools, grounded answers, confirm-before-write tickets."},
            {"id": "llm", "label": "Model Serving", "vendor": s.llm_endpoint, "kind": "service", "zone": "inside", "col": 4, "row": 0,
             "products": ["databricks"], "summary": "Claude tool-calling loop; explanations of legacy logic."},
        ],
        "edges": [
            {"from": "sap", "to": "bronze", "label": "CDC ingest", "kind": "flow"},
            {"from": "infa", "to": "volume", "label": "XML / SQL / script export", "kind": "flow"},
            {"from": "oracle", "to": "legacy", "label": "snapshot export (read-only)", "kind": "flow"},
            {"from": "bronze", "to": "silver", "label": "migrated SQL", "kind": "flow"},
            {"from": "silver", "to": "gold", "label": "migrated SQL", "kind": "flow"},
            {"from": "gold", "to": "lineage", "label": "lineage events", "kind": "flow"},
            {"from": "volume", "to": "agent", "label": "parse", "kind": "flow"},
            {"from": "catalog", "to": "agent", "label": "consumers + mappings", "kind": "flow"},
            {"from": "gold", "to": "agent", "label": "validation SQL (read-only)", "kind": "flow"},
            {"from": "legacy", "to": "agent", "label": "compare", "kind": "flow"},
            {"from": "agent", "to": "llm", "label": "tool calls", "kind": "flow"},
            {"from": "agent", "to": "lakebase", "label": "runs · tickets", "kind": "publish"},
        ],
    }
    pg_out = [{"name": t["name"], "columns": t["columns"], "primary_key": t["primary_key"], "comment": t["comment"], "row_count": t["row_count"]}
              for t in pg]
    source = "synthetic" if "synthetic" in (uc_source, pg_source) else "warehouse"
    return {"catalog": s.catalog, "schemas": schemas, "lakebase": {"schema": s.pg_schema, "tier": "production branch", "tables": pg_out},
            "domains": domains, "relationships": rels, "architecture": arch, "sources": {"unity_catalog": uc_source, "lakebase": pg_source}}, source
