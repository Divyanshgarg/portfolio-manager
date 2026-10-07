"""Portfolio-level views the UI reads: the summary and enriched holdings."""

from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from ledger.domain.money import ZERO, money
from ledger.domain.portfolio import ClassWeight, allocation, pct, priced_cost
from ledger.domain.valuation import PositionValue, summarize
from ledger.repositories.accounts import AccountRepository
from ledger.repositories.instruments import InstrumentRepository
from ledger.services.valuation import ValuationService


@dataclass(frozen=True, slots=True)
class Summary:
    as_of: date
    market_value: Decimal
    cost_basis: Decimal
    unrealized_gain: Decimal
    unrealized_gain_pct: Decimal | None
    latest_price_date: date | None
    positions: int
    unpriced: int
    stale: int
    adjusted: int
    by_asset_class: tuple[ClassWeight, ...]


@dataclass(frozen=True, slots=True)
class Holding:
    account_id: str
    instrument_id: str
    quantity: Decimal
    cost_basis: Decimal
    price: Decimal | None
    price_date: date | None
    market_value: Decimal | None
    unrealized_gain: Decimal | None
    stale: bool
    price_adjusted: bool
    instrument_name: str
    asset_class: str
    account_name: str
    unrealized_gain_pct: Decimal | None
    weight_pct: Decimal | None


class PortfolioService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _values(self, as_of: date) -> tuple[PositionValue, ...]:
        return ValuationService(self.session).value_as_of(as_of)

    def summary(self, as_of: date) -> Summary:
        values = self._values(as_of)
        total = summarize(values, as_of)
        classes = {i.id: i.asset_class for i in InstrumentRepository(self.session).list_all()}
        dates = [v.price_date for v in values if v.market_value is not None]
        return Summary(
            as_of=as_of,
            market_value=total.market_value,
            cost_basis=total.cost_basis,
            unrealized_gain=total.unrealized_gain,
            unrealized_gain_pct=pct(total.unrealized_gain, priced_cost(values)),
            latest_price_date=max(dates) if dates else None,
            positions=total.positions,
            unpriced=total.unpriced,
            stale=total.stale,
            adjusted=total.adjusted,
            by_asset_class=allocation(values, classes),
        )

    def holdings(self, as_of: date) -> list[Holding]:
        values = self._values(as_of)
        instruments = {i.id: i for i in InstrumentRepository(self.session).list_all()}
        accounts = {a.id: a.name for a in AccountRepository(self.session).list_all()}
        whole = money(sum((v.market_value for v in values if v.market_value is not None), ZERO))
        rows = [
            Holding(
                **asdict(v),
                instrument_name=instruments[v.instrument_id].name,
                asset_class=instruments[v.instrument_id].asset_class,
                account_name=accounts[v.account_id],
                unrealized_gain_pct=(
                    None if v.unrealized_gain is None else pct(v.unrealized_gain, v.cost_basis)
                ),
                weight_pct=None if v.market_value is None else pct(v.market_value, whole),
            )
            for v in values
        ]
        return sorted(rows, key=lambda h: (
            h.asset_class,
            h.market_value is None,
            -(h.market_value or ZERO),
            h.instrument_name,
            h.account_id,
        ))
