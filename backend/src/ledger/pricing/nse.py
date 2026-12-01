"""NSE bhavcopy: one zip per trading day, covering the whole market.

Two formats, because NSE changed format in mid-2024. Both carry the ISIN,
which is the key every quote from this module is returned under.
"""

import csv
import io
import time
from collections.abc import Callable
from datetime import date
from typing import NamedTuple

import httpx

from ledger.domain.enums import FetchOutcome
from ledger.pricing.base import (
    MONTHS,
    PriceSourceError,
    Quote,
    parse_dd_mon_yyyy,
    positive_price,
    unzip_single_csv,
)

UDIFF_SOURCE = "nse-udiff"
LEGACY_SOURCE = "nse-legacy"

_UDIFF_COLUMNS = frozenset({"TradDt", "ISIN", "SctySrs", "ClsPric"})
_LEGACY_COLUMNS = frozenset({"SERIES", "CLOSE", "TIMESTAMP", "ISIN"})


def _cell(row: dict, name: str) -> str:
    # csv.DictReader fills a short row's missing cells with None.
    return (row.get(name) or "").strip()


def _reader(text: str, required: frozenset[str]) -> csv.DictReader:
    """Refuse a file of the other format outright.

    Without this, a UDiFF file handed to the legacy parser would yield zero
    quotes and read as a quiet, empty trading day.
    """
    reader = csv.DictReader(io.StringIO(text))
    missing = required - set(reader.fieldnames or ())
    if missing:
        raise PriceSourceError(f"bhavcopy is missing columns {sorted(missing)}")
    return reader


def _keep(found: dict[str, tuple[str, Quote]], series: str, quote: Quote) -> None:
    """One quote per ISIN, and the EQ one when there is a choice.

    On 18-Sep-2026 ENTERO appeared as a BL block deal at 1695.00 BEFORE its
    EQ row closing at 1732.30, so first-row-wins would store a block-deal
    price. Non-EQ ISINs are kept: an SGB trades under GB and needs a price.
    """
    current = found.get(quote.key)
    if current is None or (series == "EQ" and current[0] != "EQ"):
        found[quote.key] = (series, quote)


def parse_udiff(text: str, source: str = UDIFF_SOURCE) -> dict[str, Quote]:
    """UDiFF is the exchanges' common format: BSE's bhavcopy reads the same way."""
    found: dict[str, tuple[str, Quote]] = {}
    for row in _reader(text, _UDIFF_COLUMNS):
        isin, close = _cell(row, "ISIN"), positive_price(_cell(row, "ClsPric"))
        if not isin or close is None:
            continue
        trade_date = date.fromisoformat(_cell(row, "TradDt"))
        _keep(found, _cell(row, "SctySrs"), Quote(isin, trade_date, close, source))
    return {isin: quote for isin, (_, quote) in found.items()}


def parse_legacy(text: str) -> dict[str, Quote]:
    found: dict[str, tuple[str, Quote]] = {}
    for row in _reader(text, _LEGACY_COLUMNS):
        isin, close = _cell(row, "ISIN"), positive_price(_cell(row, "CLOSE"))
        if not isin or close is None:
            continue
        trade_date = parse_dd_mon_yyyy(_cell(row, "TIMESTAMP"))
        _keep(found, _cell(row, "SERIES"), Quote(isin, trade_date, close, LEGACY_SOURCE))
    return {isin: quote for isin, (_, quote) in found.items()}


_ARCHIVE = "https://nsearchives.nseindia.com/content"
# 429 is rate limiting, which backoff is exactly the answer to.
_RETRYABLE = frozenset({429, 500, 502, 503, 504})


def udiff_url(day: date) -> str:
    return f"{_ARCHIVE}/cm/BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"


def legacy_url(day: date) -> str:
    mon = MONTHS[day.month - 1]
    return f"{_ARCHIVE}/historical/EQUITIES/{day.year}/{mon}/cm{day.day:02d}{mon}{day.year}bhav.csv.zip"


class DayResult(NamedTuple):
    """What one date's fetch established.

    `outcome` None means "not published yet": today's file, before NSE's
    evening upload. It must not be recorded, or backfill would treat a real
    trading day as settled and skip it for good.
    """

    outcome: FetchOutcome | None
    quotes: dict[str, Quote]
    detail: str | None = None


class NseArchiveClient:
    """HTTP access to nsearchives.nseindia.com, shared by every NSE file.

    Retries transient failures with backoff, and knows that a 404 for a past
    day means "no trading" while a 404 for today means "not published yet".
    """

    # Sent with each request, on top of the shared client's own headers.
    request_headers: dict[str, str] | None = None

    def __init__(
        self,
        client: httpx.Client,
        *,
        today: date,
        sleep: Callable[[float], None] = time.sleep,
        attempts: int = 3,
        backoff_seconds: float = 2.0,
    ) -> None:
        self.client = client
        self.today = today
        self.sleep = sleep
        self.attempts = attempts
        self.backoff_seconds = backoff_seconds

    def _no_file(self, day: date) -> DayResult:
        if day < self.today:
            return DayResult(FetchOutcome.NO_TRADING, {})
        return DayResult(None, {}, "not published yet")

    def _get(self, url: str) -> httpx.Response:
        """GET with retries on transient failure, returning the last response.

        A 404 is an answer, not a failure, so it is returned at once. A
        network error that survives every attempt is raised.
        """
        for attempt in range(1, self.attempts + 1):
            try:
                response = self.client.get(url, headers=self.request_headers)
            except httpx.TransportError:
                if attempt == self.attempts:
                    raise
            else:
                if response.status_code not in _RETRYABLE or attempt == self.attempts:
                    return response
            self.sleep(self.backoff_seconds * 2 ** (attempt - 1))
        raise AssertionError("unreachable")


class NseBhavcopyAdapter(NseArchiveClient):
    source = "nse"

    def supports(self, instrument) -> bool:
        return instrument.exchange == "NSE" and bool(instrument.isin)

    def fetch_day(self, day: date) -> DayResult:
        try:
            response = self._get(udiff_url(day))
            parser = parse_udiff
            if response.status_code == 404:
                response = self._get(legacy_url(day))
                parser = parse_legacy
                if response.status_code == 404:
                    return self._no_file(day)
            if response.status_code != 200:
                return DayResult(
                    FetchOutcome.FAILED, {}, f"HTTP {response.status_code} from {response.url}"
                )
        except (httpx.HTTPError, PriceSourceError, ValueError) as exc:
            return DayResult(FetchOutcome.FAILED, {}, f"{type(exc).__name__}: {exc}")

        # A 200 response is no guarantee the body is readable: a field over
        # csv's 128 KiB limit raises _csv.Error, a corrupt deflate stream
        # raises zlib.error, neither of which is a ValueError, PriceSourceError
        # or httpx.HTTPError. FAILED is always the safe outcome here: the day
        # is retried, and never skipped.
        try:
            quotes = parser(unzip_single_csv(response.content))
        except Exception as exc:
            return DayResult(FetchOutcome.FAILED, {}, f"{type(exc).__name__}: {exc}")

        foreign = sorted({q.price_date for q in quotes.values()} - {day})
        if foreign:
            return DayResult(
                FetchOutcome.FAILED, {}, f"the file for {day} carries closes dated {foreign}"
            )
        return DayResult(FetchOutcome.OK, quotes)
