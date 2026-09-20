from datetime import date

from ledger.domain.corporate_actions import apply_bonus, apply_split
from ledger.domain.fifo import LotOpen
from ledger.domain.money import ZERO, money, quantity


def lot(lot_id, acquired, qty, cost):
    return LotOpen(lot_id, acquired, quantity(qty), money(cost))


def test_split_multiplies_quantity_and_divides_cost():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    out = apply_split(lots, ratio_from=1, ratio_to=5)

    assert out[0].quantity == quantity("500")
    assert out[0].cost_per_unit == money("200")


def test_split_preserves_total_cost():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    before = sum((x.quantity * x.cost_per_unit for x in lots), ZERO)
    out = apply_split(lots, ratio_from=1, ratio_to=5)
    after = sum((x.quantity * x.cost_per_unit for x in out), ZERO)

    assert money(before) == money(after)


def test_split_preserves_acquisition_dates_so_holding_period_carries_over():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    out = apply_split(lots, ratio_from=1, ratio_to=5)

    assert out[0].acquired_on == date(2021, 3, 12)
    assert out[0].lot_id == "L1"


def test_split_applies_to_every_lot():
    lots = [
        lot("L1", date(2021, 3, 12), "100", "1000"),
        lot("L2", date(2023, 8, 8), "50", "1400"),
    ]
    out = apply_split(lots, ratio_from=1, ratio_to=2)

    assert [x.quantity for x in out] == [quantity("200"), quantity("100")]
    assert [x.cost_per_unit for x in out] == [money("500"), money("700")]


def test_reverse_split_works_too():
    lots = [lot("L1", date(2021, 3, 12), "100", "10")]
    out = apply_split(lots, ratio_from=10, ratio_to=1)

    assert out[0].quantity == quantity("10")
    assert out[0].cost_per_unit == money("100")


def test_bonus_adds_a_new_zero_cost_lot_dated_on_the_ex_date():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    out = apply_bonus(lots, 1, 1, date(2026, 5, 20), new_lot_id="B1")

    assert len(out) == 2
    bonus = [x for x in out if x.lot_id == "B1"][0]
    assert bonus.quantity == quantity("100")
    assert bonus.cost_per_unit == ZERO
    assert bonus.acquired_on == date(2026, 5, 20)


def test_bonus_leaves_the_original_lots_untouched():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    out = apply_bonus(lots, 1, 1, date(2026, 5, 20), new_lot_id="B1")

    original = [x for x in out if x.lot_id == "L1"][0]
    assert original.quantity == quantity("100")
    assert original.cost_per_unit == money("1000")
    assert original.acquired_on == date(2021, 3, 12)


def test_bonus_does_not_change_total_cost():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    before = sum((x.quantity * x.cost_per_unit for x in lots), ZERO)
    out = apply_bonus(lots, 1, 2, date(2026, 5, 20), new_lot_id="B1")
    after = sum((x.quantity * x.cost_per_unit for x in out), ZERO)

    assert money(before) == money(after)


def test_bonus_ratio_two_for_one_across_multiple_lots():
    lots = [
        lot("L1", date(2021, 3, 12), "100", "1000"),
        lot("L2", date(2023, 8, 8), "50", "1400"),
    ]
    out = apply_bonus(lots, 1, 2, date(2026, 5, 20), new_lot_id="B1")

    bonus = [x for x in out if x.lot_id == "B1"][0]
    assert bonus.quantity == quantity("300")  # 2 per 1 held, 150 held


def test_empty_lots_produce_no_bonus_lot():
    assert apply_bonus([], 1, 1, date(2026, 5, 20), new_lot_id="B1") == ()


def test_invalid_ratios_are_rejected():
    import pytest

    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    with pytest.raises(ValueError, match="positive"):
        apply_split(lots, ratio_from=0, ratio_to=5)
    with pytest.raises(ValueError, match="positive"):
        apply_bonus(lots, 1, 0, date(2026, 5, 20), new_lot_id="B1")
