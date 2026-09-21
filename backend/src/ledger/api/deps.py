"""Shared FastAPI dependencies.

`get_session` lives here rather than inside a feature router, so the accounts
and instruments routers do not import the transactions module purely for
database plumbing.
"""

from collections.abc import Iterator

from sqlalchemy.orm import Session

from ledger.db import SessionLocal


def get_session() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session
