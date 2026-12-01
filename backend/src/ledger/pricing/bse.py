"""BSE bhavcopy: one CSV per trading day, in the same UDiFF format as NSE's.

BSE is a fallback. Zerodha's holdings carry no exchange, so imported equities
are marked NSE; a security listed only on BSE (NSE Ltd's own shares, for one)
is then never in NSE's file. BSE's file covers it, keyed by the same ISIN.

Unlike NSE, BSE answers a day with no file with a 200 and a web page, so a
missing file can never prove a holiday. The price service only asks BSE about
days NSE recorded as trading days, and a missing file here is a failure to
retry, never NO_TRADING.
"""

from datetime import date

import httpx

from ledger.domain.enums import FetchOutcome
from ledger.pricing.base import PriceSourceError, Quote
from ledger.pricing.nse import DayResult, NseArchiveClient, parse_udiff

SOURCE = "bse-udiff"
_ARCHIVE = "https://www.bseindia.com/download/BhavCopy/Equity"
# BSE refuses requests that don't look like they came from its own site.
_HEADERS = {"Referer": "https://www.bseindia.com/"}


def bse_url(day: date) -> str:
    return f"{_ARCHIVE}/BhavCopy_BSE_CM_0_0_0_{day:%Y%m%d}_F_0000.CSV"


def parse_bse(text: str) -> dict[str, Quote]:
    return parse_udiff(text, source=SOURCE)


class BseBhavcopyAdapter(NseArchiveClient):
    """Retries and backoff as for NSE; only the URL and the meaning of a miss differ."""

    source = "bse"
    request_headers = _HEADERS

    def supports(self, instrument) -> bool:
        return instrument.exchange == "BSE" and bool(instrument.isin)

    def _no_file(self, day: date) -> DayResult:
        if day < self.today:
            return DayResult(FetchOutcome.FAILED, {}, "no BSE bhavcopy for a trading day")
        return DayResult(None, {}, "not published yet")

    def fetch_day(self, day: date) -> DayResult:
        try:
            response = self._get(bse_url(day))
        except httpx.HTTPError as exc:
            return DayResult(FetchOutcome.FAILED, {}, f"{type(exc).__name__}: {exc}")
        if response.status_code == 404:
            return self._no_file(day)
        if response.status_code != 200:
            return DayResult(FetchOutcome.FAILED, {}, f"HTTP {response.status_code} from {response.url}")
        try:
            quotes = parse_bse(response.text)
        except PriceSourceError:
            return self._no_file(day)   # the web page BSE serves in place of a file
        except Exception as exc:
            return DayResult(FetchOutcome.FAILED, {}, f"{type(exc).__name__}: {exc}")

        foreign = sorted({q.price_date for q in quotes.values()} - {day})
        if foreign:
            return DayResult(FetchOutcome.FAILED, {}, f"the file for {day} carries closes dated {foreign}")
        return DayResult(FetchOutcome.OK, quotes)
