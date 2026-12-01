from datetime import date
from decimal import Decimal

import httpx
import pytest

from ledger.domain.enums import FetchOutcome
from ledger.models import Instrument
from ledger.pricing.base import PriceSourceError
from ledger.pricing.bse import SOURCE, BseBhavcopyAdapter, bse_url, parse_bse
from ledger.pricing.http import make_client

MONDAY = date(2026, 11, 30)   # the day BSE_CSV is from
TODAY = date(2026, 12, 1)

# Two rows of BSE's real UDiFF bhavcopy for 30-Nov-2026, trailing columns kept.
BSE_HEADER = (
    "TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,"
    "FininstrmActlXpryDt,StrkPric,OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,"
    "LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,ChngInOpnIntrst,TtlTradgVol,"
    "TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4"
)
BSE_CSV = "\n".join([
    BSE_HEADER,
    "2026-11-30,2026-11-30,CM,BSE,STK,500002,INE117A01022,ABB,A,,,,,ABB INDIA LIMITED,"
    "7107.60,7255.00,7055.00,7255.00,7255.00,7051.10,,7312.61,,,12801,91685084.00,1488,F1,1,,,,,",
    "2026-11-30,2026-11-30,CM,BSE,STK,544937,INE721I01024,NSE,A,,,,,National Stock Exchange of Ind,"
    "2359.70,2380.00,2280.10,2309.70,2309.70,2347.00,,2309.64,,,4688401,11001732966.00,195679,F1,1,,,,,",
]) + "\n"
# What BSE serves, with a 200, for a day that has no file.
HTML_PAGE = '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>BSE</title></head></html>'


def adapter(answers, today=TODAY):
    """An adapter answered from a table of URL -> response; anything else is a 404."""
    requested = []

    def handler(request):
        requested.append(str(request.url))
        return answers.get(str(request.url)) or httpx.Response(404, text="Not Found")

    bse = BseBhavcopyAdapter(make_client(transport=httpx.MockTransport(handler)),
                             today=today, sleep=lambda _: None)
    return bse, requested


def test_the_url_is_bses_daily_udiff_csv():
    assert bse_url(MONDAY) == (
        "https://www.bseindia.com/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_20261130_F_0000.CSV"
    )


def test_parse_keys_each_close_by_isin_under_the_bse_source():
    quotes = parse_bse(BSE_CSV)

    assert set(quotes) == {"INE117A01022", "INE721I01024"}
    nse = quotes["INE721I01024"]
    assert (nse.price_date, nse.close, nse.source) == (MONDAY, Decimal("2309.70"), SOURCE)


def test_parse_refuses_a_page_that_is_not_a_bhavcopy():
    with pytest.raises(PriceSourceError):
        parse_bse(HTML_PAGE)


def test_a_trading_day_is_read_from_the_csv():
    bse, requested = adapter({bse_url(MONDAY): httpx.Response(200, text=BSE_CSV)})

    result = bse.fetch_day(MONDAY)

    assert requested == [bse_url(MONDAY)]
    assert result.outcome is FetchOutcome.OK
    assert result.quotes["INE721I01024"].close == Decimal("2309.70")


@pytest.mark.parametrize("response", [
    httpx.Response(200, text=HTML_PAGE, headers={"content-type": "text/html"}),
    httpx.Response(404, text="Not Found"),
])
def test_no_file_for_a_past_day_is_a_failure_to_retry_not_a_holiday(response):
    """BSE answers a missing day with a web page, so it can never prove a holiday."""
    bse, _ = adapter({bse_url(MONDAY): response})

    result = bse.fetch_day(MONDAY)

    assert result.outcome is FetchOutcome.FAILED
    assert "no BSE bhavcopy" in result.detail


def test_no_file_for_today_is_not_published_yet():
    bse, _ = adapter({bse_url(TODAY): httpx.Response(200, text=HTML_PAGE)})

    result = bse.fetch_day(TODAY)

    assert result.outcome is None


def test_a_file_carrying_another_days_closes_is_a_failure():
    bse, _ = adapter({bse_url(TODAY): httpx.Response(200, text=BSE_CSV)}, today=date(2026, 12, 2))

    result = bse.fetch_day(TODAY)

    assert result.outcome is FetchOutcome.FAILED


def test_it_supports_equities_marked_bse_with_an_isin():
    bse, _ = adapter({})

    assert bse.supports(Instrument(exchange="BSE", isin="INE721I01024"))
    assert not bse.supports(Instrument(exchange="NSE", isin="INE721I01024"))
    assert not bse.supports(Instrument(exchange="BSE", isin=None))
