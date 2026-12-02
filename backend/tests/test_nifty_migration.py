import importlib.util
import pathlib

from sqlalchemy import text

from ledger.db import engine
from ledger.models import Instrument

PATH = next((pathlib.Path(__file__).resolve().parents[1] / "alembic" / "versions")
            .glob("*_nifty50_index.py"))
spec = importlib.util.spec_from_file_location("nifty50_migration", PATH)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


def nifty_rows(session):
    return session.execute(text(
        "SELECT id, name, symbol, exchange, asset_class, valuation_method, currency"
        " FROM instruments WHERE exchange = 'INDEX'")).all()


def test_upgrade_creates_nifty50_once(session):
    with engine.begin() as conn:
        assert migration.ensure_nifty50(conn) is True
        assert migration.ensure_nifty50(conn) is False

    assert [tuple(r) for r in nifty_rows(session)] == [
        ("NIFTY50", "NIFTY 50", "Nifty 50", "INDEX", "EQUITY", "MARKET_PRICE", "INR")]


def test_upgrade_is_a_no_op_when_an_index_row_already_has_that_symbol(session):
    session.add(Instrument(id="MYNIFTY", symbol=" NIFTY  50 ", exchange="INDEX",
                           name="Nifty fifty", asset_class="EQUITY",
                           valuation_method="MARKET_PRICE", currency="INR"))
    session.commit()

    with engine.begin() as conn:
        assert migration.ensure_nifty50(conn) is False

    assert [tuple(r) for r in nifty_rows(session)] == [
        ("MYNIFTY", "Nifty fifty", " NIFTY  50 ", "INDEX", "EQUITY", "MARKET_PRICE", "INR")]


def test_upgrade_does_not_collide_with_an_existing_id(session):
    session.add(Instrument(id="NIFTY50", symbol="Other", exchange="NSE", name="Other",
                           asset_class="EQUITY", valuation_method="MARKET_PRICE",
                           currency="INR"))
    session.commit()

    with engine.begin() as conn:
        assert migration.ensure_nifty50(conn) is False


def test_downgrade_keeps_a_row_that_has_prices(session):
    from datetime import date
    from decimal import Decimal

    from ledger.repositories.prices import PriceRepository
    with engine.begin() as conn:
        migration.ensure_nifty50(conn)
    PriceRepository(session).upsert("NIFTY50", date(2026, 9, 18), Decimal("1"), "nse-index")
    session.commit()

    with engine.begin() as conn:
        migration.remove_nifty50(conn)

    assert [r.id for r in nifty_rows(session)] == ["NIFTY50"]


def test_downgrade_removes_an_unused_row(session):
    with engine.begin() as conn:
        migration.ensure_nifty50(conn)
        migration.remove_nifty50(conn)

    assert nifty_rows(session) == []


def test_downgrade_keeps_a_row_it_did_not_create(session):
    session.add(Instrument(id="NIFTY50", symbol="Other", exchange="NSE", name="Other",
                           asset_class="EQUITY", valuation_method="MARKET_PRICE",
                           currency="INR"))
    session.commit()

    with engine.begin() as conn:
        migration.remove_nifty50(conn)

    assert session.execute(text("SELECT count(*) FROM instruments")).scalar() == 1
