from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ledger.api.deps import date_window, get_session
from ledger.api.schemas import PriceOut
from ledger.repositories.instruments import InstrumentRepository
from ledger.repositories.prices import PriceRepository

router = APIRouter(prefix="/prices", tags=["prices"])


@router.get("/{instrument_id}", response_model=list[PriceOut])
def price_history(
    instrument_id: str,
    start: date | None = Query(None, alias="from"),
    end: date | None = Query(None, alias="to"),
    session: Session = Depends(get_session),
):
    """An instrument's as-traded closes or NAVs, oldest first."""
    if InstrumentRepository(session).get(instrument_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "instrument not found")
    start, end = date_window(start, end)
    history = PriceRepository(session).history(instrument_id, start, end)
    return [PriceOut.model_validate(p, from_attributes=True) for p in history]
