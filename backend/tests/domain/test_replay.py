from datetime import date
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import settings as hyp_settings
from hypothesis import strategies as st

from ledger.domain.enums import TxnType
from ledger.domain.money import ZERO, money, price, quantity
from ledger.domain.replay import LedgerEvent, effective_events, replay


def ev(txn_id, txn_type, day, qty="0", px="0", **kw):
    return LedgerEvent(
        txn_id=txn_id,
        txn_type=txn_type,
        trade_date=day,
        account_id="ACC1",
        instrument_id="HDFCBANK",
        quantity=quantity(qty),
        price=money(px),
        fees=money(kw.pop("fees", "0")),
        **kw,
    )


def test_a_single_buy_opens_one_lot():
    r = replay([ev("T1", TxnType.BUY, date(2021, 3, 12), "240", "1102.40")])

    assert len(r.positions) == 1
    p = r.positions[0]
    assert p.quantity == quantity("240")
    assert p.cost_basis == money("264576.00")
    assert len(p.lots) == 1


def test_buys_accumulate_and_a_sell_consumes_oldest_first():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 3, 12), "240", "1102.40"),
        ev("T2", TxnType.BUY, date(2023, 8, 8), "180", "1318.60"),
        ev("T3", TxnType.SELL, date(2026, 9, 19), "300", "1542.80"),
    ])

    assert r.positions[0].quantity == quantity("120")
    assert [c.lot_id for c in r.consumptions] == ["T1", "T2"]
    assert r.consumptions[0].quantity == quantity("240")
    assert r.consumptions[1].quantity == quantity("60")


def test_cash_flow_events_do_not_change_quantity():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000"),
        ev("T2", TxnType.DIVIDEND, date(2022, 6, 1), "0", "0"),
        ev("T3", TxnType.FEE, date(2022, 6, 1), "0", "0"),
    ])

    assert r.positions[0].quantity == quantity("100")


def test_as_of_truncates_the_replay():
    events = [
        ev("T1", TxnType.BUY, date(2021, 3, 12), "240", "1102.40"),
        ev("T2", TxnType.BUY, date(2023, 8, 8), "180", "1318.60"),
    ]
    r = replay(events, as_of=date(2022, 1, 1))

    assert r.positions[0].quantity == quantity("240")


def test_split_rescales_the_position():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000"),
        ev("T2", TxnType.SPLIT, date(2024, 1, 1), ratio_from=1, ratio_to=5),
    ])

    assert r.positions[0].quantity == quantity("500")
    assert r.positions[0].cost_basis == money("100000.00")


def test_bonus_adds_zero_cost_units_without_changing_cost_basis():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000"),
        ev("T2", TxnType.BONUS, date(2024, 1, 1), ratio_from=1, ratio_to=1),
    ])

    assert r.positions[0].quantity == quantity("200")
    assert r.positions[0].cost_basis == money("100000.00")


def test_a_reversal_removes_both_itself_and_its_target():
    events = [
        ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000"),
        ev("T2", TxnType.BUY, date(2022, 1, 1), "50", "1200"),
        ev("T3", TxnType.BUY, date(2022, 1, 1), "50", "1200", reverses_txn_id="T2"),
    ]
    assert [e.txn_id for e in effective_events(events)] == ["T1"]


