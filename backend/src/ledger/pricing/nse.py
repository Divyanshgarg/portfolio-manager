"""NSE bhavcopy: one zip per trading day, covering the whole market.

Two formats, because NSE changed format in mid-2024. Both carry the ISIN,
which is the key every quote from this module is returned under.
"""

import csv
import io
from datetime import date

from ledger.pricing.base import PriceSourceError, Quote, parse_dd_mon_yyyy, positive_price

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


def parse_udiff(text: str) -> dict[str, Quote]:
    found: dict[str, tuple[str, Quote]] = {}
    for row in _reader(text, _UDIFF_COLUMNS):
        isin, close = _cell(row, "ISIN"), positive_price(_cell(row, "ClsPric"))
        if not isin or close is None:
            continue
        trade_date = date.fromisoformat(_cell(row, "TradDt"))
        _keep(found, _cell(row, "SctySrs"), Quote(isin, trade_date, close, UDIFF_SOURCE))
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
