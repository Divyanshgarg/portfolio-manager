from datetime import date
from decimal import Decimal

from sqlalchemy import select

from ledger.domain.enums import FetchOutcome
from ledger.models import Instrument, PriceFetchLog
from ledger.repositories.instruments import InstrumentRepository
from ledger.repositories.prices import FetchLogRepository, PriceRepository


def test_upsert_stores_a_price(seeded):
    repo = PriceRepository(seeded)
    repo.upsert("HDFCBANK", date(2026, 9, 18), Decimal("731.00"), "nse-udiff")
    seeded.commit()

    got = repo.latest_on_or_before("HDFCBANK", date(2026, 9, 18))
    assert got.close == Decimal("731.0000")
    assert got.source == "nse-udiff"
    assert got.price_date == date(2026, 9, 18)


def test_a_second_upsert_for_the_same_day_replaces_the_first(seeded):
    """Holds the first reads across the second write, so a stale identity-map object would show.

    SQLAlchemy's identity map holds its entries WEAKLY. An unheld read's
    entity would be garbage-collected -- and its identity-map entry silently
    evicted -- before the second write even runs, which would hide a
    returned-ORM-object bug entirely: the next select just builds a fresh
    object from the now-current row. Binding `first`/`first_history` to
    variables keeps them alive across the second upsert and commit, so a
    repository that returned live `DailyPrice` entities instead of
    `StoredPrice` snapshots would show the stale 731.0000 here instead of
    the corrected 733.8000.
    """
    repo = PriceRepository(seeded)
    repo.upsert("HDFCBANK", date(2026, 9, 18), Decimal("731.00"), "nse-udiff")
    seeded.commit()
    first = repo.latest_on_or_before("HDFCBANK", date(2026, 9, 18))
    first_history = repo.history("HDFCBANK", date(2026, 9, 1), date(2026, 9, 30))
    assert first.close == Decimal("731.0000")

    repo.upsert("HDFCBANK", date(2026, 9, 18), Decimal("733.80"), "nse-udiff")
    seeded.commit()

    fresh = repo.latest_on_or_before("HDFCBANK", date(2026, 9, 18))
    fresh_history = repo.history("HDFCBANK", date(2026, 9, 1), date(2026, 9, 30))
    assert fresh.close == Decimal("733.8000")
    assert len(fresh_history) == 1
    assert fresh_history[0].close == Decimal("733.8000")
    assert first.close == Decimal("731.0000")  # first is an immutable snapshot
    assert first_history[0].close == Decimal("731.0000")


def test_a_second_upsert_can_change_the_source(seeded):
    repo = PriceRepository(seeded)
    repo.upsert("HDFCBANK", date(2026, 9, 18), Decimal("731.00"), "nse-legacy")
    seeded.commit()

    repo.upsert("HDFCBANK", date(2026, 9, 18), Decimal("731.00"), "nse-udiff")
    seeded.commit()

    got = repo.latest_on_or_before("HDFCBANK", date(2026, 9, 18))
    assert got.source == "nse-udiff"


def test_a_friday_price_is_carried_across_the_weekend(seeded):
    repo = PriceRepository(seeded)
    repo.upsert("HDFCBANK", date(2026, 9, 17), Decimal("713.00"), "nse-udiff")  # Thu
    repo.upsert("HDFCBANK", date(2026, 9, 18), Decimal("731.00"), "nse-udiff")  # Fri
    repo.upsert("HDFCBANK", date(2026, 9, 21), Decimal("739.50"), "nse-udiff")  # Mon
    seeded.commit()

    sunday = repo.latest_on_or_before("HDFCBANK", date(2026, 9, 20))
    assert sunday.price_date == date(2026, 9, 18)
    assert sunday.close == Decimal("731.0000")


def test_there_is_no_price_before_the_first_one(seeded):
    repo = PriceRepository(seeded)
    repo.upsert("HDFCBANK", date(2026, 9, 18), Decimal("731.00"), "nse-udiff")
    seeded.commit()

    assert repo.latest_on_or_before("HDFCBANK", date(2026, 9, 17)) is None


def test_history_is_bounded_on_both_ends_and_ordered(seeded):
    repo = PriceRepository(seeded)
    for day, close in ((21, "739.50"), (16, "700.00"), (18, "731.00"), (25, "750.00"), (17, "713.00")):
        repo.upsert("HDFCBANK", date(2026, 9, day), Decimal(close), "nse-udiff")
    seeded.commit()

    got = repo.history("HDFCBANK", date(2026, 9, 17), date(2026, 9, 21))
    assert [p.price_date.day for p in got] == [17, 18, 21]


