from datetime import date, timedelta
from decimal import Decimal

import pytest

from ledger.db import SessionLocal
from ledger.domain.enums import FetchOutcome
from ledger.models import Instrument
from ledger.pricing.base import Quote
from ledger.pricing.nse import DayResult
from ledger.repositories.prices import FetchLogRepository, PriceRepository
from ledger.services.pricing import PriceService

from .fakes import (
    TODAY,
    FakeAmfi,
    FakeBse,
    FakeMfapi,
    FakeNse,
    FakeNseIndex,
    Interrupted,
    bse_quote,
    index_quote,
    nse_quote,
    ok_day,
)

FRIDAY = date(2026, 9, 18)
INFY_ISIN = "INE009A01021"


def instrument(id, **fields):
    return Instrument(id=id, name=id, asset_class="EQUITY",
                      valuation_method="MARKET_PRICE", currency="INR", **fields)


@pytest.fixture
def market(seeded):
    """Beside the fixture's HDFCBANK, which has an ISIN but no exchange."""
    seeded.add_all([
        instrument("INFY", isin=INFY_ISIN, symbol="INFY", exchange="NSE"),
        instrument("TCS", isin="INE467B01029", symbol="TCS", exchange="NSE"),
        instrument("HDFCFLEXI", amfi_scheme_code="118955"),
        instrument("NIFTY50", symbol="Nifty 50", exchange="INDEX"),
    ])
    seeded.commit()
    return seeded


def service(session, nse=None, amfi=None, mfapi=None, nse_index=None, pause=None, bse=None):
    return PriceService(
        session,
        nse=nse or FakeNse(),
        bse=bse or FakeBse(),
        nse_index=nse_index or FakeNseIndex(),
        amfi=amfi or FakeAmfi(),
        mfapi=mfapi or FakeMfapi(),
        today=TODAY,
        pause=pause or (lambda: None),
    )


def test_each_instrument_is_routed_to_one_source(market):
    svc = service(market)
    routes = {i: svc.route(market.get(Instrument, i))
              for i in ("INFY", "HDFCFLEXI", "NIFTY50", "HDFCBANK")}

    assert routes == {"INFY": "nse", "HDFCFLEXI": "amfi", "NIFTY50": "nse-index", "HDFCBANK": None}


def test_fetch_latest_stores_a_price_from_every_source(market):
    svc = service(
        market,
        nse=FakeNse({FRIDAY: ok_day(nse_quote(INFY_ISIN, FRIDAY, Decimal("1051.4000")))}),
        amfi=FakeAmfi({"118955": Quote("118955", date(2026, 9, 22), Decimal("2243.0140"), "amfi")}),
        nse_index=FakeNseIndex({FRIDAY: ok_day(index_quote("Nifty 50", FRIDAY, Decimal("23346.40")))}),
    )

    report = svc.fetch_latest()

    prices = PriceRepository(market)
    assert prices.latest_on_or_before("INFY", TODAY).close == Decimal("1051.4000")
    assert prices.latest_on_or_before("HDFCFLEXI", TODAY).source == "amfi"
    assert prices.latest_on_or_before("NIFTY50", TODAY).close == Decimal("23346.4000")
    assert report.prices_written == 3


def test_fetch_latest_asks_nse_about_the_last_seven_days_oldest_first(market):
    nse = FakeNse()
    service(market, nse=nse).fetch_latest()

    assert nse.asked == [TODAY - timedelta(days=n) for n in range(6, -1, -1)]


def test_fetch_latest_rereads_days_the_log_already_has(market):
    """A day logged ok before an instrument existed holds no price for it."""
    FetchLogRepository(market).record("nse", FRIDAY, FetchOutcome.OK)
    market.commit()
    nse = FakeNse()

    service(market, nse=nse).fetch_latest()

    assert FRIDAY in nse.asked


