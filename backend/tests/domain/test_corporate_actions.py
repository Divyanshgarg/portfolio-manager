from datetime import date
from decimal import Decimal

import pytest

from ledger.domain.corporate_actions import apply_bonus, apply_split, price_factor
from ledger.domain.enums import TxnType
from ledger.domain.fifo import LotOpen
from ledger.domain.money import ZERO, money, price, quantity


def lot(lot_id, acquired, qty, cost):
    """`cost` is per unit, as trades are quoted; the lot stores the total."""
    return LotOpen(
        lot_id, acquired, quantity(qty),
        money(Decimal(str(qty)) * Decimal(str(cost))),
    )


def test_split_multiplies_quantity_and_leaves_total_cost_alone():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    out = apply_split(lots, ratio_from=1, ratio_to=5)

    assert out[0].quantity == quantity("500")
    assert out[0].total_cost == money("100000")
    assert out[0].cost_per_unit == price("200")


@pytest.mark.parametrize(
    "ratio_from,ratio_to",
    [(1, 5), (1, 3), (2, 3), (2, 7), (1, 1000), (10, 1), (1, 1)],
)
def test_split_preserves_total_cost_for_any_ratio(ratio_from, ratio_to):
    """Ratios that do NOT divide evenly are the point of this test.

    The earlier version only used 1:5, which divides to exactly 200.00, so it
    could not fail. Under the old cost-per-unit model 1:3 lost a rupee, 2:7
    lost 1.50, and the error compounded across successive splits. Storing the
    total makes the split arithmetic quantity-only, so cost cannot move.
    """
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    before = sum((x.total_cost for x in lots), ZERO)
    out = apply_split(lots, ratio_from=ratio_from, ratio_to=ratio_to)
    after = sum((x.total_cost for x in out), ZERO)

    assert after == before


def test_repeated_splits_do_not_accumulate_cost_drift():
    """Three successive awkward splits drifted Rs 76 under the old model."""
    lots = [lot("L1", date(2021, 3, 12), "100", "10")]
    for rf, rt in ((1, 3), (1, 7), (1, 11)):
        lots = apply_split(lots, ratio_from=rf, ratio_to=rt)

    assert sum((x.total_cost for x in lots), ZERO) == money("1000")
    assert lots[0].quantity == quantity("23100")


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
    assert [x.total_cost for x in out] == [money("100000"), money("70000")]
    assert [x.cost_per_unit for x in out] == [price("500"), price("700")]


def test_reverse_split_works_too():
    lots = [lot("L1", date(2021, 3, 12), "100", "10")]
    out = apply_split(lots, ratio_from=10, ratio_to=1)

    assert out[0].quantity == quantity("10")
    assert out[0].total_cost == money("1000")
    assert out[0].cost_per_unit == price("100")


def test_bonus_adds_a_new_zero_cost_lot_dated_on_the_ex_date():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    out = apply_bonus(lots, 1, 1, date(2026, 5, 20), new_lot_id="B1")

    assert len(out) == 2
    bonus = [x for x in out if x.lot_id == "B1"][0]
    assert bonus.quantity == quantity("100")
    assert bonus.total_cost == ZERO
    assert bonus.cost_per_unit == ZERO
    assert bonus.acquired_on == date(2026, 5, 20)


def test_bonus_leaves_the_original_lots_untouched():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    out = apply_bonus(lots, 1, 1, date(2026, 5, 20), new_lot_id="B1")

    original = [x for x in out if x.lot_id == "L1"][0]
    assert original.quantity == quantity("100")
    assert original.total_cost == money("100000")
    assert original.acquired_on == date(2021, 3, 12)


def test_bonus_does_not_change_total_cost():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    before = sum((x.total_cost for x in lots), ZERO)
    out = apply_bonus(lots, 1, 2, date(2026, 5, 20), new_lot_id="B1")
    after = sum((x.total_cost for x in out), ZERO)

    assert after == before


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
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    with pytest.raises(ValueError, match="positive"):
        apply_split(lots, ratio_from=0, ratio_to=5)
    with pytest.raises(ValueError, match="positive"):
        apply_bonus(lots, 1, 0, date(2026, 5, 20), new_lot_id="B1")


@pytest.mark.parametrize(
    ("txn_type", "ratio_from", "ratio_to", "expected"),
    [
        (TxnType.SPLIT, 1, 5, Decimal(1) / Decimal(5)),    # 1:5 split
        (TxnType.SPLIT, 10, 1, Decimal(10)),               # 10:1 reverse split
        (TxnType.SPLIT, 1, 2, Decimal("0.5")),
        (TxnType.BONUS, 1, 1, Decimal("0.5")),             # 1:1 bonus
        (TxnType.BONUS, 2, 1, Decimal(2) / Decimal(3)),    # 1 new per 2 held
        (TxnType.BONUS, 1, 4, Decimal(1) / Decimal(5)),    # 4 new per 1 held
    ],
)
def test_price_factor_undoes_the_quantity_change(txn_type, ratio_from, ratio_to, expected):
    assert price_factor(txn_type, ratio_from, ratio_to) == expected


def test_price_factor_rejects_a_non_corporate_action():
    with pytest.raises(ValueError, match="BUY"):
        price_factor(TxnType.BUY, 1, 1)


@pytest.mark.parametrize(("ratio_from", "ratio_to"), [(0, 1), (1, 0), (-1, 2)])
def test_price_factor_rejects_a_non_positive_ratio(ratio_from, ratio_to):
    with pytest.raises(ValueError, match="positive"):
        price_factor(TxnType.SPLIT, ratio_from, ratio_to)
