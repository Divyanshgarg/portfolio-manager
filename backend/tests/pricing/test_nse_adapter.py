import io
import struct
import zipfile
from datetime import date

import httpx
import pytest

from ledger.domain.enums import FetchOutcome
from ledger.models import Instrument
from ledger.pricing.http import make_client
from ledger.pricing.nse import NseBhavcopyAdapter, legacy_url, udiff_url

from .samples import LEGACY_CSV, UDIFF_CSV, UDIFF_HDFCBANK, UDIFF_HEADER, zipped

TODAY = date(2026, 9, 23)
FRIDAY = date(2026, 9, 18)       # the day UDIFF_CSV is from
SUNDAY = date(2026, 9, 20)
LEGACY_DAY = date(2021, 3, 12)   # the day LEGACY_CSV is from


def not_found():
    return httpx.Response(404, text="<html><body>Not Found</body></html>")


def adapter(answers, today=TODAY, attempts=3):
    """An adapter whose HTTP is answered from a table, never the network.

    `answers` maps a URL to a response, an exception, or a list of those
    served in turn. Any URL not listed gets a 404, as NSE gives for a date
    with no file. `attempts` defaults to the adapter's own default (3); pass
    a different value to exercise more retries than that default triggers.
    """
    requested, sleeps = [], []

    def handler(request):
        url = str(request.url)
        requested.append(url)
        answer = answers.get(url) or not_found()
        if isinstance(answer, list):
            answer = answer.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    nse = NseBhavcopyAdapter(
        make_client(transport=httpx.MockTransport(handler)),
        today=today,
        sleep=sleeps.append,
        attempts=attempts,
    )
    return nse, requested, sleeps


def ok(text):
    return httpx.Response(200, content=zipped(text))


def test_a_trading_day_is_read_from_the_udiff_file():
    nse, requested, _ = adapter({udiff_url(FRIDAY): ok(UDIFF_CSV)})

    result = nse.fetch_day(FRIDAY)

    assert result.outcome is FetchOutcome.OK
    assert str(result.quotes["INE040A01034"].close) == "731.0000"
    assert requested == [udiff_url(FRIDAY)]   # legacy never asked


def test_a_day_from_before_udiff_falls_back_to_the_legacy_file():
    nse, requested, _ = adapter({legacy_url(LEGACY_DAY): ok(LEGACY_CSV)})

    result = nse.fetch_day(LEGACY_DAY)

    assert result.outcome is FetchOutcome.OK
    assert result.quotes["INE040A01034"].source == "nse-legacy"
    assert requested == [udiff_url(LEGACY_DAY), legacy_url(LEGACY_DAY)]


def test_a_404_for_a_past_date_is_no_trading():
    nse, _, _ = adapter({})

    result = nse.fetch_day(SUNDAY)

    assert result.outcome is FetchOutcome.NO_TRADING
    assert result.quotes == {}


def test_a_404_for_today_is_not_an_outcome_at_all():
    """Today's file 404s until the evening. It must not read as a holiday."""
    nse, _, _ = adapter({})

    assert nse.fetch_day(TODAY).outcome is None


def test_a_404_for_a_future_date_is_not_no_trading_either():
    nse, _, _ = adapter({})

    assert nse.fetch_day(date(2026, 9, 24)).outcome is None


def test_a_5xx_is_retried_with_backoff_then_failed_and_never_falls_back():
    nse, requested, sleeps = adapter(
        {udiff_url(FRIDAY): [httpx.Response(503) for _ in range(3)]}
    )

    result = nse.fetch_day(FRIDAY)

    assert result.outcome is FetchOutcome.FAILED
    assert "503" in result.detail
    assert requested == [udiff_url(FRIDAY)] * 3
    assert sleeps == [2.0, 4.0]


def test_a_5xx_that_recovers_on_retry_is_ok():
    nse, _, sleeps = adapter({udiff_url(FRIDAY): [httpx.Response(503), ok(UDIFF_CSV)]})

    assert nse.fetch_day(FRIDAY).outcome is FetchOutcome.OK
    assert sleeps == [2.0]


def test_a_429_is_retried_with_backoff_then_failed():
    nse, requested, sleeps = adapter(
        {udiff_url(FRIDAY): [httpx.Response(429) for _ in range(3)]}
    )

    result = nse.fetch_day(FRIDAY)

    assert result.outcome is FetchOutcome.FAILED
    assert "429" in result.detail
    assert requested == [udiff_url(FRIDAY)] * 3   # legacy never asked
    assert sleeps == [2.0, 4.0]


def test_backoff_doubles_on_each_retry():
    """Attempt 4 is where exponential (8.0) and linear (6.0) backoff diverge.

    With the default attempts=3 there are only ever two sleeps, and
    2 ** (k-1) == k for k = 1, 2 -- so exponential and linear backoff give
    identical numbers there. A third sleep is needed to tell them apart.
    """
    nse, _, sleeps = adapter(
        {udiff_url(FRIDAY): [httpx.Response(503) for _ in range(4)]}, attempts=4
    )

    result = nse.fetch_day(FRIDAY)

    assert result.outcome is FetchOutcome.FAILED
    assert sleeps == [2.0, 4.0, 8.0]


