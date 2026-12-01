from decimal import Decimal

from ledger.domain.day_change import (
    CorporateAction,
    NewUnits,
    day_change,
    index_change,
)

D = Decimal


def test_held_units_move_with_the_close():
    result = day_change(D("40"), D("1742.30"), D("1728.30"), [], [])
    assert result.change == D("560.00")
    assert result.change_pct == D("0.81")


def test_units_bought_on_close_date_use_their_cost():
    result = day_change(
        D("881.714"), D("92.41"), D("90.00"), [],
        [NewUnits(D("881.714"), D("90.7279"))],
    )
    assert result.change == D("1483.13")


def test_mixed_old_and_new_units():
    result = day_change(
        D("15"), D("102"), D("100"), [], [NewUnits(D("5"), D("101"))]
    )
    assert result.change == D("25.00")
    assert result.change_pct == D("1.66")
    assert result.base == D("1505.00")


def test_split_day_adjusts_previous_close():
    result = day_change(
        D("20"), D("101"), D("200"), [CorporateAction("SPLIT", 1, 2)], []
    )
    assert result.prev_close == D("100.0000")
    assert result.change == D("20.00")


def test_bonus_day_adjusts_previous_close():
    result = day_change(
        D("20"), D("99"), D("200"), [CorporateAction("BONUS", 1, 1)], []
    )
    assert result.prev_close == D("100.0000")
    assert result.change == D("-20.00")


def test_no_previous_close_is_none():
    assert day_change(D("10"), D("100"), None, [], []) is None


def test_no_close_is_none():
    assert day_change(D("10"), None, D("100"), [], []) is None


def test_zero_base_has_no_pct():
    result = day_change(
        D("10"), D("5"), D("0"), [], [NewUnits(D("10"), D("0"))]
    )
    assert result.change == D("50.00")
    assert result.change_pct is None


def test_index_change():
    result = index_change(D("24812.40"), D("24708.65"))
    assert result.change == D("103.75")
    assert result.change_pct == D("0.42")
