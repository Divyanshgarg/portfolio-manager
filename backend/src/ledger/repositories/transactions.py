from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ledger.models import Transaction


class TransactionRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, txn: Transaction) -> Transaction:
        self.session.add(txn)
        return txn

    def get(self, txn_id: str) -> Transaction | None:
        return self.session.get(Transaction, txn_id)

    def list_for_replay(self, instrument_id: str | None = None) -> list[Transaction]:
        stmt = select(Transaction).order_by(
            Transaction.trade_date, Transaction.id
        )
        if instrument_id is not None:
            stmt = stmt.where(Transaction.instrument_id == instrument_id)
        return list(self.session.scalars(stmt))

    def exists_external_ref(self, external_ref: str) -> bool:
        stmt = select(Transaction.id).where(
            Transaction.external_ref == external_ref
        ).limit(1)
        return self.session.scalar(stmt) is not None

    def find_reversal_of(self, txn_id: str) -> str | None:
        """Return the id of the entry reversing `txn_id`, or None."""
        stmt = select(Transaction.id).where(
            Transaction.reverses_txn_id == txn_id
        ).limit(1)
        return self.session.scalar(stmt)

    def list_transacted_account_ids(
        self, instrument_id: str, on_or_before: date
    ) -> list[str]:
        """Accounts with any transaction in this instrument up to that date.

        Deliberately "transacted", not "holding": deriving an as-of holding
        needs a replay, which is not a repository's job. A corporate action
        booked for an account that has since exited is a no-op at replay time,
        because the entitlement comes from the actual lot list.
        """
        stmt = (
            select(Transaction.account_id)
            .where(Transaction.instrument_id == instrument_id)
            .where(Transaction.trade_date <= on_or_before)
            .distinct()
        )
        return sorted(self.session.scalars(stmt))
