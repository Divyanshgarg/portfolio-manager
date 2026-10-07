from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from ledger.api.app import create_app
from ledger.api.deps import get_today
from ledger.domain.enums import TxnType
from ledger.models import DailyPrice, Instrument
from ledger.repositories.prices import PriceRepository
from ledger.services.ledger_service import LedgerService

THURSDAY, FRIDAY = date(2026, 9, 17), date(2026, 9, 18)


def make(id, name, asset_class):
    return Instrument(id=id, name=name, asset_class=asset_class,
                      valuation_method="MARKET_PRICE", currency="INR")


@pytest.fixture
def book(seeded):
    """Beside the seeded HDFCBANK: INFY (equity) and GOLDBEES (gold).

    HDFCBANK 100 @ 700.00, INFY 10 @ 1000.00, GOLDBEES 100 @ 50.00, all on 1 Sep.
    Thursday: only HDFCBANK is priced (713.00). Friday: HDFCBANK 731.00,
    INFY 1051.40, GOLDBEES 52.00.
    """
    seeded.add_all([make("INFY", "Infosys", "EQUITY"), make("GOLDBEES", "Gold BeES", "GOLD")])
    seeded.commit()
    svc = LedgerService(seeded)
    for instrument_id, qty, px in (("HDFCBANK", "100", "700.00"), ("INFY", "10", "1000.00"),
                                   ("GOLDBEES", "100", "50.00")):
        svc.book(account_id="ACC1", instrument_id=instrument_id, txn_type=TxnType.BUY,
                 trade_date=date(2026, 9, 1), quantity=Decimal(qty), price=Decimal(px))
    prices = PriceRepository(seeded)
    prices.upsert("HDFCBANK", THURSDAY, Decimal("713.00"), "nse-udiff")
    for instrument_id, close in (("HDFCBANK", "731.00"), ("INFY", "1051.40"), ("GOLDBEES", "52.00")):
        prices.upsert(instrument_id, FRIDAY, Decimal(close), "nse-udiff")
    seeded.commit()
    return seeded


@pytest.fixture
def client(book):
    app = create_app()
    app.dependency_overrides[get_today] = lambda: FRIDAY
    return TestClient(app)


def test_summary_totals_and_percentages_are_computed_on_the_server(client):
    r = client.get("/portfolio/summary", params={"as_of": "2026-09-18"})

    assert r.status_code == 200
    assert r.json() == {
        "as_of": "2026-09-18",
        "market_value": "88814.00",
        "cost_basis": "85000.00",
        "unrealized_gain": "3814.00",
        "unrealized_gain_pct": "4.49",
        "latest_price_date": "2026-09-18",
        "positions": 3,
        "unpriced": 0,
        "stale": 0,
        "adjusted": 0,
        "by_asset_class": [
            {"asset_class": "EQUITY", "market_value": "83614.00", "weight_pct": "94.15"},
            {"asset_class": "GOLD", "market_value": "5200.00", "weight_pct": "5.85"},
        ],
    }


def test_summary_gain_pct_uses_the_cost_of_priced_positions_only(client):
    """Thursday: only HDFCBANK is priced. 1300 / 70000, not 1300 / 85000."""
    body = client.get("/portfolio/summary", params={"as_of": "2026-09-17"}).json()

    assert body["unrealized_gain"] == "1300.00"
    assert body["unrealized_gain_pct"] == "1.86"
    assert body["cost_basis"] == "85000.00"
    assert body["unpriced"] == 2
    assert body["latest_price_date"] == "2026-09-17"
    assert body["by_asset_class"] == [
        {"asset_class": "EQUITY", "market_value": "71300.00", "weight_pct": "100.00"},
    ]


def test_summary_defaults_to_today(client):
    assert client.get("/portfolio/summary").json()["as_of"] == "2026-09-18"


def test_summary_with_nothing_priced_has_null_pct_and_date(client):
    body = client.get("/portfolio/summary", params={"as_of": "2026-09-02"}).json()

    assert body["unrealized_gain_pct"] is None
    assert body["latest_price_date"] is None
    assert body["market_value"] == "0.00"
    assert body["by_asset_class"] == []


