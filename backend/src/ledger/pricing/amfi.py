"""AMFI's NAVAll.txt: the latest NAV of every mutual fund scheme, in one file."""

from dataclasses import dataclass

import httpx

from ledger.pricing.base import PriceSourceError, Quote, parse_dd_mon_yyyy, positive_price

SOURCE = "amfi"
URL = "https://www.amfiindia.com/spages/NAVAll.txt"
_FIELDS = 8
_CODE, _ISIN_GROWTH, _ISIN_REINVEST, _NAME, _NAV, _DATE = 0, 1, 2, 3, 6, 7


def parse_navall(text: str) -> dict[str, Quote]:
    """Keyed by AMFI scheme code.

    A data row is a line of exactly 8 `;`-separated fields, with a numeric
    scheme code and a positive NAV. Every other line -- the header, category
    headings, the single-space blank lines -- is skipped. splitlines() takes
    the file's CRLF endings in its stride. Each NAV keeps its own date:
    wound-up schemes carry NAVs years old, and filing one under today's date
    would present a dead fund's price as current.
    """
    quotes: dict[str, Quote] = {}
    for line in text.splitlines():
        fields = line.split(";")
        if len(fields) != _FIELDS:
            continue
        code, nav = fields[_CODE].strip(), positive_price(fields[_NAV])
        if not code.isdigit() or nav is None:
            continue
        try:
            nav_date = parse_dd_mon_yyyy(fields[_DATE])
        except ValueError:
            continue
        quotes[code] = Quote(code, nav_date, nav, SOURCE)
    return quotes


@dataclass(frozen=True)
class SchemeInfo:
    code: str  # AMFI scheme code
    name: str  # scheme name as NAVAll prints it


def parse_navall_isins(text: str) -> dict[str, SchemeInfo]:
    """Keyed by every ISIN on a data row (growth/payout and reinvestment).

    Rows are recognised as in parse_navall. NAVAll prints `-`, or nothing,
    where a scheme has no ISIN; those never become keys.
    """
    index: dict[str, SchemeInfo] = {}
    for line in text.splitlines():
        fields = line.split(";")
        if len(fields) != _FIELDS or not fields[_CODE].strip().isdigit():
            continue
        info = SchemeInfo(fields[_CODE].strip(), fields[_NAME].strip())
        for isin in (fields[_ISIN_GROWTH], fields[_ISIN_REINVEST]):
            isin = isin.strip()
            if isin and isin != "-":
                index[isin] = info
    return index


class AmfiNavAdapter:
    source = SOURCE

    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    def supports(self, instrument) -> bool:
        return bool(instrument.amfi_scheme_code)

    def _download(self) -> str:
        try:
            response = self.client.get(URL)
        except httpx.HTTPError as exc:
            raise PriceSourceError(f"AMFI unreachable: {type(exc).__name__}: {exc}") from exc
        if response.status_code != 200:
            raise PriceSourceError(f"AMFI returned HTTP {response.status_code}")
        # Decoded explicitly as UTF-8, whatever the headers claim. The only
        # non-ASCII bytes observed sit in headings the parsers skip anyway.
        return response.content.decode("utf-8", errors="replace")

    def fetch_latest(self) -> dict[str, Quote]:
        text = self._download()
        try:
            quotes = parse_navall(text)
        except PriceSourceError:
            raise
        except Exception as exc:
            raise PriceSourceError(f"AMFI sent an unreadable response: {exc}") from exc
        if not quotes:
            raise PriceSourceError("AMFI returned no NAV rows")
        return quotes

    def fetch_isin_index(self) -> dict[str, SchemeInfo]:
        text = self._download()
        try:
            index = parse_navall_isins(text)
        except Exception as exc:
            raise PriceSourceError(f"AMFI sent an unreadable response: {exc}") from exc
        if not index:
            raise PriceSourceError("AMFI returned no scheme ISINs")
        return index
