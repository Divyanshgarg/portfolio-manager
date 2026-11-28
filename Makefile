.PHONY: dev openapi test test-backend test-frontend e2e app

PY := .venv/bin/python

dev:
	scripts/dev.sh

openapi:
	$(PY) scripts/export_openapi.py
	cd frontend && npm run openapi

test-backend:
	.venv/bin/ruff check backend
	.venv/bin/pytest

test-frontend:
	cd frontend && npm run lint && npm run typecheck && npm test

test: test-backend test-frontend

e2e:
	cd frontend && npm run e2e

app:
	scripts/build_app.sh
