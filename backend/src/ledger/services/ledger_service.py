"""Booking and correcting ledger entries.

The ledger is append-only, so a correction is a reversing entry that mirrors the
original, followed by a fresh correct entry. Both rows stay forever; derivation
ignores the pair. That is what gives a complete audit trail without ever making a
past figure irreproducible.
"""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ledger.domain.enums import QUANTITY_DECREASING, TxnSource, TxnType
from ledger.domain.money import ZERO, money
from ledger.domain.money import price as to_price
from ledger.domain.money import quantity as to_quantity
from ledger.models import CorporateAction, Transaction
from ledger.repositories.transactions import TransactionRepository


class DuplicateExternalRef(Exception):
    """Raised when a transaction with the same external reference already exists."""


class AlreadyReversed(Exception):
    """Raised when a transaction has already been reversed."""


class TransactionNotFound(Exception):
    """Raised when the referenced transaction does not exist."""


class LedgerService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.repo = TransactionRepository(session)

    def book(
        self,
        account_id: str,
        instrument_id: str | None,
        txn_type: TxnType,
        trade_date: date,
        quantity: Decimal,
        price: Decimal,
        fees: Decimal = ZERO,
        taxes: Decimal = ZERO,
        notes: str | None = None,
        external_ref: str | None = None,
        source: TxnSource = TxnSource.MANUAL,
        ratio_from: int | None = None,
        ratio_to: int | None = None,
        settlement_date: date | None = None,
    ) -> Transaction:
        if external_ref and self.repo.exists_external_ref(external_ref):
            raise DuplicateExternalRef(
                f"a transaction with external_ref {external_ref!r} already exists"
            )

        qty = to_quantity(quantity)
        px = to_price(price)
        fee = money(fees)
        tax = money(taxes)

        gross = money(qty * px)
        # Fees and taxes increase what a purchase costs and reduce what a sale
        # returns, so the sign depends on the direction of the trade.
        if txn_type in QUANTITY_DECREASING:
            net = money(gross - fee - tax)
        else:
            net = money(gross + fee + tax)

        txn = Transaction(
            id=str(uuid.uuid4()),
            account_id=account_id,
            instrument_id=instrument_id,
            txn_type=txn_type.value,
            trade_date=trade_date,
            settlement_date=settlement_date,
            quantity=qty,
            price=px,
            gross_amount=gross,
            fees=fee,
            taxes=tax,
            net_amount=net,
            currency="INR",
            notes=notes,
            source=source.value,
            external_ref=external_ref,
            ratio_from=ratio_from,
            ratio_to=ratio_to,
        )
        return self.repo.add(txn)

    def reverse(self, txn_id: str, reason: str) -> Transaction:
        original = self.repo.get(txn_id)
        if original is None:
            raise TransactionNotFound(f"no transaction with id {txn_id!r}")

        existing = self.session.scalar(
            select(Transaction.id).where(Transaction.reverses_txn_id == txn_id).limit(1)
        )
        if existing is not None:
            raise AlreadyReversed(
                f"transaction {txn_id!r} was already reversed by {existing!r}"
            )

        mirror = Transaction(
            id=str(uuid.uuid4()),
            account_id=original.account_id,
            instrument_id=original.instrument_id,
            txn_type=original.txn_type,
            trade_date=original.trade_date,
            settlement_date=original.settlement_date,
            quantity=original.quantity,
            price=original.price,
            gross_amount=original.gross_amount,
            fees=original.fees,
            taxes=original.taxes,
            net_amount=original.net_amount,
            currency=original.currency,
            ratio_from=original.ratio_from,
            ratio_to=original.ratio_to,
            notes=f"Reversal of {txn_id}: {reason}",
            source=TxnSource.SYSTEM.value,
            reverses_txn_id=txn_id,
        )
        return self.repo.add(mirror)

    def apply_corporate_action(self, action: CorporateAction) -> list[Transaction]:
        """Book one SPLIT or BONUS transaction per account holding the instrument.

        The corporate action row records what the registrar did; the ledger
        records its effect on this portfolio. Keeping them separate means a
        wrongly-entered action is corrected by reversing the transactions it
        produced, without the action itself becoming un-auditable.

        Idempotent: an action already applied to an account books nothing more,
        so re-running a corporate action feed is safe.
        """
        action_type = TxnType(action.action_type)
        if action_type not in (TxnType.SPLIT, TxnType.BONUS):
            raise ValueError(
                f"{action.action_type!r} is not applicable in Phase 1; "
                "only SPLIT and BONUS are supported"
            )

        holding_accounts = set(
            self.session.scalars(
                select(Transaction.account_id)
                .where(Transaction.instrument_id == action.instrument_id)
                .where(Transaction.trade_date <= action.ex_date)
                .distinct()
            )
        )

        booked: list[Transaction] = []
        for account_id in sorted(holding_accounts):
            external_ref = f"ca:{action.id}:{account_id}"
            if self.repo.exists_external_ref(external_ref):
                continue
            booked.append(
                self.book(
                    account_id=account_id,
                    instrument_id=action.instrument_id,
                    txn_type=action_type,
                    trade_date=action.ex_date,
                    quantity=ZERO,
                    price=ZERO,
                    notes=action.description
                    or f"{action.action_type} {action.ratio_from}:{action.ratio_to}",
                    external_ref=external_ref,
                    source=TxnSource.SYSTEM,
                    ratio_from=action.ratio_from,
                    ratio_to=action.ratio_to,
                )
            )
        return booked
