# Phase 1 — Ledger Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the immutable transaction ledger and the pure derivation engine that turns it into tax lots and holdings, so that every later phase computes from one trustworthy source.

**Architecture:** An append-only `Transaction` table is the sole source of truth. A dependency-free domain core (FIFO matching, corporate actions, ledger replay) derives tax lots and positions from those transactions. Corrections are booked as reversing entries, never edits. A `recompute` command rebuilds all derived state from the ledger at any time.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2.0, Alembic, Pydantic v2, Typer, PostgreSQL 16 (Docker Compose), pytest, Hypothesis.

## Global Constraints

Every task's requirements implicitly include this section.

- **Python 3.12+.** The system Python is 3.9 and must not be used.
- **`Decimal` for every monetary and quantity value. `float` is forbidden** anywhere in a monetary path — parsing, arithmetic, storage, or serialization.
- **Rounding is `ROUND_HALF_UP`** everywhere. Never `ROUND_HALF_EVEN` (Python's default).
- **Column precision:** amounts `Numeric(18, 2)`, quantities `Numeric(20, 4)`, prices `Numeric(18, 4)`.
- **The domain core (`src/ledger/domain/`) performs no I/O.** No database, no network, no `datetime.now()`, no config reads. Every input arrives as a function argument.
- **Transactions are append-only.** No `UPDATE` and no `DELETE` on the `transactions` table, ever. Corrections are reversing entries.
- **Tax classification is out of scope for Phase 1.** The FIFO engine records `holding_days`; deciding STCG vs LTCG is Phase 4.
- Postgres runs as the `db` service in `docker-compose.yml`, image `postgres:16-alpine`.
- Docker on this machine runs via Colima, not Docker Desktop. If `docker` is unreachable, run `colima start` first.

---

## File Structure

```
portfolio-manager/
├── docker-compose.yml              # db service (Postgres 16) + api service
├── .env.example                    # committed; .env is not
├── pyproject.toml                  # deps, pytest config, ruff config
├── alembic.ini
└── backend/
    ├── alembic/
    │   ├── env.py
    │   └── versions/
    ├── src/ledger/
    │   ├── config.py               # env-backed settings
    │   ├── db.py                   # engine, session factory
    │   ├── domain/                 # PURE — no I/O, Decimal only
    │   │   ├── money.py            # quantization helpers
    │   │   ├── enums.py            # all domain enumerations
    │   │   ├── fifo.py             # FIFO lot matching
    │   │   ├── corporate_actions.py# split / bonus lot adjustment
    │   │   └── replay.py           # ledger → lots → positions
    │   ├── models/                 # SQLAlchemy ORM, one file per aggregate
    │   │   ├── base.py
    │   │   ├── account.py
    │   │   ├── instrument.py
    │   │   ├── transaction.py
    │   │   ├── tax_lot.py
    │   │   └── corporate_action.py
    │   ├── repositories/
    │   │   ├── accounts.py
    │   │   ├── instruments.py
    │   │   └── transactions.py
    │   ├── services/
    │   │   ├── ledger_service.py   # booking + reversal
    │   │   └── recompute.py        # rebuild derived state
    │   ├── api/
    │   │   ├── app.py
    │   │   ├── schemas.py
    │   │   └── routers/{accounts,instruments,transactions}.py
    │   └── cli.py                  # typer entrypoint
    └── tests/
        ├── conftest.py
        ├── domain/                 # no DB, fast
        ├── repositories/           # real Postgres
        ├── services/
        └── api/
```

Files are split by responsibility, not by technical layer alone: each domain module owns one computation and is independently testable without a database.

---

### Task 1: Project scaffold, Postgres, and a green test run

**Files:**
- Create: `pyproject.toml`, `docker-compose.yml`, `.env.example`, `.gitignore`
- Create: `backend/src/ledger/__init__.py`, `backend/src/ledger/config.py`
- Create: `backend/tests/test_smoke.py`

**Interfaces:**
- Consumes: nothing
- Produces: `ledger.config.Settings` with fields `database_url: str`, `app_env: str`; module-level `settings: Settings`

- [ ] **Step 1: Install Python 3.12 and confirm it**

```bash
brew install python@3.12
/opt/homebrew/bin/python3.12 --version
```

Expected: `Python 3.12.x`

- [ ] **Step 2: Create the project files**

`.gitignore`:
```
.env
.venv/
__pycache__/
*.pyc
.pytest_cache/
.ruff_cache/
backups/
```

`pyproject.toml`:
```toml
[project]
name = "ledger"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
    "fastapi>=0.115",
    "uvicorn[standard]>=0.32",
    "sqlalchemy>=2.0.36",
    "alembic>=1.14",
    "psycopg[binary]>=3.2",
    "pydantic>=2.10",
    "pydantic-settings>=2.7",
    "typer>=0.15",
]

[project.optional-dependencies]
dev = ["pytest>=8.3", "pytest-cov>=6.0", "hypothesis>=6.122", "ruff>=0.8", "httpx>=0.28"]

[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[tool.setuptools.packages.find]
where = ["backend/src"]

[tool.pytest.ini_options]
testpaths = ["backend/tests"]
pythonpath = ["backend/src"]
addopts = "-q"

[tool.ruff]
line-length = 100
target-version = "py312"
```

`.env.example`:
```
APP_ENV=dev
POSTGRES_USER=ledger
POSTGRES_PASSWORD=change-me-locally
POSTGRES_DB=ledger
DATABASE_URL=postgresql+psycopg://ledger:change-me-locally@localhost:5432/ledger
```

`docker-compose.yml`:
```yaml
services:
  db:
    image: postgres:16-alpine
    environment:
      POSTGRES_USER: ${POSTGRES_USER}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
      POSTGRES_DB: ${POSTGRES_DB}
    ports:
      - "5432:5432"
    volumes:
      - pgdata:/var/lib/postgresql/data
      - ./backups:/backups
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER} -d ${POSTGRES_DB}"]
      interval: 5s
      timeout: 5s
      retries: 20

volumes:
  pgdata:
```

`backend/src/ledger/config.py`:
```python
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"
    database_url: str = "postgresql+psycopg://ledger:change-me-locally@localhost:5432/ledger"


settings = Settings()
```

`backend/src/ledger/__init__.py`: empty file.

- [ ] **Step 3: Write the failing smoke test**

`backend/tests/test_smoke.py`:
```python
from decimal import Decimal

from ledger.config import settings


def test_settings_load():
    assert settings.database_url.startswith("postgresql+psycopg://")


def test_decimal_is_exact_but_float_is_not():
    assert Decimal("0.1") + Decimal("0.2") == Decimal("0.3")
    assert 0.1 + 0.2 != 0.3
```

- [ ] **Step 4: Create the venv, install, and run the test**

```bash
/opt/homebrew/bin/python3.12 -m venv .venv
.venv/bin/pip install -q -e ".[dev]"
cp .env.example .env
.venv/bin/pytest backend/tests/test_smoke.py -v
```

Expected: 2 passed.

- [ ] **Step 5: Bring Postgres up and confirm it is healthy**

```bash
docker compose up -d --wait
docker compose exec -T db psql -U ledger -d ledger -t -A -c "SELECT version();"
```

Expected: the container reports `Healthy` and psql prints a PostgreSQL 16 version string.

- [ ] **Step 6: Commit**

```bash
git add -A
git commit -m "feat: project scaffold with Postgres compose and green test run"
```

---

### Task 2: Domain — money and enumerations

**Files:**
- Create: `backend/src/ledger/domain/__init__.py`, `backend/src/ledger/domain/money.py`, `backend/src/ledger/domain/enums.py`
- Test: `backend/tests/domain/test_money.py`, `backend/tests/domain/test_enums.py`

**Interfaces:**
- Consumes: nothing
- Produces:
  - `money(value) -> Decimal` (2 dp), `quantity(value) -> Decimal` (4 dp), `price(value) -> Decimal` (4 dp), `ZERO: Decimal`
  - `AccountType`, `AssetClass`, `ValuationMethod`, `TxnType`, `TxnSource` — all `enum.StrEnum`
    (Python 3.11+). Not `class X(str, Enum)`: that older idiom makes `str(member)`
    and f-string interpolation yield `"AssetClass.EQUITY"` rather than `"EQUITY"`,
    so a member reaching a log line or a query by implicit string conversion
    writes the member repr instead of the value. Task 6 persists these.
  - `QUANTITY_INCREASING: frozenset[TxnType]`, `QUANTITY_DECREASING: frozenset[TxnType]`,
    `RECEIPTS: frozenset[TxnType]` (money moving toward the investor: fees net out)

- [ ] **Step 1: Write the failing tests**

`backend/tests/domain/__init__.py`: empty file.

`backend/tests/domain/test_money.py`:
```python
from decimal import Decimal

import pytest

from ledger.domain.money import ZERO, money, price, quantity


def test_money_quantizes_to_two_places():
    assert money("1234.5678") == Decimal("1234.57")
    assert money(Decimal("0.005")) == Decimal("0.01")


def test_money_rounds_half_up_not_half_even():
    # Python's default ROUND_HALF_EVEN would give 0.02 here; finance wants 0.03.
    assert money(Decimal("0.025")) == Decimal("0.03")
    # 0.045 -> 0.05 half-up, 0.04 half-even. 0.035 would NOT discriminate:
    # it gives 0.04 under both, because half-even rounds the odd 3 upward.
    assert money(Decimal("0.045")) == Decimal("0.05")


def test_quantity_keeps_four_places_for_fractional_mf_units():
    assert quantity("1240.55555") == Decimal("1240.5556")


def test_price_keeps_four_places_for_nav():
    assert price("412.80001") == Decimal("412.8000")


def test_accepts_int_str_and_decimal_but_rejects_float():
    assert money(5) == Decimal("5.00")
    assert money("5") == Decimal("5.00")
    assert money(Decimal("5")) == Decimal("5.00")
    with pytest.raises(TypeError, match="float"):
        money(5.0)


def test_nan_and_infinity_are_rejected():
    # "nan" is exactly what str(float("nan")) produces, so it is a
    # realistic cell value in an imported spreadsheet.
    for bad in ("NaN", "nan", "Infinity", "-Infinity"):
        with pytest.raises(ValueError, match="non-finite"):
            money(bad)
    with pytest.raises(ValueError, match="non-finite"):
        money(Decimal("NaN"))


def test_a_rejected_nan_cannot_poison_later_arithmetic():
    # Without the guard this returned Decimal("NaN") and every downstream
    # sum silently became NaN.
    with pytest.raises(ValueError):
        money("nan") + money("1.00")


def test_zero_is_a_decimal():
    assert ZERO == Decimal("0")
    assert isinstance(ZERO, Decimal)


def test_sum_of_money_is_exact():
    total = sum((money("0.1"), money("0.2")), ZERO)
    assert total == money("0.3")
```

`backend/tests/domain/test_enums.py`:
```python
from ledger.domain.enums import (
    QUANTITY_DECREASING,
    QUANTITY_INCREASING,
    RECEIPTS,
    AccountType,
    AssetClass,
    TxnType,
    ValuationMethod,
)


def test_enums_are_string_valued_for_clean_db_storage():
    assert AssetClass.EQUITY.value == "EQUITY"
    assert AccountType.DEMAT.value == "DEMAT"
    assert ValuationMethod.MARKET_PRICE.value == "MARKET_PRICE"


def test_str_and_fstring_yield_the_bare_value_not_the_member_repr():
    # With `class X(str, Enum)` these yield "AssetClass.EQUITY", which is
    # how a member ends up written into a log line or a query. StrEnum
    # gives the bare value, which is what the database should store.
    assert str(AssetClass.EQUITY) == "EQUITY"
    assert f"{AccountType.DEMAT}" == "DEMAT"
    assert "%s" % TxnType.BUY == "BUY"
    assert AssetClass.EQUITY == "EQUITY"
    assert isinstance(AssetClass.EQUITY, str)


def test_quantity_increasing_and_decreasing_are_disjoint():
    assert QUANTITY_INCREASING.isdisjoint(QUANTITY_DECREASING)


def test_buy_increases_and_sell_decreases():
    assert TxnType.BUY in QUANTITY_INCREASING
    assert TxnType.BONUS in QUANTITY_INCREASING
    assert TxnType.SELL in QUANTITY_DECREASING


def test_cash_flow_types_move_no_quantity():
    for t in (TxnType.DIVIDEND, TxnType.INTEREST, TxnType.FEE, TxnType.TAX):
        assert t not in QUANTITY_INCREASING
        assert t not in QUANTITY_DECREASING


def test_split_is_neither_since_it_rescales_existing_lots():
    assert TxnType.SPLIT not in QUANTITY_INCREASING
    assert TxnType.SPLIT not in QUANTITY_DECREASING


def test_receipts_covers_sales_and_cash_inflows():
    """Fees reduce what arrives on a receipt, rather than adding to an outlay.

    A dividend with TDS withheld pays out LESS than the gross, exactly as a
    sale nets brokerage out of its proceeds.
    """
    for t in (TxnType.SELL, TxnType.DIVIDEND, TxnType.INTEREST, TxnType.WITHDRAWAL):
        assert t in RECEIPTS, t
    for t in (TxnType.BUY, TxnType.CONTRIBUTION, TxnType.BONUS):
        assert t not in RECEIPTS, t
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest backend/tests/domain -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'ledger.domain'`

- [ ] **Step 3: Implement money.py**

`backend/src/ledger/domain/__init__.py`: empty file.

`backend/src/ledger/domain/money.py`:
```python
"""Decimal quantization for every monetary and quantity value.

float is rejected at the boundary rather than silently accepted: a float that
reaches this layer has already lost precision, so converting it would preserve
an error instead of catching it.

Non-finite values are rejected for the same reason. `Decimal("NaN").quantize()`
is specified to propagate NaN quietly rather than raise, so without an explicit
guard a stray "nan" cell from a spreadsheet — which is exactly what
`str(float("nan"))` produces — would pass this boundary and silently poison
every sum it later touches.

One precision hazard this layer cannot close: `Decimal(2.675)` built from a
float already carries the binary error (it is 2.67499...), so it quantizes to
2.67 where `Decimal("2.675")` gives 2.68. By the time such a value arrives here
it is a legitimate Decimal and indistinguishable from an exact one. Callers must
construct Decimals from str or int, never from float.
"""

from decimal import ROUND_HALF_UP, Decimal

MONEY_PLACES = Decimal("0.01")
QUANTITY_PLACES = Decimal("0.0001")
PRICE_PLACES = Decimal("0.0001")

ZERO = Decimal("0")

Numeric = int | str | Decimal


def _to_decimal(value: Numeric) -> Decimal:
    if isinstance(value, float):
        raise TypeError(
            f"float is not accepted in monetary paths (got {value!r}); "
            "pass a str, int or Decimal"
        )
    parsed = value if isinstance(value, Decimal) else Decimal(value)
    # Covers NaN, sNaN, Infinity and -Infinity in one check. Quantizing NaN
    # would return NaN without raising; quantizing Infinity raises
    # InvalidOperation. Rejecting both here makes the boundary consistent.
    if not parsed.is_finite():
        raise ValueError(
            f"non-finite value is not a valid monetary amount (got {value!r})"
        )
    return parsed


def money(value: Numeric) -> Decimal:
    """Quantize to 2 decimal places, half-up."""
    return _to_decimal(value).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)


def quantity(value: Numeric) -> Decimal:
    """Quantize to 4 decimal places — mutual fund units are fractional."""
    return _to_decimal(value).quantize(QUANTITY_PLACES, rounding=ROUND_HALF_UP)


def price(value: Numeric) -> Decimal:
    """Quantize to 4 decimal places — NAVs carry 4."""
    return _to_decimal(value).quantize(PRICE_PLACES, rounding=ROUND_HALF_UP)
```

- [ ] **Step 4: Implement enums.py**

`backend/src/ledger/domain/enums.py`:
```python
from enum import StrEnum


class AccountType(StrEnum):
    DEMAT = "DEMAT"
    SAVINGS = "SAVINGS"
    FD = "FD"
    PPF = "PPF"
    EPF = "EPF"
    NPS = "NPS"
    PROPERTY = "PROPERTY"
    PHYSICAL = "PHYSICAL"
    RSU = "RSU"
    OTHER = "OTHER"


class AssetClass(StrEnum):
    EQUITY = "EQUITY"
    DEBT = "DEBT"
    HYBRID = "HYBRID"
    GOLD = "GOLD"
    REAL_ESTATE = "REAL_ESTATE"
    CASH = "CASH"
    ALTERNATIVE = "ALTERNATIVE"


class ValuationMethod(StrEnum):
    MARKET_PRICE = "MARKET_PRICE"
    ACCRUAL = "ACCRUAL"
    NAV_STATEMENT = "NAV_STATEMENT"
    MANUAL_MARK = "MANUAL_MARK"


class TxnType(StrEnum):
    BUY = "BUY"
    SELL = "SELL"
    DIVIDEND = "DIVIDEND"
    INTEREST = "INTEREST"
    CONTRIBUTION = "CONTRIBUTION"
    WITHDRAWAL = "WITHDRAWAL"
    FEE = "FEE"
    TAX = "TAX"
    SPLIT = "SPLIT"
    BONUS = "BONUS"
    MERGER_IN = "MERGER_IN"
    MERGER_OUT = "MERGER_OUT"
    TRANSFER_IN = "TRANSFER_IN"
    TRANSFER_OUT = "TRANSFER_OUT"
    REVALUATION = "REVALUATION"


class TxnSource(StrEnum):
    MANUAL = "MANUAL"
    IMPORT = "IMPORT"
    SYSTEM = "SYSTEM"


# SPLIT is deliberately in neither set: it rescales existing lots rather than
# opening or consuming one.
QUANTITY_INCREASING = frozenset(
    {TxnType.BUY, TxnType.BONUS, TxnType.MERGER_IN, TxnType.TRANSFER_IN}
)

QUANTITY_DECREASING = frozenset(
    {TxnType.SELL, TxnType.MERGER_OUT, TxnType.TRANSFER_OUT}
)

# Types where money moves TOWARD the investor. Fees and taxes reduce what
# actually arrives -- brokerage on a sale, TDS on a dividend -- so they are
# netted OUT of the gross rather than added to it. Everything else is money
# leaving, where a fee increases the outlay.
RECEIPTS = QUANTITY_DECREASING | frozenset(
    {TxnType.DIVIDEND, TxnType.INTEREST, TxnType.WITHDRAWAL}
)
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `.venv/bin/pytest backend/tests/domain -v`
Expected: all 15 tests PASS

- [ ] **Step 6: Commit**

```bash
git add backend/src/ledger/domain backend/tests/domain
git commit -m "feat: decimal money helpers and domain enumerations"
```

---

### Task 3: Domain — FIFO lot matching

**Files:**
- Create: `backend/src/ledger/domain/fifo.py`
- Test: `backend/tests/domain/test_fifo.py`

**Interfaces:**
- Consumes: `ledger.domain.money.{money, quantity, ZERO}`
- Produces:
  - `LotOpen(lot_id: str, acquired_on: date, quantity: Decimal, total_cost: Decimal)` — frozen dataclass,
    plus a derived `cost_per_unit` property (see the note below)
  - `Consumption(lot_id: str, quantity: Decimal, cost_basis: Decimal, proceeds: Decimal, realized_gain: Decimal, acquired_on: date, holding_days: int, sell_txn_id: str = "")` — frozen dataclass
  - `MatchResult(consumptions: tuple[Consumption, ...], remaining_lots: tuple[LotOpen, ...])` — frozen dataclass
  - `match_fifo(lots, sell_quantity, sell_price, sell_date, fees=ZERO, sell_txn_id="") -> MatchResult`

`sell_txn_id` defaults to empty because `match_fifo` is also useful for what-if
calculations that have no transaction behind them. `replay` always supplies it,
and Task 9 relies on that.
  - `InsufficientQuantity(Exception)`

- [ ] **Step 1: Write the failing tests**

`backend/tests/domain/test_fifo.py`:
```python
from datetime import date
from decimal import Decimal

import pytest

from ledger.domain.fifo import (
    InsufficientQuantity,
    LotOpen,
    match_fifo,
)
from ledger.domain.money import ZERO, money, price, quantity


def lot(lot_id, acquired, qty, cost):
    """Build a lot from a per-unit cost, which is how trades are quoted.

    The lot stores the resulting TOTAL, since that is the invariant a split
    must preserve.
    """
    return LotOpen(
        lot_id=lot_id,
        acquired_on=acquired,
        quantity=quantity(qty),
        total_cost=money(Decimal(str(qty)) * Decimal(str(cost))),
    )


def test_single_lot_fully_consumed():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    r = match_fifo(lots, quantity("100"), money("1500"), date(2026, 3, 12))

    assert len(r.consumptions) == 1
    c = r.consumptions[0]
    assert c.lot_id == "L1"
    assert c.quantity == quantity("100")
    assert c.cost_basis == money("100000")
    assert c.proceeds == money("150000")
    assert c.realized_gain == money("50000")
    assert r.remaining_lots == ()


def test_partial_consumption_leaves_a_shortened_lot():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    r = match_fifo(lots, quantity("40"), money("1500"), date(2026, 3, 12))

    assert r.consumptions[0].quantity == quantity("40")
    assert r.consumptions[0].cost_basis == money("40000")
    assert len(r.remaining_lots) == 1
    assert r.remaining_lots[0].lot_id == "L1"
    assert r.remaining_lots[0].quantity == quantity("60")
    assert r.remaining_lots[0].total_cost == money("60000")
    assert r.remaining_lots[0].cost_per_unit == price("1000")


def test_consumes_oldest_first_across_lots():
    lots = [
        lot("NEW", date(2026, 4, 22), "220", "1457.80"),
        lot("OLD", date(2021, 3, 12), "240", "1102.40"),
        lot("MID", date(2023, 8, 8), "180", "1318.60"),
    ]
    r = match_fifo(lots, quantity("300"), money("1542.80"), date(2026, 9, 19))

    assert [c.lot_id for c in r.consumptions] == ["OLD", "MID"]
    assert r.consumptions[0].quantity == quantity("240")
    assert r.consumptions[1].quantity == quantity("60")
    # NEW untouched, MID shortened
    remaining = {x.lot_id: x.quantity for x in r.remaining_lots}
    assert remaining == {"MID": quantity("120"), "NEW": quantity("220")}


def test_holding_days_measured_from_each_lot_not_the_sale():
    lots = [
        lot("OLD", date(2021, 3, 12), "10", "100"),
        lot("NEW", date(2026, 4, 22), "10", "100"),
    ]
    r = match_fifo(lots, quantity("20"), money("150"), date(2026, 9, 19))

    assert r.consumptions[0].holding_days == (date(2026, 9, 19) - date(2021, 3, 12)).days
    assert r.consumptions[1].holding_days == (date(2026, 9, 19) - date(2026, 4, 22)).days


def test_selling_more_than_held_raises():
    lots = [lot("L1", date(2021, 3, 12), "50", "1000")]
    with pytest.raises(InsufficientQuantity, match="50"):
        match_fifo(lots, quantity("80"), money("1500"), date(2026, 3, 12))


def test_a_loss_is_reported_as_a_negative_gain():
    lots = [lot("L1", date(2024, 2, 3), "90", "3086.40")]
    r = match_fifo(lots, quantity("90"), money("2942.10"), date(2026, 6, 14))

    assert r.consumptions[0].realized_gain == money("-12987.00")


def test_fees_reduce_proceeds_and_allocate_across_lots_without_losing_a_paisa():
    lots = [
        lot("A", date(2021, 1, 1), "1", "100"),
        lot("B", date(2022, 1, 1), "1", "100"),
        lot("C", date(2023, 1, 1), "1", "100"),
    ]
    # 3 units at 100.00 = 300.00 gross, less 1.00 fees = 299.00 net.
    # 299.00 / 3 does not divide evenly; the residual must still reconcile.
    r = match_fifo(lots, quantity("3"), money("100"), date(2026, 1, 1), fees=money("1"))

    assert sum((c.proceeds for c in r.consumptions), ZERO) == money("299.00")


def test_zero_quantity_sale_is_rejected():
    lots = [lot("L1", date(2021, 3, 12), "50", "1000")]
    with pytest.raises(ValueError, match="positive"):
        match_fifo(lots, quantity("0"), money("1500"), date(2026, 3, 12))


def test_inputs_are_not_mutated():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    match_fifo(lots, quantity("40"), money("1500"), date(2026, 3, 12))
    assert lots[0].quantity == quantity("100")


def test_every_consumption_reports_gain_consistent_with_its_own_proceeds():
    """Guards the residual-absorbing lot specifically.

    The final consumption has its proceeds adjusted to absorb the rounding
    residual. If realized_gain were computed before that adjustment and left
    stale, only the last element would be wrong -- by a paisa, on a real tax
    return. Mutation testing confirmed the suite could not detect this.
    """
    lots = [
        lot("A", date(2021, 1, 1), "1", "100"),
        lot("B", date(2022, 1, 1), "1", "100"),
        lot("C", date(2023, 1, 1), "1", "100"),
    ]
    r = match_fifo(lots, quantity("3"), money("100"), date(2026, 1, 1), fees=money("1"))

    for c in r.consumptions:
        assert c.realized_gain == money(c.proceeds - c.cost_basis), f"lot {c.lot_id}"

    last = r.consumptions[-1]
    assert last.realized_gain == money(last.proceeds - last.cost_basis)


def test_open_time_outranks_lot_id_for_same_date_lots():
    """Lot ids are uuid4 in production, so the id tiebreak alone is random.

    Two lots bought on one day must be consumed in the order they were
    actually opened, because that choice decides the realized gain.
    """
    from datetime import datetime, timezone

    day = date(2022, 5, 10)
    late = LotOpen("aaa", day, quantity("10"), money("2000"),
                   opened_at=datetime(2022, 5, 10, 15, 0, tzinfo=timezone.utc))
    early = LotOpen("zzz", day, quantity("10"), money("1000"),
                    opened_at=datetime(2022, 5, 10, 9, 0, tzinfo=timezone.utc))

    r = match_fifo([late, early], quantity("10"), money("300"), date(2026, 1, 1))

    assert r.consumptions[0].lot_id == "zzz"
    assert r.consumptions[0].cost_basis == money("1000.00")


def test_an_undated_lot_sorts_after_a_dated_one_on_the_same_date():
    """An undated lot has no claim to being the earliest of its date.

    A datetime.min sentinel gave it one unconditionally, so lot_id never got
    a say and an undated lot always jumped ahead.
    """
    from datetime import datetime, timezone

    day = date(2022, 5, 10)
    dated = LotOpen("aaa", day, quantity("10"), money("2000"),
                    opened_at=datetime(2022, 5, 10, 15, 0, tzinfo=timezone.utc))
    undated = LotOpen("zzz", day, quantity("10"), money("1000"))

    r = match_fifo([undated, dated], quantity("10"), money("300"), date(2026, 1, 1))

    assert r.consumptions[0].lot_id == "aaa"
    assert r.consumptions[0].cost_basis == money("2000.00")


def test_same_date_lots_consume_by_lot_id_whatever_the_input_order():
    """The (acquired_on, lot_id) sort makes same-day lots deterministic.

    Without the lot_id tiebreak, consumption order follows input order, so the
    same portfolio could report different cost bases on different runs.
    Mutation testing confirmed the suite could not detect this.
    """
    day = date(2022, 5, 10)
    a = lot("A1", day, "10", "100")
    b = lot("B2", day, "10", "200")
    c = lot("C3", day, "10", "300")

    for ordering in ([a, b, c], [c, b, a], [b, a, c], [c, a, b]):
        r = match_fifo(ordering, quantity("15"), money("500"), date(2026, 1, 1))
        assert [x.lot_id for x in r.consumptions] == ["A1", "B2"]
        assert r.consumptions[0].quantity == quantity("10")
        assert r.consumptions[1].quantity == quantity("5")


def test_total_cost_is_conserved_across_a_partial_sale():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    r = match_fifo(lots, quantity("40"), money("1500"), date(2026, 3, 12))

    consumed = sum((c.cost_basis for c in r.consumptions), ZERO)
    left = sum((x.total_cost for x in r.remaining_lots), ZERO)
    assert consumed + left == money("100000")
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest backend/tests/domain/test_fifo.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'ledger.domain.fifo'`

- [ ] **Step 3: Implement fifo.py**

`backend/src/ledger/domain/fifo.py`:
```python
"""FIFO tax-lot matching.

Indian equity and mutual fund capital gains are computed first-in-first-out, so
a sale consumes the oldest open lots first. This module is pure: it takes lots
and a sale, and returns what was consumed and what remains.

Holding period is recorded in days. Classifying a consumption as short or long
term belongs to the tax engine (Phase 4), which owns the effective-dated rules.
"""

from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from decimal import Decimal

from ledger.domain.money import ZERO, money, price, quantity

# Sorts AFTER any real timestamp. A lot with no recorded open time has no
# claim to being the earliest of its date, and datetime.min would give it one
# unconditionally -- lot_id would never get a say. That mattered: a bonus lot
# is zero-cost, so letting it jump ahead of the buy it derives from made a
# later sale realize the maximum possible gain.
_NO_TIMESTAMP = datetime.max.replace(tzinfo=timezone.utc)


class InsufficientQuantity(Exception):
    """Raised when a sale exceeds the quantity held at that date."""


@dataclass(frozen=True, slots=True)
class LotOpen:
    """A lot stores its TOTAL cost, never its cost per unit.

    Cost per unit cannot be the stored value. Quantizing it to 2dp loses money
    on any split whose ratio does not divide evenly, and the loss compounds:
    three successive splits (1:3, 1:7, 1:11) of a 100-unit lot at Rs 10/unit
    drift by Rs 76 -- 7.6% of the lot. Total cost is invariant under a split by
    definition, so storing it makes the whole class of error unrepresentable.
    """

    lot_id: str
    acquired_on: date
    quantity: Decimal
    total_cost: Decimal
    # When the opening transaction was written. An acquisition DATE carries no
    # time of day, so two lots bought the same day would otherwise be ordered
    # by lot id -- a uuid4 in production, which decides at random which lot a
    # later sale consumes, and therefore decides a realized gain.
    opened_at: datetime | None = None

    @property
    def cost_per_unit(self) -> Decimal:
        """Derived, for display and reporting only. Never the source of truth."""
        if self.quantity == ZERO:
            return ZERO
        return price(self.total_cost / self.quantity)


@dataclass(frozen=True, slots=True)
class Consumption:
    lot_id: str
    quantity: Decimal
    cost_basis: Decimal
    proceeds: Decimal
    realized_gain: Decimal
    acquired_on: date
    holding_days: int
    sell_txn_id: str = ""


@dataclass(frozen=True, slots=True)
class MatchResult:
    consumptions: tuple[Consumption, ...]
    remaining_lots: tuple[LotOpen, ...]


def match_fifo(
    lots: list[LotOpen] | tuple[LotOpen, ...],
    sell_quantity: Decimal,
    sell_price: Decimal,
    sell_date: date,
    fees: Decimal = ZERO,
    sell_txn_id: str = "",
) -> MatchResult:
    """Consume `sell_quantity` from `lots`, oldest acquisition first.

    `fees` are deducted from gross proceeds and allocated across consumed lots
    pro rata by quantity. The final consumption absorbs any rounding residual so
    the allocated proceeds sum exactly to the net proceeds — allocating each lot
    independently would leak paisa on indivisible splits.
    """
    if sell_quantity <= ZERO:
        raise ValueError(f"sell_quantity must be positive, got {sell_quantity}")

    ordered = sorted(
        lots,
        key=lambda x: (x.acquired_on, x.opened_at or _NO_TIMESTAMP, x.lot_id),
    )
    available = sum((x.quantity for x in ordered), ZERO)
    if available < sell_quantity:
        raise InsufficientQuantity(
            f"cannot sell {sell_quantity}: only {available} held on {sell_date}"
        )

    net_proceeds = money(sell_quantity * sell_price - fees)

    consumptions: list[Consumption] = []
    remaining: list[LotOpen] = []
    outstanding = sell_quantity
    allocated = ZERO

    for lot in ordered:
        if outstanding <= ZERO:
            remaining.append(lot)
            continue

        take = quantity(min(lot.quantity, outstanding))
        outstanding = quantity(outstanding - take)

        share = money(net_proceeds * take / sell_quantity)
        # Allocate cost from the lot's total, then subtract exactly what was
        # taken. Consumed + remaining therefore always equals the original
        # total cost, with no per-unit rounding to leak a paisa.
        cost_basis = (
            lot.total_cost if take == lot.quantity
            else money(lot.total_cost * take / lot.quantity)
        )

        consumptions.append(
            Consumption(
                lot_id=lot.lot_id,
                quantity=take,
                cost_basis=cost_basis,
                proceeds=share,
                realized_gain=money(share - cost_basis),
                acquired_on=lot.acquired_on,
                holding_days=(sell_date - lot.acquired_on).days,
                sell_txn_id=sell_txn_id,
            )
        )
        allocated = money(allocated + share)

        left = quantity(lot.quantity - take)
        if left > ZERO:
            remaining.append(
                replace(
                    lot,
                    quantity=left,
                    total_cost=money(lot.total_cost - cost_basis),
                )
            )

    residual = money(net_proceeds - allocated)
    if residual != ZERO:
        last = consumptions[-1]
        adjusted = money(last.proceeds + residual)
        consumptions[-1] = replace(
            last,
            proceeds=adjusted,
            realized_gain=money(adjusted - last.cost_basis),
        )

    return MatchResult(
        consumptions=tuple(consumptions),
        remaining_lots=tuple(remaining),
    )
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest backend/tests/domain/test_fifo.py -v`
Expected: all 14 tests PASS

- [ ] **Step 5: Add a property-based invariant test**

Append to `backend/tests/domain/test_fifo.py`:
```python
from hypothesis import given, settings as hyp_settings
from hypothesis import strategies as st


@hyp_settings(max_examples=200)
@given(
    qtys=st.lists(st.integers(min_value=1, max_value=10_000), min_size=1, max_size=8),
    sell_units=st.integers(min_value=1, max_value=80_000),
    unit_price=st.integers(min_value=1, max_value=100_000),
)
def test_quantity_is_conserved_for_any_split_of_lots(qtys, sell_units, unit_price):
    lots = [
        lot(f"L{i}", date(2020, 1, 1) + __import__("datetime").timedelta(days=i * 30), q, "100")
        for i, q in enumerate(qtys)
    ]
    held = sum(quantity(q) for q in qtys)
    want = quantity(min(sell_units, int(held)))
    if want <= ZERO:
        return

    r = match_fifo(lots, want, money(unit_price), date(2026, 9, 19))

    consumed = sum((c.quantity for c in r.consumptions), ZERO)
    left = sum((x.quantity for x in r.remaining_lots), ZERO)
    assert consumed == want
    assert consumed + left == held
```

- [ ] **Step 6: Run the full domain suite**

Run: `.venv/bin/pytest backend/tests/domain -v`
Expected: all PASS, including the property test's 200 generated cases

- [ ] **Step 7: Commit**

```bash
git add backend/src/ledger/domain/fifo.py backend/tests/domain/test_fifo.py
git commit -m "feat: FIFO tax-lot matching with exact fee allocation"
```

---

### Task 4: Domain — corporate actions

**Files:**
- Create: `backend/src/ledger/domain/corporate_actions.py`
- Test: `backend/tests/domain/test_corporate_actions.py`

**Interfaces:**
- Consumes: `ledger.domain.fifo.LotOpen`, `ledger.domain.money.{money, quantity, ZERO}`
- Produces:
  - `apply_split(lots, ratio_from: int, ratio_to: int) -> tuple[LotOpen, ...]`
  - `apply_bonus(lots, ratio_from: int, ratio_to: int, ex_date: date, new_lot_id: str) -> tuple[LotOpen, ...]`

**Domain note for the implementer:** a split and a bonus are *not* the same operation. A split rescales existing lots — quantity multiplies, cost per unit divides, total cost and the original acquisition dates are preserved. A bonus issues *new* shares at zero cost, which start their own holding period on the ex-date. Treating a bonus as a rescale would wrongly backdate the bonus shares' holding period and misstate future capital gains.

- [ ] **Step 1: Write the failing tests**

`backend/tests/domain/test_corporate_actions.py`:
```python
from datetime import date
from decimal import Decimal

import pytest

from ledger.domain.corporate_actions import apply_bonus, apply_split
from ledger.domain.fifo import LotOpen
from ledger.domain.money import ZERO, money, price, quantity


def lot(lot_id, acquired, qty, cost):
    """`cost` is per unit, as trades are quoted; the lot stores the total."""
    return LotOpen(
        lot_id, acquired, quantity(qty),
        money(Decimal(str(qty)) * Decimal(str(cost))),
    )


def test_split_multiplies_quantity_and_leaves_total_cost_alone():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    out = apply_split(lots, ratio_from=1, ratio_to=5)

    assert out[0].quantity == quantity("500")
    assert out[0].total_cost == money("100000")
    assert out[0].cost_per_unit == price("200")


@pytest.mark.parametrize(
    "ratio_from,ratio_to",
    [(1, 5), (1, 3), (2, 3), (2, 7), (1, 1000), (10, 1), (1, 1)],
)
def test_split_preserves_total_cost_for_any_ratio(ratio_from, ratio_to):
    """Ratios that do NOT divide evenly are the point of this test.

    The earlier version only used 1:5, which divides to exactly 200.00, so it
    could not fail. Under the old cost-per-unit model 1:3 lost a rupee, 2:7
    lost 1.50, and the error compounded across successive splits. Storing the
    total makes the split arithmetic quantity-only, so cost cannot move.
    """
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    before = sum((x.total_cost for x in lots), ZERO)
    out = apply_split(lots, ratio_from=ratio_from, ratio_to=ratio_to)
    after = sum((x.total_cost for x in out), ZERO)

    assert after == before


def test_repeated_splits_do_not_accumulate_cost_drift():
    """Three successive awkward splits drifted Rs 76 under the old model."""
    lots = [lot("L1", date(2021, 3, 12), "100", "10")]
    for rf, rt in ((1, 3), (1, 7), (1, 11)):
        lots = apply_split(lots, ratio_from=rf, ratio_to=rt)

    assert sum((x.total_cost for x in lots), ZERO) == money("1000")
    assert lots[0].quantity == quantity("23100")


def test_split_preserves_acquisition_dates_so_holding_period_carries_over():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    out = apply_split(lots, ratio_from=1, ratio_to=5)

    assert out[0].acquired_on == date(2021, 3, 12)
    assert out[0].lot_id == "L1"


def test_split_applies_to_every_lot():
    lots = [
        lot("L1", date(2021, 3, 12), "100", "1000"),
        lot("L2", date(2023, 8, 8), "50", "1400"),
    ]
    out = apply_split(lots, ratio_from=1, ratio_to=2)

    assert [x.quantity for x in out] == [quantity("200"), quantity("100")]
    assert [x.total_cost for x in out] == [money("100000"), money("70000")]
    assert [x.cost_per_unit for x in out] == [price("500"), price("700")]


def test_reverse_split_works_too():
    lots = [lot("L1", date(2021, 3, 12), "100", "10")]
    out = apply_split(lots, ratio_from=10, ratio_to=1)

    assert out[0].quantity == quantity("10")
    assert out[0].total_cost == money("1000")
    assert out[0].cost_per_unit == price("100")


def test_bonus_adds_a_new_zero_cost_lot_dated_on_the_ex_date():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    out = apply_bonus(lots, 1, 1, date(2026, 5, 20), new_lot_id="B1")

    assert len(out) == 2
    bonus = [x for x in out if x.lot_id == "B1"][0]
    assert bonus.quantity == quantity("100")
    assert bonus.total_cost == ZERO
    assert bonus.cost_per_unit == ZERO
    assert bonus.acquired_on == date(2026, 5, 20)


def test_bonus_leaves_the_original_lots_untouched():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    out = apply_bonus(lots, 1, 1, date(2026, 5, 20), new_lot_id="B1")

    original = [x for x in out if x.lot_id == "L1"][0]
    assert original.quantity == quantity("100")
    assert original.total_cost == money("100000")
    assert original.acquired_on == date(2021, 3, 12)


def test_bonus_does_not_change_total_cost():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    before = sum((x.total_cost for x in lots), ZERO)
    out = apply_bonus(lots, 1, 2, date(2026, 5, 20), new_lot_id="B1")
    after = sum((x.total_cost for x in out), ZERO)

    assert after == before


def test_bonus_ratio_two_for_one_across_multiple_lots():
    lots = [
        lot("L1", date(2021, 3, 12), "100", "1000"),
        lot("L2", date(2023, 8, 8), "50", "1400"),
    ]
    out = apply_bonus(lots, 1, 2, date(2026, 5, 20), new_lot_id="B1")

    bonus = [x for x in out if x.lot_id == "B1"][0]
    assert bonus.quantity == quantity("300")  # 2 per 1 held, 150 held


def test_empty_lots_produce_no_bonus_lot():
    assert apply_bonus([], 1, 1, date(2026, 5, 20), new_lot_id="B1") == ()


def test_invalid_ratios_are_rejected():
    lots = [lot("L1", date(2021, 3, 12), "100", "1000")]
    with pytest.raises(ValueError, match="positive"):
        apply_split(lots, ratio_from=0, ratio_to=5)
    with pytest.raises(ValueError, match="positive"):
        apply_bonus(lots, 1, 0, date(2026, 5, 20), new_lot_id="B1")
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest backend/tests/domain/test_corporate_actions.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'ledger.domain.corporate_actions'`

- [ ] **Step 3: Implement corporate_actions.py**

`backend/src/ledger/domain/corporate_actions.py`:
```python
"""Corporate action effects on open tax lots.

A split rescales existing lots: total cost and each lot's acquisition date are
preserved, so the holding period carries over. A bonus issues new shares at zero
cost whose holding period begins on the ex-date, so it opens a separate lot
instead of rescaling.
"""

from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

from ledger.domain.fifo import LotOpen
from ledger.domain.money import ZERO, money, quantity


def _check_ratio(ratio_from: int, ratio_to: int) -> None:
    if ratio_from <= 0 or ratio_to <= 0:
        raise ValueError(
            f"ratio parts must be positive, got {ratio_from}:{ratio_to}"
        )


def apply_split(
    lots: list[LotOpen] | tuple[LotOpen, ...],
    ratio_from: int,
    ratio_to: int,
) -> tuple[LotOpen, ...]:
    """Rescale every lot for a split of `ratio_from` old into `ratio_to` new.

    A 1:5 split passes ratio_from=1, ratio_to=5. A 10:1 reverse split passes
    ratio_from=10, ratio_to=1.
    """
    _check_ratio(ratio_from, ratio_to)
    factor = Decimal(ratio_to) / Decimal(ratio_from)

    # Only the quantity changes. A split does not alter what was paid, so
    # total_cost is carried through untouched and cost conservation is exact
    # for every ratio -- including ones that do not divide evenly.
    return tuple(
        replace(lot, quantity=quantity(lot.quantity * factor))
        for lot in lots
    )


def apply_bonus(
    lots: list[LotOpen] | tuple[LotOpen, ...],
    ratio_from: int,
    ratio_to: int,
    ex_date: date,
    new_lot_id: str,
    opened_at: datetime | None = None,
) -> tuple[LotOpen, ...]:
    """Add one zero-cost lot for a bonus of `ratio_to` new per `ratio_from` held.

    A 1:1 bonus passes ratio_from=1, ratio_to=1.
    """
    _check_ratio(ratio_from, ratio_to)

    held = sum((lot.quantity for lot in lots), ZERO)
    if held <= ZERO:
        return tuple(lots)

    bonus_quantity = quantity(held * Decimal(ratio_to) / Decimal(ratio_from))

    return tuple(lots) + (
        LotOpen(
            lot_id=new_lot_id,
            acquired_on=ex_date,
            quantity=bonus_quantity,
            total_cost=ZERO,
            # Dated so it sorts after the holding it derives from. A bonus
            # issued on the same day as a buy must be consumed after it, not
            # before -- it is zero-cost, so consuming it first would realize
            # the largest possible gain.
            opened_at=opened_at,
        ),
    )
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest backend/tests/domain/test_corporate_actions.py -v`
Expected: all 18 tests PASS

- [ ] **Step 5: Commit**

```bash
git add backend/src/ledger/domain/corporate_actions.py backend/tests/domain/test_corporate_actions.py
git commit -m "feat: split and bonus lot adjustment with correct holding-period treatment"
```

---

### Task 5: Domain — ledger replay to positions

**Files:**
- Create: `backend/src/ledger/domain/replay.py`
- Test: `backend/tests/domain/test_replay.py`

**Interfaces:**
- Consumes: `ledger.domain.fifo.{LotOpen, Consumption, match_fifo}`, `ledger.domain.corporate_actions.{apply_split, apply_bonus}`, `ledger.domain.enums.TxnType`, `ledger.domain.money.{money, quantity, ZERO}`
- Produces:
  - `LedgerEvent(txn_id, txn_type, trade_date, account_id, instrument_id, quantity, price, fees, ratio_from, ratio_to, reverses_txn_id)` — frozen dataclass; `ratio_*` and `reverses_txn_id` default to `None`
  - `Position(account_id, instrument_id, quantity, cost_basis, lots)` — frozen dataclass
  - `LotRecord(lot_id, account_id, instrument_id, acquired_on, original_quantity, remaining_quantity, total_cost)` — frozen dataclass
  - `ReplayResult(positions: tuple[Position, ...], consumptions: tuple[Consumption, ...], lots: tuple[LotRecord, ...])` — frozen dataclass
  - `effective_events(events) -> tuple[LedgerEvent, ...]`
  - `replay(events, as_of: date | None = None) -> ReplayResult`

`ReplayResult.lots` carries **every** lot the replay opened, closed ones
included, each with its original and remaining quantity. Task 9 writes these
directly. Without it, recompute would have to reconstruct fully-consumed lots
from the transaction rows and would get their cost per unit wrong, because the
fee is folded into unit cost when a lot is opened.

- [ ] **Step 1: Write the failing tests**

`backend/tests/domain/test_replay.py`:
```python
from datetime import date

import pytest

from ledger.domain.enums import TxnType
from ledger.domain.money import ZERO, money, quantity
from ledger.domain.replay import LedgerEvent, effective_events, replay


def ev(txn_id, txn_type, day, qty="0", px="0", **kw):
    return LedgerEvent(
        txn_id=txn_id,
        txn_type=txn_type,
        trade_date=day,
        account_id="ACC1",
        instrument_id="HDFCBANK",
        quantity=quantity(qty),
        price=money(px),
        fees=money(kw.pop("fees", "0")),
        **kw,
    )


def test_a_single_buy_opens_one_lot():
    r = replay([ev("T1", TxnType.BUY, date(2021, 3, 12), "240", "1102.40")])

    assert len(r.positions) == 1
    p = r.positions[0]
    assert p.quantity == quantity("240")
    assert p.cost_basis == money("264576.00")
    assert len(p.lots) == 1


def test_buys_accumulate_and_a_sell_consumes_oldest_first():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 3, 12), "240", "1102.40"),
        ev("T2", TxnType.BUY, date(2023, 8, 8), "180", "1318.60"),
        ev("T3", TxnType.SELL, date(2026, 9, 19), "300", "1542.80"),
    ])

    assert r.positions[0].quantity == quantity("120")
    assert [c.lot_id for c in r.consumptions] == ["T1", "T2"]
    assert r.consumptions[0].quantity == quantity("240")
    assert r.consumptions[1].quantity == quantity("60")


