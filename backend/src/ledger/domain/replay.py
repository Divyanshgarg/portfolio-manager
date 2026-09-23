"""Replay the transaction ledger into tax lots and positions.

This is the derivation the whole system rests on: given the ledger, produce
exactly one answer for what is held, at what cost, in which lots. It is pure and
deterministic, so replaying the same events always gives the same state — which
is what makes `recompute` safe to run at any time.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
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
    # When the row was written. Used only to break same-day ties; see
    # _same_day_rank below for why ordering within a day needs help.
    created_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Position:
    account_id: str
    instrument_id: str
    quantity: Decimal
    cost_basis: Decimal
    lots: tuple[LotOpen, ...] = field(default=())


@dataclass(frozen=True, slots=True)
class LotRecord:
    """Every lot the replay opened, whether or not any of it still remains.

    `total_cost` is what the whole lot cost to acquire, fees included, and it
    never shrinks. `remaining_cost` is what the unsold part still carries.
    They differ as soon as any of the lot is sold.
    """

    lot_id: str
    account_id: str
    instrument_id: str
    acquired_on: date
    original_quantity: Decimal
    remaining_quantity: Decimal
    total_cost: Decimal
    remaining_cost: Decimal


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


# A trade date carries no time of day, so two events on one date need a rule.
# Transaction ids are uuid4, so ordering by id alone decides it at random:
# measured over 500 trials, a same-day buy-then-sell raised InsufficientQuantity
# 52% of the time, and FIFO picked the cheaper of two same-day lots 50% of the
# time -- making a realized gain, and therefore a tax figure, a coin flip.
#
# Events are therefore ranked by what they do to a holding. Anything that opens
# a lot is processed before anything that consumes one, so an intraday round
# trip works rather than failing on a holding that exists by day's end. This
# does not change which lots FIFO consumes when the seller already held stock:
# FIFO takes the oldest lot either way.
#
# `created_at` then breaks ties within a rank. Each booking is its own database
# transaction, so it reflects true insertion order for anything booked one at a
# time. It does NOT help a batch import that inserts many rows in one
# transaction -- `func.now()` is transaction-start time, so those rows share a
# timestamp and fall back to the random id. Ordering two same-day buys from
# such an import remains arbitrary; closing that needs a monotonic sequence
# column, which is deliberately out of scope here.
_NO_TIMESTAMP = datetime.min.replace(tzinfo=timezone.utc)


def _same_day_rank(txn_type: TxnType) -> int:
    """Order events within one trade date by their effect on a holding."""
    if txn_type in (TxnType.SPLIT, TxnType.BONUS):
        return 1  # rescales or adds to whatever is held by then
    if txn_type in QUANTITY_INCREASING:
        return 0  # opens a lot
    if txn_type in QUANTITY_DECREASING:
        return 2  # consumes one
    return 3  # cash flow, moves no quantity


def replay(
    events: list[LedgerEvent] | tuple[LedgerEvent, ...],
    as_of: date | None = None,
) -> ReplayResult:
    """Derive open positions and realized consumptions from the ledger."""
    live = effective_events(events)
    if as_of is not None:
        live = tuple(e for e in live if e.trade_date <= as_of)

    ordered = sorted(
        live,
        key=lambda e: (
            e.trade_date,
            _same_day_rank(e.txn_type),
            e.created_at or _NO_TIMESTAMP,
            e.txn_id,
        ),
    )

    books: dict[tuple[str, str], list[LotOpen]] = {}
    consumptions: list[Consumption] = []
    # Every lot ever opened, so closed lots survive into the result.
    opened: dict[str, tuple[str, str, LotOpen]] = {}

    for e in ordered:
        key = (e.account_id, e.instrument_id)
        lots = books.setdefault(key, [])

        if e.txn_type is TxnType.SPLIT:
            books[key] = list(apply_split(lots, e.ratio_from, e.ratio_to))
            # Rescale the RECORDED ORIGINALS by the same factor. Reading them
            # back out of books[key] would be wrong: a lot already partly sold
            # is shrunk there, so its "original" would silently become its
            # post-sale remainder -- a lot bought 150, sold 50, then split 1:2
            # would report an original of 200 rather than 300, with its cost
            # understated to match. Lots fully closed before the split have left
            # books[key] entirely and correctly keep their pre-split figures.
            still_open = {x.lot_id for x in books[key]}
            for lot_id, (acct, inst, original) in list(opened.items()):
                if (acct, inst) != key or lot_id not in still_open:
                    continue
                opened[lot_id] = (
                    acct,
                    inst,
                    apply_split([original], e.ratio_from, e.ratio_to)[0],
                )

        elif e.txn_type is TxnType.BONUS:
            books[key] = list(
                apply_bonus(
                    lots,
                    e.ratio_from,
                    e.ratio_to,
                    e.trade_date,
                    new_lot_id=e.txn_id,
                    opened_at=e.created_at,
                )
            )
            # A bonus leaves existing lots untouched and adds exactly one new
            # one, so only the new lot needs registering. Resyncing every lot
            # here would overwrite an already-partly-sold lot's original with
            # its remainder, for the same reason as the split branch above.
            for lot in books[key]:
                if lot.lot_id not in opened:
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
                opened_at=e.created_at,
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

    # What each lot still carries after FIFO consumption. The working book's
    # remaining lots hold exactly this, because match_fifo subtracts each
    # consumed amount from the lot's total -- so it is exact, where
    # remaining_quantity x cost_per_unit would drift.
    remaining_cost_by_lot: dict[str, Decimal] = {
        lot.lot_id: lot.total_cost for lots in books.values() for lot in lots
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
            remaining_cost=remaining_cost_by_lot.get(lot_id, ZERO),
        )
        for lot_id, (account_id, instrument_id, lot) in sorted(opened.items())
    )

    return ReplayResult(
        positions=tuple(positions),
        consumptions=tuple(consumptions),
        lots=lot_records,
    )
