"""The launch fetch: runs in the background only when prices are old, never raises.

These run in-process against the test database: SessionLocal is bound to it
here, and `refresh_prices` is replaced, so no request leaves the process.
"""

from datetime import date
from decimal import Decimal

import httpx
import pytest

from ledger.desktop import startup_fetch
from ledger.desktop.startup_fetch import start_startup_fetch
from ledger.repositories.prices import PriceRepository
from ledger.services import price_refresh
from ledger.services.price_refresh import REFRESH_STATE
from ledger.services.pricing import FetchReport


@pytest.fixture(autouse=True)
def idle_state():
    REFRESH_STATE.reset()
    yield
    REFRESH_STATE.reset()


@pytest.fixture
def latest_price(seeded):
    """Store one HDFCBANK price on the given day."""
    def store(day: date) -> None:
        PriceRepository(seeded).upsert("HDFCBANK", day, Decimal("731.00"), "nse-udiff")
        seeded.commit()
    return store


def test_startup_fetch_runs_when_prices_are_old(monkeypatch, latest_price):
    latest_price(date(2026, 12, 1))  # a Tuesday; today is Wednesday
    called = []
    monkeypatch.setattr(price_refresh, "refresh_prices",
                        lambda *a, **k: called.append(1) or FetchReport())

    thread = start_startup_fetch(date(2026, 12, 2))

    assert thread is not None and thread.daemon
    thread.join(5)
    assert called == [1]
    assert REFRESH_STATE.running is False


def test_startup_fetch_runs_when_there_are_no_prices(monkeypatch, session):
    called = []
    monkeypatch.setattr(price_refresh, "refresh_prices",
                        lambda *a, **k: called.append(1) or FetchReport())

    start_startup_fetch(date(2026, 12, 2)).join(5)

    assert called == [1]


def test_startup_fetch_skips_when_fresh(monkeypatch, latest_price):
    latest_price(date(2026, 12, 4))  # Friday; today is Sunday
    monkeypatch.setattr(price_refresh, "refresh_prices",
                        lambda *a, **k: pytest.fail("must not fetch"))

    assert start_startup_fetch(date(2026, 12, 6)) is None
    assert REFRESH_STATE.running is False
    assert REFRESH_STATE.last_report is None


def test_startup_fetch_is_running_until_the_fetch_ends(monkeypatch, latest_price):
    import threading

    latest_price(date(2026, 12, 1))
    release, seen = threading.Event(), []

    def slow(*a, **k):
        seen.append(REFRESH_STATE.running)
        release.wait(5)
        return FetchReport(prices_written=3)
    monkeypatch.setattr(price_refresh, "refresh_prices", slow)

    thread = start_startup_fetch(date(2026, 12, 2))
    assert REFRESH_STATE.running is True  # already, before the worker gets going
    release.set()
    thread.join(5)

    assert seen == [True]
    assert REFRESH_STATE.running is False


def test_startup_fetch_failure_is_logged_not_raised(monkeypatch, latest_price, caplog):
    # The suite's Alembic run (fileConfig from alembic.ini) disables loggers that
    # already exist; the sidecar's Alembic config has no file, so it does not.
    monkeypatch.setattr(startup_fetch.log, "disabled", False)
    latest_price(date(2026, 12, 1))

    def raises(*a, **k):
        raise httpx.ConnectError("offline")
    monkeypatch.setattr(price_refresh, "refresh_prices", raises)

    start_startup_fetch(date(2026, 12, 2)).join(5)

    assert REFRESH_STATE.running is False
    assert "offline" in REFRESH_STATE.last_report.failures[0]
    assert any("launch price refresh failed" in r.getMessage() for r in caplog.records)


def test_a_failure_before_the_thread_starts_is_not_raised(monkeypatch, session, caplog):
    class Broken:
        def __call__(self):
            raise RuntimeError("database is down")
    monkeypatch.setattr(startup_fetch, "SessionLocal", Broken())

    assert start_startup_fetch(date(2026, 12, 2)) is None
    assert REFRESH_STATE.running is False
    assert "database is down" in REFRESH_STATE.last_report.failures[0]
