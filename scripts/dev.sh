#!/usr/bin/env bash
# Database, API and web UI for development, all bound to 127.0.0.1.
set -euo pipefail
cd "$(dirname "$0")/.."

docker info >/dev/null 2>&1 || colima start
docker compose up -d --wait
.venv/bin/alembic upgrade head

.venv/bin/uvicorn ledger.api.app:app --host 127.0.0.1 --port 8000 --reload &
API_PID=$!
trap 'kill "$API_PID" 2>/dev/null || true' EXIT

echo "API  http://127.0.0.1:8000/docs"
echo "Web  http://127.0.0.1:5173"
(cd frontend && npm run dev)
