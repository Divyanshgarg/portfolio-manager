"""Reset the ledger_e2e database to a fixed fixture, and optionally serve the API on it.

    .venv/bin/python scripts/e2e_db.py              # reset only
    .venv/bin/python scripts/e2e_db.py serve 8001   # reset, then uvicorn on 127.0.0.1:8001

Playwright runs the second form. Like the test suite's database, this one is
TRUNCATEd, so the guard refuses any database whose name does not end in _e2e.
"""

import os
import pathlib
import sys
from datetime import date
from decimal import Decimal

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "tests"))   # dbsafety
sys.path.insert(0, str(ROOT / "backend" / "src"))

TABLES = [
    "daily_valuations", "prices", "price_fetch_log",
    "lot_consumptions", "tax_lots", "transactions",
    "corporate_actions", "instruments", "accounts", "import_batches",
]


def e2e_url(dev_url: str) -> str:
    base, sep, name = dev_url.rpartition("/")
    if not sep or not name:
        raise ValueError(f"cannot find a database name in {dev_url!r}")
    return dev_url if name.endswith("_e2e") else f"{base}/{name}_e2e"


def assert_e2e_database(name: str | None) -> None:
    if not name or not name.endswith("_e2e"):
        raise RuntimeError(f"refusing to reset {name!r}: the e2e database name must end in _e2e")


def reset() -> None:
    from dbsafety import development_url

    os.environ["DATABASE_URL"] = e2e_url(development_url())

    # Imported only now: the engine binds DATABASE_URL at import time.
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url

    from ledger.clock import today_in_india
    from ledger.db import SessionLocal, engine
    from ledger.domain.enums import TxnType
    from ledger.models import Account, Instrument
    from ledger.repositories.prices import PriceRepository
    from ledger.services.ledger_service import LedgerService
    from ledger.services.valuation import ValuationService

    assert_e2e_database(engine.url.database)
    url = make_url(os.environ["DATABASE_URL"])
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        if not conn.execute(text("SELECT 1 FROM pg_database WHERE datname = :n"),
                            {"n": url.database}).scalar():
            conn.execute(text(f'CREATE DATABASE "{url.database}"'))
    admin.dispose()
    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")

    with SessionLocal() as s:
        s.execute(text(f"TRUNCATE {', '.join(TABLES)} CASCADE"))
        s.add(Account(id="ZERODHA", name="Zerodha", institution="Zerodha",
                      account_type="DEMAT", currency="INR"))
        s.add(Account(id="KITE", name="Kite (empty)", institution="Zerodha",
                      account_type="DEMAT", currency="INR"))
        for id_, name, isin in (("INFY", "Infosys", "INE009A01021"),
                                ("TCS", "Tata Consultancy Services", "INE467B01029")):
            s.add(Instrument(id=id_, name=name, isin=isin, symbol=id_, exchange="NSE",
                             asset_class="EQUITY", valuation_method="MARKET_PRICE", currency="INR"))
        s.flush()
        LedgerService(s).book(account_id="ZERODHA", instrument_id="INFY", txn_type=TxnType.BUY,
                              trade_date=date(2026, 9, 1), quantity=Decimal("10"),
                              price=Decimal("1000.00"))
        prices = PriceRepository(s)
        for id_, closes in (("INFY", ("1000.00", "1040.00", "1020.50")),
                            ("TCS", ("2900.00", "3000.00", "3050.00"))):
            for day, close in zip((date(2026, 9, 1), date(2026, 9, 15), date(2026, 10, 6)), closes):
                prices.upsert(id_, day, Decimal(close), "nse-udiff")
        ValuationService(s).refresh_from(date(2026, 9, 1), today_in_india())
        s.commit()
    print(f"reset {url.database}")


def main(argv: list[str]) -> None:
    reset()
    if argv[:1] == ["serve"]:
        port = argv[1] if len(argv) > 1 else "8001"
        uvicorn = str(ROOT / ".venv" / "bin" / "uvicorn")
        os.chdir(ROOT)
        os.environ["IMPORT_BACKFILL"] = "false"   # no network: new instruments get no price history
        os.execv(uvicorn, [uvicorn, "ledger.api.app:app", "--host", "127.0.0.1", "--port", port])


if __name__ == "__main__":
    main(sys.argv[1:])
