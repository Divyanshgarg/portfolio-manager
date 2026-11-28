import threading

import pytest
from fastapi.testclient import TestClient
from ledger.api.app import create_app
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

    Before the handler existed one of each pair died with a 500 (IntegrityError,
    SQLSTATE 23505). Whatever the interleaving, the answer is 201 or 409.
    """
    app = create_app()
    for _ in range(3):
        codes = _post_buy_twice_at_once(app)
        assert 201 in codes and set(codes) <= {201, 409}, codes


def _post_buy_twice_at_once(app) -> list[int]:
    barrier = threading.Barrier(2)
    codes: list[int] = []

    def post():
        c = TestClient(app, raise_server_exceptions=False)
        barrier.wait()
        codes.append(c.post("/transactions", json=buy()).status_code)

    threads = [threading.Thread(target=post) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return codes