def test_up_to_returns_only_the_requested_instruments_on_or_before_the_date(seeded):
    seeded.add(Instrument(id="INFY", isin="INE009A01021", symbol="INFY", name="Infosys",
                          asset_class="EQUITY", valuation_method="MARKET_PRICE", currency="INR"))
    seeded.add(Instrument(id="TCS", isin="INE467B01029", symbol="TCS", name="TCS",
                          asset_class="EQUITY", valuation_method="MARKET_PRICE", currency="INR"))
    seeded.commit()
    repo = PriceRepository(seeded)
    for iid in ("HDFCBANK", "INFY", "TCS"):
        repo.upsert(iid, date(2026, 9, 17), Decimal("1"), "nse-udiff")
        repo.upsert(iid, date(2026, 9, 18), Decimal("2"), "nse-udiff")
    seeded.commit()

    got = repo.up_to(["HDFCBANK", "INFY"], date(2026, 9, 17))
    assert sorted((p.instrument_id, p.price_date.day) for p in got) == [
        ("HDFCBANK", 17), ("INFY", 17),
    ]
    assert repo.up_to([], date(2026, 9, 18)) == []


def test_the_fetch_log_records_and_reports_an_outcome(seeded):
    log = FetchLogRepository(seeded)
    assert log.outcome_for("nse", date(2026, 9, 19)) is None

    log.record("nse", date(2026, 9, 19), FetchOutcome.NO_TRADING)
    seeded.commit()

    assert log.outcome_for("nse", date(2026, 9, 19)) is FetchOutcome.NO_TRADING


def test_recording_a_day_again_replaces_its_outcome(seeded):
    """A failed day that later succeeds must stop reading as failed."""
    log = FetchLogRepository(seeded)
    log.record("nse", date(2026, 9, 18), FetchOutcome.FAILED, "HTTP 503")
    seeded.commit()
    assert log.outcome_for("nse", date(2026, 9, 18)) is FetchOutcome.FAILED

    log.record("nse", date(2026, 9, 18), FetchOutcome.OK)
    seeded.commit()
    assert log.outcome_for("nse", date(2026, 9, 18)) is FetchOutcome.OK


def test_recording_a_day_again_replaces_its_detail(seeded):
    log = FetchLogRepository(seeded)
    log.record("nse", date(2026, 9, 18), FetchOutcome.FAILED, "HTTP 503")
    seeded.commit()

    log.record("nse", date(2026, 9, 18), FetchOutcome.OK)
    seeded.commit()

    detail = seeded.scalar(
        select(PriceFetchLog.detail).where(
            PriceFetchLog.source == "nse", PriceFetchLog.fetch_date == date(2026, 9, 18)
        )
    )
    assert detail is None

    log.record("nse", date(2026, 9, 19), FetchOutcome.FAILED, "x" * 600)
    seeded.commit()

    long_detail = seeded.scalar(
        select(PriceFetchLog.detail).where(
            PriceFetchLog.source == "nse", PriceFetchLog.fetch_date == date(2026, 9, 19)
        )
    )
    assert len(long_detail) == 500


def test_fetch_log_outcomes_are_kept_per_source(seeded):
    log = FetchLogRepository(seeded)
    log.record("nse", date(2026, 9, 18), FetchOutcome.OK)
    seeded.commit()

    assert log.outcome_for("nse", date(2026, 9, 18)) is FetchOutcome.OK
    assert log.outcome_for("amfi", date(2026, 9, 18)) is None


def test_list_all_instruments_is_ordered_by_name(seeded):
    seeded.add(Instrument(id="AAA", name="Aardvark Ltd", asset_class="EQUITY",
                          valuation_method="MARKET_PRICE", currency="INR"))
    seeded.add(Instrument(id="ZZZ", name="Zebra Ltd", asset_class="EQUITY",
                          valuation_method="MARKET_PRICE", currency="INR"))
    seeded.commit()

    names = [i.name for i in InstrumentRepository(seeded).list_all()]
    assert names == ["Aardvark Ltd", "HDFC Bank", "Zebra Ltd"]


def test_previous_closes_returns_the_latest_price_strictly_before_each_date(seeded):
    seeded.add(Instrument(id="INFY", name="Infosys", asset_class="EQUITY",
                          valuation_method="MARKET_PRICE", currency="INR"))
    seeded.commit()
    repo = PriceRepository(seeded)
    for instrument_id, closes in (("HDFCBANK", ("700", "710", "720")), ("INFY", ("1000", "1010", "1020"))):
        for day, close in zip((16, 17, 18), closes):
            repo.upsert(instrument_id, date(2026, 9, day), Decimal(close), "nse-udiff")
    seeded.commit()

    got = repo.previous_closes([("HDFCBANK", date(2026, 9, 18)), ("INFY", date(2026, 9, 17))])

    assert got["HDFCBANK"].price_date == date(2026, 9, 17)
    assert got["HDFCBANK"].close == Decimal("710.0000")
    assert got["INFY"].price_date == date(2026, 9, 16)
    assert got["INFY"].close == Decimal("1000.0000")


def test_previous_closes_omits_instruments_with_nothing_earlier(seeded):
    repo = PriceRepository(seeded)
    repo.upsert("HDFCBANK", date(2026, 9, 18), Decimal("720"), "nse-udiff")
    seeded.commit()

    assert repo.previous_closes([("HDFCBANK", date(2026, 9, 18))]) == {}
    assert repo.previous_closes([]) == {}
