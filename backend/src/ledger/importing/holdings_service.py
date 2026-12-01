"""Commits a planned holdings import to the ledger, or undoes one.

Each call is one DB transaction under the ledger writer lock: instruments, the
batch and every opening BUY land together with the rebuilt valuation series,
or nothing does.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from ledger.domain.enums import AssetClass, TxnSource, TxnType, ValuationMethod
from ledger.importing.holdings_plan import SchemeLookup, plan_holdings_import
from ledger.importing.zerodha_holdings import HoldingRow, HoldingsSnapshot
from ledger.models import ImportBatch, Instrument
from ledger.repositories.transactions import TransactionRepository
from ledger.repositories.write_lock import lock_ledger_writes
from ledger.services.ledger_service import LedgerService
from ledger.services.valuation import ValuationService

SOURCE = "zerodha_holdings"


class ImportBlocked(Exception):
    def __init__(self, messages: tuple[str, ...]) -> None:
        super().__init__(" ".join(messages))
        self.messages = messages


class ImportNotFound(Exception):
    pass


class UndoBlocked(Exception):
    pass


@dataclass(frozen=True)
class CommitResult:
    batch: ImportBatch
    created_instrument_ids: tuple[str, ...]


def _row_json(row: HoldingRow) -> dict:
    def text(value: Decimal | None) -> str | None:
        return None if value is None else str(value)

    return {
        "sheet": row.sheet, "row_number": row.row_number, "symbol": row.symbol,
        "isin": row.isin, "category": row.category, "quantity": text(row.quantity),
        "average_price": text(row.average_price),
        "long_term_quantity": text(row.long_term_quantity), "flags": list(row.flags),
    }  # fmt: skip


def commit_holdings_import(session: Session, snapshot: HoldingsSnapshot, account_id: str, *,
                           file_name: str, today: date, scheme_lookup: SchemeLookup,
                           asset_classes: Mapping[str, AssetClass] = {},
                           ) -> CommitResult:  # fmt: skip
    try:
        lock_ledger_writes(session)
        # Planned again under the lock, so a double-clicked commit finds the
        # first one's rows and is refused as "account not empty".
        plan = plan_holdings_import(session, snapshot, account_id, today=today,
                                    scheme_lookup=scheme_lookup,
                                    asset_classes=asset_classes)  # fmt: skip
        if plan.blocking:
            raise ImportBlocked(plan.blocking)

        created: dict[str, str] = {}  # isin -> new instrument id; one per ISIN
        for isin, new in plan.new_instruments.items():
            instrument_id = str(uuid.uuid4())
            session.add(Instrument(
                id=instrument_id, isin=isin, symbol=new.symbol, exchange=new.exchange,
                amfi_scheme_code=new.amfi_scheme_code, name=new.name,
                asset_class=new.asset_class.value,
                valuation_method=ValuationMethod.MARKET_PRICE.value, currency="INR",
            ))  # fmt: skip
            created[isin] = instrument_id

        batch = ImportBatch(
            id=str(uuid.uuid4()), source=SOURCE, account_id=account_id,
            client_id=snapshot.client_id, as_of=snapshot.as_of, file_name=file_name,
            rows=[_row_json(row) for row in snapshot.rows],
        )  # fmt: skip
        session.add(batch)
        session.flush()

        ledger = LedgerService(session)
        repo = TransactionRepository(session)
        notes = f"Opening balance from Zerodha holdings as on {snapshot.as_of.isoformat()}"
        for holding in plan.holdings:
            row = holding.row
            base = f"zerodha-holdings:{snapshot.client_id}:{snapshot.as_of.isoformat()}:{row.isin}"
            ledger.book(
                account_id=account_id,
                instrument_id=holding.instrument_id or created[row.isin],
                txn_type=TxnType.BUY, trade_date=snapshot.as_of,
                quantity=row.quantity, price=row.average_price,
                notes=notes, external_ref=repo.free_external_ref(base),
                source=TxnSource.IMPORT, import_batch_id=batch.id,
            )  # fmt: skip
            # Flushed one by one so a second row with the same ISIN sees the
            # first one's ref and gets base~2.
            session.flush()

        ValuationService(session).refresh_from(snapshot.as_of, today)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return CommitResult(batch=batch, created_instrument_ids=tuple(created.values()))


def undo_import(session: Session, batch_id: str, *, today: date) -> ImportBatch:
    try:
        lock_ledger_writes(session)
        batch = session.get(ImportBatch, batch_id)
        if batch is None:
            raise ImportNotFound(f"No import with id {batch_id}.")
        if batch.undone_at is not None:
            raise UndoBlocked("This import was already undone.")
        repo = TransactionRepository(session)
        if any(t.import_batch_id != batch.id for t in repo.live_in_account(batch.account_id)):
            raise UndoBlocked("Reverse the transactions entered after this import first.")

        ledger = LedgerService(session)
        for txn in repo.live_in_batch(batch.id):
            ledger.reverse(txn.id, f"undo import {batch.id}")
        batch.undone_at = datetime.now(UTC)
        session.flush()

        ValuationService(session).refresh_from(batch.as_of, today)
        session.commit()
    except Exception:
        session.rollback()
        raise
    return batch
