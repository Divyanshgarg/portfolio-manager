import re
from datetime import date
from decimal import Decimal

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from ledger.api.app import create_app
from ledger.api.deps import get_price_service, get_session
from ledger.api.routers import positions as positions_router
from ledger.domain.enums import TxnType
from ledger.domain.fifo import InsufficientQuantity
from ledger.models import Instrument
from ledger.repositories.prices import PriceRepository
from ledger.services.ledger_service import LedgerService
from ledger.services.pricing import FetchReport
from ledger.services.valuation import ValuationService

THURSDAY, FRIDAY = date(2026, 9, 17), date(2026, 9, 18)


@pytest.fixture
def market(seeded):
    """HDFCBANK: 100 bought at 700.00. INFY: 10 at 1000.00, priced from Friday only."""
    seeded.add(Instrument(id="INFY", isin="INE009A01021", symbol="INFY", exchange="NSE",
                          name="Infosys", asset_class="EQUITY",
                          valuation_method="MARKET_PRICE", currency="INR"))
    seeded.commit()
    svc = LedgerService(seeded)
    for instrument_id, qty, px in (("HDFCBANK", "100", "700.00"), ("INFY", "10", "1000.00")):
        svc.book(account_id="ACC1", instrument_id=instrument_id, txn_type=TxnType.BUY,
                 trade_date=date(2026, 9, 1), quantity=Decimal(qty), price=Decimal(px))
    prices = PriceRepository(seeded)
    prices.upsert("HDFCBANK", THURSDAY, Decimal("713.00"), "nse-udiff")
    prices.upsert("HDFCBANK", FRIDAY, Decimal("731.00"), "nse-udiff")
    prices.upsert("INFY", FRIDAY, Decimal("1051.40"), "nse-udiff")
    seeded.commit()
    return seeded


@pytest.fixture
def client(market):
    return TestClient(create_app())


def on_the_wire(text, field, token):
    """`field` appears in the raw JSON with exactly this token as its value."""
    return re.search(rf'"{field}":\s*{re.escape(token)}\s*[,}}]', text) is not None


def by_instrument(body):
    return {row["instrument_id"]: row for row in body}


def test_instruments_are_listed_by_name_with_their_price_routing_fields(client):
    r = client.get("/instruments")

    assert r.status_code == 200
    body = r.json()
    assert [i["name"] for i in body] == ["HDFC Bank", "Infosys"]
    assert body[1]["exchange"] == "NSE"
    assert body[1]["amfi_scheme_code"] is None


def test_positions_are_valued_at_market_on_the_requested_date(client):
    r = client.get("/positions", params={"as_of": "2026-09-18"})

    assert r.status_code == 200
    hdfc = by_instrument(r.json())["HDFCBANK"]
    assert hdfc["price_date"] == "2026-09-18"
    assert hdfc["stale"] is False
    for field, token in (
        ("quantity", '"100.0000"'),
        ("cost_basis", '"70000.00"'),
        ("price", '"731.0000"'),
        ("market_value", '"73100.00"'),
        ("unrealized_gain", '"3100.00"'),
    ):
        assert on_the_wire(r.text, field, token), field


def test_an_unpriced_position_is_returned_with_null_not_zero(client):
    """On Thursday INFY has no price yet. A 0 would read as worthless."""
    r = client.get("/positions", params={"as_of": "2026-09-17"})

    infy = by_instrument(r.json())["INFY"]
    assert infy["cost_basis"] == "10000.00"
    assert infy["price"] is None
    assert infy["market_value"] is None
    assert infy["unrealized_gain"] is None
    assert '"market_value":null' in r.text.replace(" ", "")


def test_positions_default_to_today_in_india(client, monkeypatch):
    monkeypatch.setattr(positions_router, "today_in_india", lambda: date(2026, 9, 25))

    hdfc = by_instrument(client.get("/positions").json())["HDFCBANK"]

    assert hdfc["price_date"] == "2026-09-18"
    assert hdfc["stale"] is True        # 7 days old on the 25th


def test_the_valuation_series_sums_every_position_per_day(client, market):
    ValuationService(market).rebuild_daily(start=THURSDAY, end=FRIDAY)
    market.commit()

    r = client.get("/valuations", params={"from": "2026-09-17", "to": "2026-09-18"})

    assert r.status_code == 200
    thursday, friday = r.json()
    assert thursday == {
        "valuation_date": "2026-09-17", "market_value": "71300.00", "cost_basis": "80000.00",
        "unrealized_gain": "1300.00", "positions": 2, "unpriced": 1,
        "stale": 0, "adjusted": 0,
    }
    assert friday == {
        "valuation_date": "2026-09-18", "market_value": "83614.00", "cost_basis": "80000.00",
        "unrealized_gain": "3614.00", "positions": 2, "unpriced": 0,
        "stale": 0, "adjusted": 0,
    }
    assert on_the_wire(r.text, "market_value", '"83614.00"')


