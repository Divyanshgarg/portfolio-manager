"""NSE index closes: one CSV per trading day, covering every NSE index.

Replaces Yahoo as the index source (spec 2c §3). Same host, pacing, retry and
404 rules as the bhavcopy, so it shares NseArchiveClient. Quotes are keyed by
the normalised index name, which an instrument carries as its `symbol`.
"""

import csv
import io
from datetime import date, datetime

import httpx

from ledger.domain.enums import FetchOutcome
from ledger.pricing.base import PriceSourceError, Quote, positive_price
from ledger.pricing.nse import _ARCHIVE, DayResult, NseArchiveClient

INDEX_SOURCE = "nse-index"
_COLUMNS = frozenset({"Index Name", "Index Date", "Closing Index Value"})


def index_key(name: str) -> str:
    """`Nifty 50`, ` NIFTY  50 ` and `nifty 50` are one index."""
    return " ".join(name.split()).casefold()


def index_url(day: date) -> str:
    return f"{_ARCHIVE}/indices/ind_close_all_{day:%d%m%Y}.csv"


def _cell(row: dict, name: str) -> str:
    return (row.get(name) or "").strip()


def parse_index_close(text: str) -> tuple[dict[str, Quote], list[str]]:
    """Every index's close, and the indices whose rows disagree.

    NSE's file repeats some rows verbatim; those collapse. Two different
    closes for one index cannot both be right, and picking one would store a
    guess, so that index gets no price for the day.
    """
    reader = csv.DictReader(io.StringIO(text))
    missing = _COLUMNS - set(reader.fieldnames or ())
    if missing:
        raise PriceSourceError(f"index file is missing columns {sorted(missing)}")
    found: dict[str, Quote] = {}
    conflicts: set[str] = set()
    for row in reader:
        name, close = _cell(row, "Index Name"), positive_price(_cell(row, "Closing Index Value"))
        if not name or close is None:
            continue
        key = index_key(name)
        if key in conflicts:
            continue
        day = datetime.strptime(_cell(row, "Index Date"), "%d-%m-%Y").date()
        quote = Quote(key, day, close, INDEX_SOURCE)
        prior = found.get(key)
        if prior is None:
            found[key] = quote
        elif prior != quote:
            conflicts.add(key)
            del found[key]
    return found, sorted(conflicts)


class NseIndexAdapter(NseArchiveClient):
    source = INDEX_SOURCE

    def supports(self, instrument) -> bool:
        return instrument.exchange == "INDEX" and bool(instrument.symbol)

    def fetch_day(self, day: date) -> DayResult:
        try:
            response = self._get(index_url(day))
            if response.status_code == 404:
                return self._no_file(day)
            if response.status_code != 200:
                return DayResult(
                    FetchOutcome.FAILED, {}, f"HTTP {response.status_code} from {response.url}"
                )
        except (httpx.HTTPError, ValueError) as exc:
            return DayResult(FetchOutcome.FAILED, {}, f"{type(exc).__name__}: {exc}")

        # As with the bhavcopy: a 200 body may still be unreadable, and
        # FAILED is always safe because the day is retried, never skipped.
        try:
            quotes, conflicts = parse_index_close(response.content.decode("utf-8-sig"))
        except Exception as exc:
            return DayResult(FetchOutcome.FAILED, {}, f"{type(exc).__name__}: {exc}")

        foreign = sorted({q.price_date for q in quotes.values()} - {day})
        if foreign:
            dated = [d.isoformat() for d in foreign]
            return DayResult(
                FetchOutcome.FAILED, {}, f"the file for {day} carries closes dated {dated}"
            )
        detail = f"conflicting closes for: {', '.join(conflicts)}" if conflicts else None
        return DayResult(FetchOutcome.OK, quotes, detail)
