from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from typer.testing import CliRunner

from ledger import cli
from ledger.domain.enums import TxnType
from ledger.domain.valuation import PricePoint
from ledger.models import DailyValuation, Instrument
from ledger.repositories.prices import PriceRepository
from ledger.services.ledger_service import LedgerService
from ledger.services.valuation import PriceIndex, ValuationService

THURSDAY, FRIDAY, SATURDAY, SUNDAY = (date(2026, 9, d) for d in (17, 18, 19, 20))


def book(session, txn_type, day, qty, px, instrument_id="HDFCBANK"):
    LedgerService(session).book(
        account_id="ACC1", instrument_id=instrument_id, txn_type=txn_type,
        trade_date=day, quantity=Decimal(qty), price=Decimal(px),
    )


def price(session, day, close, instrument_id="HDFCBANK"):
    PriceRepository(session).upsert(instrument_id, day, Decimal(close), "nse-udiff")


def rows(session):
    """By column, not entity: see the task notes on the identity map."""
    return session.execute(
        select(DailyValuation.valuation_date, DailyValuation.instrument_id,
               DailyValuation.price_date, DailyValuation.market_value,
               DailyValuation.cost_basis)
        .order_by(DailyValuation.valuation_date, DailyValuation.instrument_id)
    ).all()


def test_the_in_memory_index_agrees_with_the_database_on_every_date(seeded):
    for day, close in ((10, "700.00"), (11, "705.00"), (15, "713.00"), (18, "731.00")):
        price(seeded, date(2026, 9, day), close)
    seeded.commit()
    repo = PriceRepository(seeded)
    index = PriceIndex(repo.up_to(["HDFCBANK"], date(2026, 9, 30)))

    for n in range(25):
        day = date(2026, 9, 5) + timedelta(days=n)
        stored = repo.latest_on_or_before("HDFCBANK", day)
        expected = None if stored is None else PricePoint(stored.price_date, stored.close)
        assert index.lookup("HDFCBANK", day) == expected, day
    assert index.lookup("UNKNOWN", FRIDAY) is None


def test_value_as_of_values_the_ledger_at_the_latest_as_traded_price(seeded):
    book(seeded, TxnType.BUY, date(2026, 9, 1), "100", "700.00")
    price(seeded, FRIDAY, "731.00")
    seeded.commit()

    [v] = ValuationService(seeded).value_as_of(SUNDAY)

    assert v.price_date == FRIDAY
    assert v.market_value == Decimal("73100.00")
    assert v.cost_basis == Decimal("70000.00")
    assert v.unrealized_gain == Decimal("3100.00")


def test_value_as_of_replays_the_ledger_as_of_that_date(seeded):
    book(seeded, TxnType.BUY, date(2026, 9, 1), "100", "700.00")
    book(seeded, TxnType.SELL, SATURDAY, "40", "735.00")
    price(seeded, FRIDAY, "731.00")
    seeded.commit()
    svc = ValuationService(seeded)

    assert svc.value_as_of(FRIDAY)[0].quantity == Decimal("100.0000")
    assert svc.value_as_of(SUNDAY)[0].quantity == Decimal("60.0000")


def test_rebuild_writes_every_calendar_day_carrying_fridays_price_over_the_weekend(seeded):
    book(seeded, TxnType.BUY, THURSDAY, "100", "700.00")
    price(seeded, THURSDAY, "713.00")
    price(seeded, FRIDAY, "731.00")
    seeded.commit()

    report = ValuationService(seeded).rebuild_daily(start=THURSDAY, end=SUNDAY)
    seeded.commit()

    assert (report.days, report.rows) == (4, 4)
    assert [(r.valuation_date, r.price_date, r.market_value) for r in rows(seeded)] == [
        (THURSDAY, THURSDAY, Decimal("71300.00")),
        (FRIDAY, FRIDAY, Decimal("73100.00")),
        (SATURDAY, FRIDAY, Decimal("73100.00")),
        (SUNDAY, FRIDAY, Decimal("73100.00")),
    ]


def test_rebuild_replaces_its_range_and_nothing_outside_it(seeded):
    book(seeded, TxnType.BUY, THURSDAY, "100", "700.00")
    price(seeded, THURSDAY, "713.00")
    price(seeded, FRIDAY, "731.00")
    seeded.commit()
    svc = ValuationService(seeded)
    svc.rebuild_daily(start=THURSDAY, end=SUNDAY)
    seeded.commit()

    price(seeded, FRIDAY, "740.00")    # e.g. a corrected close, fetched later
    seeded.commit()
    svc.rebuild_daily(start=FRIDAY, end=SATURDAY)
    seeded.commit()

    # THURSDAY is before the second rebuild's start and SUNDAY is after its
    # end: both sit outside [FRIDAY, SATURDAY] and must survive untouched,
    # even though SUNDAY's carried-forward price is now stale relative to
    # the correction -- it simply has not been rebuilt yet.
    assert [(r.valuation_date, r.market_value) for r in rows(seeded)] == [
        (THURSDAY, Decimal("71300.00")),
        (FRIDAY, Decimal("74000.00")),
        (SATURDAY, Decimal("74000.00")),
        (SUNDAY, Decimal("73100.00")),
    ]


