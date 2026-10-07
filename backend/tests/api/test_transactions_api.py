import pytest
from fastapi.testclient import TestClient

from ledger.api.app import create_app


@pytest.fixture
def client(seeded):
    return TestClient(create_app())


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_create_and_list_a_transaction(client):
    r = client.post("/transactions", json={
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": "240", "price": "1102.40",
    })
    assert r.status_code == 201, r.text
    assert r.json()["gross_amount"] == "264576.00"

    listing = client.get("/transactions")
    assert listing.status_code == 200
    assert len(listing.json()) == 1


def test_money_crosses_the_wire_as_a_json_string_not_a_number(client):
    """Assert the raw wire text, not the parsed body.

    json.loads gives a str either way once the value is already quoted, so a
    parsed-value check cannot distinguish a quoted string from a bare number
    -- and a bare number is what every client would read back as a float,
    reintroducing exactly the imprecision the schema exists to prevent. This
    pins the contract regardless of which mechanism produces it.
    """
    import re

    client.post("/transactions", json={
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": "240", "price": "1102.40",
    })
    raw = client.get("/transactions").text

    for field, value in (
        ("quantity", "240.0000"),
        ("price", "1102.4000"),
        ("gross_amount", "264576.00"),
        ("net_amount", "264576.00"),
    ):
        quoted = rf'"{field}"\s*:\s*"{re.escape(value)}"'
        bare = rf'"{field}"\s*:\s*-?[0-9]'
        assert re.search(quoted, raw), f"{field} not a quoted string in: {raw[:200]}"
        assert not re.search(bare, raw), f"{field} emitted as a bare number"


def test_a_transaction_cannot_be_deleted(client):
    r = client.post("/transactions", json={
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": "240", "price": "1102.40",
    })
    txn_id = r.json()["id"]
    gone = client.delete(f"/transactions/{txn_id}")
    assert gone.status_code == 405
    assert "append-only" in gone.json()["detail"]


def test_reverse_endpoint_creates_a_mirror_row(client):
    r = client.post("/transactions", json={
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": "240", "price": "1102.40",
    })
    txn_id = r.json()["id"]

    rev = client.post(f"/transactions/{txn_id}/reverse", json={"reason": "wrong qty"})
    assert rev.status_code == 201, rev.text
    assert rev.json()["reverses_txn_id"] == txn_id
    assert len(client.get("/transactions").json()) == 2


def test_a_duplicate_external_ref_is_rejected_with_409(client):
    body = {
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": "10", "price": "100",
        "external_ref": "zer:abc123",
    }
    assert client.post("/transactions", json=body).status_code == 201
    second = client.post("/transactions", json=body)
    assert second.status_code == 409
    assert "zer:abc123" in second.json()["detail"]


def test_reversing_an_unknown_transaction_returns_404(client):
    r = client.post("/transactions/no-such-id/reverse", json={"reason": "x"})
    assert r.status_code == 404


def test_reversing_the_same_transaction_twice_returns_409(client):
    created = client.post("/transactions", json={
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": "10", "price": "100",
    })
    txn_id = created.json()["id"]

    first = client.post(f"/transactions/{txn_id}/reverse", json={"reason": "wrong qty"})
    assert first.status_code == 201

    second = client.post(f"/transactions/{txn_id}/reverse", json={"reason": "again"})
    assert second.status_code == 409


def test_a_dividend_can_be_booked_with_its_actual_amount(client):
    """Without `amount` the API cannot express a cash event's real value.

    A dividend has no quantity and no price, so gross would otherwise be
    derived as zero and the figure would have to be faked through
    quantity x price.
    """
    r = client.post("/transactions", json={
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "DIVIDEND",
        "trade_date": "2026-06-01", "quantity": "0", "price": "0",
        "amount": "5000", "taxes": "500",
    })
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["gross_amount"] == "5000.00"
    assert body["net_amount"] == "4500.00"


def test_money_sent_as_a_bare_json_number_is_rejected(client):
    """Responses send money quoted; requests must too.

    An unquoted JSON number is parsed as a float. A value a human typed
    survives, but a client that computes `qty * price` first can send
    19.999999999999996 and have it stored as an exact Decimal.
    """
    r = client.post("/transactions", json={
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": 240.5, "price": "1102.40",
    })
    assert r.status_code == 422
    assert "quoted JSON string" in r.text


