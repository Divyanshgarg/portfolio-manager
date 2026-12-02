"""The desktop app's launch fetch: refresh prices in the background when they are old.

"Old" means older than the last weekday (`needs_refresh`). Until the exchanges
publish today's closes (evening), prices stay "old" all day, so a launch within
RECENT of the last fetch (this launch's or the Refresh button's) is skipped
rather than re-reading the same week again. It runs the same
`refresh_prices` as the Refresh prices button, so the dashboard sees it through
GET /prices/refresh-status. Nothing here raises: a failure is logged and kept
in REFRESH_STATE.last_report.failures for the dashboard to show.
"""

from __future__ import annotations

import logging
import threading
from datetime import UTC, date, datetime, timedelta

from ledger.db import SessionLocal
from ledger.pricing.http import make_client
from ledger.repositories.prices import FetchLogRepository, PriceRepository
from ledger.services import price_refresh
from ledger.services.price_refresh import REFRESH_STATE, failed_report, needs_refresh
from ledger.services.pricing import FetchReport, build_price_service

log = logging.getLogger(__name__)

# A fetch this recent already got everything the sources had published.
RECENT = timedelta(hours=3)


def start_startup_fetch(today: date, now: datetime | None = None) -> threading.Thread | None:
    """Start the refresh in a daemon thread if prices are older than the last weekday
    and no fetch has run within RECENT.

    Returns the thread, or None when prices are fresh, a fetch ran recently, or the
    check itself failed.
    REFRESH_STATE says running from before this returns until the thread ends.
    """
    try:
        with SessionLocal() as session:
            latest = PriceRepository(session).newest_date()
            checked = FetchLogRepository(session).last_checked()
    except Exception as exc:
        log.exception("launch price refresh failed: could not read the newest price date")
        REFRESH_STATE.begin()
        REFRESH_STATE.end(failed_report(exc))
        return None
    if not needs_refresh(latest, today):
        log.info("prices are fresh (newest %s); no launch refresh", latest)
        return None

    now = now or datetime.now(UTC)
    if checked is not None and now - checked < RECENT:
        log.info("prices are old (newest %s) but were fetched at %s; no launch refresh",
                 latest, checked.isoformat(timespec="minutes"))
        return None

    log.info("prices are old (newest %s, today %s); refreshing in the background", latest, today)
    REFRESH_STATE.begin()
    thread = threading.Thread(
        target=_run, args=(today,), name="launch-price-refresh", daemon=True
    )
    try:
        thread.start()
    except Exception as exc:  # e.g. RuntimeError: can't start new thread
        log.exception("launch price refresh failed: could not start its thread")
        REFRESH_STATE.end(failed_report(exc))
        return None
    return thread


def _run(today: date) -> None:
    report: FetchReport | None = None
    try:
        with SessionLocal() as session, make_client() as client:
            svc = build_price_service(session, client, today)
            # Looked up on the module at call time, so tests can replace it.
            report = price_refresh.refresh_prices(svc, session, today)
        log.info("launch price refresh done: %d prices written, %d failures",
                 report.prices_written, len(report.failures))
    except Exception as exc:
        log.exception("launch price refresh failed")
        report = failed_report(exc)
    finally:
        REFRESH_STATE.end(report or FetchReport(failures=["launch price refresh interrupted"]))
