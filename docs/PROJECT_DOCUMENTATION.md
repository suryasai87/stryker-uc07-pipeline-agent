# Stryker UC07: Pipeline Migration Agent

**Requirement (EDT Delivery):** a Databricks AI agent that analyses data pipelines, identifies discrepancies and explains the
impact of changes across projects, with five capabilities: legacy logic analysis, data lineage, key validation, impact
analysis and automated validation.

**App:** https://stryker-uc07-pipeline-agent-7474646946702553.aws.databricksapps.com (workspace fevm-serverless-stable-bico5u).

## 1. What it does

| Capability | Deterministic tool (read-only) | Screen | What the user gets |
|---|---|---|---|
| Legacy logic analysis | `analyze_legacy_artifact`, `compare_legacy_vs_migrated` | Legacy logic | Informatica PowerCenter XML parsed into a transformation graph with field-level expression chains and the row path (filters, router, lookups, aggregator, joiner, sequence, update strategy); Oracle procedures and migrated SQL parsed with sqlglot; shell / Python batch scripts parsed (workflows run, procedures, files, schedule; secrets redacted). The model explains the parse in business terms. A rule-based logic diff compares the legacy mapping with the migrated Databricks SQL. |
| Data lineage | `get_lineage` | Lineage graph | Upstream sources and downstream dependents of any table / pipeline / Informatica mapping / procedure / script / report, table or column level, with the evidence behind every edge (Informatica XML, Oracle SQL, scripts, migration mapping, asset catalog, Unity Catalog system lineage or its snapshot, parsed migrated SQL). |
| Key validation | `profile_keys`, `describe_table` | Key validation | Declared vs inferred grain, uniqueness of every natural / composite candidate key, null keys, duplicate groups and *which columns vary inside them* (CDC versions, batch rows, dimension fan-out), with the SQL. |
| Impact analysis | `analyze_impact` | Impact analysis | For a changed column, table, legacy transformation or asset: affected tables, pipelines / jobs, notebooks and reporting assets (dashboards, reports, Genie spaces), each with path, confidence (column-confirmed / whole table / via upstream asset / other columns only), severity from criticality, and a cross-project flag. |
| Automated validation | `run_validation`, `run_sql` | Validation runs | A generated suite per legacy-to-migrated table pair (row count, key uniqueness both sides, key coverage, null profile, numeric totals, column-level diffs with tolerance, unknown-member semantics for surrogate keys, referential integrity), run read-only on the warehouse, every check with its SQL, metrics and a sample of the discrepancy. Stored in Lakebase. |

Screens: How It Works (animated flow + Where it runs), Agent console, Legacy logic, Lineage graph, Key validation, Impact
analysis, Validation runs, Discrepancy tickets (+ Outbox), Data model (ER explorer), Admin (roles, audit, status, lineage job).

## 2. Architecture

```
SAP ECC (KNA1, VBAK/VBAP, MARA, MCHB, BKPF/BSEG, TCURR)      Informatica PowerCenter (XML export)      Oracle DW (snapshot export)
        |  CDC ingest (synthetic)                                    |                                        |
        v                                                            v                                        v
  UC bronze_sap_* --migrated Databricks SQL--> silver_* --> gold_*    UC volume legacy_artifacts + migrated_code   UC legacy_w_*
        \_________________ system.access lineage (live) / uc_*_lineage snapshot (lineage-sync job) ___________/
                                            |
                 FastAPI app (app SP) -- read-only tools --> Claude (databricks-claude-sonnet-5) tool-calling loop
                         |                                               |
                         |                         final_answer -> grounding validator (1 repair round)
                         v
        Lakebase stryker-demo/production, schema stryker_uc07_pipeline_agent:
        agent_runs (+ step trace), validation_runs, tickets, ticket_history, outbox, artifact_explanations, role_grants, role_audit
```

* **Modern monolith**: React 19 + Vite 8 + TypeScript + Tailwind v4 HSL tokens (dark default, light toggle) + framer-motion +
  lucide + @xyflow/react, built into `app/static` and served by FastAPI (`/assets` mount, SPA catch-all after `/api/*`).