def test_a_day_nse_has_not_published_yet_is_not_recorded(market):
    report = service(market, nse=FakeNse({TODAY: DayResult(None, {}, "not published yet")})).fetch_latest()

    assert FetchLogRepository(market).outcome_for("nse", TODAY) is None
    assert report.days_pending == 1


def test_a_past_404_day_is_recorded_as_no_trading(market):
    sunday = date(2026, 9, 20)
    service(market).fetch_latest()   # FakeNse answers NO_TRADING for unlisted days

    assert FetchLogRepository(market).outcome_for("nse", sunday) is FetchOutcome.NO_TRADING


def test_a_failed_day_is_recorded_as_failed_and_reported(market):
    nse = FakeNse({FRIDAY: DayResult(FetchOutcome.FAILED, {}, "HTTP 503")})

    report = service(market, nse=nse).fetch_latest()

    assert FetchLogRepository(market).outcome_for("nse", FRIDAY) is FetchOutcome.FAILED
    assert report.days_failed == 1
    assert report.failures == ["nse 2026-09-18: HTTP 503"]


def test_unroutable_and_unmatched_instruments_are_reported_separately(market):
    svc = service(
        market,
        nse=FakeNse({FRIDAY: ok_day(nse_quote(INFY_ISIN, FRIDAY, Decimal("1051.4000")))}),
        amfi=FakeAmfi({"118955": Quote("118955", FRIDAY, Decimal("2242.7570"), "amfi")}),
        nse_index=FakeNseIndex({FRIDAY: ok_day(index_quote("Nifty 50", FRIDAY, Decimal("23346.40")))}),
    )

    report = svc.fetch_latest()

    assert report.unroutable == ["HDFCBANK"]   # no source can price it: a field is missing
    assert report.unmatched == ["TCS"]         # NSE answered, and TCS was not in it


def test_an_amfi_failure_is_reported_and_other_sources_still_store(market):
    svc = service(
        market,
        nse=FakeNse({FRIDAY: ok_day(nse_quote(INFY_ISIN, FRIDAY, Decimal("1051.4000")))}),
        amfi=FakeAmfi(error="AMFI returned HTTP 500"),
    )

    report = svc.fetch_latest()

    assert report.failures == ["amfi: AMFI returned HTTP 500"]
    assert PriceRepository(market).latest_on_or_before("INFY", TODAY) is not None
    assert "HDFCFLEXI" not in report.unmatched   # AMFI never answered, so it is a failure, not a miss


def test_backfill_skips_settled_days_and_retries_failed_ones(market):
    log = FetchLogRepository(market)
    log.record("nse", date(2026, 9, 14), FetchOutcome.OK)
    log.record("nse", date(2026, 9, 15), FetchOutcome.NO_TRADING)
    log.record("nse", date(2026, 9, 16), FetchOutcome.FAILED, "HTTP 503")
    market.commit()
    nse = FakeNse()

    report = service(market, nse=nse).backfill(date(2026, 9, 14), date(2026, 9, 17))

    assert nse.asked == [date(2026, 9, 16), date(2026, 9, 17)]
    assert report.days_skipped == 2


def test_an_interrupted_backfill_resumes_where_it_stopped(market):
    start, end = date(2026, 9, 14), date(2026, 9, 17)
    with pytest.raises(Interrupted):
        service(market, nse=FakeNse(interrupt_on=date(2026, 9, 16))).backfill(start, end)

    # A fresh session: what the first run committed, not what it held in memory.
    with SessionLocal() as fresh:
        log = FetchLogRepository(fresh)
        assert log.outcome_for("nse", date(2026, 9, 14)) is FetchOutcome.NO_TRADING
        assert log.outcome_for("nse", date(2026, 9, 15)) is FetchOutcome.NO_TRADING
        assert log.outcome_for("nse", date(2026, 9, 16)) is None

    nse = FakeNse()
    service(market, nse=nse).backfill(start, end)

    assert nse.asked == [date(2026, 9, 16), date(2026, 9, 17)]


