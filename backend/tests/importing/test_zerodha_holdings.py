from datetime import date
from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import load_workbook

from ledger.importing.zerodha_holdings import NotAHoldingsReport, read_holdings
from .holdings_fixture import build_holdings_xlsx

EQ_ROW = {"Symbol": "INFY", "ISIN": "INE009A01021", "Sector": "IT",
          "Quantity Available": 10, "Quantity Long Term": 6, "Average Price": 1450.5}  # fmt: skip


def test_reads_equity_and_fund_rows():
    data = build_holdings_xlsx(
        equity=[EQ_ROW],
        funds=[{"Symbol": "Parag Parikh Flexi Cap Fund - Direct Plan", "ISIN": "INF879O01027",
                "Instrument Type": "Equity - Flexi Cap", "Quantity Available": 12.345,
                "Average Price": 80.1234}])  # fmt: skip
    snap = read_holdings(data)
    assert snap.client_id == "AB1234" and snap.as_of == date(2026, 12, 1)
    eq, mf = snap.rows
    assert (eq.sheet, eq.isin, eq.quantity, eq.average_price, eq.long_term_quantity) == (
        "equity", "INE009A01021", Decimal("10.0000"), Decimal("1450.5000"), Decimal("6.0000"))
    assert (mf.sheet, mf.quantity, mf.long_term_quantity, mf.category) == (
        "mf", Decimal("12.3450"), None, "Equity - Flexi Cap")  # fmt: skip
    assert eq.row_number == 24 and eq.flags == ()
    assert snap.reported_invested["equity"] == Decimal("14505.00")


def test_float_artefacts_are_quantised():
    data = build_holdings_xlsx(equity=[EQ_ROW | {"Average Price": 1551.9500000000001}], funds=[])
    assert read_holdings(data).rows[0].average_price == Decimal("1551.9500")


def test_header_found_when_shifted():
    snap = read_holdings(build_holdings_xlsx(equity=[EQ_ROW], funds=[], header_row=25))
    assert len(snap.rows) == 1


def test_empty_fund_sheet_gives_no_fund_rows():
    snap = read_holdings(build_holdings_xlsx(equity=[EQ_ROW], funds=[]))
    assert {r.sheet for r in snap.rows} == {"equity"}


def test_zero_quantity_is_skipped_with_reason():
    snap = read_holdings(build_holdings_xlsx(equity=[EQ_ROW | {"Quantity Available": 0}], funds=[]))
    assert snap.rows == ()
    (skipped,) = snap.skipped
    assert (skipped.sheet, skipped.symbol, skipped.reason) == ("equity", "INFY", "quantity is 0")


@pytest.mark.parametrize("col", ["Quantity Pledged (Margin)", "Quantity Pledged (Loan)",
                                 "Quantity Discrepant"])  # fmt: skip
def test_pledged_or_discrepant_is_flagged(col):
    snap = read_holdings(build_holdings_xlsx(equity=[EQ_ROW | {col: 2}], funds=[]))
    assert snap.rows[0].flags == ("check this quantity",)


def test_missing_column_rejects_file():
    data = build_holdings_xlsx(equity=[EQ_ROW], funds=[])
    wb = load_workbook(BytesIO(data))
    ws = wb["Equity"]
    for cell in ws[23]:
        if cell.value == "Average Price":
            cell.value = "Avg"
    out = BytesIO()
    wb.save(out)
    with pytest.raises(NotAHoldingsReport, match="Average Price"):
        read_holdings(out.getvalue())


def test_sheets_with_different_dates_rejected():
    data = build_holdings_xlsx(equity=[EQ_ROW], funds=[])
    wb = load_workbook(BytesIO(data))
    wb["Mutual Funds"]["B11"] = "Mutual Funds Holdings Statement as on 2026-11-30"
    out = BytesIO()
    wb.save(out)
    with pytest.raises(NotAHoldingsReport):
        read_holdings(out.getvalue())


def test_not_an_xlsx_rejected():
    with pytest.raises(NotAHoldingsReport):
        read_holdings(b"symbol,isin\n")


def test_reads_all_rows_when_sheet_dimension_is_a1():
    data = build_holdings_xlsx(equity=[EQ_ROW, EQ_ROW | {"Symbol": "TCS"}], funds=[],
                               bad_dimension=True)  # fmt: skip
    assert [r.symbol for r in read_holdings(data).rows] == ["INFY", "TCS"]


def test_invalid_date_rejected():
    with pytest.raises(NotAHoldingsReport, match="2026-13-45"):
        read_holdings(build_holdings_xlsx(equity=[EQ_ROW], funds=[], as_of="2026-13-45"))


@pytest.mark.parametrize("isin", ["", "   ", "INE009A010211", "INE009A0102", "ine009a01021"])
def test_row_without_a_valid_isin_is_skipped(isin):
    snap = read_holdings(build_holdings_xlsx(equity=[EQ_ROW | {"ISIN": isin}], funds=[]))
    assert snap.rows == ()
    (skipped,) = snap.skipped
    assert (skipped.sheet, skipped.symbol, skipped.reason) == ("equity", "INFY", "no valid ISIN")