def test_an_integer_amount_is_still_accepted(client):
    """Integers carry no fractional imprecision, so they are not rejected."""
    r = client.post("/transactions", json={
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": 240, "price": "1102.40",
    })
    assert r.status_code == 201, r.text
    assert r.json()["quantity"] == "240.0000"


def test_an_unknown_account_is_a_client_error_not_a_server_error(client):
    r = client.post("/transactions", json={
        "account_id": "NOPE", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": "10", "price": "100",
    })
    assert r.status_code == 400
    assert "NOPE" in r.json()["detail"]


def test_an_unknown_instrument_is_a_client_error_not_a_server_error(client):
    r = client.post("/transactions", json={
        "account_id": "ACC1", "instrument_id": "NOPE", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": "10", "price": "100",
    })
    assert r.status_code == 400
    assert "NOPE" in r.json()["detail"]


def test_reversing_a_reversing_entry_is_a_conflict_not_a_server_error(client):
    created = client.post("/transactions", json={
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": "10", "price": "100",
    })
    mirror = client.post(
        f"/transactions/{created.json()['id']}/reverse", json={"reason": "wrong qty"}
    )
    assert mirror.status_code == 201

    again = client.post(
        f"/transactions/{mirror.json()['id']}/reverse", json={"reason": "undo"}
    )
    assert again.status_code == 409
    assert "reversing entry" in again.json()["detail"]


def test_list_transactions_filters_by_instrument_id(client):
    """The filter had no test at all, so ignoring it survived mutation."""
    client.post("/instruments", json={
        "id": "INFY", "name": "Infosys", "asset_class": "EQUITY",
        "valuation_method": "MARKET_PRICE", "isin": "INE009A01021",
    })
    for iid, qty in (("HDFCBANK", "10"), ("INFY", "5")):
        client.post("/transactions", json={
            "account_id": "ACC1", "instrument_id": iid, "txn_type": "BUY",
            "trade_date": "2021-03-12", "quantity": qty, "price": "100",
        })

    filtered = client.get("/transactions?instrument_id=INFY").json()
    assert len(filtered) == 1
    assert filtered[0]["instrument_id"] == "INFY"
    assert len(client.get("/transactions").json()) == 2


def test_validation_error_on_bad_payload(client):
    r = client.post("/transactions", json={"account_id": "ACC1"})
    assert r.status_code == 422


def test_list_accounts(client):
    r = client.get("/accounts")
    assert r.status_code == 200
    assert r.json()[0]["id"] == "ACC1"


def test_create_an_account(client):
    r = client.post("/accounts", json={
        "id": "ACC2", "name": "HDFC savings", "institution": "HDFC Bank",
        "account_type": "SAVINGS",
    })
    assert r.status_code == 201, r.text
    assert client.get("/accounts/ACC2").json()["name"] == "HDFC savings"


def test_duplicate_account_id_is_rejected(client):
    body = {"id": "ACC1", "name": "dupe", "institution": "X", "account_type": "DEMAT"}
    assert client.post("/accounts", json=body).status_code == 409


def test_create_an_instrument(client):
    r = client.post("/instruments", json={
        "id": "INFY", "name": "Infosys", "asset_class": "EQUITY",
        "valuation_method": "MARKET_PRICE", "isin": "INE009A01021", "symbol": "INFY",
    })
    assert r.status_code == 201, r.text
    assert client.get("/instruments/INFY").json()["name"] == "Infosys"


def test_duplicate_isin_is_rejected(client):
    r = client.post("/instruments", json={
        "id": "HDFCBANK2", "name": "HDFC Bank dupe", "asset_class": "EQUITY",
        "valuation_method": "MARKET_PRICE", "isin": "INE040A01034",
    })
    assert r.status_code == 409


def test_unknown_instrument_returns_404(client):
    assert client.get("/instruments/NOPE").status_code == 404


from datetime import date as _date  # noqa: E402
from decimal import Decimal as _D  # noqa: E402

from ledger.domain.enums import TxnType as _T  # noqa: E402
from ledger.models import Account as _Account  # noqa: E402
from ledger.services.ledger_service import LedgerService as _Ledger  # noqa: E402


