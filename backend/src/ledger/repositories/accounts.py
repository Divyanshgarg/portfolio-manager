from sqlalchemy import select
from sqlalchemy.orm import Session

from ledger.models import Account


class AccountRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, account: Account) -> Account:
        self.session.add(account)
        return account

    def get(self, account_id: str) -> Account | None:
        return self.session.get(Account, account_id)

    def list_active(self) -> list[Account]:
        stmt = select(Account).where(Account.is_active.is_(True)).order_by(Account.name)
        return list(self.session.scalars(stmt))

    def list_all(self) -> list[Account]:
        return list(self.session.scalars(select(Account).order_by(Account.name, Account.id)))
