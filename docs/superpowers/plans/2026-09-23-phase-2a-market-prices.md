# Phase 2a — Market Prices and Valuation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give every equity, ETF and mutual fund holding a market value on any date, from free public price sources.

**Architecture:** A `prices` table holds only as-traded closes and NAVs. Four adapters fill it, and each adapter splits into a pure parser and a thin HTTP shell. A pure `domain/valuation` module values positions against a price lookup. A service materialises a daily series, and FastAPI exposes positions at market value, the series, and price history.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2.0, Alembic, PostgreSQL 16, httpx (promoted from a dev dependency), Typer, pytest.

**Spec:** `docs/superpowers/specs/2026-09-23-phase-2a-market-prices-design.md`

## Global Constraints

Every task's requirements implicitly include this section.

- **Python 3.12+.** Run everything via `.venv/bin/...`. The system Python is 3.9 and must not be used.
- **`Decimal` for every price, quantity and amount. `float` is forbidden** in any monetary path. JSON from a price source is parsed with `json.loads(text, parse_float=Decimal)`, so a JSON number becomes a `Decimal` straight from its text and never passes through a float. Yahoo's index closes arrive as float32 artefacts such as `23270.599609375`, and are rounded to the published two-decimal value with `money()`.
- **The price store holds only as-traded prices, never adjusted ones.** The ledger applies splits and bonuses to quantity, so an adjusted price counts each corporate action twice and halves every earlier valuation. Equity prices come only from the NSE bhavcopy. Yahoo is used only for instruments with `exchange == "INDEX"`.
- **No adapter may alter a price for a corporate action.** The ledger alone owns corporate actions.
- **Tests never touch the network.** Parsers are tested on recorded text, and adapters on `httpx.MockTransport`. Every successful-response fixture in this plan is real, captured from the live source on 2026-09-23. Where a test needs a different order or a malformed row, it reorders real rows or blanks one field of one, rather than inventing values. Error responses are constructed, in the shape the source uses.
- **The domain core (`backend/src/ledger/domain/`) performs no I/O**: no database, network, clock or config. A date such as "today" arrives as a parameter.
- **"Today" means today in `Asia/Kolkata`.** It is computed only in `ledger/clock.py`, and only the CLI and the API call it.
- **Rounding is `ROUND_HALF_UP`**, via the existing `money()` / `price()` / `quantity()` helpers.
- **Column precision:** amounts `Numeric(18, 2)`, quantities `Numeric(20, 4)`, prices `Numeric(18, 4)`, as in Phase 1.
- **Money serialises as a quoted JSON string** on the wire, as in Phase 1.
- **Every commit message ends with** `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

---

## File Structure

```
backend/src/ledger/
  clock.py                        NEW  today in Asia/Kolkata -- the only clock read
  domain/
    enums.py                      MOD  + FetchOutcome
    replay.py                     MOD  LotRecord.remaining_cost
    valuation.py                  NEW  pure: value positions against a price lookup
  models/
    price.py                      NEW  DailyPrice, PriceFetchLog
    daily_valuation.py            NEW  DailyValuation
    tax_lot.py                    MOD  + remaining_cost, documented total_cost
    __init__.py                   MOD  exports
  repositories/
    prices.py                     NEW  PriceRepository, FetchLogRepository
    instruments.py                MOD  + list_all
  pricing/                        NEW  adapters: they do I/O, so they are not domain
    __init__.py
    base.py                       Quote, PriceSourceError, shared cell and date parsing
    http.py                       make_client: UA, timeout, redirects
    nse.py                        parsers for both formats + NseBhavcopyAdapter
    amfi.py                       parse_navall + AmfiNavAdapter
    mfapi.py                      parse_mfapi + MfapiHistoryAdapter
    yahoo.py                      parse_chart + YahooIndexAdapter
  services/
    recompute.py                  MOD  writes remaining_cost
    pricing.py                    NEW  PriceService: fetch latest, backfill, routing
    valuation.py                  NEW  ValuationService: value_as_of, rebuild_daily
  api/
    schemas.py                    MOD  PositionValueOut, ValuationPointOut, PriceOut
    deps.py                       MOD  + date_window: from/to defaults, settled at the edge
    app.py                        MOD  include the new routers
    routers/positions.py          NEW
    routers/valuations.py         NEW
    routers/prices.py             NEW
    routers/instruments.py        MOD  + GET /instruments
  cli.py                          MOD  prices fetch/backfill, valuations rebuild, positions --as-of
backend/alembic/versions/         NEW  three migrations, chained from 5cf07b58abec
scripts/seed_demo.py              MOD  a fund and a benchmark; clears the new tables
README.md                         MOD  test isolation, market prices, new endpoints
backend/tests/
  dbsafety.py                     NEW  test-database URL + guard; imports nothing from ledger
  conftest.py                     MOD  redirect to ledger_test, guard, new tables
  test_isolation.py               NEW
  test_no_float_columns.py        NEW
  pricing/                        NEW  parser + adapter tests, no network
  domain/test_valuation.py        NEW
  repositories/test_prices.py     NEW
  services/fakes.py               NEW  adapters with real supports(), canned answers
  services/test_pricing.py        NEW
  services/test_pricing_cli.py    NEW
  services/test_valuation.py      NEW
  api/test_market_api.py          NEW
```

Adapters live in `pricing/`, not `domain/`, because they perform I/O. Each is split into a **pure parser** (text in, `Quote`s out) and a **thin adapter** that fetches, then calls the parser. That keeps the fiddly part — every real-world quirk of each file format — testable as plain functions on plain strings.

**Migration chain:** `5cf07b58abec` (Phase 1 head) → `b1f0c2d3e4a5` (Task 2) → `c2a1d3e4f5b6` (Task 3) → `d3b2e4f5a6c7` (Task 10). Migrations are hand-written rather than autogenerated, so the plan fixes their exact content.

---

### Task 1: The test suite gets its own database

**Why this is first.** The fixtures `TRUNCATE` every table before each test, and the suite currently connects to the same `ledger` database the demo portfolio lives in. Once real holdings exist there, `pytest` would erase them. Nothing else in this plan should be built while that is true.

**Files:**
- Create: `backend/tests/dbsafety.py`
- Create: `backend/tests/test_isolation.py`
- Modify: `backend/tests/conftest.py`
- Modify: `README.md` (the "Running the tests" section)

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces:
  - `dbsafety.development_url() -> str`
  - `dbsafety.derive_test_url(dev_url: str) -> str`
  - `dbsafety.assert_test_database(name: str | None) -> None`, which raises `dbsafety.NotATestDatabase`
  - After this task, every test runs against `ledger_test`. Later tasks add their new tables to `conftest.TABLES`.

**Background the implementer needs.** `ledger.db` builds its engine at import time from `ledger.config.settings.database_url`, and `settings` is created when `ledger.config` is first imported. So the test URL must be placed in the environment **before anything imports `ledger`**. Set any later, it is silently ignored. That is why `dbsafety.py` must import nothing from `ledger`, and why `conftest.py` sets the variable on its first lines. `pydantic-settings` gives an environment variable precedence over `.env`, which Phase 1 verified.

`backend/tests/` has no `__init__.py`, so pytest puts that directory on `sys.path`. That is what lets both `conftest.py` and `test_isolation.py` import `dbsafety` directly.

- [ ] **Step 1: Write the failing test**

`backend/tests/test_isolation.py`:
```python
"""The suite must never run against a database that holds real data."""

import pytest

from dbsafety import NotATestDatabase, assert_test_database, derive_test_url
from ledger.db import engine


def test_the_suite_is_connected_to_a_test_database():
    assert engine.url.database.endswith("_test"), engine.url.database


@pytest.mark.parametrize("name", ["ledger", "production", "ledger_testing", "", None])
def test_the_guard_refuses_a_database_not_named_test(name):
    with pytest.raises(NotATestDatabase):
        assert_test_database(name)


def test_the_guard_accepts_a_test_database():
    assert_test_database("ledger_test")


def test_deriving_the_test_url_keeps_credentials_and_swaps_only_the_name():
    url = "postgresql+psycopg://ledger:s3cret@db.example:6543/ledger"
    assert derive_test_url(url) == (
        "postgresql+psycopg://ledger:s3cret@db.example:6543/ledger_test"
    )


def test_deriving_the_test_url_is_idempotent():
    url = "postgresql+psycopg://u:p@localhost:5432/ledger_test"
    assert derive_test_url(url) == url
```

`ledger_testing` is in the refused list on purpose. It contains `_test` but does not end with it, and a guard that checked `"_test" in name` would let it through.

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/bin/pytest backend/tests/test_isolation.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'dbsafety'`

- [ ] **Step 3: Implement `dbsafety.py`**

`backend/tests/dbsafety.py`:
```python
"""Keep the test suite off any database that holds real data.

Imports nothing from `ledger`. The engine binds its URL when `ledger.config`
is first imported, so everything here has to run before that import, and so
must not trigger it.
"""

import os
import pathlib

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
FALLBACK_URL = "postgresql+psycopg://ledger:change-me-locally@localhost:5432/ledger"


class NotATestDatabase(RuntimeError):
    """Raised when the suite would connect to a database not named *_test."""


def development_url() -> str:
    """The URL the application itself would use, read without importing it."""
    if url := os.environ.get("DATABASE_URL"):
        return url
    env_file = REPO_ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() == "DATABASE_URL":
                return value.strip().strip("\"'")
    return FALLBACK_URL


def derive_test_url(dev_url: str) -> str:
    """Point a database URL at `<name>_test`, leaving credentials alone.

    Deriving it, rather than hard-coding a second URL, means a password
    changed in .env reaches the test suite automatically.
    """
    base, sep, name = dev_url.rpartition("/")
    if not sep or not name:
        raise ValueError(f"cannot find a database name in {dev_url!r}")
    return dev_url if name.endswith("_test") else f"{base}/{name}_test"


def assert_test_database(name: str | None) -> None:
    """The check that makes the protection reliable, whatever setup did.

    Redirecting the URL is the mechanism; this is the guarantee. If the
    redirect is ever broken, the suite stops instead of truncating real data.
    """
    if not name or not name.endswith("_test"):
        raise NotATestDatabase(
            f"refusing to run the test suite against {name!r}: the fixtures "
            "TRUNCATE every table, so the database name must end in _test"
        )
```

- [ ] **Step 4: Redirect the suite in `conftest.py`**

Replace the top of `backend/tests/conftest.py`, from the first line down to and including the `TABLES = [...]` block, with:
```python
import os

from dbsafety import (
    NotATestDatabase,
    assert_test_database,
    derive_test_url,
    development_url,
)

# Redirect the whole suite to a dedicated database BEFORE anything imports
# ledger.config. The engine binds its URL at import time, so this has to run
# first; set any later, it is silently ignored. The `session` fixture
# TRUNCATEs every table, and against the development database that erased
# whatever was there -- observed replacing the demo portfolio with fixtures.
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or derive_test_url(
    development_url()
)

import pathlib  # noqa: E402

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from ledger.db import SessionLocal, engine  # noqa: E402
from ledger.models import Account, Instrument  # noqa: E402

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

TABLES = [
    "lot_consumptions", "tax_lots", "transactions",
    "corporate_actions", "instruments", "accounts",
]


def _ensure_database_exists() -> None:
    """Create the test database if it is absent.

    The Postgres data volume already exists, so Postgres will not re-run its
    init scripts; the database has to be created from here. CREATE DATABASE
    cannot run inside a transaction, hence AUTOCOMMIT on a connection to the
    `postgres` maintenance database.
    """
    url = make_url(os.environ["DATABASE_URL"])
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            found = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": url.database},
            ).scalar()
            if not found:
                conn.execute(text(f'CREATE DATABASE "{url.database}"'))
    finally:
        admin.dispose()
```

Then replace the existing `schema` fixture's body so the guard runs **before** anything is created or migrated:
```python
@pytest.fixture(scope="session", autouse=True)
def schema():
    """Migrate with Alembic rather than Base.metadata.create_all.

    create_all cannot represent the append-only trigger: it is raw DDL inside a
    migration with no ORM-metadata equivalent. Running the migrations makes a
    green suite a statement about the real schema.

    The guard runs first, before anything is created or migrated, so a broken
    redirect cannot even touch a real database's schema.
    """
    try:
        assert_test_database(engine.url.database)
    except NotATestDatabase as exc:
        pytest.exit(str(exc), returncode=2)
    _ensure_database_exists()
    command.upgrade(Config(str(REPO_ROOT / "alembic.ini")), "head")
    yield
```

Leave the `session` and `seeded` fixtures exactly as they are.

`pytest.exit` stops the whole run with one clear message, rather than erroring every test.

- [ ] **Step 5: Run the isolation tests**

Run: `.venv/bin/pytest backend/tests/test_isolation.py -v`
Expected: all 9 tests PASS (the parametrized guard test counts as 5)

- [ ] **Step 6: Prove the development database survives a full run**

This is the property the task exists for, so verify it directly rather than inferring it:
```bash
.venv/bin/python scripts/seed_demo.py      # the CLI and seed use the DEV database
.venv/bin/ledger positions                 # note the ZERODHA rows
.venv/bin/pytest backend/tests -q
.venv/bin/ledger positions                 # must print the same ZERODHA rows
docker compose exec -T db psql -U ledger -d postgres -t -A \
  -c "SELECT datname FROM pg_database WHERE datname LIKE 'ledger%' ORDER BY 1;"
```
Expected: `ledger positions` prints the identical `ZERODHA  HDFCBANK` and `ZERODHA  INFY` rows before and after the suite, and the last command lists both `ledger` and `ledger_test`.

Before this task, the second `positions` printed `ACC1  HDFCBANK` fixture data instead.

- [ ] **Step 7: Prove the guard fires on a real misconfiguration**

```bash
TEST_DATABASE_URL="postgresql+psycopg://ledger:change-me-locally@localhost:5432/ledger" \
  .venv/bin/pytest backend/tests -q; echo "exit=$?"
.venv/bin/ledger positions
```
Expected: pytest stops immediately with `refusing to run the test suite against 'ledger'` and `exit=2`, and `ledger positions` still prints the ZERODHA rows.

- [ ] **Step 8: Update the README**

In `README.md`, replace the "Running the tests" section body with:
```markdown
```bash
.venv/bin/pytest backend/tests -v
```

The suite runs against its own `ledger_test` database, created on first run,
and never touches `ledger`. That matters: the fixtures `TRUNCATE` every table
before each test. A guard refuses to run against any database whose name does
not end in `_test`, so a misconfiguration stops the suite rather than erasing
your data. Point it elsewhere with `TEST_DATABASE_URL`.
```
```

- [ ] **Step 9: Commit**

```bash
git add backend/tests/dbsafety.py backend/tests/test_isolation.py backend/tests/conftest.py README.md
git commit -m "$(cat <<'MSG'
Run the test suite against its own database

The fixtures TRUNCATE every table, and the suite shared the development
database, so running pytest erased whatever was there -- observed
replacing the demo portfolio with fixture data.

Tests now connect to <name>_test, derived from the development URL so a
changed password follows automatically. The URL is set before anything
imports ledger.config, because the engine binds at import time. A guard
refuses any database not ending in _test and stops the run before
anything is created or migrated.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
MSG
)"
```

---

### Task 2: The price store

**Files:**
- Modify: `backend/src/ledger/domain/enums.py` (add `FetchOutcome`)
- Create: `backend/src/ledger/models/price.py`
- Modify: `backend/src/ledger/models/__init__.py`
- Create: `backend/src/ledger/repositories/prices.py`
- Modify: `backend/src/ledger/repositories/instruments.py` (add `list_all`)
- Create: `backend/alembic/versions/b1f0c2d3e4a5_price_store.py`
- Modify: `backend/tests/conftest.py` (add the two new tables to `TABLES`)
- Test: `backend/tests/repositories/test_prices.py`, `backend/tests/test_no_float_columns.py`

**Interfaces:**
- Consumes: `ledger.models.base.Base`, and `ledger.models.base.Price` (the `Numeric(18, 4)` column type).
- Produces:
  - `ledger.domain.enums.FetchOutcome` — a `StrEnum` with `OK = "ok"`, `NO_TRADING = "no_trading"`, `FAILED = "failed"`
  - `ledger.models.DailyPrice` (table `prices`) and `ledger.models.PriceFetchLog` (table `price_fetch_log`)
  - `ledger.repositories.prices.StoredPrice` — a `NamedTuple` of `(instrument_id: str, price_date: date, close: Decimal, source: str)`
  - `PriceRepository(session)` with `.upsert(instrument_id, price_date, close, source) -> None`, `.latest_on_or_before(instrument_id, on) -> StoredPrice | None`, `.history(instrument_id, start, end) -> list[StoredPrice]`, `.up_to(instrument_ids, end) -> list[StoredPrice]`
  - `FetchLogRepository(session)` with `.record(source, fetch_date, outcome, detail=None) -> None` and `.outcome_for(source, fetch_date) -> FetchOutcome | None`
  - `InstrumentRepository.list_all() -> list[Instrument]`, ordered by name

**Why the model is called `DailyPrice`.** `ledger.models.base` already exports `Price` as the `Numeric(18, 4)` column type. Naming the model `Price` too would make every import ambiguous. The table is still `prices`.

**Why reads return `StoredPrice` rather than ORM objects — read this, it is a real bug otherwise.** `SessionLocal` is configured with `expire_on_commit=False`. Upserts go through a Core `INSERT ... ON CONFLICT`, which never touches the ORM identity map. So if a repository returned `DailyPrice` objects, a second read of the same `(instrument_id, price_date)` after an upsert would hand back the **cached object with the old close**, even across a commit. Selecting columns instead of entities avoids the identity map entirely. The test `test_a_second_upsert_for_the_same_day_replaces_the_first` reads *between* the two writes precisely so that this bug would show.

- [ ] **Step 1: Write the failing tests**

`backend/tests/repositories/test_prices.py`:
```python
from datetime import date
from decimal import Decimal

from ledger.domain.enums import FetchOutcome
from ledger.models import Instrument
from ledger.repositories.instruments import InstrumentRepository
from ledger.repositories.prices import FetchLogRepository, PriceRepository


def test_upsert_stores_a_price(seeded):
    repo = PriceRepository(seeded)
    repo.upsert("HDFCBANK", date(2026, 9, 18), Decimal("731.00"), "nse-udiff")
    seeded.commit()

    got = repo.latest_on_or_before("HDFCBANK", date(2026, 9, 18))
    assert got.close == Decimal("731.0000")
    assert got.source == "nse-udiff"
    assert got.price_date == date(2026, 9, 18)


def test_a_second_upsert_for_the_same_day_replaces_the_first(seeded):
    """Reads BETWEEN the writes, so a stale identity-map object would show.

    With expire_on_commit=False and a Core upsert, returning ORM objects
    would hand back the cached 731.0000 on the second read.
    """
    repo = PriceRepository(seeded)
    repo.upsert("HDFCBANK", date(2026, 9, 18), Decimal("731.00"), "nse-udiff")
    seeded.commit()
    assert repo.latest_on_or_before("HDFCBANK", date(2026, 9, 18)).close == Decimal("731.0000")

    repo.upsert("HDFCBANK", date(2026, 9, 18), Decimal("733.80"), "nse-udiff")
    seeded.commit()
    assert repo.latest_on_or_before("HDFCBANK", date(2026, 9, 18)).close == Decimal("733.8000")
    assert len(repo.history("HDFCBANK", date(2026, 9, 1), date(2026, 9, 30))) == 1


def test_a_friday_price_is_carried_across_the_weekend(seeded):
    repo = PriceRepository(seeded)
    repo.upsert("HDFCBANK", date(2026, 9, 17), Decimal("713.00"), "nse-udiff")  # Thu
    repo.upsert("HDFCBANK", date(2026, 9, 18), Decimal("731.00"), "nse-udiff")  # Fri
    repo.upsert("HDFCBANK", date(2026, 9, 21), Decimal("739.50"), "nse-udiff")  # Mon
    seeded.commit()

    sunday = repo.latest_on_or_before("HDFCBANK", date(2026, 9, 20))
    assert sunday.price_date == date(2026, 9, 18)
    assert sunday.close == Decimal("731.0000")


def test_there_is_no_price_before_the_first_one(seeded):
    repo = PriceRepository(seeded)
    repo.upsert("HDFCBANK", date(2026, 9, 18), Decimal("731.00"), "nse-udiff")
    seeded.commit()

    assert repo.latest_on_or_before("HDFCBANK", date(2026, 9, 17)) is None


def test_history_is_bounded_on_both_ends_and_ordered(seeded):
    repo = PriceRepository(seeded)
    for day, close in ((21, "739.50"), (16, "700.00"), (18, "731.00"), (25, "750.00"), (17, "713.00")):
        repo.upsert("HDFCBANK", date(2026, 9, day), Decimal(close), "nse-udiff")
    seeded.commit()

    got = repo.history("HDFCBANK", date(2026, 9, 17), date(2026, 9, 21))
    assert [p.price_date.day for p in got] == [17, 18, 21]


def test_up_to_returns_only_the_requested_instruments_on_or_before_the_date(seeded):
    seeded.add(Instrument(id="INFY", isin="INE009A01021", symbol="INFY", name="Infosys",
                          asset_class="EQUITY", valuation_method="MARKET_PRICE", currency="INR"))
    seeded.add(Instrument(id="TCS", isin="INE467B01029", symbol="TCS", name="TCS",
                          asset_class="EQUITY", valuation_method="MARKET_PRICE", currency="INR"))
    seeded.commit()
    repo = PriceRepository(seeded)
    for iid in ("HDFCBANK", "INFY", "TCS"):
        repo.upsert(iid, date(2026, 9, 17), Decimal("1"), "nse-udiff")
        repo.upsert(iid, date(2026, 9, 18), Decimal("2"), "nse-udiff")
    seeded.commit()

    got = repo.up_to(["HDFCBANK", "INFY"], date(2026, 9, 17))
    assert sorted((p.instrument_id, p.price_date.day) for p in got) == [
        ("HDFCBANK", 17), ("INFY", 17),
    ]
    assert repo.up_to([], date(2026, 9, 18)) == []


def test_the_fetch_log_records_and_reports_an_outcome(seeded):
    log = FetchLogRepository(seeded)
    assert log.outcome_for("nse", date(2026, 9, 19)) is None

    log.record("nse", date(2026, 9, 19), FetchOutcome.NO_TRADING)
    seeded.commit()

    assert log.outcome_for("nse", date(2026, 9, 19)) is FetchOutcome.NO_TRADING


def test_recording_a_day_again_replaces_its_outcome(seeded):
    """A failed day that later succeeds must stop reading as failed."""
    log = FetchLogRepository(seeded)
    log.record("nse", date(2026, 9, 18), FetchOutcome.FAILED, "HTTP 503")
    seeded.commit()
    assert log.outcome_for("nse", date(2026, 9, 18)) is FetchOutcome.FAILED

    log.record("nse", date(2026, 9, 18), FetchOutcome.OK)
    seeded.commit()
    assert log.outcome_for("nse", date(2026, 9, 18)) is FetchOutcome.OK


