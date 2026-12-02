from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal
from typing import NamedTuple

from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ledger.domain.enums import FetchOutcome
from ledger.models import DailyPrice, PriceFetchLog

_PRICE_COLUMNS = (
    DailyPrice.instrument_id,
    DailyPrice.price_date,
    DailyPrice.close,
    DailyPrice.source,
)


class StoredPrice(NamedTuple):
    instrument_id: str
    price_date: date
    close: Decimal
    source: str


def _stored(row) -> StoredPrice:
    return StoredPrice(row.instrument_id, row.price_date, Decimal(row.close), row.source)


class PriceRepository:
    """Reads select COLUMNS, never DailyPrice entities.

    SessionLocal uses expire_on_commit=False and writes go through a Core
    upsert, which bypasses the identity map. Returning entities would let a
    read after an upsert hand back a cached object with the old close, even
    across a commit.
    """

    def __init__(self, session: Session) -> None:
        self.session = session

    def upsert(
        self, instrument_id: str, price_date: date, close: Decimal, source: str
    ) -> None:
        """Insert a price, or replace the one already stored for that day.

        A re-fetch wins, so a correction the exchange publishes later
        replaces the earlier figure.
        """
        stmt = insert(DailyPrice).values(
            instrument_id=instrument_id,
            price_date=price_date,
            close=close,
            source=source,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[DailyPrice.instrument_id, DailyPrice.price_date],
            set_={
                "close": stmt.excluded.close,
                "source": stmt.excluded.source,
                "fetched_at": func.now(),
            },
        )
        self.session.execute(stmt)

    def latest_on_or_before(self, instrument_id: str, on: date) -> StoredPrice | None:
        stmt = (
            select(*_PRICE_COLUMNS)
            .where(DailyPrice.instrument_id == instrument_id, DailyPrice.price_date <= on)
            .order_by(DailyPrice.price_date.desc())
            .limit(1)
        )
        row = self.session.execute(stmt).first()
        return None if row is None else _stored(row)

    def previous_closes(
        self, points: Iterable[tuple[str, date]]
    ) -> dict[str, StoredPrice]:
        """For each (instrument_id, on), the latest price strictly before `on`.

        One query for all of them. An instrument with nothing earlier is
        absent from the result. Keeps one `on` per instrument (the last given),
        so callers pass one price date per instrument.
        """
        wanted = dict(points)
        if not wanted:
            return {}
        rank = func.row_number().over(
            partition_by=DailyPrice.instrument_id, order_by=DailyPrice.price_date.desc()
        ).label("rank")
        ranked = (
            select(*_PRICE_COLUMNS, rank)
            .where(or_(*(
                and_(DailyPrice.instrument_id == instrument_id, DailyPrice.price_date < on)
                for instrument_id, on in wanted.items()
            )))
            .subquery()
        )
        rows = self.session.execute(select(*ranked.c).where(ranked.c.rank == 1))
        return {r.instrument_id: _stored(r) for r in rows}

    def history(self, instrument_id: str, start: date, end: date) -> list[StoredPrice]:
        stmt = (
            select(*_PRICE_COLUMNS)
            .where(
                DailyPrice.instrument_id == instrument_id,
                DailyPrice.price_date >= start,
                DailyPrice.price_date <= end,
            )
            .order_by(DailyPrice.price_date)
        )
        return [_stored(r) for r in self.session.execute(stmt)]

    def newest_date(self) -> date | None:
        """The newest price date stored for any instrument, or None with no prices."""
        return self.session.scalar(select(func.max(DailyPrice.price_date)))

    def priced_by(self, instrument_ids: Iterable[str], source_prefix: str) -> set[str]:
        """Which of these instruments have any price from a source starting with the prefix."""
        ids = list(instrument_ids)
        if not ids:
            return set()
        stmt = select(DailyPrice.instrument_id).distinct().where(
            DailyPrice.instrument_id.in_(ids), DailyPrice.source.startswith(source_prefix)
        )
        return set(self.session.scalars(stmt))

    def up_to(self, instrument_ids: Iterable[str], end: date) -> list[StoredPrice]:
        """Every stored price for these instruments on or before `end`.

        For building an in-memory index when valuing many dates at once,
        instead of one query per position per day.
        """
        ids = list(instrument_ids)
        if not ids:
            return []
        stmt = (
            select(*_PRICE_COLUMNS)
            .where(DailyPrice.instrument_id.in_(ids), DailyPrice.price_date <= end)
            .order_by(DailyPrice.instrument_id, DailyPrice.price_date)
        )
        return [_stored(r) for r in self.session.execute(stmt)]


class FetchLogRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def record(
        self,
        source: str,
        fetch_date: date,
        outcome: FetchOutcome,
        detail: str | None = None,
    ) -> None:
        stmt = insert(PriceFetchLog).values(
            source=source,
            fetch_date=fetch_date,
            outcome=outcome.value,
            detail=detail[:500] if detail else None,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[PriceFetchLog.source, PriceFetchLog.fetch_date],
            set_={
                "outcome": stmt.excluded.outcome,
                "detail": stmt.excluded.detail,
                "checked_at": func.now(),
            },
        )
        self.session.execute(stmt)

    def last_checked(self) -> datetime | None:
        """When any source was last asked for any day, or None if never."""
        return self.session.scalar(select(func.max(PriceFetchLog.checked_at)))

    def outcome_for(self, source: str, fetch_date: date) -> FetchOutcome | None:
        stmt = select(PriceFetchLog.outcome).where(
            PriceFetchLog.source == source, PriceFetchLog.fetch_date == fetch_date
        )
        value = self.session.scalar(stmt)
        return None if value is None else FetchOutcome(value)
