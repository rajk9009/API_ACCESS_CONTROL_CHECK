#!/usr/bin/env bash
# One-command QA demo: start ReportHub v1 and v2, run the QA pipeline on both, open the dashboard.
# Uses a scratch copy of qa/reporthub so the demo never changes the committed project.
set -euo pipefail
cd "$(dirname "$0")/.."

PY=${PY:-.venv/bin/python}
[ -x "$PY" ] || PY=python3
PORT=${PORT:-8700}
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
"$PY" -m gatecheck.cli serve --port "$PORT" --qa-project "$WORK"
