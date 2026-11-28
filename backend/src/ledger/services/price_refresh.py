"""The price refresh shared by the API's fetch endpoint and the desktop app's launch."""

from datetime import date, timedelta

from sqlalchemy.orm import Session

from ledger.domain.fifo import InsufficientQuantity
from ledger.repositories.write_lock import lock_ledger_writes
from ledger.services.pricing import FetchReport, PriceService
from ledger.services.valuation import ValuationService


def refresh_prices(svc: PriceService, session: Session, today: date) -> FetchReport:
    """Fetch the latest prices, then rebuild the valuation series from the earliest.

    The fetch commits day by day, so the rebuild commits on its own. An oversell
    found while rebuilding is reported in `failures`.
    """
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
