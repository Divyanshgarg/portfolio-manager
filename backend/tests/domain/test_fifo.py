from datetime import date, timedelta
from decimal import Decimal

import pytest

from ledger.domain.fifo import (
    InsufficientQuantity,
    LotOpen,
    match_fifo,
)
from ledger.domain.money import ZERO, money, quantity


def lot(lot_id, acquired, qty, cost):
    return LotOpen(
        lot_id=lot_id,
        acquired_on=acquired,
        quantity=quantity(qty),
        cost_per_unit=money(cost),
    )


def test_single_lot_fully_consumed():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    r = match_fifo(lots, quantity("100"), money("1500"), date(2026, 3, 12))

    assert len(r.consumptions) == 1
    c = r.consumptions[0]
    assert c.lot_id == "L1"
    assert c.quantity == quantity("100")
    assert c.cost_basis == money("100000")
    assert c.proceeds == money("150000")
    assert c.realized_gain == money("50000")
    assert r.remaining_lots == ()


def test_partial_consumption_leaves_a_shortened_lot():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    r = match_fifo(lots, quantity("40"), money("1500"), date(2026, 3, 12))

    assert r.consumptions[0].quantity == quantity("40")
    assert r.consumptions[0].cost_basis == money("40000")
    assert len(r.remaining_lots) == 1
    assert r.remaining_lots[0].lot_id == "L1"
    assert r.remaining_lots[0].quantity == quantity("60")
    assert r.remaining_lots[0].cost_per_unit == money("1000")


def test_consumes_oldest_first_across_lots():
    lots = [
        lot("NEW", date(2026, 4, 22), "220", "1457.80"),
        lot("OLD", date(2021, 3, 12), "240", "1102.40"),
        lot("MID", date(2023, 8, 8), "180", "1318.60"),
    ]
    r = match_fifo(lots, quantity("300"), money("1542.80"), date(2026, 9, 19))

    assert [c.lot_id for c in r.consumptions] == ["OLD", "MID"]
    assert r.consumptions[0].quantity == quantity("240")
    assert r.consumptions[1].quantity == quantity("60")
    # NEW untouched, MID shortened
    remaining = {x.lot_id: x.quantity for x in r.remaining_lots}
    assert remaining == {"MID": quantity("120"), "NEW": quantity("220")}


def test_holding_days_measured_from_each_lot_not_the_sale():
    lots = [
        lot("OLD", date(2021, 3, 12), "10", "100"),
        lot("NEW", date(2026, 4, 22), "10", "100"),
    ]
    r = match_fifo(lots, quantity("20"), money("150"), date(2026, 9, 19))

    assert r.consumptions[0].holding_days == (date(2026, 9, 19) - date(2021, 3, 12)).days
    assert r.consumptions[1].holding_days == (date(2026, 9, 19) - date(2026, 4, 22)).days


def test_selling_more_than_held_raises():
    lots = [lot("L1", date(2021, 3, 12), "50", "1000")]
    with pytest.raises(InsufficientQuantity, match="50"):
        match_fifo(lots, quantity("80"), money("1500"), date(2026, 3, 12))


def test_a_loss_is_reported_as_a_negative_gain():
    lots = [lot("L1", date(2024, 2, 3), "90", "3086.40")]
    r = match_fifo(lots, quantity("90"), money("2942.10"), date(2026, 6, 14))

    assert r.consumptions[0].realized_gain == money("-12987.00")


def test_fees_reduce_proceeds_and_allocate_across_lots_without_losing_a_paisa():
    lots = [
        lot("A", date(2021, 1, 1), "1", "100"),
        lot("B", date(2022, 1, 1), "1", "100"),
        lot("C", date(2023, 1, 1), "1", "100"),
    ]
    # 3 units at 100.00 = 300.00 gross, less 1.00 fees = 299.00 net.
    # 299.00 / 3 does not divide evenly; the residual must still reconcile.
    r = match_fifo(lots, quantity("3"), money("100"), date(2026, 1, 1), fees=money("1"))

    assert sum((c.proceeds for c in r.consumptions), ZERO) == money("299.00")


def test_zero_quantity_sale_is_rejected():
    lots = [lot("L1", date(2021, 3, 12), "50", "1000")]
    with pytest.raises(ValueError, match="positive"):
        match_fifo(lots, quantity("0"), money("1500"), date(2026, 3, 12))


def test_inputs_are_not_mutated():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    match_fifo(lots, quantity("40"), money("1500"), date(2026, 3, 12))
    assert lots[0].quantity == quantity("100")


def test_total_cost_is_conserved_across_a_partial_sale():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    r = match_fifo(lots, quantity("40"), money("1500"), date(2026, 3, 12))

    consumed = sum((c.cost_basis for c in r.consumptions), ZERO)
    left = sum((x.quantity * x.cost_per_unit for x in r.remaining_lots), ZERO)
    assert consumed + left == money("100000")


from hypothesis import given, settings as hyp_settings
from hypothesis import strategies as st


@hyp_settings(max_examples=200)
@given(
    qtys=st.lists(st.integers(min_value=1, max_value=10_000), min_size=1, max_size=8),
    sell_units=st.integers(min_value=1, max_value=80_000),
    unit_price=st.integers(min_value=1, max_value=100_000),
)
def test_quantity_is_conserved_for_any_split_of_lots(qtys, sell_units, unit_price):
    lots = [
        lot(f"L{i}", date(2020, 1, 1) + timedelta(days=i * 30), q, "100")
        for i, q in enumerate(qtys)
    ]
    held = sum(quantity(q) for q in qtys)
    want = quantity(min(sell_units, int(held)))
    if want <= ZERO:
        return

    r = match_fifo(lots, want, money(unit_price), date(2026, 9, 19))

    consumed = sum((c.quantity for c in r.consumptions), ZERO)
    left = sum((x.quantity for x in r.remaining_lots), ZERO)
    assert consumed == want
    assert consumed + left == held