@pytest.fixture
def ledger_rows(seeded):
    seeded.add(_Account(id="ACC2", name="Groww", institution="Groww",
                        account_type="DEMAT", currency="INR"))
    seeded.commit()
    svc = _Ledger(seeded)
    first = svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=_T.BUY,
                     trade_date=_date(2026, 9, 1), quantity=_D("10"), price=_D("700"))
    seeded.commit()
    svc.book(account_id="ACC2", instrument_id="HDFCBANK", txn_type=_T.BUY,
             trade_date=_date(2026, 9, 10), quantity=_D("5"), price=_D("720"))
    seeded.commit()
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=_T.BONUS,
             trade_date=_date(2026, 9, 20), quantity=_D("0"), price=_D("0"),
             ratio_from=1, ratio_to=1)
    seeded.commit()
    return first


def _types_and_dates(r):
    return [(t["txn_type"], t["trade_date"]) for t in r.json()]


def test_transactions_are_listed_newest_first(client, ledger_rows):
    r = client.get("/transactions")

    assert _types_and_dates(r) == [("BONUS", "2026-09-20"), ("BUY", "2026-09-10"),
                                   ("BUY", "2026-09-01")]


def test_transactions_filter_by_account_type_and_dates(client, ledger_rows):
    assert len(client.get("/transactions", params={"account_id": "ACC2"}).json()) == 1
    assert _types_and_dates(client.get("/transactions", params={"txn_type": "BONUS"})) == [
        ("BONUS", "2026-09-20")]
    r = client.get("/transactions", params={"from": "2026-09-05", "to": "2026-09-15"})
    assert _types_and_dates(r) == [("BUY", "2026-09-10")]


def test_date_filter_ends_are_inclusive_and_from_may_equal_to(client, ledger_rows):
    one = client.get("/transactions", params={"from": "2026-09-10", "to": "2026-09-10"})
    assert one.status_code == 200
    assert _types_and_dates(one) == [("BUY", "2026-09-10")]

    both = client.get("/transactions", params={"from": "2026-09-01", "to": "2026-09-20"})
    assert _types_and_dates(both) == [("BONUS", "2026-09-20"), ("BUY", "2026-09-10"),
                                      ("BUY", "2026-09-01")]


def test_a_reversed_range_is_a_422(client, ledger_rows):
    r = client.get("/transactions", params={"from": "2026-09-11", "to": "2026-09-10"})

    assert r.status_code == 422


def test_same_day_transactions_list_the_later_booked_first(client, seeded):
    svc = _Ledger(seeded)
    for qty in ("1", "2", "3", "4", "5", "6"):       # random ids: 6 rows make an id-order pass 1 in 720
        svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=_T.BUY,
                 trade_date=_date(2026, 9, 1), quantity=_D(qty), price=_D("700"))
        seeded.commit()

    quantities = [t["quantity"] for t in client.get("/transactions").json()]

    assert quantities == ["6.0000", "5.0000", "4.0000", "3.0000", "2.0000", "1.0000"]


def test_a_reversed_transaction_names_its_reversal(client, ledger_rows):
    mirror = client.post(f"/transactions/{ledger_rows.id}/reverse", json={"reason": "typo"}).json()

    rows = {t["id"]: t for t in client.get("/transactions").json()}

    assert rows[ledger_rows.id]["reversed_by"] == mirror["id"]
    assert rows[mirror["id"]]["reverses_txn_id"] == ledger_rows.id
    assert rows[mirror["id"]]["reversed_by"] is None


def test_a_bonus_row_carries_its_ratio(client, ledger_rows):
    [bonus] = client.get("/transactions", params={"txn_type": "BONUS"}).json()

    assert (bonus["ratio_from"], bonus["ratio_to"]) == (1, 1)


def test_a_reversed_date_range_is_rejected(client, ledger_rows):
    r = client.get("/transactions", params={"from": "2026-09-20", "to": "2026-09-01"})

    assert r.status_code == 422


def test_an_unknown_type_is_rejected(client, ledger_rows):
    assert client.get("/transactions", params={"txn_type": "GIFT"}).status_code == 422