def test_cash_flow_events_do_not_change_quantity():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000"),
        ev("T2", TxnType.DIVIDEND, date(2022, 6, 1), "0", "0"),
        ev("T3", TxnType.FEE, date(2022, 6, 1), "0", "0"),
    ])

    assert r.positions[0].quantity == quantity("100")


def test_as_of_truncates_the_replay():
    events = [
        ev("T1", TxnType.BUY, date(2021, 3, 12), "240", "1102.40"),
        ev("T2", TxnType.BUY, date(2023, 8, 8), "180", "1318.60"),
    ]
    r = replay(events, as_of=date(2022, 1, 1))

    assert r.positions[0].quantity == quantity("240")


def test_split_rescales_the_position():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000"),
        ev("T2", TxnType.SPLIT, date(2024, 1, 1), ratio_from=1, ratio_to=5),
    ])

    assert r.positions[0].quantity == quantity("500")
    assert r.positions[0].cost_basis == money("100000.00")


def test_bonus_adds_zero_cost_units_without_changing_cost_basis():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000"),
        ev("T2", TxnType.BONUS, date(2024, 1, 1), ratio_from=1, ratio_to=1),
    ])

    assert r.positions[0].quantity == quantity("200")
    assert r.positions[0].cost_basis == money("100000.00")


