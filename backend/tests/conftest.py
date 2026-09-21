import pytest
from sqlalchemy import text

from ledger.db import SessionLocal, engine
from ledger.models import Account, Base, Instrument

TABLES = [
    "lot_consumptions", "tax_lots", "transactions",
    "corporate_actions", "instruments", "accounts",
]


@pytest.fixture(scope="session", autouse=True)
def schema():
    Base.metadata.create_all(engine)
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
