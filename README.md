# stryker-uc07-pipeline-agent

**Stryker use case 07 (EDT Delivery):** a Databricks AI agent that analyses data pipelines migrated from Informatica
PowerCenter to Databricks, identifies discrepancies and explains the impact of changes across projects.

* App: https://stryker-uc07-pipeline-agent-7474646946702553.aws.databricksapps.com
* Full documentation: [docs/PROJECT_DOCUMENTATION.md](docs/PROJECT_DOCUMENTATION.md) (architecture, data model, business rules,
  redeploy, tests, found-and-fixed)
* Workspace resources: [CREATED_RESOURCES.md](CREATED_RESOURCES.md)

## The five capabilities

| Capability | Screen | Agent tool |
|---|---|---|
| Legacy logic analysis (Informatica XML, Oracle SQL, scripts) | Legacy logic | `analyze_legacy_artifact`, `compare_legacy_vs_migrated` |
| Data lineage (upstream / downstream, table + column) | Lineage graph | `get_lineage` |
| Key validation (natural / composite keys, duplicates, grain) | Key validation | `profile_keys`, `describe_table` |
| Impact analysis (tables, pipelines, notebooks, reporting) | Impact analysis | `analyze_impact` |
| Automated validation (generated SQL, discrepancies) | Validation runs | `run_validation`, `run_sql` |

The **Agent console** runs Claude (`databricks-claude-sonnet-5`) over these read-only tools, streams every step (reasoning,
tool calls, SQL, results) from Lakebase, and only accepts answers that cite ids its tools returned (validated in code, one
repair round). Findings become **discrepancy tickets** only after a signed, one-use confirmation; stewards triage, approve or
override, and verify by re-running the related checks.

## Layout

```
app/                    deployed source: app.py (FastAPI) + backend/ + static/ (built UI) + requirements.txt
  backend/estate/       deterministic synthetic estate (data.py), legacy artifacts, migrated Databricks SQL
  backend/analysis/     parsers, lineage graph, keys, impact, validation, logic diff, SQL guard
  backend/agent/        tool loop, tools, grounding, redaction, HMAC confirmations, prompts
frontend/               React 19 + Vite 8 + Tailwind v4 + framer-motion + @xyflow/react
scripts/                build_estate.py, gen_informatica.py, deploy.sh, local_server.sh, pg.py
jobs/lineage_sync.py    UC system lineage -> uc_table_lineage / uc_column_lineage
resources/, databricks.yml   Declarative Automation Bundle (app + 2 jobs)
tests/unit/             offline pytest; tests/e2e_*.py Playwright against the deployed app
```

## Run / deploy

```bash
scripts/deploy.sh                       # full deploy (UI build, secret, bundle, grants, app)
.venv/bin/python -m pytest tests/unit -q
cd frontend && npx vitest run
```
