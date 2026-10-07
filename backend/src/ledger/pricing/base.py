"""Shapes and helpers shared by every price-source adapter."""

import io
import zipfile
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from ledger.domain.money import price

# A fixed table, not strftime("%b"): %b follows the process locale, while NSE's
# URLs and the dates in NSE's and AMFI's files always use these abbreviations.
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN",
          "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")


class PriceSourceError(RuntimeError):
    """A source could not be reached, or sent something that cannot be parsed."""


@dataclass(frozen=True, slots=True)
class Quote:
    """One close or NAV, keyed the way its source keys it.

    `key` is an ISIN for NSE equities, an AMFI scheme code for AMFI and mfapi,
    and a normalised index name for NSE indices. The service maps the key to
    an instrument.
    """

    key: str
    price_date: date
    close: Decimal
    source: str


def parse_dd_mon_yyyy(text: str) -> date:
    """`12-MAR-2021` (NSE legacy) or `22-Sep-2026` (AMFI). Raises ValueError."""
    day, mon, year = text.strip().split("-")
    return date(int(year), MONTHS.index(mon.upper()) + 1, int(day))


def positive_price(text: str) -> Decimal | None:
    """A close or NAV, or None when the cell holds no usable price.

    Sources print placeholders such as `-` or `N.A.` for a missing value.
    Those, blanks, zero, negatives and non-finite values all mean "no price".
    """
    try:
        value = Decimal(text.strip())
    except InvalidOperation:
        return None
    if not value.is_finite() or value <= 0:
        return None
    return price(value)


def unzip_single_csv(data: bytes) -> str:
    """The text of the one file inside a bhavcopy zip.

    Raises PriceSourceError for anything else, in particular for the HTML
    page NSE sometimes serves with a 200 in place of the zip.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = zf.namelist()
            if len(names) != 1:
                raise PriceSourceError(f"expected one file in the zip, found {names}")
            return zf.read(names[0]).decode("utf-8-sig")
    except zipfile.BadZipFile as exc:
        raise PriceSourceError(f"not a zip file: {data[:60]!r}") from exc
