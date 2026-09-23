from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ledger.api.deps import get_session
from ledger.api.schemas import PositionValueOut
from ledger.clock import today_in_india
from ledger.services.valuation import ValuationService

router = APIRouter(prefix="/positions", tags=["valuation"])


@router.get("", response_model=list[PositionValueOut])
def list_positions(as_of: date | None = None, session: Session = Depends(get_session)):
    """Every open position at market value on `as_of`, by default today in India."""
    values = ValuationService(session).value_as_of(as_of or today_in_india())
    return [PositionValueOut.model_validate(v, from_attributes=True) for v in values]