def test_fetch_log_outcomes_are_kept_per_source(seeded):
    log = FetchLogRepository(seeded)
    log.record("nse", date(2026, 9, 18), FetchOutcome.OK)
    seeded.commit()

    assert log.outcome_for("nse", date(2026, 9, 18)) is FetchOutcome.OK
    assert log.outcome_for("amfi", date(2026, 9, 18)) is None


def test_list_all_instruments_is_ordered_by_name(seeded):
    seeded.add(Instrument(id="AAA", name="Aardvark Ltd", asset_class="EQUITY",
                          valuation_method="MARKET_PRICE", currency="INR"))
    seeded.add(Instrument(id="ZZZ", name="Zebra Ltd", asset_class="EQUITY",
                          valuation_method="MARKET_PRICE", currency="INR"))
    seeded.commit()

    names = [i.name for i in InstrumentRepository(seeded).list_all()]
    assert names == ["Aardvark Ltd", "HDFC Bank", "Zebra Ltd"]
```

`backend/tests/test_no_float_columns.py`:
```python
"""Money and quantity must be NUMERIC in every table, including new ones.

Phase 1's equivalent test checked one table and six hard-coded column names,
so any table added later went unchecked. This iterates the whole schema, in
both the ORM metadata and the live database.
"""

from sqlalchemy import Float, text

from ledger.db import engine
from ledger.models import Base


def test_no_orm_column_is_a_float():
    offenders = [
        f"{table.name}.{column.name}"
        for table in Base.metadata.tables.values()
        for column in table.columns
        if isinstance(column.type, Float)
    ]
    assert offenders == []


def test_no_live_column_is_a_float():
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT table_name || '.' || column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND data_type IN ('real', 'double precision')"
        )).scalars().all()
    assert rows == []
```

`Float` is a subclass of `Numeric` in SQLAlchemy, so `isinstance(column.type, Float)` catches a float column without flagging a `Numeric` one.

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/pytest backend/tests/repositories/test_prices.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'ledger.repositories.prices'`

- [ ] **Step 3: Add `FetchOutcome`**

Append to `backend/src/ledger/domain/enums.py`:
```python


class FetchOutcome(StrEnum):
    """What a price source said about one date. See the Phase 2a spec §3.

    Only a 404 for a date strictly in the past is NO_TRADING. A 404 for today
    means "not yet published" and is not recorded at all, and anything else
    that goes wrong is FAILED and retried.
    """

    OK = "ok"
    NO_TRADING = "no_trading"
    FAILED = "failed"
```

- [ ] **Step 4: Add the models**

`backend/src/ledger/models/price.py`:
```python
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from ledger.models.base import Base
from ledger.models.base import Price as PriceNumeric


class DailyPrice(Base):
    """An as-traded close or NAV. Never adjusted for a corporate action.

    The ledger applies splits and bonuses to quantity, so an adjusted price
    would count each one twice. See the Phase 2a spec §2.

    Reference data rather than a ledger: re-fetching a day replaces its row,
    so this table deliberately has no append-only trigger.
    """

    __tablename__ = "prices"

    instrument_id: Mapped[str] = mapped_column(
        ForeignKey("instruments.id"), primary_key=True
    )
    price_date: Mapped[date] = mapped_column(Date, primary_key=True)
    close: Mapped[object] = mapped_column(PriceNumeric)
    source: Mapped[str] = mapped_column(String(20))
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class PriceFetchLog(Base):
    """Which dates each source has already been asked about.

    What makes backfill resumable: a date recorded `ok` or `no_trading` is
    skipped next time, while `failed` is retried.
    """

    __tablename__ = "price_fetch_log"

    source: Mapped[str] = mapped_column(String(20), primary_key=True)
    fetch_date: Mapped[date] = mapped_column(Date, primary_key=True)
    outcome: Mapped[str] = mapped_column(String(12))
    detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
```

In `backend/src/ledger/models/__init__.py`, add the import and the two names to `__all__`:
```python
from ledger.models.price import DailyPrice, PriceFetchLog
```
```python
    "DailyPrice",
    "PriceFetchLog",
```

- [ ] **Step 5: Add the migration**

`backend/alembic/versions/b1f0c2d3e4a5_price_store.py`:
```python
"""price store

Revision ID: b1f0c2d3e4a5
Revises: 5cf07b58abec
Create Date: 2026-09-23 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b1f0c2d3e4a5"
down_revision: Union[str, Sequence[str], None] = "5cf07b58abec"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "prices",
        sa.Column("instrument_id", sa.String(36), sa.ForeignKey("instruments.id"),
                  primary_key=True),
        sa.Column("price_date", sa.Date(), primary_key=True),
        sa.Column("close", sa.Numeric(18, 4), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
    )
    op.create_table(
        "price_fetch_log",
        sa.Column("source", sa.String(20), primary_key=True),
        sa.Column("fetch_date", sa.Date(), primary_key=True),
        sa.Column("outcome", sa.String(12), nullable=False),
        sa.Column("detail", sa.String(500), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("price_fetch_log")
    op.drop_table("prices")
```

- [ ] **Step 6: Add the repositories**

`backend/src/ledger/repositories/prices.py`:
```python
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from typing import NamedTuple

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ledger.domain.enums import FetchOutcome
from ledger.models import DailyPrice, PriceFetchLog

_PRICE_COLUMNS = (
    DailyPrice.instrument_id,
    DailyPrice.price_date,
    DailyPrice.close,
    DailyPrice.source,
)


class StoredPrice(NamedTuple):
    instrument_id: str
    price_date: date
    close: Decimal
    source: str


def _stored(row) -> StoredPrice:
    return StoredPrice(row.instrument_id, row.price_date, Decimal(row.close), row.source)


class PriceRepository:
    """Reads select COLUMNS, never DailyPrice entities.

    SessionLocal uses expire_on_commit=False and writes go through a Core
    upsert, which bypasses the identity map. Returning entities would let a
    read after an upsert hand back a cached object with the old close, even
    across a commit.
    """

    def __init__(self, session: Session) -> None:
        self.session = session

    def upsert(
        self, instrument_id: str, price_date: date, close: Decimal, source: str
    ) -> None:
        """Insert a price, or replace the one already stored for that day.

        A re-fetch wins, so a correction the exchange publishes later
        replaces the earlier figure.
        """
        stmt = insert(DailyPrice).values(
            instrument_id=instrument_id,
            price_date=price_date,
            close=close,
            source=source,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[DailyPrice.instrument_id, DailyPrice.price_date],
            set_={
                "close": stmt.excluded.close,
                "source": stmt.excluded.source,
                "fetched_at": func.now(),
            },
        )
        self.session.execute(stmt)

    def latest_on_or_before(self, instrument_id: str, on: date) -> StoredPrice | None:
        stmt = (
            select(*_PRICE_COLUMNS)
            .where(DailyPrice.instrument_id == instrument_id, DailyPrice.price_date <= on)
            .order_by(DailyPrice.price_date.desc())
            .limit(1)
        )
        row = self.session.execute(stmt).first()
        return None if row is None else _stored(row)

    def history(self, instrument_id: str, start: date, end: date) -> list[StoredPrice]:
        stmt = (
            select(*_PRICE_COLUMNS)
            .where(
                DailyPrice.instrument_id == instrument_id,
                DailyPrice.price_date >= start,
                DailyPrice.price_date <= end,
            )
            .order_by(DailyPrice.price_date)
        )
        return [_stored(r) for r in self.session.execute(stmt)]

    def up_to(self, instrument_ids: Iterable[str], end: date) -> list[StoredPrice]:
        """Every stored price for these instruments on or before `end`.

        For building an in-memory index when valuing many dates at once,
        instead of one query per position per day.
        """
        ids = list(instrument_ids)
        if not ids:
            return []
        stmt = (
            select(*_PRICE_COLUMNS)
            .where(DailyPrice.instrument_id.in_(ids), DailyPrice.price_date <= end)
            .order_by(DailyPrice.instrument_id, DailyPrice.price_date)
        )
        return [_stored(r) for r in self.session.execute(stmt)]


class FetchLogRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def record(
        self,
        source: str,
        fetch_date: date,
        outcome: FetchOutcome,
        detail: str | None = None,
    ) -> None:
        stmt = insert(PriceFetchLog).values(
            source=source,
            fetch_date=fetch_date,
            outcome=outcome.value,
            detail=detail[:500] if detail else None,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[PriceFetchLog.source, PriceFetchLog.fetch_date],
            set_={
                "outcome": stmt.excluded.outcome,
                "detail": stmt.excluded.detail,
                "checked_at": func.now(),
            },
        )
        self.session.execute(stmt)

    def outcome_for(self, source: str, fetch_date: date) -> FetchOutcome | None:
        stmt = select(PriceFetchLog.outcome).where(
            PriceFetchLog.source == source, PriceFetchLog.fetch_date == fetch_date
        )
        value = self.session.scalar(stmt)
        return None if value is None else FetchOutcome(value)
```

`detail[:500]` matches the column width, so a long error message cannot fail the write that records it.

Add to `InstrumentRepository` in `backend/src/ledger/repositories/instruments.py`:
```python
    def list_all(self) -> list[Instrument]:
        return list(self.session.scalars(select(Instrument).order_by(Instrument.name)))
```

- [ ] **Step 7: Register the new tables with the fixture**

In `backend/tests/conftest.py`, change `TABLES` to:
```python
TABLES = [
    "prices", "price_fetch_log",
    "lot_consumptions", "tax_lots", "transactions",
    "corporate_actions", "instruments", "accounts",
]
```

- [ ] **Step 8: Run the tests**

Run: `.venv/bin/pytest backend/tests/repositories/test_prices.py backend/tests/test_no_float_columns.py -v`
Expected: all 12 tests PASS

Run: `.venv/bin/pytest backend/tests -q`
Expected: the full suite passes, with no regressions.

- [ ] **Step 9: Migrate the development database too**

```bash
.venv/bin/alembic upgrade head
.venv/bin/alembic current
```
Expected: `b1f0c2d3e4a5 (head)`. The test suite migrates `ledger_test` itself; this step keeps the development database in step.

- [ ] **Step 10: Commit**

```bash
git add backend/src/ledger/domain/enums.py backend/src/ledger/models/ backend/src/ledger/repositories/ \
        backend/alembic/versions/b1f0c2d3e4a5_price_store.py backend/tests/
git commit -m "$(cat <<'MSG'
Add the price store and fetch log

Prices are as-traded only and reference data rather than a ledger, so a
re-fetch replaces a day's row. The fetch log records which dates each
source has been asked about, which is what will make backfill resumable.

Reads return StoredPrice tuples, not ORM entities. With
expire_on_commit=False and a Core upsert that bypasses the identity map,
returning entities would let a read after an upsert hand back a cached
object carrying the old close.

Also checks every table for float columns, in the ORM and the live
database, so new tables cannot slip past.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
MSG
)"
```

---

### Task 3: Record each lot's remaining cost

**Why.** The Phase 1 final review found that `tax_lots.total_cost` holds the lot's **acquisition** cost, not its remaining cost, and nothing said so. A lot bought as 3 units at ₹1,000 plus ₹1 fee, with one unit sold, persists `total_cost = 3001.00` while its true remaining cost is ₹2,000.67. The obvious derivation, `remaining_quantity × cost_per_unit`, gives ₹2,000.6666 and is wrong, because FIFO subtracts the exact consumed amount rather than a proportional share. Phase 3 will compute cost basis from these rows, so the correct figure needs to exist before anything reads it.

The replay already knows the right number: the remaining lots in its working book carry their remaining total. This task surfaces it.

**Files:**
- Modify: `backend/src/ledger/domain/replay.py` (`LotRecord` and its construction)
- Modify: `backend/src/ledger/models/tax_lot.py`
- Modify: `backend/src/ledger/services/recompute.py`
- Create: `backend/alembic/versions/c2a1d3e4f5b6_tax_lot_remaining_cost.py`
- Test: `backend/tests/domain/test_replay.py`, `backend/tests/services/test_recompute.py`

**Interfaces:**
- Consumes: `replay()` and `LotRecord` as they are today. Every `LotRecord` is constructed with keyword arguments, only inside `replay()`.
- Produces:
  - `LotRecord.remaining_cost: Decimal`, added as the **last** field, with no default
  - `TaxLot.remaining_cost`, nullable `Numeric(18, 2)`, written by `recompute`

- [ ] **Step 1: Write the failing tests**

In `backend/tests/domain/test_replay.py`, change the money import to include `price`:
```python
from ledger.domain.money import ZERO, money, price, quantity
```

Append to `backend/tests/domain/test_replay.py`:
```python
def test_a_partly_sold_lot_reports_remaining_cost_separately_from_acquisition_cost():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 1, 1), "3", "1000", fees="1"),
        ev("T2", TxnType.SELL, date(2022, 1, 1), "1", "2000"),
    ])
    lot = r.lots[0]

    assert lot.total_cost == money("3001.00")       # what the lot cost to buy
    assert lot.remaining_cost == money("2000.67")   # 3001.00 less 1000.33 consumed


def test_remaining_cost_is_not_remaining_quantity_times_unit_cost():
    """The proportional formula drifts: 2 x 1000.3333 = 2000.6666.

    FIFO subtracts the exact consumed amount, so the remaining cost is
    2000.67, and it must agree with the position's cost basis.
    """
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 1, 1), "3", "1000", fees="1"),
        ev("T2", TxnType.SELL, date(2022, 1, 1), "1", "2000"),
    ])
    lot = r.lots[0]
    proportional = lot.remaining_quantity * price(lot.total_cost / lot.original_quantity)

    assert proportional == Decimal("2000.66660000")
    assert lot.remaining_cost != proportional
    assert lot.remaining_cost == r.positions[0].cost_basis


def test_a_fully_sold_lot_has_no_remaining_cost():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 1, 1), "3", "1000", fees="1"),
        ev("T2", TxnType.SELL, date(2022, 1, 1), "3", "2000"),
    ])

    assert r.lots[0].total_cost == money("3001.00")
    assert r.lots[0].remaining_cost == ZERO


def test_a_split_leaves_remaining_cost_unchanged():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 1, 1), "100", "1000"),
        ev("T2", TxnType.SPLIT, date(2024, 1, 1), ratio_from=1, ratio_to=2),
    ])

    assert r.lots[0].remaining_quantity == quantity("200")
    assert r.lots[0].remaining_cost == money("100000.00")
```

`test_replay.py` does not import `Decimal` yet. Add `from decimal import Decimal` as its second line, after `from datetime import date`.

Append to `backend/tests/services/test_recompute.py`:
```python
def test_rebuild_persists_remaining_cost_beside_acquisition_cost(seeded):
    svc = LedgerService(seeded)
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
             trade_date=date(2021, 1, 1), quantity=Decimal("3"),
             price=Decimal("1000"), fees=Decimal("1"))
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.SELL,
             trade_date=date(2022, 1, 1), quantity=Decimal("1"),
             price=Decimal("2000"))
    seeded.commit()

    RecomputeService(seeded).rebuild()
    seeded.commit()

    lot = seeded.scalar(select(TaxLot))
    assert lot.total_cost == Decimal("3001.00")
    assert lot.remaining_cost == Decimal("2000.67")
```

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/pytest backend/tests/domain/test_replay.py -k remaining_cost -v`
Expected: FAIL with `AttributeError: 'LotRecord' object has no attribute 'remaining_cost'`

- [ ] **Step 3: Add `remaining_cost` to the replay**

In `backend/src/ledger/domain/replay.py`, replace the `LotRecord` class with:
```python
@dataclass(frozen=True, slots=True)
class LotRecord:
    """Every lot the replay opened, whether or not any of it still remains.

    `total_cost` is what the whole lot cost to acquire, fees included, and it
    never shrinks. `remaining_cost` is what the unsold part still carries.
    They differ as soon as any of the lot is sold.
    """

    lot_id: str
    account_id: str
    instrument_id: str
    acquired_on: date
    original_quantity: Decimal
    remaining_quantity: Decimal
    total_cost: Decimal
    remaining_cost: Decimal
```

Then, in `replay()`, directly after the existing `remaining_by_lot` dictionary, add:
```python
    # What each lot still carries after FIFO consumption. The working book's
    # remaining lots hold exactly this, because match_fifo subtracts each
    # consumed amount from the lot's total -- so it is exact, where
    # remaining_quantity x cost_per_unit would drift.
    remaining_cost_by_lot: dict[str, Decimal] = {
        lot.lot_id: lot.total_cost for lots in books.values() for lot in lots
    }
```

In the `LotRecord(...)` construction below it, add the new keyword after `total_cost=lot.total_cost,`:
```python
            remaining_cost=remaining_cost_by_lot.get(lot_id, ZERO),
```

- [ ] **Step 4: Add the column**

In `backend/src/ledger/models/tax_lot.py`, replace the `total_cost` line in `TaxLot` with:
```python
    # Acquisition cost: what the whole lot cost to buy, fees included. It does
    # NOT shrink as the lot is sold down -- use remaining_cost for that.
    total_cost: Mapped[object] = mapped_column(Money)
    # What the unsold part still carries. Null only on rows written before this
    # column existed; `ledger recompute` fills it.
    remaining_cost: Mapped[object | None] = mapped_column(Money, nullable=True)
```

`backend/alembic/versions/c2a1d3e4f5b6_tax_lot_remaining_cost.py`:
```python
"""tax lot remaining cost

Revision ID: c2a1d3e4f5b6
Revises: b1f0c2d3e4a5
Create Date: 2026-09-23 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c2a1d3e4f5b6"
down_revision: Union[str, Sequence[str], None] = "b1f0c2d3e4a5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Nullable: existing rows have no correct value until recompute runs, and
    # a null says so honestly where a default of 0 would be a wrong number.
    op.add_column("tax_lots", sa.Column("remaining_cost", sa.Numeric(18, 2), nullable=True))


def downgrade() -> None:
    op.drop_column("tax_lots", "remaining_cost")
```

- [ ] **Step 5: Write it from `recompute`**

In `backend/src/ledger/services/recompute.py`, inside the `TaxLot(...)` construction in `rebuild()`, add after `total_cost=lot.total_cost,`:
```python
                    remaining_cost=lot.remaining_cost,
```

- [ ] **Step 6: Run the tests**

Run: `.venv/bin/pytest backend/tests/domain/test_replay.py backend/tests/services/test_recompute.py -v`
Expected: all PASS, including the 5 new tests

Run: `.venv/bin/pytest backend/tests -q`
Expected: the full suite passes, with no regressions.

- [ ] **Step 7: Migrate and recompute the development database**

```bash
.venv/bin/alembic upgrade head
.venv/bin/ledger recompute
docker compose exec -T db psql -U ledger -d ledger -c \
  "SELECT instrument_id, original_quantity, remaining_quantity, total_cost, remaining_cost FROM tax_lots ORDER BY acquired_on;"
```
Expected: `alembic current` is `c2a1d3e4f5b6`, and every row has a non-null `remaining_cost`. The fully consumed HDFC Bank lot from 2021 shows `remaining_cost` 0.00, while its `total_cost` still shows what it cost.

- [ ] **Step 8: Commit**

```bash
git add backend/src/ledger/domain/replay.py backend/src/ledger/models/tax_lot.py \
        backend/src/ledger/services/recompute.py \
        backend/alembic/versions/c2a1d3e4f5b6_tax_lot_remaining_cost.py backend/tests/
git commit -m "$(cat <<'MSG'
Record each lot's remaining cost beside its acquisition cost

tax_lots.total_cost is what a lot cost to buy and never shrinks, and
nothing said so. A lot of 3 at 1000 plus a 1 fee, one unit sold, stores
3001.00 while its remaining cost is 2000.67. The obvious derivation,
remaining_quantity x cost_per_unit, gives 2000.6666 and is wrong,
because FIFO subtracts the exact consumed amount.

The replay's working book already holds the exact figure; this surfaces
it as LotRecord.remaining_cost and persists it.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
MSG
)"
```

---
### Task 4: The pricing package, and the NSE parsers

**Files:**
- Modify: `pyproject.toml` (move `httpx` to runtime dependencies, add `tzdata`)
- Create: `backend/src/ledger/clock.py`
- Create: `backend/src/ledger/pricing/__init__.py`
- Create: `backend/src/ledger/pricing/base.py`
- Create: `backend/src/ledger/pricing/http.py`
- Create: `backend/src/ledger/pricing/nse.py` (parsers only; Task 5 adds the adapter to this file)
- Create: `backend/tests/pricing/__init__.py` (empty)
- Create: `backend/tests/pricing/samples.py`
- Test: `backend/tests/pricing/test_base.py`, `backend/tests/pricing/test_nse_parsers.py`

**Interfaces:**
- Consumes: `ledger.domain.money.price`.
- Produces:
  - `ledger.clock.INDIA` (a `ZoneInfo`) and `ledger.clock.today_in_india(now: datetime | None = None) -> date`
  - `ledger.pricing.base.Quote(key: str, price_date: date, close: Decimal, source: str)`, a frozen dataclass
  - `ledger.pricing.base.PriceSourceError(RuntimeError)`
  - `ledger.pricing.base.MONTHS`, `parse_dd_mon_yyyy(text) -> date`, `positive_price(text) -> Decimal | None`, `unzip_single_csv(data: bytes) -> str`
  - `ledger.pricing.http.USER_AGENT` and `make_client(transport: httpx.BaseTransport | None = None, timeout_seconds: float = 30.0) -> httpx.Client`
  - `ledger.pricing.nse.parse_udiff(text) -> dict[str, Quote]` and `parse_legacy(text) -> dict[str, Quote]`, both keyed by ISIN, with sources `"nse-udiff"` and `"nse-legacy"`
  - `backend/tests/pricing/samples.py`, which Task 5 imports: `UDIFF_CSV`, `LEGACY_CSV`, the individual row constants, and `zipped(text) -> bytes`

**Background.** Every source hands over text. Keeping each parser a pure function of that text means every real-world quirk is tested on a plain string, and the HTTP shell around it (Task 5) stays thin.

The NSE facts these parsers must respect, all observed in the real files:

- Rows are matched by **ISIN**, the key both formats share.
- They are **not** filtered to series `EQ`. Sovereign Gold Bonds trade under `GB`, and government securities under `GS`; both must still be priced.
- When one ISIN appears under more than one series, **the `EQ` row wins**. In the real 18-Sep-2026 file, ENTERO's `BL` block-deal row (1695.00) comes *before* its `EQ` row (1732.30), so a first-row-wins parser would store a block-deal price as the close.
- The close is the `ClsPric` column (UDiFF) or `CLOSE` (legacy). It is not `LastPric`, `LAST` or `SttlmPric`, which differ from it on real rows.

- [ ] **Step 1: Promote `httpx` and add `tzdata`**

In `pyproject.toml`, add two runtime dependencies to the end of `dependencies`:
```toml
    "httpx>=0.28",
    "tzdata>=2024.1",
```
and remove `"httpx>=0.28"` from the `dev` optional dependencies, so that line reads:
```toml
dev = ["pytest>=8.3", "pytest-cov>=6.0", "hypothesis>=6.122", "ruff>=0.8"]
```
`httpx` becomes a runtime dependency because the adapters use it. `tzdata` makes `ZoneInfo("Asia/Kolkata")` work on a machine with no system timezone database, such as a slim container.

Run: `.venv/bin/pip install -e '.[dev]'`
Expected: completes, and `.venv/bin/python -c "import httpx, tzdata"` prints nothing.

- [ ] **Step 2: Write the samples module**

`backend/tests/pricing/samples.py`:
```python
"""Real rows from NSE bhavcopies, captured 2026-09-23.

