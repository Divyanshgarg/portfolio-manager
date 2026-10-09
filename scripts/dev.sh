#!/usr/bin/env bash
# Database, API and web UI for development, all bound to 127.0.0.1.
set -euo pipefail
cd "$(dirname "$0")/.."

for port in 8000 5173; do
  if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "port $port is already in use on 127.0.0.1; stop whatever holds it (lsof -nP -iTCP:$port -sTCP:LISTEN) and re-run make dev" >&2
    exit 1
  fi
done

docker info >/dev/null 2>&1 || colima start
docker compose up -d --wait
.venv/bin/alembic upgrade head

.venv/bin/uvicorn ledger.api.app:app --host 127.0.0.1 --port 8000 --reload &
API_PID=$!
trap 'kill "$API_PID" 2>/dev/null || true' EXIT

echo "API  http://127.0.0.1:8000/docs"
echo "Web  http://127.0.0.1:5173"
(cd frontend && npm run dev)
