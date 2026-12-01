from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ledger.api.deps import date_window, get_price_service, get_session, get_today
from ledger.api.schemas import FetchReportOut, PriceOut
from ledger.repositories.instruments import InstrumentRepository
from ledger.repositories.prices import PriceRepository
from ledger.services.price_refresh import refresh_prices
from ledger.services.pricing import PriceService

router = APIRouter(prefix="/prices", tags=["prices"])


@router.post("/fetch", response_model=FetchReportOut)
def fetch_prices(
    svc: PriceService = Depends(get_price_service),
    session: Session = Depends(get_session),
    today: date = Depends(get_today),
):
    """Fetch today's prices, as `ledger prices fetch` does, then refresh the series.

    A source that fails is reported in the body with a 200: the prices that
    did arrive are stored. The fetch commits day by day (Phase 2a), so the
    rebuild that follows commits on its own. An oversell found while
    rebuilding is reported in failures.
    """
    report = refresh_prices(svc, session, today)
    return FetchReportOut.model_validate(report, from_attributes=True)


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
