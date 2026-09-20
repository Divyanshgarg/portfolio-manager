from datetime import date

import pytest

from ledger.domain.enums import TxnType
from ledger.domain.money import ZERO, money, quantity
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


def test_partially_consumed_lot_reports_original_and_remaining():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 3, 12), "240", "1102.40"),
        ev("T2", TxnType.SELL, date(2026, 9, 19), "100", "1542.80"),
    ])

    assert r.lots[0].original_quantity == quantity("240")
    assert r.lots[0].remaining_quantity == quantity("140")
