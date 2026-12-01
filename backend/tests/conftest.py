import os

from dbsafety import (
    NotATestDatabase,
    assert_test_database,
    derive_test_url,
    development_url,
)

# Redirect the whole suite to a dedicated database BEFORE anything imports
# ledger.config. The engine binds its URL at import time, so this has to run
# first; set any later, it is silently ignored. The `session` fixture
# TRUNCATEs every table, and against the development database that erased
# whatever was there -- observed replacing the demo portfolio with fixtures.
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or derive_test_url(
    development_url()
)

import pathlib  # noqa: E402

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from ledger.db import SessionLocal, engine  # noqa: E402
from ledger.models import Account, Instrument  # noqa: E402

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

TABLES = [
    "daily_valuations", "prices", "price_fetch_log",
    "lot_consumptions", "tax_lots", "transactions",
    "corporate_actions", "instruments", "import_batches", "accounts",
]


def _ensure_database_exists() -> None:
    """Create the test database if it is absent.

    The Postgres data volume already exists, so Postgres will not re-run its
    init scripts; the database has to be created from here. CREATE DATABASE
    cannot run inside a transaction, hence AUTOCOMMIT on a connection to the
    `postgres` maintenance database.
    """
    url = make_url(os.environ["DATABASE_URL"])
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            found = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": url.database},
            ).scalar()
            if not found:
                conn.execute(text(f'CREATE DATABASE "{url.database}"'))
    finally:
        admin.dispose()


@pytest.fixture(scope="session", autouse=True)
def schema():
    """Migrate with Alembic rather than Base.metadata.create_all.

    create_all cannot represent the append-only trigger: it is raw DDL inside a
    migration with no ORM-metadata equivalent. Running the migrations makes a
    green suite a statement about the real schema.

    The guard runs first, before anything is created or migrated, so a broken
    redirect cannot even touch a real database's schema.
    """
    try:
        assert_test_database(engine.url.database)
    except NotATestDatabase as exc:
        pytest.exit(str(exc), returncode=2)
    _ensure_database_exists()
    command.upgrade(Config(str(REPO_ROOT / "alembic.ini")), "head")
    yield


@pytest.fixture
def session():
    with SessionLocal() as s:
        # The append-only trigger blocks DELETE, so truncate instead.
        s.execute(text(f"TRUNCATE {', '.join(TABLES)} CASCADE"))
        s.commit()
        yield s
        s.rollback()


@pytest.fixture
def seeded(session):
    session.add(Account(id="ACC1", name="Zerodha", institution="Zerodha",
                        account_type="DEMAT", currency="INR"))
    session.add(Instrument(id="HDFCBANK", isin="INE040A01034", symbol="HDFCBANK",
                           name="HDFC Bank", asset_class="EQUITY",
                           valuation_method="MARKET_PRICE", currency="INR"))
    session.commit()
    return session
