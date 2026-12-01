"""The post-import price backfill: a daemon thread that never raises.

SessionLocal is bound to the test database; `build_price_service` is replaced,
so no request leaves the process.
"""

from datetime import date

import pytest

from ledger import config
from ledger.importing import import_prices
from ledger.importing.import_prices import start_import_backfill
from ledger.services.price_refresh import REFRESH_STATE
from ledger.services.pricing import FetchReport

START = date(2026, 11, 20)
TODAY = date(2026, 12, 1)


@pytest.fixture(autouse=True)
def idle_state():
    REFRESH_STATE.reset()
    yield
    REFRESH_STATE.reset()


class FakeService:
    def __init__(self, report=None, error=None):
        self.calls = []
        self.report = report or FetchReport(prices_written=3)
        self.error = error

    def backfill(self, start, end, force=False, instrument_ids=None):
        self.calls.append((start, end, set(instrument_ids)))
        self.force = force
        if self.error:
            raise self.error
        return self.report


def test_nothing_to_backfill_starts_no_thread():
    assert start_import_backfill([], START, TODAY) is None
    assert REFRESH_STATE.running is False


def test_setting_off_starts_no_thread(monkeypatch):
    monkeypatch.setattr(config.settings, "import_backfill", False)

    assert start_import_backfill(["INFY"], START, TODAY) is None
    assert REFRESH_STATE.running is False


def test_thread_backfills_the_given_ids_and_ends_the_state(monkeypatch, session):
    svc = FakeService()
    monkeypatch.setattr(import_prices, "build_price_service", lambda *a, **k: svc)

    thread = start_import_backfill(["INFY", "TCS"], START, TODAY)

    assert thread is not None and thread.daemon
    thread.join(10)
    assert not thread.is_alive()
    assert svc.calls == [(START, TODAY, {"INFY", "TCS"})]
    assert svc.force is True  # days the fetch log settled must not be skipped
    assert REFRESH_STATE.running is False
    assert REFRESH_STATE.last_report.prices_written == 3


def test_a_failure_is_kept_in_the_state_not_raised(monkeypatch, session):
    svc = FakeService(error=RuntimeError("source down"))
    monkeypatch.setattr(import_prices, "build_price_service", lambda *a, **k: svc)

    thread = start_import_backfill(["INFY"], START, TODAY)
    thread.join(10)

    assert REFRESH_STATE.running is False
    assert "source down" in REFRESH_STATE.last_report.failures[0]
