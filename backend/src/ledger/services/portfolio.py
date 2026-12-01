"""Portfolio-level views the UI reads: the summary and enriched holdings."""

from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from ledger.domain.day_change import CorporateAction, DayChange, NewUnits, day_change
from ledger.domain.enums import TxnType
from ledger.domain.money import ZERO, money, price, quantity
from ledger.domain.portfolio import ClassWeight, allocation, pct, priced_cost
from ledger.domain.replay import replay
from ledger.domain.valuation import PositionValue, summarize
from ledger.repositories.accounts import AccountRepository
from ledger.repositories.instruments import InstrumentRepository
from ledger.repositories.prices import PriceRepository
from ledger.repositories.transactions import TransactionRepository
from ledger.services.recompute import RecomputeService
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
    day_change: Decimal | None
    day_change_pct: Decimal | None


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
    prev_close: Decimal | None
    day_change: Decimal | None
    day_change_pct: Decimal | None
    avg_cost: Decimal | None


@dataclass(frozen=True, slots=True)
class AccountSummary:
    account_id: str
    name: str
    institution: str
    account_type: str
    is_active: bool
    holdings: int
    unpriced: int
    market_value: Decimal
    cost_basis: Decimal
    unrealized_gain: Decimal
    unrealized_gain_pct: Decimal | None
    day_change: Decimal | None
    day_change_pct: Decimal | None


@dataclass(frozen=True, slots=True)
class OpenLot:
    lot_id: str
    account_id: str
    instrument_id: str
    acquired_on: date
    remaining_quantity: Decimal
    remaining_cost: Decimal
    cost_per_unit: Decimal
    is_bonus: bool
    opened_by: TxnType
    imported: bool  # opened by a transaction from a holdings/statement import


def _day_total(changes: list[DayChange]) -> tuple[Decimal | None, Decimal | None]:
    """The summed day change and its percentage of the summed base; both None
    when no holding has a change. Shared by the portfolio and each account."""
    if not changes:
        return None, None
    change = money(sum((c.change for c in changes), ZERO))
    return change, pct(change, money(sum((c.base for c in changes), ZERO)))


