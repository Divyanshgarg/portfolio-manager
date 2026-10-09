from datetime import date
from decimal import Decimal

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from ledger.api.app import create_app
from ledger.api.deps import get_price_service, get_session, get_today
from ledger.repositories.prices import PriceRepository
from ledger.services.pricing import FetchReport
from ledger.services.valuation import ValuationService

THURSDAY, FRIDAY, SUNDAY = date(2026, 9, 17), date(2026, 9, 18), date(2026, 9, 20)

BUY = {"account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
       "trade_date": "2026-09-17", "quantity": "10", "price": "700.00"}


@pytest.fixture
def app(seeded):
    PriceRepository(seeded).upsert("HDFCBANK", FRIDAY, Decimal("731.00"), "nse-udiff")
    seeded.commit()
    app = create_app()
    app.dependency_overrides[get_today] = lambda: SUNDAY
    return app


@pytest.fixture
def client(app):
    return TestClient(app)


def series(client):
    return {p["valuation_date"]: p for p in
            client.get("/valuations", params={"from": "2026-09-17", "to": "2026-09-20"}).json()}


def test_a_new_transaction_is_in_the_series_at_once(client):
    assert client.post("/transactions", json=BUY).status_code == 201

    points = series(client)
    assert sorted(points) == ["2026-09-17", "2026-09-18", "2026-09-19", "2026-09-20"]
    assert points["2026-09-17"]["unpriced"] == 1          # no price on or before Thursday
    assert points["2026-09-18"]["market_value"] == "7310.00"
    assert points["2026-09-20"]["market_value"] == "7310.00"


def test_a_reversal_removes_the_transaction_from_the_series(client):
    txn = client.post("/transactions", json=BUY).json()

    r = client.post(f"/transactions/{txn['id']}/reverse", json={"reason": "typo"})

    assert r.status_code == 201
    assert series(client) == {}


def test_a_future_dated_transaction_is_accepted(client):
    r = client.post("/transactions", json={**BUY, "trade_date": "2026-12-01"})

    assert r.status_code == 201


def test_a_future_dated_oversell_is_a_422_and_books_nothing(client):
    assert client.post("/transactions", json=BUY).status_code == 201

    r = client.post("/transactions", json={
        **BUY, "txn_type": "SELL", "trade_date": "2026-12-01", "quantity": "15"})

    assert r.status_code == 422
    assert isinstance(r.json()["detail"], str) and r.json()["detail"]
    assert len(client.get("/transactions").json()) == 1
    # The ledger is still readable and writable.
    assert client.get("/lots").status_code == 200
    assert client.get("/portfolio/summary").status_code == 200
    assert client.post("/transactions", json={**BUY, "quantity": "1"}).status_code == 201


def test_a_failed_rebuild_rolls_back_the_transaction(app, monkeypatch):
    def boom(self, start, today):
        raise RuntimeError("rebuild failed")

    monkeypatch.setattr(ValuationService, "refresh_from", boom)
    client = TestClient(app, raise_server_exceptions=False)

    assert client.post("/transactions", json=BUY).status_code == 500
    assert client.get("/transactions").json() == []


def test_an_oversell_is_a_422_and_books_nothing(client):
    r = client.post("/transactions", json={**BUY, "txn_type": "SELL", "quantity": "5"})

    assert r.status_code == 422
    assert isinstance(r.json()["detail"], str) and r.json()["detail"]
    assert client.get("/transactions").json() == []


def test_reversing_a_buy_a_later_sell_depends_on_is_a_422_and_books_no_mirror(client):
    buy = client.post("/transactions", json=BUY).json()
    sell = client.post("/transactions", json={**BUY, "txn_type": "SELL", "trade_date": "2026-09-18"})
    assert sell.status_code == 201

    r = client.post(f"/transactions/{buy['id']}/reverse", json={"reason": "typo"})

    assert r.status_code == 422
    assert isinstance(r.json()["detail"], str) and r.json()["detail"]
    assert len(client.get("/transactions").json()) == 2


class StubPriceService:
    """Stores one price the way the real service would, and reports it."""

    def __init__(self, session, report):
        self.session, self.report = session, report

    def fetch_latest(self):
        if self.report.earliest_price_date is not None:
            PriceRepository(self.session).upsert(
                "HDFCBANK", self.report.earliest_price_date, Decimal("713.00"), "nse-udiff")
            self.session.commit()
        return self.report


def stub(app, report):
    def override(session=Depends(get_session)):
        return StubPriceService(session, report)
    app.dependency_overrides[get_price_service] = override


def test_fetch_returns_the_report_and_rebuilds_from_the_earliest_price(app, client):
    client.post("/transactions", json=BUY)
    stub(app, FetchReport(prices_written=1, days_ok=1, earliest_price_date=THURSDAY))

    r = client.post("/prices/fetch")

    assert r.status_code == 200
    body = r.json()
    assert body["prices_written"] == 1
    assert body["earliest_price_date"] == "2026-09-17"
    assert body["failures"] == []
    assert series(client)["2026-09-17"]["market_value"] == "7130.00"   # now priced


def test_fetch_failures_are_reported_with_200(app, client):
    stub(app, FetchReport(days_failed=1, failures=["nse 2026-09-18: HTTP 503"]))

    r = client.post("/prices/fetch")

    assert r.status_code == 200
    assert r.json()["failures"] == ["nse 2026-09-18: HTTP 503"]
    assert r.json()["earliest_price_date"] is None
