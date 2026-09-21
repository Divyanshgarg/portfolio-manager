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
