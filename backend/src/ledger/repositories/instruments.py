from sqlalchemy import select
from sqlalchemy.orm import Session

from ledger.models import Instrument


class InstrumentRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, instrument: Instrument) -> Instrument:
        self.session.add(instrument)
        return instrument

    def get(self, instrument_id: str) -> Instrument | None:
        return self.session.get(Instrument, instrument_id)

    def by_isin(self, isin: str) -> Instrument | None:
        stmt = select(Instrument).where(Instrument.isin == isin)
        return self.session.scalar(stmt)

    def list_all(self) -> list[Instrument]:
        return list(self.session.scalars(select(Instrument).order_by(Instrument.name)))
