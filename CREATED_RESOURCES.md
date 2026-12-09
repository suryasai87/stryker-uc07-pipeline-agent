# Created resources (stryker-uc07-pipeline-agent)

Workspace: https://fevm-serverless-stable-bico5u.cloud.databricks.com (id 7474646946702553). Everything below was created
by this build; nothing else in the workspace was modified. The Lakebase project `stryker-demo` is shared and pre-existing
(only a schema inside its `production` branch was created, by the app service principal).

| Type | Name / id | Link / location |
|---|---|---|
| Databricks App | `stryker-uc07-pipeline-agent` (SP client id `fbbe3eae-5503-4c37-a881-8800ed486842`) | https://stryker-uc07-pipeline-agent-7474646946702553.aws.databricksapps.com · `/apps/stryker-uc07-pipeline-agent` |
| Job | `stryker-uc07-pipeline-agent-lineage-sync` (id 738015389601957, schedule PAUSED) | `/jobs/738015389601957` |
| Job | `stryker-uc07-pipeline-agent-estate-build` (id 75649429823742, on demand) | `/jobs/75649429823742` |
| Secret scope | `stryker-uc07-pipeline-agent` (key `confirm-key`, HMAC key of ticket confirmations) | `databricks secrets list-secrets stryker-uc07-pipeline-agent` |
| UC schema | `serverless_stable_bico5u_catalog.stryker_uc07_pipeline_agent` (28 tables, comments on every table + column) | `/explore/data/serverless_stable_bico5u_catalog/stryker_uc07_pipeline_agent` |
| UC volume | `...stryker_uc07_pipeline_agent.legacy_artifacts` (4 Informatica XML, 2 Oracle SQL, 1 shell, 1 Python) | `/Volumes/serverless_stable_bico5u_catalog/stryker_uc07_pipeline_agent/legacy_artifacts` |
| UC volume | `...stryker_uc07_pipeline_agent.migrated_code` (3 migrated Databricks SQL files) | `/Volumes/serverless_stable_bico5u_catalog/stryker_uc07_pipeline_agent/migrated_code` |
| UC grants | app SP: `USE CATALOG`, `USE SCHEMA` + `SELECT` on the schema, `READ VOLUME` on both volumes | (granted by `scripts/deploy.sh`) |
| Lakebase schema | `stryker_uc07_pipeline_agent` in `projects/stryker-demo/branches/production`, db `databricks_postgres` (9 tables, owned by the app SP) | `/lakebase/projects/stryker-demo` |
| Lakebase role | `dbrx-apps-fbbe3eae-...` (LAKEBASE_OAUTH_V1, auto-created by the app's `postgres` resource) | `databricks postgres list-roles projects/stryker-demo/branches/production` |
| Bundle files | `/Workspace/Users/suryasai.turaga@databricks.com/.bundle/stryker_uc07_pipeline_agent/dev` | workspace files |

Teardown (only what is listed here): `databricks bundle destroy -t dev` (app + jobs), then
`DROP SCHEMA serverless_stable_bico5u_catalog.stryker_uc07_pipeline_agent CASCADE`, `databricks secrets delete-scope
stryker-uc07-pipeline-agent`, and `DROP SCHEMA stryker_uc07_pipeline_agent CASCADE` in Lakebase. Never touch `public`
or the other schemas of `stryker-demo`.