* **Read choke point** (`backend/core/reader.py`): Lakebase -> warehouse / UC volume -> labelled synthetic copy (the same
  deterministic generator and bundled artifacts). Reads never 500 (a global GET handler also degrades to an empty, labelled
  envelope). Writes fail loudly (400 / 403 / 404 / 409 / 503). Every page shows the source pill.
* **Lakebase ownership**: the app service principal runs the migrations on startup and owns the schema; the deployer's
  local user is `databricks_superuser` and only reads / verifies.
* **Unity Catalog lineage**: the estate build runs the migrated SQL on the SQL warehouse, so Unity Catalog records real
  table and column lineage. The app SP cannot read `system.access` (not granted; we do not modify system grants), so the
  `-lineage-sync` job (runs as the deployer) snapshots the schema's lineage into `uc_table_lineage` / `uc_column_lineage`;
  the app reads live system tables if it can, else the snapshot, else says so and uses the parsed graph.

## 3. The synthetic migration estate (deterministic, seed 7, <= 100 rows per table)

Three projects migrated from Informatica PowerCenter 10.4 / Oracle DW to Databricks:

* **O2C Order-to-Cash**: `wf_O2C_CUSTOMER_DIM` (m_O2C_W_CUSTOMER_D, SCD1 + unknown member) and `wf_O2C_SALES_ORDER_FACT`
  (m_O2C_W_SALES_ORDER_F: filter, two lookups, expression, router to an error table, sequence), procedure
  `SP_REFRESH_OPEN_BACKLOG`, batch `run_o2c_nightly.sh`.
* **INV Inventory & Supply**: `wf_INV_DAILY_ONHAND` (joiner, filter, NVL expression, aggregator).
* **FGL Finance GL**: `wf_FGL_GL_BALANCE` (signed amounts, daily FX lookup, aggregator), procedure `SP_AR_GL_TIEOUT`
  (reads O2C and FGL: the cross-project dependency), `fx_rate_extract.py`.

Planted defects, all produced by the migrated SQL itself (not by edited rows) and all detected deterministically:

| # | Defect | Where | Detected by |
|---|---|---|---|
| 1 | Customer CDC versions kept (SCD1 lost) -> duplicate natural keys | silver_customer / gold_customer_dim | `scd1_not_preserved`, key profile (valid_from varies), `key_unique_migrated` |
| 2 | CDC replays kept -> (order_number, line_number) grain violation | silver_sales_order_line / gold_sales_order_fact | key profile, `key_unique_migrated` |
| 3 | Filter on cancelled / rejected orders dropped -> row-count drift (75 vs 48) | gold_sales_order_fact | `filter_dropped`, `row_count`, `key_coverage`, `numeric_totals` |
| 4 | Unknown customer default 0 instead of -1 (and no -1 member) | gold_sales_order_fact / gold_customer_dim | `lookup_default_changed`, `unknown_member_missing`, `column_diff:customer_key`, `referential:customer_key` |
| 5 | Aggregator and NVL(…,0) lost -> batch grain leak + NULL nettable stock | gold_inventory_daily | `aggregation_missing`, `null_handling_dropped`, key profile, `null_profile`, column diffs |
| 6 | FX lookup uses month-end instead of posting-date daily rate | gold_gl_balance | `lookup_condition_changed`, `column_diff:balance_usd` |
| + | Router to W_SALES_ORDER_ERR not migrated; lookup "Use Last Value" vs plain LEFT JOIN | gold_sales_order_fact | `router_not_migrated`, `lookup_multiple_match` |

### Unity Catalog tables (row counts)

| Layer | Table | Rows |
|---|---|---|
| bronze | bronze_sap_kna1 / _vbak / _vbap / _mara / _mchb / _bseg / bronze_fx_rates | 28 / 30 / 62 / 15 / 36 / 66 / 54 |
| silver | silver_customer / silver_sales_order_line / silver_batch_stock / silver_gl_line | 27 / 62 / 36 / 66 |
| gold | gold_customer_dim / gold_sales_order_fact / gold_inventory_daily / gold_gl_balance | 27 / 75 / 30 / 24 |
| legacy | legacy_w_customer_d / _w_sales_order_f / _w_sales_order_err / _w_inventory_daily_f / _w_gl_balance_f | 25 / 48 / 1 / 18 / 24 |
| catalog | catalog_projects / _artifacts / _assets / _asset_dependencies / _table_mapping / _column_mapping | 3 / 11 / 16 / 52 / 4 / 35 |
| lineage | uc_table_lineage / uc_column_lineage (lineage-sync job) | see section 8 |