def test_holdings_are_enriched_and_sorted_by_class_then_value(client):
    r = client.get("/holdings", params={"as_of": "2026-09-18"})

    assert r.status_code == 200
    rows = r.json()
    assert [h["instrument_id"] for h in rows] == ["HDFCBANK", "INFY", "GOLDBEES"]
    hdfc = rows[0]
    assert hdfc["instrument_name"] == "HDFC Bank"
    assert hdfc["account_name"] == "Zerodha"
    assert hdfc["asset_class"] == "EQUITY"
    assert hdfc["market_value"] == "73100.00"
    assert hdfc["unrealized_gain_pct"] == "4.43"
    assert hdfc["weight_pct"] == "82.31"
    assert hdfc["price_adjusted"] is False
    assert (rows[1]["unrealized_gain_pct"], rows[1]["weight_pct"]) == ("5.14", "11.84")
    assert (rows[2]["unrealized_gain_pct"], rows[2]["weight_pct"]) == ("4.00", "5.85")


def test_an_unpriced_holding_sorts_last_in_its_class_with_null_figures(client):
    rows = client.get("/holdings", params={"as_of": "2026-09-17"}).json()

    assert [h["instrument_id"] for h in rows] == ["HDFCBANK", "INFY", "GOLDBEES"]
    infy = rows[1]
    assert infy["market_value"] is None
    assert infy["unrealized_gain_pct"] is None
    assert infy["weight_pct"] is None
    assert rows[0]["weight_pct"] == "100.00"


def test_holdings_default_to_today(client):
    rows = {h["instrument_id"]: h for h in client.get("/holdings").json()}

    assert rows["HDFCBANK"]["price_date"] == "2026-09-18"
    assert rows["HDFCBANK"]["market_value"] == "73100.00"


def test_a_priced_zero_cost_holding_has_a_null_gain_pct_but_a_weight(book, client):
    """BUY 100, BONUS 1:1, SELL 100: FIFO sells the bought lot, leaving 100 free units."""
    book.add(make("FREEBIE", "Free Units", "EQUITY"))
    book.commit()
    svc = LedgerService(book)
    svc.book(account_id="ACC1", instrument_id="FREEBIE", txn_type=TxnType.BUY,
             trade_date=date(2026, 9, 2), quantity=Decimal("100"), price=Decimal("10.00"))
    svc.book(account_id="ACC1", instrument_id="FREEBIE", txn_type=TxnType.BONUS,
             trade_date=date(2026, 9, 3), quantity=Decimal("0"), price=Decimal("0"),
             ratio_from=1, ratio_to=1)
    svc.book(account_id="ACC1", instrument_id="FREEBIE", txn_type=TxnType.SELL,
             trade_date=date(2026, 9, 4), quantity=Decimal("100"), price=Decimal("12.00"))
    PriceRepository(book).upsert("FREEBIE", FRIDAY, Decimal("11.00"), "nse-udiff")
    book.commit()

    rows = {h["instrument_id"]: h for h in client.get("/holdings", params={"as_of": "2026-09-18"}).json()}

    free = rows["FREEBIE"]
    assert free["quantity"] == "100.0000"
    assert free["cost_basis"] == "0.00"
    assert free["market_value"] == "1100.00"
    assert free["unrealized_gain_pct"] is None
    assert free["weight_pct"] is not None


def test_latest_price_date_is_the_newest_even_when_every_row_is_stale(book, client):
    """HDFCBANK is priced only on Thursday, the others on Friday; 30 Sep is past every window."""
    book.execute(delete(DailyPrice).where(
        DailyPrice.instrument_id == "HDFCBANK", DailyPrice.price_date == FRIDAY))
    book.commit()

    body = client.get("/portfolio/summary", params={"as_of": "2026-09-30"}).json()

    assert body["stale"] == 3
    assert body["latest_price_date"] == "2026-09-18"