def test_backfill_with_force_rereads_settled_days(market):
    FetchLogRepository(market).record("nse", date(2026, 9, 14), FetchOutcome.OK)
    market.commit()
    nse = FakeNse()

    service(market, nse=nse).backfill(date(2026, 9, 14), date(2026, 9, 15), force=True)

    assert nse.asked == [date(2026, 9, 14), date(2026, 9, 15)]


def test_backfill_takes_fund_history_from_mfapi_within_the_range(market):
    history = [Quote("118955", date(2026, 9, d), Decimal(nav), "mfapi")
               for d, nav in ((16, "2216.8530"), (17, "2226.7100"), (18, "2242.7570"))]

    service(market, mfapi=FakeMfapi({"118955": history})).backfill(date(2026, 9, 17), date(2026, 9, 18))

    stored = PriceRepository(market).history("HDFCFLEXI", date(2026, 9, 1), date(2026, 9, 30))
    assert [(p.price_date.day, p.source) for p in stored] == [(17, "mfapi"), (18, "mfapi")]


def test_backfill_refuses_a_range_that_ends_before_it_starts(market):
    with pytest.raises(ValueError, match="after"):
        service(market).backfill(date(2026, 9, 18), date(2026, 9, 17))


def test_an_nse_crash_on_one_day_is_failed_and_later_days_still_fetch(market):
    """An unexpected exception from fetch_day (not a DayResult) must not
    stall the run: it becomes a FAILED day, and the rest of the window --
    plus AMFI and the index file -- still run."""

    class BoomingNse(FakeNse):
        def fetch_day(self, day):
            if day == FRIDAY:
                raise RuntimeError("boom")
            return super().fetch_day(day)

    svc = service(
        market,
        nse=BoomingNse(),
        amfi=FakeAmfi({"118955": Quote("118955", FRIDAY, Decimal("2243.0140"), "amfi")}),
    )

    report = svc.fetch_latest()

    log = FetchLogRepository(market)
    assert log.outcome_for("nse", FRIDAY) is FetchOutcome.FAILED
    assert report.days_failed == 1
    assert report.failures == ["nse 2026-09-18: RuntimeError: boom"]
    # a later day in the window was still fetched, not skipped after the crash
    assert log.outcome_for("nse", FRIDAY + timedelta(days=1)) is FetchOutcome.NO_TRADING
    assert PriceRepository(market).latest_on_or_before("HDFCFLEXI", TODAY).source == "amfi"


def test_an_amfi_crash_is_reported_and_other_sources_still_store(market):
    """An unexpected exception from a source adapter must add a failure line
    and let the run continue, the same as a PriceSourceError does."""

    class BoomingAmfi(FakeAmfi):
        def fetch_latest(self):
            raise RuntimeError("boom")

    svc = service(
        market,
        nse=FakeNse({FRIDAY: ok_day(nse_quote(INFY_ISIN, FRIDAY, Decimal("1051.4000")))}),
        amfi=BoomingAmfi(),
        nse_index=FakeNseIndex({FRIDAY: ok_day(index_quote("Nifty 50", FRIDAY, Decimal("23346.40")))}),
    )

    report = svc.fetch_latest()

    assert report.failures == ["amfi: boom"]
    assert PriceRepository(market).latest_on_or_before("INFY", TODAY) is not None
    assert PriceRepository(market).latest_on_or_before("NIFTY50", TODAY) is not None


def test_an_equity_symbol_never_routes_to_the_index_source():
    svc = service(None)

    assert svc.route(instrument("A", isin="INE040A01034", symbol="HDFCBANK", exchange="NSE")) == "nse"
    assert svc.route(instrument("B", symbol="HDFCBANK.NS")) is None


def test_route_order_is_nse_then_amfi_then_index():
    svc = service(None)

    assert svc.route(instrument(
        "A", isin="INE040A01034", symbol="HDFCBANK", exchange="NSE", amfi_scheme_code="118955"
    )) == "nse"
    assert svc.route(instrument(
        "B", amfi_scheme_code="118955", symbol="Nifty 50", exchange="INDEX"
    )) == "amfi"


