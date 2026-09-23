"""AMFI's NAVAll.txt: the latest NAV of every mutual fund scheme, in one file."""

import httpx

from ledger.pricing.base import PriceSourceError, Quote, parse_dd_mon_yyyy, positive_price

SOURCE = "amfi"
URL = "https://www.amfiindia.com/spages/NAVAll.txt"
_FIELDS = 8
_CODE, _NAV, _DATE = 0, 6, 7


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


class AmfiNavAdapter:
    source = SOURCE

    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    def supports(self, instrument) -> bool:
        return bool(instrument.amfi_scheme_code)

    def fetch_latest(self) -> dict[str, Quote]:
        try:
            response = self.client.get(URL)
        except httpx.HTTPError as exc:
            raise PriceSourceError(f"AMFI unreachable: {type(exc).__name__}: {exc}") from exc
        if response.status_code != 200:
            raise PriceSourceError(f"AMFI returned HTTP {response.status_code}")
        # Decoded explicitly as UTF-8, whatever the headers claim. The only
        # non-ASCII bytes observed sit in headings the parser skips anyway.
        try:
            quotes = parse_navall(response.content.decode("utf-8", errors="replace"))
        except PriceSourceError:
            raise
        except Exception as exc:
            raise PriceSourceError(f"AMFI sent an unreadable response: {exc}") from exc
        if not quotes:
            raise PriceSourceError("AMFI returned no NAV rows")
        return quotes
