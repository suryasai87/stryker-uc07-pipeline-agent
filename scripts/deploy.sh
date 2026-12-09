#!/usr/bin/env bash
# Reproducible deploy of stryker-uc07-pipeline-agent (Declarative Automation Bundle + app source deploy).
#   scripts/deploy.sh            full: build UI, secret, bundle deploy, UC grants, start + deploy app, verify
#   scripts/deploy.sh --code-only  build UI + bundle deploy + app deploy (no grants / secret)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PROFILE="${PROFILE:-fevm-serverless-stable-bico5u}"
APP="stryker-uc07-pipeline-agent"
CATALOG="serverless_stable_bico5u_catalog"
SCHEMA="stryker_uc07_pipeline_agent"
CODE_ONLY="${1:-}"
cd "$ROOT"

echo "== build UI"
(cd frontend && npm ci --no-audit --no-fund >/dev/null && npm run build >/dev/null)
test -f app/static/index.html

if [ "$CODE_ONLY" != "--code-only" ]; then
  echo "== confirmation-key secret (created once; never printed)"
  if ! databricks secrets list-secrets "$APP" --profile "$PROFILE" >/dev/null 2>&1; then
    databricks secrets create-scope "$APP" --profile "$PROFILE"
  fi
  if ! databricks secrets list-secrets "$APP" --profile "$PROFILE" -o json | grep -q confirm-key; then
    databricks secrets put-secret "$APP" confirm-key --string-value "$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')" --profile "$PROFILE"
  fi
fi

echo "== bundle deploy"
databricks bundle deploy -t dev --profile "$PROFILE"

if [ "$CODE_ONLY" != "--code-only" ]; then
  SP=$(databricks apps get "$APP" --profile "$PROFILE" -o json | python3 -c 'import json,sys;print(json.load(sys.stdin)["service_principal_client_id"])')
  echo "== UC grants for app SP $SP"
  for stmt in "GRANT USE CATALOG ON CATALOG $CATALOG TO \`$SP\`" \
              "GRANT USE SCHEMA, SELECT ON SCHEMA $CATALOG.$SCHEMA TO \`$SP\`" \
              "GRANT READ VOLUME ON VOLUME $CATALOG.$SCHEMA.legacy_artifacts TO \`$SP\`" \
              "GRANT READ VOLUME ON VOLUME $CATALOG.$SCHEMA.migrated_code TO \`$SP\`"; do
    databricks experimental aitools tools query "$stmt" --profile "$PROFILE" >/dev/null
  done
  echo "== Lakebase role of the app SP"
  databricks postgres list-roles projects/stryker-demo/branches/production --profile "$PROFILE" -o json | grep -q "$SP" && echo "role present"
fi

echo "== start + deploy app source"
databricks bundle run uc07_app -t dev --profile "$PROFILE" | tail -2
databricks apps get "$APP" --profile "$PROFILE" -o json | python3 -c '
import json,sys; d=json.load(sys.stdin)
print("app:", d["app_status"]["state"], "| compute:", d["compute_status"]["state"], "| deployment:", (d.get("active_deployment") or {}).get("status",{}).get("state"))
print("url:", d["url"])'
