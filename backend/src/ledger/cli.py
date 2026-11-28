from datetime import datetime
from pathlib import Path

import typer

from ledger.clock import today_in_india
from ledger.db import SessionLocal
from ledger.domain.valuation import PositionValue, summarize
from ledger.pricing.http import make_client
from ledger.repositories.write_lock import lock_ledger_writes
from ledger.services.pricing import FetchReport, build_price_service
from ledger.services.recompute import RecomputeService
from ledger.services.valuation import ValuationService

app = typer.Typer(help="Ledger portfolio manager")
prices_app = typer.Typer(help="Fetch market prices into the price store.")
app.add_typer(prices_app, name="prices")
valuations_app = typer.Typer(help="The materialised daily valuation series.")
app.add_typer(valuations_app, name="valuations")
desktop_app = typer.Typer(help="The Mac desktop app.")
app.add_typer(desktop_app, name="desktop")

_DATE = ["%Y-%m-%d"]


@app.command()
def recompute(instrument: str | None = typer.Option(None, help="Limit to one instrument")) -> None:
    """Rebuild tax lots and consumptions from the transaction ledger."""
    with SessionLocal() as session:
        lock_ledger_writes(session)
        report = RecomputeService(session).rebuild(instrument_id=instrument)
        session.commit()
    typer.echo(
        f"lots={report.lots_written} "
        f"consumptions={report.consumptions_written} "
        f"positions={report.positions}"
    )


@app.command()
def positions(
    as_of: datetime | None = typer.Option(None, "--as-of", formats=_DATE, help="Value on this date [today]"),
) -> None:
    """Print open positions at market value on a date."""
    day = as_of.date() if as_of else today_in_india()
    with SessionLocal() as session:
        values = ValuationService(session).value_as_of(day)
    for v in values:
        typer.echo(_position_line(v))
    total = summarize(values, day)
    typer.echo(
        f"total      value={total.market_value:>14} cost={total.cost_basis:>14} "
        f"gain={total.unrealized_gain:>12} unpriced={total.unpriced} stale={total.stale} adjusted={total.adjusted}"
    )


def _dash(value: object) -> str:
    return "-" if value is None else str(value)


def _position_line(v: PositionValue) -> str:
    return (
        f"{v.account_id:10} {v.instrument_id:14} qty={v.quantity:>14} "
        f"cost={v.cost_basis:>14} price={_dash(v.price):>12} on={_dash(v.price_date):>10} "
        f"value={_dash(v.market_value):>14} gain={_dash(v.unrealized_gain):>12}"
        + ("  STALE" if v.stale else "")
        + ("  ADJUSTED" if v.price_adjusted else "")
    )


@prices_app.command("fetch")
def prices_fetch() -> None:
    """Latest prices: a week of NSE bhavcopies and index files, and AMFI's NAVs."""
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
    end_date = end.date() if end else today
    if start.date() > end_date:
        raise typer.BadParameter(f"--from {start.date()} is after --to {end_date}")
    with SessionLocal() as session, make_client() as client:
        report = build_price_service(session, client, today).backfill(
            start.date(), end_date, force=force
        )
    _print_fetch_report(report)


def _print_fetch_report(report: FetchReport) -> None:
    typer.echo(f"prices written: {report.prices_written}")
    typer.echo(
        f"daily files: ok={report.days_ok} no_trading={report.days_no_trading} "
        f"failed={report.days_failed} not_yet_published={report.days_pending} "
        f"already_fetched={report.days_skipped}"
    )
    for failure in report.failures:
        typer.echo(f"FAILED  {failure}")
    for warning in report.warnings:
        typer.echo(f"WARNING  {warning}")
    for instrument_id in report.unroutable:
        typer.echo(
            f"no price source: {instrument_id} "
            "(set exchange=NSE with an ISIN, an AMFI scheme code, "
            "or exchange=INDEX with the NSE index name as symbol, e.g. 'Nifty 50')"
        )
    for instrument_id in report.unmatched:
        typer.echo(f"no price found: {instrument_id} (check its ISIN, scheme code, or index name in symbol)")
    if report.failures:
        raise typer.Exit(code=1)


@valuations_app.command("rebuild")
def valuations_rebuild(
    start: datetime | None = typer.Option(None, "--from", formats=_DATE, help="First day [first trade]"),
    end: datetime | None = typer.Option(None, "--to", formats=_DATE, help="Last day [today]"),
) -> None:
    """Recompute daily_valuations from the ledger and the price store."""
    end_date = end.date() if end else today_in_india()
    if start and start.date() > end_date:
        raise typer.BadParameter(f"--from {start.date()} is after --to {end_date}")
    with SessionLocal() as session:
        lock_ledger_writes(session)
        report = ValuationService(session).rebuild_daily(
            start=start.date() if start else None,
            end=end_date,
        )
        session.commit()
    span = f" from {report.start} to {report.end}" if report.start else ""
    typer.echo(f"days={report.days} rows={report.rows}{span}")


@desktop_app.command("run")
def desktop_run(
    parent_pid: int | None = typer.Option(
        None, "--parent-pid", help="Shut down when this process (the app's shell) exits"
    ),
) -> None:
    """Run the desktop sidecar: private Postgres, migrations, API and UI on loopback.

    Prints `ready <port>` or one `error ...` line on stdout (exit code 3 after an error).
    """
    from ledger.desktop.sidecar import main

    raise typer.Exit(code=main(parent_pid))


@desktop_app.command("import-dump")
def desktop_import_dump(
    file: Path = typer.Argument(..., help="A `pg_dump -Fc` of an existing ledger database"),
) -> None:
    """Move an existing ledger into the app, once. Run it with Ledger closed.

    Refused if the app already holds any data; nothing is merged or synced.
    """
    from ledger.desktop import importer
    from ledger.desktop.paths import app_paths
    from ledger.desktop.postgres import AlreadyRunning

    try:
        summary = importer.import_dump(app_paths(), file)
    except importer.NotEmpty:
        typer.echo("The app already has data; import refused.", err=True)
        raise typer.Exit(code=1) from None
    except AlreadyRunning:
        typer.echo("Close Ledger first.", err=True)
        raise typer.Exit(code=1) from None
    except importer.ImportFailed as e:
        typer.echo(f"Import failed: {e}", err=True)
        raise typer.Exit(code=1) from None
    typer.echo(
        f"imported transactions={summary.transactions} valuation_rows={summary.valuation_rows}"
    )


if __name__ == "__main__":
    app()
