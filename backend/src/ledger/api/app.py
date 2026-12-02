from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from ledger.api.errors import register_db_error_handlers
from ledger.api.routers import (
    accounts,
    imports,
    instruments,
    market,
    portfolio,
    positions,
    prices,
    refresh_status,
    transactions,
    valuations,
)


def create_app(api_prefix: str = "", static_dir: Path | None = None) -> FastAPI:
    app = FastAPI(title="Ledger — personal portfolio manager", version="0.1.0")
    # DNS-rebinding guard: the API is loopback-only with no login, so refuse any
    # request whose Host is not a loopback name ("testserver" is TestClient's).
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"]
    )

    register_db_error_handlers(app)

    api = APIRouter(prefix=api_prefix)

    @api.get("/health", tags=["meta"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    api.include_router(accounts.router)
    api.include_router(instruments.router)
    api.include_router(transactions.router)
    api.include_router(imports.router)
    api.include_router(positions.router)
    api.include_router(valuations.router)
    # Before prices: its GET /prices/{instrument_id} would take "refresh-status".
    api.include_router(refresh_status.router)
    api.include_router(prices.router)
    api.include_router(portfolio.router)
    api.include_router(market.router)
    app.include_router(api)

    if static_dir is not None:
        _serve_ui(app, static_dir, api_prefix.strip("/"))
    return app


def _serve_ui(app: FastAPI, static_dir: Path, api_segment: str) -> None:
    """Serve the built UI: /assets as static files, files at the root of the build (Vite's
    public/, e.g. theme-init.js) as themselves, anything else falls back to index.html."""
    app.mount("/assets", StaticFiles(directory=static_dir / "assets"), name="assets")
    root = static_dir.resolve()
    top_level = {p.name for p in root.iterdir() if p.is_file()}

    # Registered last so it never shadows an API route.
    @app.get("/{path:path}", include_in_schema=False)
    def ui(path: str) -> FileResponse:
        if api_segment and (path == api_segment or path.startswith(api_segment + "/")):
            raise HTTPException(status_code=404)
        # Only names listed from the build folder itself, so no path can reach outside it.
        if path in top_level:
            return FileResponse(root / path)
        return FileResponse(root / "index.html")


app = create_app()
