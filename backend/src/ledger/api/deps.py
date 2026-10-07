"""Shared FastAPI dependencies.

`get_session` lives here rather than inside a feature router, so the accounts
and instruments routers do not import the transactions module purely for
database plumbing.
"""

from collections.abc import Iterator
from datetime import date, timedelta

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from ledger.clock import today_in_india
from ledger.db import SessionLocal
from ledger.pricing.http import make_client
from ledger.services.pricing import PriceService, build_price_service

DEFAULT_WINDOW_DAYS = 365


def get_session() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


def get_today() -> date:
    """Today in India. A dependency, so tests can pin the date."""
    return today_in_india()


def get_price_service(
    session: Session = Depends(get_session), today: date = Depends(get_today)
) -> Iterator[PriceService]:
    """The price service wired to the real sources, for one request."""
    with make_client() as client:
        yield build_price_service(session, client, today)


def date_window(start: date | None, end: date | None) -> tuple[date, date]:
    """Resolve an optional from/to pair: `to` defaults to today in India,
    `from` to a year before `to`. Today is settled here, at the edge."""
    end = end or today_in_india()
    start = start or end - timedelta(days=DEFAULT_WINDOW_DAYS)
    if start > end:
        # The literal 422, not status.HTTP_422_UNPROCESSABLE_CONTENT: FastAPI's
        # own floor admits Starlette versions that lack that name.
        raise HTTPException(422, "`from` must not be after `to`")
    return start, end
