from datetime import date
from decimal import Decimal

import httpx

from ledger.domain.enums import FetchOutcome
from ledger.models import Instrument
from ledger.pricing.http import make_client
from ledger.pricing.nse_indices import (
    INDEX_SOURCE,
    NseIndexAdapter,
    index_key,
    index_url,
    parse_index_close,
)

from .samples import INDEX_CSV, INDEX_HEADER, INDEX_NIFTY50

DAY = date(2026, 10, 6)      # the day INDEX_CSV is from
TODAY = date(2026, 10, 7)


def adapter(answers, today=TODAY):
    requested = []

    def handler(request):
        url = str(request.url)
        requested.append(url)
        answer = answers.get(url) or httpx.Response(404, text="Not Found")
        if isinstance(answer, Exception):
            raise answer
        return answer

    return NseIndexAdapter(make_client(transport=httpx.MockTransport(handler)),
                           today=today, sleep=lambda _s: None), requested


def instrument(**fields):
    return Instrument(id="X", name="X", asset_class="EQUITY",
                      valuation_method="MARKET_PRICE", currency="INR", **fields)


def test_the_url_is_dated_ddmmyyyy():
    assert index_url(DAY) == (
        "https://nsearchives.nseindia.com/content/indices/ind_close_all_06102026.csv"
    )


def test_index_key_ignores_case_and_spacing():
    assert index_key("  NIFTY   50 ") == index_key("Nifty 50") == "nifty 50"


def test_the_close_is_parsed_exactly_and_keyed_by_name():
    quotes, conflicts = parse_index_close(INDEX_CSV)

    nifty = quotes["nifty 50"]
    assert nifty.close == Decimal("22776.1000")
    assert nifty.price_date == DAY
    assert nifty.source == INDEX_SOURCE
    assert quotes["nifty bank"].close == Decimal("55128.4000")
    assert conflicts == []


def test_an_identical_duplicate_row_is_collapsed():
    quotes, conflicts = parse_index_close(INDEX_CSV)

    assert list(quotes).count("nifty 50") == 1
    assert conflicts == []


def test_conflicting_duplicates_drop_that_index_and_are_reported():
    other = INDEX_NIFTY50.replace(",22776.1,220.35", ",22700.0,220.35")
    quotes, conflicts = parse_index_close("\n".join([INDEX_HEADER, INDEX_NIFTY50, other]))

    assert "nifty 50" not in quotes
    assert conflicts == ["nifty 50"]


def test_a_third_row_never_revives_an_index_already_in_conflict():
    """A, then B, then A again: the repeat of A must not look like agreement."""
    other = INDEX_NIFTY50.replace(",22776.1,220.35", ",22700.0,220.35")
    quotes, conflicts = parse_index_close(
        "\n".join([INDEX_HEADER, INDEX_NIFTY50, other, INDEX_NIFTY50])
    )

    assert "nifty 50" not in quotes
    assert conflicts == ["nifty 50"]


def test_a_blank_or_dash_close_yields_no_quote():
    rows = [INDEX_HEADER,
            "Nifty Alpha 50,06-10-2026,1,1,1,-,0,0,-,-,-,-,-",
            "Nifty IT,06-10-2026,1,1,1,,0,0,-,-,-,-,-"]
    quotes, _ = parse_index_close("\n".join(rows))

    assert quotes == {}


def test_a_trading_day_is_ok_with_its_quotes():
    nse, requested = adapter({index_url(DAY): httpx.Response(200, text=INDEX_CSV)})

    result = nse.fetch_day(DAY)

    assert result.outcome is FetchOutcome.OK
    assert result.quotes["nifty 50"].close == Decimal("22776.1000")
    assert result.detail is None
    assert requested == [index_url(DAY)]


def test_a_byte_order_mark_does_not_break_the_header():
    body = b"\xef\xbb\xbf" + INDEX_CSV.encode("utf-8")
    nse, _ = adapter({index_url(DAY): httpx.Response(200, content=body)})

    result = nse.fetch_day(DAY)

    assert result.outcome is FetchOutcome.OK
    assert "nifty 50" in result.quotes


def test_conflicts_are_ok_with_a_detail():
    other = INDEX_NIFTY50.replace(",22776.1,220.35", ",22700.0,220.35")
    body = "\n".join([INDEX_HEADER, INDEX_NIFTY50, other])
    nse, _ = adapter({index_url(DAY): httpx.Response(200, text=body)})

    result = nse.fetch_day(DAY)

    assert result.outcome is FetchOutcome.OK
    assert result.detail == "conflicting closes for: nifty 50"


def test_a_404_for_a_past_day_is_no_trading():
    nse, _ = adapter({})

    assert nse.fetch_day(DAY).outcome is FetchOutcome.NO_TRADING


def test_a_404_for_today_is_not_published_yet():
    nse, _ = adapter({})

    result = nse.fetch_day(TODAY)

    assert result.outcome is None
    assert result.detail == "not published yet"


def test_a_server_error_is_failed():
    nse, _ = adapter({index_url(DAY): httpx.Response(500, text="oops")})

    result = nse.fetch_day(DAY)

    assert result.outcome is FetchOutcome.FAILED
    assert "HTTP 500" in result.detail


def test_an_html_page_served_with_200_is_failed():
    nse, _ = adapter({index_url(DAY): httpx.Response(200, text="<html>Access Denied</html>")})

    assert nse.fetch_day(DAY).outcome is FetchOutcome.FAILED


def test_a_file_carrying_another_days_closes_is_failed():
    nse, _ = adapter({index_url(date(2026, 10, 5)): httpx.Response(200, text=INDEX_CSV)})

    result = nse.fetch_day(date(2026, 10, 5))

    assert result.outcome is FetchOutcome.FAILED
    assert "2026-10-06" in result.detail


def test_a_network_error_is_failed():
    nse, _ = adapter({index_url(DAY): httpx.ConnectError("refused")})

    assert nse.fetch_day(DAY).outcome is FetchOutcome.FAILED


def test_supports_index_instruments_with_a_symbol_only():
    nse, _ = adapter({})

    assert nse.supports(instrument(exchange="INDEX", symbol="Nifty 50")) is True
    assert nse.supports(instrument(exchange="INDEX", symbol=None)) is False
    assert nse.supports(instrument(exchange="NSE", symbol="INFY", isin="INE009A01021")) is False
