from datetime import date
from decimal import Decimal

import httpx
import pytest

from ledger.models import Instrument
from ledger.pricing.amfi import AmfiNavAdapter, SchemeInfo, parse_navall, parse_navall_isins
from ledger.pricing.base import PriceSourceError
from ledger.pricing.http import make_client
from ledger.pricing.mfapi import MfapiHistoryAdapter, parse_mfapi

# Real extracts from NAVAll.txt, 2026-09-23. The blank lines really are a
# single space, and the file really uses CRLF. ’ is the curly apostrophe
# the real heading carries.
NAVALL_HEADER = "Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Plan;Option;Net Asset Value;Date"
FLEXI_DIRECT = "118955;INF179K01UT0;-;HDFC Flexi Cap Fund;Direct Plan;Growth Option;2243.014;22-Sep-2026"
FLEXI_REGULAR = "101762;INF179K01608;-;HDFC Flexi Cap Fund;Regular Plan;Growth Option;2036.066;22-Sep-2026"
TRAILING_DOT = "150939;INF209KB11P2;-;Aditya Birla Sun Life Crisil IBX 60:40 SDL+ AAA PSU APR 2026 Index Fund;;;10.;30-Apr-2026"
WOUND_UP = "138336;INF223J01WZ1;-;PGIM India Corporate Bond Fund;;;24.9334;01-Aug-2016"
NAVALL = "\r\n".join([
    NAVALL_HEADER,
    " ",
    "Open Ended Schemes(Children’s Fund - Childrens' Fund)",
    " ",
    FLEXI_DIRECT, FLEXI_REGULAR, TRAILING_DOT, WOUND_UP,
]) + "\r\n"

# Real response from api.mfapi.in/mf/118955, 2026-09-23, trimmed to three points.
MFAPI_118955 = (
    '{"meta": {"fund_house": "HDFC Mutual Fund", "scheme_type": "Open Ended Schemes", '
    '"scheme_category": "Equity Scheme - Flexi Cap Fund", "scheme_code": 118955, '
    '"scheme_name": "HDFC Flexi Cap Fund - Direct Plan - Growth Option", '
    '"isin_growth": "INF179K01UT0", "isin_div_reinvestment": null}, '
    '"data": [{"date": "18-09-2026", "nav": "2242.75700"}, '
    '{"date": "17-09-2026", "nav": "2226.71000"}, '
    '{"date": "16-09-2026", "nav": "2216.85300"}], "status": "SUCCESS"}'
)


def client_for(handler):
    return make_client(transport=httpx.MockTransport(handler))


def test_navall_prices_a_scheme_by_its_code_on_the_navs_own_date():
    quote = parse_navall(NAVALL)["118955"]

    assert quote.close == Decimal("2243.0140")
    assert quote.price_date == date(2026, 9, 22)
    assert quote.source == "amfi"


def test_navall_reads_a_nav_printed_with_a_trailing_dot():
    assert parse_navall(NAVALL)["150939"].close == Decimal("10.0000")


def test_navall_keeps_an_old_nav_under_its_own_date_not_today():
    assert parse_navall(NAVALL)["138336"].price_date == date(2016, 8, 1)


def test_navall_keeps_only_the_data_rows():
    assert set(parse_navall(NAVALL)) == {"118955", "101762", "150939", "138336"}


def test_navall_skips_a_row_with_the_wrong_field_count_or_no_nav():
    seven_fields = FLEXI_DIRECT.replace(";Growth Option;", ";")
    nine_fields = FLEXI_DIRECT + ";x"
    no_nav = FLEXI_REGULAR.replace(";2036.066;", ";N.A.;")
    assert seven_fields.count(";") == 6
    assert nine_fields.count(";") == 8

    parsed = parse_navall("\r\n".join([NAVALL_HEADER, seven_fields, nine_fields, no_nav]))
    assert parsed == {}