def test_a_reversal_removes_both_itself_and_its_target():
    events = [
        ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000"),
        ev("T2", TxnType.BUY, date(2022, 1, 1), "50", "1200"),
        ev("T3", TxnType.BUY, date(2022, 1, 1), "50", "1200", reverses_txn_id="T2"),
    ]
    assert [e.txn_id for e in effective_events(events)] == ["T1"]


def test_reversing_a_transaction_restores_the_prior_state_exactly():
    before = replay([ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000")])
    after = replay([
        ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000"),
        ev("T2", TxnType.BUY, date(2022, 1, 1), "50", "1200"),
        ev("T3", TxnType.BUY, date(2022, 1, 1), "50", "1200", reverses_txn_id="T2"),
    ])

    assert before.positions == after.positions


def test_positions_are_separated_by_account_and_instrument():
    events = [
        LedgerEvent("T1", TxnType.BUY, date(2021, 1, 1), "ACC1", "HDFCBANK",
                    quantity("10"), money("100"), ZERO),
        LedgerEvent("T2", TxnType.BUY, date(2021, 1, 1), "ACC2", "HDFCBANK",
                    quantity("20"), money("100"), ZERO),
        LedgerEvent("T3", TxnType.BUY, date(2021, 1, 1), "ACC1", "INFY",
                    quantity("30"), money("100"), ZERO),
    ]
    r = replay(events)

    keys = {(p.account_id, p.instrument_id): p.quantity for p in r.positions}
    assert keys == {
        ("ACC1", "HDFCBANK"): quantity("10"),
        ("ACC2", "HDFCBANK"): quantity("20"),
        ("ACC1", "INFY"): quantity("30"),
    }


def test_fully_closed_positions_are_dropped():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000"),
        ev("T2", TxnType.SELL, date(2026, 3, 12), "100", "1500"),
    ])

    assert r.positions == ()
    assert len(r.consumptions) == 1


def test_events_are_ordered_by_date_regardless_of_input_order():
    r = replay([
        ev("T3", TxnType.SELL, date(2026, 9, 19), "100", "1500"),
        ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000"),
    ])

    assert r.consumptions[0].lot_id == "T1"


def test_selling_more_than_held_at_that_date_raises():
    from ledger.domain.fifo import InsufficientQuantity

    with pytest.raises(InsufficientQuantity):
        replay([
            ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000"),
            ev("T2", TxnType.SELL, date(2026, 3, 12), "150", "1500"),
        ])


def test_a_same_day_buy_and_sell_works_in_either_input_order():
    """Transaction ids are uuid4, so an id tiebreak decides this at random.

    Measured before the rank ordering: 52% of same-day buy-then-sell pairs
    raised InsufficientQuantity, which killed the whole rebuild because an
    unscoped recompute replays every instrument in one call.
    """
    buy = ev("zzz-buy", TxnType.BUY, date(2026, 1, 5), "100", "1000")
    sell = ev("aaa-sell", TxnType.SELL, date(2026, 1, 5), "40", "1500")

    for ordering in ([buy, sell], [sell, buy]):
        r = replay(ordering)
        assert r.positions[0].quantity == quantity("60")
        assert r.consumptions[0].quantity == quantity("40")


def test_a_split_on_the_same_day_as_a_buy_applies_to_that_buy():
    """A corporate action ranks after anything that opens a lot."""
    r = replay([
        ev("zzz-split", TxnType.SPLIT, date(2026, 1, 5), ratio_from=1, ratio_to=2),
        ev("aaa-buy", TxnType.BUY, date(2026, 1, 5), "100", "1000"),
    ])

    assert r.positions[0].quantity == quantity("200")
    assert r.lots[0].total_cost == money("100000.00")


def test_a_same_day_sale_still_takes_the_oldest_lot_first():
    """Ranking buys ahead of sells must not disturb FIFO across dates.

    The seller already held stock, so the pre-existing lot is consumed
    whichever order the same-day events arrive in.
    """
    r = replay([
        ev("old", TxnType.BUY, date(2020, 1, 1), "50", "100"),
        ev("zzz-sell", TxnType.SELL, date(2026, 5, 1), "40", "500"),
        ev("aaa-buy", TxnType.BUY, date(2026, 5, 1), "100", "600"),
    ])

    assert r.consumptions[0].lot_id == "old"
    assert r.consumptions[0].cost_basis == money("4000.00")