def test_fetch_latest_asks_the_index_file_for_the_same_seven_days(market):
    nse_index = FakeNseIndex()
    service(market, nse_index=nse_index).fetch_latest()

    assert nse_index.asked == [TODAY - timedelta(days=n) for n in range(6, -1, -1)]


def test_an_index_day_is_logged_under_its_own_source(market):
    nse_index = FakeNseIndex({FRIDAY: ok_day(index_quote("Nifty 50", FRIDAY, Decimal("23346.40")))})

    service(market, nse_index=nse_index).fetch_latest()

    log = FetchLogRepository(market)
    assert log.outcome_for("nse-index", FRIDAY) is FetchOutcome.OK
    assert PriceRepository(market).latest_on_or_before("NIFTY50", TODAY).source == "nse-index"


def test_an_index_matches_its_symbol_ignoring_case(market):
    market.get(Instrument, "NIFTY50").symbol = "NIFTY 50"
    market.commit()
    nse_index = FakeNseIndex({FRIDAY: ok_day(index_quote("Nifty 50", FRIDAY, Decimal("23346.40")))})

    service(market, nse_index=nse_index).fetch_latest()

    assert PriceRepository(market).latest_on_or_before("NIFTY50", TODAY).close == Decimal("23346.4000")


def test_index_conflicts_are_reported_but_the_day_is_ok(market):
    nse_index = FakeNseIndex({FRIDAY: DayResult(FetchOutcome.OK, {}, "conflicting closes for: nifty 50")})

    report = service(market, nse_index=nse_index).fetch_latest()

    assert FetchLogRepository(market).outcome_for("nse-index", FRIDAY) is FetchOutcome.OK
    assert report.failures == []
    assert report.warnings == ["nse-index 2026-09-18: conflicting closes for: nifty 50"]


def test_backfill_skips_settled_index_days_independently_of_equity_days(market):
    log = FetchLogRepository(market)
    log.record("nse", date(2026, 9, 14), FetchOutcome.OK)
    market.commit()
    nse_index = FakeNseIndex()

    service(market, nse_index=nse_index).backfill(date(2026, 9, 14), date(2026, 9, 15))

    assert nse_index.asked == [date(2026, 9, 14), date(2026, 9, 15)]


def test_backfill_resumes_index_days_the_log_already_settled(market):
    FetchLogRepository(market).record("nse-index", date(2026, 9, 14), FetchOutcome.OK)
    market.commit()
    nse_index = FakeNseIndex()

    report = service(market, nse_index=nse_index).backfill(date(2026, 9, 14), date(2026, 9, 15))

    assert nse_index.asked == [date(2026, 9, 15)]
    assert report.days_skipped == 1


def test_fetch_latest_rereads_index_days_the_log_already_has(market):
    """Like the bhavcopy: an OK day may predate the index instrument."""
    FetchLogRepository(market).record("nse-index", FRIDAY, FetchOutcome.OK)
    market.commit()
    nse_index = FakeNseIndex()

    service(market, nse_index=nse_index).fetch_latest()

    assert FRIDAY in nse_index.asked


def test_a_failed_index_day_is_reported_under_the_index_source(market):
    nse_index = FakeNseIndex({FRIDAY: DayResult(FetchOutcome.FAILED, {}, "HTTP 503")})

    report = service(market, nse_index=nse_index).fetch_latest()

    assert FetchLogRepository(market).outcome_for("nse-index", FRIDAY) is FetchOutcome.FAILED
    assert report.failures == ["nse-index 2026-09-18: HTTP 503"]


def test_requests_are_paced_but_the_first_is_not_delayed(market):
    pauses = []

    service(market, pause=lambda: pauses.append(1)).fetch_latest()

    # 7 NSE days + 1 AMFI file + 7 index days = 15 requests, so 14 pauses.
    assert len(pauses) == 14