### Lakebase tables (schema `stryker_uc07_pipeline_agent`, app-owned)

`agent_runs` (one row per run, the step trace as an append-only JSONB array, retention 100), `validation_runs` (checks as
JSONB, retention 100), `tickets`, `ticket_history`, `outbox` (retention 100), `artifact_explanations`, `role_grants`,
`role_audit`, `schema_migrations`. Partial unique indexes: one use per confirmation token, one ticket per
(actor, idempotency key), one open ticket per discrepancy fingerprint; the app checks they exist at startup.

## 4. The agent ("the agent proposes, the server disposes")

* **Loop**: OpenAI-compatible chat completions on `databricks-claude-sonnet-5` with 10 function tools + a typed
  `final_answer` tool. Budgets: 14 tool calls / 10 model turns per run, per-tool caps (e.g. `run_sql` 4, `run_validation` 3).
  Bad arguments return retryable JSON with guidance; budget exhaustion returns a non-retryable code and "answer now";
  errors never return stack traces ("do not infer or fabricate").
* **Read-only**: every tool result carries `write_performed: false`; `run_sql` is parsed with sqlglot, must be one
  SELECT / UNION / WITH, no DDL / DML / commands / table functions, tables only from the app schema (unqualified names are
  qualified), LIMIT capped at 200 (the model sees 50 rows).
* **Grounding in code** (`agent/grounding.py`): the final answer may only cite ids returned by tools in this run (plus the
  app-owned estate index in the prompt). Checked: citations, every finding's table / columns / evidence_ref, and every
  identifier-shaped token in the markdown (tables, table.column, asset / artifact / mapping / check / validation-run ids,
  Informatica mappings and transformations, Oracle tables). A table.column also passes when its table was returned and the
  column really exists. One repair round with the validator's feedback; a second failure fails the run cleanly.
  Pydantic `extra="forbid"` on the typed answer.
* **Tool results are data**: the prompt says so; artifact text never reaches the model raw (only the parse); credentials
  are redacted before anything is stored or sent.
