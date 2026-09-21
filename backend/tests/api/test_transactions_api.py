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


def test_amounts_serialize_as_strings_not_floats(client):
    client.post("/transactions", json={
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": "240", "price": "1102.40",
    })
    body = client.get("/transactions").json()[0]
    for field in ("quantity", "price", "gross_amount", "net_amount"):
        assert isinstance(body[field], str), field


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