def test_created_at_breaks_ties_within_a_rank():
    """Two same-day buys order by insertion time, not by random id."""
    from datetime import datetime, timezone

    early = LedgerEvent(
        "zzz", TxnType.BUY, date(2026, 1, 5), "ACC1", "HDFCBANK",
        quantity("10"), money("100"), ZERO,
        created_at=datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc),
    )
    late = LedgerEvent(
        "aaa", TxnType.BUY, date(2026, 1, 5), "ACC1", "HDFCBANK",
        quantity("10"), money("200"), ZERO,
        created_at=datetime(2026, 1, 5, 15, 0, tzinfo=timezone.utc),
    )
    sell = ev("sell", TxnType.SELL, date(2026, 6, 1), "10", "300")

    r = replay([late, early, sell])

    # The 9am lot is consumed, not the alphabetically-first id. This only
    # holds because opened_at reaches match_fifo via LotOpen: ordering events
    # in replay is not enough, since lot selection happens later and compares
    # lots, not events.
    assert r.consumptions[0].lot_id == "zzz"
    assert r.consumptions[0].cost_basis == money("1000.00")


def test_a_same_day_bonus_is_consumed_after_the_buy_it_derives_from():
    """A bonus lot is zero-cost, so consuming it first maximises the gain.

    With the bonus lot undated and the sentinel sorting first, a later sale
    took the bonus lot and realized 150000 instead of the correct 50000.
    """
    from datetime import datetime, timezone

    at = datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc)
    r = replay([
        LedgerEvent("buy", TxnType.BUY, date(2026, 1, 5), "ACC1", "HDFCBANK",
                    quantity("100"), money("1000"), ZERO, created_at=at),
        LedgerEvent("bon", TxnType.BONUS, date(2026, 1, 5), "ACC1", "HDFCBANK",
                    quantity("0"), money("0"), ZERO, ratio_from=1, ratio_to=1,
                    created_at=datetime(2026, 1, 5, 11, 0, tzinfo=timezone.utc)),
        ev("sell", TxnType.SELL, date(2026, 6, 1), "100", "1500"),
    ])

    c = r.consumptions[0]
    assert c.lot_id == "buy"
    assert c.cost_basis == money("100000.00")
    assert c.realized_gain == money("50000.00")


def test_replaying_twice_yields_identical_state():
    events = [
        ev("T1", TxnType.BUY, date(2021, 3, 12), "240", "1102.40"),
        ev("T2", TxnType.SELL, date(2026, 9, 19), "100", "1542.80"),
    ]
    assert replay(events) == replay(events)


def test_consumptions_carry_the_id_of_the_sell_that_made_them():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 3, 12), "240", "1102.40"),
        ev("T2", TxnType.SELL, date(2026, 9, 19), "100", "1542.80"),
    ])

    assert all(c.sell_txn_id == "T2" for c in r.consumptions)


def test_lots_include_fully_closed_ones():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000"),
        ev("T2", TxnType.SELL, date(2026, 3, 12), "100", "1500"),
    ])

    assert r.positions == ()          # nothing left open
    assert len(r.lots) == 1           # but the lot is still reported
    assert r.lots[0].original_quantity == quantity("100")
    assert r.lots[0].remaining_quantity == ZERO


def test_lot_total_cost_folds_in_the_purchase_fee():
    r = replay([ev("T1", TxnType.BUY, date(2021, 3, 12), "100", "1000", fees="500")])

    # 100 units at 1000 plus 500 fees = 100500 total. Computed without any
    # division, so it is exact regardless of how awkward the quantity is.
    assert r.lots[0].total_cost == money("100500.00")


def test_lot_total_cost_is_exact_even_when_it_does_not_divide_by_quantity():
    # 3 units at 1000 plus 1 rupee of fees = 3001.00, not divisible by 3.
    # A per-unit model rounded this to 1000.33 x 3 = 3000.99, losing a paisa
    # at the moment the lot was created.
    r = replay([ev("T1", TxnType.BUY, date(2021, 3, 12), "3", "1000", fees="1")])

    assert r.lots[0].total_cost == money("3001.00")


def test_a_partly_sold_lot_keeps_its_true_original_across_a_split():
    """The original is rescaled by the split factor, not re-read from the book.

    A lot already partly sold is shrunk in the working book, so taking the
    "original" from there records the post-sale remainder instead: bought 150,
    sold 50, split 1:2 reported an original of 200 rather than 300, with the
    cost understated to match.
    """
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 1, 1), "150", "1050.50"),
        ev("T2", TxnType.SELL, date(2022, 1, 1), "50", "1200"),
        ev("T3", TxnType.SPLIT, date(2023, 1, 1), ratio_from=1, ratio_to=2),
    ])
    lot = [x for x in r.lots if x.lot_id == "T1"][0]

    assert lot.original_quantity == quantity("300")
    assert lot.total_cost == money("157575.00")
    assert lot.remaining_quantity == quantity("200")


def test_a_partly_sold_lot_keeps_its_true_original_across_a_bonus():
    """A bonus adds a lot; it must not restate the existing one's original."""
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 1, 1), "150", "1050.50"),
        ev("T2", TxnType.SELL, date(2022, 1, 1), "50", "1200"),
        ev("T3", TxnType.BONUS, date(2023, 1, 1), ratio_from=1, ratio_to=1),
    ])
    original = [x for x in r.lots if x.lot_id == "T1"][0]
    bonus = [x for x in r.lots if x.lot_id == "T3"][0]

    assert original.original_quantity == quantity("150")
    assert original.total_cost == money("157575.00")
    assert bonus.total_cost == ZERO


def test_quantity_is_conserved_across_a_sale_then_a_corporate_action():
    """consumed + remaining must reconcile to the recorded original."""
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 1, 1), "150", "1050.50"),
        ev("T2", TxnType.SELL, date(2022, 1, 1), "50", "1200"),
        ev("T3", TxnType.SPLIT, date(2023, 1, 1), ratio_from=1, ratio_to=2),
    ])
    lot = [x for x in r.lots if x.lot_id == "T1"][0]
    consumed = sum((c.quantity for c in r.consumptions), ZERO)

    # The sale happened pre-split, so its 50 units are 100 post-split units.
    assert consumed * 2 + lot.remaining_quantity == lot.original_quantity


