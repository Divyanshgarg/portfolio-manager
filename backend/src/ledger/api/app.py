from fastapi import FastAPI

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