def test_rebuild_keeps_an_unpriced_holding_with_its_cost(seeded):
    seeded.add(Instrument(id="INFY", isin="INE009A01021", name="Infosys", asset_class="EQUITY",
                          valuation_method="MARKET_PRICE", currency="INR"))
    seeded.commit()
    book(seeded, TxnType.BUY, FRIDAY, "10", "1000.00", instrument_id="INFY")
    seeded.commit()

    ValuationService(seeded).rebuild_daily(start=FRIDAY, end=FRIDAY)
    seeded.commit()

    [row] = rows(seeded)
    assert row.instrument_id == "INFY"
    assert row.market_value is None
    assert row.cost_basis == Decimal("10000.00")


def test_rebuild_writes_nothing_for_days_before_the_first_trade(seeded):
    book(seeded, TxnType.BUY, THURSDAY, "100", "700.00")
    seeded.commit()

    report = ValuationService(seeded).rebuild_daily(start=date(2026, 9, 15), end=FRIDAY)

    assert (report.days, report.rows) == (4, 2)


def test_rebuild_starts_at_the_first_trade_by_default(seeded):
    book(seeded, TxnType.BUY, THURSDAY, "100", "700.00")
    seeded.commit()

    report = ValuationService(seeded).rebuild_daily(end=SUNDAY)

    assert report.start == THURSDAY
    assert report.days == 4


def test_rebuild_default_start_is_the_earliest_trade_not_the_latest(seeded):
    seeded.add(Instrument(id="INFY", isin="INE009A01021", name="Infosys", asset_class="EQUITY",
                          valuation_method="MARKET_PRICE", currency="INR"))
    seeded.commit()
    book(seeded, TxnType.BUY, THURSDAY, "100", "700.00")
    book(seeded, TxnType.BUY, FRIDAY, "10", "1000.00", instrument_id="INFY")
    seeded.commit()

    report = ValuationService(seeded).rebuild_daily(end=SUNDAY)

    # min(THURSDAY, FRIDAY), not max: a single-trade fixture can't tell the
    # two apart, since a one-element sequence's min and max coincide.
    assert report.start == THURSDAY
    assert report.days == 4


def test_rebuild_of_an_empty_ledger_writes_nothing(seeded):
    report = ValuationService(seeded).rebuild_daily(end=SUNDAY)

    assert (report.start, report.days, report.rows) == (None, 0, 0)


def test_positions_prints_market_value_on_the_requested_date(seeded):
    book(seeded, TxnType.BUY, date(2026, 9, 1), "100", "700.00")
    price(seeded, FRIDAY, "731.00")
    seeded.commit()

    result = CliRunner().invoke(cli.app, ["positions", "--as-of", "2026-09-20"])

    assert result.exit_code == 0, result.output
    # Anchor to the position's own line: the total line happens to print the
    # same market-value figure for a single-position fixture, so a substring
    # check against the whole output can't tell a swapped cost/value apart.
    [line] = [ln for ln in result.output.splitlines() if "HDFCBANK" in ln]
    assert "cost=      70000.00" in line
    assert "value=      73100.00" in line
    assert "on=2026-09-18" in line
    assert result.output.splitlines()[-1].startswith("total")


def test_positions_defaults_to_today_in_india(seeded, monkeypatch):
    monkeypatch.setattr(cli, "today_in_india", lambda: SUNDAY)
    book(seeded, TxnType.BUY, date(2026, 9, 1), "100", "700.00")
    price(seeded, FRIDAY, "731.00")
    seeded.commit()

    result = CliRunner().invoke(cli.app, ["positions"])

    assert result.exit_code == 0, result.output
    [line] = [ln for ln in result.output.splitlines() if "HDFCBANK" in ln]
    assert "on=2026-09-18" in line
    assert "value=      73100.00" in line


def test_positions_marks_a_stale_price(seeded):
    book(seeded, TxnType.BUY, date(2026, 9, 1), "100", "700.00")
    price(seeded, FRIDAY, "731.00")
    seeded.commit()

    stale = CliRunner().invoke(cli.app, ["positions", "--as-of", "2026-09-25"])
    fresh = CliRunner().invoke(cli.app, ["positions", "--as-of", "2026-09-20"])

    assert stale.exit_code == 0, stale.output
    assert fresh.exit_code == 0, fresh.output
    [stale_line] = [ln for ln in stale.output.splitlines() if "HDFCBANK" in ln]
    [fresh_line] = [ln for ln in fresh.output.splitlines() if "HDFCBANK" in ln]
    assert stale_line.endswith("STALE")
    assert not fresh_line.endswith("STALE")


def test_valuations_rebuild_reports_what_it_wrote(seeded):
    book(seeded, TxnType.BUY, THURSDAY, "100", "700.00")
    seeded.commit()

    result = CliRunner().invoke(cli.app, ["valuations", "rebuild", "--from", "2026-09-17", "--to", "2026-09-20"])

    assert result.exit_code == 0, result.output
    assert "days=4 rows=4" in result.output
    assert len(rows(seeded)) == 4


