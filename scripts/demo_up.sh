#!/usr/bin/env bash
# One command to a presentable demo: build + start the stack, wait until healthy, seed the demo scenario
# (Chandrapur change run, halt recommendations) and smoke-check every demo endpoint.
#
#   ./scripts/demo_up.sh            start, keep existing cases/decisions
#   ./scripts/demo_up.sh --fresh    also clear halts, cases, notices, checklist and audit log (rehearsal reset)
#   ./scripts/demo_up.sh --no-build skip the image build
set -euo pipefail
cd "$(dirname "$0")/.."

FRESH=0; BUILD=--build
for a in "$@"; do
  case "$a" in
    --fresh) FRESH=1 ;;
    --no-build) BUILD= ;;
    *) echo "unknown option $a"; exit 2 ;;
  esac
done

[ -d data/11_synthetic_records ] || [ -d data/Data/11_synthetic_records ] || { echo "data/ is missing: run ./scripts/sync_data.sh first."; exit 1; }
if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created .env from .env.example (development placeholders; fine for a local demo)."
fi

echo "==> Starting the stack"
docker compose up -d $BUILD

echo "==> Waiting for the API"
for i in $(seq 1 90); do
  if curl -sf localhost:8000/health >/dev/null; then break; fi
  [ "$i" = 90 ] && { echo "API did not become healthy; see: docker compose logs api --tail 80"; exit 1; }
  sleep 2
done

if [ "$FRESH" = 1 ]; then
  echo "==> Clearing workflow state (lease alerts, halts, cases, documents, checklist, audit log)"
  docker compose exec -T db psql -q -U khanij -d khanij -c \
    "TRUNCATE lease_alerts, case_documents, case_facts, enforcement_cases, halt_recommendations, ec_checklist, audit_log;
     ALTER SEQUENCE enforcement_case_seq RESTART WITH 1; ALTER SEQUENCE lease_alert_seq RESTART WITH 1;"
  docker compose exec -T api python -m app.load >/dev/null
fi

python3 scripts/demo_seed.py