UDiFF rows are from the 18-Sep-2026 file, and legacy rows from the
12-Mar-2021 file. Rows keep their real relative order; in particular each
BL block-deal row comes BEFORE the EQ row for the same ISIN, as in the file.
"""

import io
import zipfile

UDIFF_HEADER = "TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,XpryDt,FininstrmActlXpryDt,StrkPric,OptnTp,FinInstrmNm,OpnPric,HghPric,LwPric,ClsPric,LastPric,PrvsClsgPric,UndrlygPric,SttlmPric,OpnIntrst,ChngInOpnIntrst,TtlTradgVol,TtlTrfVal,TtlNbOfTxsExctd,SsnId,NewBrdLotQty,Rmks,Rsvd1,Rsvd2,Rsvd3,Rsvd4"
UDIFF_HDFCBANK = "2026-09-18,2026-09-18,CM,NSE,STK,1333,INE040A01034,HDFCBANK,EQ,,,,,HDFC BANK LTD,715.25,733.80,715.25,731.00,731.00,713.00,,730.99,,,39400710,28683851493.85,281343,F1,1,,,,,"
UDIFF_INFY = "2026-09-18,2026-09-18,CM,NSE,STK,1594,INE009A01021,INFY,EQ,,,,,INFOSYS LIMITED,1061.90,1061.90,1038.00,1051.40,1051.40,1058.60,,1051.40,,,22124953,23185450968.90,133181,F1,1,,,,,"
UDIFF_SGB = "2026-09-18,2026-09-18,CM,NSE,STK,19078,IN0020200104,SGBJUN28,GB,,,,,2.5%GOLDBONDS2028SR-III,14935.00,15200.00,14851.00,15168.14,15151.00,14930.00,,15168.14,,,544,8197835.11,95,F1,1,,,,,"
UDIFF_ENTERO_BL = "2026-09-18,2026-09-18,CM,NSE,STK,22720,INE010601016,ENTERO,BL,,,,,ENTERO HEALTHCARE SOLU L,1695.00,1695.00,1695.00,1695.00,1695.00,1258.00,,1695.00,,,1390000,2356050000.00,2,F1,999999999,,,,,"
UDIFF_ENTERO_EQ = "2026-09-18,2026-09-18,CM,NSE,STK,22717,INE010601016,ENTERO,EQ,,,,,ENTERO HEALTHCARE SOLU L,1669.90,1737.80,1669.90,1732.30,1729.80,1666.60,,1732.31,,,244661,418123025.40,22667,F1,1,,,,,"
UDIFF_TMCV_BL = "2026-09-18,2026-09-18,CM,NSE,STK,759783,INE1TAE01010,TMCV,BL,,,,,TATA MOTORS LIMITED,438.00,438.00,438.00,438.00,438.00,450.00,,438.00,,,706512,309452256.00,1,F1,999999999,,,,,"
UDIFF_TMCV_EQ = "2026-09-18,2026-09-18,CM,NSE,STK,759782,INE1TAE01010,TMCV,EQ,,,,,TATA MOTORS LIMITED,436.00,445.00,430.20,442.90,440.35,436.10,,442.87,,,13129939,5764126296.65,116435,F1,1,,,,,"

UDIFF_CSV = "\n".join([
    UDIFF_HEADER, UDIFF_HDFCBANK, UDIFF_INFY, UDIFF_SGB,
    UDIFF_ENTERO_BL, UDIFF_ENTERO_EQ, UDIFF_TMCV_BL, UDIFF_TMCV_EQ,
]) + "\n"

# The legacy header really does end in a comma, giving an unnamed last column.
LEGACY_HEADER = "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,TOTALTRADES,ISIN,"
LEGACY_HDFCBANK = "HDFCBANK,EQ,1600,1600,1535.05,1551.95,1548,1555.75,7815602,12270253748.85,12-MAR-2021,236912,INE040A01034,"
LEGACY_INFY = "INFY,EQ,1373,1391.7,1370.05,1374.85,1375.3,1368.15,9462061,13068374479.1,12-MAR-2021,199285,INE009A01021,"
LEGACY_GSEC = "448GS2023,GS,101.9,101.9,101.9,101.9,101.9,101.9,1,101.9,12-MAR-2021,1,IN0020200211,"

LEGACY_CSV = "\n".join([LEGACY_HEADER, LEGACY_HDFCBANK, LEGACY_INFY, LEGACY_GSEC]) + "\n"


def zipped(text: str, name: str = "bhavcopy.csv") -> bytes:
    """Wrap text the way NSE serves it: one CSV inside a zip."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr(name, text)
    return buffer.getvalue()
```

- [ ] **Step 3: Write the failing tests**

`backend/tests/pricing/test_base.py`:
```python
import io
import zipfile
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx
import pytest

from ledger.clock import INDIA, today_in_india
from ledger.pricing.base import (
    PriceSourceError,
    parse_dd_mon_yyyy,
    positive_price,
    unzip_single_csv,
)
from ledger.pricing.http import make_client

from .samples import UDIFF_CSV, zipped


@pytest.mark.parametrize("text, expected", [
    ("10.", Decimal("10.0000")),        # AMFI prints some NAVs with a trailing dot
    ("731.00", Decimal("731.0000")),
    (" 24.9334 ", Decimal("24.9334")),
])
def test_positive_price_parses_a_real_close(text, expected):
    assert positive_price(text) == expected


@pytest.mark.parametrize("text", ["", "-", "N.A.", "0", "-5", "nan", "Infinity"])
def test_positive_price_treats_placeholders_and_non_positive_values_as_no_price(text):
    assert positive_price(text) is None


@pytest.mark.parametrize("text, expected", [
    ("12-MAR-2021", date(2021, 3, 12)),   # NSE legacy
    ("22-Sep-2026", date(2026, 9, 22)),   # AMFI
    ("01-Aug-2016", date(2016, 8, 1)),
])
def test_dd_mon_yyyy_dates_parse_whatever_the_case_of_the_month(text, expected):
    assert parse_dd_mon_yyyy(text) == expected


def test_unzip_returns_the_single_csv_and_strips_a_byte_order_mark():
    assert unzip_single_csv(zipped(UDIFF_CSV)) == UDIFF_CSV
    assert unzip_single_csv(zipped("﻿" + UDIFF_CSV)) == UDIFF_CSV


def test_unzip_rejects_the_html_page_nse_sometimes_serves_instead():
    with pytest.raises(PriceSourceError, match="not a zip"):
        unzip_single_csv(b"<html><body>Resource not found</body></html>")


def test_unzip_rejects_a_zip_holding_more_than_one_file():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("a.csv", "x")
        zf.writestr("b.csv", "y")
    with pytest.raises(PriceSourceError, match="expected one file"):
        unzip_single_csv(buffer.getvalue())


def test_the_client_sends_a_browser_user_agent_and_follows_redirects():
    seen = []

    def handler(request):
        seen.append((request.url.host, request.headers["user-agent"]))
        if request.url.host == "www.example.org":
            return httpx.Response(302, headers={"location": "https://portal.example.org/f.txt"})
        return httpx.Response(200, text="done")

    with make_client(transport=httpx.MockTransport(handler)) as client:
        response = client.get("https://www.example.org/f.txt")

    assert response.text == "done"
    assert [host for host, _ in seen] == ["www.example.org", "portal.example.org"]
    assert all(ua.startswith("Mozilla/5.0") for _, ua in seen)


def test_today_is_taken_in_india_not_utc():
    """20:00 UTC on the 17th is already 01:30 on the 18th in India.

    The date decides whether a 404 means "holiday" or "not published yet",
    so taking it in UTC would misfile an evening's fetch.
    """
    evening_utc = datetime(2026, 9, 17, 20, 0, tzinfo=ZoneInfo("UTC"))
    assert today_in_india(evening_utc) == date(2026, 9, 18)
    assert INDIA.key == "Asia/Kolkata"
```

`backend/tests/pricing/test_nse_parsers.py`:
```python
from datetime import date
from decimal import Decimal

import pytest

from ledger.pricing.base import PriceSourceError
from ledger.pricing.nse import parse_legacy, parse_udiff

from .samples import (
    LEGACY_CSV,
    UDIFF_CSV,
    UDIFF_ENTERO_BL,
    UDIFF_ENTERO_EQ,
    UDIFF_HEADER,
    UDIFF_INFY,
)


def test_udiff_prices_a_stock_by_isin_at_its_as_traded_close():
    quote = parse_udiff(UDIFF_CSV)["INE040A01034"]

    assert quote.key == "INE040A01034"
    assert quote.close == Decimal("731.0000")
    assert quote.price_date == date(2026, 9, 18)
    assert quote.source == "nse-udiff"


def test_udiff_keeps_a_sovereign_gold_bond_traded_under_series_gb():
    """Filtering to EQ would drop it. ClsPric 15168.14, LastPric 15151.00."""
    assert parse_udiff(UDIFF_CSV)["IN0020200104"].close == Decimal("15168.1400")


@pytest.mark.parametrize("isin, eq_close", [
    ("INE010601016", Decimal("1732.3000")),   # ENTERO: BL 1695.00, EQ close 1732.30
    ("INE1TAE01010", Decimal("442.9000")),    # TMCV:   BL 438.00,  EQ close 442.90
])
def test_udiff_takes_the_eq_row_when_an_isin_also_trades_as_a_block_deal(isin, eq_close):
    """In the real file the BL row comes FIRST, so first-row-wins fails this.

    The EQ closes also differ from LastPric (1729.80, 440.35) and SttlmPric
    (1732.31, 442.87), so reading the wrong column fails it too.
    """
    assert parse_udiff(UDIFF_CSV)[isin].close == eq_close


def test_udiff_takes_the_eq_row_whichever_order_the_series_appear_in():
    reordered = "\n".join([UDIFF_HEADER, UDIFF_ENTERO_EQ, UDIFF_ENTERO_BL]) + "\n"
    assert parse_udiff(reordered)["INE010601016"].close == Decimal("1732.3000")


def test_udiff_skips_a_row_with_no_close():
    no_close = UDIFF_INFY.replace(",1038.00,1051.40,", ",1038.00,,")
    assert no_close != UDIFF_INFY
    text = "\n".join([UDIFF_HEADER, no_close]) + "\n"

    assert parse_udiff(text) == {}


def test_udiff_refuses_a_legacy_file_rather_than_returning_nothing():
    with pytest.raises(PriceSourceError, match="missing columns"):
        parse_udiff(LEGACY_CSV)


def test_legacy_prices_by_isin_on_the_files_own_date():
    """CLOSE is 1551.95; LAST is 1548. The close is the one to keep."""
    quote = parse_legacy(LEGACY_CSV)["INE040A01034"]

    assert quote.close == Decimal("1551.9500")
    assert quote.price_date == date(2021, 3, 12)
    assert quote.source == "nse-legacy"


def test_legacy_keeps_a_non_eq_series():
    assert parse_legacy(LEGACY_CSV)["IN0020200211"].close == Decimal("101.9000")


def test_legacy_refuses_a_udiff_file_rather_than_returning_nothing():
    with pytest.raises(PriceSourceError, match="missing columns"):
        parse_legacy(UDIFF_CSV)
```

- [ ] **Step 4: Run them to verify they fail**

Run: `.venv/bin/pytest backend/tests/pricing -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'ledger.clock'`

- [ ] **Step 5: Implement the clock**

`backend/src/ledger/clock.py`:
```python
"""The one place the application reads the clock.

The domain never calls this: a date such as "today" is passed in. Only the
CLI and the API call it, so every date the system acts on is traceable to a
caller.
"""

from datetime import date, datetime
from zoneinfo import ZoneInfo

INDIA = ZoneInfo("Asia/Kolkata")


def today_in_india(now: datetime | None = None) -> date:
    """Today's date in India. `now` is for tests; it must be timezone-aware."""
    return (now or datetime.now(INDIA)).astimezone(INDIA).date()
```

- [ ] **Step 6: Implement the pricing base and HTTP client**

`backend/src/ledger/pricing/__init__.py`:
```python
"""Price-source adapters.

They live outside `domain/` because they perform I/O. Each is split into a
pure parser, text in and quotes out, and a thin HTTP shell around it.
"""
```

`backend/src/ledger/pricing/base.py`:
```python
"""Shapes and helpers shared by every price-source adapter."""

import io
import zipfile
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from ledger.domain.money import price

# A fixed table, not strftime("%b"): %b follows the process locale, while NSE's
# URLs and the dates in NSE's and AMFI's files always use these abbreviations.
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN",
          "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")


class PriceSourceError(RuntimeError):
    """A source could not be reached, or sent something that cannot be parsed."""


@dataclass(frozen=True, slots=True)
class Quote:
    """One close or NAV, keyed the way its source keys it.

    `key` is an ISIN for NSE, an AMFI scheme code for AMFI and mfapi, and a
    Yahoo symbol for an index. The service maps the key to an instrument.
    """

    key: str
    price_date: date
    close: Decimal
    source: str


def parse_dd_mon_yyyy(text: str) -> date:
    """`12-MAR-2021` (NSE legacy) or `22-Sep-2026` (AMFI). Raises ValueError."""
    day, mon, year = text.strip().split("-")
    return date(int(year), MONTHS.index(mon.upper()) + 1, int(day))


def positive_price(text: str) -> Decimal | None:
    """A close or NAV, or None when the cell holds no usable price.

    Sources print placeholders such as `-` or `N.A.` for a missing value.
    Those, blanks, zero, negatives and non-finite values all mean "no price".
    """
    try:
        value = Decimal(text.strip())
    except InvalidOperation:
        return None
    if not value.is_finite() or value <= 0:
        return None
    return price(value)


def unzip_single_csv(data: bytes) -> str:
    """The text of the one file inside a bhavcopy zip.

    Raises PriceSourceError for anything else, in particular for the HTML
    page NSE sometimes serves with a 200 in place of the zip.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = zf.namelist()
            if len(names) != 1:
                raise PriceSourceError(f"expected one file in the zip, found {names}")
            return zf.read(names[0]).decode("utf-8-sig")
    except zipfile.BadZipFile as exc:
        raise PriceSourceError(f"not a zip file: {data[:60]!r}") from exc
```

`backend/src/ledger/pricing/http.py`:
```python
"""The one place an HTTP client for price sources is configured."""

import httpx

# NSE's archive and Yahoo both refuse requests that lack a browser User-Agent.
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)


def make_client(
    transport: httpx.BaseTransport | None = None, timeout_seconds: float = 30.0
) -> httpx.Client:
    """A client for every price source.

    `follow_redirects` is required: AMFI's NAV file answers with a 302.
    `transport` is for tests. Pass an httpx.MockTransport and no request
    leaves the process.
    """
    return httpx.Client(
        headers={"User-Agent": USER_AGENT},
        timeout=timeout_seconds,
        follow_redirects=True,
        transport=transport,
    )
```

- [ ] **Step 7: Implement the NSE parsers**

`backend/src/ledger/pricing/nse.py`:
```python
"""NSE bhavcopy: one zip per trading day, covering the whole market.

Two formats, because NSE changed format in mid-2024. Both carry the ISIN,
which is the key every quote from this module is returned under.
"""

import csv
import io
from datetime import date

from ledger.pricing.base import PriceSourceError, Quote, parse_dd_mon_yyyy, positive_price

UDIFF_SOURCE = "nse-udiff"
LEGACY_SOURCE = "nse-legacy"

_UDIFF_COLUMNS = frozenset({"TradDt", "ISIN", "SctySrs", "ClsPric"})
_LEGACY_COLUMNS = frozenset({"SERIES", "CLOSE", "TIMESTAMP", "ISIN"})


def _cell(row: dict, name: str) -> str:
    # csv.DictReader fills a short row's missing cells with None.
    return (row.get(name) or "").strip()


def _reader(text: str, required: frozenset[str]) -> csv.DictReader:
    """Refuse a file of the other format outright.

    Without this, a UDiFF file handed to the legacy parser would yield zero
    quotes and read as a quiet, empty trading day.
    """
    reader = csv.DictReader(io.StringIO(text))
    missing = required - set(reader.fieldnames or ())
    if missing:
        raise PriceSourceError(f"bhavcopy is missing columns {sorted(missing)}")
    return reader


def _keep(found: dict[str, tuple[str, Quote]], series: str, quote: Quote) -> None:
    """One quote per ISIN, and the EQ one when there is a choice.

    On 18-Sep-2026 ENTERO appeared as a BL block deal at 1695.00 BEFORE its
    EQ row closing at 1732.30, so first-row-wins would store a block-deal
    price. Non-EQ ISINs are kept: an SGB trades under GB and needs a price.
    """
    current = found.get(quote.key)
    if current is None or (series == "EQ" and current[0] != "EQ"):
        found[quote.key] = (series, quote)


def parse_udiff(text: str) -> dict[str, Quote]:
    found: dict[str, tuple[str, Quote]] = {}
    for row in _reader(text, _UDIFF_COLUMNS):
        isin, close = _cell(row, "ISIN"), positive_price(_cell(row, "ClsPric"))
        if not isin or close is None:
            continue
        trade_date = date.fromisoformat(_cell(row, "TradDt"))
        _keep(found, _cell(row, "SctySrs"), Quote(isin, trade_date, close, UDIFF_SOURCE))
    return {isin: quote for isin, (_, quote) in found.items()}


def parse_legacy(text: str) -> dict[str, Quote]:
    found: dict[str, tuple[str, Quote]] = {}
    for row in _reader(text, _LEGACY_COLUMNS):
        isin, close = _cell(row, "ISIN"), positive_price(_cell(row, "CLOSE"))
        if not isin or close is None:
            continue
        trade_date = parse_dd_mon_yyyy(_cell(row, "TIMESTAMP"))
        _keep(found, _cell(row, "SERIES"), Quote(isin, trade_date, close, LEGACY_SOURCE))
    return {isin: quote for isin, (_, quote) in found.items()}
```

- [ ] **Step 8: Run the tests**

Run: `.venv/bin/pytest backend/tests/pricing -v`
Expected: all 28 tests PASS (18 in `test_base.py`, counting each parametrized case, and 10 in `test_nse_parsers.py`)

Run: `.venv/bin/pytest backend/tests -q`
Expected: the full suite passes.

- [ ] **Step 9: Commit**

```bash
git add pyproject.toml backend/src/ledger/clock.py backend/src/ledger/pricing/ backend/tests/pricing/
git commit -m "$(cat <<'MSG'
Add the pricing package and the NSE bhavcopy parsers

Parsers are pure functions of the file text, so every quirk of the real
files is tested on a plain string: rows are matched by ISIN rather than
filtered to EQ, so SGBs under GB are still priced; when an ISIN trades
under several series the EQ row wins, because in the real file ENTERO's
BL block-deal row comes first; and a file of the wrong format is refused
rather than read as an empty trading day.

httpx moves to a runtime dependency, and tzdata joins it so Asia/Kolkata
resolves anywhere. clock.py is the only place the application reads the
clock.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
MSG
)"
```

---

### Task 5: The NSE adapter

**Files:**
- Modify: `backend/src/ledger/pricing/nse.py` (append the URL builders, `DayResult` and `NseBhavcopyAdapter`)
- Test: `backend/tests/pricing/test_nse_adapter.py`

**Interfaces:**
- Consumes: `parse_udiff`, `parse_legacy`, `unzip_single_csv`, `PriceSourceError`, `MONTHS` and `Quote` (Task 4); `FetchOutcome` (Task 2); `backend/tests/pricing/samples.py` (Task 4).
- Produces:
  - `ledger.pricing.nse.udiff_url(day: date) -> str` and `legacy_url(day: date) -> str`
  - `ledger.pricing.nse.DayResult`, a `NamedTuple` of `(outcome: FetchOutcome | None, quotes: dict[str, Quote], detail: str | None = None)`
  - `NseBhavcopyAdapter(client: httpx.Client, *, today: date, sleep: Callable[[float], None] = time.sleep, attempts: int = 3, backoff_seconds: float = 2.0)`, with `.source == "nse"`, `.supports(instrument) -> bool` and `.fetch_day(day: date) -> DayResult`

**What each response means.** This table is the heart of the task, because getting it wrong corrupts the fetch log silently:

| Response | Outcome | Why |
|---|---|---|
| UDiFF 200, a valid zip | `OK` | |
| UDiFF 404, then legacy 200 | `OK` | a date from before mid-2024 |
| both 404, date before `today` | `NO_TRADING` | a weekend or exchange holiday |
| both 404, date `today` or later | `None`, **not recorded** | NSE publishes after the evening close. Recording `no_trading` would make backfill skip a real trading day for good. |
| 5xx, 429 or a network error | retried with backoff, then `FAILED` | an outage is not a holiday. A 5xx never falls back to legacy, since the date may be a perfectly good UDiFF day. |
| 200 whose body is not a zip | `FAILED` | NSE sometimes serves an HTML page with a 200 |
| a file dated a different day | `FAILED` | the store must never file one day's closes under another |

`today` is passed in, never read from a clock, so every row of that table is testable.

- [ ] **Step 1: Write the failing tests**

`backend/tests/pricing/test_nse_adapter.py`:
```python
from datetime import date

import httpx
import pytest

from ledger.domain.enums import FetchOutcome
from ledger.models import Instrument
from ledger.pricing.http import make_client
from ledger.pricing.nse import NseBhavcopyAdapter, legacy_url, udiff_url

from .samples import LEGACY_CSV, UDIFF_CSV, zipped

TODAY = date(2026, 9, 23)
FRIDAY = date(2026, 9, 18)       # the day UDIFF_CSV is from
SUNDAY = date(2026, 9, 20)
LEGACY_DAY = date(2021, 3, 12)   # the day LEGACY_CSV is from


def not_found():
    return httpx.Response(404, text="<html><body>Not Found</body></html>")


def adapter(answers, today=TODAY):
    """An adapter whose HTTP is answered from a table, never the network.

    `answers` maps a URL to a response, an exception, or a list of those
    served in turn. Any URL not listed gets a 404, as NSE gives for a date
    with no file.
    """
    requested, sleeps = [], []

    def handler(request):
        url = str(request.url)
        requested.append(url)
        answer = answers.get(url) or not_found()
        if isinstance(answer, list):
            answer = answer.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    nse = NseBhavcopyAdapter(
        make_client(transport=httpx.MockTransport(handler)),
        today=today,
        sleep=sleeps.append,
    )
    return nse, requested, sleeps


def ok(text):
    return httpx.Response(200, content=zipped(text))


def test_a_trading_day_is_read_from_the_udiff_file():
    nse, requested, _ = adapter({udiff_url(FRIDAY): ok(UDIFF_CSV)})

    result = nse.fetch_day(FRIDAY)

    assert result.outcome is FetchOutcome.OK
    assert str(result.quotes["INE040A01034"].close) == "731.0000"
    assert requested == [udiff_url(FRIDAY)]   # legacy never asked


def test_a_day_from_before_udiff_falls_back_to_the_legacy_file():
    nse, requested, _ = adapter({legacy_url(LEGACY_DAY): ok(LEGACY_CSV)})

    result = nse.fetch_day(LEGACY_DAY)

    assert result.outcome is FetchOutcome.OK
    assert result.quotes["INE040A01034"].source == "nse-legacy"
    assert requested == [udiff_url(LEGACY_DAY), legacy_url(LEGACY_DAY)]


def test_a_404_for_a_past_date_is_no_trading():
    nse, _, _ = adapter({})

    result = nse.fetch_day(SUNDAY)

    assert result.outcome is FetchOutcome.NO_TRADING
    assert result.quotes == {}


def test_a_404_for_today_is_not_an_outcome_at_all():
    """Today's file 404s until the evening. It must not read as a holiday."""
    nse, _, _ = adapter({})

    assert nse.fetch_day(TODAY).outcome is None


