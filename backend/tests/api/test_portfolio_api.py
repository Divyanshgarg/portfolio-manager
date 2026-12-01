from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from ledger.api.app import create_app
from ledger.api.deps import get_today
from ledger.domain.enums import TxnType
from ledger.models import Account, DailyPrice, Instrument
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
        # Only HDFCBANK has two closes: 100 x (731 - 713) on 71300.
        "day_change": "1800.00",
        "day_change_pct": "2.52",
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


def _holdings(client):
    return {h["instrument_id"]: h for h in client.get("/holdings", params={"as_of": "2026-09-18"}).json()}


def _new_stock(book, instrument_id, closes, buys, *, split=None):
    """A fresh instrument with `buys` [(date, qty, price)], Thursday/Friday `closes`, and
    an optional (date, ratio_from, ratio_to) split."""
    book.add(make(instrument_id, instrument_id, "EQUITY"))
    book.commit()
    svc = LedgerService(book)
    for on, qty, px in buys:
        svc.book(account_id="ACC1", instrument_id=instrument_id, txn_type=TxnType.BUY,
                 trade_date=on, quantity=Decimal(qty), price=Decimal(px))
    if split:
        on, a, b = split
        svc.book(account_id="ACC1", instrument_id=instrument_id, txn_type=TxnType.SPLIT,
                 trade_date=on, quantity=Decimal("0"), price=Decimal("0"), ratio_from=a, ratio_to=b)
    prices = PriceRepository(book)
    for on, close in zip((THURSDAY, FRIDAY), closes):
        if close is not None:
            prices.upsert(instrument_id, on, Decimal(close), "nse-udiff")
    book.commit()


def test_holdings_carry_day_change(book, client):
    _new_stock(book, "ALPHA", ("700", "714"), [(THURSDAY, "10", "700")])

    alpha = _holdings(client)["ALPHA"]

    assert alpha["prev_close"] == "700.0000"
    assert alpha["day_change"] == "140.00"
    assert alpha["day_change_pct"] == "2.00"


def test_buy_on_latest_close_date_uses_cost(book, client):
    _new_stock(book, "ALPHA", ("700", "714"), [(FRIDAY, "10", "710")])

    assert _holdings(client)["ALPHA"]["day_change"] == "40.00"


def _holding_in(client, instrument_id, account_id):
    return next(h for h in client.get("/holdings", params={"as_of": "2026-09-18"}).json()
                if h["instrument_id"] == instrument_id and h["account_id"] == account_id)


def test_a_transfer_in_on_the_latest_close_date_counts_as_held_at_the_previous_close(book, client):
    _new_stock(book, "ALPHA", ("700", "714"), [(date(2026, 9, 1), "10", "700")])
    book.add(Account(id="ACC2", name="Groww", institution="Groww", account_type="DEMAT"))
    book.commit()
    svc = LedgerService(book)
    for acct, kind in (("ACC1", TxnType.TRANSFER_OUT), ("ACC2", TxnType.TRANSFER_IN)):
        svc.book(account_id=acct, instrument_id="ALPHA", txn_type=kind, trade_date=FRIDAY,
                 quantity=Decimal("10"), price=Decimal("690"))
    book.commit()

    assert _holding_in(client, "ALPHA", "ACC2")["day_change"] == "140.00"


def test_a_holdings_import_on_the_latest_close_date_counts_as_held_at_the_previous_close(book, client):
    _new_stock(book, "ALPHA", ("700", "714"), [])
    LedgerService(book).book(account_id="ACC1", instrument_id="ALPHA", txn_type=TxnType.BUY,
                             trade_date=FRIDAY, quantity=Decimal("10"), price=Decimal("710"),
                             import_batch_id="B1")
    book.commit()

    assert _holdings(client)["ALPHA"]["day_change"] == "140.00"


def test_a_merger_in_within_the_window_has_no_day_change(book, client):
    _new_stock(book, "ALPHA", ("700", "714"), [(date(2026, 9, 1), "10", "700")])
    LedgerService(book).book(account_id="ACC1", instrument_id="ALPHA", txn_type=TxnType.MERGER_IN,
                             trade_date=FRIDAY, quantity=Decimal("5"), price=Decimal("700"))
    book.commit()

    assert _holdings(client)["ALPHA"]["day_change"] is None


