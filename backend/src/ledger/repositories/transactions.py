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

    def list_filtered(
        self,
        *,
        account_id: str | None = None,
        instrument_id: str | None = None,
        txn_type: str | None = None,
        start: date | None = None,
        end: date | None = None,
    ) -> list[Transaction]:
        """The ledger as a person reads it: newest first."""
        stmt = select(Transaction)
        if account_id is not None:
            stmt = stmt.where(Transaction.account_id == account_id)
        if instrument_id is not None:
            stmt = stmt.where(Transaction.instrument_id == instrument_id)
        if txn_type is not None:
            stmt = stmt.where(Transaction.txn_type == txn_type)
        if start is not None:
            stmt = stmt.where(Transaction.trade_date >= start)
        if end is not None:
            stmt = stmt.where(Transaction.trade_date <= end)
        stmt = stmt.order_by(
            Transaction.trade_date.desc(), Transaction.created_at.desc(), Transaction.id.desc()
        )
        return list(self.session.scalars(stmt))

    def reversal_map(self) -> dict[str, str]:
        """Original transaction id -> the id of the entry that reverses it."""
        rows = self.session.execute(
            select(Transaction.reverses_txn_id, Transaction.id)
            .where(Transaction.reverses_txn_id.is_not(None))
        )
        return {original: mirror for original, mirror in rows}

    def exists_external_ref(self, external_ref: str) -> bool:
        stmt = select(Transaction.id).where(
            Transaction.external_ref == external_ref
        ).limit(1)
        return self.session.scalar(stmt) is not None

    def _live(self):
        """Not a reversal itself, and not reversed by any row."""
        reversed_ids = select(Transaction.reverses_txn_id).where(
            Transaction.reverses_txn_id.is_not(None)
        )
        return select(Transaction).where(
            Transaction.reverses_txn_id.is_(None),
            Transaction.id.not_in(reversed_ids),
        )

    def live_corporate_actions(self) -> list[Transaction]:
        """Every live split and bonus, oldest first."""
        stmt = self._live().where(Transaction.txn_type.in_(("SPLIT", "BONUS")))
        return list(self.session.scalars(stmt.order_by(Transaction.trade_date, Transaction.id)))

    def live_in_account(self, account_id: str) -> list[Transaction]:
        stmt = self._live().where(Transaction.account_id == account_id)
        return list(self.session.scalars(stmt.order_by(Transaction.trade_date, Transaction.id)))

    def live_in_batch(self, batch_id: str) -> list[Transaction]:
        stmt = self._live().where(Transaction.import_batch_id == batch_id)
        return list(self.session.scalars(stmt.order_by(Transaction.trade_date, Transaction.id)))

    def free_external_ref(self, base: str) -> str:
        """`base` if unused, else the first of base~2, base~3, ... that is."""
        candidate, n = base, 1
        while self.exists_external_ref(candidate):
            n += 1
            candidate = f"{base}~{n}"
        return candidate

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
