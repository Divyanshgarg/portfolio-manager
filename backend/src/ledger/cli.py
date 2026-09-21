import typer

from ledger.db import SessionLocal
from ledger.domain.replay import replay
from ledger.services.recompute import RecomputeService

app = typer.Typer(help="Ledger portfolio manager")


@app.command()
def recompute(instrument: str | None = typer.Option(None, help="Limit to one instrument")) -> None:
    """Rebuild tax lots and consumptions from the transaction ledger."""
    with SessionLocal() as session:
        report = RecomputeService(session).rebuild(instrument_id=instrument)
        session.commit()
    typer.echo(
        f"lots={report.lots_written} "
        f"consumptions={report.consumptions_written} "
        f"positions={report.positions}"
    )


@app.command()
def positions() -> None:
    """Print current open positions derived from the ledger."""
    with SessionLocal() as session:
        result = replay(RecomputeService(session).ledger_events())
    for p in result.positions:
        typer.echo(
            f"{p.account_id:10} {p.instrument_id:14} "
            f"qty={p.quantity:>14} cost={p.cost_basis:>16}"
        )


if __name__ == "__main__":
    app()