def test_reversing_a_transaction_restores_the_prior_state_exactly():
    before = replay([ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000")])
    after = replay([
        ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000"),
        ev("T2", TxnType.BUY, date(2022, 1, 1), "50", "1200"),
        ev("T3", TxnType.BUY, date(2022, 1, 1), "50", "1200", reverses_txn_id="T2"),
    ])

    assert before.positions == after.positions
    # Defense in depth beyond the brief's own assertion: positions alone would
    # not catch a reversed pair leaking into the lot registry or consumptions
    # list while quantities still happened to net out correctly.
    assert before.lots == after.lots
    assert before.consumptions == after.consumptions


def test_positions_are_separated_by_account_and_instrument():
    events = [
        LedgerEvent("T1", TxnType.BUY, date(2021, 1, 1), "ACC1", "HDFCBANK",
                    quantity("10"), money("100"), ZERO),
        LedgerEvent("T2", TxnType.BUY, date(2021, 1, 1), "ACC2", "HDFCBANK",
                    quantity("20"), money("100"), ZERO),
        LedgerEvent("T3", TxnType.BUY, date(2021, 1, 1), "ACC1", "INFY",
                    quantity("30"), money("100"), ZERO),
    ]
    r = replay(events)

    keys = {(p.account_id, p.instrument_id): p.quantity for p in r.positions}
    assert keys == {
        ("ACC1", "HDFCBANK"): quantity("10"),
        ("ACC2", "HDFCBANK"): quantity("20"),
        ("ACC1", "INFY"): quantity("30"),
    }


def test_fully_closed_positions_are_dropped():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000"),
        ev("T2", TxnType.SELL, date(2026, 3, 12), "100", "1500"),
    ])

    assert r.positions == ()
    assert len(r.consumptions) == 1


def test_events_are_ordered_by_date_regardless_of_input_order():
    r = replay([
        ev("T3", TxnType.SELL, date(2026, 9, 19), "100", "1500"),
        ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000"),
    ])

    assert r.consumptions[0].lot_id == "T1"


def test_selling_more_than_held_at_that_date_raises():
    from ledger.domain.fifo import InsufficientQuantity

    with pytest.raises(InsufficientQuantity):
        replay([
            ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000"),
            ev("T2", TxnType.SELL, date(2026, 3, 12), "150", "1500"),
        ])


def test_replaying_twice_yields_identical_state():
    events = [
        ev("T1", TxnType.BUY, date(2021, 3, 12), "240", "1102.40"),
        ev("T2", TxnType.SELL, date(2026, 9, 19), "100", "1542.80"),
    ]
    assert replay(events) == replay(events)


def test_consumptions_carry_the_id_of_the_sell_that_made_them():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 3, 12), "240", "1102.40"),
        ev("T2", TxnType.SELL, date(2026, 9, 19), "100", "1542.80"),
    ])

    assert all(c.sell_txn_id == "T2" for c in r.consumptions)


def test_lots_include_fully_closed_ones():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000"),
        ev("T2", TxnType.SELL, date(2026, 3, 12), "100", "1500"),
    ])

    assert r.positions == ()          # nothing left open
    assert len(r.lots) == 1           # but the lot is still reported
    assert r.lots[0].original_quantity == quantity("100")
    assert r.lots[0].remaining_quantity == ZERO


def test_lot_total_cost_folds_in_the_purchase_fee():
    r = replay([ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000", fees="500")])

    # 100 units at 1000 plus 500 fees = 100500 total. Computed without any
    # division, so it is exact regardless of how awkward the quantity is.
    assert r.lots[0].total_cost == money("100500.00")


def test_lot_total_cost_is_exact_even_when_it_does_not_divide_by_quantity():
    # 3 units at 1000 plus 1 rupee of fees = 3001.00, not divisible by 3.
    # A per-unit model rounded this to 1000.33 x 3 = 3000.99, losing a paisa
    # at the moment the lot was created.
    r = replay([ev("T1", TxnType.BUY, date(2021, 3, 12), "3", "1000", fees="1")])

    assert r.lots[0].total_cost == money("3001.00")


def test_a_partly_sold_lot_keeps_its_true_original_across_a_split():
    """The original is rescaled by the split factor, not re-read from the book.

    A lot already partly sold is shrunk in the working book, so taking the
    "original" from there records the post-sale remainder instead: bought 150,
    sold 50, split 1:2 reported an original of 200 rather than 300, with the
    cost understated to match.
    """
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 1, 1), "150", "1050.50"),
        ev("T2", TxnType.SELL, date(2022, 1, 1), "50", "1200"),
        ev("T3", TxnType.SPLIT, date(2023, 1, 1), ratio_from=1, ratio_to=2),
    ])
    lot = [x for x in r.lots if x.lot_id == "T1"][0]

    assert lot.original_quantity == quantity("300")
    assert lot.total_cost == money("157575.00")
    assert lot.remaining_quantity == quantity("200")


