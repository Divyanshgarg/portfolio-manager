"""Fetch prices from every source into the price store.

This is the one service that commits. Backfill has to survive being
interrupted, so each NSE day's prices and its fetch-log entry are committed
together as soon as that day is done. Committed together, a log entry can
never say `ok` for a day whose prices were lost.
"""

import os
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from datetime import date, timedelta

import httpx
from sqlalchemy.orm import Session

from ledger.domain.enums import FetchOutcome
from ledger.models import Instrument
from ledger.pricing.amfi import AmfiNavAdapter
from ledger.pricing.base import Quote
from ledger.pricing.bse import BseBhavcopyAdapter
from ledger.pricing.mfapi import MfapiHistoryAdapter
from ledger.pricing.nse import DayResult, NseBhavcopyAdapter
from ledger.pricing.nse_indices import NseIndexAdapter, index_key
from ledger.repositories.instruments import InstrumentRepository
from ledger.repositories.prices import FetchLogRepository, PriceRepository

# fetch_latest re-reads a week: it spans a long weekend plus a holiday, and
# seven requests are cheap next to missing a day for a newly added instrument.
LATEST_WINDOW_DAYS = 7
PAUSE_SECONDS = 0.5
NO_BACKOFF_ENV = "LEDGER_TEST_NO_BACKOFF"
NO_BACKOFF_VALUE = "tests-only-unsafe"
_SETTLED = (FetchOutcome.OK, FetchOutcome.NO_TRADING)


@dataclass
class FetchReport:
    prices_written: int = 0
    days_ok: int = 0
    days_no_trading: int = 0
    days_failed: int = 0
    days_pending: int = 0
    days_skipped: int = 0
    failures: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    unroutable: list[str] = field(default_factory=list)
    unmatched: list[str] = field(default_factory=list)
    earliest_price_date: date | None = None


@dataclass
class _Routes:
    nse: list[Instrument] = field(default_factory=list)
    amfi: list[Instrument] = field(default_factory=list)
    bse: list[Instrument] = field(default_factory=list)
    index: list[Instrument] = field(default_factory=list)
    unroutable: list[Instrument] = field(default_factory=list)


def _days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=n) for n in range((end - start).days + 1)]


