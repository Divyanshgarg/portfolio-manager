"""Builds a synthetic Zerodha Console holdings report (.xlsx) for tests and scripts."""

import re
import zipfile
from io import BytesIO

from openpyxl import Workbook

EQUITY_HEADER = [
    "Symbol", "ISIN", "Sector", "Quantity Available", "Quantity Discrepant",
    "Quantity Long Term", "Quantity Pledged (Margin)", "Quantity Pledged (Loan)",
    "Average Price", "Previous Closing Price", "Unrealized P&L", "Unrealized P&L Pct.",
]  # fmt: skip
MF_HEADER = [
    "Symbol", "ISIN", "Instrument Type", "Quantity Available", "Quantity Discrepant",
    "Quantity Pledged (Margin)", "Quantity Pledged (Loan)",
    "Average Price", "Previous Closing Price", "Unrealized P&L", "Unrealized P&L Pct.",
]  # fmt: skip
_TEXT = {"Symbol", "ISIN", "Sector", "Instrument Type"}
_TITLES = {"Equity": "Equity", "Mutual Funds": "Mutual Funds", "Combined": "Combined"}


def _invested(rows: list[dict]) -> float:
    return sum(r.get("Quantity Available", 0) * r.get("Average Price", 0) for r in rows)


def _sheet(ws, title, header, rows, as_of, client_id, header_row):
    ws["B7"], ws["C7"] = "Client ID", client_id
    ws["B11"] = f"{title} Holdings Statement as on {as_of}"
    invested = _invested(rows)
    ws["B13"] = "Summary"
    for i, (label, value) in enumerate(
        [("Invested Value", invested), ("Present Value", invested),
         ("Unrealized P&L", 0), ("Unrealized P&L Pct.", 0)],
        start=14,
    ):  # fmt: skip
        ws.cell(row=i, column=2, value=label)
        ws.cell(row=i, column=3, value=value)
    for c, name in enumerate(header, start=2):
        ws.cell(row=header_row, column=c, value=name)
    for r, row in enumerate(rows, start=header_row + 1):
        for c, name in enumerate(header, start=2):
            ws.cell(row=r, column=c, value=row.get(name, "" if name in _TEXT else 0))


def build_holdings_xlsx(
    equity: list[dict],
    funds: list[dict],
    *,
    as_of: str = "2026-12-01",
    client_id: str = "AB1234",
    header_row: int = 23,
    bad_dimension: bool = False,
) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    _sheet(wb.create_sheet("Equity"), "Equity", EQUITY_HEADER, equity, as_of, client_id, header_row)
    _sheet(wb.create_sheet("Mutual Funds"), "Mutual Funds", MF_HEADER, funds, as_of, client_id,
           header_row)  # fmt: skip
    # Combined mirrors Zerodha's: long-term column holds "-" for funds. The reader ignores it.
    combined = wb.create_sheet("Combined")
    combined["B11"] = f"Combined Holdings Statement as on {as_of}"
    combined.cell(row=header_row, column=2, value="Symbol")
    combined.cell(row=header_row + 1, column=2, value="IGNORED")
    out = BytesIO()
    wb.save(out)
    return _with_bad_dimensions(out.getvalue()) if bad_dimension else out.getvalue()


def _with_bad_dimensions(data: bytes) -> bytes:
    """Zerodha's real export declares <dimension ref="A1"/> in every worksheet."""
    out = BytesIO()
    with zipfile.ZipFile(BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for item in src.infolist():
            body = src.read(item.filename)
            if item.filename.startswith("xl/worksheets/"):
                body = re.sub(rb'<dimension ref="[^"]*"\s*/>', b'<dimension ref="A1"/>', body)
            dst.writestr(item, body)
    return out.getvalue()
