"""Value the portfolio on a date, and materialise the daily series."""

from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from ledger.domain.money import ZERO, money
from ledger.domain.replay import replay
from ledger.domain.valuation import (
    PositionValue,
    PricePoint,
    adjustments_from_events,
    value_positions,
)
from ledger.models import DailyValuation
from ledger.repositories.prices import PriceRepository, StoredPrice
from ledger.services.recompute import RecomputeService


class PriceIndex:
    """Every price for a set of instruments, held in memory.

    Valuing each day of a five-year range would otherwise cost one query per
    position per day. Lookups are a binary search over each instrument's
    sorted dates.
    """

    def __init__(self, prices: Iterable[StoredPrice]) -> None:
        self._dates: dict[str, list[date]] = {}
        self._closes: dict[str, list[Decimal]] = {}
        for p in sorted(prices, key=lambda p: (p.instrument_id, p.price_date)):
            self._dates.setdefault(p.instrument_id, []).append(p.price_date)
            self._closes.setdefault(p.instrument_id, []).append(p.close)

    def lookup(self, instrument_id: str, on: date) -> PricePoint | None:
        dates = self._dates.get(instrument_id)
        if not dates:
            return None
        i = bisect_right(dates, on)
        if i == 0:
            return None
        return PricePoint(dates[i - 1], self._closes[instrument_id][i - 1])


@dataclass(frozen=True, slots=True)
class DailyRebuildReport:
    start: date | None
    end: date
    days: int
    rows: int


@dataclass(frozen=True, slots=True)
class SeriesPoint:
    """One day's totals across every account and instrument.

    market_value and unrealized_gain cover priced rows only; cost_basis
    covers every row; unpriced counts the difference.
    """

    valuation_date: date
    market_value: Decimal
    cost_basis: Decimal
    unrealized_gain: Decimal
    positions: int
    unpriced: int
    stale: int
    adjusted: int


class ValuationService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.prices = PriceRepository(session)

    def _events(self):
        return RecomputeService(self.session).ledger_events()

    def _latest(self, instrument_id: str, on: date) -> PricePoint | None:
        stored = self.prices.latest_on_or_before(instrument_id, on)
        return None if stored is None else PricePoint(stored.price_date, stored.close)

    def value_as_of(self, as_of: date) -> tuple[PositionValue, ...]:
        """Every open position on `as_of`, at the latest price on or before it."""
        events = self._events()
        positions = replay(events, as_of=as_of).positions
        return value_positions(positions, self._latest, as_of, adjustments_from_events(events))

    def rebuild_daily(self, *, end: date, start: date | None = None) -> DailyRebuildReport:
        """Replace daily_valuations for every calendar day in [start, end].

        `start` defaults to the ledger's first trade date. Rows outside the
        range are left alone. The caller commits.
        """
        events = self._events()
        if start is None:
            if not events:
                return DailyRebuildReport(None, end, 0, 0)
            start = min(e.trade_date for e in events)
        if start > end:
            raise ValueError(f"rebuild start {start} is after its end {end}")

        self.session.execute(
            delete(DailyValuation).where(DailyValuation.valuation_date.between(start, end))
        )
        index = PriceIndex(self.prices.up_to({e.instrument_id for e in events}, end))

        adjustments = adjustments_from_events(events)
        rows: list[dict] = []
        days = (end - start).days + 1
        for n in range(days):
            day = start + timedelta(days=n)
            positions = replay(events, as_of=day).positions
            for v in value_positions(positions, index.lookup, day, adjustments):
                rows.append({
                    "valuation_date": day,
                    "account_id": v.account_id,
                    "instrument_id": v.instrument_id,
                    "quantity": v.quantity,
                    "price": v.price,
                    "price_date": v.price_date,
                    "market_value": v.market_value,
                    "cost_basis": v.cost_basis,
                    "unrealized_gain": v.unrealized_gain,
                    "stale": v.stale,
                    "price_adjusted": v.price_adjusted,
                })
        if rows:
            self.session.execute(insert(DailyValuation), rows)
        return DailyRebuildReport(start, end, days, len(rows))

    def refresh_from(self, start: date, today: date) -> DailyRebuildReport | None:
        """Rebuild the series from `start` to `today` after a write. The caller commits.

        A start before the first trade begins at the first trade instead. A
        start after today (a future-dated trade) has nothing to rebuild yet.

        The whole ledger is replayed first, whatever the start: a future-dated
        oversell never shows in the dated range, yet would break every later
        read. InsufficientQuantity propagates so the caller can refuse it.
        """
        events = self._events()
        if not events:
            return None
        replay(events)
        start = max(start, min(e.trade_date for e in events))
        if start > today:
            return None
        return self.rebuild_daily(start=start, end=today)

    def series(self, start: date, end: date) -> list[SeriesPoint]:
        """Daily totals from daily_valuations. Run rebuild_daily to refresh it."""
        dv = DailyValuation
        stmt = (
            select(
                dv.valuation_date,
                func.sum(dv.market_value),
                func.sum(dv.cost_basis),
                func.sum(dv.unrealized_gain),
                func.count(),
                func.count().filter(dv.price.is_(None)),
                func.count().filter(dv.stale.is_(True)),
                func.count().filter(dv.price_adjusted.is_(True)),
            )
            .where(dv.valuation_date.between(start, end))
            .group_by(dv.valuation_date)
            .order_by(dv.valuation_date)
        )
        # SUM over only-null rows is NULL, hence the `or ZERO`.
        return [
            SeriesPoint(day, money(value or ZERO), money(cost), money(gain or ZERO),
                        count, unpriced, stale, adjusted)
            for day, value, cost, gain, count, unpriced, stale, adjusted
            in self.session.execute(stmt)
        ]