class PriceService:
    def __init__(
        self,
        session: Session,
        *,
        nse: NseBhavcopyAdapter,
        nse_index: NseIndexAdapter,
        amfi: AmfiNavAdapter,
        mfapi: MfapiHistoryAdapter,
        today: date,
        pause: Callable[[], None] = lambda: None,
        bse: BseBhavcopyAdapter | None = None,
    ) -> None:
        self.session = session
        self.nse, self.nse_index, self.amfi, self.mfapi = nse, nse_index, amfi, mfapi
        self.bse = bse
        self.today = today
        self.pause = pause
        self.prices = PriceRepository(session)
        self.log = FetchLogRepository(session)

    def route(self, instrument: Instrument) -> str | None:
        """Which source prices this instrument. See the Phase 2a spec §4.

        NSE is asked first, so a listed ETF that also carries a scheme code
        is priced at its market close rather than its NAV. Then AMFI, then
        NSE's index file. BSE takes only equities marked BSE; it is also the
        fallback for NSE-marked ones NSE never prices (see `_bse_fallback`).
        """
        if self.nse.supports(instrument):
            return "nse"
        if self.amfi.supports(instrument):
            return "amfi"
        if self.bse is not None and self.bse.supports(instrument):
            return "bse"
        if self.nse_index.supports(instrument):
            return "nse-index"
        return None

    def fetch_latest(self) -> FetchReport:
        routes, report = self._begin()
        start = self.today - timedelta(days=LATEST_WINDOW_DAYS - 1)
        window = _days(start, self.today)
        self._daily_files(self.nse, {i.isin: i.id for i in routes.nse}, window, report,
                          skip_settled=False)
        self._bse_fallback(routes, window, report, skip_settled=False)
        self._amfi_latest(routes.amfi, report)
        self._daily_files(self.nse_index, self._index_keys(routes.index), window, report,
                          skip_settled=False)
        return self._end(report)

    def backfill(self, start: date, end: date, force: bool = False,
                 instrument_ids: Collection[str] | None = None) -> FetchReport:
        """Fetch history for every instrument, or only those in `instrument_ids`."""
        if start > end:
            raise ValueError(f"backfill start {start} is after its end {end}")
        routes, report = self._begin(instrument_ids)
        days = _days(start, end)
        self._daily_files(self.nse, {i.isin: i.id for i in routes.nse}, days, report,
                          skip_settled=not force)
        self._bse_fallback(routes, days, report, skip_settled=not force)
        self._fund_history(routes.amfi, start, end, report)
        self._daily_files(self.nse_index, self._index_keys(routes.index), days, report,
                          skip_settled=not force)
        return self._end(report)

    # -- one run -------------------------------------------------------------

    def _begin(self, instrument_ids: Collection[str] | None = None) -> tuple[_Routes, FetchReport]:
        self._requests = 0
        self._written: set[str] = set()
        # Instruments whose source answered this run. Only those can be
        # "unmatched": if the source failed, that is a failure, not a miss.
        self._answered: set[str] = set()
        routes = _Routes()
        for instrument in InstrumentRepository(self.session).list_all():
            if instrument_ids is not None and instrument.id not in instrument_ids:
                continue
            target = {"nse": routes.nse, "amfi": routes.amfi, "bse": routes.bse,
                      "nse-index": routes.index}.get(
                self.route(instrument), routes.unroutable
            )
            target.append(instrument)
        return routes, FetchReport(unroutable=sorted(i.id for i in routes.unroutable))

    def _end(self, report: FetchReport) -> FetchReport:
        report.unmatched = sorted(self._answered - self._written)
        return report

    def _pace(self) -> None:
        """Pause before every request except a run's first."""
        if self._requests:
            self.pause()
        self._requests += 1

    def _store(self, instrument_id: str, quote: Quote, report: FetchReport) -> None:
        self.prices.upsert(instrument_id, quote.price_date, quote.close, quote.source)
        self._written.add(instrument_id)
        report.prices_written += 1
        if report.earliest_price_date is None or quote.price_date < report.earliest_price_date:
            report.earliest_price_date = quote.price_date

    @staticmethod
    def _index_keys(instruments: list[Instrument]) -> dict[str, str]:
        return {index_key(i.symbol): i.id for i in instruments}

    # -- sources -------------------------------------------------------------

    def _daily_files(
        self, adapter, by_key: dict[str, str], days: list[date], report: FetchReport,
        *, skip_settled: bool,
    ) -> None:
        """One file per day from `adapter`, each quote matched to an instrument by key.

        Each day's prices and its fetch-log entry are committed together.
        """
        if not by_key:
            return
        for day in days:
            if skip_settled and self.log.outcome_for(adapter.source, day) in _SETTLED:
                report.days_skipped += 1
                continue
            self._pace()
            try:
                result = adapter.fetch_day(day)
            except Exception as exc:
                # An adapter bug or an escape from an unreadable response must
                # not stall the run: FAILED is retried, and never skipped.
                result = DayResult(FetchOutcome.FAILED, {}, f"{type(exc).__name__}: {exc}")
            if result.outcome is None:
                report.days_pending += 1   # not published yet: deliberately unrecorded
                continue
            if result.outcome is FetchOutcome.OK:
                self._answered.update(by_key.values())
                for key, instrument_id in by_key.items():
                    if (quote := result.quotes.get(key)) is not None:
                        self._store(instrument_id, quote, report)
                report.days_ok += 1
                if result.detail:
                    report.warnings.append(f"{adapter.source} {day}: {result.detail}")
            elif result.outcome is FetchOutcome.NO_TRADING:
                report.days_no_trading += 1
            else:
                report.days_failed += 1
                report.failures.append(f"{adapter.source} {day}: {result.detail}")
            self.log.record(adapter.source, day, result.outcome, result.detail)
            self.session.commit()

    def _bse_fallback(
        self, routes: _Routes, days: list[date], report: FetchReport, *, skip_settled: bool
    ) -> None:
        """BSE's file, for equities marked BSE and NSE-marked ones NSE has never priced.

        Runs after NSE, so an NSE price from this run counts. NSE's price is
        never replaced: an instrument NSE has priced even once stays NSE's.
        BSE serves a web page, not a 404, on a holiday, so only days NSE
        logged as trading are asked about, or weekdays NSE has no record of.
        """
        if self.bse is None:
            return
        on_nse = self.prices.priced_by((i.id for i in routes.nse), "nse")
        wanted = routes.bse + [i for i in routes.nse if i.id not in on_nse]
        trading = [d for d in days if self._nse_traded(d)]
        self._daily_files(self.bse, {i.isin: i.id for i in wanted}, trading, report,
                          skip_settled=skip_settled)

    def _nse_traded(self, day: date) -> bool:
        outcome = self.log.outcome_for(self.nse.source, day)
        if outcome is None:
            return day.weekday() < 5
        return outcome is FetchOutcome.OK

    def _amfi_latest(self, instruments: list[Instrument], report: FetchReport) -> None:
        if not instruments:
            return
        self._pace()
        try:
            quotes = self.amfi.fetch_latest()
        except Exception as exc:
            report.failures.append(f"amfi: {exc}")
            return
        for instrument in instruments:
            self._answered.add(instrument.id)
            if (quote := quotes.get(instrument.amfi_scheme_code)) is not None:
                self._store(instrument.id, quote, report)
        self.session.commit()

    def _fund_history(
        self, instruments: list[Instrument], start: date, end: date, report: FetchReport
    ) -> None:
        for instrument in instruments:
            self._pace()
            try:
                quotes = self.mfapi.fetch_history(instrument.amfi_scheme_code)
            except Exception as exc:
                report.failures.append(f"mfapi {instrument.id}: {exc}")
                continue
            self._answered.add(instrument.id)
            for quote in quotes:
                if start <= quote.price_date <= end:
                    self._store(instrument.id, quote, report)
            self.session.commit()


def build_price_service(session: Session, client: httpx.Client, today: date) -> PriceService:
    """The service wired to the real sources, pausing between requests.

    """
    # Exists solely for the sidecar test, which launches a subprocess against a
    # dead port and cannot inject arguments. It drops pacing and retry backoff
    # to zero, which against live NSE/BSE would hammer them. Never set it in a
    # real deployment; only this exact value counts.
    fast = os.environ.get(NO_BACKOFF_ENV) == NO_BACKOFF_VALUE
    retry = {"backoff_seconds": 0.0} if fast else {}
    return PriceService(
        session,
        nse=NseBhavcopyAdapter(client, today=today, **retry),
        bse=BseBhavcopyAdapter(client, today=today, **retry),
        amfi=AmfiNavAdapter(client),
        mfapi=MfapiHistoryAdapter(client),
        nse_index=NseIndexAdapter(client, today=today, **retry),
        today=today,
        pause=(lambda: None) if fast else (lambda: time.sleep(PAUSE_SECONDS)),
    )