def test_a_connection_error_is_failed_never_no_trading():
    nse, requested, _ = adapter(
        {udiff_url(FRIDAY): [httpx.ConnectError("connection refused") for _ in range(3)]}
    )

    result = nse.fetch_day(FRIDAY)

    assert result.outcome is FetchOutcome.FAILED
    assert "ConnectError" in result.detail
    assert len(requested) == 3


def test_an_html_page_served_with_a_200_is_failed():
    nse, _, _ = adapter({udiff_url(FRIDAY): httpx.Response(200, text="<html>busy</html>")})

    result = nse.fetch_day(FRIDAY)

    assert result.outcome is FetchOutcome.FAILED
    assert "not a zip" in result.detail


def test_a_file_carrying_another_days_closes_is_failed():
    thursday = date(2026, 9, 17)
    nse, _, _ = adapter({udiff_url(thursday): ok(UDIFF_CSV)})   # the file is dated the 18th

    result = nse.fetch_day(thursday)

    assert result.outcome is FetchOutcome.FAILED
    assert result.quotes == {}


def test_a_legacy_5xx_after_a_udiff_404_is_failed():
    nse, _, _ = adapter({legacy_url(LEGACY_DAY): [httpx.Response(502) for _ in range(3)]})

    assert nse.fetch_day(LEGACY_DAY).outcome is FetchOutcome.FAILED


def test_a_field_over_the_csv_limit_is_failed():
    """A row whose FinInstrmNm is 200_000 'x's trips csv's 128 KiB field limit.

    _csv.Error is not a ValueError, httpx.HTTPError or PriceSourceError, so the
    narrow except in fetch_day must not be the only thing standing between it
    and an unhandled crash.
    """
    huge_name = "x" * 200_000
    row = UDIFF_HDFCBANK.replace("HDFC BANK LTD", huge_name)
    text = "\n".join([UDIFF_HEADER, row]) + "\n"
    nse, _, _ = adapter({udiff_url(FRIDAY): ok(text)})

    result = nse.fetch_day(FRIDAY)

    assert result.outcome is FetchOutcome.FAILED
    assert "Error" in result.detail


def _corrupted_deflate_zip(text: str, name: str = "bhavcopy.csv") -> bytes:
    """A zip like samples.zipped(), but DEFLATE-compressed with two bytes
    flipped inside the compressed stream.

    samples.zipped() stores its member uncompressed (ZIP_STORED), so
    corrupting its bytes only trips the CRC-32 check on read (BadZipFile),
    which unzip_single_csv already handles. Compressing for real means the
    same corruption breaks the deflate decoder itself, which raises
    zlib.error -- confirmed by hand at the console: offset `start + 50` lands
    inside the compressed member of this fixture and yields
    `zlib.error: Error -3 while decompressing data: invalid code lengths set`.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(name, text)
    data = bytearray(buffer.getvalue())
    name_len = struct.unpack("<H", data[26:28])[0]
    extra_len = struct.unpack("<H", data[28:30])[0]
    start = 30 + name_len + extra_len
    offset = start + 50
    data[offset] ^= 0xFF
    data[offset + 1] ^= 0xFF
    return bytes(data)


def test_a_corrupted_compressed_stream_is_failed():
    nse, _, _ = adapter(
        {udiff_url(FRIDAY): httpx.Response(200, content=_corrupted_deflate_zip(UDIFF_CSV))}
    )

    result = nse.fetch_day(FRIDAY)

    assert result.outcome is FetchOutcome.FAILED
    assert "Error" in result.detail


def test_the_udiff_url():
    assert udiff_url(FRIDAY) == (
        "https://nsearchives.nseindia.com/content/cm/"
        "BhavCopy_NSE_CM_0_0_0_20260918_F_0000.csv.zip"
    )


def test_the_legacy_url():
    assert legacy_url(LEGACY_DAY) == (
        "https://nsearchives.nseindia.com/content/historical/EQUITIES/"
        "2021/MAR/cm12MAR2021bhav.csv.zip"
    )


def test_the_legacy_url_pads_a_single_digit_day():
    assert legacy_url(date(2023, 6, 5)).endswith("/2023/JUN/cm05JUN2023bhav.csv.zip")


@pytest.mark.parametrize("exchange, isin, supported", [
    ("NSE", "INE040A01034", True),
    ("NSE", None, False),
    (None, "INE040A01034", False),
    ("INDEX", None, False),
])
def test_nse_prices_only_an_nse_listed_instrument_with_an_isin(exchange, isin, supported):
    instrument = Instrument(id="X", exchange=exchange, isin=isin, name="X",
                            asset_class="EQUITY", valuation_method="MARKET_PRICE")
    assert NseBhavcopyAdapter(None, today=TODAY).supports(instrument) is supported