def test_price_history_is_returned_for_the_range(client):
    r = client.get("/prices/HDFCBANK", params={"from": "2026-09-18", "to": "2026-09-30"})

    assert r.status_code == 200
    assert r.json() == [{"price_date": "2026-09-18", "close": "731.0000", "source": "nse-udiff"}]
    assert on_the_wire(r.text, "close", '"731.0000"')


def test_price_history_for_an_unknown_instrument_is_404(client):
    assert client.get("/prices/NOPE").status_code == 404


@pytest.mark.parametrize("path", ["/valuations", "/prices/HDFCBANK"])
def test_a_range_that_ends_before_it_starts_is_rejected(client, path):
    r = client.get(path, params={"from": "2026-09-18", "to": "2026-09-17"})

    assert r.status_code == 422


def test_valuations_default_window_reaches_back_a_year(client, market, monkeypatch):
    """358 days after Thursday: inside the 365-day default, outside a 30-day one."""
    ValuationService(market).rebuild_daily(start=THURSDAY, end=FRIDAY)
    market.commit()
    monkeypatch.setattr("ledger.api.deps.today_in_india", lambda: date(2027, 9, 10))

    r = client.get("/valuations")

    assert r.status_code == 200
    assert [row["valuation_date"] for row in r.json()] == ["2026-09-17", "2026-09-18"]


def test_valuations_default_window_ends_today_in_india(client, market, monkeypatch):
    ValuationService(market).rebuild_daily(start=THURSDAY, end=FRIDAY)
    market.commit()
    monkeypatch.setattr("ledger.api.deps.today_in_india", lambda: THURSDAY)

    r = client.get("/valuations")

    assert r.status_code == 200
    assert [row["valuation_date"] for row in r.json()] == ["2026-09-17"]


@pytest.mark.parametrize("path", ["/valuations", "/prices/HDFCBANK"])
def test_a_single_day_window_is_accepted(client, market, path):
    ValuationService(market).rebuild_daily(start=THURSDAY, end=THURSDAY)
    market.commit()

    r = client.get(path, params={"from": "2026-09-17", "to": "2026-09-17"})

    assert r.status_code == 200
    assert len(r.json()) == 1


def test_a_day_with_every_position_unpriced_totals_zero_not_an_error(client, market):
    """2026-09-10: after both purchases (2026-09-01), before any price (from 2026-09-17)."""
    day = date(2026, 9, 10)
    ValuationService(market).rebuild_daily(start=day, end=day)
    market.commit()

    r = client.get("/valuations", params={"from": "2026-09-10", "to": "2026-09-10"})

    assert r.status_code == 200
    assert r.json() == [{
        "valuation_date": "2026-09-10", "market_value": "0.00", "cost_basis": "80000.00",
        "unrealized_gain": "0.00", "positions": 2, "unpriced": 2,
        "stale": 0, "adjusted": 0,
    }]
    assert on_the_wire(r.text, "market_value", '"0.00"')


def test_positions_carry_the_price_adjusted_flag(client):
    r = client.get("/positions", params={"as_of": "2026-09-18"})

    assert by_instrument(r.json())["HDFCBANK"]["price_adjusted"] is False


def test_valuation_points_carry_stale_and_adjusted_counts(market, client):
    ValuationService(market).rebuild_daily(start=FRIDAY, end=date(2026, 9, 28))
    market.commit()

    r = client.get("/valuations", params={"from": "2026-09-18", "to": "2026-09-28"})

    points = {p["valuation_date"]: p for p in r.json()}
    assert (points["2026-09-18"]["stale"], points["2026-09-18"]["adjusted"]) == (0, 0)
    # Both holdings last priced on the 18th: more than five days old by the 24th.
    assert points["2026-09-24"]["stale"] == 2
    assert points["2026-09-24"]["adjusted"] == 0


class StubPriceService:
    """Stores one price the way the real service would, with no network."""

    def __init__(self, session):
        self.session = session

    def fetch_latest(self):
        PriceRepository(self.session).upsert("INFY", THURSDAY, Decimal("1040.00"), "nse-udiff")
        self.session.commit()
        return FetchReport(prices_written=1, days_ok=1, earliest_price_date=THURSDAY)


@pytest.fixture
def seeded_prices(client):
    def override(session=Depends(get_session)):
        return StubPriceService(session)
    client.app.dependency_overrides[get_price_service] = override


def test_an_oversell_found_while_refreshing_is_reported(client, monkeypatch, seeded_prices):
    def boom(self, start, today):
        raise InsufficientQuantity("SELL of 10 INFY on 2026-12-01 exceeds the 5 held")
    monkeypatch.setattr(ValuationService, "refresh_from", boom)

    r = client.post("/prices/fetch")

    assert r.status_code == 200
    body = r.json()
    assert body["prices_written"] > 0
    assert "valuations: SELL of 10 INFY on 2026-12-01 exceeds the 5 held" in body["failures"]
