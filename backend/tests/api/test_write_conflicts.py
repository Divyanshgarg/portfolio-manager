import threading

import pytest
from fastapi.testclient import TestClient
from ledger.api.app import create_app
from ledger.db import SessionLocal
from ledger.models import Transaction
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError


def buy(**over):
    body = {
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": "240", "price": "1102.40",
    }
    return {**body, **over}


def pg_error(code: str) -> OperationalError:
    orig = Exception(f"simulated {code}")
    orig.sqlstate = code
    return OperationalError("UPDATE x", {}, orig)


@pytest.fixture
def client(seeded):
    return TestClient(create_app())


@pytest.fixture
def client_with_route_raising():
    def make(exc: Exception):
        app = create_app()

        @app.get("/_boom")
        def boom():
            raise exc

        return TestClient(app, raise_server_exceptions=False).get("/_boom")

    return make


def test_serialization_failure_is_a_409(client_with_route_raising):
    r = client_with_route_raising(pg_error("40001"))
    assert r.status_code == 409
    assert r.json()["detail"] == (
        "Another change was being saved at the same time. Nothing was saved; try again."
    )


def test_deadlock_is_a_409(client_with_route_raising):
    assert client_with_route_raising(pg_error("40P01")).status_code == 409


def test_unique_violation_mid_rebuild_is_a_409(client_with_route_raising):
    assert client_with_route_raising(pg_error("23505")).status_code == 409


def test_other_database_errors_stay_500(client_with_route_raising):
    assert client_with_route_raising(pg_error("42P01")).status_code == 500


def test_duplicate_external_ref_keeps_its_own_message(client):
    first = client.post("/transactions", json=buy(external_ref="CN-1"))
    second = client.post("/transactions", json=buy(external_ref="CN-1"))
    assert first.status_code == 201 and second.status_code == 409
    assert "external_ref" in second.json()["detail"]


def test_two_simultaneous_buys_never_500(seeded):
    """Real race: both writers rebuild the same valuation rows at once.

    Before the writer lock one of each pair died with a 500 (IntegrityError,
    SQLSTATE 23505). The lock serializes them, so both are booked.
    """
    app = create_app()
    created = 0
    for _ in range(3):
        codes = _race(app, [buy(), buy()])
        assert codes == [201, 201], codes
        created += 2
        with SessionLocal() as s:
            assert s.scalar(select(func.count()).select_from(Transaction)) == created


def test_two_simultaneous_sells_cannot_oversell(seeded):
    """Each SELL alone fits the holding of 10; together they would not.

    Without the lock both replay a ledger missing the other SELL and both
    commit, leaving the ledger at -10.
    """
    app = create_app()
    first = TestClient(app).post("/transactions", json=buy(quantity="10"))
    assert first.status_code == 201
    sell = buy(txn_type="SELL", quantity="10", trade_date="2021-03-15")

    codes = sorted(_race(app, [sell, sell]))
    assert codes == [201, 422], codes

    positions = TestClient(app).get("/positions", params={"as_of": "2021-03-31"})
    assert positions.status_code == 200, positions.text  # replay did not oversell
    assert [p for p in positions.json() if p["instrument_id"] == "HDFCBANK"] == []


def _race(app, bodies: list[dict]) -> list[int]:
    barrier = threading.Barrier(len(bodies))
    codes: list[int] = []

    def post(body):
        c = TestClient(app, raise_server_exceptions=False)
        barrier.wait()
        codes.append(c.post("/transactions", json=body).status_code)

    threads = [threading.Thread(target=post, args=(b,)) for b in bodies]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return codes
