import os
from pathlib import Path

import pytest

from ledger.desktop.paths import resource_dir


@pytest.fixture(scope="session")
def pg_bin() -> Path:
    """Bundled Postgres bin dir: $LEDGER_PG_BIN, else <repo root>/postgres/bin."""
    bin_dir = Path(os.environ.get("LEDGER_PG_BIN") or resource_dir() / "postgres" / "bin")
    if not (bin_dir / "initdb").exists():
        pytest.skip(f"no Postgres binaries at {bin_dir}; run scripts/fetch_postgres.py")
    return bin_dir


@pytest.fixture
def cluster(pg_bin, tmp_path):
    from ledger.desktop.postgres import PostgresCluster

    c = PostgresCluster(pg_bin, tmp_path / "pgdata", tmp_path / "postgres.log")
    try:
        yield c
    finally:
        c.stop()  # never leave a postmaster behind, even when the test failed
