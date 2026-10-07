.PHONY: openapi test test-backend

PY := .venv/bin/python

openapi:
	$(PY) scripts/export_openapi.py

test-backend:
	.venv/bin/pytest

test: test-backend