def test_a_404_for_a_future_date_is_not_no_trading_either():
    nse, _, _ = adapter({})

    assert nse.fetch_day(date(2026, 9, 24)).outcome is None


def test_a_5xx_is_retried_with_backoff_then_failed_and_never_falls_back():
    nse, requested, sleeps = adapter(
        {udiff_url(FRIDAY): [httpx.Response(503) for _ in range(3)]}
    )

    result = nse.fetch_day(FRIDAY)

    assert result.outcome is FetchOutcome.FAILED
    assert "503" in result.detail
    assert requested == [udiff_url(FRIDAY)] * 3
    assert sleeps == [2.0, 4.0]


def test_a_5xx_that_recovers_on_retry_is_ok():
    nse, _, sleeps = adapter({udiff_url(FRIDAY): [httpx.Response(503), ok(UDIFF_CSV)]})

    assert nse.fetch_day(FRIDAY).outcome is FetchOutcome.OK
    assert sleeps == [2.0]


def test_a_connection_error_is_failed_never_no_trading():
    nse, requested, _ = adapter(
        {udiff_url(FRIDAY): [httpx.ConnectError("connection refused") for _ in range(3)]}
    )

    result = nse.fetch_day(FRIDAY)

    assert result.outcome is FetchOutcome.FAILED
    assert "ConnectError" in result.detail
    assert len(requested) == 3


def test_an_html_page_served_with_a_200_is_failed():
    nse, _, _ = adapter({udiff_url(FRIDAY): httpx.Response(200, text="<html>busy</html>")})

    result = nse.fetch_day(FRIDAY)

    assert result.outcome is FetchOutcome.FAILED
    assert "not a zip" in result.detail


def test_a_file_carrying_another_days_closes_is_failed():
    thursday = date(2026, 9, 17)
    nse, _, _ = adapter({udiff_url(thursday): ok(UDIFF_CSV)})   # the file is dated the 18th

    result = nse.fetch_day(thursday)

    assert result.outcome is FetchOutcome.FAILED
    assert result.quotes == {}


def test_a_legacy_5xx_after_a_udiff_404_is_failed():
    nse, _, _ = adapter({legacy_url(LEGACY_DAY): [httpx.Response(502) for _ in range(3)]})

    assert nse.fetch_day(LEGACY_DAY).outcome is FetchOutcome.FAILED


def test_the_udiff_url():
    assert udiff_url(FRIDAY) == (
        "https://nsearchives.nseindia.com/content/cm/"
        "BhavCopy_NSE_CM_0_0_0_20260918_F_0000.csv.zip"
    )


def test_the_legacy_url():
    assert legacy_url(LEGACY_DAY) == (
        "https://nsearchives.nseindia.com/content/historical/EQUITIES/"
        "2021/MAR/cm12MAR2021bhav.csv.zip"
    )


def test_the_legacy_url_pads_a_single_digit_day():
    assert legacy_url(date(2023, 6, 5)).endswith("/2023/JUN/cm05JUN2023bhav.csv.zip")


@pytest.mark.parametrize("exchange, isin, supported", [
    ("NSE", "INE040A01034", True),
    ("NSE", None, False),
    (None, "INE040A01034", False),
    ("INDEX", None, False),
])
def test_nse_prices_only_an_nse_listed_instrument_with_an_isin(exchange, isin, supported):
    instrument = Instrument(id="X", exchange=exchange, isin=isin, name="X",
                            asset_class="EQUITY", valuation_method="MARKET_PRICE")
    assert NseBhavcopyAdapter(None, today=TODAY).supports(instrument) is supported
```

`answers.get(url) or not_found()` builds a fresh 404 on every call, because an `httpx.Response` should not be served twice. A listed response is used once: lists are consumed with `pop(0)`.

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/pytest backend/tests/pricing/test_nse_adapter.py -v`
Expected: FAIL with `ImportError: cannot import name 'NseBhavcopyAdapter'`

- [ ] **Step 3: Implement the adapter**

In `backend/src/ledger/pricing/nse.py`, replace the import block at the top with:
```python
import csv
import io
import time
from collections.abc import Callable
from datetime import date
from typing import NamedTuple

import httpx

from ledger.domain.enums import FetchOutcome
from ledger.pricing.base import (
    MONTHS,
    PriceSourceError,
    Quote,
    parse_dd_mon_yyyy,
    positive_price,
    unzip_single_csv,
)
```

Then append to the end of the file:
```python


_ARCHIVE = "https://nsearchives.nseindia.com/content"
# 429 is rate limiting, which backoff is exactly the answer to.
_RETRYABLE = frozenset({429, 500, 502, 503, 504})


def udiff_url(day: date) -> str:
    return f"{_ARCHIVE}/cm/BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"


def legacy_url(day: date) -> str:
    mon = MONTHS[day.month - 1]
    return f"{_ARCHIVE}/historical/EQUITIES/{day.year}/{mon}/cm{day.day:02d}{mon}{day.year}bhav.csv.zip"


class DayResult(NamedTuple):
    """What one date's fetch established.

    `outcome` None means "not published yet": today's file, before NSE's
    evening upload. It must not be recorded, or backfill would treat a real
    trading day as settled and skip it for good.
    """

    outcome: FetchOutcome | None
    quotes: dict[str, Quote]
    detail: str | None = None


class NseBhavcopyAdapter:
    source = "nse"

    def __init__(
        self,
        client: httpx.Client,
        *,
        today: date,
        sleep: Callable[[float], None] = time.sleep,
        attempts: int = 3,
        backoff_seconds: float = 2.0,
    ) -> None:
        self.client = client
        self.today = today
        self.sleep = sleep
        self.attempts = attempts
        self.backoff_seconds = backoff_seconds

    def supports(self, instrument) -> bool:
        return instrument.exchange == "NSE" and bool(instrument.isin)

    def fetch_day(self, day: date) -> DayResult:
        try:
            response = self._get(udiff_url(day))
            parser = parse_udiff
            if response.status_code == 404:
                response = self._get(legacy_url(day))
                parser = parse_legacy
                if response.status_code == 404:
                    return self._no_file(day)
            if response.status_code != 200:
                return DayResult(
                    FetchOutcome.FAILED, {}, f"HTTP {response.status_code} from {response.url}"
                )
            quotes = parser(unzip_single_csv(response.content))
        except (httpx.HTTPError, PriceSourceError, ValueError) as exc:
            return DayResult(FetchOutcome.FAILED, {}, f"{type(exc).__name__}: {exc}")

        foreign = sorted({q.price_date for q in quotes.values()} - {day})
        if foreign:
            return DayResult(
                FetchOutcome.FAILED, {}, f"the file for {day} carries closes dated {foreign}"
            )
        return DayResult(FetchOutcome.OK, quotes)

    def _no_file(self, day: date) -> DayResult:
        if day < self.today:
            return DayResult(FetchOutcome.NO_TRADING, {})
        return DayResult(None, {}, "not published yet")

    def _get(self, url: str) -> httpx.Response:
        """GET with retries on transient failure, returning the last response.

        A 404 is an answer, not a failure, so it is returned at once. A
        network error that survives every attempt is raised.
        """
        for attempt in range(1, self.attempts + 1):
            try:
                response = self.client.get(url)
            except httpx.TransportError:
                if attempt == self.attempts:
                    raise
            else:
                if response.status_code not in _RETRYABLE or attempt == self.attempts:
                    return response
            self.sleep(self.backoff_seconds * 2 ** (attempt - 1))
        raise AssertionError("unreachable")
```

- [ ] **Step 4: Run the tests**

Run: `.venv/bin/pytest backend/tests/pricing -v`
Expected: all PASS, including the 18 new tests in `test_nse_adapter.py`

- [ ] **Step 5: Commit**

```bash
git add backend/src/ledger/pricing/nse.py backend/tests/pricing/test_nse_adapter.py
git commit -m "$(cat <<'MSG'
Add the NSE bhavcopy adapter

UDiFF first, falling back to the legacy file on a 404. Only a 404 for a
date before today is no_trading. A 404 for today means NSE has not
uploaded yet and returns no outcome, so it is never recorded and a later
run retries it. A 5xx, a 429 or a network error is retried with backoff
and then failed, and never falls back to legacy. An HTML page served
with a 200, or a file dated another day, is failed.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
MSG
)"
```

---

### Task 6: Mutual fund NAVs — AMFI for the latest, mfapi for history

**Files:**
- Create: `backend/src/ledger/pricing/amfi.py`
- Create: `backend/src/ledger/pricing/mfapi.py`
- Test: `backend/tests/pricing/test_funds.py`

**Interfaces:**
- Consumes: `Quote`, `PriceSourceError`, `parse_dd_mon_yyyy`, `positive_price` (Task 4); `make_client` (Task 4, in tests).
- Produces:
  - `ledger.pricing.amfi.parse_navall(text: str) -> dict[str, Quote]`, keyed by scheme code, source `"amfi"`
  - `AmfiNavAdapter(client)`, with `.source == "amfi"`, `.supports(instrument) -> bool` and `.fetch_latest() -> dict[str, Quote]`, which raises `PriceSourceError`
  - `ledger.pricing.mfapi.parse_mfapi(text: str) -> list[Quote]`, oldest first, source `"mfapi"`
  - `MfapiHistoryAdapter(client)`, with `.source == "mfapi"`, `.supports(instrument) -> bool` and `.fetch_history(scheme_code: str) -> list[Quote]`, which raises `PriceSourceError`

**Why two sources.** AMFI publishes every scheme's latest NAV in one file, but no history. mfapi serves a scheme's whole history in one request, but lagged AMFI by several days when checked. So AMFI supplies the latest NAV, and mfapi supplies history.

**AMFI's file is untidy**, and every one of these was observed in the real file: CRLF line endings; category headings and blank lines between the data rows; UTF-8 punctuation (a curly apostrophe in `Children’s Fund`); NAVs printed with a trailing dot, such as `10.`; and NAVs dated years ago, because wound-up schemes stay in the file with their last NAV. A data row is a line of exactly 8 `;`-separated fields, with a numeric scheme code and a positive NAV. Each NAV is stored under its own date, never today's.

**The two sources write dates differently.** AMFI writes `22-Sep-2026`; mfapi writes `18-09-2026`.

- [ ] **Step 1: Write the failing tests**

`backend/tests/pricing/test_funds.py`:
```python
from datetime import date
from decimal import Decimal

import httpx
import pytest

from ledger.models import Instrument
from ledger.pricing.amfi import AmfiNavAdapter, parse_navall
from ledger.pricing.base import PriceSourceError
from ledger.pricing.http import make_client
from ledger.pricing.mfapi import MfapiHistoryAdapter, parse_mfapi

# Real extracts from NAVAll.txt, 2026-09-23. The blank lines really are a
# single space, and the file really uses CRLF. ’ is the curly apostrophe
# the real heading carries.
NAVALL_HEADER = "Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Plan;Option;Net Asset Value;Date"
FLEXI_DIRECT = "118955;INF179K01UT0;-;HDFC Flexi Cap Fund;Direct Plan;Growth Option;2243.014;22-Sep-2026"
FLEXI_REGULAR = "101762;INF179K01608;-;HDFC Flexi Cap Fund;Regular Plan;Growth Option;2036.066;22-Sep-2026"
TRAILING_DOT = "150939;INF209KB11P2;-;Aditya Birla Sun Life Crisil IBX 60:40 SDL+ AAA PSU APR 2026 Index Fund;;;10.;30-Apr-2026"
WOUND_UP = "138336;INF223J01WZ1;-;PGIM India Corporate Bond Fund;;;24.9334;01-Aug-2016"
NAVALL = "\r\n".join([
    NAVALL_HEADER,
    " ",
    "Open Ended Schemes(Children’s Fund - Childrens' Fund)",
    " ",
    FLEXI_DIRECT, FLEXI_REGULAR, TRAILING_DOT, WOUND_UP,
]) + "\r\n"

# Real response from api.mfapi.in/mf/118955, 2026-09-23, trimmed to three points.
MFAPI_118955 = (
    '{"meta": {"fund_house": "HDFC Mutual Fund", "scheme_type": "Open Ended Schemes", '
    '"scheme_category": "Equity Scheme - Flexi Cap Fund", "scheme_code": 118955, '
    '"scheme_name": "HDFC Flexi Cap Fund - Direct Plan - Growth Option", '
    '"isin_growth": "INF179K01UT0", "isin_div_reinvestment": null}, '
    '"data": [{"date": "18-09-2026", "nav": "2242.75700"}, '
    '{"date": "17-09-2026", "nav": "2226.71000"}, '
    '{"date": "16-09-2026", "nav": "2216.85300"}], "status": "SUCCESS"}'
)


def client_for(handler):
    return make_client(transport=httpx.MockTransport(handler))


def test_navall_prices_a_scheme_by_its_code_on_the_navs_own_date():
    quote = parse_navall(NAVALL)["118955"]

    assert quote.close == Decimal("2243.0140")
    assert quote.price_date == date(2026, 9, 22)
    assert quote.source == "amfi"


def test_navall_reads_a_nav_printed_with_a_trailing_dot():
    assert parse_navall(NAVALL)["150939"].close == Decimal("10.0000")


def test_navall_keeps_an_old_nav_under_its_own_date_not_today():
    assert parse_navall(NAVALL)["138336"].price_date == date(2016, 8, 1)


def test_navall_keeps_only_the_data_rows():
    assert set(parse_navall(NAVALL)) == {"118955", "101762", "150939", "138336"}


def test_navall_skips_a_row_with_the_wrong_field_count_or_no_nav():
    seven_fields = FLEXI_DIRECT.replace(";Growth Option;", ";")
    no_nav = FLEXI_REGULAR.replace(";2036.066;", ";N.A.;")
    assert seven_fields.count(";") == 6

    assert parse_navall("\r\n".join([NAVALL_HEADER, seven_fields, no_nav])) == {}


def test_amfi_follows_the_redirect_to_the_portal():
    """www.amfiindia.com answers with a 302 to portal.amfiindia.com."""
    def handler(request):
        if request.url.host == "www.amfiindia.com":
            return httpx.Response(
                302, headers={"location": "https://portal.amfiindia.com/spages/NAVAll.txt"}
            )
        return httpx.Response(200, content=NAVALL.encode("utf-8"))

    quotes = AmfiNavAdapter(client_for(handler)).fetch_latest()

    assert quotes["118955"].close == Decimal("2243.0140")


def test_amfi_an_http_error_raises():
    adapter = AmfiNavAdapter(client_for(lambda request: httpx.Response(500)))
    with pytest.raises(PriceSourceError, match="500"):
        adapter.fetch_latest()


def test_amfi_a_page_with_no_nav_rows_raises():
    adapter = AmfiNavAdapter(client_for(lambda request: httpx.Response(200, text="<html>maintenance</html>")))
    with pytest.raises(PriceSourceError, match="no NAV rows"):
        adapter.fetch_latest()


def test_amfi_unreachable_raises():
    def handler(request):
        raise httpx.ConnectError("connection refused")

    with pytest.raises(PriceSourceError, match="unreachable"):
        AmfiNavAdapter(client_for(handler)).fetch_latest()


@pytest.mark.parametrize("scheme_code, supported", [("118955", True), (None, False)])
def test_fund_sources_price_an_instrument_with_a_scheme_code(scheme_code, supported):
    instrument = Instrument(id="X", amfi_scheme_code=scheme_code, name="X",
                            asset_class="EQUITY", valuation_method="MARKET_PRICE")
    assert AmfiNavAdapter(None).supports(instrument) is supported
    assert MfapiHistoryAdapter(None).supports(instrument) is supported


def test_mfapi_history_is_oldest_first_with_navs_to_four_places():
    quotes = parse_mfapi(MFAPI_118955)

    assert [(q.price_date, q.close) for q in quotes] == [
        (date(2026, 9, 16), Decimal("2216.8530")),
        (date(2026, 9, 17), Decimal("2226.7100")),
        (date(2026, 9, 18), Decimal("2242.7570")),
    ]
    assert {q.key for q in quotes} == {"118955"}
    assert {q.source for q in quotes} == {"mfapi"}


def test_mfapi_a_nav_sent_as_a_json_number_never_passes_through_a_float():
    """Constructed. 1.00004999999999999999 rounds DOWN to 1.0000 exactly.

    Through a float it becomes 1.00005, which rounds half-up to 1.0001, so
    this fails unless the JSON is parsed with parse_float=Decimal.
    """
    text = MFAPI_118955.replace('"nav": "2242.75700"', '"nav": 1.00004999999999999999')

    assert parse_mfapi(text)[-1].close == Decimal("1.0000")


def test_mfapi_a_status_other_than_success_raises():
    with pytest.raises(PriceSourceError, match="status"):
        parse_mfapi(MFAPI_118955.replace('"SUCCESS"', '"FAIL"'))


def test_mfapi_adapter_asks_for_the_scheme_and_returns_its_history():
    requested = []

    def handler(request):
        requested.append(str(request.url))
        return httpx.Response(200, text=MFAPI_118955)

    quotes = MfapiHistoryAdapter(client_for(handler)).fetch_history("118955")

    assert requested == ["https://api.mfapi.in/mf/118955"]
    assert len(quotes) == 3


def test_mfapi_an_answer_for_another_scheme_raises():
    adapter = MfapiHistoryAdapter(client_for(lambda request: httpx.Response(200, text=MFAPI_118955)))
    with pytest.raises(PriceSourceError, match="another scheme"):
        adapter.fetch_history("101762")


def test_mfapi_an_http_error_raises():
    adapter = MfapiHistoryAdapter(client_for(lambda request: httpx.Response(404)))
    with pytest.raises(PriceSourceError, match="404"):
        adapter.fetch_history("118955")


def test_mfapi_an_unreadable_response_raises():
    adapter = MfapiHistoryAdapter(client_for(lambda request: httpx.Response(200, text="<html>")))
    with pytest.raises(PriceSourceError, match="unreadable"):
        adapter.fetch_history("118955")
```

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/pytest backend/tests/pricing/test_funds.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'ledger.pricing.amfi'`

- [ ] **Step 3: Implement the AMFI adapter**

`backend/src/ledger/pricing/amfi.py`:
```python
"""AMFI's NAVAll.txt: the latest NAV of every mutual fund scheme, in one file."""

import httpx

from ledger.pricing.base import PriceSourceError, Quote, parse_dd_mon_yyyy, positive_price

SOURCE = "amfi"
URL = "https://www.amfiindia.com/spages/NAVAll.txt"
_FIELDS = 8
_CODE, _NAV, _DATE = 0, 6, 7


def parse_navall(text: str) -> dict[str, Quote]:
    """Keyed by AMFI scheme code.

    A data row is a line of exactly 8 `;`-separated fields, with a numeric
    scheme code and a positive NAV. Every other line -- the header, category
    headings, the single-space blank lines -- is skipped. splitlines() takes
    the file's CRLF endings in its stride. Each NAV keeps its own date:
    wound-up schemes carry NAVs years old, and filing one under today's date
    would present a dead fund's price as current.
    """
    quotes: dict[str, Quote] = {}
    for line in text.splitlines():
        fields = line.split(";")
        if len(fields) != _FIELDS:
            continue
        code, nav = fields[_CODE].strip(), positive_price(fields[_NAV])
        if not code.isdigit() or nav is None:
            continue
        try:
            nav_date = parse_dd_mon_yyyy(fields[_DATE])
        except ValueError:
            continue
        quotes[code] = Quote(code, nav_date, nav, SOURCE)
    return quotes


class AmfiNavAdapter:
    source = SOURCE

    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    def supports(self, instrument) -> bool:
        return bool(instrument.amfi_scheme_code)

    def fetch_latest(self) -> dict[str, Quote]:
        try:
            response = self.client.get(URL)
        except httpx.HTTPError as exc:
            raise PriceSourceError(f"AMFI unreachable: {type(exc).__name__}: {exc}") from exc
        if response.status_code != 200:
            raise PriceSourceError(f"AMFI returned HTTP {response.status_code}")
        # Decoded explicitly as UTF-8, whatever the headers claim. The only
        # non-ASCII bytes observed sit in headings the parser skips anyway.
        quotes = parse_navall(response.content.decode("utf-8", errors="replace"))
        if not quotes:
            raise PriceSourceError("AMFI returned no NAV rows")
        return quotes
```

- [ ] **Step 4: Implement the mfapi adapter**

`backend/src/ledger/pricing/mfapi.py`:
```python
"""mfapi.in: a scheme's whole NAV history in one request."""

import json
from datetime import datetime
from decimal import Decimal

import httpx

from ledger.pricing.base import PriceSourceError, Quote, positive_price

SOURCE = "mfapi"


def history_url(scheme_code: str) -> str:
    return f"https://api.mfapi.in/mf/{scheme_code}"


def parse_mfapi(text: str) -> list[Quote]:
    """Oldest first. mfapi writes dates as `18-09-2026`, unlike AMFI.

    parse_float=Decimal: mfapi sends NAVs as strings today, and if one ever
    arrives as a JSON number it still never passes through a float.
    """
    payload = json.loads(text, parse_float=Decimal)
    if payload.get("status") != "SUCCESS":
        raise PriceSourceError(f"mfapi status {payload.get('status')!r}")
    code = str(payload["meta"]["scheme_code"])
    quotes = []
    for point in payload.get("data") or []:
        nav = positive_price(str(point.get("nav") or ""))
        try:
            nav_date = datetime.strptime(str(point.get("date") or ""), "%d-%m-%Y").date()
        except ValueError:
            continue
        if nav is not None:
            quotes.append(Quote(code, nav_date, nav, SOURCE))
    return sorted(quotes, key=lambda q: q.price_date)


class MfapiHistoryAdapter:
    source = SOURCE

    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    def supports(self, instrument) -> bool:
        return bool(instrument.amfi_scheme_code)

    def fetch_history(self, scheme_code: str) -> list[Quote]:
        try:
            response = self.client.get(history_url(scheme_code))
        except httpx.HTTPError as exc:
            raise PriceSourceError(f"mfapi unreachable: {type(exc).__name__}: {exc}") from exc
        if response.status_code != 200:
            raise PriceSourceError(
                f"mfapi returned HTTP {response.status_code} for scheme {scheme_code}"
            )
        try:
            quotes = parse_mfapi(response.text)
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise PriceSourceError(
                f"mfapi sent an unreadable response for scheme {scheme_code}: {exc}"
            ) from exc
        if any(q.key != scheme_code for q in quotes):
            raise PriceSourceError(f"mfapi answered for another scheme than {scheme_code}")
        return quotes