def test_a_partly_sold_lot_keeps_its_true_original_across_a_bonus():
    """A bonus adds a lot; it must not restate the existing one's original."""
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 1, 1), "150", "1050.50"),
        ev("T2", TxnType.SELL, date(2022, 1, 1), "50", "1200"),
        ev("T3", TxnType.BONUS, date(2023, 1, 1), ratio_from=1, ratio_to=1),
    ])
    original = [x for x in r.lots if x.lot_id == "T1"][0]
    bonus = [x for x in r.lots if x.lot_id == "T3"][0]

    assert original.original_quantity == quantity("150")
    assert original.total_cost == money("157575.00")
    assert bonus.total_cost == ZERO


def test_quantity_is_conserved_across_a_sale_then_a_corporate_action():
    """consumed + remaining must reconcile to the recorded original."""
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 1, 1), "150", "1050.50"),
        ev("T2", TxnType.SELL, date(2022, 1, 1), "50", "1200"),
        ev("T3", TxnType.SPLIT, date(2023, 1, 1), ratio_from=1, ratio_to=2),
    ])
    lot = [x for x in r.lots if x.lot_id == "T1"][0]
    consumed = sum((c.quantity for c in r.consumptions), ZERO)

    # The sale happened pre-split, so its 50 units are 100 post-split units.
    assert consumed * 2 + lot.remaining_quantity == lot.original_quantity


def test_partially_consumed_lot_reports_original_and_remaining():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 3, 12), "240", "1102.40"),
        ev("T2", TxnType.SELL, date(2026, 9, 19), "100", "1542.80"),
    ])

    assert r.lots[0].original_quantity == quantity("240")
    assert r.lots[0].remaining_quantity == quantity("140")


# --- Hardening tests -------------------------------------------------------
#
# The tests below close gaps the brief's own suite left open: each targets an
# invariant the brief states explicitly, in a way the existing tests do not
# actually discriminate against a broken implementation. See task-5-report.md
# for the mutation experiments run against several of these.


def test_same_day_buy_and_sell_apply_in_txn_id_order_not_input_order():
    """The (trade_date, txn_id) sort must drive event application order.

    Both events fall on the same day, fed in reverse of their txn_id order.
    A correct replay still applies T1 (buy) before T2 (sell) because of the
    txn_id tiebreak. Drop that tiebreak and a stable sort keeps the given
    input order, so the sell would be applied first against zero held
    quantity and raise InsufficientQuantity instead of succeeding.
    """
    r = replay([
        ev("T2", TxnType.SELL, date(2024, 1, 1), "40", "1200"),
        ev("T1", TxnType.BUY, date(2024, 1, 1), "100", "1000"),
    ])

    assert r.positions[0].quantity == quantity("60")


