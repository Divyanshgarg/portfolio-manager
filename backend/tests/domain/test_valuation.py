from datetime import date, timedelta
from decimal import Decimal

import pytest

from ledger.domain.enums import TxnType
from ledger.domain.money import money, price, quantity
from ledger.domain.replay import LedgerEvent, Position, replay
from ledger.domain.valuation import (
    STALE_AFTER_DAYS,
    PriceAdjustment,
    PricePoint,
    adjustments_from_events,
    carried_factor,
    summarize,
    value_position,
    value_positions,
)

FRIDAY = date(2026, 9, 18)


def ev(txn_id, txn_type, day, qty="0", px="0", fees="0", **kw):
    return LedgerEvent(
        txn_id=txn_id, txn_type=txn_type, trade_date=day,
        account_id="ACC1", instrument_id="HDFCBANK",
        quantity=quantity(qty), price=money(px), fees=money(fees), **kw,
    )


def position(qty="120", cost="158244.00", instrument_id="HDFCBANK"):
    return Position(account_id="ACC1", instrument_id=instrument_id,
                    quantity=quantity(qty), cost_basis=money(cost))


def prices(table):
    """A lookup over {instrument_id: {date: close}}: latest on or before the date."""
    def lookup(instrument_id, on):
        dated = [d for d in table.get(instrument_id, {}) if d <= on]
        if not dated:
            return None
        latest = max(dated)
        return PricePoint(latest, price(table[instrument_id][latest]))
    return lookup


def test_market_value_is_quantity_times_price_and_gain_is_value_less_cost():
    v = value_position(position(), PricePoint(date(2024, 9, 18), price("1694.80")), date(2024, 9, 18))

    assert v.market_value == money("203376.00")
    assert v.unrealized_gain == money("45132.00")
    assert v.price == price("1694.80")
    assert v.price_date == date(2024, 9, 18)
    assert v.stale is False


def test_market_value_is_rounded_to_paise_half_up():
    """market_value must be money() (2dp), never price() (4dp).

    3 x 10.0005 = 30.0015, which rounds half-up to paise as 30.00. Rounded to
    4dp instead (price()'s precision) it would stay 30.0015 -- a value that
    would reach the wire as "30.0015" against a column typed Numeric(18, 2).
    """
    v = value_position(position(qty="3"), PricePoint(FRIDAY, price("10.0005")), FRIDAY)

    assert v.market_value == money("30.00")
    assert str(v.market_value) == "30.00"


def test_a_friday_price_values_the_weekend_and_says_how_old_it_is():
    sunday = date(2026, 9, 20)
    [v] = value_positions([position()], prices({"HDFCBANK": {FRIDAY: "731.00"}}), sunday)

    assert v.price_date == FRIDAY
    assert v.market_value == money("87720.00")
    assert v.stale is False


@pytest.mark.parametrize("age_in_days, stale", [(5, False), (6, True)])
def test_a_price_is_stale_only_when_more_than_five_days_old(age_in_days, stale):
    as_of = FRIDAY + timedelta(days=age_in_days)
    v = value_position(position(), PricePoint(FRIDAY, price("731.00")), as_of)

    assert v.stale is stale


def test_the_stale_threshold_is_five_days():
    assert STALE_AFTER_DAYS == 5


def test_a_missing_price_keeps_the_holding_with_its_quantity_and_cost():
    [v] = value_positions([position()], prices({}), FRIDAY)

    assert v.quantity == quantity("120")
    assert v.cost_basis == money("158244.00")
    assert (v.price, v.price_date, v.market_value, v.unrealized_gain) == (None, None, None, None)
    assert v.stale is False


def test_there_is_no_price_before_the_first_one():
    [v] = value_positions([position()], prices({"HDFCBANK": {FRIDAY: "731.00"}}), date(2026, 9, 17))

    assert v.market_value is None


def test_a_price_dated_after_the_valuation_date_is_refused():
    """A lookup that leaks a future price into a past valuation is a bug."""
    with pytest.raises(ValueError, match="after"):
        value_position(position(), PricePoint(date(2026, 9, 19), price("740.00")), FRIDAY)


def test_a_partly_sold_lot_is_valued_against_its_exact_remaining_cost():
    """Remaining cost is 2000.67. The proportional formula would say 2000.6666."""
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 1, 1), "3", "1000", fees="1"),
        ev("T2", TxnType.SELL, date(2022, 1, 1), "1", "2000"),
    ])

    [v] = value_positions(r.positions, prices({"HDFCBANK": {date(2022, 1, 1): "1500"}}), date(2022, 1, 1))

    assert v.cost_basis == money("2000.67")
    assert v.market_value == money("3000.00")
    assert v.unrealized_gain == money("999.33")