def test_valuations_rebuild_refuses_a_reversed_range(seeded):
    """--from after --to is a usage error (typer.BadParameter), not a
    traceback from the service's own ValueError."""
    result = CliRunner().invoke(
        cli.app, ["valuations", "rebuild", "--from", "2026-09-20", "--to", "2026-09-17"]
    )

    assert result.exit_code != 0
    assert "Traceback" not in result.output
    assert "--from" in result.output


from ledger.services.ledger_service import LedgerService as _Ledger

EX_DATE = date(2025, 8, 26)


def hdfc_history(session):
    """The demo's real HDFC Bank trades: 120 held before the 1:1 bonus, 240 after."""
    book(session, TxnType.BUY, date(2021, 3, 12), "240", "1551.95")
    book(session, TxnType.BUY, date(2023, 8, 8), "180", "1649.90")
    book(session, TxnType.SELL, date(2025, 8, 1), "300", "2012.20")
    bonus = _Ledger(session).book(
        account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BONUS,
        trade_date=EX_DATE, quantity=Decimal("0"), price=Decimal("0"),
        ratio_from=1, ratio_to=1,
    )
    price(session, date(2025, 8, 25), "1960.00")
    session.commit()
    return bonus


def test_value_as_of_halves_a_pre_bonus_price_on_the_ex_date(seeded):
    hdfc_history(seeded)

    [v] = ValuationService(seeded).value_as_of(EX_DATE)

    assert v.quantity == Decimal("240")
    assert v.price == Decimal("980.0000")
    assert v.market_value == Decimal("235200.00")
    assert (v.stale, v.price_adjusted) == (True, True)


def test_value_as_of_uses_the_ex_date_close_unscaled(seeded):
    hdfc_history(seeded)
    price(seeded, EX_DATE, "985.50")
    seeded.commit()

    [v] = ValuationService(seeded).value_as_of(EX_DATE)

    assert v.price == Decimal("985.5000")
    assert (v.stale, v.price_adjusted) == (False, False)


def test_a_reversed_bonus_leaves_the_price_alone(seeded):
    bonus = hdfc_history(seeded)
    _Ledger(seeded).reverse(bonus.id, reason="booked in error")
    seeded.commit()

    [v] = ValuationService(seeded).value_as_of(EX_DATE)

    assert v.quantity == Decimal("120")
    assert v.price == Decimal("1960.0000")
    assert v.price_adjusted is False


def test_rebuild_daily_stores_the_flags(seeded):
    hdfc_history(seeded)
    svc = ValuationService(seeded)

    svc.rebuild_daily(start=date(2025, 8, 25), end=date(2025, 8, 26))
    seeded.commit()

    flags = seeded.execute(
        select(DailyValuation.valuation_date, DailyValuation.stale,
               DailyValuation.price_adjusted, DailyValuation.market_value)
        .order_by(DailyValuation.valuation_date)
    ).all()
    assert flags == [
        (date(2025, 8, 25), False, False, Decimal("235200.00")),   # 120 x 1960.00
        (date(2025, 8, 26), True, True, Decimal("235200.00")),     # 240 x 980.00
    ]


def test_the_series_counts_stale_and_adjusted_rows(seeded):
    hdfc_history(seeded)
    svc = ValuationService(seeded)
    svc.rebuild_daily(start=date(2025, 8, 25), end=date(2025, 9, 1))
    seeded.commit()

    points = {p.valuation_date: p for p in svc.series(date(2025, 8, 25), date(2025, 9, 1))}

    assert (points[date(2025, 8, 25)].stale, points[date(2025, 8, 25)].adjusted) == (0, 0)
    assert (points[date(2025, 8, 26)].stale, points[date(2025, 8, 26)].adjusted) == (1, 1)


def test_refresh_from_clamps_to_the_first_trade_and_ends_today(seeded):
    book(seeded, TxnType.BUY, date(2026, 9, 1), "100", "700.00")
    price(seeded, FRIDAY, "731.00")
    seeded.commit()

    report = ValuationService(seeded).refresh_from(date(2026, 1, 1), today=SUNDAY)

    assert (report.start, report.end) == (date(2026, 9, 1), SUNDAY)
    assert report.days == 20


def test_refresh_from_a_future_date_does_nothing(seeded):
    book(seeded, TxnType.BUY, date(2026, 9, 1), "100", "700.00")
    seeded.commit()

    assert ValuationService(seeded).refresh_from(date(2026, 12, 1), today=SUNDAY) is None


def test_refresh_from_a_trade_dated_today_rebuilds_todays_row(seeded):
    book(seeded, TxnType.BUY, SUNDAY, "100", "700.00")
    price(seeded, FRIDAY, "731.00")
    seeded.commit()

    report = ValuationService(seeded).refresh_from(SUNDAY, today=SUNDAY)

    assert report is not None
    assert (report.start, report.end, report.days) == (SUNDAY, SUNDAY, 1)


def test_refresh_from_an_empty_ledger_does_nothing(seeded):
    assert ValuationService(seeded).refresh_from(FRIDAY, today=SUNDAY) is None