def test_as_of_is_inclusive_of_that_exact_date():
    r = replay(
        [ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000")],
        as_of=date(2021, 3, 12),
    )

    assert r.positions[0].quantity == quantity("100")


def test_a_sell_cannot_consume_quantity_from_a_later_buy():
    """Replay must enforce point-in-time state, not lifetime totals.

    200 units are bought across the ledger's lifetime, but only 100 are held
    on the sell's date -- the other 100 arrive later. An implementation that
    checked availability against the ledger's full-lifetime total instead of
    processing strictly in (trade_date, txn_id) order would wrongly let this
    sell through.
    """
    from ledger.domain.fifo import InsufficientQuantity

    with pytest.raises(InsufficientQuantity):
        replay([
            ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000"),
            ev("T2", TxnType.SELL, date(2021, 6, 1), "150", "1500"),
            ev("T3", TxnType.BUY, date(2022, 1, 1), "100", "1000"),
        ])


@pytest.mark.parametrize("txn_type", [
    TxnType.DIVIDEND,
    TxnType.INTEREST,
    TxnType.FEE,
    TxnType.TAX,
    TxnType.CONTRIBUTION,
    TxnType.WITHDRAWAL,
    TxnType.REVALUATION,
])
def test_cash_flow_types_never_change_quantity_or_cost_basis(txn_type):
    # Nonzero qty/price/fees "noise" on the cash-flow event: if it were ever
    # routed into a quantity-moving branch this would show up immediately.
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000"),
        ev("T2", txn_type, date(2022, 6, 1), "999", "42", fees="17"),
    ])

    assert r.positions[0].quantity == quantity("100")
    assert r.positions[0].cost_basis == money("100000.00")


def test_a_lot_closed_before_a_split_keeps_its_pre_split_quantity():
    """Closed lots must not be rescaled by a split that happens after they
    were fully sold -- they keep the figures true at the time they closed."""
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 1, 1), "100", "1000"),
        ev("T2", TxnType.SELL, date(2021, 6, 1), "100", "1200"),
        ev("T3", TxnType.BUY, date(2022, 1, 1), "50", "1000"),
        ev("T4", TxnType.SPLIT, date(2024, 1, 1), ratio_from=1, ratio_to=5),
    ])

    closed = next(lot for lot in r.lots if lot.lot_id == "T1")
    assert closed.original_quantity == quantity("100")
    assert closed.remaining_quantity == ZERO
    assert closed.total_cost == money("100000.00")


def test_a_lot_still_open_at_a_split_is_rescaled_in_the_lot_record():
    """The companion case to the test above, from the same ledger: a lot
    still open when the split happens must be rescaled in `lots` too, not
    only in `positions`. `positions` is derived straight from live book
    state either way, so it cannot tell a correct refresh of the lot
    registry apart from one that was skipped -- only `lots` can.
    """
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 1, 1), "100", "1000"),
        ev("T2", TxnType.SELL, date(2021, 6, 1), "100", "1200"),
        ev("T3", TxnType.BUY, date(2022, 1, 1), "50", "1000"),
        ev("T4", TxnType.SPLIT, date(2024, 1, 1), ratio_from=1, ratio_to=5),
    ])

    reopened = next(lot for lot in r.lots if lot.lot_id == "T3")
    assert reopened.original_quantity == quantity("250")
    assert reopened.remaining_quantity == quantity("250")
    assert reopened.total_cost == money("50000.00")


def test_bonus_adds_a_new_lot_record_with_zero_cost():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000"),
        ev("T2", TxnType.BONUS, date(2024, 1, 1), ratio_from=1, ratio_to=1),
    ])

    lot_ids = {lot.lot_id for lot in r.lots}
    assert lot_ids == {"T1", "T2"}
    bonus_lot = next(lot for lot in r.lots if lot.lot_id == "T2")
    assert bonus_lot.total_cost == ZERO
    assert bonus_lot.original_quantity == quantity("100")
    assert bonus_lot.remaining_quantity == quantity("100")


def test_a_same_day_buy_and_sell_works_in_either_input_order():
    """Transaction ids are uuid4, so an id tiebreak decides this at random.

    Measured before the rank ordering: 52% of same-day buy-then-sell pairs
    raised InsufficientQuantity, which killed the whole rebuild because an
    unscoped recompute replays every instrument in one call.
    """
    buy = ev("zzz-buy", TxnType.BUY, date(2026, 1, 5), "100", "1000")
    sell = ev("aaa-sell", TxnType.SELL, date(2026, 1, 5), "40", "1500")

    for ordering in ([buy, sell], [sell, buy]):
        r = replay(ordering)
        assert r.positions[0].quantity == quantity("60")
        assert r.consumptions[0].quantity == quantity("40")