def test_a_pre_bonus_holding_is_valued_at_its_as_traded_price_not_halved():
    """Guards the Phase 2a spec §2 directly.

    The ledger doubles the units on the bonus's ex-date. The price store
    holds NSE's as-traded closes: 1694.80 on 18-Sep-2024, before the bonus,
    and 731.00 on 18-Sep-2026, after it. Yahoo's close for 18-Sep-2024 is
    847.40, back-adjusted for that same bonus. Valued with it, the holding
    would read at half its true worth, because the bonus would be counted
    once in the quantity and again in the price.
    """
    events = [
        ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1102.40"),
        ev("T2", TxnType.BONUS, date(2025, 8, 26), ratio_from=1, ratio_to=1),
    ]
    as_traded = prices({"HDFCBANK": {date(2024, 9, 18): "1694.80", FRIDAY: "731.00"}})

    before = replay(events, as_of=date(2024, 9, 18)).positions
    [pre] = value_positions(before, as_traded, date(2024, 9, 18))
    assert pre.quantity == quantity("100")
    assert pre.market_value == money("169480.00")
    yahoo_adjusted = money(pre.quantity * price("847.40"))
    assert pre.market_value == 2 * yahoo_adjusted   # the adjusted price would halve it

    after = replay(events, as_of=FRIDAY).positions
    [post] = value_positions(after, as_traded, FRIDAY)
    assert post.quantity == quantity("200")
    assert post.market_value == money("146200.00")
    assert post.cost_basis == money("110240.00")    # a bonus adds units, never cost


def test_value_positions_returns_one_value_per_position_in_order():
    positions = [position(instrument_id="B"), position(instrument_id="A")]

    values = value_positions(positions, prices({"A": {FRIDAY: "10"}}), FRIDAY)

    assert [v.instrument_id for v in values] == ["B", "A"]
    assert values[0].market_value is None
    assert values[1].market_value == money("1200.00")


def test_a_summary_values_priced_holdings_and_counts_the_rest():
    positions = [
        position("120", "80000.00", "PRICED"),
        position("10", "10000.00", "UNPRICED"),
        position("10", "900.00", "STALE"),
    ]
    lookup = prices({"PRICED": {FRIDAY: "731.00"}, "STALE": {date(2026, 9, 10): "100"}})

    total = summarize(value_positions(positions, lookup, FRIDAY), FRIDAY)

    assert total.as_of == FRIDAY
    assert total.market_value == money("88720.00")      # 87720.00 + 1000.00; UNPRICED excluded
    assert total.cost_basis == money("90900.00")        # every position
    assert total.unrealized_gain == money("7820.00")    # 7720.00 + 100.00, priced positions only
    assert (total.positions, total.unpriced, total.stale) == (3, 1, 1)
    assert str(total.market_value) == "88720.00"


def test_a_summary_s_stale_count_is_not_the_unpriced_count():
    """The fixture above has unpriced == stale == 1, which hides a mix-up

    between the two counts. Here they differ: two unpriced positions and
    only one stale one.
    """
    positions = [
        position("10", "1000.00", "UNPRICED1"),
        position("10", "1000.00", "UNPRICED2"),
        position("10", "900.00", "STALE"),
    ]
    lookup = prices({"STALE": {date(2026, 9, 10): "100"}})

    total = summarize(value_positions(positions, lookup, FRIDAY), FRIDAY)

    assert (total.unpriced, total.stale) == (2, 1)


def test_an_empty_portfolio_summarizes_to_zero():
    total = summarize((), FRIDAY)

    assert (total.market_value, total.cost_basis, total.unrealized_gain) == (
        money("0"), money("0"), money("0"),
    )
    assert total.positions == 0
    assert str(total.market_value) == str(total.cost_basis) == str(total.unrealized_gain) == "0.00"


EX = date(2025, 8, 26)          # HDFC Bank 1:1 bonus ex-date
BEFORE, AFTER = date(2025, 8, 25), date(2025, 8, 27)
HALF = PriceAdjustment(EX, Decimal("0.5"))


def hdfc(qty="240", cost="198000.00"):
    return Position(account_id="ACC1", instrument_id="HDFCBANK",
                    quantity=Decimal(qty), cost_basis=Decimal(cost))


def event(txn_id, txn_type, day, ratio=(None, None), instrument="HDFCBANK",
          account="ACC1", reverses=None):
    return LedgerEvent(txn_id=txn_id, txn_type=txn_type, trade_date=day,
                       account_id=account, instrument_id=instrument,
                       quantity=Decimal("0"), price=Decimal("0"),
                       ratio_from=ratio[0], ratio_to=ratio[1], reverses_txn_id=reverses)