def test_single_close_has_null_day_change(book, client):
    _new_stock(book, "ALPHA", (None, "714"), [(THURSDAY, "10", "700")])

    alpha = _holdings(client)["ALPHA"]

    assert alpha["prev_close"] is None
    assert alpha["day_change"] is None
    assert alpha["day_change_pct"] is None


def test_holdings_carry_avg_cost(book, client):
    _new_stock(book, "ALPHA", ("700", "714"), [(date(2026, 9, 2), "10", "700"), (date(2026, 9, 3), "10", "720")])

    assert _holdings(client)["ALPHA"]["avg_cost"] == "710.0000"


def test_summary_sums_day_change(book, client):
    """HDFCBANK 100 x (731 - 713) = 1800 on 71300; GOLDBEES 100 x (52 - 51) = 100 on 5100.
    INFY has a single close, so it is left out of both the sum and the base."""
    PriceRepository(book).upsert("GOLDBEES", THURSDAY, Decimal("51.00"), "nse-udiff")
    book.commit()

    body = client.get("/portfolio/summary", params={"as_of": "2026-09-18"}).json()

    assert body["day_change"] == "1900.00"
    assert body["day_change_pct"] == "2.49"


def test_summary_day_change_is_null_when_nothing_has_one(client):
    body = client.get("/portfolio/summary", params={"as_of": "2026-09-02"}).json()

    assert body["day_change"] is None
    assert body["day_change_pct"] is None


def test_split_on_latest_day_has_no_false_loss(book, client):
    _new_stock(book, "ALPHA", ("200", "101"), [(date(2026, 9, 1), "10", "200")], split=(FRIDAY, 1, 2))

    alpha = _holdings(client)["ALPHA"]

    assert alpha["quantity"] == "20.0000"
    assert alpha["prev_close"] == "100.0000"
    assert alpha["day_change"] == "20.00"


def test_split_day_buy_keeps_its_own_cost(book, client):
    """The replay rescales a same-day buy with the split: 5 @ 204 becomes 10 @ 102.
    The 20 older units gain 20 x (101 - 100); the 10 new ones lose 10 x (101 - 102)."""
    _new_stock(book, "ALPHA", ("200", "101"),
               [(date(2026, 9, 1), "10", "200"), (FRIDAY, "5", "204")], split=(FRIDAY, 1, 2))

    alpha = _holdings(client)["ALPHA"]

    assert alpha["quantity"] == "30.0000"
    assert alpha["day_change"] == "10.00"


def test_bonus_units_count_as_held_at_the_adjusted_previous_close(book, client):
    """10 held, 1:1 bonus on Friday: 20 units, previous close 200 -> 100, 20 x (101 - 100)."""
    _new_stock(book, "ALPHA", ("200", "101"), [(date(2026, 9, 1), "10", "200")])
    LedgerService(book).book(account_id="ACC1", instrument_id="ALPHA", txn_type=TxnType.BONUS,
                             trade_date=FRIDAY, quantity=Decimal("0"), price=Decimal("0"),
                             ratio_from=1, ratio_to=1)
    book.commit()

    alpha = _holdings(client)["ALPHA"]

    assert alpha["quantity"] == "20.0000"
    assert alpha["day_change"] == "20.00"


def test_a_price_carried_across_a_split_has_no_day_change(book, client):
    """Saturday: the Friday close is carried across a Saturday split, so price and quantity differ in basis."""
    _new_stock(book, "ALPHA", ("200", "202"), [(date(2026, 9, 1), "10", "200")],
               split=(date(2026, 9, 19), 1, 2))

    alpha = {h["instrument_id"]: h for h in
             client.get("/holdings", params={"as_of": "2026-09-19"}).json()}["ALPHA"]

    assert alpha["price_adjusted"] is True
    assert alpha["day_change"] is None
    assert alpha["day_change_pct"] is None


def test_units_bought_after_the_price_date_contribute_no_change(book, client):
    """Saturday as_of, Friday close: 10 held gain 10 x (110 - 100); 5 bought Saturday add nothing."""
    _new_stock(book, "ALPHA", ("100", "110"), [(date(2026, 9, 1), "10", "100"),
                                               (date(2026, 9, 19), "5", "120")])

    alpha = {h["instrument_id"]: h for h in
             client.get("/holdings", params={"as_of": "2026-09-19"}).json()}["ALPHA"]

    assert alpha["quantity"] == "15.0000"
    assert alpha["day_change"] == "100.00"


