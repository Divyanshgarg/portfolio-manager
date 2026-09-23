from datetime import date

from typer.testing import CliRunner

from ledger import cli
from ledger.domain.enums import FetchOutcome
from ledger.models import Instrument
from ledger.pricing.nse import DayResult
from ledger.services.pricing import PriceService

from .fakes import TODAY, FakeAmfi, FakeMfapi, FakeNse, FakeYahoo


def use_fakes(monkeypatch, nse):
    monkeypatch.setattr(cli, "today_in_india", lambda: TODAY)
    monkeypatch.setattr(
        cli,
        "build_price_service",
        lambda session, client, today: PriceService(
            session, nse=nse, amfi=FakeAmfi(), mfapi=FakeMfapi(), yahoo=FakeYahoo(), today=today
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