* **Durable runs** (`agent/runner.py`): the client supplies the run UUID (same id + same body = same run; different body =
  409; another user's run = 404). Work runs in a server thread; closing the tab never cancels it. Every step that extends the
  transcript stores the exact message, so `recover()` at startup rebuilds an interrupted run from its steps and continues
  without re-running tools; a completed run is never re-run. The UI polls `?after=<seq>` every 1.2 s.
  *Deviation:* the Agent Bricks durable runtime was not used; the Lakebase run store + polling gives the same
  guarantees inside the time box (allowed by the brief).
* **Confirm before write**: a finding (or a failed check) becomes a ticket only via `prepare` (server materialises the draft
  from the stored run / check, fingerprints it and issues an HMAC token bound to actor, source, fingerprint and idempotency
  key, 600 s, key from the secret app resource) and `confirm` (verify, replay check, re-materialise and compare fingerprint ->
  409 on drift, one transaction: ticket + history + outbox; unique indexes enforce one use).
* **Redaction** (`agent/redaction.py`): one module on every exit (API responses, tool results to the model, stored steps,
  artifact text, ticket evidence). Credentials always masked; customer names masked for the viewer role.

## 5. Business rules

* **Roles** (in-app, Lakebase, audited): viewer (read), migration engineer (run the agent and validations, save tickets,
  start / resolve / comment), data steward (triage approve / override / reject with reason, assign, verify, reopen), admin
  (roles, lineage job, caches). The deployer (and `UC07_BOOTSTRAP_ADMINS`) is the bootstrap admin, from the bundle's
  `${workspace.current_user.userName}`; last-admin guard on revoke. Admins can **View as** any role (header
  `X-UC07-View-As`; never escalates a non-admin).
* **Governed-but-editable**: the suggested severity and root cause (agent finding or the rule-based logic comparison for a
  failed check) are proposals; a steward approves or overrides (severity + root cause + reason) or rejects (reason); every
  change is a `ticket_history` row with actor, acting role, from / to status, field changes and reason.
* **Ticket workflow**: OPEN -> TRIAGED | REJECTED; TRIAGED -> IN_PROGRESS -> RESOLVED; RESOLVED -> VERIFIED only when the
  related validation checks re-run and pass (else 409 and a `verify_failed` history row); RESOLVED / VERIFIED / REJECTED ->
  OPEN (reopen with reason). Optimistic concurrency with `expected_version` + `SELECT ... FOR UPDATE`.
* **Notifications**: outbox with a Teams adapter (Adaptive Card to `TEAMS_WEBHOOK_URL`) and an SMTP adapter, used only when
  configured; otherwise SIMULATED and listed on the Outbox tab. Rules: new HIGH ticket -> owning team; assignment -> assignee;
  SLA reminder at 1x (high 24 h, medium 72 h, low 168 h) and escalation to the owning team at 2x, per ticket / status / day
  (dedupe keys), evaluated every 15 minutes and on demand.

## 6. How to redeploy

```bash
scripts/deploy.sh              # build UI, secret (once), bundle deploy, UC grants, start + deploy app, verify
scripts/deploy.sh --code-only  # build UI + bundle deploy + app deploy
# rebuild the estate (UC tables + volumes) and re-snapshot lineage:
databricks bundle run estate_build -t dev --profile fevm-serverless-stable-bico5u
# or locally:
uv run --no-project --python 3.11 --with databricks-sdk==0.173.0 python scripts/build_estate.py --profile fevm-serverless-stable-bico5u \
  --catalog serverless_stable_bico5u_catalog --schema stryker_uc07_pipeline_agent --warehouse caa78c73ee203340
```

Local development: `scripts/local_server.sh start` (backend on :8070 with the CLI profile; set `UC07_SKIP_MIGRATIONS=1`:
the SP owns the schema) and `cd frontend && npm run dev` (:5187, proxies `/api`).

## 7. Tests

* `.venv/bin/python -m pytest tests/unit -q`: offline (no workspace): generator limits and planted scenarios, Informatica /
  SQL / script parsers, logic diff finds every planted defect (and no false grain finding), lineage + impact paths, SQL guard,
  grounding validator, HMAC token, redaction, validation suite generation + evaluation, key-grain explanations, the agent loop
  with a scripted fake model (grounded answer, one repair round, schema rejection, budgets, recovery from steps without
  re-running tools), the API contract with Lakebase down (every read < 500 and labelled, writes fail loudly, roles enforced,
  view-as cannot escalate), data model (every table in one domain, relationship endpoints exist), DDL indexes.
* `cd frontend && npx vitest run`: markdown safety, agent console (trace, grounded answer, save finding only after confirm,
  same Idempotency-Key on prepare and confirm, viewer cannot run), tickets (steward triage with reason, engineer has no
  triage), How It Works (new-tab deep links, empty panel renders nothing), ER explorer (adapter + level switching).
* `tests/e2e_smoke.py`: Playwright smoke of every page on the deployed URL (bearer only for the app host), ER levels, logic
  diff tab; screenshots in `docs/screenshots/`.
* `tests/e2e_workflow.py`: deployed UI workflow: agent finding -> Save as ticket -> confirm -> steward approves -> history;
  failed check -> ticket via API -> replay returns the same ticket.

Results: see section 8.

## 8. Acceptance evidence (2026-12-09)

* `databricks apps get stryker-uc07-pipeline-agent`: app RUNNING, compute ACTIVE, active deployment SUCCEEDED.
* `/api/startup` on the deployed app: migrations v4 as the SP, `missing_indexes: []`, 0 runs to recover.
* Playwright smoke on the deployed URL: **16/16 passed, 0 console errors** (10 pages + agent run + ticket detail, the
  four ER levels, the logic-diff tab, View-as viewer, the business-explanation tab). Every page's source pill is `lakebase`
  or `warehouse` (never synthetic). Screenshots: `docs/screenshots/*.png`.
* End-to-end workflow on the deployed app (`tests/e2e_workflow.py`): agent finding -> Save as ticket -> confirm -> `DT-1002`
  OPEN -> steward approves -> TRIAGED with `ticket_history` rows (created, triage_approve) and a SIMULATED Teams outbox row;
  failed check `TM-FGL-01:column_diff:balance_usd` (VR-2FE53249) -> `DT-1003`, the replayed confirm returns the same ticket.
  Earlier: DT-1001 override -> assign -> start -> resolve -> verify refused with 409 (`verify_failed` history, checks still
  failing) -> reopen. Verified in Lakebase with `scripts/pg.py`.
* Agent runs on the deployed app (Lakebase, grounded): `919e8cda…` key validation (3 tools), `d7c2f8fb…` impact + lineage +
  logic diff + validation (4 tools: `get_lineage`, `compare_legacy_vs_migrated`, `analyze_impact`, `run_validation`;
  grounded, no repair). `d61cada6…` is kept as a real example of the grounding validator rejecting an answer twice
  (see found-and-fixed).
* Row counts: 28 UC tables all within 1-100 (bronze 15-66, silver 27-66, gold 24-75, legacy 1-48, catalog 3-52,
  uc_table_lineage 15, uc_column_lineage 99); 9 Lakebase tables all within 1-100, all owned by the app SP
  (`fbbe3eae-…`).
* Offline tests: **pytest 78 passed**, **vitest 10 passed**. `grep -rn "TODO|FIXME|mock"` over app code: no matches.
* Jobs: `-lineage-sync` and `-estate-build` (build_estate -> snapshot_lineage) both ran SUCCESS.

## 9. Found and fixed

| Found | Fix |
|---|---|
| `databricks-claude-sonnet-5` rejects the `temperature` parameter | only send it when explicitly set |
| Claude may return `content` as a list of blocks | normalise to text in `agent/llm.py` |
| Grounding validator flagged tool names in backticks (`profile_keys`) | tool names are not data ids: skipped |
| Model turns had empty text, so the trace showed no reasoning | prompt asks for one sentence before each tool batch |
| React Flow defaults to `colorMode="light"` and adds a `.light` class that also matches the app's light tokens, so canvases rendered light inside the dark theme | pass the app theme as `colorMode` |
| Legacy mapping graph too small to read (9 layers in one row) | snake layout, 5 layers per band |
| `_legacy_refs` assumed workflow dicts; shell analysis returns names -> the agent tool and explanations failed on scripts | accept both; regression test runs the tool on every artifact type |
| Explanations: JSON truncated at 2000 tokens; step names guessed | 4000 tokens, compact output, the model gets `allowed_step_names` (ungrounded steps are still dropped) |
| Logic diff: false `grain_changed` on FGL (BKPF header fields landed on bronze_sap_bseg) and a self-lookup flagged as not migrated | declared STG_BKPF equivalence; SCD self-lookups are covered by the update-strategy rule |
| `sqlglot` 30 renamed `Select.args["from"]` to `from_` | read both |
| Local run set `DATABRICKS_APP_PORT`, so the app thought it ran on Apps and ignored the local user | Apps detection uses `DATABRICKS_APP_NAME` only |
| Local migrations cannot alter SP-owned objects (expected) | `UC07_SKIP_MIGRATIONS=1` locally; the SP owns the schema |
| DDL fallback parser split columns on newlines only | split on top-level commas |
| The grounding validator rejected `LKP_CUSTOMER_WID` (a port name quoted inside a legacy expression the tool returned) twice, failing a deployed run | every identifier-shaped token literally present in a tool result is added to the run's grounded set; invented ids are still rejected (test) |
| `estate-build` job failed: serverless Python tasks have no `__file__` | the bundle passes `--root ${workspace.file_path}` |
| Validation page showed the 1-check ticket-verification run as "last run" | latest full run (UI / agent) is shown and opened by default |

## 10. Known limitations / simulated

* Teams and email are not configured in this workspace: notifications are SIMULATED in the outbox (adapters are real).
* The estate is synthetic (fictional hospitals, Stryker-style SKUs and plants). Registered consumers (notebooks, dashboards,
  reports, Genie space) are catalog entries describing the customer's estate, not workspace objects.
* Key profiling, validation and `run_sql` need the SQL warehouse; when it is down those endpoints return a labelled
  "unavailable" envelope instead of a synthetic result.
* The app SP reads Unity Catalog lineage through the snapshot job (no grant on the system schema was made).
