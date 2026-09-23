"""Rebuild all derived state from the ledger.

Tax lots, consumptions and positions are a cache of one pure function applied to
the transaction table. This service drops that cache and recomputes it, which is
the recovery path for any derived-state corruption and the reason a correction
can be booked years after the fact.
"""

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ledger.domain.enums import TxnType
from ledger.domain.money import ZERO, price
from ledger.domain.replay import LedgerEvent, replay
from ledger.models import LotConsumption, TaxLot
from ledger.repositories.transactions import TransactionRepository


@dataclass(frozen=True, slots=True)
class RebuildReport:
    lots_written: int
    consumptions_written: int
    positions: int


class RecomputeService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.repo = TransactionRepository(session)

    def ledger_events(self, instrument_id: str | None = None) -> list[LedgerEvent]:
        rows = self.repo.list_for_replay(instrument_id=instrument_id)
        return [
            LedgerEvent(
                txn_id=r.id,
                txn_type=TxnType(r.txn_type),
                trade_date=r.trade_date,
                account_id=r.account_id,
                instrument_id=r.instrument_id,
                quantity=Decimal(r.quantity),
                price=Decimal(r.price),
                fees=Decimal(r.fees),
                ratio_from=r.ratio_from,
                ratio_to=r.ratio_to,
                reverses_txn_id=r.reverses_txn_id,
                created_at=r.created_at,
            )
            for r in rows
            if r.instrument_id is not None
        ]

    def rebuild(self, instrument_id: str | None = None) -> RebuildReport:
        events = self.ledger_events(instrument_id)
        result = replay(events)

        # Drop the derived cache, scoped to match what is about to be rebuilt.
        # Consumptions reference lots, so they go first. Deleting unconditionally
        # while replaying only one instrument would wipe every OTHER instrument's
        # lots and never rebuild them -- recoverable, since the ledger is the
        # source of truth, but silently destructive in the meantime.
        if instrument_id is None:
            self.session.execute(delete(LotConsumption))
            self.session.execute(delete(TaxLot))
        else:
            scoped_lots = select(TaxLot.id).where(
                TaxLot.instrument_id == instrument_id
            )
            self.session.execute(
                delete(LotConsumption).where(
                    LotConsumption.tax_lot_id.in_(scoped_lots)
                )
            )
            self.session.execute(
                delete(TaxLot).where(TaxLot.instrument_id == instrument_id)
            )
        self.session.flush()

        # replay reports every lot it opened, closed ones included, so there is
        # nothing to reconstruct here — write them as given.
        lot_ids: dict[str, str] = {}
        for lot in result.lots:
            lot_id = str(uuid.uuid4())
            lot_ids[lot.lot_id] = lot_id
            self.session.add(
                TaxLot(
                    id=lot_id,
                    account_id=lot.account_id,
                    instrument_id=lot.instrument_id,
                    open_txn_id=lot.lot_id,
                    acquired_on=lot.acquired_on,
                    original_quantity=lot.original_quantity,
                    remaining_quantity=lot.remaining_quantity,
                    # cost_per_unit is persisted for reporting convenience
                    # only; total_cost is the authoritative figure.
                    cost_per_unit=(
                        price(lot.total_cost / lot.original_quantity)
                        if lot.original_quantity > ZERO
                        else ZERO
                    ),
                    total_cost=lot.total_cost,
                    remaining_cost=lot.remaining_cost,
                    is_closed=lot.remaining_quantity <= ZERO,
                )
            )

        self.session.flush()

        for c in result.consumptions:
            self.session.add(
                LotConsumption(
                    id=str(uuid.uuid4()),
                    sell_txn_id=c.sell_txn_id,
                    tax_lot_id=lot_ids[c.lot_id],
                    quantity=c.quantity,
                    proceeds=c.proceeds,
                    cost_basis=c.cost_basis,
                    realized_gain=c.realized_gain,
                    holding_days=c.holding_days,
                )
            )

        return RebuildReport(
            lots_written=len(result.lots),
            consumptions_written=len(result.consumptions),
            positions=len(result.positions),
        )
