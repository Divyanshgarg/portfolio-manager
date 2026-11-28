"""Turn a database error that means "you lost a race" into a 409.

Two writes that touch the same account and instrument rebuild the same
valuation rows. The loser fails inside Postgres after its own work, with a
serialization failure, a deadlock, or a unique violation on the rebuilt rows.
Its transaction is rolled back, so nothing was saved and retrying is safe.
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
