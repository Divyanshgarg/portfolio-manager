from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ledger.api.routers.transactions import get_session
from ledger.api.schemas import AccountCreate, AccountOut
from ledger.models import Account
from ledger.repositories.accounts import AccountRepository

router = APIRouter(prefix="/accounts", tags=["accounts"])


@router.get("", response_model=list[AccountOut])
def list_accounts(session: Session = Depends(get_session)):
    return AccountRepository(session).list_active()


@router.get("/{account_id}", response_model=AccountOut)
def get_account(account_id: str, session: Session = Depends(get_session)):
    found = AccountRepository(session).get(account_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "account not found")
    return found


@router.post("", response_model=AccountOut, status_code=status.HTTP_201_CREATED)
def create_account(body: AccountCreate, session: Session = Depends(get_session)):
    repo = AccountRepository(session)
    if repo.get(body.id) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"account {body.id!r} exists")
    account = repo.add(
        Account(
            id=body.id,
            name=body.name,
            institution=body.institution,
            account_type=body.account_type.value,
            currency=body.currency,
            opened_on=body.opened_on,
            is_active=True,
        )
    )
    session.commit()
    return account
