from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ledger.api.deps import date_window, get_session
from ledger.api.schemas import ValuationPointOut
from ledger.services.valuation import ValuationService

router = APIRouter(prefix="/valuations", tags=["valuation"])


@router.get("", response_model=list[ValuationPointOut])
def valuation_series(
    start: date | None = Query(None, alias="from"),
    end: date | None = Query(None, alias="to"),
    session: Session = Depends(get_session),
):
    """Daily totals across every holding, from the series `ledger valuations rebuild` writes."""
    start, end = date_window(start, end)
    points = ValuationService(session).series(start, end)
    return [ValuationPointOut.model_validate(p, from_attributes=True) for p in points]
