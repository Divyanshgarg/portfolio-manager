"""Plans a Zerodha holdings import without writing anything.

The commit service re-runs this under a write lock, so it must stay read-only.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ledger.domain.enums import AccountType, AssetClass
from ledger.domain.money import money
from ledger.importing.zerodha_holdings import HoldingRow, HoldingsSnapshot, Sheet
from ledger.models import Account, ImportBatch
from ledger.pricing.amfi import SchemeInfo
from ledger.repositories.accounts import AccountRepository
from ledger.repositories.instruments import InstrumentRepository
from ledger.repositories.transactions import TransactionRepository

SchemeLookup = Callable[[], dict[str, SchemeInfo]]

_STALE_DAYS = 7
_TOLERANCE = Decimal("1.00")
_SHEET_LABELS: dict[Sheet, str] = {"equity": "Equity", "mf": "Mutual fund"}
_FUND_CLASSES = {
    "Equity": AssetClass.EQUITY,
    "Debt": AssetClass.DEBT,
    "Hybrid": AssetClass.HYBRID,
}


class SchemeIndexUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class NewInstrument:
    isin: str
    name: str
    symbol: str | None
    exchange: str | None
    amfi_scheme_code: str | None
    asset_class: AssetClass
    flags: tuple[str, ...]


@dataclass(frozen=True)
class PlannedHolding:
    row: HoldingRow
    instrument_id: str | None  # existing instrument; None -> created from new_instruments[row.isin]
    cost: Decimal


@dataclass(frozen=True)
class HoldingsPlan:
    snapshot: HoldingsSnapshot
    account_id: str
    holdings: tuple[PlannedHolding, ...]
    new_instruments: dict[str, NewInstrument]
    blocking: tuple[str, ...]
    warnings: tuple[str, ...]
    totals: dict[Sheet, Decimal]


def _fund_asset_class(category: str) -> tuple[AssetClass, bool]:
    """The class for a fund category, and whether it was only a guess."""
    known = _FUND_CLASSES.get(category.split(" - ")[0])
    return (known, False) if known else (AssetClass.EQUITY, True)


def _new_equity(row: HoldingRow, override: AssetClass | None) -> NewInstrument:
    return NewInstrument(
        isin=row.isin, name=row.symbol, symbol=row.symbol, exchange="NSE",
        amfi_scheme_code=None, asset_class=override or AssetClass.EQUITY, flags=(),
    )  # fmt: skip


def _new_fund(row: HoldingRow, schemes: dict[str, SchemeInfo],
              override: AssetClass | None) -> NewInstrument:  # fmt: skip
    info = schemes.get(row.isin)
    asset_class, guessed = _fund_asset_class(row.category)
    flags: list[str] = []
    if info is None:
        flags.append("no price source")
    if override is not None:
        asset_class = override
    elif guessed:
        flags.append("check asset class")
    return NewInstrument(
        isin=row.isin, name=info.name if info else row.symbol, symbol=None, exchange=None,
        amfi_scheme_code=info.code if info else None, asset_class=asset_class,
        flags=tuple(flags),
    )  # fmt: skip


def _blockers(session: Session, snapshot: HoldingsSnapshot, account: Account | None,
              account_id: str, today: date) -> list[str]:  # fmt: skip
    blocking: list[str] = []
    if account is None or account.account_type != AccountType.DEMAT:
        blocking.append("Choose a demat account.")
    else:
        if TransactionRepository(session).live_in_account(account_id):
            blocking.append(
                "This account already has transactions. "
                "Holdings can only be imported into an empty account."
            )
    other = session.scalar(
        select(ImportBatch).where(
            ImportBatch.client_id == snapshot.client_id,
            ImportBatch.undone_at.is_(None),
            ImportBatch.account_id != account_id,
        ).limit(1)
    )  # fmt: skip
    if other is not None:
        holder = AccountRepository(session).get(other.account_id)
        blocking.append(
            f"Holdings for Zerodha client {snapshot.client_id} are already imported "
            f"into {holder.name if holder else other.account_id}."
        )
    if not snapshot.rows:
        blocking.append("Nothing to import: every row was skipped.")
    if snapshot.as_of > today:
        blocking.append(f"The statement date {snapshot.as_of} is in the future.")
    return blocking


def plan_holdings_import(session: Session, snapshot: HoldingsSnapshot, account_id: str, *,
                         today: date, scheme_lookup: SchemeLookup,
                         asset_classes: Mapping[str, AssetClass] = {},
                         ) -> HoldingsPlan:  # fmt: skip
    instruments = InstrumentRepository(session)
    existing: dict[str, str] = {}
    missing: dict[str, HoldingRow] = {}
    for row in snapshot.rows:
        if row.isin in existing or row.isin in missing:
            continue
        instrument = instruments.by_isin(row.isin)
        if instrument is None:
            missing[row.isin] = row
        else:
            existing[row.isin] = instrument.id

    schemes: dict[str, SchemeInfo] = {}
    if any(row.sheet == "mf" for row in missing.values()):
        try:
            schemes = scheme_lookup()
        except Exception as exc:
            raise SchemeIndexUnavailable(
                "Could not reach AMFI to identify your funds. Try again when online."
            ) from exc

    new_instruments = {
        row.isin: (
            _new_equity(row, asset_classes.get(row.isin)) if row.sheet == "equity"
            else _new_fund(row, schemes, asset_classes.get(row.isin))
        )
        for row in missing.values()
    }  # fmt: skip

    holdings = tuple(
        PlannedHolding(row=row, instrument_id=existing.get(row.isin),
                       cost=money(row.quantity * row.average_price))
        for row in snapshot.rows
    )  # fmt: skip
    totals: dict[Sheet, Decimal] = {
        sheet: sum((h.cost for h in holdings if h.row.sheet == sheet), Decimal("0.00"))
        for sheet in ("equity", "mf")
    }  # fmt: skip

    account = AccountRepository(session).get(account_id)
    blocking = _blockers(session, snapshot, account, account_id, today)

    warnings: list[str] = []
    if (today - snapshot.as_of).days > _STALE_DAYS:
        warnings.append(
            f"This report is from {snapshot.as_of}. "
            "Export a fresh one for an accurate starting point."
        )
    for sheet, total in totals.items():
        reported = snapshot.reported_invested.get(sheet, Decimal("0.00"))
        if abs(total - reported) > _TOLERANCE:
            warnings.append(
                f"{_SHEET_LABELS[sheet]} cost adds up to ₹{total:,.2f}, "
                f"but the report says ₹{reported:,.2f}."
            )

    return HoldingsPlan(
        snapshot=snapshot, account_id=account_id, holdings=holdings,
        new_instruments=new_instruments, blocking=tuple(blocking),
        warnings=tuple(warnings), totals=totals,
    )  # fmt: skip