def test_a_price_carried_across_a_bonus_is_scaled_and_flagged():
    v = value_position(hdfc(), PricePoint(BEFORE, Decimal("1960.00")), EX, (HALF,))

    assert v.price == Decimal("980.0000")
    assert v.market_value == Decimal("235200.00")
    assert v.unrealized_gain == Decimal("37200.00")
    assert v.stale is True
    assert v.price_adjusted is True
    assert v.price_date == BEFORE      # the date of the close actually used


def test_a_price_dated_on_the_ex_date_is_never_scaled():
    v = value_position(hdfc(), PricePoint(EX, Decimal("985.50")), EX, (HALF,))

    assert v.price == Decimal("985.5000")
    assert v.market_value == Decimal("236520.00")
    assert v.stale is False
    assert v.price_adjusted is False


def test_an_action_after_the_valuation_date_is_ignored():
    v = value_position(hdfc("120", "198000.00"), PricePoint(BEFORE, Decimal("1960.00")),
                       BEFORE, (HALF,))

    assert v.price == Decimal("1960.0000")
    assert v.price_adjusted is False


def test_two_actions_between_price_and_valuation_compound():
    actions = (PriceAdjustment(date(2025, 8, 26), Decimal("0.5")),
               PriceAdjustment(date(2025, 8, 27), Decimal("0.5")))

    assert carried_factor(actions, BEFORE, AFTER) == Decimal("0.25")
    assert carried_factor(actions, EX, AFTER) == Decimal("0.5")   # only the 27th applies
    assert carried_factor(actions, AFTER, AFTER) is None
    assert carried_factor((), BEFORE, AFTER) is None


def test_market_value_uses_the_unrounded_scaled_price():
    """1/3 of 100.00 is 33.3333...; 300 units must be worth 10000.00, not 9999.99."""
    third = PriceAdjustment(EX, Decimal(1) / Decimal(3))
    v = value_position(hdfc("300", "9000.00"), PricePoint(BEFORE, Decimal("100.00")), EX, (third,))

    assert v.price == Decimal("33.3333")
    assert v.market_value == Decimal("10000.00")


def test_an_unadjusted_price_is_not_flagged_and_keeps_the_age_rule():
    v = value_position(hdfc(), PricePoint(date(2025, 8, 1), Decimal("1000.00")), EX, ())

    assert v.price_adjusted is False
    assert v.stale is True     # 25 days old, older than STALE_AFTER_DAYS


def test_value_positions_applies_each_instruments_own_adjustments():
    infy = Position(account_id="ACC1", instrument_id="INFY",
                    quantity=Decimal("10"), cost_basis=Decimal("10000.00"))
    lookup = lambda _id, _on: PricePoint(BEFORE, Decimal("100.00"))  # noqa: E731

    values = value_positions([hdfc(), infy], lookup, EX, {"HDFCBANK": (HALF,)})

    assert [v.price_adjusted for v in values] == [True, False]
    assert values[1].price == Decimal("100.0000")


def test_summarize_counts_adjusted_positions():
    values = [value_position(hdfc(), PricePoint(BEFORE, Decimal("1960.00")), EX, (HALF,)),
              value_position(hdfc(), PricePoint(EX, Decimal("985.50")), EX, (HALF,)),
              # Stale by age alone: old, but carried across no action.
              value_position(hdfc(), PricePoint(date(2025, 8, 1), Decimal("1000.00")), EX, ())]

    total = summarize(values, EX)

    assert total.adjusted == 1   # not 2: a merely old price is not an adjusted one
    assert total.stale == 2


def test_adjustments_come_from_splits_and_bonuses_only_sorted_by_ex_date():
    events = [
        event("b", TxnType.BONUS, date(2025, 8, 26), (1, 1)),
        event("s", TxnType.SPLIT, date(2019, 9, 19), (1, 2)),
        event("x", TxnType.BUY, date(2018, 1, 1)),
        event("i", TxnType.BONUS, date(2018, 9, 4), (1, 1), instrument="INFY"),
    ]

    found = adjustments_from_events(events)

    assert found == {
        "HDFCBANK": (PriceAdjustment(date(2019, 9, 19), Decimal("0.5")),
                     PriceAdjustment(date(2025, 8, 26), Decimal("0.5"))),
        "INFY": (PriceAdjustment(date(2018, 9, 4), Decimal("0.5")),),
    }


def test_a_reversed_bonus_is_not_an_adjustment():
    events = [
        event("b", TxnType.BONUS, EX, (1, 1)),
        event("r", TxnType.BONUS, EX, (1, 1), reverses="b"),
    ]

    assert adjustments_from_events(events) == {}


def test_the_same_action_booked_in_two_accounts_counts_once():
    events = [event("a", TxnType.BONUS, EX, (1, 1), account="ACC1"),
              event("b", TxnType.BONUS, EX, (1, 1), account="ACC2")]

    assert adjustments_from_events(events) == {"HDFCBANK": (HALF,)}
