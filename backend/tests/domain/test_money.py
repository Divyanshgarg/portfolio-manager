from decimal import Decimal

import pytest

from ledger.domain.money import ZERO, money, price, quantity


def test_money_quantizes_to_two_places():
    assert money("1234.5678") == Decimal("1234.57")
    assert money(Decimal("0.005")) == Decimal("0.01")


def test_money_rounds_half_up_not_half_even():
    # Python's default ROUND_HALF_EVEN would give 0.02 here; finance wants 0.03.
    assert money(Decimal("0.025")) == Decimal("0.03")
    assert money(Decimal("0.035")) == Decimal("0.04")


def test_quantity_keeps_four_places_for_fractional_mf_units():
    assert quantity("1240.55555") == Decimal("1240.5556")


def test_price_keeps_four_places_for_nav():
    assert price("412.80001") == Decimal("412.8000")


def test_accepts_int_str_and_decimal_but_rejects_float():
    assert money(5) == Decimal("5.00")
    assert money("5") == Decimal("5.00")
    assert money(Decimal("5")) == Decimal("5.00")
    with pytest.raises(TypeError, match="float"):
        money(5.0)


def test_zero_is_a_decimal():
    assert ZERO == Decimal("0")
    assert isinstance(ZERO, Decimal)


def test_sum_of_money_is_exact():
    total = sum((money("0.1"), money("0.2")), ZERO)
    assert total == money("0.3")
