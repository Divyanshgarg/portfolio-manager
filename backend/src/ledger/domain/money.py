"""Decimal quantization for every monetary and quantity value.

float is rejected at the boundary rather than silently accepted: a float that
reaches this layer has already lost precision, so converting it would preserve
an error instead of catching it.

Non-finite values are rejected for the same reason. `Decimal("NaN").quantize()`
is specified to propagate NaN quietly rather than raise, so without an explicit
guard a stray "nan" cell from a spreadsheet — which is exactly what
`str(float("nan"))` produces — would pass this boundary and silently poison
every sum it later touches.

One precision hazard this layer cannot close: `Decimal(2.675)` built from a
float already carries the binary error (it is 2.67499...), so it quantizes to
2.67 where `Decimal("2.675")` gives 2.68. By the time such a value arrives here
it is a legitimate Decimal and indistinguishable from an exact one. Callers must
construct Decimals from str or int, never from float.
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
    parsed = value if isinstance(value, Decimal) else Decimal(value)
    # Covers NaN, sNaN, Infinity and -Infinity in one check. Quantizing NaN
    # would return NaN without raising; quantizing Infinity raises
    # InvalidOperation. Rejecting both here makes the boundary consistent.
    if not parsed.is_finite():
        raise ValueError(
            f"non-finite value is not a valid monetary amount (got {value!r})"
        )
    return parsed


def money(value: Numeric) -> Decimal:
    """Quantize to 2 decimal places, half-up."""
    return _to_decimal(value).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)


def quantity(value: Numeric) -> Decimal:
    """Quantize to 4 decimal places — mutual fund units are fractional."""
    return _to_decimal(value).quantize(QUANTITY_PLACES, rounding=ROUND_HALF_UP)


def price(value: Numeric) -> Decimal:
    """Quantize to 4 decimal places — NAVs carry 4."""
    return _to_decimal(value).quantize(PRICE_PLACES, rounding=ROUND_HALF_UP)