def test_partially_consumed_lot_reports_original_and_remaining():
    r = replay([
        ev("T1", TxnType.BUY, date(2021, 3, 12), "240", "1102.40"),
        ev("T2", TxnType.SELL, date(2026, 9, 19), "100", "1542.80"),
    ])

    assert r.lots[0].original_quantity == quantity("240")
    assert r.lots[0].remaining_quantity == quantity("140")
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/pytest backend/tests/domain/test_replay.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'ledger.domain.replay'`

- [ ] **Step 3: Implement replay.py**

`backend/src/ledger/domain/replay.py`:
```python
"""Replay the transaction ledger into tax lots and positions.

This is the derivation the whole system rests on: given the ledger, produce
exactly one answer for what is held, at what cost, in which lots. It is pure and
deterministic, so replaying the same events always gives the same state — which
is what makes `recompute` safe to run at any time.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal

from ledger.domain.corporate_actions import apply_bonus, apply_split
from ledger.domain.enums import QUANTITY_DECREASING, QUANTITY_INCREASING, TxnType
from ledger.domain.fifo import Consumption, LotOpen, match_fifo
from ledger.domain.money import ZERO, money, quantity


@dataclass(frozen=True, slots=True)
class LedgerEvent:
    txn_id: str
    txn_type: TxnType
    trade_date: date
    account_id: str
    instrument_id: str
    quantity: Decimal
    price: Decimal
    fees: Decimal = ZERO
    ratio_from: int | None = None
    ratio_to: int | None = None
    reverses_txn_id: str | None = None
    # When the row was written. Used only to break same-day ties; see
    # _same_day_rank below for why ordering within a day needs help.
    created_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Position:
    account_id: str
    instrument_id: str
    quantity: Decimal
    cost_basis: Decimal
    lots: tuple[LotOpen, ...] = field(default=())


@dataclass(frozen=True, slots=True)
class LotRecord:
    """Every lot the replay opened, whether or not any of it still remains."""

    lot_id: str
    account_id: str
    instrument_id: str
    acquired_on: date
    original_quantity: Decimal
    remaining_quantity: Decimal
    total_cost: Decimal


@dataclass(frozen=True, slots=True)
class ReplayResult:
    positions: tuple[Position, ...]
    consumptions: tuple[Consumption, ...]
    lots: tuple[LotRecord, ...]


# A trade date carries no time of day, so two events on one date need a rule.
# Transaction ids are uuid4, so ordering by id alone decides it at random:
# measured over 500 trials, a same-day buy-then-sell raised InsufficientQuantity
# 52% of the time, and FIFO picked the cheaper of two same-day lots 50% of the
# time -- making a realized gain, and therefore a tax figure, a coin flip.
#
# Events are therefore ranked by what they do to a holding. Anything that opens
# a lot is processed before anything that consumes one, so an intraday round
# trip works rather than failing on a holding that exists by day's end. This
# does not change which lots FIFO consumes when the seller already held stock:
# FIFO takes the oldest lot either way.
#
# `created_at` then breaks ties within a rank. Each booking is its own database
# transaction, so it reflects true insertion order for anything booked one at a
# time. It does NOT help a batch import that inserts many rows in one
# transaction -- `func.now()` is transaction-start time, so those rows share a
# timestamp and fall back to the random id. Ordering two same-day buys from
# such an import remains arbitrary; closing that needs a monotonic sequence
# column, which is deliberately out of scope here.
_NO_TIMESTAMP = datetime.min.replace(tzinfo=timezone.utc)


def _same_day_rank(txn_type: TxnType) -> int:
    """Order events within one trade date by their effect on a holding."""
    if txn_type in (TxnType.SPLIT, TxnType.BONUS):
        return 1  # rescales or adds to whatever is held by then
    if txn_type in QUANTITY_INCREASING:
        return 0  # opens a lot
    if txn_type in QUANTITY_DECREASING:
        return 2  # consumes one
    return 3  # cash flow, moves no quantity


def effective_events(
    events: list[LedgerEvent] | tuple[LedgerEvent, ...],
) -> tuple[LedgerEvent, ...]:
    """Drop reversed transactions and the reversing entries that cancel them.

    The ledger keeps both rows forever for audit. Derivation ignores both, which
    is what makes a reversal restore the prior state exactly.
    """
    reversed_ids = {e.reverses_txn_id for e in events if e.reverses_txn_id}
    return tuple(
        e for e in events
        if e.reverses_txn_id is None and e.txn_id not in reversed_ids
    )


def replay(
    events: list[LedgerEvent] | tuple[LedgerEvent, ...],
    as_of: date | None = None,
) -> ReplayResult:
    """Derive open positions and realized consumptions from the ledger."""
    live = effective_events(events)
    if as_of is not None:
        live = tuple(e for e in live if e.trade_date <= as_of)

    ordered = sorted(
        live,
        key=lambda e: (
            e.trade_date,
            _same_day_rank(e.txn_type),
            e.created_at or _NO_TIMESTAMP,
            e.txn_id,
        ),
    )

    books: dict[tuple[str, str], list[LotOpen]] = {}
    consumptions: list[Consumption] = []
    # Every lot ever opened, so closed lots survive into the result.
    opened: dict[str, tuple[str, str, LotOpen]] = {}

    for e in ordered:
        key = (e.account_id, e.instrument_id)
        lots = books.setdefault(key, [])

        # SPLIT and BONUS are matched FIRST, before the membership tests.
        # BONUS is a member of QUANTITY_INCREASING, so testing that set first
        # intercepts every bonus event -- and since a bonus event carries
        # quantity 0 (the entitlement is derived from the holding, not carried
        # on the event), the `quantity <= ZERO` guard below then discards it
        # silently. The bonus shares would simply never appear.
        if e.txn_type is TxnType.SPLIT:
            books[key] = list(apply_split(lots, e.ratio_from, e.ratio_to))
            # Rescale the RECORDED ORIGINALS by the same factor. Reading them
            # back out of books[key] would be wrong: a lot already partly sold
            # is shrunk there, so its "original" would silently become its
            # post-sale remainder -- a lot bought 150, sold 50, then split 1:2
            # would report an original of 200 rather than 300, with its cost
            # understated to match. Lots fully closed before the split have left
            # books[key] entirely and correctly keep their pre-split figures.
            still_open = {x.lot_id for x in books[key]}
            for lot_id, (acct, inst, original) in list(opened.items()):
                if (acct, inst) != key or lot_id not in still_open:
                    continue
                opened[lot_id] = (
                    acct,
                    inst,
                    apply_split([original], e.ratio_from, e.ratio_to)[0],
                )

        elif e.txn_type is TxnType.BONUS:
            books[key] = list(
                apply_bonus(
                    lots,
                    e.ratio_from,
                    e.ratio_to,
                    e.trade_date,
                    new_lot_id=e.txn_id,
                    opened_at=e.created_at,
                )
            )
            # A bonus leaves existing lots untouched and adds exactly one new
            # one, so only the new lot needs registering. Resyncing every lot
            # here would overwrite an already-partly-sold lot's original with
            # its remainder, for the same reason as the split branch above.
            for lot in books[key]:
                if lot.lot_id not in opened:
                    opened[lot.lot_id] = (e.account_id, e.instrument_id, lot)

        elif e.txn_type in QUANTITY_INCREASING:
            if e.quantity <= ZERO:
                continue
            # Total cost is exact: no division, so nothing to round away.
            # Deriving a per-unit cost here would reintroduce the drift the
            # total_cost model exists to eliminate.
            lot = LotOpen(
                lot_id=e.txn_id,
                acquired_on=e.trade_date,
                quantity=quantity(e.quantity),
                total_cost=money(e.quantity * e.price + e.fees),
                opened_at=e.created_at,
            )
            lots.append(lot)
            opened[e.txn_id] = (e.account_id, e.instrument_id, lot)

        elif e.txn_type in QUANTITY_DECREASING:
            result = match_fifo(
                lots, e.quantity, e.price, e.trade_date,
                fees=e.fees, sell_txn_id=e.txn_id,
            )
            consumptions.extend(result.consumptions)
            books[key] = list(result.remaining_lots)

        # Remaining types are cash-flow or valuation events and move no quantity.

    positions = []
    for (account_id, instrument_id), lots in sorted(books.items()):
        held = sum((x.quantity for x in lots), ZERO)
        if held <= ZERO:
            continue
        positions.append(
            Position(
                account_id=account_id,
                instrument_id=instrument_id,
                quantity=quantity(held),
                cost_basis=money(sum((x.total_cost for x in lots), ZERO)),
                lots=tuple(lots),
            )
        )

    remaining_by_lot: dict[str, Decimal] = {
        lot.lot_id: lot.quantity for lots in books.values() for lot in lots
    }

    lot_records = tuple(
        LotRecord(
            lot_id=lot_id,
            account_id=account_id,
            instrument_id=instrument_id,
            acquired_on=lot.acquired_on,
            original_quantity=lot.quantity,
            remaining_quantity=remaining_by_lot.get(lot_id, ZERO),
            total_cost=lot.total_cost,
        )
        for lot_id, (account_id, instrument_id, lot) in sorted(opened.items())
    )

    return ReplayResult(
        positions=tuple(positions),
        consumptions=tuple(consumptions),
        lots=lot_records,
    )
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest backend/tests/domain/test_replay.py -v`
Expected: all 26 tests PASS

- [ ] **Step 5: Run the whole domain suite to confirm nothing regressed**

Run: `.venv/bin/pytest backend/tests/domain -v`
Expected: all PASS

- [ ] **Step 6: Commit**

```bash
git add backend/src/ledger/domain/replay.py backend/tests/domain/test_replay.py
git commit -m "feat: deterministic ledger replay into lots and positions"
```

---

### Task 6: ORM models and the initial migration

**Files:**
- Create: `backend/src/ledger/models/{__init__,base,account,instrument,transaction,tax_lot,corporate_action}.py`
- Create: `backend/src/ledger/db.py`, `alembic.ini`, `backend/alembic/env.py`
- Test: `backend/tests/test_schema.py`

**Interfaces:**
- Consumes: `ledger.domain.enums.*`, `ledger.config.settings`
- Produces:
  - `ledger.models.Base`, `Account`, `Instrument`, `Transaction`, `TaxLot`, `LotConsumption`, `CorporateAction`
  - `ledger.db.engine`, `ledger.db.SessionLocal`

- [ ] **Step 1: Write the failing test**

`backend/tests/test_schema.py`:
```python
from decimal import Decimal

import pytest
from sqlalchemy import inspect, text

from ledger.db import SessionLocal, engine
from ledger.models import Account, Base, Instrument, Transaction


def test_all_tables_are_created():
    Base.metadata.create_all(engine)
    names = set(inspect(engine).get_table_names())
    assert {
        "accounts",
        "instruments",
        "transactions",
        "tax_lots",
        "lot_consumptions",
        "corporate_actions",
    } <= names


def test_money_columns_are_numeric_not_float():
    Base.metadata.create_all(engine)
    cols = {c["name"]: c for c in inspect(engine).get_columns("transactions")}
    for name in ("quantity", "price", "gross_amount", "fees", "taxes", "net_amount"):
        assert "NUMERIC" in str(cols[name]["type"]).upper(), name


def test_decimal_survives_a_round_trip_without_precision_loss():
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        # TRUNCATE, not DELETE — the append-only trigger blocks row deletes.
        s.execute(text("TRUNCATE transactions, instruments, accounts CASCADE"))
        s.commit()

        acc = Account(id="ACC1", name="Zerodha", institution="Zerodha",
                      account_type="DEMAT", currency="INR")
        inst = Instrument(id="HDFCBANK", isin="INE040A01034", symbol="HDFCBANK",
                          name="HDFC Bank", asset_class="EQUITY",
                          valuation_method="MARKET_PRICE", currency="INR")
        s.add_all([acc, inst])
        s.flush()

        s.add(Transaction(
            id="T1", account_id="ACC1", instrument_id="HDFCBANK",
            txn_type="BUY", trade_date="2021-03-12",
            quantity=Decimal("240.0000"), price=Decimal("1102.4000"),
            gross_amount=Decimal("264576.00"), fees=Decimal("0.00"),
            taxes=Decimal("0.00"), net_amount=Decimal("264576.00"),
            currency="INR", source="MANUAL",
        ))
        s.commit()

        got = s.get(Transaction, "T1")
        assert got.price == Decimal("1102.4000")
        assert got.net_amount == Decimal("264576.00")
        assert isinstance(got.price, Decimal)


def test_transactions_cannot_be_updated_or_deleted():
    """The guard is a row-level trigger, so it only fires when a row matches.

    This test depends on the row inserted by the round-trip test above; asserting
    against an empty table would pass without the trigger existing at all.
    """
    Base.metadata.create_all(engine)
    with SessionLocal() as s:
        assert s.get(Transaction, "T1") is not None, "precondition: T1 must exist"

    with SessionLocal() as s:
        with pytest.raises(Exception, match="append-only"):
            s.execute(text("UPDATE transactions SET quantity = 1 WHERE id = 'T1'"))
            s.commit()

    with SessionLocal() as s:
        with pytest.raises(Exception, match="append-only"):
            s.execute(text("DELETE FROM transactions WHERE id = 'T1'"))
            s.commit()
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/bin/pytest backend/tests/test_schema.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'ledger.db'`

- [ ] **Step 3: Implement db.py and base.py**

`backend/src/ledger/db.py`:
```python
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from ledger.config import settings

engine = create_engine(settings.database_url, future=True, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, future=True)
```

`backend/src/ledger/models/base.py`:
```python
from sqlalchemy import Numeric
from sqlalchemy.orm import DeclarativeBase

# Shared column types. Every monetary value in the schema uses one of these.
Money = Numeric(18, 2)
Quantity = Numeric(20, 4)
Price = Numeric(18, 4)


class Base(DeclarativeBase):
    pass
```

- [ ] **Step 4: Implement the model files**

`backend/src/ledger/models/account.py`:
```python
from datetime import date

from sqlalchemy import Boolean, Date, String
from sqlalchemy.orm import Mapped, mapped_column

from ledger.models.base import Base


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    institution: Mapped[str] = mapped_column(String(120))
    account_type: Mapped[str] = mapped_column(String(20))
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    opened_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    closed_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
```

`backend/src/ledger/models/instrument.py`:
```python
from sqlalchemy import Boolean, String
from sqlalchemy.orm import Mapped, mapped_column

from ledger.models.base import Base


class Instrument(Base):
    __tablename__ = "instruments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    isin: Mapped[str | None] = mapped_column(String(12), unique=True, nullable=True)
    symbol: Mapped[str | None] = mapped_column(String(40), nullable=True)
    exchange: Mapped[str | None] = mapped_column(String(10), nullable=True)
    amfi_scheme_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    name: Mapped[str] = mapped_column(String(200))
    asset_class: Mapped[str] = mapped_column(String(20))
    sub_class: Mapped[str | None] = mapped_column(String(30), nullable=True)
    valuation_method: Mapped[str] = mapped_column(String(20))
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
```

`backend/src/ledger/models/transaction.py`:
```python
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from ledger.models.base import Base, Money, Price, Quantity


class Transaction(Base):
    """Append-only. Never UPDATE, never DELETE — corrections are reversing rows."""

    __tablename__ = "transactions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    instrument_id: Mapped[str | None] = mapped_column(
        ForeignKey("instruments.id"), nullable=True
    )
    txn_type: Mapped[str] = mapped_column(String(20))
    trade_date: Mapped[date] = mapped_column(Date)
    settlement_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    quantity: Mapped[object] = mapped_column(Quantity, default=0)
    price: Mapped[object] = mapped_column(Price, default=0)
    gross_amount: Mapped[object] = mapped_column(Money, default=0)
    fees: Mapped[object] = mapped_column(Money, default=0)
    taxes: Mapped[object] = mapped_column(Money, default=0)
    net_amount: Mapped[object] = mapped_column(Money, default=0)

    currency: Mapped[str] = mapped_column(String(3), default="INR")
    fx_rate: Mapped[object] = mapped_column(Price, default=1)

    ratio_from: Mapped[int | None] = mapped_column(nullable=True)
    ratio_to: Mapped[int | None] = mapped_column(nullable=True)

    notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    source: Mapped[str] = mapped_column(String(10), default="MANUAL")
    external_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    import_batch_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    reverses_txn_id: Mapped[str | None] = mapped_column(
        ForeignKey("transactions.id"), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        Index("ix_txn_replay", "instrument_id", "account_id", "trade_date"),
        Index("ix_txn_external_ref", "external_ref", unique=True,
              postgresql_where=external_ref.isnot(None)),
    )
```

`backend/src/ledger/models/tax_lot.py`:
```python
from datetime import date

from sqlalchemy import Boolean, Date, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from ledger.models.base import Base, Money, Price, Quantity


class TaxLot(Base):
    """Derived from the ledger. Dropped and rebuilt by recompute."""

    __tablename__ = "tax_lots"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"))
    open_txn_id: Mapped[str] = mapped_column(ForeignKey("transactions.id"))
    acquired_on: Mapped[date] = mapped_column(Date)
    original_quantity: Mapped[object] = mapped_column(Quantity)
    remaining_quantity: Mapped[object] = mapped_column(Quantity)
    cost_per_unit: Mapped[object] = mapped_column(Price)
    total_cost: Mapped[object] = mapped_column(Money)
    grandfathered_fmv: Mapped[object | None] = mapped_column(Price, nullable=True)
    is_closed: Mapped[bool] = mapped_column(Boolean, default=False)


class LotConsumption(Base):
    """One row per (sell, lot) FIFO match. Derived; rebuilt by recompute."""

    __tablename__ = "lot_consumptions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    sell_txn_id: Mapped[str] = mapped_column(ForeignKey("transactions.id"))
    tax_lot_id: Mapped[str] = mapped_column(ForeignKey("tax_lots.id"))
    quantity: Mapped[object] = mapped_column(Quantity)
    proceeds: Mapped[object] = mapped_column(Money)
    cost_basis: Mapped[object] = mapped_column(Money)
    realized_gain: Mapped[object] = mapped_column(Money)
    holding_days: Mapped[int] = mapped_column(Integer)
    # gain_type and tax_rule_version are populated by the Phase 4 tax engine.
    gain_type: Mapped[str | None] = mapped_column(String(10), nullable=True)
    tax_rule_version: Mapped[str | None] = mapped_column(String(30), nullable=True)
```

`backend/src/ledger/models/corporate_action.py`:
```python
from datetime import date

from sqlalchemy import Date, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from ledger.models.base import Base


class CorporateAction(Base):
    __tablename__ = "corporate_actions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    instrument_id: Mapped[str] = mapped_column(ForeignKey("instruments.id"))
    action_type: Mapped[str] = mapped_column(String(20))
    ex_date: Mapped[date] = mapped_column(Date)
    ratio_from: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ratio_to: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_instrument_id: Mapped[str | None] = mapped_column(
        ForeignKey("instruments.id"), nullable=True
    )
    description: Mapped[str | None] = mapped_column(String(300), nullable=True)
```

`backend/src/ledger/models/__init__.py`:
```python
from ledger.models.account import Account
from ledger.models.base import Base
from ledger.models.corporate_action import CorporateAction
from ledger.models.instrument import Instrument
from ledger.models.tax_lot import LotConsumption, TaxLot
from ledger.models.transaction import Transaction

__all__ = [
    "Account",
    "Base",
    "CorporateAction",
    "Instrument",
    "LotConsumption",
    "TaxLot",
    "Transaction",
]
```

- [ ] **Step 5: Set up Alembic and generate the initial migration**

```bash
# Plain init, NOT `-t async`. This codebase is entirely synchronous, and the
# async template generates an env.py that does not match it. Note that a
# `-t async ... || ...` fallback would never fire: the async form succeeds.
.venv/bin/alembic init backend/alembic
```

Edit `alembic.ini` — set `script_location = backend/alembic` and leave `sqlalchemy.url` empty (env.py reads it from settings).

Replace the bottom of `backend/alembic/env.py` config section with:
```python
from ledger.config import settings
from ledger.models import Base

config.set_main_option("sqlalchemy.url", settings.database_url)
target_metadata = Base.metadata
```

Generate and apply:
```bash
docker compose up -d --wait
.venv/bin/alembic revision --autogenerate -m "initial ledger schema"
.venv/bin/alembic upgrade head
```

- [ ] **Step 6: Add the append-only guard as a migration**

```bash
.venv/bin/alembic revision -m "enforce transactions append-only"
```

In the generated file's `upgrade()`:
```python
def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION reject_transaction_mutation()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION
                'transactions is append-only: book a reversing entry instead of %', TG_OP;
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER transactions_append_only
        BEFORE UPDATE OR DELETE ON transactions
        FOR EACH ROW EXECUTE FUNCTION reject_transaction_mutation();
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS transactions_append_only ON transactions;")
    op.execute("DROP FUNCTION IF EXISTS reject_transaction_mutation();")
```

Apply it: `.venv/bin/alembic upgrade head`

- [ ] **Step 7: Run the schema tests**

Run: `.venv/bin/pytest backend/tests/test_schema.py -v`
Expected: all 4 tests PASS — including the immutability test, which now fails at the database level rather than relying on application discipline.

- [ ] **Step 8: Commit**

```bash
git add -A
git commit -m "feat: ledger schema with NUMERIC money columns and append-only trigger"
```

---

### Task 7: Repositories and database test fixtures

**Files:**
- Create: `backend/src/ledger/repositories/{__init__,accounts,instruments,transactions}.py`
- Create: `backend/tests/conftest.py`
- Test: `backend/tests/repositories/test_transactions.py`

**Interfaces:**
- Consumes: `ledger.models.*`, `ledger.db.SessionLocal`
- Produces:
  - `AccountRepository(session)` — `.add(account)`, `.get(id)`, `.list_active()`
  - `InstrumentRepository(session)` — `.add(instrument)`, `.get(id)`, `.by_isin(isin)`
  - `TransactionRepository(session)` — `.add(txn)`, `.get(id)`, `.list_for_replay(instrument_id=None)`, `.exists_external_ref(ref)`, `.find_reversal_of(txn_id)`, `.list_transacted_account_ids(instrument_id, on_or_before)`

- [ ] **Step 1: Write the fixtures and the failing test**

`backend/tests/conftest.py`:
```python
import pathlib

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from ledger.db import SessionLocal
from ledger.models import Account, Instrument

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

TABLES = [
    "lot_consumptions", "tax_lots", "transactions",
    "corporate_actions", "instruments", "accounts",
]


@pytest.fixture(scope="session", autouse=True)
def schema():
    """Migrate with Alembic rather than Base.metadata.create_all.

    create_all cannot represent the append-only trigger: it is raw DDL inside a
    migration with no ORM-metadata equivalent. On a fresh database create_all
    would therefore build the tables WITHOUT the trigger, and the immutability
    tests would be exercising a schema that differs from the one that ships.
    The same gap widens for any future migration that alters a column or adds a
    constraint. Running the migrations makes a green suite a statement about the
    real schema.
    """
    command.upgrade(Config(str(REPO_ROOT / "alembic.ini")), "head")
    yield


@pytest.fixture
def session():
    with SessionLocal() as s:
        # The append-only trigger blocks DELETE, so truncate instead.
        s.execute(text(f"TRUNCATE {', '.join(TABLES)} CASCADE"))
        s.commit()
        yield s
        s.rollback()


@pytest.fixture
def seeded(session):
    session.add(Account(id="ACC1", name="Zerodha", institution="Zerodha",
                        account_type="DEMAT", currency="INR"))
    session.add(Instrument(id="HDFCBANK", isin="INE040A01034", symbol="HDFCBANK",
                           name="HDFC Bank", asset_class="EQUITY",
                           valuation_method="MARKET_PRICE", currency="INR"))
    session.commit()
    return session
```

`backend/tests/repositories/__init__.py`: empty file.

`backend/tests/repositories/test_transactions.py`:
```python
from datetime import date
from decimal import Decimal

from ledger.models import Transaction
from ledger.repositories.transactions import TransactionRepository


def txn(txn_id, day, qty, px, **kw):
    return Transaction(
        id=txn_id, account_id="ACC1", instrument_id="HDFCBANK",
        txn_type=kw.pop("txn_type", "BUY"), trade_date=day,
        quantity=Decimal(qty), price=Decimal(px),
        gross_amount=Decimal(qty) * Decimal(px),
        fees=Decimal("0"), taxes=Decimal("0"),
        net_amount=Decimal(qty) * Decimal(px),
        currency="INR", source="MANUAL", **kw,
    )


def test_add_and_get(seeded):
    repo = TransactionRepository(seeded)
    repo.add(txn("T1", date(2021, 3, 12), "240", "1102.40"))
    seeded.commit()

    got = repo.get("T1")
    assert got.quantity == Decimal("240.0000")
    assert got.price == Decimal("1102.4000")


def test_list_for_replay_is_ordered_by_trade_date(seeded):
    repo = TransactionRepository(seeded)
    repo.add(txn("T2", date(2023, 8, 8), "180", "1318.60"))
    repo.add(txn("T1", date(2021, 3, 12), "240", "1102.40"))
    seeded.commit()

    assert [t.id for t in repo.list_for_replay()] == ["T1", "T2"]


def test_list_for_replay_filters_by_instrument(seeded):
    from ledger.models import Instrument

    seeded.add(Instrument(id="INFY", isin="INE009A01021", symbol="INFY",
                          name="Infosys", asset_class="EQUITY",
                          valuation_method="MARKET_PRICE", currency="INR"))
    repo = TransactionRepository(seeded)
    repo.add(txn("T1", date(2021, 3, 12), "240", "1102.40"))
    t2 = txn("T2", date(2021, 3, 12), "100", "900")
    t2.instrument_id = "INFY"
    repo.add(t2)
    seeded.commit()

    assert [t.id for t in repo.list_for_replay(instrument_id="INFY")] == ["T2"]


def test_list_active_excludes_inactive_accounts_and_orders_by_name(seeded):
    from ledger.models import Account
    from ledger.repositories.accounts import AccountRepository

    repo = AccountRepository(seeded)
    repo.add(Account(id="ACC3", name="Zerodha", institution="Zerodha",
                     account_type="DEMAT", currency="INR", is_active=True))
    repo.add(Account(id="ACC2", name="Axis savings", institution="Axis Bank",
                     account_type="SAVINGS", currency="INR", is_active=True))
    repo.add(Account(id="ACC9", name="Closed demat", institution="Old broker",
                     account_type="DEMAT", currency="INR", is_active=False))
    seeded.commit()

    names = [a.name for a in repo.list_active()]
    assert "Closed demat" not in names
    assert names == sorted(names), "list_active must order by name"
    assert {"Axis savings", "Zerodha"} <= set(names)


def test_find_reversal_of_returns_the_reversing_entry_id_or_none(seeded):
    repo = TransactionRepository(seeded)
    original = txn("T1", date(2021, 3, 12), "240", "1102.40")
    repo.add(original)
    seeded.commit()
    assert repo.find_reversal_of("T1") is None

    mirror = txn("T2", date(2021, 3, 12), "240", "1102.40")
    mirror.reverses_txn_id = "T1"
    repo.add(mirror)
    seeded.commit()

    assert repo.find_reversal_of("T1") == "T2"
    assert repo.find_reversal_of("T2") is None


def test_list_transacted_account_ids_is_distinct_sorted_and_date_bounded(seeded):
    from ledger.models import Account

    seeded.add(Account(id="ACC2", name="Upstox", institution="Upstox",
                       account_type="DEMAT", currency="INR"))
    seeded.commit()

    repo = TransactionRepository(seeded)
    for i, (acct, day) in enumerate([
        ("ACC1", date(2021, 3, 12)),
        ("ACC1", date(2022, 1, 1)),   # same account twice -> must dedupe
        ("ACC2", date(2022, 6, 1)),
        ("ACC1", date(2027, 1, 1)),   # after the cutoff -> must be excluded
    ]):
        row = txn(f"X{i}", day, "10", "100")
        row.account_id = acct
        repo.add(row)
    seeded.commit()

    got = repo.list_transacted_account_ids("HDFCBANK", date(2026, 1, 1))
    assert got == ["ACC1", "ACC2"]
    assert repo.list_transacted_account_ids("HDFCBANK", date(2020, 1, 1)) == []


def test_by_isin_finds_an_instrument_and_returns_none_when_absent(seeded):
    from ledger.repositories.instruments import InstrumentRepository

    repo = InstrumentRepository(seeded)

    found = repo.by_isin("INE040A01034")
    assert found is not None and found.id == "HDFCBANK"
    assert repo.by_isin("INE999999999") is None


def test_external_ref_dedupe_check(seeded):
    repo = TransactionRepository(seeded)
    repo.add(txn("T1", date(2021, 3, 12), "240", "1102.40", external_ref="zer:abc123"))
    seeded.commit()

    assert repo.exists_external_ref("zer:abc123") is True
    assert repo.exists_external_ref("zer:nope") is False
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/bin/pytest backend/tests/repositories -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'ledger.repositories'`

- [ ] **Step 3: Implement the repositories**

`backend/src/ledger/repositories/__init__.py`: empty file.

`backend/src/ledger/repositories/transactions.py`:
```python
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ledger.models import Transaction


class TransactionRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, txn: Transaction) -> Transaction:
        self.session.add(txn)
        return txn

    def get(self, txn_id: str) -> Transaction | None:
        return self.session.get(Transaction, txn_id)

    def list_for_replay(self, instrument_id: str | None = None) -> list[Transaction]:
        stmt = select(Transaction).order_by(
            Transaction.trade_date, Transaction.id
        )
        if instrument_id is not None:
            stmt = stmt.where(Transaction.instrument_id == instrument_id)
        return list(self.session.scalars(stmt))

    def exists_external_ref(self, external_ref: str) -> bool:
        stmt = select(Transaction.id).where(
            Transaction.external_ref == external_ref
        ).limit(1)
        return self.session.scalar(stmt) is not None

    def find_reversal_of(self, txn_id: str) -> str | None:
        """Return the id of the entry reversing `txn_id`, or None."""
        stmt = select(Transaction.id).where(
            Transaction.reverses_txn_id == txn_id
        ).limit(1)
        return self.session.scalar(stmt)

    def list_transacted_account_ids(
        self, instrument_id: str, on_or_before: date
    ) -> list[str]:
        """Accounts with any transaction in this instrument up to that date.

        Deliberately "transacted", not "holding": deriving an as-of holding
        needs a replay, which is not a repository's job. A corporate action
        booked for an account that has since exited is a no-op at replay time,
        because the entitlement comes from the actual lot list.
        """
        stmt = (
            select(Transaction.account_id)
            .where(Transaction.instrument_id == instrument_id)
            .where(Transaction.trade_date <= on_or_before)
            .distinct()
        )
        return sorted(self.session.scalars(stmt))
```

`backend/src/ledger/repositories/accounts.py`:
```python
from sqlalchemy import select
from sqlalchemy.orm import Session

from ledger.models import Account


class AccountRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, account: Account) -> Account:
        self.session.add(account)
        return account

    def get(self, account_id: str) -> Account | None:
        return self.session.get(Account, account_id)

    def list_active(self) -> list[Account]:
        stmt = select(Account).where(Account.is_active.is_(True)).order_by(Account.name)
        return list(self.session.scalars(stmt))
```

`backend/src/ledger/repositories/instruments.py`:
```python
from sqlalchemy import select
from sqlalchemy.orm import Session

from ledger.models import Instrument


class InstrumentRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, instrument: Instrument) -> Instrument:
        self.session.add(instrument)
        return instrument

    def get(self, instrument_id: str) -> Instrument | None:
        return self.session.get(Instrument, instrument_id)

    def by_isin(self, isin: str) -> Instrument | None:
        stmt = select(Instrument).where(Instrument.isin == isin)
        return self.session.scalar(stmt)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest backend/tests/repositories -v`
Expected: all 8 tests PASS

- [ ] **Step 5: Commit**

```bash
git add backend/src/ledger/repositories backend/tests/conftest.py backend/tests/repositories
git commit -m "feat: repositories for accounts, instruments and transactions"
```

---

### Task 8: Ledger service — booking and reversal

**Files:**
- Create: `backend/src/ledger/services/__init__.py`, `backend/src/ledger/services/ledger_service.py`
- Test: `backend/tests/services/test_ledger_service.py`

**Interfaces:**
- Consumes: `ledger.repositories.transactions.TransactionRepository`, `ledger.domain.enums.{TxnType, TxnSource}`, `ledger.domain.money.*`, `ledger.models.Transaction`
- Produces:
  - `LedgerService(session)` with `.book(account_id, instrument_id, txn_type, trade_date, quantity, price, fees=ZERO, taxes=ZERO, notes=None, external_ref=None, source=TxnSource.MANUAL, ratio_from=None, ratio_to=None) -> Transaction`
  - `.reverse(txn_id: str, reason: str) -> Transaction`
  - `DuplicateExternalRef(Exception)`, `AlreadyReversed(Exception)`, `TransactionNotFound(Exception)`

- [ ] **Step 1: Write the failing tests**

`backend/tests/services/__init__.py`: empty file.

`backend/tests/services/test_ledger_service.py`:
```python
from datetime import date
from decimal import Decimal

import pytest

from ledger.domain.enums import TxnType
from ledger.services.ledger_service import (
    AlreadyReversed,
    DuplicateExternalRef,
    LedgerService,
    TransactionNotFound,
)


def test_book_computes_amounts_and_persists(seeded):
    svc = LedgerService(seeded)
    t = svc.book(
        account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
        trade_date=date(2021, 3, 12), quantity=Decimal("240"),
        price=Decimal("1102.40"), fees=Decimal("24.50"),
    )
    seeded.commit()

    assert t.gross_amount == Decimal("264576.00")
    assert t.net_amount == Decimal("264600.50")  # buy: fees add to outlay


def test_sell_nets_fees_out_of_proceeds(seeded):
    svc = LedgerService(seeded)
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
             trade_date=date(2021, 3, 12), quantity=Decimal("240"),
             price=Decimal("1102.40"))
    t = svc.book(
        account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.SELL,
        trade_date=date(2026, 9, 19), quantity=Decimal("100"),
        price=Decimal("1542.80"), fees=Decimal("30.00"),
    )
    seeded.commit()

    assert t.gross_amount == Decimal("154280.00")
    assert t.net_amount == Decimal("154250.00")


def test_duplicate_external_ref_is_rejected(seeded):
    svc = LedgerService(seeded)
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
             trade_date=date(2021, 3, 12), quantity=Decimal("10"),
             price=Decimal("100"), external_ref="zer:abc")
    seeded.commit()

    with pytest.raises(DuplicateExternalRef, match="zer:abc"):
        svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
                 trade_date=date(2021, 3, 12), quantity=Decimal("10"),
                 price=Decimal("100"), external_ref="zer:abc")


def test_reverse_creates_a_mirror_row_and_leaves_the_original(seeded):
    svc = LedgerService(seeded)
    original = svc.book(account_id="ACC1", instrument_id="HDFCBANK",
                        txn_type=TxnType.BUY, trade_date=date(2021, 3, 12),
                        quantity=Decimal("240"), price=Decimal("1102.40"))
    seeded.commit()

    rev = svc.reverse(original.id, reason="wrong quantity")
    seeded.commit()

    assert rev.reverses_txn_id == original.id
    assert rev.quantity == original.quantity
    assert rev.txn_type == original.txn_type
    assert "wrong quantity" in rev.notes
    # the original is still there, untouched
    assert svc.repo.get(original.id).quantity == Decimal("240.0000")


def test_a_transaction_cannot_be_reversed_twice(seeded):
    svc = LedgerService(seeded)
    original = svc.book(account_id="ACC1", instrument_id="HDFCBANK",
                        txn_type=TxnType.BUY, trade_date=date(2021, 3, 12),
                        quantity=Decimal("10"), price=Decimal("100"))
    seeded.commit()
    svc.reverse(original.id, reason="first")
    seeded.commit()

    with pytest.raises(AlreadyReversed):
        svc.reverse(original.id, reason="second")


def test_reversing_an_unknown_transaction_raises(seeded):
    svc = LedgerService(seeded)
    with pytest.raises(TransactionNotFound):
        svc.reverse("nope", reason="x")


def test_float_inputs_are_rejected_at_the_service_boundary(seeded):
    svc = LedgerService(seeded)
    with pytest.raises(TypeError, match="float"):
        svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
                 trade_date=date(2021, 3, 12), quantity=Decimal("10"), price=100.5)
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/bin/pytest backend/tests/services -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'ledger.services'`

- [ ] **Step 3: Implement ledger_service.py**

`backend/src/ledger/services/__init__.py`: empty file.

`backend/src/ledger/services/ledger_service.py`:
```python
"""Booking and correcting ledger entries.

