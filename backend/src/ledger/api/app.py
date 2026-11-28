from fastapi import FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware

from ledger.api.errors import register_db_error_handlers
from ledger.api.routers import (
    accounts,
    instruments,
    portfolio,
    positions,
    prices,
    transactions,
    valuations,
)


def create_app() -> FastAPI:
    app = FastAPI(title="Ledger — personal portfolio manager", version="0.1.0")
    # DNS-rebinding guard: the API is loopback-only with no login, so refuse any
    # request whose Host is not a loopback name ("testserver" is TestClient's).
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"]
    )

    register_db_error_handlers(app)

    @app.get("/health", tags=["meta"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(accounts.router)
    app.include_router(instruments.router)
    app.include_router(transactions.router)
    app.include_router(positions.router)
    app.include_router(valuations.router)
    app.include_router(prices.router)
    app.include_router(portfolio.router)
    return app


app = create_app()
