#!/usr/bin/env bash
# Run the backend locally against the real workspace (profile auth). The UI dev server proxies /api to :8070.
set -euo pipefail
cd "$(dirname "$0")/../app"
PROFILE="${PROFILE:-fevm-serverless-stable-bico5u}"
export UC07_PROFILE="$PROFILE"
export UC07_WAREHOUSE_ID="${UC07_WAREHOUSE_ID:-caa78c73ee203340}"
export UC07_LOCAL_USER="${UC07_LOCAL_USER:-$(databricks current-user me --profile "$PROFILE" -o json | python3 -c 'import json,sys;print(json.load(sys.stdin)["userName"])')}"
export UC07_BOOTSTRAP_ADMINS="${UC07_BOOTSTRAP_ADMINS:-$UC07_LOCAL_USER}"
export UC07_LAKEBASE_USER="$UC07_LOCAL_USER"
export DATABRICKS_APP_PORT="${PORT:-8070}"
exec ../.venv/bin/python app.py