The ledger is append-only, so a correction is a reversing entry that mirrors the
original, followed by a fresh correct entry. Both rows stay forever; derivation
ignores the pair. That is what gives a complete audit trail without ever making a
past figure irreproducible.
"""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from ledger.domain.enums import RECEIPTS, TxnSource, TxnType
from ledger.domain.money import ZERO, money, price as to_price, quantity as to_quantity
from ledger.models import Transaction
from ledger.repositories.transactions import TransactionRepository


class DuplicateExternalRef(Exception):
    """Raised when a transaction with the same external reference already exists."""


class AlreadyReversed(Exception):
    """Raised when a transaction has already been reversed."""


class TransactionNotFound(Exception):
    """Raised when the referenced transaction does not exist."""


class LedgerService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.repo = TransactionRepository(session)

    def book(
        self,
        account_id: str,
        instrument_id: str | None,
        txn_type: TxnType,
        trade_date: date,
        quantity: Decimal,
        price: Decimal,
        fees: Decimal = ZERO,
        taxes: Decimal = ZERO,
        notes: str | None = None,
        external_ref: str | None = None,
        source: TxnSource = TxnSource.MANUAL,
        ratio_from: int | None = None,
        ratio_to: int | None = None,
        settlement_date: date | None = None,
        amount: Decimal | None = None,
    ) -> Transaction:
        """Book a transaction.

        `amount`, when given, IS the gross. Cash events -- a dividend, an
        interest credit, a contribution -- carry a rupee figure with no
        quantity and no price, so deriving gross from quantity * price would
        record them as zero. Trades leave `amount` unset and gross is derived
        as usual.
        """
        if external_ref and self.repo.exists_external_ref(external_ref):
            raise DuplicateExternalRef(
                f"a transaction with external_ref {external_ref!r} already exists"
            )

        qty = to_quantity(quantity)
        px = to_price(price)
        fee = money(fees)
        tax = money(taxes)

        gross = money(amount) if amount is not None else money(qty * px)
        # On a receipt -- a sale, a dividend, an interest credit, a withdrawal
        # -- fees and taxes reduce what actually arrives. TDS withheld on a
        # dividend means less money reaches you, not more. Everywhere else the
        # money is going out, and a fee increases the outlay.
        if txn_type in RECEIPTS:
            net = money(gross - fee - tax)
        else:
            net = money(gross + fee + tax)

        txn = Transaction(
            id=str(uuid.uuid4()),
            account_id=account_id,
            instrument_id=instrument_id,
            txn_type=txn_type.value,
            trade_date=trade_date,
            settlement_date=settlement_date,
            quantity=qty,
            price=px,
            gross_amount=gross,
            fees=fee,
            taxes=tax,
            net_amount=net,
            currency="INR",
            notes=notes,
            source=source.value,
            external_ref=external_ref,
            ratio_from=ratio_from,
            ratio_to=ratio_to,
        )
        return self.repo.add(txn)

    def reverse(self, txn_id: str, reason: str) -> Transaction:
        original = self.repo.get(txn_id)
        if original is None:
            raise TransactionNotFound(f"no transaction with id {txn_id!r}")

        if original.reverses_txn_id is not None:
            raise ValueError(
                f"transaction {txn_id!r} is itself a reversing entry; "
                "book a fresh correct entry rather than reversing a reversal"
            )

        existing = self.repo.find_reversal_of(txn_id)
        if existing is not None:
            raise AlreadyReversed(
                f"transaction {txn_id!r} was already reversed by {existing!r}"
            )

        mirror = Transaction(
            id=str(uuid.uuid4()),
            account_id=original.account_id,
            instrument_id=original.instrument_id,
            txn_type=original.txn_type,
            trade_date=original.trade_date,
            settlement_date=original.settlement_date,
            quantity=original.quantity,
            price=original.price,
            gross_amount=original.gross_amount,
            fees=original.fees,
            taxes=original.taxes,
            net_amount=original.net_amount,
            currency=original.currency,
            ratio_from=original.ratio_from,
            ratio_to=original.ratio_to,
            notes=f"Reversal of {txn_id}: {reason}",
            source=TxnSource.SYSTEM.value,
            reverses_txn_id=txn_id,
        )
        return self.repo.add(mirror)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest backend/tests/services -v`
Expected: all 7 tests PASS

- [ ] **Step 5: Write the failing test for corporate action application**

Append to `backend/tests/services/test_ledger_service.py`:
```python
def test_applying_a_split_books_one_transaction_per_holding_account(seeded):
    from ledger.models import Account, CorporateAction

    seeded.add(Account(id="ACC2", name="Upstox", institution="Upstox",
                       account_type="DEMAT", currency="INR"))
    seeded.commit()

    svc = LedgerService(seeded)
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
             trade_date=date(2021, 3, 12), quantity=Decimal("100"),
             price=Decimal("1000"))
    svc.book(account_id="ACC2", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
             trade_date=date(2021, 3, 12), quantity=Decimal("50"),
             price=Decimal("1000"))
    seeded.commit()

    action = CorporateAction(id="CA1", instrument_id="HDFCBANK", action_type="SPLIT",
                             ex_date=date(2024, 1, 1), ratio_from=1, ratio_to=5)
    seeded.add(action)
    seeded.commit()

    booked = svc.apply_corporate_action(action)
    seeded.commit()

    assert len(booked) == 2
    assert {t.account_id for t in booked} == {"ACC1", "ACC2"}
    assert all(t.txn_type == "SPLIT" for t in booked)
    assert all(t.ratio_from == 1 and t.ratio_to == 5 for t in booked)


def test_applying_the_same_action_twice_books_nothing_the_second_time(seeded):
    from ledger.models import CorporateAction

    svc = LedgerService(seeded)
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
             trade_date=date(2021, 3, 12), quantity=Decimal("100"),
             price=Decimal("1000"))
    seeded.commit()

    action = CorporateAction(id="CA1", instrument_id="HDFCBANK", action_type="BONUS",
                             ex_date=date(2024, 1, 1), ratio_from=1, ratio_to=1)
    seeded.add(action)
    seeded.commit()

    assert len(svc.apply_corporate_action(action)) == 1
    seeded.commit()
    assert svc.apply_corporate_action(action) == []


def test_a_dividend_nets_tds_out_of_the_amount_received(seeded):
    """The gap this closes: gross came from quantity * price, which a cash
    event does not have, so a dividend recorded as its own TDS."""
    svc = LedgerService(seeded)
    t = svc.book(
        account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.DIVIDEND,
        trade_date=date(2026, 6, 1), quantity=Decimal("0"), price=Decimal("0"),
        amount=Decimal("5000"), taxes=Decimal("500"),
    )
    seeded.commit()

    assert t.gross_amount == Decimal("5000.00")
    assert t.net_amount == Decimal("4500.00")


def test_a_contribution_adds_its_fee_to_the_outlay(seeded):
    svc = LedgerService(seeded)
    t = svc.book(
        account_id="ACC1", instrument_id=None, txn_type=TxnType.CONTRIBUTION,
        trade_date=date(2026, 6, 1), quantity=Decimal("0"), price=Decimal("0"),
        amount=Decimal("10000"), fees=Decimal("50"),
    )
    seeded.commit()

    assert t.net_amount == Decimal("10050.00")


def test_an_explicit_amount_overrides_quantity_times_price(seeded):
    svc = LedgerService(seeded)
    t = svc.book(
        account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.INTEREST,
        trade_date=date(2026, 6, 1), quantity=Decimal("99"), price=Decimal("99"),
        amount=Decimal("123.45"),
    )
    seeded.commit()

    assert t.gross_amount == Decimal("123.45")


def test_a_reversing_entry_cannot_itself_be_reversed(seeded):
    """Reversing a reversal writes an audit row with no effect: replay drops
    any row carrying reverses_txn_id, so it never restores the original.
    The primitive for undoing a correction is booking a fresh entry."""
    svc = LedgerService(seeded)
    original = svc.book(account_id="ACC1", instrument_id="HDFCBANK",
                        txn_type=TxnType.BUY, trade_date=date(2021, 3, 12),
                        quantity=Decimal("10"), price=Decimal("100"))
    seeded.commit()
    mirror = svc.reverse(original.id, reason="wrong quantity")
    seeded.commit()

    with pytest.raises(ValueError, match="itself a reversing entry"):
        svc.reverse(mirror.id, reason="changed my mind")


def test_an_unsupported_corporate_action_type_is_rejected(seeded):
    from ledger.models import CorporateAction

    svc = LedgerService(seeded)
    action = CorporateAction(id="CA9", instrument_id="HDFCBANK",
                             action_type="MERGER_IN", ex_date=date(2024, 1, 1),
                             ratio_from=1, ratio_to=1)
    seeded.add(action)
    seeded.commit()

    with pytest.raises(ValueError, match="not applicable in Phase 1"):
        svc.apply_corporate_action(action)


def test_an_action_on_an_unheld_instrument_books_nothing(seeded):
    from ledger.models import CorporateAction

    svc = LedgerService(seeded)
    action = CorporateAction(id="CA1", instrument_id="HDFCBANK", action_type="SPLIT",
                             ex_date=date(2024, 1, 1), ratio_from=1, ratio_to=5)
    seeded.add(action)
    seeded.commit()

    assert svc.apply_corporate_action(action) == []
```

- [ ] **Step 6: Run it to verify it fails**

Run: `.venv/bin/pytest backend/tests/services/test_ledger_service.py -v`
Expected: FAIL with `AttributeError: 'LedgerService' object has no attribute 'apply_corporate_action'`

- [ ] **Step 7: Implement corporate action application**

Add to the imports at the top of `backend/src/ledger/services/ledger_service.py`:
```python
from ledger.models import CorporateAction
```

Add this method to `LedgerService`:
```python
    def apply_corporate_action(self, action: CorporateAction) -> list[Transaction]:
        """Book one SPLIT or BONUS transaction per account holding the instrument.

        The corporate action row records what the registrar did; the ledger
        records its effect on this portfolio. Keeping them separate means a
        wrongly-entered action is corrected by reversing the transactions it
        produced, without the action itself becoming un-auditable.

        Idempotent: an action already applied to an account books nothing more,
        so re-running a corporate action feed is safe.
        """
        action_type = TxnType(action.action_type)
        if action_type not in (TxnType.SPLIT, TxnType.BONUS):
            raise ValueError(
                f"{action.action_type!r} is not applicable in Phase 1; "
                "only SPLIT and BONUS are supported"
            )

        account_ids = self.repo.list_transacted_account_ids(
            action.instrument_id, action.ex_date
        )

        booked: list[Transaction] = []
        for account_id in account_ids:
            external_ref = f"ca:{action.id}:{account_id}"
            if self.repo.exists_external_ref(external_ref):
                continue
            booked.append(
                self.book(
                    account_id=account_id,
                    instrument_id=action.instrument_id,
                    txn_type=action_type,
                    trade_date=action.ex_date,
                    quantity=ZERO,
                    price=ZERO,
                    notes=action.description or f"{action.action_type} {action.ratio_from}:{action.ratio_to}",
                    external_ref=external_ref,
                    source=TxnSource.SYSTEM,
                    ratio_from=action.ratio_from,
                    ratio_to=action.ratio_to,
                )
            )
        return booked
```

- [ ] **Step 8: Run the tests to verify they pass**

Run: `.venv/bin/pytest backend/tests/services -v`
Expected: all 15 tests PASS

- [ ] **Step 9: Commit**

```bash
git add backend/src/ledger/services backend/tests/services
git commit -m "feat: ledger service with reversing entries and corporate action application"
```

---

### Task 9: Recompute service and CLI

**Files:**
- Create: `backend/src/ledger/services/recompute.py`, `backend/src/ledger/cli.py`
- Test: `backend/tests/services/test_recompute.py`

**Interfaces:**
- Consumes: `ledger.domain.replay.{LedgerEvent, replay}`, `ledger.repositories.transactions.TransactionRepository`, `ledger.models.{TaxLot, LotConsumption}`
- Produces:
  - `RecomputeService(session)` with `.rebuild(instrument_id: str | None = None) -> RebuildReport`
  - `RebuildReport(lots_written: int, consumptions_written: int, positions: int)` — frozen dataclass
  - `ledger.cli.app` — a Typer app exposing `recompute` and `positions`

- [ ] **Step 1: Write the failing tests**

`backend/tests/services/test_recompute.py`:
```python
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select

from ledger.domain.enums import TxnType
from ledger.models import LotConsumption, TaxLot
from ledger.services.ledger_service import LedgerService
from ledger.services.recompute import RecomputeService


def buy(svc, day, qty, px):
    return svc.book(account_id="ACC1", instrument_id="HDFCBANK",
                    txn_type=TxnType.BUY, trade_date=day,
                    quantity=Decimal(qty), price=Decimal(px))


def test_rebuild_writes_one_lot_per_buy(seeded):
    svc = LedgerService(seeded)
    buy(svc, date(2021, 3, 12), "240", "1102.40")
    buy(svc, date(2023, 8, 8), "180", "1318.60")
    seeded.commit()

    report = RecomputeService(seeded).rebuild()
    seeded.commit()

    assert report.lots_written == 2
    assert seeded.scalar(select(func.count()).select_from(TaxLot)) == 2


def test_cost_per_unit_is_derived_from_total_cost_not_copied(seeded):
    """cost_per_unit is persisted for reporting; total_cost is authoritative.

    Setting cost_per_unit = total_cost survived mutation testing because no
    test asserted it. Includes a cost that does not divide evenly, to pin the
    4dp rounding rather than only the tidy case.
    """
    svc = LedgerService(seeded)
    buy(svc, date(2021, 3, 12), "240", "1102.40")
    seeded.commit()
    RecomputeService(seeded).rebuild()
    seeded.commit()

    lot = seeded.scalar(select(TaxLot))
    assert lot.total_cost == Decimal("264576.00")
    assert lot.cost_per_unit == Decimal("1102.4000")
    assert lot.cost_per_unit != lot.total_cost


def test_cost_per_unit_rounds_to_four_places_when_it_does_not_divide(seeded):
    svc = LedgerService(seeded)
    # 3 units at 100.01 plus 1.00 of fees = 301.03, which is not divisible by 3.
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BUY,
             trade_date=date(2021, 3, 12), quantity=Decimal("3"),
             price=Decimal("100.01"), fees=Decimal("1"))
    seeded.commit()
    RecomputeService(seeded).rebuild()
    seeded.commit()

    lot = seeded.scalar(select(TaxLot))
    assert lot.total_cost == Decimal("301.03")
    assert lot.cost_per_unit == Decimal("100.3433")


def test_a_same_day_buy_and_sell_rebuilds_rather_than_crashing(seeded):
    """The end-to-end form of the ordering defect.

    Both bookings return fine; the failure only appeared at rebuild, and an
    unscoped rebuild replays every instrument in one call, so one bad pair
    took the entire portfolio view down.
    """
    svc = LedgerService(seeded)
    buy(svc, date(2026, 1, 5), "100", "1000")
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.SELL,
             trade_date=date(2026, 1, 5), quantity=Decimal("40"),
             price=Decimal("1500"))
    seeded.commit()

    report = RecomputeService(seeded).rebuild()
    seeded.commit()

    assert report.lots_written == 1
    assert report.consumptions_written == 1
    lot = seeded.scalar(select(TaxLot))
    assert lot.remaining_quantity == Decimal("60.0000")


def test_a_cash_event_with_no_instrument_produces_no_lot(seeded):
    """A cash-only row must not become a lot, and must not break the rebuild.

    ledger_events() filters NULL-instrument rows because LedgerEvent's
    instrument_id is non-optional and replay keys its working book on
    (account_id, instrument_id). books.setdefault runs for EVERY event
    regardless of type, so without the filter a None instrument id reaches
    that key and the closing sorted(books.items()) raises TypeError comparing
    None against a string. The filter is therefore load-bearing: it prevents a
    crash rather than a miscount, and this test fails against its removal.
    """
    svc = LedgerService(seeded)
    buy(svc, date(2021, 3, 12), "240", "1102.40")
    svc.book(account_id="ACC1", instrument_id=None, txn_type=TxnType.INTEREST,
             trade_date=date(2021, 6, 1), quantity=Decimal("0"),
             price=Decimal("0"), amount=Decimal("50"))
    seeded.commit()

    report = RecomputeService(seeded).rebuild()
    seeded.commit()

    assert report.lots_written == 1
    assert seeded.scalar(select(func.count()).select_from(TaxLot)) == 1
    assert seeded.scalar(select(TaxLot)).instrument_id == "HDFCBANK"


def test_rebuild_records_fifo_consumptions_for_a_sale(seeded):
    svc = LedgerService(seeded)
    buy(svc, date(2021, 3, 12), "240", "1102.40")
    buy(svc, date(2023, 8, 8), "180", "1318.60")
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.SELL,
             trade_date=date(2026, 9, 19), quantity=Decimal("300"),
             price=Decimal("1542.80"))
    seeded.commit()

    report = RecomputeService(seeded).rebuild()
    seeded.commit()

    assert report.consumptions_written == 2
    rows = list(seeded.scalars(select(LotConsumption).order_by(LotConsumption.id)))
    assert sum(r.quantity for r in rows) == Decimal("300.0000")


def test_rebuild_is_idempotent(seeded):
    svc = LedgerService(seeded)
    buy(svc, date(2021, 3, 12), "240", "1102.40")
    seeded.commit()

    rc = RecomputeService(seeded)
    rc.rebuild()
    seeded.commit()
    rc.rebuild()
    seeded.commit()

    assert seeded.scalar(select(func.count()).select_from(TaxLot)) == 1


def test_rebuild_after_a_reversal_reflects_the_corrected_state(seeded):
    svc = LedgerService(seeded)
    good = buy(svc, date(2021, 3, 12), "240", "1102.40")
    bad = buy(svc, date(2022, 1, 1), "999", "1.00")
    seeded.commit()
    svc.reverse(bad.id, reason="fat finger")
    seeded.commit()

    RecomputeService(seeded).rebuild()
    seeded.commit()

    lots = list(seeded.scalars(select(TaxLot)))
    assert len(lots) == 1
    assert lots[0].open_txn_id == good.id


def test_a_fully_sold_lot_is_written_as_closed(seeded):
    svc = LedgerService(seeded)
    buy(svc, date(2021, 3, 12), "240", "1102.40")
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.SELL,
             trade_date=date(2026, 9, 19), quantity=Decimal("240"),
             price=Decimal("1542.80"))
    seeded.commit()

    RecomputeService(seeded).rebuild()
    seeded.commit()

    lot = seeded.scalar(select(TaxLot))
    assert lot.is_closed is True
    assert lot.remaining_quantity == Decimal("0.0000")
    assert lot.original_quantity == Decimal("240.0000")


def test_consumptions_link_back_to_the_sell_transaction(seeded):
    svc = LedgerService(seeded)
    buy(svc, date(2021, 3, 12), "240", "1102.40")
    sell = svc.book(account_id="ACC1", instrument_id="HDFCBANK",
                    txn_type=TxnType.SELL, trade_date=date(2026, 9, 19),
                    quantity=Decimal("100"), price=Decimal("1542.80"))
    seeded.commit()

    RecomputeService(seeded).rebuild()
    seeded.commit()

    row = seeded.scalar(select(LotConsumption))
    assert row.sell_txn_id == sell.id


def test_rebuilding_one_instrument_leaves_other_instruments_intact(seeded):
    """A scoped rebuild must not destroy derived state it is not rebuilding.

    The deletes were originally unconditional while the replay was scoped, so
    `recompute --instrument X` wiped every instrument's lots and rebuilt only
    X's. The ledger could restore them, but nothing said so at the time.
    """
    from sqlalchemy import func

    from ledger.models import Instrument

    seeded.add(Instrument(id="INFY", isin="INE009A01021", symbol="INFY",
                          name="Infosys", asset_class="EQUITY",
                          valuation_method="MARKET_PRICE", currency="INR"))
    seeded.commit()

    svc = LedgerService(seeded)
    buy(svc, date(2021, 3, 12), "240", "1102.40")
    svc.book(account_id="ACC1", instrument_id="INFY", txn_type=TxnType.BUY,
             trade_date=date(2021, 3, 12), quantity=Decimal("50"),
             price=Decimal("900"))
    seeded.commit()

    rc = RecomputeService(seeded)
    rc.rebuild()
    seeded.commit()
    assert seeded.scalar(select(func.count()).select_from(TaxLot)) == 2

    rc.rebuild(instrument_id="HDFCBANK")
    seeded.commit()

    by_instrument = dict(
        seeded.execute(
            select(TaxLot.instrument_id, func.count()).group_by(TaxLot.instrument_id)
        ).all()
    )
    assert by_instrument == {"HDFCBANK": 1, "INFY": 1}


def test_remaining_quantity_reflects_partial_consumption(seeded):
    svc = LedgerService(seeded)
    buy(svc, date(2021, 3, 12), "240", "1102.40")
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.SELL,
             trade_date=date(2026, 9, 19), quantity=Decimal("100"),
             price=Decimal("1542.80"))
    seeded.commit()

    RecomputeService(seeded).rebuild()
    seeded.commit()

    lot = seeded.scalar(select(TaxLot))
    assert lot.original_quantity == Decimal("240.0000")
    assert lot.remaining_quantity == Decimal("140.0000")
    assert lot.is_closed is False
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/bin/pytest backend/tests/services/test_recompute.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'ledger.services.recompute'`

- [ ] **Step 3: Implement recompute.py**

`backend/src/ledger/services/recompute.py`:
```python
"""Rebuild all derived state from the ledger.