def test_navall_skips_a_row_with_a_non_numeric_scheme_code():
    non_numeric_code = FLEXI_DIRECT.replace("118955;", "AB8955;", 1)

    quotes = parse_navall("\r\n".join([NAVALL_HEADER, non_numeric_code]))

    assert quotes == {}


def test_amfi_follows_the_redirect_to_the_portal():
    """www.amfiindia.com answers with a 302 to portal.amfiindia.com."""
    def handler(request):
        if request.url.host == "www.amfiindia.com":
            return httpx.Response(
                302, headers={"location": "https://portal.amfiindia.com/spages/NAVAll.txt"}
            )
        return httpx.Response(200, content=NAVALL.encode("utf-8"))

    quotes = AmfiNavAdapter(client_for(handler)).fetch_latest()

    assert quotes["118955"].close == Decimal("2243.0140")


def test_amfi_an_http_error_raises():
    adapter = AmfiNavAdapter(client_for(lambda request: httpx.Response(500)))
    with pytest.raises(PriceSourceError, match="500"):
        adapter.fetch_latest()


def test_amfi_a_page_with_no_nav_rows_raises():
    adapter = AmfiNavAdapter(client_for(lambda request: httpx.Response(200, text="<html>maintenance</html>")))
    with pytest.raises(PriceSourceError, match="no NAV rows"):
        adapter.fetch_latest()


def test_amfi_unreachable_raises():
    def handler(request):
        raise httpx.ConnectError("connection refused")

    with pytest.raises(PriceSourceError, match="unreachable"):
        AmfiNavAdapter(client_for(handler)).fetch_latest()


def test_amfi_fetch_latest_survives_a_response_with_invalid_utf8_bytes():
    """One stray invalid byte, spliced into the category heading NAVALL

    carries. The heading isn't a data row -- the parser already discards it
    for having no `;` fields -- so a byte that only breaks strict UTF-8
    decoding must not stop the four real quotes from coming back.
    """
    good_bytes = NAVALL.encode("utf-8")
    marker = b"Schemes("
    idx = good_bytes.index(marker) + len(marker)
    corrupted = good_bytes[:idx] + b"\xff" + good_bytes[idx:]

    adapter = AmfiNavAdapter(client_for(lambda request: httpx.Response(200, content=corrupted)))
    quotes = adapter.fetch_latest()

    assert set(quotes) == {"118955", "101762", "150939", "138336"}


# NAVAll rows with both ISINs filled are the payout/reinvestment dividend
# schemes; the sample above has none, so this row is shaped like them.
DIVIDEND_SCHEME = "100001;INF000A01011;INF000A01029;Example Dividend Fund;Regular Plan;Dividend Option;12.5;22-Sep-2026"


def test_isin_index_maps_the_growth_isin_to_scheme_code_and_name():
    index = parse_navall_isins(NAVALL)

    assert index["INF179K01UT0"] == SchemeInfo("118955", "HDFC Flexi Cap Fund")


def test_isin_index_maps_both_isins_of_one_row_to_the_same_scheme():
    index = parse_navall_isins(NAVALL + DIVIDEND_SCHEME + "\r\n")

    expected = SchemeInfo("100001", "Example Dividend Fund")
    assert index["INF000A01011"] == expected
    assert index["INF000A01029"] == expected


def test_isin_index_skips_dash_and_blank_isins_and_non_data_lines():
    blank = "100002;;  ;Blank ISIN Fund;;;1.0;22-Sep-2026"
    index = parse_navall_isins(NAVALL + blank + "\r\n")

    assert set(index) == {"INF179K01UT0", "INF179K01608", "INF209KB11P2", "INF223J01WZ1"}


def test_amfi_fetch_isin_index_downloads_and_indexes():
    adapter = AmfiNavAdapter(client_for(lambda request: httpx.Response(200, content=NAVALL.encode())))

    assert adapter.fetch_isin_index()["INF179K01608"].code == "101762"


def test_amfi_fetch_isin_index_http_error_raises():
    adapter = AmfiNavAdapter(client_for(lambda request: httpx.Response(500)))
    with pytest.raises(PriceSourceError, match="500"):
        adapter.fetch_isin_index()


