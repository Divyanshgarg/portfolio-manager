from datetime import datetime

import typer

from ledger.clock import today_in_india
from ledger.db import SessionLocal
from ledger.domain.replay import replay
from ledger.pricing.http import make_client
from ledger.services.pricing import FetchReport, build_price_service
from ledger.services.recompute import RecomputeService

app = typer.Typer(help="Ledger portfolio manager")
prices_app = typer.Typer(help="Fetch market prices into the price store.")
app.add_typer(prices_app, name="prices")

_DATE = ["%Y-%m-%d"]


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


@prices_app.command("fetch")
def prices_fetch() -> None:
    """Latest prices: a week of NSE bhavcopies, AMFI's NAVs, and index closes."""
    with SessionLocal() as session, make_client() as client:
        report = build_price_service(session, client, today_in_india()).fetch_latest()
    _print_fetch_report(report)


@prices_app.command("backfill")
def prices_backfill(
    start: datetime = typer.Option(..., "--from", formats=_DATE, help="First date to fetch"),
    end: datetime | None = typer.Option(None, "--to", formats=_DATE, help="Last date [today]"),
    force: bool = typer.Option(False, "--force", help="Re-read dates the fetch log already has"),
) -> None:
    """Price history. Resumable: interrupt it freely, then run it again."""
    today = today_in_india()
    with SessionLocal() as session, make_client() as client:
        report = build_price_service(session, client, today).backfill(
            start.date(), end.date() if end else today, force=force
        )
    _print_fetch_report(report)


def _print_fetch_report(report: FetchReport) -> None:
    typer.echo(f"prices written: {report.prices_written}")
    typer.echo(
        f"nse days: ok={report.days_ok} no_trading={report.days_no_trading} "
        f"failed={report.days_failed} not_yet_published={report.days_pending} "
        f"already_fetched={report.days_skipped}"
    )
    for failure in report.failures:
        typer.echo(f"FAILED  {failure}")
    for instrument_id in report.unroutable:
        typer.echo(
            f"no price source: {instrument_id} "
            "(set exchange=NSE with an ISIN, an AMFI scheme code, or exchange=INDEX with a symbol)"
        )
    for instrument_id in report.unmatched:
        typer.echo(f"no price found: {instrument_id} (check its ISIN or scheme code)")
    if report.failures:
        raise typer.Exit(code=1)


if __name__ == "__main__":
    app()
