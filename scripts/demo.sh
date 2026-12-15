#!/usr/bin/env bash
# One-command demo: start the vulnerable ShopNest API, scan it, prove the flaws, open the dashboard.
set -euo pipefail
cd "$(dirname "$0")/.."

PY=${PY:-.venv/bin/python}
[ -x "$PY" ] || PY=python3

"$PY" -m uvicorn sample_app.shopnest.main:app --port 8011 --log-level warning &
API_PID=$!
trap 'kill $API_PID 2>/dev/null || true' EXIT

for _ in $(seq 1 30); do curl -sf http://127.0.0.1:8011/health >/dev/null && break; sleep 0.5; done

"$PY" -m gatecheck.cli scan . --ai "${GATECHECK_AI:-auto}"
"$PY" -m gatecheck.cli verify
"$PY" -m gatecheck.cli serve --port 8700
