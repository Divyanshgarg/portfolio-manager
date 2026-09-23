"""Yahoo Finance, for index closes only.

Yahoo's close for an equity is back-adjusted for later splits and bonuses:
HDFC Bank's 18-Sep-2024 close reads 847.40 there, against the 1,694.80 it
actually traded at. The ledger already applies those actions to quantity,
so an adjusted price would count each one twice. This adapter therefore
supports only exchange == "INDEX". Indices do not split.
"""

import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from urllib.parse import quote as url_quote
from zoneinfo import ZoneInfo

import httpx

from ledger.clock import INDIA
from ledger.domain.money import money
from ledger.pricing.base import PriceSourceError, Quote

SOURCE = "yahoo-index"
_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"


def parse_chart(text: str) -> list[Quote]:
    """Daily closes, oldest first.

    Every null bar is skipped wherever it falls. Each bar is dated in the
    exchange's own timezone, as Yahoo reports it. parse_float=Decimal keeps
    each close off the float path; money() then rounds float32 artefacts such
    as 23270.599609375 to the published 23270.60.
    """
    payload = json.loads(text, parse_float=Decimal)
    chart = payload.get("chart") or {}
    if chart.get("error"):
        raise PriceSourceError(f"Yahoo error: {chart['error']}")
    results = chart.get("result") or []
    if not results:
        raise PriceSourceError("Yahoo returned no result")
    result = results[0]
    zone = ZoneInfo(result["meta"]["exchangeTimezoneName"])
    symbol = result["meta"]["symbol"]
    stamps = result.get("timestamp") or []
    closes = result["indicators"]["quote"][0].get("close") or []

    by_date: dict[date, Quote] = {}
    for stamp, close in zip(stamps, closes, strict=True):
        if close is None:
            continue
        day = datetime.fromtimestamp(stamp, zone).date()
        by_date[day] = Quote(symbol, day, money(close), SOURCE)
    return [by_date[day] for day in sorted(by_date)]


def _indian_midnight(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=INDIA).timestamp())


class YahooIndexAdapter:
    source = SOURCE

    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    def supports(self, instrument) -> bool:
        """Indices only. This is what keeps adjusted equity prices out of the store.

        Every Yahoo index symbol starts with "^", so requiring it stops a
        mistyped exchange="INDEX" equity from bringing in an adjusted price.
        """
        return (
            instrument.exchange == "INDEX"
            and bool(instrument.symbol)
            and instrument.symbol.startswith("^")
        )

    def fetch_history(self, symbol: str, start: date, end: date) -> list[Quote]:
        params = {
            "period1": _indian_midnight(start),
            "period2": _indian_midnight(end + timedelta(days=1)),
            "interval": "1d",
        }
        url = _CHART.format(symbol=url_quote(symbol, safe=""))
        try:
            response = self.client.get(url, params=params)
        except httpx.HTTPError as exc:
            raise PriceSourceError(f"Yahoo unreachable: {type(exc).__name__}: {exc}") from exc
        if response.status_code != 200:
            raise PriceSourceError(f"Yahoo returned HTTP {response.status_code} for {symbol}")
        try:
            quotes = parse_chart(response.text)
        except PriceSourceError:
            raise
        except Exception as exc:
            raise PriceSourceError(f"Yahoo sent an unreadable response for {symbol}: {exc}") from exc
        if any(q.key != symbol for q in quotes):
            raise PriceSourceError(f"Yahoo answered for another symbol than {symbol}")
        return [q for q in quotes if start <= q.price_date <= end]
