"""Value positions against a price lookup.

Pure domain logic: no database, network or clock. The valuation date and
the price lookup are passed in, so every rule here is tested on plain values.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ledger.domain.money import ZERO, money
from ledger.domain.replay import Position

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


@dataclass(frozen=True, slots=True)
class PortfolioValue:
    as_of: date
    market_value: Decimal       # priced positions only
    cost_basis: Decimal         # every position
    unrealized_gain: Decimal    # priced positions only, each against its own cost
    positions: int
    unpriced: int
    stale: int


def value_position(position: Position, point: PricePoint | None, as_of: date) -> PositionValue:
    """Value one position on `as_of`, carrying an earlier price forward.

    With no price, the position is still returned, with its quantity and
    cost: a missing price must never make a holding disappear.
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
    market_value = money(position.quantity * point.close)
    return PositionValue(
        account_id=position.account_id,
        instrument_id=position.instrument_id,
        quantity=position.quantity,
        cost_basis=position.cost_basis,
        price=point.close,
        price_date=point.price_date,
        market_value=market_value,
        unrealized_gain=market_value - position.cost_basis,
        stale=(as_of - point.price_date).days > STALE_AFTER_DAYS,
    )


def value_positions(
    positions: Iterable[Position], lookup: PriceLookup, as_of: date
) -> tuple[PositionValue, ...]:
    return tuple(value_position(p, lookup(p.instrument_id, as_of), as_of) for p in positions)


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
    )
