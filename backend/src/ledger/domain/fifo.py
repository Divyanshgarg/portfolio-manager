"""FIFO tax-lot matching.

Indian equity and mutual fund capital gains are computed first-in-first-out, so
a sale consumes the oldest open lots first. This module is pure: it takes lots
and a sale, and returns what was consumed and what remains.

Holding period is recorded in days. Classifying a consumption as short or long
term belongs to the tax engine (Phase 4), which owns the effective-dated rules.
"""

from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from ledger.domain.money import ZERO, money, quantity


class InsufficientQuantity(Exception):
    """Raised when a sale exceeds the quantity held at that date."""


@dataclass(frozen=True, slots=True)
class LotOpen:
    lot_id: str
    acquired_on: date
    quantity: Decimal
    cost_per_unit: Decimal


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

    ordered = sorted(lots, key=lambda x: (x.acquired_on, x.lot_id))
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
        cost_basis = money(take * lot.cost_per_unit)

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
            remaining.append(replace(lot, quantity=left))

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
