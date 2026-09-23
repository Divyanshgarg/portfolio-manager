from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ledger.api.deps import get_session
from ledger.api.schemas import InstrumentCreate, InstrumentOut
from ledger.models import Instrument
from ledger.repositories.instruments import InstrumentRepository

router = APIRouter(prefix="/instruments", tags=["instruments"])


@router.get("", response_model=list[InstrumentOut])
def list_instruments(session: Session = Depends(get_session)):
    """Every instrument, by name. Phase 1 had only get-by-id, so no picker could be filled."""
    return InstrumentRepository(session).list_all()


@router.get("/{instrument_id}", response_model=InstrumentOut)
def get_instrument(instrument_id: str, session: Session = Depends(get_session)):
    found = InstrumentRepository(session).get(instrument_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "instrument not found")
    return found


@router.post("", response_model=InstrumentOut, status_code=status.HTTP_201_CREATED)
def create_instrument(body: InstrumentCreate, session: Session = Depends(get_session)):
    repo = InstrumentRepository(session)
    if repo.get(body.id) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"instrument {body.id!r} exists")
    if body.isin and repo.by_isin(body.isin) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"ISIN {body.isin!r} exists")
    instrument = repo.add(
        Instrument(
            id=body.id,
            isin=body.isin,
            symbol=body.symbol,
            exchange=body.exchange,
            amfi_scheme_code=body.amfi_scheme_code,
            name=body.name,
            asset_class=body.asset_class.value,
            sub_class=body.sub_class,
            valuation_method=body.valuation_method.value,
            currency=body.currency,
            is_active=True,
        )
    )
    session.commit()
    return instrument
