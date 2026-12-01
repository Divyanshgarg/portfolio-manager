"""Backfill prices for the instruments a holdings import created.

Runs in a daemon thread after the import commits, so the response does not wait
on price sources. It reports through REFRESH_STATE like the launch fetch does,
and nothing here raises: a failure is logged and kept in last_report.failures.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Collection
from datetime import date

from ledger import config
from ledger.db import SessionLocal
from ledger.domain.fifo import InsufficientQuantity
from ledger.pricing.http import make_client
from ledger.repositories.write_lock import lock_ledger_writes
from ledger.services.price_refresh import REFRESH_STATE, failed_report
from ledger.services.pricing import FetchReport, build_price_service
from ledger.services.valuation import ValuationService

log = logging.getLogger(__name__)


def start_import_backfill(
    instrument_ids: Collection[str], start: date, today: date
) -> threading.Thread | None:
    """Backfill prices for `instrument_ids` from `start` to `today` in a daemon thread.

    Returns None when there is nothing to fetch or IMPORT_BACKFILL is off.
    REFRESH_STATE says running from before this returns until the thread ends.
    """
    ids = sorted(instrument_ids)
    if not ids or not config.settings.import_backfill:
        return None
    REFRESH_STATE.begin()
    thread = threading.Thread(
        target=_run, args=(ids, start, today), name="import-price-backfill", daemon=True
    )
    try:
        thread.start()
    except Exception as exc:  # e.g. RuntimeError: can't start new thread
        log.exception("import price backfill failed: could not start its thread")
        REFRESH_STATE.end(failed_report(exc))
        return None
    return thread


def _run(ids: list[str], start: date, today: date) -> None:
    report: FetchReport | None = None
    try:
        with SessionLocal() as session, make_client() as client:
            # Looked up on the module at call time, so tests can replace it.
            svc = build_price_service(session, client, today)
            report = svc.backfill(start, today, force=True, instrument_ids=ids)
            lock_ledger_writes(session)
            try:
                ValuationService(session).refresh_from(start, today)
                session.commit()
            except InsufficientQuantity as exc:
                session.rollback()
                report.failures.append(f"valuations: {exc}")
        log.info("import price backfill done: %d prices written, %d failures",
                 report.prices_written, len(report.failures))
    except Exception as exc:
        log.exception("import price backfill failed")
        report = failed_report(exc)
    finally:
        REFRESH_STATE.end(report or FetchReport(failures=["import price backfill interrupted"]))