Tax lots, consumptions and positions are a cache of one pure function applied to
the transaction table. This service drops that cache and recomputes it, which is
the recovery path for any derived-state corruption and the reason a correction
can be booked years after the fact.
"""

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ledger.domain.enums import TxnType
from ledger.domain.money import ZERO, price
from ledger.domain.replay import LedgerEvent, replay
from ledger.models import LotConsumption, TaxLot
from ledger.repositories.transactions import TransactionRepository


@dataclass(frozen=True, slots=True)
class RebuildReport:
    lots_written: int
    consumptions_written: int
    positions: int


class RecomputeService:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.repo = TransactionRepository(session)

    def ledger_events(self, instrument_id: str | None = None) -> list[LedgerEvent]:
        rows = self.repo.list_for_replay(instrument_id=instrument_id)
        return [
            LedgerEvent(
                txn_id=r.id,
                txn_type=TxnType(r.txn_type),
                trade_date=r.trade_date,
                account_id=r.account_id,
                instrument_id=r.instrument_id,
                quantity=Decimal(r.quantity),
                price=Decimal(r.price),
                fees=Decimal(r.fees),
                ratio_from=r.ratio_from,
                ratio_to=r.ratio_to,
                reverses_txn_id=r.reverses_txn_id,
                created_at=r.created_at,
            )
            for r in rows
            if r.instrument_id is not None
        ]

    def rebuild(self, instrument_id: str | None = None) -> RebuildReport:
        events = self.ledger_events(instrument_id)
        result = replay(events)

        # Drop the derived cache, scoped to match what is about to be rebuilt.
        # Consumptions reference lots, so they go first. Deleting unconditionally
        # while replaying only one instrument would wipe every OTHER instrument's
        # lots and never rebuild them -- recoverable, since the ledger is the
        # source of truth, but silently destructive in the meantime.
        if instrument_id is None:
            self.session.execute(delete(LotConsumption))
            self.session.execute(delete(TaxLot))
        else:
            scoped_lots = select(TaxLot.id).where(
                TaxLot.instrument_id == instrument_id
            )
            self.session.execute(
                delete(LotConsumption).where(
                    LotConsumption.tax_lot_id.in_(scoped_lots)
                )
            )
            self.session.execute(
                delete(TaxLot).where(TaxLot.instrument_id == instrument_id)
            )
        self.session.flush()

        # replay reports every lot it opened, closed ones included, so there is
        # nothing to reconstruct here — write them as given.
        lot_ids: dict[str, str] = {}
        for lot in result.lots:
            lot_id = str(uuid.uuid4())
            lot_ids[lot.lot_id] = lot_id
            self.session.add(
                TaxLot(
                    id=lot_id,
                    account_id=lot.account_id,
                    instrument_id=lot.instrument_id,
                    open_txn_id=lot.lot_id,
                    acquired_on=lot.acquired_on,
                    original_quantity=lot.original_quantity,
                    remaining_quantity=lot.remaining_quantity,
                    # cost_per_unit is persisted for reporting convenience
                    # only; total_cost is the authoritative figure.
                    cost_per_unit=(
                        price(lot.total_cost / lot.original_quantity)
                        if lot.original_quantity > ZERO
                        else ZERO
                    ),
                    total_cost=lot.total_cost,
                    is_closed=lot.remaining_quantity <= ZERO,
                )
            )

        self.session.flush()

        for c in result.consumptions:
            self.session.add(
                LotConsumption(
                    id=str(uuid.uuid4()),
                    sell_txn_id=c.sell_txn_id,
                    tax_lot_id=lot_ids[c.lot_id],
                    quantity=c.quantity,
                    proceeds=c.proceeds,
                    cost_basis=c.cost_basis,
                    realized_gain=c.realized_gain,
                    holding_days=c.holding_days,
                )
            )

        return RebuildReport(
            lots_written=len(result.lots),
            consumptions_written=len(result.consumptions),
            positions=len(result.positions),
        )
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/pytest backend/tests -v`
Expected: all 12 tests in this file PASS, and the full suite stays green

- [ ] **Step 5: Implement the CLI**

`backend/src/ledger/cli.py`:
```python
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
```

Register it in `pyproject.toml` under `[project]`:
```toml
[project.scripts]
ledger = "ledger.cli:app"
```

- [ ] **Step 6: Verify the CLI runs**

```bash
.venv/bin/pip install -q -e ".[dev]"
.venv/bin/ledger recompute
.venv/bin/ledger positions
```

Expected: `recompute` prints a counts line; `positions` prints one line per open position (or nothing on an empty database).

- [ ] **Step 7: Commit**

```bash
git add -A
git commit -m "feat: recompute service and ledger CLI"
```

---

### Task 10: REST API for accounts, instruments and transactions

**Files:**
- Create: `backend/src/ledger/api/{__init__,app,schemas}.py`, `backend/src/ledger/api/routers/{__init__,accounts,instruments,transactions}.py`
- Test: `backend/tests/api/test_transactions_api.py`

**Interfaces:**
- Consumes: `ledger.services.ledger_service.LedgerService`, `ledger.repositories.*`, `ledger.db.SessionLocal`
- Produces: `ledger.api.app.create_app() -> FastAPI`

- [ ] **Step 1: Write the failing tests**

`backend/tests/api/__init__.py`: empty file.

`backend/tests/api/test_transactions_api.py`:
```python
import pytest
from fastapi.testclient import TestClient

from ledger.api.app import create_app


@pytest.fixture
def client(seeded):
    return TestClient(create_app())


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_create_and_list_a_transaction(client):
    r = client.post("/transactions", json={
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": "240", "price": "1102.40",
    })
    assert r.status_code == 201, r.text
    assert r.json()["gross_amount"] == "264576.00"

    listing = client.get("/transactions")
    assert listing.status_code == 200
    assert len(listing.json()) == 1


def test_money_crosses_the_wire_as_a_json_string_not_a_number(client):
    """Assert the raw wire text, not the parsed body.

    json.loads gives a str either way once the value is already quoted, so a
    parsed-value check cannot distinguish a quoted string from a bare number
    -- and a bare number is what every client would read back as a float,
    reintroducing exactly the imprecision the schema exists to prevent. This
    pins the contract regardless of which mechanism produces it.
    """
    import re

    client.post("/transactions", json={
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": "240", "price": "1102.40",
    })
    raw = client.get("/transactions").text

    for field, value in (
        ("quantity", "240.0000"),
        ("price", "1102.4000"),
        ("gross_amount", "264576.00"),
        ("net_amount", "264576.00"),
    ):
        quoted = rf'"{field}"\s*:\s*"{re.escape(value)}"'
        bare = rf'"{field}"\s*:\s*-?[0-9]'
        assert re.search(quoted, raw), f"{field} not a quoted string in: {raw[:200]}"
        assert not re.search(bare, raw), f"{field} emitted as a bare number"


def test_a_transaction_cannot_be_deleted(client):
    r = client.post("/transactions", json={
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": "240", "price": "1102.40",
    })
    txn_id = r.json()["id"]
    gone = client.delete(f"/transactions/{txn_id}")
    assert gone.status_code == 405
    assert "append-only" in gone.json()["detail"]


def test_reverse_endpoint_creates_a_mirror_row(client):
    r = client.post("/transactions", json={
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": "240", "price": "1102.40",
    })
    txn_id = r.json()["id"]

    rev = client.post(f"/transactions/{txn_id}/reverse", json={"reason": "wrong qty"})
    assert rev.status_code == 201, rev.text
    assert rev.json()["reverses_txn_id"] == txn_id
    assert len(client.get("/transactions").json()) == 2


def test_a_duplicate_external_ref_is_rejected_with_409(client):
    body = {
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": "10", "price": "100",
        "external_ref": "zer:abc123",
    }
    assert client.post("/transactions", json=body).status_code == 201
    second = client.post("/transactions", json=body)
    assert second.status_code == 409
    assert "zer:abc123" in second.json()["detail"]


def test_reversing_an_unknown_transaction_returns_404(client):
    r = client.post("/transactions/no-such-id/reverse", json={"reason": "x"})
    assert r.status_code == 404


def test_reversing_the_same_transaction_twice_returns_409(client):
    created = client.post("/transactions", json={
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": "10", "price": "100",
    })
    txn_id = created.json()["id"]

    first = client.post(f"/transactions/{txn_id}/reverse", json={"reason": "wrong qty"})
    assert first.status_code == 201

    second = client.post(f"/transactions/{txn_id}/reverse", json={"reason": "again"})
    assert second.status_code == 409


def test_a_dividend_can_be_booked_with_its_actual_amount(client):
    """Without `amount` the API cannot express a cash event's real value.

    A dividend has no quantity and no price, so gross would otherwise be
    derived as zero and the figure would have to be faked through
    quantity x price.
    """
    r = client.post("/transactions", json={
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "DIVIDEND",
        "trade_date": "2026-06-01", "quantity": "0", "price": "0",
        "amount": "5000", "taxes": "500",
    })
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["gross_amount"] == "5000.00"
    assert body["net_amount"] == "4500.00"


def test_money_sent_as_a_bare_json_number_is_rejected(client):
    """Responses send money quoted; requests must too.

    An unquoted JSON number is parsed as a float. A value a human typed
    survives, but a client that computes `qty * price` first can send
    19.999999999999996 and have it stored as an exact Decimal.
    """
    r = client.post("/transactions", json={
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": 240.5, "price": "1102.40",
    })
    assert r.status_code == 422
    assert "quoted JSON string" in r.text


def test_an_integer_amount_is_still_accepted(client):
    """Integers carry no fractional imprecision, so they are not rejected."""
    r = client.post("/transactions", json={
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": 240, "price": "1102.40",
    })
    assert r.status_code == 201, r.text
    assert r.json()["quantity"] == "240.0000"


def test_an_unknown_account_is_a_client_error_not_a_server_error(client):
    r = client.post("/transactions", json={
        "account_id": "NOPE", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": "10", "price": "100",
    })
    assert r.status_code == 400
    assert "NOPE" in r.json()["detail"]


def test_an_unknown_instrument_is_a_client_error_not_a_server_error(client):
    r = client.post("/transactions", json={
        "account_id": "ACC1", "instrument_id": "NOPE", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": "10", "price": "100",
    })
    assert r.status_code == 400
    assert "NOPE" in r.json()["detail"]


def test_reversing_a_reversing_entry_is_a_conflict_not_a_server_error(client):
    created = client.post("/transactions", json={
        "account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
        "trade_date": "2021-03-12", "quantity": "10", "price": "100",
    })
    mirror = client.post(
        f"/transactions/{created.json()['id']}/reverse", json={"reason": "wrong qty"}
    )
    assert mirror.status_code == 201

    again = client.post(
        f"/transactions/{mirror.json()['id']}/reverse", json={"reason": "undo"}
    )
    assert again.status_code == 409
    assert "reversing entry" in again.json()["detail"]


def test_list_transactions_filters_by_instrument_id(client):
    """The filter had no test at all, so ignoring it survived mutation."""
    client.post("/instruments", json={
        "id": "INFY", "name": "Infosys", "asset_class": "EQUITY",
        "valuation_method": "MARKET_PRICE", "isin": "INE009A01021",
    })
    for iid, qty in (("HDFCBANK", "10"), ("INFY", "5")):
        client.post("/transactions", json={
            "account_id": "ACC1", "instrument_id": iid, "txn_type": "BUY",
            "trade_date": "2021-03-12", "quantity": qty, "price": "100",
        })

    filtered = client.get("/transactions?instrument_id=INFY").json()
    assert len(filtered) == 1
    assert filtered[0]["instrument_id"] == "INFY"
    assert len(client.get("/transactions").json()) == 2


def test_validation_error_on_bad_payload(client):
    r = client.post("/transactions", json={"account_id": "ACC1"})
    assert r.status_code == 422


def test_list_accounts(client):
    r = client.get("/accounts")
    assert r.status_code == 200
    assert r.json()[0]["id"] == "ACC1"


def test_create_an_account(client):
    r = client.post("/accounts", json={
        "id": "ACC2", "name": "HDFC savings", "institution": "HDFC Bank",
        "account_type": "SAVINGS",
    })
    assert r.status_code == 201, r.text
    assert client.get("/accounts/ACC2").json()["name"] == "HDFC savings"


def test_duplicate_account_id_is_rejected(client):
    body = {"id": "ACC1", "name": "dupe", "institution": "X", "account_type": "DEMAT"}
    assert client.post("/accounts", json=body).status_code == 409


def test_create_an_instrument(client):
    r = client.post("/instruments", json={
        "id": "INFY", "name": "Infosys", "asset_class": "EQUITY",
        "valuation_method": "MARKET_PRICE", "isin": "INE009A01021", "symbol": "INFY",
    })
    assert r.status_code == 201, r.text
    assert client.get("/instruments/INFY").json()["name"] == "Infosys"


def test_duplicate_isin_is_rejected(client):
    r = client.post("/instruments", json={
        "id": "HDFCBANK2", "name": "HDFC Bank dupe", "asset_class": "EQUITY",
        "valuation_method": "MARKET_PRICE", "isin": "INE040A01034",
    })
    assert r.status_code == 409


def test_unknown_instrument_returns_404(client):
    assert client.get("/instruments/NOPE").status_code == 404
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/bin/pytest backend/tests/api -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'ledger.api'`

- [ ] **Step 3: Implement the schemas**

`backend/src/ledger/api/__init__.py`: empty file.

`backend/src/ledger/api/schemas.py`:
```python
from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, field_serializer

from ledger.domain.enums import AccountType, AssetClass, TxnType, ValuationMethod


def _reject_bare_float(v: object) -> object:
    """Ingress guard: money must arrive quoted (or as a bare integer).

    Responses already send money quoted, as a JSON string, so requests must
    too. An unquoted JSON number is parsed by Starlette as a Python float. A
    value a human typed by hand tends to survive round-tripping through a
    float, but a client that computes `qty * price` first can produce
    something like 19.999999999999996, which would then be stored as an
    exact Decimal -- silently defeating the precision guarantee this schema
    exists to provide. Plain integers are exempt: they carry no fractional
    part and so no binary-float imprecision to smuggle through.
    """
    if isinstance(v, float):
        raise ValueError(
            "money must be sent as a quoted JSON string (or a bare integer), "
            "not a bare JSON number"
        )
    return v


Money = Annotated[Decimal, BeforeValidator(_reject_bare_float)]


class TransactionCreate(BaseModel):
    account_id: str
    instrument_id: str | None = None
    txn_type: TxnType
    trade_date: date
    quantity: Money
    price: Money
    fees: Money = Decimal("0")
    taxes: Money = Decimal("0")
    amount: Money | None = None
    notes: str | None = None
    external_ref: str | None = None
    ratio_from: int | None = None
    ratio_to: int | None = None


class ReverseRequest(BaseModel):
    reason: str


class TransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    account_id: str
    instrument_id: str | None
    txn_type: str
    trade_date: date
    quantity: Decimal
    price: Decimal
    gross_amount: Decimal
    fees: Decimal
    taxes: Decimal
    net_amount: Decimal
    notes: str | None
    reverses_txn_id: str | None

    # Decimals serialize as JSON strings. A JSON number would be parsed as a
    # float by most clients, reintroducing exactly the imprecision the schema
    # exists to prevent.
    @field_serializer("quantity", "price", "gross_amount", "fees", "taxes", "net_amount")
    def _decimal_as_string(self, v: Decimal) -> str:
        return str(v)


class AccountCreate(BaseModel):
    id: str
    name: str
    institution: str
    account_type: AccountType
    currency: str = "INR"
    opened_on: date | None = None


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    institution: str
    account_type: str
    currency: str
    is_active: bool


class InstrumentCreate(BaseModel):
    id: str
    name: str
    asset_class: AssetClass
    valuation_method: ValuationMethod
    isin: str | None = None
    symbol: str | None = None
    exchange: str | None = None
    amfi_scheme_code: str | None = None
    sub_class: str | None = None
    currency: str = "INR"


class InstrumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    isin: str | None
    symbol: str | None
    name: str
    asset_class: str
    valuation_method: str
```

- [ ] **Step 4: Implement the routers and app**

`backend/src/ledger/api/routers/__init__.py`: empty file.

`backend/src/ledger/api/deps.py`:
```python
"""Shared FastAPI dependencies.

