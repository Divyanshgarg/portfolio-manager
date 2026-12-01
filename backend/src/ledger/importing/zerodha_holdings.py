"""Reads Zerodha Console's Holdings report (.xlsx) into a plain snapshot. No database."""

import re
import zipfile
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from io import BytesIO
from typing import Literal

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

Sheet = Literal["equity", "mf"]

_SHEETS: dict[Sheet, tuple[str, str]] = {  # sheet -> (workbook tab, category column)
    "equity": ("Equity", "Sector"),
    "mf": ("Mutual Funds", "Instrument Type"),
}
_QTY = Decimal("0.0001")
_MONEY = Decimal("0.01")
_AS_ON = re.compile(r"as on (\d{4}-\d{2}-\d{2})")
_ISIN = re.compile(r"[A-Z0-9]{12}")
_FLAG_COLUMNS = ("Quantity Discrepant", "Quantity Pledged (Margin)", "Quantity Pledged (Loan)")


class NotAHoldingsReport(ValueError):
    pass


@dataclass(frozen=True)
class HoldingRow:
    sheet: Sheet
    row_number: int
    symbol: str
    isin: str
    category: str
    quantity: Decimal
    average_price: Decimal
    long_term_quantity: Decimal | None
    flags: tuple[str, ...]


@dataclass(frozen=True)
class SkippedRow:
    sheet: Sheet
    row_number: int
    symbol: str
    reason: str


@dataclass(frozen=True)
class HoldingsSnapshot:
    client_id: str
    as_of: date
    rows: tuple[HoldingRow, ...]
    skipped: tuple[SkippedRow, ...]
    reported_invested: dict[Sheet, Decimal]


def _number(value: object, quantum: Decimal = _QTY) -> Decimal:
    if value is None or (isinstance(value, str) and value.strip() in ("", "-")):
        return Decimal(0).quantize(quantum)
    try:
        return Decimal(str(value)).quantize(quantum)
    except InvalidOperation:
        raise NotAHoldingsReport(f"not a number: {value!r}") from None


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def read_holdings(data: bytes) -> HoldingsSnapshot:
    try:
        wb = load_workbook(BytesIO(data), read_only=True, data_only=True)
    except (zipfile.BadZipFile, InvalidFileException, KeyError, OSError):
        raise NotAHoldingsReport("not a Zerodha holdings report (.xlsx)") from None
    try:
        parsed = {kind: _read_sheet(wb[tab], kind, cat) for kind, (tab, cat) in _SHEETS.items()
                  if tab in wb.sheetnames}  # fmt: skip
    finally:
        wb.close()
    if not parsed:
        raise NotAHoldingsReport("no Equity or Mutual Funds sheet found")
    dates = {p["as_of"] for p in parsed.values()}
    if len(dates) > 1:
        raise NotAHoldingsReport("the sheets are dated differently: " + ", ".join(
            sorted(d.isoformat() for d in dates)))  # fmt: skip
    clients = {p["client_id"] for p in parsed.values()}
    if len(clients) > 1:
        raise NotAHoldingsReport("the sheets belong to different client ids")
    return HoldingsSnapshot(
        client_id=clients.pop(),
        as_of=dates.pop(),
        rows=tuple(r for p in parsed.values() for r in p["rows"]),
        skipped=tuple(s for p in parsed.values() for s in p["skipped"]),
        reported_invested={kind: p["invested"] for kind, p in parsed.items()},
    )


def _read_sheet(ws, kind: Sheet, category_col: str) -> dict:
    tab = ws.title
    ws.reset_dimensions()  # real exports declare <dimension ref="A1"/>, which truncates reads
    grid = [tuple(r) for r in ws.iter_rows(values_only=True)]
    header_idx = next(
        (i for i, r in enumerate(grid) if next((c for c in r if _text(c)), None) == "Symbol"),
        None,
    )
    if header_idx is None:
        raise NotAHoldingsReport(f"{tab}: no header row starting with Symbol")

    as_of = client_id = None
    invested = None
    for r in grid[:header_idx]:
        for j, cell in enumerate(r):
            text = _text(cell)
            if m := _AS_ON.search(text):
                try:
                    as_of = date.fromisoformat(m.group(1))
                except ValueError:
                    raise NotAHoldingsReport(f"{tab}: invalid date {m.group(1)}") from None
            elif text == "Client ID" and j + 1 < len(r):
                client_id = _text(r[j + 1])
            elif text == "Invested Value" and j + 1 < len(r):
                invested = _number(r[j + 1], _MONEY)
    for label, found in (("'as on' date", as_of), ("Client ID", client_id),
                         ("Invested Value", invested)):  # fmt: skip
        if not found and found != 0:
            raise NotAHoldingsReport(f"{tab}: {label} not found above the header")

    columns = {_text(c): j for j, c in enumerate(grid[header_idx]) if _text(c)}
    required = ["Symbol", "ISIN", category_col, "Quantity Available", *_FLAG_COLUMNS,
                "Average Price"] + (["Quantity Long Term"] if kind == "equity" else [])  # fmt: skip
    if missing := [c for c in required if c not in columns]:
        raise NotAHoldingsReport(f"{tab}: missing column(s) {', '.join(missing)}")

    def cell(row: tuple, name: str):
        j = columns[name]
        return row[j] if j < len(row) else None

    rows, skipped = [], []
    for i in range(header_idx + 1, len(grid)):
        row = grid[i]
        symbol = _text(cell(row, "Symbol"))
        if not symbol:
            break
        number = i + 1
        quantity = _number(cell(row, "Quantity Available"))
        if quantity == 0:
            skipped.append(SkippedRow(kind, number, symbol, "quantity is 0"))
            continue
        isin = _text(cell(row, "ISIN"))
        if not _ISIN.fullmatch(isin):
            skipped.append(SkippedRow(kind, number, symbol, "no valid ISIN"))
            continue
        flagged = any(_number(cell(row, c)) != 0 for c in _FLAG_COLUMNS)
        rows.append(HoldingRow(
            sheet=kind,
            row_number=number,
            symbol=symbol,
            isin=isin,
            category=_text(cell(row, category_col)),
            quantity=quantity,
            average_price=_number(cell(row, "Average Price")),
            long_term_quantity=_number(cell(row, "Quantity Long Term")) if kind == "equity" else None,
            flags=("check this quantity",) if flagged else (),
        ))  # fmt: skip
    return {"as_of": as_of, "client_id": client_id, "invested": invested,
            "rows": rows, "skipped": skipped}  # fmt: skip