def test_a_split_on_the_same_day_as_a_buy_applies_to_that_buy():
    """A corporate action ranks after anything that opens a lot."""
    r = replay([
        ev("zzz-split", TxnType.SPLIT, date(2026, 1, 5), ratio_from=1, ratio_to=2),
        ev("aaa-buy", TxnType.BUY, date(2026, 1, 5), "100", "1000"),
    ])

    assert r.positions[0].quantity == quantity("200")
    assert r.lots[0].total_cost == money("100000.00")


def test_a_same_day_sale_still_takes_the_oldest_lot_first():
    """Ranking buys ahead of sells must not disturb FIFO across dates.

    The seller already held stock, so the pre-existing lot is consumed
    whichever order the same-day events arrive in.
    """
    r = replay([
        ev("old", TxnType.BUY, date(2020, 1, 1), "50", "100"),
        ev("zzz-sell", TxnType.SELL, date(2026, 5, 1), "40", "500"),
        ev("aaa-buy", TxnType.BUY, date(2026, 5, 1), "100", "600"),
    ])

    assert r.consumptions[0].lot_id == "old"
    assert r.consumptions[0].cost_basis == money("4000.00")


def test_created_at_breaks_ties_within_a_rank():
    """Two same-day buys order by insertion time, not by random id."""
    from datetime import datetime, timezone

    early = LedgerEvent(
        "zzz", TxnType.BUY, date(2026, 1, 5), "ACC1", "HDFCBANK",
        quantity("10"), money("100"), ZERO,
        created_at=datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc),
    )
    late = LedgerEvent(
        "aaa", TxnType.BUY, date(2026, 1, 5), "ACC1", "HDFCBANK",
        quantity("10"), money("200"), ZERO,
        created_at=datetime(2026, 1, 5, 15, 0, tzinfo=timezone.utc),
    )
    sell = ev("sell", TxnType.SELL, date(2026, 6, 1), "10", "300")

    r = replay([late, early, sell])

    # The 9am lot is consumed, not the alphabetically-first id. This only
    # holds because opened_at reaches match_fifo via LotOpen: ordering events
    # in replay is not enough, since lot selection happens later and compares
    # lots, not events.
    assert r.consumptions[0].lot_id == "zzz"
    assert r.consumptions[0].cost_basis == money("1000.00")


def test_a_same_day_bonus_is_consumed_after_the_buy_it_derives_from():
    """A bonus lot is zero-cost, so consuming it first maximises the gain.

    With the bonus lot undated and the sentinel sorting first, a later sale
    took the bonus lot and realized 150000 instead of the correct 50000.
    """
    from datetime import datetime, timezone

    at = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)
    r = replay([
        LedgerEvent("buy", TxnType.BUY, date(2026, 1, 5), "ACC1", "HDFCBANK",
                    quantity("100"), money("1000"), ZERO, created_at=at),
        LedgerEvent("bon", TxnType.BONUS, date(2026, 1, 5), "ACC1", "HDFCBANK",
                    quantity("0"), money("0"), ZERO, ratio_from=1, ratio_to=1,
                    created_at=datetime(2026, 1, 5, 11, 0, tzinfo=timezone.utc)),
        ev("sell", TxnType.SELL, date(2026, 6, 1), "100", "1500"),
    ])

    c = r.consumptions[0]
    assert c.lot_id == "buy"
    assert c.cost_basis == money("100000.00")
    assert c.realized_gain == money("50000.00")