def test_the_report_carries_the_earliest_price_date_stored(market):
    svc = service(
        market,
        nse=FakeNse({FRIDAY: ok_day(nse_quote(INFY_ISIN, FRIDAY, Decimal("1051.4000")))}),
        amfi=FakeAmfi({"118955": Quote("118955", date(2026, 9, 22), Decimal("2243.0140"), "amfi")}),
    )

    assert svc.fetch_latest().earliest_price_date == FRIDAY


def test_a_run_that_stores_nothing_has_no_earliest_date(market):
    assert service(market).fetch_latest().earliest_price_date is None


def test_backfill_with_instrument_ids_stores_only_those(market):
    day = ok_day(nse_quote(INFY_ISIN, FRIDAY, Decimal("1051.4000")),
                 nse_quote("INE467B01029", FRIDAY, Decimal("3200.0000")))
    report = service(market, nse=FakeNse({FRIDAY: day})).backfill(
        FRIDAY, FRIDAY, instrument_ids={"INFY"})

    prices = PriceRepository(market)
    assert prices.latest_on_or_before("INFY", TODAY).close == Decimal("1051.4000")
    assert prices.latest_on_or_before("TCS", TODAY) is None
    assert report.prices_written == 1
    assert report.unroutable == []


def test_backfill_without_instrument_ids_covers_everything(market):
    day = ok_day(nse_quote(INFY_ISIN, FRIDAY, Decimal("1051.4000")),
                 nse_quote("INE467B01029", FRIDAY, Decimal("3200.0000")))
    report = service(market, nse=FakeNse({FRIDAY: day})).backfill(FRIDAY, FRIDAY)

    assert report.prices_written == 2


def test_forced_backfill_prices_a_new_instrument_on_an_already_settled_day(market):
    """The post-import backfill passes force=True: a day the log marks OK must still be read."""
    new_isin = "INE002A01018"
    nse = FakeNse({FRIDAY: ok_day(nse_quote(INFY_ISIN, FRIDAY, Decimal("1051.4000")),
                                  nse_quote(new_isin, FRIDAY, Decimal("2500.0000")))})
    service(market, nse=nse).backfill(FRIDAY, FRIDAY, instrument_ids={"INFY"})
    assert FetchLogRepository(market).outcome_for("nse", FRIDAY) is FetchOutcome.OK
    market.add(instrument("RELIANCE", isin=new_isin, symbol="RELIANCE", exchange="NSE"))
    market.commit()

    service(market, nse=nse).backfill(FRIDAY, FRIDAY, force=True, instrument_ids={"RELIANCE"})

    stored = PriceRepository(market).latest_on_or_before("RELIANCE", FRIDAY)
    assert stored.close == Decimal("2500.0000")


def test_unforced_backfill_skips_the_settled_day(market):
    nse = FakeNse({FRIDAY: ok_day(nse_quote(INFY_ISIN, FRIDAY, Decimal("1051.4000")))})
    FetchLogRepository(market).record("nse", FRIDAY, FetchOutcome.OK)
    market.commit()

    service(market, nse=nse).backfill(FRIDAY, FRIDAY, instrument_ids={"INFY"})

    assert nse.asked == []


# -- BSE: a fallback for what NSE does not list ------------------------------

NSE_LTD_ISIN = "INE721I01024"   # National Stock Exchange of India: listed on BSE only


@pytest.fixture
def bse_only(market):
    """Imported as exchange NSE, like every Zerodha equity, but NSE's file never has it."""
    market.add(instrument("NSELTD", isin=NSE_LTD_ISIN, symbol="NSE", exchange="NSE"))
    market.add(instrument("BSEONLY", isin="INE000B00011", symbol="BSEONLY", exchange="BSE"))
    market.commit()
    return market


def test_an_instrument_marked_bse_is_routed_to_bse(bse_only):
    assert service(bse_only).route(bse_only.get(Instrument, "BSEONLY")) == "bse"


