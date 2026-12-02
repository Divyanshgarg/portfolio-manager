"""Day-change maths: how much a position moved between the previous close and
the latest close, allowing for splits/bonuses and units bought on the day."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from ledger.domain.money import money, price
from ledger.domain.portfolio import pct


@dataclass(frozen=True, slots=True)
class CorporateAction:
    kind: Literal["SPLIT", "BONUS"]
    ratio_from: int
    ratio_to: int


@dataclass(frozen=True, slots=True)
class NewUnits:
    """Units acquired on the close date, at their own cost per unit."""

    quantity: Decimal
    cost_per_unit: Decimal


@dataclass(frozen=True, slots=True)
class DayChange:
    prev_close: Decimal
    change: Decimal
    change_pct: Decimal | None
    # What `change` is a percentage of: the value of the position at the
    # previous close (or at cost, for units bought on the day). Summed across
    # holdings it gives the portfolio's day-change percentage.
    base: Decimal


def _price_factor(action: CorporateAction) -> Decimal:
    if action.kind == "SPLIT":
        return Decimal(action.ratio_from) / Decimal(action.ratio_to)
    return Decimal(action.ratio_from) / Decimal(action.ratio_from + action.ratio_to)


def adjust_previous_close(
    prev_close: Decimal, actions: Sequence[CorporateAction]
) -> Decimal:
    """Restate a pre-action close on the post-action share basis (unrounded)."""
    adjusted = prev_close
    for action in actions:
        adjusted = adjusted * _price_factor(action)
    return adjusted


def day_change(
    quantity: Decimal,
    close: Decimal | None,
    prev_close: Decimal | None,
    actions: Sequence[CorporateAction],
    new_units: Sequence[NewUnits],
) -> DayChange | None:
    """`quantity` is the units held now, after any split or bonus."""
    if close is None or prev_close is None:
        return None
    held = quantity - sum((n.quantity for n in new_units), Decimal(0))
    adj = adjust_previous_close(prev_close, actions)
    change = money(
        held * (close - adj)
        + sum((n.quantity * (close - n.cost_per_unit) for n in new_units), Decimal(0))
    )
    base = money(
        held * adj + sum((n.quantity * n.cost_per_unit for n in new_units), Decimal(0))
    )
    return DayChange(price(adj), change, pct(change, base), base)


def index_change(close: Decimal | None, prev_close: Decimal | None) -> DayChange | None:
    if close is None or prev_close is None:
        return None
    change = price(close - prev_close)
    return DayChange(prev_close, change, pct(change, prev_close), prev_close)
