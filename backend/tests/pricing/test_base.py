import io
import zipfile
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx
import pytest

from ledger.clock import INDIA, today_in_india
from ledger.pricing.base import (
    PriceSourceError,
    parse_dd_mon_yyyy,
    positive_price,
    unzip_single_csv,
)
from ledger.pricing.http import make_client

from .samples import UDIFF_CSV, zipped


@pytest.mark.parametrize("text, expected", [
    ("10.", Decimal("10.0000")),        # AMFI prints some NAVs with a trailing dot
    ("731.00", Decimal("731.0000")),
    (" 24.9334 ", Decimal("24.9334")),
])
def test_positive_price_parses_a_real_close(text, expected):
    assert positive_price(text) == expected


@pytest.mark.parametrize("text", ["", "-", "N.A.", "0", "-5", "nan", "Infinity"])
def test_positive_price_treats_placeholders_and_non_positive_values_as_no_price(text):
    assert positive_price(text) is None


@pytest.mark.parametrize("text, expected", [
    ("12-MAR-2021", date(2021, 3, 12)),   # NSE legacy
    ("22-Sep-2026", date(2026, 9, 22)),   # AMFI
    ("01-Aug-2016", date(2016, 8, 1)),
])
def test_dd_mon_yyyy_dates_parse_whatever_the_case_of_the_month(text, expected):
    assert parse_dd_mon_yyyy(text) == expected


def test_unzip_returns_the_single_csv_and_strips_a_byte_order_mark():
    assert unzip_single_csv(zipped(UDIFF_CSV)) == UDIFF_CSV
    assert unzip_single_csv(zipped("﻿" + UDIFF_CSV)) == UDIFF_CSV


def test_unzip_rejects_the_html_page_nse_sometimes_serves_instead():
    with pytest.raises(PriceSourceError, match="not a zip"):
        unzip_single_csv(b"<html><body>Resource not found</body></html>")


def test_unzip_rejects_a_zip_holding_more_than_one_file():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("a.csv", "x")
        zf.writestr("b.csv", "y")
    with pytest.raises(PriceSourceError, match="expected one file"):
        unzip_single_csv(buffer.getvalue())


def test_the_client_sends_a_browser_user_agent_and_follows_redirects():
    seen = []

    def handler(request):
        seen.append((request.url.host, request.headers["user-agent"]))
        if request.url.host == "www.example.org":
            return httpx.Response(302, headers={"location": "https://portal.example.org/f.txt"})
        return httpx.Response(200, text="done")

    with make_client(transport=httpx.MockTransport(handler)) as client:
        response = client.get("https://www.example.org/f.txt")

    assert response.text == "done"
    assert [host for host, _ in seen] == ["www.example.org", "portal.example.org"]
    assert all(ua.startswith("Mozilla/5.0") for _, ua in seen)


def test_today_is_taken_in_india_not_utc():
    """20:00 UTC on the 17th is already 01:30 on the 18th in India.

    The date decides whether a 404 means "holiday" or "not published yet",
    so taking it in UTC would misfile an evening's fetch.
    """
    evening_utc = datetime(2026, 9, 17, 20, 0, tzinfo=ZoneInfo("UTC"))
    assert today_in_india(evening_utc) == date(2026, 9, 18)
    assert INDIA.key == "Asia/Kolkata"