@pytest.mark.parametrize("scheme_code, supported", [("118955", True), (None, False)])
def test_fund_sources_price_an_instrument_with_a_scheme_code(scheme_code, supported):
    instrument = Instrument(id="X", amfi_scheme_code=scheme_code, name="X",
                            asset_class="EQUITY", valuation_method="MARKET_PRICE")
    assert AmfiNavAdapter(None).supports(instrument) is supported
    assert MfapiHistoryAdapter(None).supports(instrument) is supported


def test_mfapi_history_is_oldest_first_with_navs_to_four_places():
    quotes = parse_mfapi(MFAPI_118955)

    assert [(q.price_date, q.close) for q in quotes] == [
        (date(2026, 9, 16), Decimal("2216.8530")),
        (date(2026, 9, 17), Decimal("2226.7100")),
        (date(2026, 9, 18), Decimal("2242.7570")),
    ]
    assert {q.key for q in quotes} == {"118955"}
    assert {q.source for q in quotes} == {"mfapi"}


def test_mfapi_a_nav_sent_as_a_json_number_never_passes_through_a_float():
    """Constructed. 1.00004999999999999999 rounds DOWN to 1.0000 exactly.

    Through a float it becomes 1.00005, which rounds half-up to 1.0001, so
    this fails unless the JSON is parsed with parse_float=Decimal.
    """
    text = MFAPI_118955.replace('"nav": "2242.75700"', '"nav": 1.00004999999999999999')

    assert parse_mfapi(text)[-1].close == Decimal("1.0000")


def test_mfapi_a_status_other_than_success_raises():
    with pytest.raises(PriceSourceError, match="status"):
        parse_mfapi(MFAPI_118955.replace('"SUCCESS"', '"FAIL"'))


def test_mfapi_adapter_forwards_a_status_error_without_wrapping_it():
    """parse_mfapi's own PriceSourceError (a bad status) must pass through

    fetch_history unchanged, not get caught by the generic except clause and
    re-raised with an "unreadable" message.
    """
    adapter = MfapiHistoryAdapter(
        client_for(lambda request: httpx.Response(200, text=MFAPI_118955.replace('"SUCCESS"', '"FAIL"')))
    )

    with pytest.raises(PriceSourceError, match="status") as excinfo:
        adapter.fetch_history("118955")

    assert "unreadable" not in str(excinfo.value)


def test_mfapi_skips_a_point_with_no_usable_nav():
    text = MFAPI_118955.replace('"nav": "2226.71000"', '"nav": "N.A."')

    quotes = parse_mfapi(text)

    assert [q.price_date for q in quotes] == [date(2026, 9, 16), date(2026, 9, 18)]
    assert all(q.close is not None for q in quotes)


def test_mfapi_adapter_asks_for_the_scheme_and_returns_its_history():
    requested = []

    def handler(request):
        requested.append(str(request.url))
        return httpx.Response(200, text=MFAPI_118955)

    quotes = MfapiHistoryAdapter(client_for(handler)).fetch_history("118955")

    assert requested == ["https://api.mfapi.in/mf/118955"]
    assert len(quotes) == 3


def test_mfapi_an_answer_for_another_scheme_raises():
    adapter = MfapiHistoryAdapter(client_for(lambda request: httpx.Response(200, text=MFAPI_118955)))
    with pytest.raises(PriceSourceError, match="another scheme"):
        adapter.fetch_history("101762")


def test_mfapi_an_http_error_raises():
    adapter = MfapiHistoryAdapter(client_for(lambda request: httpx.Response(404)))
    with pytest.raises(PriceSourceError, match="404"):
        adapter.fetch_history("118955")


def test_mfapi_an_unreadable_response_raises():
    adapter = MfapiHistoryAdapter(client_for(lambda request: httpx.Response(200, text="<html>")))
    with pytest.raises(PriceSourceError, match="unreadable"):
        adapter.fetch_history("118955")
