"""Turn a database error that means "you lost a race" into a 409.

Writes take a transaction-scoped advisory lock (repositories/write_lock.py), so
this is a safety net rather than the main defence. A conflict is any two writes
whose valuation rebuild ranges overlap, not just the same account and
instrument. The loser fails inside Postgres after its own work, with a
serialization failure, a deadlock, or a unique violation on the rebuilt rows.
Its transaction is rolled back, so nothing was saved and retrying is safe.
The lock is taken before the duplicate-external_ref check, so a racing
duplicate gets the specific DuplicateExternalRef 409; this handler is a
fallback for races the writer lock does not serialize.
"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError

RETRYABLE_PGCODES: frozenset[str] = frozenset({"40001", "40P01", "23505"})

CONFLICT_DETAIL = (
    "Another change was being saved at the same time. Nothing was saved; try again."
)


def register_db_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DBAPIError)
    async def _retryable_db_error(request: Request, exc: DBAPIError):
        if getattr(exc.orig, "sqlstate", None) in RETRYABLE_PGCODES:
            return JSONResponse(status_code=409, content={"detail": CONFLICT_DETAIL})
        # Anything else is a real fault: keep it a 500.
        raise exc
