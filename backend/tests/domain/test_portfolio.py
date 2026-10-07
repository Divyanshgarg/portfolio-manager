from datetime import date
from decimal import Decimal

from ledger.domain.portfolio import ClassWeight, allocation, pct, priced_cost
from ledger.domain.valuation import PositionValue

DAY = date(2026, 9, 18)


def value(instrument_id, cost, market=None):
    market = None if market is None else Decimal(market)
    return PositionValue(
        account_id="ACC1", instrument_id=instrument_id, quantity=Decimal("1"),
        cost_basis=Decimal(cost), price=market, price_date=DAY if market else None,
        market_value=market,
        unrealized_gain=None if market is None else market - Decimal(cost),
        stale=False,
    )


def test_pct_rounds_half_up_to_two_places():
    assert pct(Decimal("1"), Decimal("3")) == Decimal("33.33")
    assert pct(Decimal("2"), Decimal("3")) == Decimal("66.67")
    assert pct(Decimal("3614.00"), Decimal("80000.00")) == Decimal("4.52")   # 4.5175
    assert pct(Decimal("-1300.00"), Decimal("70000.00")) == Decimal("-1.86")


def test_pct_rounds_an_exact_half_up_not_to_even():
    assert pct(Decimal("1"), Decimal("800")) == Decimal("0.13")    # 0.125; half-even gives 0.12


def test_pct_of_zero_is_none_not_an_error():
    assert pct(Decimal("5"), Decimal("0")) is None
    assert pct(Decimal("0"), Decimal("0.00")) is None


def test_priced_cost_leaves_out_unpriced_positions():
    values = [value("A", "70000.00", "71300.00"), value("B", "10000.00")]

    assert priced_cost(values) == Decimal("70000.00")


def test_allocation_groups_priced_value_by_class_largest_first():
    values = [value("HDFC", "70000.00", "73100.00"), value("INFY", "10000.00", "10514.00"),
              value("GOLD", "5000.00", "5200.00"), value("UNPRICED", "1.00")]
    classes = {"HDFC": "EQUITY", "INFY": "EQUITY", "GOLD": "GOLD", "UNPRICED": "DEBT"}

    assert allocation(values, classes) == (
        ClassWeight("EQUITY", Decimal("83614.00"), Decimal("94.15")),
        ClassWeight("GOLD", Decimal("5200.00"), Decimal("5.85")),
    )


def test_allocation_breaks_ties_by_class_name():
    # The alphabetically-later class comes first, so only the tie-break key
    # (not input order) can put DEBT before GOLD.
    values = [value("A", "1.00", "50.00"), value("B", "1.00", "50.00")]

    result = allocation(values, {"A": "GOLD", "B": "DEBT"})

    assert [w.asset_class for w in result] == ["DEBT", "GOLD"]


def test_allocation_of_nothing_priced_is_empty():
    assert allocation([value("A", "1.00")], {"A": "EQUITY"}) == ()