class PortfolioService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _values(self, as_of: date) -> tuple[PositionValue, ...]:
        return ValuationService(self.session).value_as_of(as_of)

    def _with_day_change(self, as_of: date) -> list[tuple[PositionValue, DayChange | None]]:
        """Each position with its day change, from one query each for the previous
        closes, the live corporate actions and the open lots."""
        values = self._values(as_of)
        priced = [v for v in values if v.price_date is not None]
        previous = PriceRepository(self.session).previous_closes(
            (v.instrument_id, v.price_date) for v in priced
        )
        actions: dict[str, list[tuple[date, CorporateAction]]] = {}
        for t in TransactionRepository(self.session).live_corporate_actions():
            if t.ratio_from and t.ratio_to:
                actions.setdefault(t.instrument_id, []).append(
                    (t.trade_date, CorporateAction(t.txn_type, t.ratio_from, t.ratio_to))
                )
        lots: dict[tuple[str, str], list[OpenLot]] = {}
        for lot in self.open_lots(as_of):
            if not lot.is_bonus:
                lots.setdefault((lot.account_id, lot.instrument_id), []).append(lot)

        pairs = []
        for v in values:
            prev = previous.get(v.instrument_id)
            if v.price is None or v.price_date is None or prev is None or v.price_adjusted:
                pairs.append((v, None))
                continue
            # One split booked in two accounts is one action: dedupe.
            in_window = sorted({
                (on, a) for on, a in actions.get(v.instrument_id, [])
                if prev.price_date < on <= v.price_date
            }, key=lambda pair: pair[0])
            # Open lots are already on the post-action basis. Units that arrived
            # after the close date did not move with it: they carry zero change.
            # Only a manually booked BUY is new money at its cost. A transfer or an
            # imported holding was already held; a merger has no comparable close.
            window_lots = [
                lot for lot in lots.get((v.account_id, v.instrument_id), [])
                if lot.acquired_on > prev.price_date
            ]
            if any(
                lot.opened_by is TxnType.MERGER_IN and lot.acquired_on <= v.price_date
                for lot in window_lots
            ):
                pairs.append((v, None))
                continue
            new_units = [
                NewUnits(
                    lot.remaining_quantity,
                    lot.cost_per_unit if lot.acquired_on <= v.price_date else v.price,
                )
                for lot in window_lots
                if lot.opened_by is TxnType.BUY and not lot.imported
            ]
            if sum((n.quantity for n in new_units), ZERO) > v.quantity:
                pairs.append((v, None))  # inconsistent inputs: no figure beats a wrong one
                continue
            pairs.append((v, day_change(
                v.quantity, v.price, prev.close, [a for _, a in in_window], new_units
            )))
        return pairs

    def summary(self, as_of: date) -> Summary:
        pairs = self._with_day_change(as_of)
        values = tuple(v for v, _ in pairs)
        total = summarize(values, as_of)
        classes = {i.id: i.asset_class for i in InstrumentRepository(self.session).list_all()}
        dates = [v.price_date for v in values if v.market_value is not None]
        change, change_pct = _day_total([c for _, c in pairs if c is not None])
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
            day_change=change,
            day_change_pct=change_pct,
        )

    def holdings(self, as_of: date) -> list[Holding]:
        pairs = self._with_day_change(as_of)
        instruments = {i.id: i for i in InstrumentRepository(self.session).list_all()}
        accounts = {a.id: a.name for a in AccountRepository(self.session).list_all()}
        whole = money(sum((v.market_value for v, _ in pairs if v.market_value is not None), ZERO))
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
                prev_close=None if c is None else c.prev_close,
                day_change=None if c is None else c.change,
                day_change_pct=None if c is None else c.change_pct,
                avg_cost=None if v.quantity == ZERO else price(v.cost_basis / v.quantity),
            )
            for v, c in pairs
        ]
        return sorted(rows, key=lambda h: (
            h.asset_class,
            h.market_value is None,
            -(h.market_value or ZERO),
            h.instrument_name,
            h.account_id,
        ))

    def accounts(self, as_of: date) -> list[AccountSummary]:
        """Every account with its totals on `as_of`, accounts without holdings
        included: active first, then largest value, then name."""
        by_account: dict[str, list[tuple[PositionValue, DayChange | None]]] = {}
        for pair in self._with_day_change(as_of):
            by_account.setdefault(pair[0].account_id, []).append(pair)
        rows = []
        for account in AccountRepository(self.session).list_all():
            pairs = by_account.get(account.id, [])
            values = tuple(v for v, _ in pairs)
            total = summarize(values, as_of)
            change, change_pct = _day_total([c for _, c in pairs if c is not None])
            rows.append(AccountSummary(
                account_id=account.id,
                name=account.name,
                institution=account.institution,
                account_type=account.account_type,
                is_active=account.is_active,
                holdings=total.positions,
                unpriced=total.unpriced,
                market_value=total.market_value,
                cost_basis=total.cost_basis,
                unrealized_gain=total.unrealized_gain,
                unrealized_gain_pct=pct(total.unrealized_gain, priced_cost(values)),
                day_change=change,
                day_change_pct=change_pct,
            ))
        return sorted(rows, key=lambda r: (not r.is_active, -r.market_value, r.name))

    def open_lots(
        self, as_of: date, instrument_id: str | None = None, account_id: str | None = None
    ) -> list[OpenLot]:
        """Every lot with units left on `as_of`, from a fresh replay of the ledger.

        Replayed rather than read from tax_lots, which only `ledger recompute`
        refreshes, so a transaction booked a moment ago is already here.
        """
        events = RecomputeService(self.session).ledger_events(instrument_id)
        bonus_ids = {e.txn_id for e in events if e.txn_type is TxnType.BONUS}
        kinds = {e.txn_id: e.txn_type for e in events}
        imported_ids = {
            t.id for t in TransactionRepository(self.session).list_for_replay(instrument_id)
            if t.import_batch_id is not None
        }
        lots = [
            OpenLot(
                lot_id=lot.lot_id,
                account_id=lot.account_id,
                instrument_id=lot.instrument_id,
                acquired_on=lot.acquired_on,
                remaining_quantity=quantity(lot.remaining_quantity),
                remaining_cost=money(lot.remaining_cost),
                cost_per_unit=price(lot.remaining_cost / lot.remaining_quantity),
                is_bonus=lot.lot_id in bonus_ids,
                opened_by=kinds.get(lot.lot_id, TxnType.BUY),
                imported=lot.lot_id in imported_ids,
            )
            for lot in replay(events, as_of=as_of).lots
            if lot.remaining_quantity > ZERO
            and (account_id is None or lot.account_id == account_id)
        ]
        return sorted(lots, key=lambda lot: (lot.acquired_on, lot.lot_id))