```

`PriceSourceError` is a `RuntimeError`, so the status check inside `parse_mfapi` passes through that `except` clause unchanged rather than being re-wrapped as "unreadable".

- [ ] **Step 5: Run the tests**

Run: `.venv/bin/pytest backend/tests/pricing/test_funds.py -v`
Expected: all 18 tests PASS

- [ ] **Step 6: Commit**

```bash
git add backend/src/ledger/pricing/amfi.py backend/src/ledger/pricing/mfapi.py backend/tests/pricing/test_funds.py
git commit -m "$(cat <<'MSG'
Add AMFI and mfapi mutual fund adapters

AMFI supplies every scheme's latest NAV in one file; mfapi supplies a
scheme's whole history in one request, but lagged AMFI when checked.

The NAVAll parser keeps only 8-field rows with a numeric code and a
positive NAV, which skips the file's headings and single-space blank
lines, reads NAVs printed as "10.", and files each NAV under its own
date so a wound-up scheme's 2016 NAV is never shown as today's.
mfapi JSON is parsed with parse_float=Decimal.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
MSG
)"
```

---

### Task 7: The index adapter (Yahoo)

**Files:**
- Create: `backend/src/ledger/pricing/yahoo.py`
- Test: `backend/tests/pricing/test_yahoo.py`

**Interfaces:**
- Consumes: `Quote`, `PriceSourceError` (Task 4); `ledger.clock.INDIA` (Task 4); `ledger.domain.money.money`.
- Produces:
  - `ledger.pricing.yahoo.parse_chart(text: str) -> list[Quote]`, oldest first, keyed by Yahoo symbol, source `"yahoo-index"`
  - `YahooIndexAdapter(client)`, with `.source == "yahoo-index"`, `.supports(instrument) -> bool` and `.fetch_history(symbol: str, start: date, end: date) -> list[Quote]`, which raises `PriceSourceError`

**Why this adapter refuses equities.** Yahoo's equity `close` is back-adjusted for later corporate actions. HDFC Bank traded at ₹1,694.80 on 18-Sep-2024; Yahoo's close for that day is ₹847.40, adjusted for a bonus that came later. The ledger already applies bonuses to quantity, so that price would halve every pre-bonus valuation. `supports()` therefore answers true **only** for `exchange == "INDEX"`. Indices do not split, so adjustment never arises. This one line is what keeps an adjusted equity price out of the store; its test is the most important in the task.

**Two real-data facts.** A real 5-day `^NSEI` series had its `null` on Tuesday 22-Sep, *mid-series*, with a valid close after it; every `null` is skipped wherever it falls. Each bar is stamped 09:15 IST, which is 03:45 UTC, so the calendar date agrees in both zones only because of that stamping time; the parser converts in the `exchangeTimezoneName` Yahoo reports.

- [ ] **Step 1: Write the failing tests**

`backend/tests/pricing/test_yahoo.py`:
```python
from datetime import date
from decimal import Decimal

import httpx
import pytest

from ledger.models import Instrument
from ledger.pricing.base import PriceSourceError
from ledger.pricing.http import make_client
from ledger.pricing.yahoo import YahooIndexAdapter, parse_chart

# Real ^NSEI chart response, 2026-09-23, trimmed to the fields the parser
# reads. Bars: Thu 17, Fri 18, Mon 21, Tue 22 (null), Wed 23 September, each
# stamped 09:15 IST.
NSEI_CHART = (
    '{"chart": {"result": [{"meta": {"symbol": "^NSEI", "gmtoffset": 19800, '
    '"exchangeTimezoneName": "Asia/Kolkata"}, '
    '"timestamp": [1789616700, 1789703100, 1789962300, 1790048700, 1790135100], '
    '"indicators": {"quote": [{"close": [23270.599609375, 23346.400390625, '
    '23414.30078125, null, 23446.80078125]}]}}], "error": null}}'
)


def one_bar(stamp, close):
    """Constructed, in the real response's shape."""
    return (
        '{"chart": {"result": [{"meta": {"symbol": "^NSEI", '
        '"exchangeTimezoneName": "Asia/Kolkata"}, '
        f'"timestamp": [{stamp}], "indicators": {{"quote": [{{"close": [{close}]}}]}}}}], '
        '"error": null}}'
    )


def client_for(handler):
    return make_client(transport=httpx.MockTransport(handler))


def test_a_null_bar_is_skipped_wherever_it_falls():
    days = [q.price_date.day for q in parse_chart(NSEI_CHART)]
    assert days == [17, 18, 21, 23]


def test_closes_are_rounded_to_the_published_two_decimal_value():
    quotes = parse_chart(NSEI_CHART)

    assert [q.close for q in quotes] == [
        Decimal("23270.60"), Decimal("23346.40"), Decimal("23414.30"), Decimal("23446.80"),
    ]
    assert {q.key for q in quotes} == {"^NSEI"}
    assert {q.source for q in quotes} == {"yahoo-index"}


def test_a_close_never_passes_through_a_float():
    """1.00499999999999999999 rounds DOWN to 1.00 exactly.

    Through a float it becomes 1.005, which rounds half-up to 1.01.
    """
    assert parse_chart(one_bar(1789703100, "1.00499999999999999999"))[0].close == Decimal("1.00")


def test_a_bar_is_dated_in_the_exchanges_timezone_not_utc():
    """Constructed: midnight IST on the 18th is still the 17th in UTC."""
    assert parse_chart(one_bar(1789669800, "23346.40"))[0].price_date == date(2026, 9, 18)


def test_an_error_payload_raises():
    """Constructed, in the shape Yahoo uses for an unknown symbol."""
    text = '{"chart": {"result": null, "error": {"code": "Not Found", "description": "No data found"}}}'
    with pytest.raises(PriceSourceError, match="Not Found"):
        parse_chart(text)


def test_the_adapter_asks_for_daily_bars_between_indian_midnights():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, text=NSEI_CHART)

    YahooIndexAdapter(client_for(handler)).fetch_history("^NSEI", date(2026, 9, 17), date(2026, 9, 23))

    request = seen[0]
    assert b"/v8/finance/chart/%5ENSEI" in request.url.raw_path
    assert request.url.params["interval"] == "1d"
    assert request.url.params["period1"] == "1789583400"   # 2026-09-17 00:00 IST
    assert request.url.params["period2"] == "1790188200"   # 2026-09-24 00:00 IST


def test_the_adapter_returns_only_the_requested_range():
    adapter = YahooIndexAdapter(client_for(lambda request: httpx.Response(200, text=NSEI_CHART)))

    quotes = adapter.fetch_history("^NSEI", date(2026, 9, 18), date(2026, 9, 21))

    assert [q.price_date.day for q in quotes] == [18, 21]


def test_the_adapter_raises_on_an_http_error():
    adapter = YahooIndexAdapter(client_for(lambda request: httpx.Response(500)))
    with pytest.raises(PriceSourceError, match="500"):
        adapter.fetch_history("^NSEI", date(2026, 9, 17), date(2026, 9, 23))


def test_the_adapter_raises_when_yahoo_answers_for_another_symbol():
    adapter = YahooIndexAdapter(client_for(lambda request: httpx.Response(200, text=NSEI_CHART)))
    with pytest.raises(PriceSourceError, match="another symbol"):
        adapter.fetch_history("^BSESN", date(2026, 9, 17), date(2026, 9, 23))


@pytest.mark.parametrize("exchange, symbol, supported", [
    ("NSE", "HDFCBANK", False),       # THE guard: never an equity -- its close is adjusted
    (None, "HDFCBANK.NS", False),     # nor anything else that is not an index
    ("INDEX", "^NSEI", True),
    ("INDEX", None, False),
])
def test_yahoo_prices_only_an_index(exchange, symbol, supported):
    instrument = Instrument(id="X", exchange=exchange, symbol=symbol, name="X",
                            asset_class="EQUITY", valuation_method="MARKET_PRICE")
    assert YahooIndexAdapter(None).supports(instrument) is supported
```

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/pytest backend/tests/pricing/test_yahoo.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'ledger.pricing.yahoo'`

- [ ] **Step 3: Implement the adapter**

`backend/src/ledger/pricing/yahoo.py`:
```python
"""Yahoo Finance, for index closes only.

Yahoo's close for an equity is back-adjusted for later splits and bonuses:
HDFC Bank's 18-Sep-2024 close reads 847.40 there, against the 1,694.80 it
actually traded at. The ledger already applies those actions to quantity,
so an adjusted price would count each one twice. This adapter therefore
supports only exchange == "INDEX". Indices do not split.
"""

import json
from datetime import date, datetime, timedelta
from decimal import Decimal
from urllib.parse import quote as url_quote
from zoneinfo import ZoneInfo

import httpx

from ledger.clock import INDIA
from ledger.domain.money import money
from ledger.pricing.base import PriceSourceError, Quote

SOURCE = "yahoo-index"
_CHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"


def parse_chart(text: str) -> list[Quote]:
    """Daily closes, oldest first.

    Every null bar is skipped wherever it falls. Each bar is dated in the
    exchange's own timezone, as Yahoo reports it. parse_float=Decimal keeps
    each close off the float path; money() then rounds float32 artefacts such
    as 23270.599609375 to the published 23270.60.
    """
    payload = json.loads(text, parse_float=Decimal)
    chart = payload.get("chart") or {}
    if chart.get("error"):
        raise PriceSourceError(f"Yahoo error: {chart['error']}")
    results = chart.get("result") or []
    if not results:
        raise PriceSourceError("Yahoo returned no result")
    result = results[0]
    zone = ZoneInfo(result["meta"]["exchangeTimezoneName"])
    symbol = result["meta"]["symbol"]
    stamps = result.get("timestamp") or []
    closes = result["indicators"]["quote"][0].get("close") or []

    by_date: dict[date, Quote] = {}
    for stamp, close in zip(stamps, closes, strict=True):
        if close is None:
            continue
        day = datetime.fromtimestamp(stamp, zone).date()
        by_date[day] = Quote(symbol, day, money(close), SOURCE)
    return [by_date[day] for day in sorted(by_date)]


def _indian_midnight(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=INDIA).timestamp())


class YahooIndexAdapter:
    source = SOURCE

    def __init__(self, client: httpx.Client) -> None:
        self.client = client

    def supports(self, instrument) -> bool:
        """Indices only. This is what keeps adjusted equity prices out of the store."""
        return instrument.exchange == "INDEX" and bool(instrument.symbol)

    def fetch_history(self, symbol: str, start: date, end: date) -> list[Quote]:
        params = {
            "period1": _indian_midnight(start),
            "period2": _indian_midnight(end + timedelta(days=1)),
            "interval": "1d",
        }
        url = _CHART.format(symbol=url_quote(symbol, safe=""))
        try:
            response = self.client.get(url, params=params)
        except httpx.HTTPError as exc:
            raise PriceSourceError(f"Yahoo unreachable: {type(exc).__name__}: {exc}") from exc
        if response.status_code != 200:
            raise PriceSourceError(f"Yahoo returned HTTP {response.status_code} for {symbol}")
        try:
            quotes = parse_chart(response.text)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise PriceSourceError(f"Yahoo sent an unreadable response for {symbol}: {exc}") from exc
        if any(q.key != symbol for q in quotes):
            raise PriceSourceError(f"Yahoo answered for another symbol than {symbol}")
        return [q for q in quotes if start <= q.price_date <= end]
```

`ZoneInfoNotFoundError` is a `KeyError`, so an unknown timezone name is also reported as unreadable.

- [ ] **Step 4: Run the tests**

Run: `.venv/bin/pytest backend/tests/pricing -v`
Expected: all PASS, including the 13 new tests in `test_yahoo.py`

- [ ] **Step 5: Commit**

```bash
git add backend/src/ledger/pricing/yahoo.py backend/tests/pricing/test_yahoo.py
git commit -m "$(cat <<'MSG'
Add the Yahoo adapter, restricted to indices

Yahoo's equity closes are back-adjusted for later bonuses and splits,
which the ledger already applies to quantity, so supports() is true only
for exchange == "INDEX". Null bars are skipped wherever they fall, each
bar is dated in the exchange's timezone, and closes are parsed as
Decimal and rounded to the published two-decimal value.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
MSG
)"
```

---

### Task 8: The price service, and `ledger prices`

**Files:**
- Create: `backend/src/ledger/services/pricing.py`
- Modify: `backend/src/ledger/cli.py` (add the `prices` command group)
- Create: `backend/tests/services/fakes.py`
- Test: `backend/tests/services/test_pricing.py`, `backend/tests/services/test_pricing_cli.py`

**Interfaces:**
- Consumes: every adapter from Tasks 5–7 and their `DayResult` / `Quote` / `PriceSourceError`; `PriceRepository`, `FetchLogRepository`, `InstrumentRepository.list_all` (Task 2); `FetchOutcome` (Task 2); `make_client` and `today_in_india` (Task 4).
- Produces:
  - `ledger.services.pricing.FetchReport`, a dataclass with `prices_written`, `days_ok`, `days_no_trading`, `days_failed`, `days_pending`, `days_skipped` (all `int`) and `failures`, `unroutable`, `unmatched` (all `list[str]`)
  - `PriceService(session, *, nse, amfi, mfapi, yahoo, today: date, pause: Callable[[], None] = lambda: None)` with `.route(instrument) -> str | None` (one of `"nse"`, `"amfi"`, `"yahoo"`), `.fetch_latest() -> FetchReport` and `.backfill(start: date, end: date, force: bool = False) -> FetchReport`
  - `build_price_service(session, client, today) -> PriceService`, wired with the real adapters and a 0.5-second pause
  - CLI: `ledger prices fetch` and `ledger prices backfill --from YYYY-MM-DD [--to YYYY-MM-DD] [--force]`

**Routing** (spec §4) asks each adapter's `supports()`, in the order NSE, AMFI, Yahoo, so a listed ETF that also carries a scheme code is priced at its market close. An instrument no adapter supports is **reported** as unroutable, never silently skipped. A routed instrument for which its source answered but had no price is reported separately, as unmatched. The user needs to know which of the two problems they have: the fix for the first is to set a field, and for the second to check the ISIN or scheme code.

**What each command asks for:**

| | NSE | Mutual funds | Indices |
|---|---|---|---|
| `fetch_latest` | the last 7 days' bhavcopies, **ignoring** the log | AMFI's latest file | Yahoo, last 7 days |
| `backfill` | each day in range, **skipping** days the log has as `ok` or `no_trading`, unless `force` | mfapi history, kept within range | Yahoo, the range |

`fetch_latest` re-reads its week rather than trusting the log, because the log is per source and date, not per instrument. A day logged `ok` before an instrument was added holds no price for it, and seven requests are cheap.

**This is the one service that commits.** Repositories never commit, and in Phase 1 neither did services. Backfill has to survive an interruption, so each NSE day's prices and its log entry are committed together as soon as that day is done. Committing them together is what makes a log entry trustworthy: it can never say `ok` for a day whose prices were lost.

The pause runs before every network request except the first, so a run never waits before it starts or after it ends.

- [ ] **Step 1: Write the test fakes**

`backend/tests/services/fakes.py`:
```python
"""Adapters with their real supports(), and their fetching answered from a table.

Subclassing the real adapters keeps routing under test: a fake that
reimplemented supports() could drift from the rule it stands in for.
"""

from datetime import date

from ledger.domain.enums import FetchOutcome
from ledger.pricing.amfi import AmfiNavAdapter
from ledger.pricing.base import PriceSourceError, Quote
from ledger.pricing.mfapi import MfapiHistoryAdapter
from ledger.pricing.nse import DayResult, NseBhavcopyAdapter
from ledger.pricing.yahoo import YahooIndexAdapter

TODAY = date(2026, 9, 23)


class Interrupted(Exception):
    """Stands in for the process dying mid-backfill."""


class FakeNse(NseBhavcopyAdapter):
    def __init__(self, days=None, interrupt_on=None):
        super().__init__(None, today=TODAY)
        self.days = days or {}
        self.interrupt_on = interrupt_on
        self.asked = []

    def fetch_day(self, day):
        if day == self.interrupt_on:
            raise Interrupted(day)
        self.asked.append(day)
        return self.days.get(day, DayResult(FetchOutcome.NO_TRADING, {}))


class FakeAmfi(AmfiNavAdapter):
    def __init__(self, quotes=None, error=None):
        super().__init__(None)
        self.quotes = quotes or {}
        self.error = error

    def fetch_latest(self):
        if self.error:
            raise PriceSourceError(self.error)
        return self.quotes


class FakeMfapi(MfapiHistoryAdapter):
    def __init__(self, history=None):
        super().__init__(None)
        self.history = history or {}

    def fetch_history(self, scheme_code):
        return self.history.get(scheme_code, [])


class FakeYahoo(YahooIndexAdapter):
    def __init__(self, history=None):
        super().__init__(None)
        self.history = history or {}
        self.asked = []

    def fetch_history(self, symbol, start, end):
        self.asked.append((symbol, start, end))
        return [q for q in self.history.get(symbol, []) if start <= q.price_date <= end]


def nse_quote(isin, day, close):
    return Quote(isin, day, close, "nse-udiff")


def ok_day(*quotes):
    return DayResult(FetchOutcome.OK, {q.key: q for q in quotes})
```

- [ ] **Step 2: Write the failing service tests**

`backend/tests/services/test_pricing.py`:
```python
from datetime import date, timedelta
from decimal import Decimal

import pytest

from ledger.db import SessionLocal
from ledger.domain.enums import FetchOutcome
from ledger.models import Instrument
from ledger.pricing.base import Quote
from ledger.pricing.nse import DayResult
from ledger.repositories.prices import FetchLogRepository, PriceRepository
from ledger.services.pricing import PriceService

from .fakes import (
    TODAY,
    FakeAmfi,
    FakeMfapi,
    FakeNse,
    FakeYahoo,
    Interrupted,
    nse_quote,
    ok_day,
)

FRIDAY = date(2026, 9, 18)
INFY_ISIN = "INE009A01021"


def instrument(id, **fields):
    return Instrument(id=id, name=id, asset_class="EQUITY",
                      valuation_method="MARKET_PRICE", currency="INR", **fields)


@pytest.fixture
def market(seeded):
    """Beside the fixture's HDFCBANK, which has an ISIN but no exchange."""
    seeded.add_all([
        instrument("INFY", isin=INFY_ISIN, symbol="INFY", exchange="NSE"),
        instrument("TCS", isin="INE467B01029", symbol="TCS", exchange="NSE"),
        instrument("HDFCFLEXI", amfi_scheme_code="118955"),
        instrument("NIFTY50", symbol="^NSEI", exchange="INDEX"),
    ])
    seeded.commit()
    return seeded


def service(session, nse=None, amfi=None, mfapi=None, yahoo=None, pause=None):
    return PriceService(
        session,
        nse=nse or FakeNse(),
        amfi=amfi or FakeAmfi(),
        mfapi=mfapi or FakeMfapi(),
        yahoo=yahoo or FakeYahoo(),
        today=TODAY,
        pause=pause or (lambda: None),
    )


def test_each_instrument_is_routed_to_one_source(market):
    svc = service(market)
    routes = {i: svc.route(market.get(Instrument, i))
              for i in ("INFY", "HDFCFLEXI", "NIFTY50", "HDFCBANK")}

    assert routes == {"INFY": "nse", "HDFCFLEXI": "amfi", "NIFTY50": "yahoo", "HDFCBANK": None}


def test_an_equity_is_never_routed_to_yahoo_even_when_it_has_a_symbol():
    """Yahoo's equity closes are adjusted. See the Phase 2a spec §2."""
    svc = service(None)

    assert svc.route(instrument("A", isin="INE040A01034", symbol="HDFCBANK", exchange="NSE")) == "nse"
    assert svc.route(instrument("B", symbol="HDFCBANK.NS")) is None


def test_fetch_latest_stores_a_price_from_every_source(market):
    svc = service(
        market,
        nse=FakeNse({FRIDAY: ok_day(nse_quote(INFY_ISIN, FRIDAY, Decimal("1051.4000")))}),
        amfi=FakeAmfi({"118955": Quote("118955", date(2026, 9, 22), Decimal("2243.0140"), "amfi")}),
        yahoo=FakeYahoo({"^NSEI": [Quote("^NSEI", FRIDAY, Decimal("23346.40"), "yahoo-index")]}),
    )

    report = svc.fetch_latest()

    prices = PriceRepository(market)
    assert prices.latest_on_or_before("INFY", TODAY).close == Decimal("1051.4000")
    assert prices.latest_on_or_before("HDFCFLEXI", TODAY).source == "amfi"
    assert prices.latest_on_or_before("NIFTY50", TODAY).close == Decimal("23346.4000")
    assert report.prices_written == 3


def test_fetch_latest_asks_nse_about_the_last_seven_days_oldest_first(market):
    nse = FakeNse()
    service(market, nse=nse).fetch_latest()

    assert nse.asked == [TODAY - timedelta(days=n) for n in range(6, -1, -1)]


def test_fetch_latest_rereads_days_the_log_already_has(market):
    """A day logged ok before an instrument existed holds no price for it."""
    FetchLogRepository(market).record("nse", FRIDAY, FetchOutcome.OK)
    market.commit()
    nse = FakeNse()

    service(market, nse=nse).fetch_latest()

    assert FRIDAY in nse.asked


def test_a_day_nse_has_not_published_yet_is_not_recorded(market):
    report = service(market, nse=FakeNse({TODAY: DayResult(None, {}, "not published yet")})).fetch_latest()

    assert FetchLogRepository(market).outcome_for("nse", TODAY) is None
    assert report.days_pending == 1


def test_a_past_404_day_is_recorded_as_no_trading(market):
    sunday = date(2026, 9, 20)
    service(market).fetch_latest()   # FakeNse answers NO_TRADING for unlisted days

    assert FetchLogRepository(market).outcome_for("nse", sunday) is FetchOutcome.NO_TRADING


def test_a_failed_day_is_recorded_as_failed_and_reported(market):
    nse = FakeNse({FRIDAY: DayResult(FetchOutcome.FAILED, {}, "HTTP 503")})

    report = service(market, nse=nse).fetch_latest()

    assert FetchLogRepository(market).outcome_for("nse", FRIDAY) is FetchOutcome.FAILED
    assert report.days_failed == 1
    assert report.failures == ["nse 2026-09-18: HTTP 503"]


def test_unroutable_and_unmatched_instruments_are_reported_separately(market):
    svc = service(
        market,
        nse=FakeNse({FRIDAY: ok_day(nse_quote(INFY_ISIN, FRIDAY, Decimal("1051.4000")))}),
        amfi=FakeAmfi({"118955": Quote("118955", FRIDAY, Decimal("2242.7570"), "amfi")}),
        yahoo=FakeYahoo({"^NSEI": [Quote("^NSEI", FRIDAY, Decimal("23346.40"), "yahoo-index")]}),
    )

    report = svc.fetch_latest()

    assert report.unroutable == ["HDFCBANK"]   # no source can price it: a field is missing
    assert report.unmatched == ["TCS"]         # NSE answered, and TCS was not in it


def test_an_amfi_failure_is_reported_and_other_sources_still_store(market):
    svc = service(
        market,
        nse=FakeNse({FRIDAY: ok_day(nse_quote(INFY_ISIN, FRIDAY, Decimal("1051.4000")))}),
        amfi=FakeAmfi(error="AMFI returned HTTP 500"),
    )

    report = svc.fetch_latest()

    assert report.failures == ["amfi: AMFI returned HTTP 500"]
    assert PriceRepository(market).latest_on_or_before("INFY", TODAY) is not None
    assert "HDFCFLEXI" not in report.unmatched   # AMFI never answered, so it is a failure, not a miss


def test_backfill_skips_settled_days_and_retries_failed_ones(market):
    log = FetchLogRepository(market)
    log.record("nse", date(2026, 9, 14), FetchOutcome.OK)
    log.record("nse", date(2026, 9, 15), FetchOutcome.NO_TRADING)
    log.record("nse", date(2026, 9, 16), FetchOutcome.FAILED, "HTTP 503")
    market.commit()
    nse = FakeNse()

    report = service(market, nse=nse).backfill(date(2026, 9, 14), date(2026, 9, 17))

    assert nse.asked == [date(2026, 9, 16), date(2026, 9, 17)]
    assert report.days_skipped == 2


def test_an_interrupted_backfill_resumes_where_it_stopped(market):
    start, end = date(2026, 9, 14), date(2026, 9, 17)
    with pytest.raises(Interrupted):
        service(market, nse=FakeNse(interrupt_on=date(2026, 9, 16))).backfill(start, end)

    # A fresh session: what the first run committed, not what it held in memory.
    with SessionLocal() as fresh:
        log = FetchLogRepository(fresh)
        assert log.outcome_for("nse", date(2026, 9, 14)) is FetchOutcome.NO_TRADING
        assert log.outcome_for("nse", date(2026, 9, 15)) is FetchOutcome.NO_TRADING
        assert log.outcome_for("nse", date(2026, 9, 16)) is None

    nse = FakeNse()
    service(market, nse=nse).backfill(start, end)

    assert nse.asked == [date(2026, 9, 16), date(2026, 9, 17)]


def test_backfill_with_force_rereads_settled_days(market):
    FetchLogRepository(market).record("nse", date(2026, 9, 14), FetchOutcome.OK)
    market.commit()
    nse = FakeNse()

    service(market, nse=nse).backfill(date(2026, 9, 14), date(2026, 9, 15), force=True)

    assert nse.asked == [date(2026, 9, 14), date(2026, 9, 15)]


def test_backfill_takes_fund_history_from_mfapi_within_the_range(market):
    history = [Quote("118955", date(2026, 9, d), Decimal(nav), "mfapi")
               for d, nav in ((16, "2216.8530"), (17, "2226.7100"), (18, "2242.7570"))]

    service(market, mfapi=FakeMfapi({"118955": history})).backfill(date(2026, 9, 17), date(2026, 9, 18))

    stored = PriceRepository(market).history("HDFCFLEXI", date(2026, 9, 1), date(2026, 9, 30))
    assert [(p.price_date.day, p.source) for p in stored] == [(17, "mfapi"), (18, "mfapi")]


def test_backfill_takes_index_history_from_yahoo_for_the_range(market):
    yahoo = FakeYahoo()

    service(market, yahoo=yahoo).backfill(date(2026, 9, 1), date(2026, 9, 18))

    assert yahoo.asked == [("^NSEI", date(2026, 9, 1), date(2026, 9, 18))]


def test_requests_are_paced_but_the_first_is_not_delayed(market):
    pauses = []

    service(market, pause=lambda: pauses.append(1)).fetch_latest()

    # 7 NSE days + 1 AMFI file + 1 Yahoo series = 9 requests, so 8 pauses.
    assert len(pauses) == 8


def test_backfill_refuses_a_range_that_ends_before_it_starts(market):
    with pytest.raises(ValueError, match="after"):
        service(market).backfill(date(2026, 9, 18), date(2026, 9, 17))
```

