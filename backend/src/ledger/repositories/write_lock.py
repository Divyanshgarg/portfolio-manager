"""One app-wide writer lock for everything that rebuilds the valuation series.

Under READ COMMITTED two writers each replay a ledger that is missing the
other's row, so both can pass the oversell check and both commit. Serializing
writers closes that. The lock is transaction-scoped: Postgres releases it at
commit or rollback, so no handler can leak it.
"""

from sqlalchemy import text
from sqlalchemy.orm import Session

LEDGER_WRITE_LOCK_KEY = 0x4C45444745520001  # "LEDGER" + 1; any fixed bigint


def lock_ledger_writes(session: Session) -> None:
    """Block until no other transaction holds the writer lock. Call it before
    the ledger is read, as the first statement of the write."""
    session.execute(
        text("SELECT pg_advisory_xact_lock(:key)"), {"key": LEDGER_WRITE_LOCK_KEY}
    )
