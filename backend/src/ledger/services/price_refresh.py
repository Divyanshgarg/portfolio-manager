"""The price refresh shared by the API's fetch endpoint and the desktop app's launch."""

import threading
from datetime import date, timedelta

from sqlalchemy.orm import Session

from ledger.domain.fifo import InsufficientQuantity
from ledger.repositories.write_lock import lock_ledger_writes
from ledger.services.pricing import FetchReport, PriceService
from ledger.services.valuation import ValuationService


class RefreshState:
    """Whether a price refresh is running in this process, and the last one's report.

    The button (POST /prices/fetch) and the launch fetch share it, so the
    dashboard sees either. `running` counts refreshes rather than holding a
    bool: should two overlap, the first to end must not report the other idle.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active = 0
        self._last_report: FetchReport | None = None

    @property
    def running(self) -> bool:
        with self._lock:
            return self._active > 0

    @property
    def last_report(self) -> FetchReport | None:
        with self._lock:
            return self._last_report

    def snapshot(self) -> tuple[bool, FetchReport | None]:
        """Both fields read together, so a poll never sees idle with the old report."""
        with self._lock:
            return self._active > 0, self._last_report

    def begin(self) -> None:
        with self._lock:
            self._active += 1

    def end(self, report: FetchReport) -> None:
        """Store the report and stop counting this refresh, in one step."""
        with self._lock:
            self._last_report = report
            self._active = max(self._active - 1, 0)

    def reset(self) -> None:
        """Idle, with no report: for tests."""
        with self._lock:
            self._active = 0
            self._last_report = None


REFRESH_STATE = RefreshState()


def failed_report(exc: BaseException) -> FetchReport:
    """A report for a refresh that raised instead of returning one."""
    return FetchReport(failures=[f"{type(exc).__name__}: {exc}"])


def refresh_prices(svc: PriceService, session: Session, today: date) -> FetchReport:
    """Fetch the latest prices, then rebuild the valuation series from the earliest.

    The fetch commits day by day, so the rebuild commits on its own. An oversell
    found while rebuilding is reported in `failures`. REFRESH_STATE says it is
    running until it returns; an exception is recorded there, then re-raised.
    """
    REFRESH_STATE.begin()
    try:
        report = _refresh(svc, session, today)
    except Exception as exc:
        REFRESH_STATE.end(failed_report(exc))
        raise
    except BaseException:
        REFRESH_STATE.end(FetchReport(failures=["refresh interrupted"]))
        raise
    REFRESH_STATE.end(report)
    return report


def _refresh(svc: PriceService, session: Session, today: date) -> FetchReport:
    report = svc.fetch_latest()
    if report.earliest_price_date is not None:
        lock_ledger_writes(session)
        try:
            ValuationService(session).refresh_from(report.earliest_price_date, today)
            session.commit()
        except InsufficientQuantity as exc:
            session.rollback()
            report.failures.append(f"valuations: {exc}")
    return report


def last_weekday(today: date) -> date:
    """Today if it is Monday to Friday, else the previous Friday."""
    return today - timedelta(days=max(today.weekday() - 4, 0))


def needs_refresh(latest_price_date: date | None, today: date) -> bool:
    """True when there is no price yet, or the newest is older than the last weekday."""
    return latest_price_date is None or latest_price_date < last_weekday(today)
