from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ledger.api.deps import get_session, get_today
from ledger.api.schemas import ReverseRequest, TransactionCreate, TransactionOut
from ledger.domain.enums import TxnType
from ledger.domain.fifo import InsufficientQuantity
from ledger.repositories.accounts import AccountRepository
from ledger.repositories.instruments import InstrumentRepository
from ledger.repositories.transactions import TransactionRepository
from ledger.repositories.write_lock import lock_ledger_writes
from ledger.services.ledger_service import (
    AlreadyReversed,
    DuplicateExternalRef,
    LedgerService,
    TransactionNotFound,
)
from ledger.services.valuation import ValuationService

router = APIRouter(prefix="/transactions", tags=["transactions"])


@router.get("", response_model=list[TransactionOut])
def list_transactions(
    account_id: str | None = None,
    instrument_id: str | None = None,
    txn_type: TxnType | None = None,
    start: date | None = Query(None, alias="from"),
    end: date | None = Query(None, alias="to"),
    session: Session = Depends(get_session),
):
    """The ledger, newest first. Both rows of a reversal are always listed."""
    if start and end and start > end:
        raise HTTPException(422, "`from` must not be after `to`")
    repo = TransactionRepository(session)
    reversed_by = repo.reversal_map()
    rows = repo.list_filtered(
        account_id=account_id,
        instrument_id=instrument_id,
        txn_type=txn_type.value if txn_type else None,
        start=start,
        end=end,
    )
    return [
        TransactionOut.model_validate(t, from_attributes=True).model_copy(
            update={"reversed_by": reversed_by.get(t.id)}
        )
        for t in rows
    ]


@router.post("", response_model=TransactionOut, status_code=status.HTTP_201_CREATED)
def create_transaction(
    body: TransactionCreate,
    session: Session = Depends(get_session),
    today: date = Depends(get_today),
):
    lock_ledger_writes(session)
    # Check the referenced rows exist before booking. Without this the insert
    # fails on a foreign key and surfaces as a 500, which reads as a server
    # fault rather than the client error it is.
    if AccountRepository(session).get(body.account_id) is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, f"unknown account_id {body.account_id!r}"
        )
    if (
        body.instrument_id is not None
        and InstrumentRepository(session).get(body.instrument_id) is None
    ):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"unknown instrument_id {body.instrument_id!r}",
        )

    svc = LedgerService(session)
    try:
        txn = svc.book(
            account_id=body.account_id,
            instrument_id=body.instrument_id,
            txn_type=body.txn_type,
            trade_date=body.trade_date,
            quantity=body.quantity,
            price=body.price,
            fees=body.fees,
            taxes=body.taxes,
            amount=body.amount,
            notes=body.notes,
            external_ref=body.external_ref,
            ratio_from=body.ratio_from,
            ratio_to=body.ratio_to,
        )
    except DuplicateExternalRef as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except ValueError as exc:
        # money() rejects a non-finite value. That is bad input, not a fault.
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    # Same transaction as the write: if the rebuild fails, nothing is booked.
    # An oversell only shows when the ledger is replayed, so it surfaces here;
    # it is the caller's impossible request, not a server fault.
    try:
        ValuationService(session).refresh_from(txn.trade_date, today)
    except InsufficientQuantity as exc:
        raise HTTPException(422, str(exc)) from exc
    session.commit()
    return txn


@router.delete("/{txn_id}", status_code=status.HTTP_405_METHOD_NOT_ALLOWED)
def delete_transaction(txn_id: str):
    """Registered deliberately so the refusal explains itself.

    Leaving the route off would return a bare 404, which reads as 'no such
    transaction' rather than 'this ledger does not delete'.
    """
    raise HTTPException(
        status.HTTP_405_METHOD_NOT_ALLOWED,
        "the ledger is append-only; POST to /transactions/{id}/reverse instead",
    )


@router.post(
    "/{txn_id}/reverse", response_model=TransactionOut, status_code=status.HTTP_201_CREATED
)
def reverse_transaction(
    txn_id: str,
    body: ReverseRequest,
    session: Session = Depends(get_session),
    today: date = Depends(get_today),
):
    lock_ledger_writes(session)
    svc = LedgerService(session)
    try:
        mirror = svc.reverse(txn_id, reason=body.reason)
    except TransactionNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except AlreadyReversed as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except ValueError as exc:
        # Raised when the target is itself a reversing entry. Reversing a
        # reversal never restores the original, so it is a client error --
        # unmapped it would surface as an opaque 500.
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    # Same transaction as the write: if the rebuild fails, nothing is booked.
    # Reversing a BUY that a later SELL depends on only shows on replay;
    # it is the caller's impossible request, not a server fault.
    try:
        ValuationService(session).refresh_from(mirror.trade_date, today)
    except InsufficientQuantity as exc:
        raise HTTPException(422, str(exc)) from exc
    session.commit()
    return mirror
