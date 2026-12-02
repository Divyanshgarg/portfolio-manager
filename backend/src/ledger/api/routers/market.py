from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ledger.api.deps import get_session, get_today
from ledger.api.schemas import TickerOut
from ledger.domain.day_change import index_change
from ledger.models import Instrument
from ledger.repositories.prices import PriceRepository

router = APIRouter(prefix="/market", tags=["market"])

NIFTY_ID = "NIFTY50"


@router.get("/ticker", response_model=list[TickerOut])
def ticker(
    session: Session = Depends(get_session),
    today: date = Depends(get_today),
):
    """Each tracked index's latest close and its change from the close before.

    NIFTY 50 comes first, then the rest by name. An index with no price, or
    only one, is listed with nulls where the figures are unknown.
    """
    indices = session.scalars(
        select(Instrument).where(Instrument.exchange == "INDEX")
    ).all()
    indices.sort(key=lambda i: (i.id != NIFTY_ID, i.name))
    prices = PriceRepository(session)
    latest = {i.id: p for i in indices if (p := prices.latest_on_or_before(i.id, today))}
    previous = prices.previous_closes((id_, p.price_date) for id_, p in latest.items())
    rows = []
    for i in indices:
        close, prev = latest.get(i.id), previous.get(i.id)
        change = index_change(close and close.close, prev and prev.close)
        rows.append(TickerOut(
            instrument_id=i.id, name=i.name,
            close=close and close.close, prev_close=prev and prev.close,
            price_date=close and close.price_date,
            change=change and change.change, change_pct=change and change.change_pct,
        ))
    return rows
