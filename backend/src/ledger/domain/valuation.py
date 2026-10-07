"""Value positions against a price lookup.

Pure domain logic: no database, network or clock. The valuation date and
the price lookup are passed in, so every rule here is tested on plain values.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ledger.domain.corporate_actions import price_factor
from ledger.domain.enums import TxnType
from ledger.domain.money import ZERO, money, price
from ledger.domain.replay import LedgerEvent, Position, effective_events

# A weekend plus a three-day holiday such as Diwali is five days. A price any
# older than that is worth showing the user. See the Phase 2a spec §6.
STALE_AFTER_DAYS = 5


@dataclass(frozen=True, slots=True)
class PricePoint:
    price_date: date
    close: Decimal


# (instrument_id, on) -> the latest price dated on or before `on`, or None.
PriceLookup = Callable[[str, date], PricePoint | None]


@dataclass(frozen=True, slots=True)
class PriceAdjustment:
    """A split or bonus: prices dated before `ex_date` are multiplied by `factor`."""

    ex_date: date
    factor: Decimal


def adjustments_from_events(
    events: Iterable[LedgerEvent],
) -> dict[str, tuple[PriceAdjustment, ...]]:
    """Every live split and bonus, per instrument, oldest first.

    Reversed actions are dropped exactly as the replay drops them. A corporate
    action applies to the instrument, so one booked in two accounts is one
    adjustment, not two.
    """
    seen: set[tuple] = set()
    found: dict[str, list[PriceAdjustment]] = {}
    for e in effective_events(tuple(events)):
        if e.txn_type not in (TxnType.SPLIT, TxnType.BONUS):
            continue
        key = (e.instrument_id, e.trade_date, e.txn_type, e.ratio_from, e.ratio_to)
        if key in seen:
            continue
        seen.add(key)
        found.setdefault(e.instrument_id, []).append(
            PriceAdjustment(e.trade_date, price_factor(e.txn_type, e.ratio_from, e.ratio_to))
        )
    return {
        instrument_id: tuple(sorted(adjustments, key=lambda a: a.ex_date))
        for instrument_id, adjustments in found.items()
    }


def carried_factor(
    adjustments: Sequence[PriceAdjustment], price_date: date, as_of: date
) -> Decimal | None:
    """The product of every factor with price_date < ex_date <= as_of, or None."""
    factor: Decimal | None = None
    for a in adjustments:
        if price_date < a.ex_date <= as_of:
            factor = a.factor if factor is None else factor * a.factor
    return factor


@dataclass(frozen=True, slots=True)
class PositionValue:
    account_id: str
    instrument_id: str
    quantity: Decimal
    # The REMAINING cost, from the replay. Never remaining_quantity x
    # cost_per_unit, which drifts from it once part of a lot is sold.
    cost_basis: Decimal
    price: Decimal | None
    price_date: date | None
    market_value: Decimal | None
    unrealized_gain: Decimal | None
    stale: bool
    # The price was carried across a split or bonus ex-date and scaled.
    price_adjusted: bool = False


@dataclass(frozen=True, slots=True)
class PortfolioValue:
    as_of: date
    market_value: Decimal       # priced positions only
    cost_basis: Decimal         # every position
    unrealized_gain: Decimal    # priced positions only, each against its own cost
    positions: int
    unpriced: int
    stale: int
    adjusted: int = 0


def value_position(
    position: Position,
    point: PricePoint | None,
    as_of: date,
    adjustments: Sequence[PriceAdjustment] = (),
) -> PositionValue:
    """Value one position on `as_of`, carrying an earlier price forward.

    With no price, the position is still returned, with its quantity and
    cost: a missing price must never make a holding disappear. A price
    carried across a split or bonus ex-date is scaled by that action's
    factor, and flagged both stale and price_adjusted (spec 2c §2).
    """
    if point is None:
        return PositionValue(
            account_id=position.account_id,
            instrument_id=position.instrument_id,
            quantity=position.quantity,
            cost_basis=position.cost_basis,
            price=None,
            price_date=None,
            market_value=None,
            unrealized_gain=None,
            stale=False,
        )
    if point.price_date > as_of:
        raise ValueError(
            f"a price dated {point.price_date} is after the valuation date {as_of}"
        )
    factor = carried_factor(adjustments, point.price_date, as_of)
    scaled = point.close if factor is None else point.close * factor
    # From the unrounded product: rounding the scaled price first would lose
    # value on every unit (300 x 33.3333 is 9999.99, not 10000.00).
    market_value = money(position.quantity * scaled)
    return PositionValue(
        account_id=position.account_id,
        instrument_id=position.instrument_id,
        quantity=position.quantity,
        cost_basis=position.cost_basis,
        price=price(scaled),
        price_date=point.price_date,
        market_value=market_value,
        unrealized_gain=market_value - position.cost_basis,
        stale=factor is not None or (as_of - point.price_date).days > STALE_AFTER_DAYS,
        price_adjusted=factor is not None,
    )


def value_positions(
    positions: Iterable[Position],
    lookup: PriceLookup,
    as_of: date,
    adjustments: Mapping[str, Sequence[PriceAdjustment]] | None = None,
) -> tuple[PositionValue, ...]:
    adjustments = adjustments or {}
    return tuple(
        value_position(p, lookup(p.instrument_id, as_of), as_of,
                       adjustments.get(p.instrument_id, ()))
        for p in positions
    )


def summarize(values: Iterable[PositionValue], as_of: date) -> PortfolioValue:
    """Totals across positions.

    When anything is unpriced, market_value - cost_basis is NOT the gain:
    the cost includes holdings the market value leaves out. Use
    unrealized_gain, which pairs each priced holding with its own cost.
    """
    values = tuple(values)
    priced = [v for v in values if v.market_value is not None]
    return PortfolioValue(
        as_of=as_of,
        market_value=money(sum((v.market_value for v in priced), ZERO)),
        cost_basis=money(sum((v.cost_basis for v in values), ZERO)),
        unrealized_gain=money(sum((v.unrealized_gain for v in priced), ZERO)),
        positions=len(values),
        unpriced=len(values) - len(priced),
        stale=sum(1 for v in values if v.stale),
        adjusted=sum(1 for v in values if v.price_adjusted),
    )
