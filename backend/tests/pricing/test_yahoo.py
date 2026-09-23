from datetime import date
from decimal import Decimal

import httpx
import pytest

from ledger.models import Instrument
from ledger.pricing.base import PriceSourceError
from ledger.pricing.http import make_client
from ledger.pricing.yahoo import YahooIndexAdapter, parse_chart

# Real ^NSEI chart response, 2026-09-23, trimmed to the fields the parser
# reads. Bars: Thu 17, Fri 18, Mon 21, Tue 22 (null), Wed 23 September, each
# stamped 09:15 IST.
NSEI_CHART = (
    '{"chart": {"result": [{"meta": {"symbol": "^NSEI", "gmtoffset": 19800, '
    '"exchangeTimezoneName": "Asia/Kolkata"}, '
    '"timestamp": [1789616700, 1789703100, 1789962300, 1790048700, 1790135100], '
    '"indicators": {"quote": [{"close": [23270.599609375, 23346.400390625, '
    '23414.30078125, null, 23446.80078125]}]}}], "error": null}}'
)


def one_bar(stamp, close):
    """Constructed, in the real response's shape."""
    return (
        '{"chart": {"result": [{"meta": {"symbol": "^NSEI", '
        '"exchangeTimezoneName": "Asia/Kolkata"}, '
        f'"timestamp": [{stamp}], "indicators": {{"quote": [{{"close": [{close}]}}]}}}}], '
        '"error": null}}'
    )


def client_for(handler):
    return make_client(transport=httpx.MockTransport(handler))


def test_a_null_bar_is_skipped_wherever_it_falls():
    days = [q.price_date.day for q in parse_chart(NSEI_CHART)]
    assert days == [17, 18, 21, 23]


def test_closes_are_rounded_to_the_published_two_decimal_value():
    quotes = parse_chart(NSEI_CHART)

    assert [q.close for q in quotes] == [
        Decimal("23270.60"), Decimal("23346.40"), Decimal("23414.30"), Decimal("23446.80"),
    ]
    assert {q.key for q in quotes} == {"^NSEI"}
    assert {q.source for q in quotes} == {"yahoo-index"}


def test_a_close_never_passes_through_a_float():
    """1.00499999999999999999 rounds DOWN to 1.00 exactly.

    Through a float it becomes 1.005, which rounds half-up to 1.01.
    """
    assert parse_chart(one_bar(1789703100, "1.00499999999999999999"))[0].close == Decimal("1.00")


def test_a_bar_is_dated_in_the_exchanges_timezone_not_utc():
    """Constructed: midnight IST on the 18th is still the 17th in UTC."""
    assert parse_chart(one_bar(1789669800, "23346.40"))[0].price_date == date(2026, 9, 18)


def test_an_error_payload_raises():
    """Constructed, in the shape Yahoo uses for an unknown symbol."""
    text = '{"chart": {"result": null, "error": {"code": "Not Found", "description": "No data found"}}}'
    with pytest.raises(PriceSourceError, match="Not Found"):
        parse_chart(text)


def test_the_adapter_asks_for_daily_bars_between_indian_midnights():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, text=NSEI_CHART)

    YahooIndexAdapter(client_for(handler)).fetch_history("^NSEI", date(2026, 9, 17), date(2026, 9, 23))

    request = seen[0]
    assert b"/v8/finance/chart/%5ENSEI" in request.url.raw_path
    assert request.url.params["interval"] == "1d"
    assert request.url.params["period1"] == "1789583400"   # 2026-09-17 00:00 IST
    assert request.url.params["period2"] == "1790188200"   # 2026-09-24 00:00 IST


def test_the_adapter_returns_only_the_requested_range():
    adapter = YahooIndexAdapter(client_for(lambda request: httpx.Response(200, text=NSEI_CHART)))

    quotes = adapter.fetch_history("^NSEI", date(2026, 9, 18), date(2026, 9, 21))

    assert [q.price_date.day for q in quotes] == [18, 21]


def test_a_close_too_large_for_money_is_reported_as_unreadable():
    """decimal.InvalidOperation from money() is not a ValueError, KeyError,
    IndexError, TypeError or AttributeError, so the narrow except in
    fetch_history must not be the only thing standing between it and an
    unhandled crash."""
    text = one_bar(1789703100, "1e999999")
    adapter = YahooIndexAdapter(client_for(lambda request: httpx.Response(200, text=text)))
    with pytest.raises(PriceSourceError, match="unreadable"):
        adapter.fetch_history("^NSEI", date(2026, 9, 17), date(2026, 9, 23))


def test_a_length_mismatch_between_timestamps_and_closes_raises():
    """Misaligned arrays would file closes under the wrong dates."""
    text = NSEI_CHART.replace(", 23446.80078125]", "]")
    adapter = YahooIndexAdapter(client_for(lambda request: httpx.Response(200, text=text)))
    with pytest.raises(PriceSourceError, match="unreadable"):
        adapter.fetch_history("^NSEI", date(2026, 9, 17), date(2026, 9, 23))


def test_the_adapter_raises_on_an_http_error():
    adapter = YahooIndexAdapter(client_for(lambda request: httpx.Response(500)))
    with pytest.raises(PriceSourceError, match="500"):
        adapter.fetch_history("^NSEI", date(2026, 9, 17), date(2026, 9, 23))


def test_the_adapter_raises_when_yahoo_answers_for_another_symbol():
    adapter = YahooIndexAdapter(client_for(lambda request: httpx.Response(200, text=NSEI_CHART)))
    with pytest.raises(PriceSourceError, match="another symbol"):
        adapter.fetch_history("^BSESN", date(2026, 9, 17), date(2026, 9, 23))


@pytest.mark.parametrize("exchange, symbol, supported", [
    ("NSE", "HDFCBANK", False),       # THE guard: never an equity -- its close is adjusted
    (None, "HDFCBANK.NS", False),     # nor anything else that is not an index
    ("INDEX", "^NSEI", True),
    ("INDEX", None, False),
    ("INDEX", "HDFCBANK.NS", False),  # a mistyped exchange must not bring in an adjusted equity
])
def test_yahoo_prices_only_an_index(exchange, symbol, supported):
    instrument = Instrument(id="X", exchange=exchange, symbol=symbol, name="X",
                            asset_class="EQUITY", valuation_method="MARKET_PRICE")
    assert YahooIndexAdapter(None).supports(instrument) is supported