`backend/tests/services/test_pricing_cli.py`:
```python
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
```

The second test sets `exchange = "NSE"` on the fixture's HDFCBANK so that there is an NSE instrument and NSE is asked at all. With no instrument routed to a source, the service does not call that source.

- [ ] **Step 3: Run them to verify they fail**

Run: `.venv/bin/pytest backend/tests/services/test_pricing.py backend/tests/services/test_pricing_cli.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'ledger.services.pricing'`

- [ ] **Step 4: Implement the service**

`backend/src/ledger/services/pricing.py`:
```python
"""Fetch prices from every source into the price store.

This is the one service that commits. Backfill has to survive being
interrupted, so each NSE day's prices and its fetch-log entry are committed
together as soon as that day is done. Committed together, a log entry can
never say `ok` for a day whose prices were lost.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta

import httpx
from sqlalchemy.orm import Session

from ledger.domain.enums import FetchOutcome
from ledger.models import Instrument
from ledger.pricing.amfi import AmfiNavAdapter
from ledger.pricing.base import PriceSourceError, Quote
from ledger.pricing.mfapi import MfapiHistoryAdapter
from ledger.pricing.nse import NseBhavcopyAdapter
from ledger.pricing.yahoo import YahooIndexAdapter
from ledger.repositories.instruments import InstrumentRepository
from ledger.repositories.prices import FetchLogRepository, PriceRepository

# fetch_latest re-reads a week: it spans a long weekend plus a holiday, and
# seven requests are cheap next to missing a day for a newly added instrument.
LATEST_WINDOW_DAYS = 7
PAUSE_SECONDS = 0.5
_SETTLED = (FetchOutcome.OK, FetchOutcome.NO_TRADING)


@dataclass
class FetchReport:
    prices_written: int = 0
    days_ok: int = 0
    days_no_trading: int = 0
    days_failed: int = 0
    days_pending: int = 0
    days_skipped: int = 0
    failures: list[str] = field(default_factory=list)
    unroutable: list[str] = field(default_factory=list)
    unmatched: list[str] = field(default_factory=list)


@dataclass
class _Routes:
    nse: list[Instrument] = field(default_factory=list)
    amfi: list[Instrument] = field(default_factory=list)
    yahoo: list[Instrument] = field(default_factory=list)
    unroutable: list[Instrument] = field(default_factory=list)


def _days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=n) for n in range((end - start).days + 1)]


class PriceService:
    def __init__(
        self,
        session: Session,
        *,
        nse: NseBhavcopyAdapter,
        amfi: AmfiNavAdapter,
        mfapi: MfapiHistoryAdapter,
        yahoo: YahooIndexAdapter,
        today: date,
        pause: Callable[[], None] = lambda: None,
    ) -> None:
        self.session = session
        self.nse, self.amfi, self.mfapi, self.yahoo = nse, amfi, mfapi, yahoo
        self.today = today
        self.pause = pause
        self.prices = PriceRepository(session)
        self.log = FetchLogRepository(session)

    def route(self, instrument: Instrument) -> str | None:
        """Which source prices this instrument. See the Phase 2a spec §4.

        NSE is asked first, so a listed ETF that also carries a scheme code
        is priced at its market close rather than its NAV.
        """
        if self.nse.supports(instrument):
            return "nse"
        if self.amfi.supports(instrument):
            return "amfi"
        if self.yahoo.supports(instrument):
            return "yahoo"
        return None

    def fetch_latest(self) -> FetchReport:
        routes, report = self._begin()
        start = self.today - timedelta(days=LATEST_WINDOW_DAYS - 1)
        self._nse_days(routes.nse, _days(start, self.today), report, skip_settled=False)
        self._amfi_latest(routes.amfi, report)
        self._index_history(routes.yahoo, start, self.today, report)
        return self._end(report)

    def backfill(self, start: date, end: date, force: bool = False) -> FetchReport:
        if start > end:
            raise ValueError(f"backfill start {start} is after its end {end}")
        routes, report = self._begin()
        self._nse_days(routes.nse, _days(start, end), report, skip_settled=not force)
        self._fund_history(routes.amfi, start, end, report)
        self._index_history(routes.yahoo, start, end, report)
        return self._end(report)

    # -- one run -------------------------------------------------------------

    def _begin(self) -> tuple[_Routes, FetchReport]:
        self._requests = 0
        self._written: set[str] = set()
        # Instruments whose source answered this run. Only those can be
        # "unmatched": if the source failed, that is a failure, not a miss.
        self._answered: set[str] = set()
        routes = _Routes()
        for instrument in InstrumentRepository(self.session).list_all():
            target = {"nse": routes.nse, "amfi": routes.amfi, "yahoo": routes.yahoo}.get(
                self.route(instrument), routes.unroutable
            )
            target.append(instrument)
        return routes, FetchReport(unroutable=sorted(i.id for i in routes.unroutable))

    def _end(self, report: FetchReport) -> FetchReport:
        report.unmatched = sorted(self._answered - self._written)
        return report

    def _pace(self) -> None:
        """Pause before every request except a run's first."""
        if self._requests:
            self.pause()
        self._requests += 1

    def _store(self, instrument_id: str, quote: Quote, report: FetchReport) -> None:
        self.prices.upsert(instrument_id, quote.price_date, quote.close, quote.source)
        self._written.add(instrument_id)
        report.prices_written += 1

    # -- sources -------------------------------------------------------------

    def _nse_days(
        self, instruments: list[Instrument], days: list[date], report: FetchReport,
        *, skip_settled: bool,
    ) -> None:
        if not instruments:
            return
        by_isin = {i.isin: i.id for i in instruments}
        for day in days:
            if skip_settled and self.log.outcome_for(self.nse.source, day) in _SETTLED:
                report.days_skipped += 1
                continue
            self._pace()
            result = self.nse.fetch_day(day)
            if result.outcome is None:
                report.days_pending += 1   # not published yet: deliberately unrecorded
                continue
            if result.outcome is FetchOutcome.OK:
                self._answered.update(by_isin.values())
                for isin, instrument_id in by_isin.items():
                    if (quote := result.quotes.get(isin)) is not None:
                        self._store(instrument_id, quote, report)
                report.days_ok += 1
            elif result.outcome is FetchOutcome.NO_TRADING:
                report.days_no_trading += 1
            else:
                report.days_failed += 1
                report.failures.append(f"nse {day}: {result.detail}")
            self.log.record(self.nse.source, day, result.outcome, result.detail)
            self.session.commit()

    def _amfi_latest(self, instruments: list[Instrument], report: FetchReport) -> None:
        if not instruments:
            return
        self._pace()
        try:
            quotes = self.amfi.fetch_latest()
        except PriceSourceError as exc:
            report.failures.append(f"amfi: {exc}")
            return
        for instrument in instruments:
            self._answered.add(instrument.id)
            if (quote := quotes.get(instrument.amfi_scheme_code)) is not None:
                self._store(instrument.id, quote, report)
        self.session.commit()

    def _fund_history(
        self, instruments: list[Instrument], start: date, end: date, report: FetchReport
    ) -> None:
        for instrument in instruments:
            self._pace()
            try:
                quotes = self.mfapi.fetch_history(instrument.amfi_scheme_code)
            except PriceSourceError as exc:
                report.failures.append(f"mfapi {instrument.id}: {exc}")
                continue
            self._answered.add(instrument.id)
            for quote in quotes:
                if start <= quote.price_date <= end:
                    self._store(instrument.id, quote, report)
            self.session.commit()

    def _index_history(
        self, instruments: list[Instrument], start: date, end: date, report: FetchReport
    ) -> None:
        for instrument in instruments:
            self._pace()
            try:
                quotes = self.yahoo.fetch_history(instrument.symbol, start, end)
            except PriceSourceError as exc:
                report.failures.append(f"yahoo {instrument.id}: {exc}")
                continue
            self._answered.add(instrument.id)
            for quote in quotes:
                self._store(instrument.id, quote, report)
            self.session.commit()


def build_price_service(session: Session, client: httpx.Client, today: date) -> PriceService:
    """The service wired to the real sources, pausing between requests."""
    return PriceService(
        session,
        nse=NseBhavcopyAdapter(client, today=today),
        amfi=AmfiNavAdapter(client),
        mfapi=MfapiHistoryAdapter(client),
        yahoo=YahooIndexAdapter(client),
        today=today,
        pause=lambda: time.sleep(PAUSE_SECONDS),
    )
```

- [ ] **Step 5: Add the CLI commands**

In `backend/src/ledger/cli.py`, replace the import block with:
```python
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
```

Then add, above the `if __name__ == "__main__":` line:
```python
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
```

A non-zero exit on any failure lets a future scheduler, or a shell `&&`, notice a failed run.

- [ ] **Step 6: Run the tests**

Run: `.venv/bin/pytest backend/tests/services/test_pricing.py backend/tests/services/test_pricing_cli.py -v`
Expected: all 19 tests PASS

Run: `.venv/bin/pytest backend/tests -q`
Expected: the full suite passes.

Run: `.venv/bin/ledger prices --help`
Expected: lists the `fetch` and `backfill` commands.

- [ ] **Step 7: Commit**

```bash
git add backend/src/ledger/services/pricing.py backend/src/ledger/cli.py backend/tests/services/
git commit -m "$(cat <<'MSG'
Add the price service and the ledger prices commands

Each instrument is routed to one source by the adapters' own supports(),
NSE first. An instrument no source supports is reported as unroutable;
one whose source answered without it is reported as unmatched. They are
different problems with different fixes.

Backfill skips days the fetch log has settled and retries failed ones.
Each NSE day's prices and its log entry are committed together, so an
interrupted run resumes where it stopped and the log never claims a day
whose prices were lost. fetch_latest re-reads its week regardless, since
the log is per day, not per instrument.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
MSG
)"
```

---

### Task 9: Valuation, as pure domain logic

**Files:**
- Create: `backend/src/ledger/domain/valuation.py`
- Test: `backend/tests/domain/test_valuation.py`

**Interfaces:**
- Consumes: `ledger.domain.replay.Position` and `replay` (Phase 1); `ledger.domain.money.money`, `ZERO`.
- Produces:
  - `STALE_AFTER_DAYS = 5`
  - `PricePoint(price_date: date, close: Decimal)`, a frozen dataclass
  - `PriceLookup = Callable[[str, date], PricePoint | None]`: given an instrument and a date, the latest price dated on or before it
  - `PositionValue(account_id, instrument_id, quantity, cost_basis, price, price_date, market_value, unrealized_gain, stale)`, a frozen dataclass; the last five fields are `None` / `False` when there is no price
  - `PortfolioValue(as_of, market_value, cost_basis, unrealized_gain, positions, unpriced, stale)`, a frozen dataclass
  - `value_position(position, point, as_of) -> PositionValue`, `value_positions(positions, lookup, as_of) -> tuple[PositionValue, ...]`, `summarize(values, as_of) -> PortfolioValue`

**The rules** (spec §6):

- `market_value = money(quantity × price)`, and `unrealized_gain = market_value − cost_basis`.
- **Cost basis is `Position.cost_basis`**, the remaining cost the replay computes. Never `remaining_quantity × cost_per_unit`, which drifts (₹2,000.6666 against the correct ₹2,000.67 in the Task 3 example).
- A price dated before the valuation date is normal: weekends and holidays have no bhavcopy. It is carried forward, and `price_date` always travels with `price`, so its age is visible.
- `stale` is true when the price is **more than 5 calendar days** older than the valuation date: exactly 5 is not stale, 6 is. Five days covers a weekend plus a three-day holiday such as Diwali.
- **A missing price never makes a holding disappear.** The position is returned with its quantity and cost, and `price`, `market_value` and `unrealized_gain` are `None`.
- A lookup that returns a price dated **after** the valuation date is a bug in the caller, and would leak a future price into a past valuation. It raises `ValueError` rather than being used.

In `summarize`, `market_value` and `unrealized_gain` cover only priced positions, while `cost_basis` covers every position, and `unpriced` counts the difference. So when something is unpriced, `market_value − cost_basis` is *not* the gain, and `unrealized_gain` is the figure to use.

**The test that guards spec §2 directly** is `test_a_pre_bonus_holding_is_valued_at_its_as_traded_price_not_halved`. It values a holding before a 1:1 bonus with NSE's as-traded close, and shows that Yahoo's adjusted close for the same day would have halved it.

- [ ] **Step 1: Write the failing tests**

