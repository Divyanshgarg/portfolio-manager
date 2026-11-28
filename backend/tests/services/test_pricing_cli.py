from datetime import date
from types import SimpleNamespace
from decimal import Decimal

import click
from typer.testing import CliRunner

from ledger import cli
from ledger.domain.enums import FetchOutcome
from ledger.models import Instrument
from ledger.pricing.nse import DayResult
from ledger.services.pricing import FetchReport, PriceService

from .fakes import TODAY, FakeAmfi, FakeMfapi, FakeNse, FakeNseIndex, nse_quote, ok_day


def use_fakes(monkeypatch, nse):
    monkeypatch.setattr(cli, "today_in_india", lambda: TODAY)
    monkeypatch.setattr(
        cli,
        "build_price_service",
        lambda session, client, today: PriceService(
            session, nse=nse, amfi=FakeAmfi(), mfapi=FakeMfapi(), nse_index=FakeNseIndex(), today=today
        ),
    )


def test_prices_fetch_names_what_it_could_not_price(seeded, monkeypatch):
    use_fakes(monkeypatch, FakeNse())

    result = CliRunner().invoke(cli.app, ["prices", "fetch"])

    assert result.exit_code == 0, result.output
    assert "no price source: HDFCBANK" in result.output


def test_prices_backfill_exits_non_zero_when_a_day_failed(seeded, monkeypatch):
    friday = date(2026, 9, 18)
    use_fakes(monkeypatch, FakeNse({friday: DayResult(FetchOutcome.FAILED, {}, "HTTP 503")}))
    seeded.get(Instrument, "HDFCBANK").exchange = "NSE"
    seeded.commit()

    result = CliRunner().invoke(cli.app, ["prices", "backfill", "--from", "2026-09-17", "--to", "2026-09-18"])

    assert result.exit_code == 1, result.output
    assert "FAILED  nse 2026-09-18: HTTP 503" in result.output


def test_prices_backfill_refuses_a_reversed_range(seeded, monkeypatch):
    """--from after --to is a usage error (typer.BadParameter), not a
    traceback from the service's own ValueError."""
    use_fakes(monkeypatch, FakeNse())

    result = CliRunner().invoke(
        cli.app, ["prices", "backfill", "--from", "2026-09-18", "--to", "2026-09-17"]
    )

    assert result.exit_code != 0
    assert "Traceback" not in result.output
    assert "--from" in click.unstyle(result.output)  # CI forces colour


def test_prices_fetch_reports_no_price_found_when_nse_answers_without_it(seeded, monkeypatch):
    """NSE answers OK for a day in the window, but its quotes never carry
    HDFCBANK's ISIN: it is routed and answered, so it is a miss, not a
    missing source."""
    friday = date(2026, 9, 18)
    seeded.get(Instrument, "HDFCBANK").exchange = "NSE"
    seeded.commit()
    use_fakes(
        monkeypatch,
        FakeNse({friday: ok_day(nse_quote("INE000000000", friday, Decimal("100.0000")))}),
    )

    result = CliRunner().invoke(cli.app, ["prices", "fetch"])

    assert result.exit_code == 0, result.output
    assert "no price found: HDFCBANK" in result.output


def _fixed_report(monkeypatch, **fields):
    monkeypatch.setattr(cli, "today_in_india", lambda: TODAY)
    monkeypatch.setattr(
        cli, "build_price_service",
        lambda session, client, today: SimpleNamespace(fetch_latest=lambda: FetchReport(**fields)),
    )


def test_warnings_alone_exit_zero(seeded, monkeypatch):
    warning = "nse-index 2026-11-27: conflicting closes for: Nifty 50"
    _fixed_report(monkeypatch, warnings=[warning])

    result = CliRunner().invoke(cli.app, ["prices", "fetch"])

    assert result.exit_code == 0, result.output
    assert f"WARNING  {warning}" in result.output


def test_failures_still_exit_one(seeded, monkeypatch):
    _fixed_report(monkeypatch, failures=["amfi: timeout"])

    result = CliRunner().invoke(cli.app, ["prices", "fetch"])

    assert result.exit_code == 1, result.output
    assert "FAILED  amfi: timeout" in result.output