def _accounts(client, as_of="2026-09-18"):
    return client.get("/portfolio/accounts", params={"as_of": as_of}).json()


def test_accounts_summary_lists_every_account(book, client):
    book.add_all([
        Account(id="ACC2", name="Old broker", institution="Old", account_type="DEMAT", is_active=False),
        Account(id="ACC3", name="Bank", institution="HDFC", account_type="BANK"),
        Account(id="ACC4", name="Archive", institution="HDFC", account_type="BANK"),
    ])
    book.commit()
    LedgerService(book).book(account_id="ACC2", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
                             trade_date=date(2026, 9, 1), quantity=Decimal("1000"), price=Decimal("700.00"))
    book.commit()

    rows = _accounts(client)

    # Active first (value, then name), inactive last.
    assert [r["account_id"] for r in rows] == ["ACC1", "ACC4", "ACC3", "ACC2"]
    empty = rows[1]
    assert empty == {
        "account_id": "ACC4", "name": "Archive", "institution": "HDFC", "account_type": "BANK",
        "is_active": True, "holdings": 0, "unpriced": 0, "market_value": "0.00", "cost_basis": "0.00",
        "unrealized_gain": "0.00", "unrealized_gain_pct": None,
        "day_change": None, "day_change_pct": None,
    }
    # Inactive sorts last although it is worth more than every other account.
    assert rows[3]["is_active"] is False
    assert Decimal(rows[3]["market_value"]) > Decimal(rows[0]["market_value"])


def test_accounts_summary_totals_match_holdings(book, client):
    """INFY has a single close, so it adds to value but not to the day change."""
    [acc1] = _accounts(client)

    assert acc1 == {
        "account_id": "ACC1", "name": "Zerodha", "institution": "Zerodha", "account_type": "DEMAT",
        "is_active": True, "holdings": 3, "unpriced": 0, "market_value": "88814.00", "cost_basis": "85000.00",
        "unrealized_gain": "3814.00", "unrealized_gain_pct": "4.49",
        "day_change": "1800.00", "day_change_pct": "2.52",
    }
    summary = client.get("/portfolio/summary", params={"as_of": "2026-09-18"}).json()
    assert acc1["market_value"] == summary["market_value"]
    assert acc1["day_change"] == summary["day_change"]
    assert acc1["day_change_pct"] == summary["day_change_pct"]


def test_accounts_summary_splits_holdings_between_accounts(book, client):
    book.add(Account(id="ACC2", name="Groww", institution="Groww", account_type="DEMAT"))
    book.commit()
    LedgerService(book).book(account_id="ACC2", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
                             trade_date=date(2026, 9, 1), quantity=Decimal("10"), price=Decimal("700.00"))
    book.commit()

    by_id = {r["account_id"]: r for r in _accounts(client)}

    assert by_id["ACC2"]["market_value"] == "7310.00"
    assert by_id["ACC2"]["day_change"] == "180.00"
    assert by_id["ACC2"]["day_change_pct"] == "2.52"
    assert by_id["ACC1"]["holdings"] == 3
    assert by_id["ACC1"]["market_value"] == "88814.00"


def test_accounts_summary_day_change_is_null_without_a_previous_close(client):
    [acc1] = _accounts(client, "2026-09-02")

    assert acc1["day_change"] is None
    assert acc1["day_change_pct"] is None


def test_accounts_summary_defaults_to_today(client):
    assert client.get("/portfolio/accounts").json() == _accounts(client)


def test_accounts_summary_counts_unpriced_holdings(book, client):
    book.add_all([Account(id="ACC2", name="Groww", institution="Groww", account_type="DEMAT"),
                  make("NOPRICE", "No price", "EQUITY")])
    book.commit()
    LedgerService(book).book(account_id="ACC2", instrument_id="NOPRICE", txn_type=TxnType.BUY,
                             trade_date=date(2026, 9, 1), quantity=Decimal("5"), price=Decimal("10"))
    book.commit()

    by_id = {r["account_id"]: r for r in _accounts(client)}

    assert (by_id["ACC2"]["holdings"], by_id["ACC2"]["unpriced"]) == (1, 1)
    assert by_id["ACC1"]["unpriced"] == 0