`backend/tests/domain/test_valuation.py`:
```python
from datetime import date, timedelta
from decimal import Decimal

import pytest

from ledger.domain.enums import TxnType
from ledger.domain.money import money, price, quantity
from ledger.domain.replay import LedgerEvent, Position, replay
from ledger.domain.valuation import (
    STALE_AFTER_DAYS,
    PricePoint,
    summarize,
    value_position,
    value_positions,
)

FRIDAY = date(2026, 9, 18)


def ev(txn_id, txn_type, day, qty="0", px="0", fees="0", **kw):
    return LedgerEvent(
        txn_id=txn_id, txn_type=txn_type, trade_date=day,
        account_id="ACC1", instrument_id="HDFCBANK",
        quantity=quantity(qty), price=money(px), fees=money(fees), **kw,
    )


def position(qty="120", cost="158244.00", instrument_id="HDFCBANK"):
    return Position(account_id="ACC1", instrument_id=instrument_id,
                    quantity=quantity(qty), cost_basis=money(cost))


def prices(table):
    """A lookup over {instrument_id: {date: close}}: latest on or before the date."""
    def lookup(instrument_id, on):
        dated = [d for d in table.get(instrument_id, {}) if d <= on]
        if not dated:
            return None
        latest = max(dated)
        return PricePoint(latest, price(table[instrument_id][latest]))
    return lookup


def test_market_value_is_quantity_times_price_and_gain_is_value_less_cost():
    v = value_position(position(), PricePoint(date(2024, 9, 18), price("1694.80")), date(2024, 9, 18))

    assert v.market_value == money("203376.00")
    assert v.unrealized_gain == money("45132.00")
    assert v.price == price("1694.80")
    assert v.price_date == date(2024, 9, 18)
    assert v.stale is False


def test_a_friday_price_values_the_weekend_and_says_how_old_it_is():
    sunday = date(2026, 9, 20)
    [v] = value_positions([position()], prices({"HDFCBANK": {FRIDAY: "731.00"}}), sunday)

    assert v.price_date == FRIDAY
    assert v.market_value == money("87720.00")
    assert v.stale is False


@pytest.mark.parametrize("age_in_days, stale", [(5, False), (6, True)])
def test_a_price_is_stale_only_when_more_than_five_days_old(age_in_days, stale):
    as_of = FRIDAY + timedelta(days=age_in_days)
    v = value_position(position(), PricePoint(FRIDAY, price("731.00")), as_of)

    assert v.stale is stale


def test_the_stale_threshold_is_five_days():
    assert STALE_AFTER_DAYS == 5


def test_a_missing_price_keeps_the_holding_with_its_quantity_and_cost():
    [v] = value_positions([position()], prices({}), FRIDAY)

    assert v.quantity == quantity("120")
    assert v.cost_basis == money("158244.00")
    assert (v.price, v.price_date, v.market_value, v.unrealized_gain) == (None, None, None, None)
    assert v.stale is False


def test_there_is_no_price_before_the_first_one():
    [v] = value_positions([position()], prices({"HDFCBANK": {FRIDAY: "731.00"}}), date(2026, 9, 17))

    assert v.market_value is None


def test_a_price_dated_after_the_valuation_date_is_refused():
    """A lookup that leaks a future price into a past valuation is a bug."""
    with pytest.raises(ValueError, match="after"):
        value_position(position(), PricePoint(date(2026, 9, 19), price("740.00")), FRIDAY)


def test_a_partly_sold_lot_is_valued_against_its_exact_remaining_cost():
    """Remaining cost is 2000.67. The proportional formula would say 2000.6666."""
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 1, 1), "3", "1000", fees="1"),
        ev("T2", TxnType.SELL, date(2022, 1, 1), "1", "2000"),
    ])

    [v] = value_positions(r.positions, prices({"HDFCBANK": {date(2022, 1, 1): "1500"}}), date(2022, 1, 1))

    assert v.cost_basis == money("2000.67")
    assert v.market_value == money("3000.00")
    assert v.unrealized_gain == money("999.33")


def test_a_pre_bonus_holding_is_valued_at_its_as_traded_price_not_halved():
    """Guards the Phase 2a spec §2 directly.

    The ledger doubles the units on the bonus's ex-date. The price store
    holds NSE's as-traded closes: 1694.80 on 18-Sep-2024, before the bonus,
    and 731.00 on 18-Sep-2026, after it. Yahoo's close for 18-Sep-2024 is
    847.40, back-adjusted for that same bonus. Valued with it, the holding
    would read at half its true worth, because the bonus would be counted
    once in the quantity and again in the price.
    """
    events = [
        ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1102.40"),
        ev("T2", TxnType.BONUS, date(2025, 8, 26), ratio_from=1, ratio_to=1),
    ]
    as_traded = prices({"HDFCBANK": {date(2024, 9, 18): "1694.80", FRIDAY: "731.00"}})

    before = replay(events, as_of=date(2024, 9, 18)).positions
    [pre] = value_positions(before, as_traded, date(2024, 9, 18))
    assert pre.quantity == quantity("100")
    assert pre.market_value == money("169480.00")
    yahoo_adjusted = money(pre.quantity * price("847.40"))
    assert pre.market_value == 2 * yahoo_adjusted   # the adjusted price would halve it

    after = replay(events, as_of=FRIDAY).positions
    [post] = value_positions(after, as_traded, FRIDAY)
    assert post.quantity == quantity("200")
    assert post.market_value == money("146200.00")
    assert post.cost_basis == money("110240.00")    # a bonus adds units, never cost


def test_value_positions_returns_one_value_per_position_in_order():
    positions = [position(instrument_id="B"), position(instrument_id="A")]

    values = value_positions(positions, prices({"A": {FRIDAY: "10"}}), FRIDAY)

    assert [v.instrument_id for v in values] == ["B", "A"]
    assert values[0].market_value is None
    assert values[1].market_value == money("1200.00")


def test_a_summary_values_priced_holdings_and_counts_the_rest():
    positions = [
        position("120", "80000.00", "PRICED"),
        position("10", "10000.00", "UNPRICED"),
        position("10", "900.00", "STALE"),
    ]
    lookup = prices({"PRICED": {FRIDAY: "731.00"}, "STALE": {date(2026, 9, 10): "100"}})

    total = summarize(value_positions(positions, lookup, FRIDAY), FRIDAY)

    assert total.as_of == FRIDAY
    assert total.market_value == money("88720.00")      # 87720.00 + 1000.00; UNPRICED excluded
    assert total.cost_basis == money("90900.00")        # every position
    assert total.unrealized_gain == money("7820.00")    # 7720.00 + 100.00, priced positions only
    assert (total.positions, total.unpriced, total.stale) == (3, 1, 1)


def test_an_empty_portfolio_summarizes_to_zero():
    total = summarize((), FRIDAY)

    assert (total.market_value, total.cost_basis, total.unrealized_gain) == (
        money("0"), money("0"), money("0"),
    )
    assert total.positions == 0
```

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/pytest backend/tests/domain/test_valuation.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'ledger.domain.valuation'`

- [ ] **Step 3: Implement the module**

`backend/src/ledger/domain/valuation.py`:
```python
"""Value positions against a price lookup.

Pure domain logic: no database, network or clock. The valuation date and
the price lookup are passed in, so every rule here is tested on plain values.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ledger.domain.money import ZERO, money
from ledger.domain.replay import Position

# A weekend plus a three-day holiday such as Diwali is five days. A price any
# older than that is worth showing the user. See the Phase 2a spec §6.
STALE_AFTER_DAYS = 5


@dataclass(frozen=True, slots=True)
class PricePoint:
    price_date: date
    close: Decimal


# (instrument_id, on) -> the latest price dated on or before `on`, or None.
PriceLookup = Callable[[str, date], PricePoint | None]


@dataclass(frozen=True, slots=True)
class PositionValue:
    account_id: str
    instrument_id: str
    quantity: Decimal
    # The REMAINING cost, from the replay. Never remaining_quantity x
    # cost_per_unit, which drifts from it once part of a lot is sold.
    cost_basis: Decimal
    price: Decimal | None
    price_date: date | None
    market_value: Decimal | None
    unrealized_gain: Decimal | None
    stale: bool


@dataclass(frozen=True, slots=True)
class PortfolioValue:
    as_of: date
    market_value: Decimal       # priced positions only
    cost_basis: Decimal         # every position
    unrealized_gain: Decimal    # priced positions only, each against its own cost
    positions: int
    unpriced: int
    stale: int


def value_position(position: Position, point: PricePoint | None, as_of: date) -> PositionValue:
    """Value one position on `as_of`, carrying an earlier price forward.

    With no price, the position is still returned, with its quantity and
    cost: a missing price must never make a holding disappear.
    """
    if point is None:
        return PositionValue(
            account_id=position.account_id,
            instrument_id=position.instrument_id,
            quantity=position.quantity,
            cost_basis=position.cost_basis,
            price=None,
            price_date=None,
            market_value=None,
            unrealized_gain=None,
            stale=False,
        )
    if point.price_date > as_of:
        raise ValueError(
            f"a price dated {point.price_date} is after the valuation date {as_of}"
        )
    market_value = money(position.quantity * point.close)
    return PositionValue(
        account_id=position.account_id,
        instrument_id=position.instrument_id,
        quantity=position.quantity,
        cost_basis=position.cost_basis,
        price=point.close,
        price_date=point.price_date,
        market_value=market_value,
        unrealized_gain=market_value - position.cost_basis,
        stale=(as_of - point.price_date).days > STALE_AFTER_DAYS,
    )


def value_positions(
    positions: Iterable[Position], lookup: PriceLookup, as_of: date
) -> tuple[PositionValue, ...]:
    return tuple(value_position(p, lookup(p.instrument_id, as_of), as_of) for p in positions)


def summarize(values: Iterable[PositionValue], as_of: date) -> PortfolioValue:
    """Totals across positions.

    When anything is unpriced, market_value - cost_basis is NOT the gain:
    the cost includes holdings the market value leaves out. Use
    unrealized_gain, which pairs each priced holding with its own cost.
    """
    values = tuple(values)
    priced = [v for v in values if v.market_value is not None]
    return PortfolioValue(
        as_of=as_of,
        market_value=money(sum((v.market_value for v in priced), ZERO)),
        cost_basis=money(sum((v.cost_basis for v in values), ZERO)),
        unrealized_gain=money(sum((v.unrealized_gain for v in priced), ZERO)),
        positions=len(values),
        unpriced=len(values) - len(priced),
        stale=sum(1 for v in values if v.stale),
    )
```

- [ ] **Step 4: Run the tests**

Run: `.venv/bin/pytest backend/tests/domain/test_valuation.py -v`
Expected: all 13 tests PASS

Run: `.venv/bin/pytest backend/tests -q`
Expected: the full suite passes.

- [ ] **Step 5: Commit**

```bash
git add backend/src/ledger/domain/valuation.py backend/tests/domain/test_valuation.py
git commit -m "$(cat <<'MSG'
Add valuation as pure domain logic

Positions are valued at quantity x the latest price on or before the
date, against the replay's remaining cost basis. An older price is
carried forward with its date, and flagged stale beyond 5 days. A
missing price keeps the holding, with nulls for its value. A price
dated after the valuation date is refused.

One test guards the as-traded constraint directly: a pre-bonus holding
valued at NSE's close, shown to be halved by Yahoo's adjusted close.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
MSG
)"
```

---

### Task 10: The daily valuation series, and the valuation commands

**Files:**
- Create: `backend/src/ledger/models/daily_valuation.py`
- Modify: `backend/src/ledger/models/__init__.py`
- Create: `backend/alembic/versions/d3b2e4f5a6c7_daily_valuations.py`
- Create: `backend/src/ledger/services/valuation.py`
- Modify: `backend/src/ledger/cli.py` (replace `positions`; add `valuations rebuild`)
- Modify: `backend/tests/conftest.py` (add `daily_valuations` to `TABLES`)
- Modify: `scripts/seed_demo.py`
- Modify: `README.md`
- Test: `backend/tests/services/test_valuation.py`

**Interfaces:**
- Consumes: `value_positions`, `summarize`, `PricePoint`, `PositionValue` (Task 9); `PriceRepository`, `StoredPrice` (Task 2); `RecomputeService.ledger_events()` and `replay(events, as_of=...)` (Phase 1); `today_in_india` (Task 4).
- Produces:
  - `ledger.models.DailyValuation` (table `daily_valuations`)
  - `ledger.services.valuation.PriceIndex(prices: Iterable[StoredPrice])` with `.lookup(instrument_id, on) -> PricePoint | None`
  - `ledger.services.valuation.DailyRebuildReport(start: date | None, end: date, days: int, rows: int)`
  - `ValuationService(session)` with `.value_as_of(as_of: date) -> tuple[PositionValue, ...]` and `.rebuild_daily(*, end: date, start: date | None = None) -> DailyRebuildReport`. Task 11 adds `.series()`.
  - CLI: `ledger positions [--as-of YYYY-MM-DD]` and `ledger valuations rebuild [--from ...] [--to ...]`

**`daily_valuations` is derived state**, like `tax_lots`: one row per position per calendar day, rebuilt from the ledger and the price store at any time. `rebuild_daily` replaces exactly the rows in its date range and nothing outside it. It includes weekends, carrying Friday's price, so the series has no gaps for Phase 3's return calculations to trip over. `start` defaults to the ledger's first trade date.

**Rebuilding holds the prices in memory.** Valuing each day of five years would otherwise cost one query per position per day. `PriceIndex` loads every relevant price once and answers each lookup with a binary search. Its test checks it against `PriceRepository.latest_on_or_before` on every date in a range, so the two can never disagree.

**Tests read `daily_valuations` by column, never as ORM entities.** The rebuild writes with a Core-style bulk delete and insert, which bypass the identity map, and sessions use `expire_on_commit=False`. So an entity read before a rebuild would come back unchanged after it — the same trap Task 2 describes for prices.

- [ ] **Step 1: Write the failing tests**

`backend/tests/services/test_valuation.py`:
```python
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from typer.testing import CliRunner

from ledger import cli
from ledger.domain.enums import TxnType
from ledger.domain.valuation import PricePoint
from ledger.models import DailyValuation, Instrument
from ledger.repositories.prices import PriceRepository
from ledger.services.ledger_service import LedgerService
from ledger.services.valuation import PriceIndex, ValuationService

THURSDAY, FRIDAY, SATURDAY, SUNDAY = (date(2026, 9, d) for d in (17, 18, 19, 20))


def book(session, txn_type, day, qty, px, instrument_id="HDFCBANK"):
    LedgerService(session).book(
        account_id="ACC1", instrument_id=instrument_id, txn_type=txn_type,
        trade_date=day, quantity=Decimal(qty), price=Decimal(px),
    )


def price(session, day, close, instrument_id="HDFCBANK"):
    PriceRepository(session).upsert(instrument_id, day, Decimal(close), "nse-udiff")


def rows(session):
    """By column, not entity: see the task notes on the identity map."""
    return session.execute(
        select(DailyValuation.valuation_date, DailyValuation.instrument_id,
               DailyValuation.price_date, DailyValuation.market_value,
               DailyValuation.cost_basis)
        .order_by(DailyValuation.valuation_date, DailyValuation.instrument_id)
    ).all()


def test_the_in_memory_index_agrees_with_the_database_on_every_date(seeded):
    for day, close in ((10, "700.00"), (11, "705.00"), (15, "713.00"), (18, "731.00")):
        price(seeded, date(2026, 9, day), close)
    seeded.commit()
    repo = PriceRepository(seeded)
    index = PriceIndex(repo.up_to(["HDFCBANK"], date(2026, 9, 30)))

    for n in range(25):
        day = date(2026, 9, 5) + timedelta(days=n)
        stored = repo.latest_on_or_before("HDFCBANK", day)
        expected = None if stored is None else PricePoint(stored.price_date, stored.close)
        assert index.lookup("HDFCBANK", day) == expected, day
    assert index.lookup("UNKNOWN", FRIDAY) is None


def test_value_as_of_values_the_ledger_at_the_latest_as_traded_price(seeded):
    book(seeded, TxnType.BUY, date(2026, 9, 1), "100", "700.00")
    price(seeded, FRIDAY, "731.00")
    seeded.commit()

    [v] = ValuationService(seeded).value_as_of(SUNDAY)

    assert v.price_date == FRIDAY
    assert v.market_value == Decimal("73100.00")
    assert v.cost_basis == Decimal("70000.00")
    assert v.unrealized_gain == Decimal("3100.00")


def test_value_as_of_replays_the_ledger_as_of_that_date(seeded):
    book(seeded, TxnType.BUY, date(2026, 9, 1), "100", "700.00")
    book(seeded, TxnType.SELL, SATURDAY, "40", "735.00")
    price(seeded, FRIDAY, "731.00")
    seeded.commit()
    svc = ValuationService(seeded)

    assert svc.value_as_of(FRIDAY)[0].quantity == Decimal("100.0000")
    assert svc.value_as_of(SUNDAY)[0].quantity == Decimal("60.0000")


def test_rebuild_writes_every_calendar_day_carrying_fridays_price_over_the_weekend(seeded):
    book(seeded, TxnType.BUY, THURSDAY, "100", "700.00")
    price(seeded, THURSDAY, "713.00")
    price(seeded, FRIDAY, "731.00")
    seeded.commit()

    report = ValuationService(seeded).rebuild_daily(start=THURSDAY, end=SUNDAY)
    seeded.commit()

    assert (report.days, report.rows) == (4, 4)
    assert [(r.valuation_date, r.price_date, r.market_value) for r in rows(seeded)] == [
        (THURSDAY, THURSDAY, Decimal("71300.00")),
        (FRIDAY, FRIDAY, Decimal("73100.00")),
        (SATURDAY, FRIDAY, Decimal("73100.00")),
        (SUNDAY, FRIDAY, Decimal("73100.00")),
    ]


def test_rebuild_replaces_its_range_and_nothing_outside_it(seeded):
    book(seeded, TxnType.BUY, THURSDAY, "100", "700.00")
    price(seeded, THURSDAY, "713.00")
    price(seeded, FRIDAY, "731.00")
    seeded.commit()
    svc = ValuationService(seeded)
    svc.rebuild_daily(start=THURSDAY, end=SUNDAY)
    seeded.commit()

    price(seeded, SATURDAY, "740.00")    # e.g. a special Saturday session, fetched later
    seeded.commit()
    svc.rebuild_daily(start=SATURDAY, end=SUNDAY)
    seeded.commit()

    assert [(r.valuation_date, r.market_value) for r in rows(seeded)] == [
        (THURSDAY, Decimal("71300.00")),
        (FRIDAY, Decimal("73100.00")),
        (SATURDAY, Decimal("74000.00")),
        (SUNDAY, Decimal("74000.00")),
    ]


def test_rebuild_keeps_an_unpriced_holding_with_its_cost(seeded):
    seeded.add(Instrument(id="INFY", isin="INE009A01021", name="Infosys", asset_class="EQUITY",
                          valuation_method="MARKET_PRICE", currency="INR"))
    seeded.commit()
    book(seeded, TxnType.BUY, FRIDAY, "10", "1000.00", instrument_id="INFY")
    seeded.commit()

    ValuationService(seeded).rebuild_daily(start=FRIDAY, end=FRIDAY)
    seeded.commit()

    [row] = rows(seeded)
    assert row.instrument_id == "INFY"
    assert row.market_value is None
    assert row.cost_basis == Decimal("10000.00")


def test_rebuild_writes_nothing_for_days_before_the_first_trade(seeded):
    book(seeded, TxnType.BUY, THURSDAY, "100", "700.00")
    seeded.commit()

    report = ValuationService(seeded).rebuild_daily(start=date(2026, 9, 15), end=FRIDAY)

    assert (report.days, report.rows) == (4, 2)


def test_rebuild_starts_at_the_first_trade_by_default(seeded):
    book(seeded, TxnType.BUY, THURSDAY, "100", "700.00")
    seeded.commit()

    report = ValuationService(seeded).rebuild_daily(end=SUNDAY)

    assert report.start == THURSDAY
    assert report.days == 4


def test_rebuild_of_an_empty_ledger_writes_nothing(seeded):
    report = ValuationService(seeded).rebuild_daily(end=SUNDAY)

    assert (report.start, report.days, report.rows) == (None, 0, 0)


def test_positions_prints_market_value_on_the_requested_date(seeded):
    book(seeded, TxnType.BUY, date(2026, 9, 1), "100", "700.00")
    price(seeded, FRIDAY, "731.00")
    seeded.commit()

    result = CliRunner().invoke(cli.app, ["positions", "--as-of", "2026-09-20"])

    assert result.exit_code == 0, result.output
    assert "value=      73100.00" in result.output
    assert "on=2026-09-18" in result.output
    assert result.output.splitlines()[-1].startswith("total")


def test_valuations_rebuild_reports_what_it_wrote(seeded):
    book(seeded, TxnType.BUY, THURSDAY, "100", "700.00")
    seeded.commit()

    result = CliRunner().invoke(cli.app, ["valuations", "rebuild", "--from", "2026-09-17", "--to", "2026-09-20"])

    assert result.exit_code == 0, result.output
    assert "days=4 rows=4" in result.output
    assert len(rows(seeded)) == 4
```

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/pytest backend/tests/services/test_valuation.py -v`
Expected: FAIL with `ImportError: cannot import name 'DailyValuation' from 'ledger.models'`

- [ ] **Step 3: Add the model and migration**

`backend/src/ledger/models/daily_valuation.py`:
```python
from datetime import date

from sqlalchemy import Date, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from ledger.models.base import Base, Money, Quantity
from ledger.models.base import Price as PriceNumeric


class DailyValuation(Base):
    """One position's value on one calendar day.

    Derived state, like tax_lots: dropped and rebuilt from the ledger and the
    price store by `ledger valuations rebuild`. Never edit it by hand.
    """

    __tablename__ = "daily_valuations"

    valuation_date: Mapped[date] = mapped_column(Date, primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"), primary_key=True)
    quantity: Mapped[object] = mapped_column(Quantity)
    # Null when there is no price on or before the date; the row still exists.
    price: Mapped[object | None] = mapped_column(PriceNumeric, nullable=True)
    price_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    market_value: Mapped[object | None] = mapped_column(Money, nullable=True)
    # The REMAINING cost, from the replay.
    cost_basis: Mapped[object] = mapped_column(Money)
    unrealized_gain: Mapped[object | None] = mapped_column(Money, nullable=True)
```

In `backend/src/ledger/models/__init__.py`, add the import and `"DailyValuation"` to `__all__`:
```python
from ledger.models.daily_valuation import DailyValuation
```

`backend/alembic/versions/d3b2e4f5a6c7_daily_valuations.py`:
```python
"""daily valuations

Revision ID: d3b2e4f5a6c7
Revises: c2a1d3e4f5b6
Create Date: 2026-09-23 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d3b2e4f5a6c7"
down_revision: Union[str, Sequence[str], None] = "c2a1d3e4f5b6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "daily_valuations",
        sa.Column("valuation_date", sa.Date(), primary_key=True),
        sa.Column("account_id", sa.String(36), sa.ForeignKey("accounts.id"), primary_key=True),
        sa.Column("instrument_id", sa.String(36), sa.ForeignKey("instruments.id"),
                  primary_key=True),
        sa.Column("quantity", sa.Numeric(20, 4), nullable=False),
        sa.Column("price", sa.Numeric(18, 4), nullable=True),
        sa.Column("price_date", sa.Date(), nullable=True),
        sa.Column("market_value", sa.Numeric(18, 2), nullable=True),
        sa.Column("cost_basis", sa.Numeric(18, 2), nullable=False),
        sa.Column("unrealized_gain", sa.Numeric(18, 2), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("daily_valuations")
```

In `backend/tests/conftest.py`, add `"daily_valuations"` as the first entry of `TABLES`.

- [ ] **Step 4: Implement the service**

`backend/src/ledger/services/valuation.py`:
```python
"""Value the portfolio on a date, and materialise the daily series."""

from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import delete, insert
from sqlalchemy.orm import Session

from ledger.domain.replay import replay
from ledger.domain.valuation import PositionValue, PricePoint, value_positions
from ledger.models import DailyValuation
from ledger.repositories.prices import PriceRepository, StoredPrice
from ledger.services.recompute import RecomputeService


class PriceIndex:
    """Every price for a set of instruments, held in memory.

    Valuing each day of a five-year range would otherwise cost one query per
    position per day. Lookups are a binary search over each instrument's
    sorted dates.
    """

    def __init__(self, prices: Iterable[StoredPrice]) -> None:
        self._dates: dict[str, list[date]] = {}
        self._closes: dict[str, list[Decimal]] = {}
        for p in sorted(prices, key=lambda p: (p.instrument_id, p.price_date)):
            self._dates.setdefault(p.instrument_id, []).append(p.price_date)
            self._closes.setdefault(p.instrument_id, []).append(p.close)

    def lookup(self, instrument_id: str, on: date) -> PricePoint | None:
        dates = self._dates.get(instrument_id)
        if not dates:
            return None
        i = bisect_right(dates, on)
        if i == 0:
            return None
        return PricePoint(dates[i - 1], self._closes[instrument_id][i - 1])


@dataclass(frozen=True, slots=True)
class DailyRebuildReport:
    start: date | None
    end: date
    days: int
    rows: int


class ValuationService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.prices = PriceRepository(session)

    def _events(self):
        return RecomputeService(self.session).ledger_events()

    def _latest(self, instrument_id: str, on: date) -> PricePoint | None:
        stored = self.prices.latest_on_or_before(instrument_id, on)
        return None if stored is None else PricePoint(stored.price_date, stored.close)

    def value_as_of(self, as_of: date) -> tuple[PositionValue, ...]:
        """Every open position on `as_of`, at the latest price on or before it."""
        positions = replay(self._events(), as_of=as_of).positions
        return value_positions(positions, self._latest, as_of)

    def rebuild_daily(self, *, end: date, start: date | None = None) -> DailyRebuildReport:
        """Replace daily_valuations for every calendar day in [start, end].

        `start` defaults to the ledger's first trade date. Rows outside the
        range are left alone. The caller commits.
        """
        events = self._events()
        if start is None:
            if not events:
                return DailyRebuildReport(None, end, 0, 0)
            start = min(e.trade_date for e in events)
        if start > end:
            raise ValueError(f"rebuild start {start} is after its end {end}")

        self.session.execute(
            delete(DailyValuation).where(DailyValuation.valuation_date.between(start, end))
        )
        index = PriceIndex(self.prices.up_to({e.instrument_id for e in events}, end))

        rows: list[dict] = []
        days = (end - start).days + 1
        for n in range(days):
            day = start + timedelta(days=n)
            for v in value_positions(replay(events, as_of=day).positions, index.lookup, day):
                rows.append({
                    "valuation_date": day,
                    "account_id": v.account_id,
                    "instrument_id": v.instrument_id,
                    "quantity": v.quantity,
                    "price": v.price,
                    "price_date": v.price_date,
                    "market_value": v.market_value,
                    "cost_basis": v.cost_basis,
                    "unrealized_gain": v.unrealized_gain,
                })
        if rows:
            self.session.execute(insert(DailyValuation), rows)
        return DailyRebuildReport(start, end, days, len(rows))
```

Replaying the whole ledger once per day is quadratic in principle, but a personal ledger holds hundreds of events, not millions: five years is about 1,800 replays of a few hundred events, a matter of seconds. An incremental replay would be faster, and is not worth its complexity yet.

- [ ] **Step 5: Replace `positions`, and add `valuations rebuild`**

In `backend/src/ledger/cli.py`:

1. In the import block, remove `from ledger.domain.replay import replay`, and add:
```python
from ledger.domain.valuation import PositionValue, summarize
from ledger.services.valuation import ValuationService
```

2. Below the `prices_app` lines, add:
```python
valuations_app = typer.Typer(help="The materialised daily valuation series.")
app.add_typer(valuations_app, name="valuations")
```

3. Replace the whole `positions` command with:
```python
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
        f"gain={total.unrealized_gain:>12} unpriced={total.unpriced} stale={total.stale}"
    )


def _dash(value: object) -> str:
    return "-" if value is None else str(value)


def _position_line(v: PositionValue) -> str:
    return (
        f"{v.account_id:10} {v.instrument_id:14} qty={v.quantity:>14} "
        f"cost={v.cost_basis:>14} price={_dash(v.price):>12} on={_dash(v.price_date):>10} "
        f"value={_dash(v.market_value):>14} gain={_dash(v.unrealized_gain):>12}"
        + ("  STALE" if v.stale else "")
    )
```

4. Add, above `if __name__ == "__main__":`:
```python
@valuations_app.command("rebuild")
def valuations_rebuild(
    start: datetime | None = typer.Option(None, "--from", formats=_DATE, help="First day [first trade]"),
    end: datetime | None = typer.Option(None, "--to", formats=_DATE, help="Last day [today]"),
) -> None:
    """Recompute daily_valuations from the ledger and the price store."""
    with SessionLocal() as session:
        report = ValuationService(session).rebuild_daily(
            start=start.date() if start else None,
            end=end.date() if end else today_in_india(),
        )
        session.commit()
    span = f" from {report.start} to {report.end}" if report.start else ""
    typer.echo(f"days={report.days} rows={report.rows}{span}")
