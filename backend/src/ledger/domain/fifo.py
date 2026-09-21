"""FIFO tax-lot matching.

Indian equity and mutual fund capital gains are computed first-in-first-out, so
a sale consumes the oldest open lots first. This module is pure: it takes lots
and a sale, and returns what was consumed and what remains.

Holding period is recorded in days. Classifying a consumption as short or long
term belongs to the tax engine (Phase 4), which owns the effective-dated rules.
"""

from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from decimal import Decimal

from ledger.domain.money import ZERO, money, price, quantity

# Sorts AFTER any real timestamp. A lot with no recorded open time has no
# claim to being the earliest of its date, and datetime.min would give it one
# unconditionally -- lot_id would never get a say. That mattered: a bonus lot
# is zero-cost, so letting it jump ahead of the buy it derives from made a
# later sale realize the maximum possible gain.
_NO_TIMESTAMP = datetime.max.replace(tzinfo=timezone.utc)


class InsufficientQuantity(Exception):
    """Raised when a sale exceeds the quantity held at that date."""


@dataclass(frozen=True, slots=True)
class LotOpen:
    """A lot stores its TOTAL cost, never its cost per unit.

    Cost per unit cannot be the stored value. Quantizing it to 2dp loses money
    on any split whose ratio does not divide evenly, and the loss compounds:
    three successive splits (1:3, 1:7, 1:11) of a 100-unit lot at Rs 10/unit
    drift by Rs 76 -- 7.6% of the lot. Total cost is invariant under a split by
    definition, so storing it makes the whole class of error unrepresentable.
    """

    lot_id: str
    acquired_on: date
    quantity: Decimal
    total_cost: Decimal
    # When the opening transaction was written. An acquisition DATE carries no
    # time of day, so two lots bought the same day would otherwise be ordered
    # by lot id -- a uuid4 in production, which decides at random which lot a
    # later sale consumes, and therefore decides a realized gain.
    opened_at: datetime | None = None

    @property
    def cost_per_unit(self) -> Decimal:
        """Derived, for display and reporting only. Never the source of truth."""
        if self.quantity == ZERO:
            return ZERO
        return price(self.total_cost / self.quantity)


@dataclass(frozen=True, slots=True)
class Consumption:
    lot_id: str
    quantity: Decimal
    cost_basis: Decimal
    proceeds: Decimal
    realized_gain: Decimal
    acquired_on: date
    holding_days: int
    sell_txn_id: str = ""


@dataclass(frozen=True, slots=True)
class MatchResult:
    consumptions: tuple[Consumption, ...]
    remaining_lots: tuple[LotOpen, ...]


def match_fifo(
    lots: list[LotOpen] | tuple[LotOpen, ...],
    sell_quantity: Decimal,
    sell_price: Decimal,
    sell_date: date,
    fees: Decimal = ZERO,
    sell_txn_id: str = "",
) -> MatchResult:
    """Consume `sell_quantity` from `lots`, oldest acquisition first.

    `fees` are deducted from gross proceeds and allocated across consumed lots
    pro rata by quantity. The final consumption absorbs any rounding residual so
    the allocated proceeds sum exactly to the net proceeds — allocating each lot
    independently would leak paisa on indivisible splits.
    """
    if sell_quantity <= ZERO:
        raise ValueError(f"sell_quantity must be positive, got {sell_quantity}")

    ordered = sorted(
        lots,
        key=lambda x: (x.acquired_on, x.opened_at or _NO_TIMESTAMP, x.lot_id),
    )
    available = sum((x.quantity for x in ordered), ZERO)
    if available < sell_quantity:
        raise InsufficientQuantity(
            f"cannot sell {sell_quantity}: only {available} held on {sell_date}"
        )

    net_proceeds = money(sell_quantity * sell_price - fees)

    consumptions: list[Consumption] = []
    remaining: list[LotOpen] = []
    outstanding = sell_quantity
    allocated = ZERO

    for lot in ordered:
        if outstanding <= ZERO:
            remaining.append(lot)
            continue

        take = quantity(min(lot.quantity, outstanding))
        outstanding = quantity(outstanding - take)

        share = money(net_proceeds * take / sell_quantity)
        # Allocate cost from the lot's total, then subtract exactly what was
        # taken. Consumed + remaining therefore always equals the original
        # total cost, with no per-unit rounding to leak a paisa.
        cost_basis = (
            lot.total_cost if take == lot.quantity
            else money(lot.total_cost * take / lot.quantity)
        )

        consumptions.append(
            Consumption(
                lot_id=lot.lot_id,
                quantity=take,
                cost_basis=cost_basis,
                proceeds=share,
                realized_gain=money(share - cost_basis),
                acquired_on=lot.acquired_on,
                holding_days=(sell_date - lot.acquired_on).days,
                sell_txn_id=sell_txn_id,
            )
        )
        allocated = money(allocated + share)

        left = quantity(lot.quantity - take)
        if left > ZERO:
            remaining.append(
                replace(
                    lot,
                    quantity=left,
                    total_cost=money(lot.total_cost - cost_basis),
                )
            )

    residual = money(net_proceeds - allocated)
    if residual != ZERO:
        last = consumptions[-1]
        adjusted = money(last.proceeds + residual)
        consumptions[-1] = replace(
            last,
            proceeds=adjusted,
            realized_gain=money(adjusted - last.cost_basis),
        )

    return MatchResult(
        consumptions=tuple(consumptions),
        remaining_lots=tuple(remaining),
    )
