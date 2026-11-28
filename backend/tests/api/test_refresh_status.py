"""GET /prices/refresh-status, and the flag that the button and the launch fetch share."""

import threading

import httpx
import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from ledger.api.app import create_app
from ledger.api.deps import get_price_service, get_session
from ledger.services.price_refresh import REFRESH_STATE
from ledger.services.pricing import FetchReport


@pytest.fixture(autouse=True)
def idle_state():
    REFRESH_STATE.reset()
    yield
    REFRESH_STATE.reset()


@pytest.fixture
def client(session):
    return TestClient(create_app())


class StubPriceService:
    def __init__(self, fetch):
        self.fetch_latest = fetch


def stub_fetch(client, fetch):
    def override(session=Depends(get_session)):
        return StubPriceService(fetch)
    client.app.dependency_overrides[get_price_service] = override


def test_refresh_status_defaults_idle(client):
    r = client.get("/prices/refresh-status")

    assert r.status_code == 200
    assert r.json() == {"running": False, "last_report": None}


def test_refresh_status_is_not_taken_for_an_instrument_id():
    """`/prices/{instrument_id}` must not capture it, with or without the /api prefix."""
    with TestClient(create_app(api_prefix="/api")) as c:
        r = c.get("/api/prices/refresh-status")

    assert r.status_code == 200
    assert r.json()["running"] is False


def test_the_button_sets_running_while_it_fetches_and_leaves_its_report(client):
    started, release, during = threading.Event(), threading.Event(), {}

    def fetch():
        started.set()
        release.wait(5)
        return FetchReport(prices_written=4, failures=["nse 2026-12-01: HTTP 503"])
    stub_fetch(client, fetch)

    worker = threading.Thread(target=lambda: during.setdefault("post", client.post("/prices/fetch")))
    worker.start()
    assert started.wait(5)
    during["status"] = client.get("/prices/refresh-status").json()
    release.set()
    worker.join(5)

    assert during["status"] == {"running": True, "last_report": None}
    assert during["post"].status_code == 200
    after = client.get("/prices/refresh-status").json()
    assert after["running"] is False
    assert after["last_report"]["prices_written"] == 4
    assert after["last_report"]["failures"] == ["nse 2026-12-01: HTTP 503"]


def test_a_fetch_that_raises_is_still_a_500_and_is_recorded(session):
    """POST /prices/fetch behaves as before on an escaped error; the status keeps it."""
    client = TestClient(create_app(), raise_server_exceptions=False)

    def fetch():
        raise httpx.ConnectError("offline")
    stub_fetch(client, fetch)

    assert client.post("/prices/fetch").status_code == 500
    status = client.get("/prices/refresh-status").json()
    assert status["running"] is False
    assert "offline" in status["last_report"]["failures"][0]
