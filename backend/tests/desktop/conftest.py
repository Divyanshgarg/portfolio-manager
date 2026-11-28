import os
from dataclasses import dataclass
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


DB_USER = "ledger"
DB_PASSWORD = "desktop-test-secret"  # distinctive, so argv checks can look for it
DB_NAME = "ledger"


@dataclass(frozen=True)
class RunningDb:
    url: str  # SQLAlchemy URL (postgresql+psycopg://...)
    libpq_url: str  # the same without +psycopg, for pg_dump
    pg_dump: Path
    password: str


@pytest.fixture
def running_db(cluster):
    """A started scratch cluster with an empty `ledger` database (stopped by `cluster`)."""
    from ledger.desktop.ports import free_loopback_port

    cluster.init(DB_USER, DB_PASSWORD)
    port = free_loopback_port()
    cluster.start(port)
    cluster.ensure_database(DB_USER, DB_PASSWORD, port, DB_NAME)
    libpq_url = f"postgresql://{DB_USER}:{DB_PASSWORD}@127.0.0.1:{port}/{DB_NAME}"
    yield RunningDb(
        url=libpq_url.replace("postgresql://", "postgresql+psycopg://", 1),
        libpq_url=libpq_url,
        pg_dump=cluster.pg_dump_path,
        password=DB_PASSWORD,
    )
