#!/usr/bin/env bash
# start|stop the local backend on port 8070 (only ever touches the process this script started: pid file)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PIDF="$ROOT/.local_server.pid"
case "${1:-start}" in
  start)
    UC07_SKIP_MIGRATIONS="${UC07_SKIP_MIGRATIONS:-0}" PORT=8070 nohup "$ROOT/scripts/run_local.sh" > /tmp/uc07_local.log 2>&1 &
    echo $! > "$PIDF"; echo "started $(cat "$PIDF")";;
  stop)
    if [ -f "$PIDF" ]; then kill "$(cat "$PIDF")" 2>/dev/null || true; rm -f "$PIDF"; echo stopped; fi;;
esac