def test_bse_prices_an_nse_marked_instrument_nse_has_never_priced(bse_only):
    nse = FakeNse({FRIDAY: ok_day(nse_quote(INFY_ISIN, FRIDAY, Decimal("1051.4000")))})
    bse = FakeBse({FRIDAY: ok_day(bse_quote(NSE_LTD_ISIN, FRIDAY, Decimal("2309.7000")),
                                  bse_quote(INFY_ISIN, FRIDAY, Decimal("1052.0000")))})

    report = service(bse_only, nse=nse, bse=bse).fetch_latest()

    prices = PriceRepository(bse_only)
    nse_ltd = prices.latest_on_or_before("NSELTD", FRIDAY)
    assert (nse_ltd.close, nse_ltd.source) == (Decimal("2309.7000"), "bse-udiff")
    assert prices.latest_on_or_before("INFY", FRIDAY).source == "nse-udiff"   # NSE's price stands
    assert "NSELTD" not in report.unmatched


def test_bse_never_prices_an_instrument_nse_has_priced_before(bse_only):
    PriceRepository(bse_only).upsert("INFY", FRIDAY - timedelta(days=1), Decimal("1040.0000"), "nse-udiff")
    bse_only.commit()
    bse = FakeBse({FRIDAY: ok_day(bse_quote(INFY_ISIN, FRIDAY, Decimal("1052.0000")))})

    service(bse_only, nse=FakeNse({FRIDAY: ok_day()}), bse=bse).fetch_latest()

    assert PriceRepository(bse_only).latest_on_or_before("INFY", FRIDAY).close == Decimal("1040.0000")


def test_bse_is_asked_only_about_days_nse_traded(bse_only):
    """BSE serves a web page, not a 404, for a holiday, so NSE's log decides which days traded."""
    bse = FakeBse({FRIDAY: ok_day(bse_quote(NSE_LTD_ISIN, FRIDAY, Decimal("2309.7000")))})

    service(bse_only, nse=FakeNse({FRIDAY: ok_day()}), bse=bse).fetch_latest()

    assert bse.asked == [FRIDAY]   # FakeNse logged every other day of the week as no trading


def test_with_no_nse_record_bse_is_asked_about_weekdays_only(bse_only):
    bse = FakeBse()

    service(bse_only, bse=bse).backfill(FRIDAY, FRIDAY + timedelta(days=3), instrument_ids={"BSEONLY"})

    assert bse.asked == [FRIDAY, FRIDAY + timedelta(days=3)]   # Friday and Monday


def test_a_bse_day_is_logged_under_its_own_source(bse_only):
    bse = FakeBse({FRIDAY: ok_day(bse_quote(NSE_LTD_ISIN, FRIDAY, Decimal("2309.7000")))})

    service(bse_only, nse=FakeNse({FRIDAY: ok_day()}), bse=bse).fetch_latest()

    assert FetchLogRepository(bse_only).outcome_for("bse", FRIDAY) is FetchOutcome.OK


def test_no_backoff_override_needs_its_exact_test_only_value(session, monkeypatch):
    import httpx

    from ledger.services.pricing import (
        NO_BACKOFF_ENV, NO_BACKOFF_VALUE, PAUSE_SECONDS, build_price_service,
    )

    def built():
        with httpx.Client() as client:
            return build_price_service(session, client, date(2026, 9, 18))

    for value in ("1", "true", "tests-only", ""):
        monkeypatch.setenv(NO_BACKOFF_ENV, value)
        svc = built()
        assert svc.nse.backoff_seconds == 2.0 and svc.nse_index.backoff_seconds == 2.0
        assert svc.bse.backoff_seconds == 2.0

    monkeypatch.setenv(NO_BACKOFF_ENV, NO_BACKOFF_VALUE)
    svc = built()
    assert svc.nse.backoff_seconds == 0.0 and svc.bse.backoff_seconds == 0.0
    assert svc.nse_index.backoff_seconds == 0.0
    assert PAUSE_SECONDS == 0.5
