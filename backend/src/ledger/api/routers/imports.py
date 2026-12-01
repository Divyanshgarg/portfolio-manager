import base64
import binascii
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ledger.api.deps import get_scheme_lookup, get_session, get_today
from ledger.api.schemas import (
    HoldingsPreviewOut,
    HoldingsUpload,
    ImportBatchOut,
    NewInstrumentOut,
    PlannedHoldingOut,
    SkippedRowOut,
)
from ledger.domain.fifo import InsufficientQuantity
from ledger.importing import import_prices
from ledger.importing.holdings_plan import (
    HoldingsPlan,
    SchemeIndexUnavailable,
    SchemeLookup,
    plan_holdings_import,
)
from ledger.importing.holdings_service import (
    ImportBlocked,
    ImportNotFound,
    UndoBlocked,
    commit_holdings_import,
    undo_import,
)
from ledger.importing.zerodha_holdings import (
    HoldingsSnapshot,
    NotAHoldingsReport,
    read_holdings,
)
from ledger.models import ImportBatch, Transaction

router = APIRouter(prefix="/imports", tags=["imports"])


def _snapshot(body: HoldingsUpload) -> HoldingsSnapshot:
    try:
        data = base64.b64decode(body.content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The file was not valid base64.") from exc
    try:
        return read_holdings(data)
    except NotAHoldingsReport as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc


def _preview_out(plan: HoldingsPlan) -> HoldingsPreviewOut:
    return HoldingsPreviewOut(
        client_id=plan.snapshot.client_id,
        as_of=plan.snapshot.as_of,
        holdings=[
            PlannedHoldingOut(
                sheet=h.row.sheet, row_number=h.row.row_number, symbol=h.row.symbol,
                isin=h.row.isin, category=h.row.category, quantity=h.row.quantity,
                average_price=h.row.average_price, cost=h.cost,
                instrument_id=h.instrument_id, flags=list(h.row.flags),
            )
            for h in plan.holdings
        ],
        new_instruments=[
            NewInstrumentOut(
                isin=n.isin, name=n.name, symbol=n.symbol, exchange=n.exchange,
                amfi_scheme_code=n.amfi_scheme_code, asset_class=n.asset_class,
                flags=list(n.flags),
            )
            for n in plan.new_instruments.values()
        ],
        skipped=[
            SkippedRowOut(sheet=s.sheet, row_number=s.row_number, symbol=s.symbol, reason=s.reason)
            for s in plan.snapshot.skipped
        ],
        blocking=list(plan.blocking),
        warnings=list(plan.warnings),
        totals=dict(plan.totals),
    )  # fmt: skip


def _batch_out(session: Session, batch: ImportBatch) -> ImportBatchOut:
    return _batch_outs(session, [batch])[0]


def _batch_outs(session: Session, batches: list[ImportBatch]) -> list[ImportBatchOut]:
    """Counts the BUYs each batch booked; the mirror entries of an undo are not counted."""
    counts = dict(
        session.execute(
            select(Transaction.import_batch_id, func.count())
            .where(
                Transaction.import_batch_id.in_([b.id for b in batches]),
                Transaction.reverses_txn_id.is_(None),
            )
            .group_by(Transaction.import_batch_id)
        ).all()
    )
    return [
        ImportBatchOut(
            id=b.id, source=b.source, account_id=b.account_id, client_id=b.client_id,
            as_of=b.as_of, file_name=b.file_name, committed_at=b.committed_at,
            undone_at=b.undone_at, transaction_count=counts.get(b.id, 0),
        )
        for b in batches
    ]  # fmt: skip


@router.post("/zerodha-holdings/preview", response_model=HoldingsPreviewOut)
def preview_holdings(
    body: HoldingsUpload,
    session: Session = Depends(get_session),
    today: date = Depends(get_today),
    scheme_lookup: SchemeLookup = Depends(get_scheme_lookup),
):
    """What a commit would do. Reads only: nothing is written or committed."""
    snapshot = _snapshot(body)
    try:
        plan = plan_holdings_import(
            session, snapshot, body.account_id, today=today,
            scheme_lookup=scheme_lookup, asset_classes=body.asset_classes,
        )  # fmt: skip
    except SchemeIndexUnavailable as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return _preview_out(plan)


@router.post(
    "/zerodha-holdings/commit",
    response_model=ImportBatchOut,
    status_code=status.HTTP_201_CREATED,
)
def commit_holdings(
    body: HoldingsUpload,
    session: Session = Depends(get_session),
    today: date = Depends(get_today),
    scheme_lookup: SchemeLookup = Depends(get_scheme_lookup),
):
    snapshot = _snapshot(body)
    try:
        result = commit_holdings_import(
            session, snapshot, body.account_id, file_name=body.file_name, today=today,
            scheme_lookup=scheme_lookup, asset_classes=body.asset_classes,
        )  # fmt: skip
    except SchemeIndexUnavailable as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    except ImportBlocked as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, " ".join(exc.messages)) from exc
    # Only after the commit: a refused import must not fetch prices.
    import_prices.start_import_backfill(result.created_instrument_ids, result.batch.as_of, today)
    return _batch_out(session, result.batch)


@router.get("", response_model=list[ImportBatchOut])
def list_imports(session: Session = Depends(get_session)):
    batches = list(
        session.scalars(select(ImportBatch).order_by(ImportBatch.committed_at.desc()))
    )
    return _batch_outs(session, batches)


@router.post("/{batch_id}/undo", response_model=ImportBatchOut)
def undo_holdings_import(
    batch_id: str,
    session: Session = Depends(get_session),
    today: date = Depends(get_today),
):
    try:
        batch = undo_import(session, batch_id, today=today)
    except ImportNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except UndoBlocked as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except InsufficientQuantity as exc:
        raise HTTPException(422, str(exc)) from exc
    return _batch_out(session, batch)