```

- [ ] **Step 6: Run the tests**

Run: `.venv/bin/pytest backend/tests/services/test_valuation.py -v`
Expected: all 11 tests PASS

Run: `.venv/bin/pytest backend/tests -q`
Expected: the full suite passes, including `test_no_float_columns.py` over the new table.

- [ ] **Step 7: Give the demo a fund and a benchmark, and stop it stranding the fetch log**

In `scripts/seed_demo.py`:

1. Replace the `TABLES` constant with:
```python
# price_fetch_log has no foreign key, so CASCADE would not reach it. Left
# behind, it would tell backfill every day was already fetched while the
# prices themselves had been truncated with the instruments, and backfill
# would never fetch them again.
TABLES = (
    "daily_valuations, prices, price_fetch_log, "
    "lot_consumptions, tax_lots, transactions, "
    "corporate_actions, instruments, accounts"
)
```

2. Add two entries to the end of the `session.add_all([...])` instrument list:
```python
                Instrument(
                    id="HDFCFLEXI",
                    isin="INF179K01UT0",
                    amfi_scheme_code="118955",
                    name="HDFC Flexi Cap Fund - Direct Growth",
                    asset_class="EQUITY",
                    sub_class="FLEXI_CAP",
                    valuation_method="MARKET_PRICE",
                    currency="INR",
                ),
                # A benchmark: priced, but never held. It exists to carry a
                # price series for Phase 3 to compare returns against.
                Instrument(
                    id="NIFTY50",
                    symbol="^NSEI",
                    exchange="INDEX",
                    name="NIFTY 50",
                    asset_class="EQUITY",
                    valuation_method="MARKET_PRICE",
                    currency="INR",
                ),
```

3. Directly before the `# A mistake, and its correction.` comment, add:
```python
        # A mutual fund, bought in fractional units as funds allot them.
        svc.book(
            account_id="ZERODHA", instrument_id="HDFCFLEXI", txn_type=TxnType.BUY,
            trade_date=date(2024, 1, 15), quantity=Decimal("65.4321"),
            price=Decimal("1528.1150"), notes="lump sum into a flexi-cap fund",
        )
        session.commit()
```

4. In the module docstring's bullet list, add:
```
  * a mutual fund held in fractional units, and a benchmark index that is
    priced but never held
```

Run:
```bash
.venv/bin/alembic upgrade head
.venv/bin/python scripts/seed_demo.py
.venv/bin/ledger positions
```
Expected: `alembic current` is `d3b2e4f5a6c7`; the seed prints `seeded: lots=4 consumptions=2 positions=3`; and `positions` prints three rows, for HDFCBANK, HDFCFLEXI and INFY, each with `price=-` because no prices have been fetched, then a `total` line with `unpriced=3`.

- [ ] **Step 8: Update the README**

In `README.md`:

1. Replace the paragraph `Phase 1 has no prices, no returns and no tax engine yet. Those are Phases 2–4.` with:
```markdown
Phase 2a adds market prices. Every equity, ETF and mutual fund can be valued
on any date, from free public sources. There are no returns and no tax engine
yet; those are Phases 3 and 4.
```

2. In "Start from cold", add this line directly after the `seed_demo.py` line:
```bash
.venv/bin/ledger prices fetch     # needs internet; the last week of prices
```

3. Insert this new section directly before `## The demo data`:
````markdown
## Market prices

```bash
.venv/bin/ledger prices fetch                        # the last week, from every source
.venv/bin/ledger prices backfill --from 2021-03-01   # history; resumable
.venv/bin/ledger valuations rebuild                  # the daily series, from the first trade
.venv/bin/ledger positions --as-of 2025-03-31        # holdings at market value on a date
```

| Holding | Priced from | Needs on the instrument |
|---|---|---|
| NSE equity, ETF or SGB | NSE bhavcopy, as traded | `exchange = "NSE"` and an `isin` |
| Mutual fund | AMFI (latest NAV), mfapi.in (history) | `amfi_scheme_code` |
| Benchmark index | Yahoo Finance | `exchange = "INDEX"` and a `symbol`, such as `^NSEI` |

**Prices are stored as traded, never adjusted** for later splits or bonuses.
The ledger already applies those to quantity, so an adjusted price would count
each one twice and halve every earlier valuation. That is why Yahoo, whose
equity prices are adjusted, is used only for indices.

**Backfill is slow, and safe to interrupt.** It downloads one bhavcopy per
calendar day, pausing between requests, so five years takes around half an
hour. The fetch log records each day as it completes; a re-run skips those and
retries any that failed.

Both commands end by naming any holding they could not price. *No price
source* means the instrument lacks a field from the table above. *No price
found* means its source answered, but not for it: check the ISIN or scheme
code.

`positions` marks a price older than 5 days as `STALE`. A holding with no
price still appears, with its cost and a dash for its value.

After adding an instrument, backfill its dates with `--force`. The fetch log
is kept per day, not per instrument, so a plain backfill would skip days
already fetched for other holdings.

Re-running `seed_demo.py` erases fetched prices with everything else.
````

4. In the demo data table, add two rows at the end:
```markdown
| HDFC Flexi Cap Fund: 65.4321 units | a mutual fund, in fractional units |
| NIFTY 50 | a benchmark: priced, never held |
```

5. Replace the paragraph that begins "After seeding, `ledger positions` shows:", its code block, and the paragraph after it with:
```markdown
After seeding, and before any prices are fetched, `ledger positions` shows
each holding at cost, with a dash for its value:
```
followed by a code block containing the exact output you saw in Step 7, and then:
```markdown
420 HDFC Bank bought and 300 sold leaves 120. Infosys is 300 units after the
split, at the same total cost as the 150 units bought — a split changes how
many units you hold, never what you paid. Run `ledger prices fetch` and the
dashes fill in.
```

6. In "Where things live", add these lines to the tree, under `backend/src/ledger/`:
```
  clock.py       the one place the application reads the clock
  pricing/       price-source adapters: NSE, AMFI, mfapi, Yahoo (indices only)
```
and change `services/      booking, corrections, recompute` to:
```
  services/      booking, corrections, recompute, prices, valuation
```

- [ ] **Step 9: Commit**

```bash
git add backend/src/ledger/models/ backend/alembic/versions/d3b2e4f5a6c7_daily_valuations.py \
        backend/src/ledger/services/valuation.py backend/src/ledger/cli.py \
        backend/tests/ scripts/seed_demo.py README.md
git commit -m "$(cat <<'MSG'
Materialise the daily valuation series

daily_valuations holds one row per position per calendar day, derived
from the ledger and the price store, and rebuilt by range. Weekends
carry Friday's price, so the series has no gaps. Prices are held in an
in-memory index for the rebuild, checked against the repository on
every date so the two cannot disagree.

ledger positions now values holdings at market on any date. The demo
gains a mutual fund and a benchmark, and the seed script now clears the
fetch log too: it has no foreign key, so it survived the cascade and
would have told backfill that truncated prices were already fetched.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
MSG
)"
```

---

### Task 11: The API — positions at market, the series, price history, instruments

**Files:**
- Modify: `backend/src/ledger/api/schemas.py`
- Modify: `backend/src/ledger/api/deps.py` (add `date_window`)
- Modify: `backend/src/ledger/services/valuation.py` (add `SeriesPoint` and `ValuationService.series`)
- Create: `backend/src/ledger/api/routers/positions.py`
- Create: `backend/src/ledger/api/routers/valuations.py`
- Create: `backend/src/ledger/api/routers/prices.py`
- Modify: `backend/src/ledger/api/routers/instruments.py` (add the list endpoint)
- Modify: `backend/src/ledger/api/app.py`
- Modify: `README.md`
- Test: `backend/tests/api/test_market_api.py`

**Interfaces:**
- Consumes: `ValuationService.value_as_of` and `.rebuild_daily` (Task 10); `PositionValue` (Task 9); `PriceRepository.history` (Task 2); `InstrumentRepository.list_all` (Task 2); `today_in_india` (Task 4); `DailyValuation` (Task 10).
- Produces:

| Endpoint | Returns |
|---|---|
| `GET /instruments` | every instrument, ordered by name, now including `exchange` and `amfi_scheme_code` |
| `GET /positions?as_of=YYYY-MM-DD` | each open position: quantity, remaining cost basis, price, price date, market value, unrealized gain, `stale`. `as_of` defaults to today in India. |
| `GET /valuations?from=&to=` | one row per date, summed across every account and instrument, from `daily_valuations` |
| `GET /prices/{instrument_id}?from=&to=` | an instrument's price history; 404 for an unknown instrument |

For `/valuations` and `/prices`, `to` defaults to today in India and `from` to 365 days before `to`. A `from` after `to` is a 422. `from` is a Python keyword, so the parameters are declared as `start` and `end` with `Query(alias="from")` and `Query(alias="to")`.

**The routers settle "today", not the domain.** Each router computes the default date at the edge and passes it in, as the spec requires, so the valuation never reads a clock.

**Money crosses the wire as a quoted string, and a missing value as JSON `null`.** The Phase 1 rule applies unchanged. The new wrinkle is optional money: an unpriced position's `market_value` must serialise as `null`, never as `"None"` or `"0"`, because a zero would read as a holding that is worth nothing. The tests assert the raw wire text, as Phase 1's do, since a parsed body cannot tell `"73100.00"` from `73100.00`.

In `/valuations`, `market_value` and `unrealized_gain` sum only priced rows, `cost_basis` sums every row, and `unpriced` counts the difference. This matches `summarize` in Task 9.

- [ ] **Step 1: Write the failing tests**

`backend/tests/api/test_market_api.py`:
```python
import re
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from ledger.api.app import create_app
from ledger.api.routers import positions as positions_router
from ledger.domain.enums import TxnType
from ledger.models import Instrument
from ledger.repositories.prices import PriceRepository
from ledger.services.ledger_service import LedgerService
from ledger.services.valuation import ValuationService

THURSDAY, FRIDAY = date(2026, 9, 17), date(2026, 9, 18)


@pytest.fixture
def market(seeded):
    """HDFCBANK: 100 bought at 700.00. INFY: 10 at 1000.00, priced from Friday only."""
    seeded.add(Instrument(id="INFY", isin="INE009A01021", symbol="INFY", exchange="NSE",
                          name="Infosys", asset_class="EQUITY",
                          valuation_method="MARKET_PRICE", currency="INR"))
    seeded.commit()
    svc = LedgerService(seeded)
    for instrument_id, qty, px in (("HDFCBANK", "100", "700.00"), ("INFY", "10", "1000.00")):
        svc.book(account_id="ACC1", instrument_id=instrument_id, txn_type=TxnType.BUY,
                 trade_date=date(2026, 9, 1), quantity=Decimal(qty), price=Decimal(px))
    prices = PriceRepository(seeded)
    prices.upsert("HDFCBANK", THURSDAY, Decimal("713.00"), "nse-udiff")
    prices.upsert("HDFCBANK", FRIDAY, Decimal("731.00"), "nse-udiff")
    prices.upsert("INFY", FRIDAY, Decimal("1051.40"), "nse-udiff")
    seeded.commit()
    return seeded


@pytest.fixture
def client(market):
    return TestClient(create_app())


def on_the_wire(text, field, token):
    """`field` appears in the raw JSON with exactly this token as its value."""
    return re.search(rf'"{field}":\s*{re.escape(token)}\s*[,}}]', text) is not None


def by_instrument(body):
    return {row["instrument_id"]: row for row in body}


def test_instruments_are_listed_by_name_with_their_price_routing_fields(client):
    r = client.get("/instruments")

    assert r.status_code == 200
    body = r.json()
    assert [i["name"] for i in body] == ["HDFC Bank", "Infosys"]
    assert body[1]["exchange"] == "NSE"
    assert body[1]["amfi_scheme_code"] is None


def test_positions_are_valued_at_market_on_the_requested_date(client):
    r = client.get("/positions", params={"as_of": "2026-09-18"})

    assert r.status_code == 200
    hdfc = by_instrument(r.json())["HDFCBANK"]
    assert hdfc["price_date"] == "2026-09-18"
    assert hdfc["stale"] is False
    for field, token in (
        ("quantity", '"100.0000"'),
        ("cost_basis", '"70000.00"'),
        ("price", '"731.0000"'),
        ("market_value", '"73100.00"'),
        ("unrealized_gain", '"3100.00"'),
    ):
        assert on_the_wire(r.text, field, token), field


def test_an_unpriced_position_is_returned_with_null_not_zero(client):
    """On Thursday INFY has no price yet. A 0 would read as worthless."""
    r = client.get("/positions", params={"as_of": "2026-09-17"})

    infy = by_instrument(r.json())["INFY"]
    assert infy["cost_basis"] == "10000.00"
    assert infy["price"] is None
    assert infy["market_value"] is None
    assert infy["unrealized_gain"] is None
    assert '"market_value":null' in r.text.replace(" ", "")


def test_positions_default_to_today_in_india(client, monkeypatch):
    monkeypatch.setattr(positions_router, "today_in_india", lambda: date(2026, 9, 25))

    hdfc = by_instrument(client.get("/positions").json())["HDFCBANK"]

    assert hdfc["price_date"] == "2026-09-18"
    assert hdfc["stale"] is True        # 7 days old on the 25th


def test_the_valuation_series_sums_every_position_per_day(client, market):
    ValuationService(market).rebuild_daily(start=THURSDAY, end=FRIDAY)
    market.commit()

    r = client.get("/valuations", params={"from": "2026-09-17", "to": "2026-09-18"})

    assert r.status_code == 200
    thursday, friday = r.json()
    assert thursday == {
        "valuation_date": "2026-09-17", "market_value": "71300.00", "cost_basis": "80000.00",
        "unrealized_gain": "1300.00", "positions": 2, "unpriced": 1,
    }
    assert friday == {
        "valuation_date": "2026-09-18", "market_value": "83614.00", "cost_basis": "80000.00",
        "unrealized_gain": "3614.00", "positions": 2, "unpriced": 0,
    }
    assert on_the_wire(r.text, "market_value", '"83614.00"')


def test_price_history_is_returned_for_the_range(client):
    r = client.get("/prices/HDFCBANK", params={"from": "2026-09-18", "to": "2026-09-30"})

    assert r.status_code == 200
    assert r.json() == [{"price_date": "2026-09-18", "close": "731.0000", "source": "nse-udiff"}]
    assert on_the_wire(r.text, "close", '"731.0000"')


def test_price_history_for_an_unknown_instrument_is_404(client):
    assert client.get("/prices/NOPE").status_code == 404


@pytest.mark.parametrize("path", ["/valuations", "/prices/HDFCBANK"])
def test_a_range_that_ends_before_it_starts_is_rejected(client, path):
    r = client.get(path, params={"from": "2026-09-18", "to": "2026-09-17"})

    assert r.status_code == 422
```

The friday totals: HDFC Bank 100 × 731.00 = 73,100.00 plus Infosys 10 × 1,051.40 = 10,514.00, making 83,614.00, against a cost of 70,000.00 + 10,000.00. On Thursday Infosys has no price, so it adds its cost but no value, and is counted as unpriced.

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/pytest backend/tests/api/test_market_api.py -v`
Expected: FAIL with `ImportError: cannot import name 'positions' from 'ledger.api.routers'`

- [ ] **Step 3: Add the schemas**

In `backend/src/ledger/api/schemas.py`, add two fields to `InstrumentOut`, after `symbol`:
```python
    exchange: str | None
    amfi_scheme_code: str | None
```

Then append to the end of the file:
```python


class PositionValueOut(BaseModel):
    account_id: str
    instrument_id: str
    quantity: Decimal
    cost_basis: Decimal
    price: Decimal | None
    price_date: date | None
    market_value: Decimal | None
    unrealized_gain: Decimal | None
    stale: bool

    @field_serializer("quantity", "cost_basis")
    def _decimal_as_string(self, v: Decimal) -> str:
        return str(v)

    # A missing price stays JSON null. It must never become "0", which
    # would read as a holding worth nothing, nor the string "None".
    @field_serializer("price", "market_value", "unrealized_gain")
    def _optional_decimal_as_string(self, v: Decimal | None) -> str | None:
        return None if v is None else str(v)


class ValuationPointOut(BaseModel):
    valuation_date: date
    market_value: Decimal
    cost_basis: Decimal
    unrealized_gain: Decimal
    positions: int
    unpriced: int

    @field_serializer("market_value", "cost_basis", "unrealized_gain")
    def _decimal_as_string(self, v: Decimal) -> str:
        return str(v)


class PriceOut(BaseModel):
    price_date: date
    close: Decimal
    source: str

    @field_serializer("close")
    def _decimal_as_string(self, v: Decimal) -> str:
        return str(v)
```

- [ ] **Step 4: Add the date-window helper**

Replace `backend/src/ledger/api/deps.py` with:
```python
"""Shared FastAPI dependencies.

`get_session` lives here rather than inside a feature router, so the accounts
and instruments routers do not import the transactions module purely for
database plumbing.
"""

from collections.abc import Iterator
from datetime import date, timedelta

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from ledger.clock import today_in_india
from ledger.db import SessionLocal

DEFAULT_WINDOW_DAYS = 365


def get_session() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


def date_window(start: date | None, end: date | None) -> tuple[date, date]:
    """Resolve an optional from/to pair: `to` defaults to today in India,
    `from` to a year before `to`. Today is settled here, at the edge."""
    end = end or today_in_india()
    start = start or end - timedelta(days=DEFAULT_WINDOW_DAYS)
    if start > end:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "`from` must not be after `to`"
        )
    return start, end
```

- [ ] **Step 5: Add the series query**

In `backend/src/ledger/services/valuation.py`, change the `sqlalchemy` import to:
```python
from sqlalchemy import delete, func, insert, select
```
add after the existing imports:
```python
from ledger.domain.money import ZERO, money
```
add this dataclass after `DailyRebuildReport`:
```python
@dataclass(frozen=True, slots=True)
class SeriesPoint:
    """One day's totals across every account and instrument.

    market_value and unrealized_gain cover priced rows only; cost_basis
    covers every row; unpriced counts the difference.
    """

    valuation_date: date
    market_value: Decimal
    cost_basis: Decimal
    unrealized_gain: Decimal
    positions: int
    unpriced: int
```
and add this method to `ValuationService`:
```python
    def series(self, start: date, end: date) -> list[SeriesPoint]:
        """Daily totals from daily_valuations. Run rebuild_daily to refresh it."""
        dv = DailyValuation
        stmt = (
            select(
                dv.valuation_date,
                func.sum(dv.market_value),
                func.sum(dv.cost_basis),
                func.sum(dv.unrealized_gain),
                func.count(),
                func.count().filter(dv.price.is_(None)),
            )
            .where(dv.valuation_date.between(start, end))
            .group_by(dv.valuation_date)
            .order_by(dv.valuation_date)
        )
        # SUM over only-null rows is NULL, hence the `or ZERO`.
        return [
            SeriesPoint(day, money(value or ZERO), money(cost), money(gain or ZERO), count, unpriced)
            for day, value, cost, gain, count, unpriced in self.session.execute(stmt)
        ]
```

- [ ] **Step 6: Add the routers**

`backend/src/ledger/api/routers/positions.py`:
```python
from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ledger.api.deps import get_session
from ledger.api.schemas import PositionValueOut
from ledger.clock import today_in_india
from ledger.services.valuation import ValuationService

router = APIRouter(prefix="/positions", tags=["valuation"])


@router.get("", response_model=list[PositionValueOut])
def list_positions(as_of: date | None = None, session: Session = Depends(get_session)):
    """Every open position at market value on `as_of`, by default today in India."""
    values = ValuationService(session).value_as_of(as_of or today_in_india())
    return [PositionValueOut.model_validate(v, from_attributes=True) for v in values]
```

`backend/src/ledger/api/routers/valuations.py`:
```python
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ledger.api.deps import date_window, get_session
from ledger.api.schemas import ValuationPointOut
from ledger.services.valuation import ValuationService

router = APIRouter(prefix="/valuations", tags=["valuation"])


@router.get("", response_model=list[ValuationPointOut])
def valuation_series(
    start: date | None = Query(None, alias="from"),
    end: date | None = Query(None, alias="to"),
    session: Session = Depends(get_session),
):
    """Daily totals across every holding, from the series `ledger valuations rebuild` writes."""
    start, end = date_window(start, end)
    points = ValuationService(session).series(start, end)
    return [ValuationPointOut.model_validate(p, from_attributes=True) for p in points]
```

`backend/src/ledger/api/routers/prices.py`:
```python
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ledger.api.deps import date_window, get_session
from ledger.api.schemas import PriceOut
from ledger.repositories.instruments import InstrumentRepository
from ledger.repositories.prices import PriceRepository

router = APIRouter(prefix="/prices", tags=["prices"])


@router.get("/{instrument_id}", response_model=list[PriceOut])
def price_history(
    instrument_id: str,
    start: date | None = Query(None, alias="from"),
    end: date | None = Query(None, alias="to"),
    session: Session = Depends(get_session),
):
    """An instrument's as-traded closes or NAVs, oldest first."""
    if InstrumentRepository(session).get(instrument_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "instrument not found")
    start, end = date_window(start, end)
    history = PriceRepository(session).history(instrument_id, start, end)
    return [PriceOut.model_validate(p, from_attributes=True) for p in history]
```

In `backend/src/ledger/api/routers/instruments.py`, add above `get_instrument`:
```python
@router.get("", response_model=list[InstrumentOut])
def list_instruments(session: Session = Depends(get_session)):
    """Every instrument, by name. Phase 1 had only get-by-id, so no picker could be filled."""
    return InstrumentRepository(session).list_all()
```

In `backend/src/ledger/api/app.py`, change the router import to:
```python
from ledger.api.routers import accounts, instruments, positions, prices, transactions, valuations
```
and add after `app.include_router(transactions.router)`:
```python
    app.include_router(positions.router)
    app.include_router(valuations.router)
    app.include_router(prices.router)
```

- [ ] **Step 7: Run the tests**

Run: `.venv/bin/pytest backend/tests/api -v`
Expected: all PASS, including the 9 new tests in `test_market_api.py`

Run: `.venv/bin/pytest backend/tests -q`
Expected: the full suite passes.

- [ ] **Step 8: Document the endpoints**

In `README.md`, under "The interactive API", after the fourth numbered item (the dividend), add:
```markdown
**5. Holdings at market value, on any date.**
`GET /positions?as_of=2025-03-31` values every holding at the latest price on
or before that date, and says how old the price is: `price_date` travels with
`price`, and `stale` is true beyond 5 days. A holding with no price comes back
with `null`s for its value — never `0`, which would read as worthless.

`GET /valuations?from=&to=` is the daily series (run `ledger valuations
rebuild` first), `GET /prices/{id}` is one instrument's price history, and
`GET /instruments` lists everything that can be priced.
```

- [ ] **Step 9: Commit**

```bash
git add backend/src/ledger/api/ backend/src/ledger/services/valuation.py \
        backend/tests/api/test_market_api.py README.md
git commit -m "$(cat <<'MSG'
Expose positions at market, the valuation series and price history

GET /positions values every holding on a date, defaulting to today in
India, settled in the router so the domain never reads a clock.
GET /valuations sums the daily series, GET /prices/{id} returns an
instrument's history, and GET /instruments lists instruments at last.

Money stays a quoted string on the wire, and a missing value stays
null: an unpriced holding must not serialise as 0.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
MSG
)"
```

---

## After the last task

- [ ] Run the whole suite: `.venv/bin/pytest backend/tests -v`. Every test passes.
- [ ] Re-run the Task 1 check: seed the demo, run the suite, and confirm `ledger positions` is unchanged.
- [ ] With network access, run `ledger prices fetch` against the real sources, then `ledger positions`, and confirm each demo holding shows a price from the expected source (`nse-udiff` for the equities, `amfi` for the fund) and that NIFTY 50 has a price history.
