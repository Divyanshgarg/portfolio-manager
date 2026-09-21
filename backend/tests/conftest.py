import pathlib

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from ledger.db import SessionLocal
from ledger.models import Account, Instrument

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

TABLES = [
    "lot_consumptions", "tax_lots", "transactions",
    "corporate_actions", "instruments", "accounts",
]


@pytest.fixture(scope="session", autouse=True)
def schema():
    """Migrate with Alembic rather than Base.metadata.create_all.

    create_all cannot represent the append-only trigger: it is raw DDL inside a
    migration with no ORM-metadata equivalent. On a fresh database create_all
    would therefore build the tables WITHOUT the trigger, and the immutability
    tests would be exercising a schema that differs from the one that ships.
    The same gap widens for any future migration that alters a column or adds a
    constraint. Running the migrations makes a green suite a statement about the
    real schema.
    """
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
