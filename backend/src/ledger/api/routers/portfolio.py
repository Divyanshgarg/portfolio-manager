from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ledger.api.deps import get_session, get_today
from ledger.api.schemas import AccountSummaryOut, HoldingOut, LotOut, PortfolioSummaryOut
from ledger.services.portfolio import PortfolioService

router = APIRouter(tags=["portfolio"])


@router.get("/portfolio/summary", response_model=PortfolioSummaryOut)
def portfolio_summary(
    as_of: date | None = None,
    session: Session = Depends(get_session),
    today: date = Depends(get_today),
):
    """Net worth, cost, gain and allocation on `as_of`, by default today in India."""
    summary = PortfolioService(session).summary(as_of or today)
    return PortfolioSummaryOut.model_validate(summary, from_attributes=True)


@router.get("/portfolio/accounts", response_model=list[AccountSummaryOut])
def portfolio_accounts(
    as_of: date | None = None,
    session: Session = Depends(get_session),
    today: date = Depends(get_today),
):
    """Every account with its value, gain and day change on `as_of`, by default
    today in India. Accounts without holdings are listed with zero values."""
    rows = PortfolioService(session).accounts(as_of or today)
    return [AccountSummaryOut.model_validate(r, from_attributes=True) for r in rows]


@router.get("/holdings", response_model=list[HoldingOut])
def holdings(
    as_of: date | None = None,
    session: Session = Depends(get_session),
    today: date = Depends(get_today),
):
    """Every open position with its instrument, account, gain % and weight."""
    rows = PortfolioService(session).holdings(as_of or today)
    return [HoldingOut.model_validate(h, from_attributes=True) for h in rows]


@router.get("/lots", response_model=list[LotOut])
def open_lots(
    instrument_id: str | None = None,
    account_id: str | None = None,
    as_of: date | None = None,
    session: Session = Depends(get_session),
    today: date = Depends(get_today),
):
    """Open tax lots on `as_of` (default today in India), oldest first,
    optionally for one instrument and/or account."""
    lots = PortfolioService(session).open_lots(as_of or today, instrument_id, account_id)
    return [LotOut.model_validate(lot, from_attributes=True) for lot in lots]
