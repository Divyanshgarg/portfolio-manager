from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import settings as hyp_settings
from hypothesis import strategies as st

from ledger.domain.fifo import (
    InsufficientQuantity,
    LotOpen,
    match_fifo,
)
from ledger.domain.money import ZERO, money, price, quantity


def lot(lot_id, acquired, qty, cost):
    """Build a lot from a per-unit cost, which is how trades are quoted.

    The lot stores the resulting TOTAL, since that is the invariant a split
    must preserve.
    """
    return LotOpen(
        lot_id=lot_id,
        acquired_on=acquired,
        quantity=quantity(qty),
        total_cost=money(Decimal(str(qty)) * Decimal(str(cost))),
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
    assert r.remaining_lots[0].total_cost == money("60000")
    assert r.remaining_lots[0].cost_per_unit == price("1000")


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


def test_every_consumption_reports_gain_consistent_with_its_own_proceeds():
    """Guards the residual-absorbing lot specifically.

    The final consumption has its proceeds adjusted to absorb the rounding
    residual. If realized_gain were computed before that adjustment and left
    stale, only the last element would be wrong -- by a paisa, on a real tax
    return. Mutation testing confirmed the suite could not detect this.
    """
    lots = [
        lot("A", date(2021, 1, 1), "1", "100"),
        lot("B", date(2022, 1, 1), "1", "100"),
        lot("C", date(2023, 1, 1), "1", "100"),
    ]
    r = match_fifo(lots, quantity("3"), money("100"), date(2026, 1, 1), fees=money("1"))

    for c in r.consumptions:
        assert c.realized_gain == money(c.proceeds - c.cost_basis), f"lot {c.lot_id}"

    last = r.consumptions[-1]
    assert last.realized_gain == money(last.proceeds - last.cost_basis)


def test_open_time_outranks_lot_id_for_same_date_lots():
    """Lot ids are uuid4 in production, so the id tiebreak alone is random.

    Two lots bought on one day must be consumed in the order they were
    actually opened, because that choice decides the realized gain.
    """
    from datetime import datetime, timezone

    day = date(2022, 5, 10)
    late = LotOpen("aaa", day, quantity("10"), money("2000"),
                   opened_at=datetime(2022, 5, 10, 15, 0, tzinfo=timezone.utc))
    early = LotOpen("zzz", day, quantity("10"), money("1000"),
                    opened_at=datetime(2022, 5, 10, 9, 0, tzinfo=timezone.utc))

    r = match_fifo([late, early], quantity("10"), money("300"), date(2026, 1, 1))

    assert r.consumptions[0].lot_id == "zzz"
    assert r.consumptions[0].cost_basis == money("1000.00")


def test_an_undated_lot_sorts_after_a_dated_one_on_the_same_date():
    """An undated lot has no claim to being the earliest of its date.

    A datetime.min sentinel gave it one unconditionally, so lot_id never got
    a say and an undated lot always jumped ahead.
    """
    from datetime import datetime, timezone

    day = date(2022, 5, 10)
    dated = LotOpen("aaa", day, quantity("10"), money("2000"),
                    opened_at=datetime(2022, 5, 10, 15, 0, tzinfo=timezone.utc))
    undated = LotOpen("zzz", day, quantity("10"), money("1000"))

    r = match_fifo([undated, dated], quantity("10"), money("300"), date(2026, 1, 1))

    assert r.consumptions[0].lot_id == "aaa"
    assert r.consumptions[0].cost_basis == money("2000.00")


def test_same_date_lots_consume_by_lot_id_whatever_the_input_order():
    """The (acquired_on, lot_id) sort makes same-day lots deterministic.

    Without the lot_id tiebreak, consumption order follows input order, so the
    same portfolio could report different cost bases on different runs.
    Mutation testing confirmed the suite could not detect this.
    """
    day = date(2022, 5, 10)
    a = lot("A1", day, "10", "100")
    b = lot("B2", day, "10", "200")
    c = lot("C3", day, "10", "300")

    for ordering in ([a, b, c], [c, b, a], [b, a, c], [c, a, b]):
        r = match_fifo(ordering, quantity("15"), money("500"), date(2026, 1, 1))
        assert [x.lot_id for x in r.consumptions] == ["A1", "B2"]
        assert r.consumptions[0].quantity == quantity("10")
        assert r.consumptions[1].quantity == quantity("5")


def test_total_cost_is_conserved_across_a_partial_sale():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    r = match_fifo(lots, quantity("40"), money("1500"), date(2026, 3, 12))

    consumed = sum((c.cost_basis for c in r.consumptions), ZERO)
    left = sum((x.total_cost for x in r.remaining_lots), ZERO)
    assert consumed + left == money("100000")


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