@hyp_settings(max_examples=200)
@given(
    qty=st.integers(min_value=1, max_value=100_000),
    px=st.integers(min_value=1, max_value=100_000),
    fee=st.integers(min_value=0, max_value=10_000),
)
def test_a_buys_lot_cost_exactly_matches_quantity_times_price_plus_fees(qty, px, fee):
    """Generalizes the two hardcoded exactness examples across the input
    space. No per-unit division ever happens when a lot is opened, so this
    must hold exactly -- never off by a paisa -- for any quantity/price/fee
    combination, not just the two the brief spells out by hand.
    """
    r = replay([ev("T1", TxnType.BUY, date(2021, 1, 1), str(qty), str(px), fees=str(fee))])

    assert r.lots[0].total_cost == money(qty * px + fee)


def test_a_partly_sold_lot_reports_remaining_cost_separately_from_acquisition_cost():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 1, 1), "3", "1000", fees="1"),
        ev("T2", TxnType.SELL, date(2022, 1, 1), "1", "2000"),
    ])
    lot = r.lots[0]

    assert lot.total_cost == money("3001.00")       # what the lot cost to buy
    assert lot.remaining_cost == money("2000.67")   # 3001.00 less 1000.33 consumed


def test_remaining_cost_is_not_remaining_quantity_times_unit_cost():
    """The proportional formula drifts: 2 x 1000.3333 = 2000.6666.

    FIFO subtracts the exact consumed amount, so the remaining cost is
    2000.67, and it must agree with the position's cost basis.
    """
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 1, 1), "3", "1000", fees="1"),
        ev("T2", TxnType.SELL, date(2022, 1, 1), "1", "2000"),
    ])
    lot = r.lots[0]
    proportional = lot.remaining_quantity * price(lot.total_cost / lot.original_quantity)

    assert proportional == Decimal("2000.66660000")
    assert lot.remaining_cost != proportional
    assert lot.remaining_cost == r.positions[0].cost_basis


def test_a_fully_sold_lot_has_no_remaining_cost():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 1, 1), "3", "1000", fees="1"),
        ev("T2", TxnType.SELL, date(2022, 1, 1), "3", "2000"),
    ])

    assert r.lots[0].total_cost == money("3001.00")
    assert r.lots[0].remaining_cost == ZERO


def test_a_split_leaves_remaining_cost_unchanged():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 1, 1), "100", "1000"),
        ev("T2", TxnType.SPLIT, date(2024, 1, 1), ratio_from=1, ratio_to=2),
    ])

    assert r.lots[0].remaining_quantity == quantity("200")
    assert r.lots[0].remaining_cost == money("100000.00")


def test_two_partial_sells_pin_the_exact_fifo_remaining_cost_not_a_rounded_proportion():
    """A lot survives two partial sells rather than one, so a formula that
    recomputes remaining_cost as a single rounded proportion of the ORIGINAL
    total (remaining_quantity x cost_per_unit, rounded to 2dp) diverges from
    FIFO's incremental exact subtraction by a paisa -- something the single-sell
    case above cannot reveal, because those numbers happen to round the same way.
    """
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 1, 1), "7", "1000.01", fees="1"),
        ev("T2", TxnType.SELL, date(2022, 1, 1), "2", "2000"),
        ev("T3", TxnType.SELL, date(2023, 1, 1), "3", "2000"),
    ])
    lot = r.lots[0]
    # 7 x 1000.01 + 1 fee = 7001.07 total. FIFO subtracts each sell's own
    # exact share off the lot's running total: 7001.07 x 2/7 = 2000.31
    # consumed, leaving 5000.76; then 5000.76 x 3/5 = 3000.46 consumed,
    # leaving 2000.30 exactly. The rounded proportional formula instead takes
    # 2 x price(7001.07 / 7) = 2 x 1000.1529 = 2000.3058 -> rounds to 2000.31.
    proportional = money(lot.remaining_quantity * price(lot.total_cost / lot.original_quantity))

    assert proportional == money("2000.31")
    assert lot.remaining_cost != proportional
    assert lot.remaining_cost == money("2000.30")
    assert lot.remaining_cost == r.positions[0].cost_basis
