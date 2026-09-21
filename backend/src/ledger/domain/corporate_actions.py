"""Corporate action effects on open tax lots.

A split rescales existing lots: total cost and each lot's acquisition date are
preserved, so the holding period carries over. A bonus issues new shares at zero
cost whose holding period begins on the ex-date, so it opens a separate lot
instead of rescaling.
"""

from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

from ledger.domain.fifo import LotOpen
from ledger.domain.money import ZERO, money, quantity


def _check_ratio(ratio_from: int, ratio_to: int) -> None:
    if ratio_from <= 0 or ratio_to <= 0:
        raise ValueError(
            f"ratio parts must be positive, got {ratio_from}:{ratio_to}"
        )


def apply_split(
    lots: list[LotOpen] | tuple[LotOpen, ...],
    ratio_from: int,
    ratio_to: int,
) -> tuple[LotOpen, ...]:
    """Rescale every lot for a split of `ratio_from` old into `ratio_to` new.

    A 1:5 split passes ratio_from=1, ratio_to=5. A 10:1 reverse split passes
    ratio_from=10, ratio_to=1.
    """
    _check_ratio(ratio_from, ratio_to)
    factor = Decimal(ratio_to) / Decimal(ratio_from)

    # Only the quantity changes. A split does not alter what was paid, so
    # total_cost is carried through untouched and cost conservation is exact
    # for every ratio -- including ones that do not divide evenly.
    return tuple(
        replace(lot, quantity=quantity(lot.quantity * factor))
        for lot in lots
    )


def apply_bonus(
    lots: list[LotOpen] | tuple[LotOpen, ...],
    ratio_from: int,
    ratio_to: int,
    ex_date: date,
    new_lot_id: str,
    opened_at: datetime | None = None,
) -> tuple[LotOpen, ...]:
    """Add one zero-cost lot for a bonus of `ratio_to` new per `ratio_from` held.

    A 1:1 bonus passes ratio_from=1, ratio_to=1.
    """
    _check_ratio(ratio_from, ratio_to)

    held = sum((lot.quantity for lot in lots), ZERO)
    if held <= ZERO:
        return tuple(lots)

    bonus_quantity = quantity(held * Decimal(ratio_to) / Decimal(ratio_from))

    return tuple(lots) + (
        LotOpen(
            lot_id=new_lot_id,
            acquired_on=ex_date,
            quantity=bonus_quantity,
            total_cost=ZERO,
            # Dated so it sorts after the holding it derives from. A bonus
            # issued on the same day as a buy must be consumed after it, not
            # before -- it is zero-cost, so consuming it first would realize
            # the largest possible gain.
            opened_at=opened_at,
        ),
    )
