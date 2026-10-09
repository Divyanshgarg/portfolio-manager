from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from ledger.api.app import create_app
from ledger.domain.enums import TxnType
from ledger.services.ledger_service import LedgerService


@pytest.fixture
def client(seeded):
    """The demo's real HDFC Bank trades, fees included."""
    svc = LedgerService(seeded)
    for day, txn_type, qty, px, fees in (
        (date(2021, 3, 12), TxnType.BUY, "240", "1551.95", "24.50"),
        (date(2023, 8, 8), TxnType.BUY, "180", "1649.90", "18.00"),
        (date(2025, 8, 1), TxnType.SELL, "300", "2012.20", "30.00"),
    ):
        svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=txn_type,
                 trade_date=day, quantity=Decimal(qty), price=Decimal(px), fees=Decimal(fees))
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BONUS,
             trade_date=date(2025, 8, 26), quantity=Decimal("0"), price=Decimal("0"),
             ratio_from=1, ratio_to=1)
    seeded.commit()
    return TestClient(create_app())


def test_open_lots_are_the_unsold_remainder_and_the_bonus_lot(client):
    r = client.get("/lots", params={"instrument_id": "HDFCBANK"})

    assert r.status_code == 200
    lots = r.json()
    # The 2021 lot was sold in full, so it is not open.
    assert [(lot["acquired_on"], lot["remaining_quantity"], lot["remaining_cost"],
             lot["cost_per_unit"], lot["is_bonus"]) for lot in lots] == [
        ("2023-08-08", "120.0000", "198000.00", "1650.0000", False),
        ("2025-08-26", "120.0000", "0.00", "0.0000", True),
    ]
    assert {lot["account_id"] for lot in lots} == {"ACC1"}


def test_lots_filter_by_account(client):
    assert client.get("/lots", params={"account_id": "NOPE"}).json() == []
    assert len(client.get("/lots", params={"account_id": "ACC1"}).json()) == 2


def test_lots_without_filters_cover_every_instrument(client):
    assert len(client.get("/lots").json()) == 2


def test_an_unknown_instrument_has_no_lots(client):
    assert client.get("/lots", params={"instrument_id": "NOPE"}).json() == []


def test_a_future_dated_buy_is_in_neither_lots_nor_holdings_until_its_date(client, seeded):
    LedgerService(seeded).book(
        account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
        trade_date=date(2999, 1, 1), quantity=Decimal("5"), price=Decimal("100"))
    seeded.commit()

    lots = client.get("/lots").json()
    assert "2999-01-01" not in [lot["acquired_on"] for lot in lots]
    assert len(lots) == 2
    holding = client.get("/holdings").json()
    assert [h["quantity"] for h in holding] == ["240.0000"]

    dated = client.get("/lots", params={"as_of": "2999-01-01"}).json()
    assert "2999-01-01" in [lot["acquired_on"] for lot in dated]
