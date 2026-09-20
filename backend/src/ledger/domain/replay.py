"""Replay the transaction ledger into tax lots and positions.

This is the derivation the whole system rests on: given the ledger, produce
exactly one answer for what is held, at what cost, in which lots. It is pure and
deterministic, so replaying the same events always gives the same state — which
is what makes `recompute` safe to run at any time.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ledger.domain.corporate_actions import apply_bonus, apply_split
from ledger.domain.enums import QUANTITY_DECREASING, QUANTITY_INCREASING, TxnType
from ledger.domain.fifo import Consumption, LotOpen, match_fifo
from ledger.domain.money import ZERO, money, quantity


@dataclass(frozen=True, slots=True)
class LedgerEvent:
    txn_id: str
    txn_type: TxnType
    trade_date: date
    account_id: str
    instrument_id: str
    quantity: Decimal
    price: Decimal
    fees: Decimal = ZERO
    ratio_from: int | None = None
    ratio_to: int | None = None
    reverses_txn_id: str | None = None


@dataclass(frozen=True, slots=True)
class Position:
    account_id: str
    instrument_id: str
    quantity: Decimal
    cost_basis: Decimal
    lots: tuple[LotOpen, ...] = field(default=())


@dataclass(frozen=True, slots=True)
class LotRecord:
    """Every lot the replay opened, whether or not any of it still remains."""

    lot_id: str
    account_id: str
    instrument_id: str
    acquired_on: date
    original_quantity: Decimal
    remaining_quantity: Decimal
    total_cost: Decimal


@dataclass(frozen=True, slots=True)
class ReplayResult:
    positions: tuple[Position, ...]
    consumptions: tuple[Consumption, ...]
    lots: tuple[LotRecord, ...]


def effective_events(
    events: list[LedgerEvent] | tuple[LedgerEvent, ...],
) -> tuple[LedgerEvent, ...]:
    """Drop reversed transactions and the reversing entries that cancel them.

    The ledger keeps both rows forever for audit. Derivation ignores both, which
    is what makes a reversal restore the prior state exactly.
    """
    reversed_ids = {e.reverses_txn_id for e in events if e.reverses_txn_id}
    return tuple(
        e for e in events
        if e.reverses_txn_id is None and e.txn_id not in reversed_ids
    )


def replay(
    events: list[LedgerEvent] | tuple[LedgerEvent, ...],
    as_of: date | None = None,
) -> ReplayResult:
    """Derive open positions and realized consumptions from the ledger."""
    live = effective_events(events)
    if as_of is not None:
        live = tuple(e for e in live if e.trade_date <= as_of)

    ordered = sorted(live, key=lambda e: (e.trade_date, e.txn_id))

    books: dict[tuple[str, str], list[LotOpen]] = {}
    consumptions: list[Consumption] = []
    # Every lot ever opened, so closed lots survive into the result.
    opened: dict[str, tuple[str, str, LotOpen]] = {}

    for e in ordered:
        key = (e.account_id, e.instrument_id)
        lots = books.setdefault(key, [])

        if e.txn_type is TxnType.SPLIT:
            books[key] = list(apply_split(lots, e.ratio_from, e.ratio_to))
            # A split rescales lots in place, so the recorded originals are now
            # stale. Lots already closed keep their pre-split figures, which is
            # correct — they were sold before the split happened.
            for lot in books[key]:
                opened[lot.lot_id] = (e.account_id, e.instrument_id, lot)

        elif e.txn_type is TxnType.BONUS:
            books[key] = list(
                apply_bonus(
                    lots, e.ratio_from, e.ratio_to, e.trade_date, new_lot_id=e.txn_id
                )
            )
            for lot in books[key]:
                opened[lot.lot_id] = (e.account_id, e.instrument_id, lot)

        # SPLIT and BONUS are checked above, ahead of QUANTITY_INCREASING: BONUS
        # is a member of that frozenset (it does increase quantity), but its own
        # event carries no quantity/price of its own -- the bonus amount is
        # derived from held quantity x ratio inside apply_bonus. If the generic
        # branch below ran first, it would see quantity == 0 and silently
        # `continue`, dropping the corporate action entirely.
        elif e.txn_type in QUANTITY_INCREASING:
            if e.quantity <= ZERO:
                continue
            # Total cost is exact: no division, so nothing to round away.
            # Deriving a per-unit cost here would reintroduce the drift the
            # total_cost model exists to eliminate.
            lot = LotOpen(
                lot_id=e.txn_id,
                acquired_on=e.trade_date,
                quantity=quantity(e.quantity),
                total_cost=money(e.quantity * e.price + e.fees),
            )
            lots.append(lot)
            opened[e.txn_id] = (e.account_id, e.instrument_id, lot)

        elif e.txn_type in QUANTITY_DECREASING:
            result = match_fifo(
                lots, e.quantity, e.price, e.trade_date,
                fees=e.fees, sell_txn_id=e.txn_id,
            )
            consumptions.extend(result.consumptions)
            books[key] = list(result.remaining_lots)

        # Remaining types are cash-flow or valuation events and move no quantity.

    positions = []
    for (account_id, instrument_id), lots in sorted(books.items()):
        held = sum((x.quantity for x in lots), ZERO)
        if held <= ZERO:
            continue
        positions.append(
            Position(
                account_id=account_id,
                instrument_id=instrument_id,
                quantity=quantity(held),
                cost_basis=money(sum((x.total_cost for x in lots), ZERO)),
                lots=tuple(lots),
            )
        )

    remaining_by_lot: dict[str, Decimal] = {
        lot.lot_id: lot.quantity for lots in books.values() for lot in lots
    }

    lot_records = tuple(
        LotRecord(
            lot_id=lot_id,
            account_id=account_id,
            instrument_id=instrument_id,
            acquired_on=lot.acquired_on,
            original_quantity=lot.quantity,
            remaining_quantity=remaining_by_lot.get(lot_id, ZERO),
            total_cost=lot.total_cost,
        )
        for lot_id, (account_id, instrument_id, lot) in sorted(opened.items())
    )

    return ReplayResult(
        positions=tuple(positions),
        consumptions=tuple(consumptions),
        lots=lot_records,
    )
