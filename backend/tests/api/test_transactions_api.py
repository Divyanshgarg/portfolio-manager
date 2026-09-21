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
