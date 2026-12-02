from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from ledger.api.app import create_app
from ledger.models import Instrument
from ledger.repositories.prices import PriceRepository


def index(id_, name, symbol):
    return Instrument(id=id_, symbol=symbol, exchange="INDEX", name=name,
                      asset_class="EQUITY", valuation_method="MARKET_PRICE", currency="INR")


@pytest.fixture
def client(session):
    return TestClient(create_app())


def test_ticker_reports_close_and_change(session, client):
    session.add_all([index("NIFTY50", "NIFTY 50", "Nifty 50"),
                     index("BANKNIFTY", "NIFTY BANK", "Nifty Bank")])
    session.commit()
    prices = PriceRepository(session)
    prices.upsert("NIFTY50", date(2026, 9, 17), Decimal("24000.00"), "nse-index")
    prices.upsert("NIFTY50", date(2026, 9, 18), Decimal("24120.50"), "nse-index")
    session.commit()

    r = client.get("/market/ticker")

    assert r.status_code == 200
    first = r.json()[0]
    assert first == {
        "instrument_id": "NIFTY50", "name": "NIFTY 50", "close": "24120.5000",
        "prev_close": "24000.0000", "price_date": "2026-09-18",
        "change": "120.5000", "change_pct": "0.50",
    }
    assert [row["instrument_id"] for row in r.json()] == ["NIFTY50", "BANKNIFTY"]


def test_ticker_without_prices_has_nulls(session, client):
    session.add(index("NIFTY50", "NIFTY 50", "Nifty 50"))
    session.commit()

    assert client.get("/market/ticker").json() == [{
        "instrument_id": "NIFTY50", "name": "NIFTY 50", "close": None,
        "prev_close": None, "price_date": None, "change": None, "change_pct": None,
    }]


def test_ticker_with_one_close_has_no_change(session, client):
    session.add(index("NIFTY50", "NIFTY 50", "Nifty 50"))
    session.commit()
    PriceRepository(session).upsert("NIFTY50", date(2026, 9, 18), Decimal("24120.50"), "nse-index")
    session.commit()

    row = client.get("/market/ticker").json()[0]

    assert row["close"] == "24120.5000"
    assert row["prev_close"] is None and row["change"] is None and row["change_pct"] is None


def test_ticker_ignores_non_index_instruments(seeded, client):
    assert client.get("/market/ticker").json() == []
