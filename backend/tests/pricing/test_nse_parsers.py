from datetime import date
from decimal import Decimal

import pytest

from ledger.pricing.base import PriceSourceError
from ledger.pricing.nse import parse_legacy, parse_udiff

from .samples import (
    LEGACY_CSV,
    UDIFF_CSV,
    UDIFF_ENTERO_BL,
    UDIFF_ENTERO_EQ,
    UDIFF_HEADER,
    UDIFF_INFY,
)


def test_udiff_prices_a_stock_by_isin_at_its_as_traded_close():
    quote = parse_udiff(UDIFF_CSV)["INE040A01034"]

    assert quote.key == "INE040A01034"
    assert quote.close == Decimal("731.0000")
    assert quote.price_date == date(2026, 9, 18)
    assert quote.source == "nse-udiff"


def test_udiff_keeps_a_sovereign_gold_bond_traded_under_series_gb():
    """Filtering to EQ would drop it. ClsPric 15168.14, LastPric 15151.00."""
    assert parse_udiff(UDIFF_CSV)["IN0020200104"].close == Decimal("15168.1400")


@pytest.mark.parametrize("isin, eq_close", [
    ("INE010601016", Decimal("1732.3000")),   # ENTERO: BL 1695.00, EQ close 1732.30
    ("INE1TAE01010", Decimal("442.9000")),    # TMCV:   BL 438.00,  EQ close 442.90
])
def test_udiff_takes_the_eq_row_when_an_isin_also_trades_as_a_block_deal(isin, eq_close):
    """In the real file the BL row comes FIRST, so first-row-wins fails this.

    The EQ closes also differ from LastPric (1729.80, 440.35) and SttlmPric
    (1732.31, 442.87), so reading the wrong column fails it too.
    """
    assert parse_udiff(UDIFF_CSV)[isin].close == eq_close


def test_udiff_takes_the_eq_row_whichever_order_the_series_appear_in():
    reordered = "\n".join([UDIFF_HEADER, UDIFF_ENTERO_EQ, UDIFF_ENTERO_BL]) + "\n"
    assert parse_udiff(reordered)["INE010601016"].close == Decimal("1732.3000")


def test_udiff_skips_a_row_with_no_close():
    no_close = UDIFF_INFY.replace(",1038.00,1051.40,", ",1038.00,,")
    assert no_close != UDIFF_INFY
    text = "\n".join([UDIFF_HEADER, no_close]) + "\n"

    assert parse_udiff(text) == {}


def test_udiff_refuses_a_legacy_file_rather_than_returning_nothing():
    with pytest.raises(PriceSourceError, match="missing columns"):
        parse_udiff(LEGACY_CSV)


def test_legacy_prices_by_isin_on_the_files_own_date():
    """CLOSE is 1551.95; LAST is 1548. The close is the one to keep."""
    quote = parse_legacy(LEGACY_CSV)["INE040A01034"]

    assert quote.close == Decimal("1551.9500")
    assert quote.price_date == date(2021, 3, 12)
    assert quote.source == "nse-legacy"


def test_legacy_keeps_a_non_eq_series():
    assert parse_legacy(LEGACY_CSV)["IN0020200211"].close == Decimal("101.9000")


def test_legacy_refuses_a_udiff_file_rather_than_returning_nothing():
    with pytest.raises(PriceSourceError, match="missing columns"):
        parse_legacy(UDIFF_CSV)