`get_session` lives here rather than inside a feature router, so the accounts
and instruments routers do not import the transactions module purely for
database plumbing.
"""

from collections.abc import Iterator

from sqlalchemy.orm import Session

from ledger.db import SessionLocal


def get_session() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session
```

`backend/src/ledger/api/routers/transactions.py`:
```python
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ledger.api.deps import get_session
from ledger.api.schemas import ReverseRequest, TransactionCreate, TransactionOut
from ledger.repositories.accounts import AccountRepository
from ledger.repositories.instruments import InstrumentRepository
from ledger.repositories.transactions import TransactionRepository
from ledger.services.ledger_service import (
    AlreadyReversed,
    DuplicateExternalRef,
    LedgerService,
    TransactionNotFound,
)

router = APIRouter(prefix="/transactions", tags=["transactions"])


@router.get("", response_model=list[TransactionOut])
def list_transactions(
    instrument_id: str | None = None, session: Session = Depends(get_session)
):
    return TransactionRepository(session).list_for_replay(instrument_id=instrument_id)


@router.post("", response_model=TransactionOut, status_code=status.HTTP_201_CREATED)
def create_transaction(body: TransactionCreate, session: Session = Depends(get_session)):
    # Check the referenced rows exist before booking. Without this the insert
    # fails on a foreign key and surfaces as a 500, which reads as a server
    # fault rather than the client error it is.
    if AccountRepository(session).get(body.account_id) is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, f"unknown account_id {body.account_id!r}"
        )
    if (
        body.instrument_id is not None
        and InstrumentRepository(session).get(body.instrument_id) is None
    ):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"unknown instrument_id {body.instrument_id!r}",
        )

    svc = LedgerService(session)
    try:
        txn = svc.book(
            account_id=body.account_id,
            instrument_id=body.instrument_id,
            txn_type=body.txn_type,
            trade_date=body.trade_date,
            quantity=body.quantity,
            price=body.price,
            fees=body.fees,
            taxes=body.taxes,
            amount=body.amount,
            notes=body.notes,
            external_ref=body.external_ref,
            ratio_from=body.ratio_from,
            ratio_to=body.ratio_to,
        )
    except DuplicateExternalRef as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except ValueError as exc:
        # money() rejects a non-finite value. That is bad input, not a fault.
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    session.commit()
    return txn


@router.delete("/{txn_id}", status_code=status.HTTP_405_METHOD_NOT_ALLOWED)
def delete_transaction(txn_id: str):
    """Registered deliberately so the refusal explains itself.

    Leaving the route off would return a bare 404, which reads as 'no such
    transaction' rather than 'this ledger does not delete'.
    """
    raise HTTPException(
        status.HTTP_405_METHOD_NOT_ALLOWED,
        "the ledger is append-only; POST to /transactions/{id}/reverse instead",
    )


@router.post(
    "/{txn_id}/reverse", response_model=TransactionOut, status_code=status.HTTP_201_CREATED
)
def reverse_transaction(
    txn_id: str, body: ReverseRequest, session: Session = Depends(get_session)
):
    svc = LedgerService(session)
    try:
        mirror = svc.reverse(txn_id, reason=body.reason)
    except TransactionNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except AlreadyReversed as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except ValueError as exc:
        # Raised when the target is itself a reversing entry. Reversing a
        # reversal never restores the original, so it is a client error --
        # unmapped it would surface as an opaque 500.
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    session.commit()
    return mirror
```

`backend/src/ledger/api/routers/accounts.py`:
```python
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ledger.api.deps import get_session
from ledger.api.schemas import AccountCreate, AccountOut
from ledger.models import Account
from ledger.repositories.accounts import AccountRepository

router = APIRouter(prefix="/accounts", tags=["accounts"])


@router.get("", response_model=list[AccountOut])
def list_accounts(session: Session = Depends(get_session)):
    return AccountRepository(session).list_active()


@router.get("/{account_id}", response_model=AccountOut)
def get_account(account_id: str, session: Session = Depends(get_session)):
    found = AccountRepository(session).get(account_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "account not found")
    return found


@router.post("", response_model=AccountOut, status_code=status.HTTP_201_CREATED)
def create_account(body: AccountCreate, session: Session = Depends(get_session)):
    repo = AccountRepository(session)
    if repo.get(body.id) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"account {body.id!r} exists")
    account = repo.add(
        Account(
            id=body.id,
            name=body.name,
            institution=body.institution,
            account_type=body.account_type.value,
            currency=body.currency,
            opened_on=body.opened_on,
            is_active=True,
        )
    )
    session.commit()
    return account
```

`backend/src/ledger/api/routers/instruments.py`:
```python
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ledger.api.deps import get_session
from ledger.api.schemas import InstrumentCreate, InstrumentOut
from ledger.models import Instrument
from ledger.repositories.instruments import InstrumentRepository

router = APIRouter(prefix="/instruments", tags=["instruments"])


@router.get("/{instrument_id}", response_model=InstrumentOut)
def get_instrument(instrument_id: str, session: Session = Depends(get_session)):
    found = InstrumentRepository(session).get(instrument_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "instrument not found")
    return found


@router.post("", response_model=InstrumentOut, status_code=status.HTTP_201_CREATED)
def create_instrument(body: InstrumentCreate, session: Session = Depends(get_session)):
    repo = InstrumentRepository(session)
    if repo.get(body.id) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"instrument {body.id!r} exists")
    if body.isin and repo.by_isin(body.isin) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"ISIN {body.isin!r} exists")
    instrument = repo.add(
        Instrument(
            id=body.id,
            isin=body.isin,
            symbol=body.symbol,
            exchange=body.exchange,
            amfi_scheme_code=body.amfi_scheme_code,
            name=body.name,
            asset_class=body.asset_class.value,
            sub_class=body.sub_class,
            valuation_method=body.valuation_method.value,
            currency=body.currency,
            is_active=True,
        )
    )
    session.commit()
    return instrument
```

`backend/src/ledger/api/app.py`:
```python
from fastapi import FastAPI

from ledger.api.routers import accounts, instruments, transactions


def create_app() -> FastAPI:
    app = FastAPI(title="Ledger — personal portfolio manager", version="0.1.0")

    @app.get("/health", tags=["meta"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(accounts.router)
    app.include_router(instruments.router)
    app.include_router(transactions.router)
    return app


app = create_app()
```

**Note on DELETE:** no delete route is registered for transactions. FastAPI
returns 405 Method Not Allowed for an unregistered method on a known path, which
is the correct answer for an append-only ledger — the test asserts this.

- [ ] **Step 5: Run the API tests**

Run: `.venv/bin/pytest backend/tests/api -v`
Expected: all 22 tests PASS

- [ ] **Step 6: Run the entire suite and confirm it is green**

Run: `.venv/bin/pytest backend/tests -v`
Expected: every test across domain, schema, repositories, services and api PASS

- [ ] **Step 7: Verify the API serves live**

```bash
.venv/bin/uvicorn ledger.api.app:app --port 8000 &
sleep 2
curl -s localhost:8000/health
curl -s localhost:8000/docs -o /dev/null -w "docs: %{http_code}\n"
kill %1
```

Expected: `{"status":"ok"}` and `docs: 200`

- [ ] **Step 8: Commit**

```bash
git add -A
git commit -m "feat: REST API for accounts, instruments and transactions"
```

---

## Phase 1 Definition of Done

- [ ] `docker compose up -d --wait` brings up a healthy Postgres 16
- [ ] `.venv/bin/pytest backend/tests` is fully green
- [ ] `alembic upgrade head` applies cleanly to an empty database
- [ ] `UPDATE`/`DELETE` on `transactions` is rejected by the database itself
- [ ] `ledger recompute` rebuilds all derived state from the ledger alone
- [ ] Booking, reversing, and recomputing returns the portfolio to its prior state exactly
- [ ] No `float` appears anywhere in a monetary path

## What Phase 1 deliberately does not do

Pricing, valuation, returns, tax classification, import, and backup are Phases
2 to 5. Phase 1's only job is a ledger that can be trusted and a derivation that
can be rerun.
