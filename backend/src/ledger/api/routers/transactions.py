from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ledger.api.schemas import ReverseRequest, TransactionCreate, TransactionOut
from ledger.db import SessionLocal
from ledger.repositories.transactions import TransactionRepository
from ledger.services.ledger_service import (
    AlreadyReversed,
    DuplicateExternalRef,
    LedgerService,
    TransactionNotFound,
)

router = APIRouter(prefix="/transactions", tags=["transactions"])


def get_session() -> Session:
    with SessionLocal() as session:
        yield session


@router.get("", response_model=list[TransactionOut])
def list_transactions(
    instrument_id: str | None = None, session: Session = Depends(get_session)
):
    return TransactionRepository(session).list_for_replay(instrument_id=instrument_id)


@router.post("", response_model=TransactionOut, status_code=status.HTTP_201_CREATED)
def create_transaction(body: TransactionCreate, session: Session = Depends(get_session)):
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
            notes=body.notes,
            external_ref=body.external_ref,
            ratio_from=body.ratio_from,
            ratio_to=body.ratio_to,
        )
    except DuplicateExternalRef as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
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
    txn_id: str, body: ReverseRequest, session: Session = Depends(get_session)
):
    svc = LedgerService(session)
    try:
        mirror = svc.reverse(txn_id, reason=body.reason)
    except TransactionNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except AlreadyReversed as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    session.commit()
    return mirror
