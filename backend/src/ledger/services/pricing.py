"""Fetch prices from every source into the price store.

This is the one service that commits. Backfill has to survive being
interrupted, so each NSE day's prices and its fetch-log entry are committed
together as soon as that day is done. Committed together, a log entry can
never say `ok` for a day whose prices were lost.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta

import httpx
from sqlalchemy.orm import Session

from ledger.domain.enums import FetchOutcome
from ledger.models import Instrument
from ledger.pricing.amfi import AmfiNavAdapter
from ledger.pricing.base import Quote
from ledger.pricing.mfapi import MfapiHistoryAdapter
from ledger.pricing.nse import DayResult, NseBhavcopyAdapter
from ledger.pricing.yahoo import YahooIndexAdapter
from ledger.repositories.instruments import InstrumentRepository
from ledger.repositories.prices import FetchLogRepository, PriceRepository

# fetch_latest re-reads a week: it spans a long weekend plus a holiday, and
# seven requests are cheap next to missing a day for a newly added instrument.
LATEST_WINDOW_DAYS = 7
PAUSE_SECONDS = 0.5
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
    unroutable: list[str] = field(default_factory=list)
    unmatched: list[str] = field(default_factory=list)


@dataclass
class _Routes:
    nse: list[Instrument] = field(default_factory=list)
    amfi: list[Instrument] = field(default_factory=list)
    yahoo: list[Instrument] = field(default_factory=list)
    unroutable: list[Instrument] = field(default_factory=list)


def _days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=n) for n in range((end - start).days + 1)]


class PriceService:
    def __init__(
        self,
        session: Session,
        *,
        nse: NseBhavcopyAdapter,
        amfi: AmfiNavAdapter,
        mfapi: MfapiHistoryAdapter,
        yahoo: YahooIndexAdapter,
        today: date,
        pause: Callable[[], None] = lambda: None,
    ) -> None:
        self.session = session
        self.nse, self.amfi, self.mfapi, self.yahoo = nse, amfi, mfapi, yahoo
        self.today = today
        self.pause = pause
        self.prices = PriceRepository(session)
        self.log = FetchLogRepository(session)

    def route(self, instrument: Instrument) -> str | None:
        """Which source prices this instrument. See the Phase 2a spec §4.

        NSE is asked first, so a listed ETF that also carries a scheme code
        is priced at its market close rather than its NAV.
        """
        if self.nse.supports(instrument):
            return "nse"
        if self.amfi.supports(instrument):
            return "amfi"
        if self.yahoo.supports(instrument):
            return "yahoo"
        return None

    def fetch_latest(self) -> FetchReport:
        routes, report = self._begin()
        start = self.today - timedelta(days=LATEST_WINDOW_DAYS - 1)
        self._nse_days(routes.nse, _days(start, self.today), report, skip_settled=False)
        self._amfi_latest(routes.amfi, report)
        self._index_history(routes.yahoo, start, self.today, report)
        return self._end(report)

    def backfill(self, start: date, end: date, force: bool = False) -> FetchReport:
        if start > end:
            raise ValueError(f"backfill start {start} is after its end {end}")
        routes, report = self._begin()
        self._nse_days(routes.nse, _days(start, end), report, skip_settled=not force)
        self._fund_history(routes.amfi, start, end, report)
        self._index_history(routes.yahoo, start, end, report)
        return self._end(report)

    # -- one run -------------------------------------------------------------

    def _begin(self) -> tuple[_Routes, FetchReport]:
        self._requests = 0
        self._written: set[str] = set()
        # Instruments whose source answered this run. Only those can be
        # "unmatched": if the source failed, that is a failure, not a miss.
        self._answered: set[str] = set()
        routes = _Routes()
        for instrument in InstrumentRepository(self.session).list_all():
            target = {"nse": routes.nse, "amfi": routes.amfi, "yahoo": routes.yahoo}.get(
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

    # -- sources -------------------------------------------------------------

    def _nse_days(
        self, instruments: list[Instrument], days: list[date], report: FetchReport,
        *, skip_settled: bool,
    ) -> None:
        if not instruments:
            return
        by_isin = {i.isin: i.id for i in instruments}
        for day in days:
            if skip_settled and self.log.outcome_for(self.nse.source, day) in _SETTLED:
                report.days_skipped += 1
                continue
            self._pace()
            try:
                result = self.nse.fetch_day(day)
            except Exception as exc:
                # An adapter bug or an escape from an unreadable response must
                # not stall the run: FAILED is retried, and never skipped.
                result = DayResult(FetchOutcome.FAILED, {}, f"{type(exc).__name__}: {exc}")
            if result.outcome is None:
                report.days_pending += 1   # not published yet: deliberately unrecorded
                continue
            if result.outcome is FetchOutcome.OK:
                self._answered.update(by_isin.values())
                for isin, instrument_id in by_isin.items():
                    if (quote := result.quotes.get(isin)) is not None:
                        self._store(instrument_id, quote, report)
                report.days_ok += 1
            elif result.outcome is FetchOutcome.NO_TRADING:
                report.days_no_trading += 1
            else:
                report.days_failed += 1
                report.failures.append(f"nse {day}: {result.detail}")
            self.log.record(self.nse.source, day, result.outcome, result.detail)
            self.session.commit()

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

    def _index_history(
        self, instruments: list[Instrument], start: date, end: date, report: FetchReport
    ) -> None:
        for instrument in instruments:
            self._pace()
            try:
                quotes = self.yahoo.fetch_history(instrument.symbol, start, end)
            except Exception as exc:
                report.failures.append(f"yahoo {instrument.id}: {exc}")
                continue
            self._answered.add(instrument.id)
            for quote in quotes:
                self._store(instrument.id, quote, report)
            self.session.commit()


def build_price_service(session: Session, client: httpx.Client, today: date) -> PriceService:
    """The service wired to the real sources, pausing between requests."""
    return PriceService(
        session,
        nse=NseBhavcopyAdapter(client, today=today),
        amfi=AmfiNavAdapter(client),
        mfapi=MfapiHistoryAdapter(client),
        yahoo=YahooIndexAdapter(client),
        today=today,
        pause=lambda: time.sleep(PAUSE_SECONDS),
    )
