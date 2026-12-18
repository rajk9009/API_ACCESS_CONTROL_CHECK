#!/usr/bin/env bash
# One-command QA demo: start ReportHub v1 and v2, run the QA pipeline on both, open the dashboard.
# Uses a scratch copy of qa/reporthub so the demo never changes the committed project.
set -euo pipefail
cd "$(dirname "$0")/.."

# Python: $PY if set, else the project's virtual environment (.venv or venv), else python3.
if [ -z "${PY:-}" ]; then
  for candidate in .venv/bin/python venv/bin/python; do
    [ -x "$candidate" ] && PY=$candidate && break
  done
  PY=${PY:-python3}
fi
if ! "$PY" -c "import fastapi, uvicorn, gatecheck" 2>/dev/null; then
  echo "GateCheck is not installed for $PY. Create a virtual environment and run: pip install -e \".[dev]\"" >&2
  exit 1
fi

port_free() { "$PY" -c "import socket,sys; s=socket.socket(); sys.exit(s.connect_ex(('127.0.0.1', $1)) == 0)"; }

# The demo APIs must use 8021 and 8022 (qa/reporthub/qa.yml points there).
for port in 8021 8022; do
  if ! port_free "$port"; then
    echo "Port $port is already in use. Stop whatever is running there (for example an earlier demo) and try again." >&2
    exit 1
  fi
done

# Dashboard: $PORT if set, else 8700, moving to the next free port if 8700 is taken.
if [ -z "${PORT:-}" ]; then
  PORT=8700
  while ! port_free "$PORT"; do PORT=$((PORT + 1)); done
  [ "$PORT" = 8700 ] || echo "Port 8700 is in use, so the dashboard will use port $PORT."
elif ! port_free "$PORT"; then
  echo "Port $PORT is already in use. Pick another, for example: PORT=8710 $0" >&2
  exit 1
fi
WORK=${WORK:-$(mktemp -d)/reporthub}
cp -R qa/reporthub "$WORK"
rm -rf "$WORK/runs" "$WORK/plan.json" "$WORK/review.json"

"$PY" -m uvicorn sample_app.reporthub.main:app_v1 --port 8021 --log-level warning &
V1=$!
"$PY" -m uvicorn sample_app.reporthub.main:app_v2 --port 8022 --log-level warning &
V2=$!
trap 'kill $V1 $V2 2>/dev/null || true' EXIT
for port in 8021 8022; do
  for _ in $(seq 1 30); do curl -sf "http://127.0.0.1:$port/health" >/dev/null && break; sleep 0.5; done
done

GC() { "$PY" -m gatecheck.cli qa "$@" --project "$WORK"; }
GC plan --ai "${GATECHECK_AI:-auto}"
if [ "${QA_AUTO_ANSWER:-1}" = "1" ]; then
  GC answer Q-01 0 && GC answer Q-02 0 && GC answer Q-03 0
  GC approve --all
fi
GC run --build v1 || true
GC run --build v2 || true
GC compare v1 v2 || true
GC ci-summary --run v2 --against v1 --fail-on new || true

echo
echo "QA project copy: $WORK"
echo "Dashboard: http://localhost:$PORT/qa   (Ctrl+C to stop everything)"
"$PY" -m gatecheck.cli serve --port "$PORT" --qa-project "$WORK"
