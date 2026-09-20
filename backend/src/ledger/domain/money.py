"""Decimal quantization for every monetary and quantity value.

float is rejected at the boundary rather than silently accepted: a float that
reaches this layer has already lost precision, so converting it would preserve
an error instead of catching it.
"""

from decimal import ROUND_HALF_UP, Decimal

MONEY_PLACES = Decimal("0.01")
QUANTITY_PLACES = Decimal("0.0001")
PRICE_PLACES = Decimal("0.0001")

ZERO = Decimal("0")

Numeric = int | str | Decimal


def _to_decimal(value: Numeric) -> Decimal:
    if isinstance(value, float):
        raise TypeError(
            f"float is not accepted in monetary paths (got {value!r}); "
            "pass a str, int or Decimal"
        )
    if isinstance(value, Decimal):
        return value
    return Decimal(value)


def money(value: Numeric) -> Decimal:
    """Quantize to 2 decimal places, half-up."""
    return _to_decimal(value).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)


def quantity(value: Numeric) -> Decimal:
    """Quantize to 4 decimal places — mutual fund units are fractional."""
    return _to_decimal(value).quantize(QUANTITY_PLACES, rounding=ROUND_HALF_UP)


def price(value: Numeric) -> Decimal:
    """Quantize to 4 decimal places — NAVs carry 4."""
    return _to_decimal(value).quantize(PRICE_PLACES, rounding=ROUND_HALF_UP)
