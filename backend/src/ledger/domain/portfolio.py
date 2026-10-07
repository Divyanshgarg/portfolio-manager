"""Portfolio-level shares and percentages, on plain values.

Every percentage the API reports is computed here, so the browser never does
money arithmetic (spec 2c §4).
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from ledger.domain.money import ZERO, money
from ledger.domain.valuation import PositionValue

PCT_PLACES = Decimal("0.01")


def pct(part: Decimal, whole: Decimal) -> Decimal | None:
    """part / whole x 100 to 2 dp, or None when whole is zero."""
    if whole == ZERO:
        return None
    return (part / whole * 100).quantize(PCT_PLACES, rounding=ROUND_HALF_UP)


@dataclass(frozen=True, slots=True)
class ClassWeight:
    asset_class: str
    market_value: Decimal
    weight_pct: Decimal | None


def priced_cost(values: Iterable[PositionValue]) -> Decimal:
    """The cost of priced positions only: the denominator of a gain percentage."""
    return money(sum((v.cost_basis for v in values if v.market_value is not None), ZERO))


def allocation(
    values: Iterable[PositionValue], asset_class_of: Mapping[str, str]
) -> tuple[ClassWeight, ...]:
    """Priced market value per asset class, largest first.

    Weights are rounded independently, so they need not sum to exactly 100.00.
    """
    totals: dict[str, Decimal] = {}
    for v in values:
        if v.market_value is None:
            continue
        cls = asset_class_of[v.instrument_id]
        totals[cls] = totals.get(cls, ZERO) + v.market_value
    whole = sum(totals.values(), ZERO)
    weights = [ClassWeight(cls, money(total), pct(total, whole)) for cls, total in totals.items()]
    return tuple(sorted(weights, key=lambda w: (-w.market_value, w.asset_class)))
