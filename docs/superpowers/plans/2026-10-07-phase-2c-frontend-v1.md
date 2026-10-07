# Phase 2c — Valuation Fixes and Frontend v1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix price carry-forward across split/bonus ex-dates, replace Yahoo with NSE's index file, add the endpoints a UI needs, and build the React frontend (Dashboard, Holdings, Instrument detail, Transactions, Setup).

**Architecture:** The pure domain core gains the ex-date price factor and the percentage/allocation math; services wire it to the DB; FastAPI exposes summary, holdings, lots and a price-refresh endpoint, and rebuilds `daily_valuations` after every write. A Vite + React + TypeScript app in `frontend/` consumes the API through types generated from a committed OpenAPI snapshot; money stays a decimal string end to end.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16, pytest. Node 24, Vite 7, React 19, TypeScript 5.9, React Router 7, TanStack Query 5, Tailwind CSS 4, Recharts 3, Vitest 3, Testing Library, MSW 2, Playwright.

**Spec:** `docs/superpowers/specs/2026-10-07-phase-2c-frontend-v1-design.md`

## Global Constraints

- Repo root: `/Users/divyanshgarg/Developer/playground/portfolio-manager`. Branch: `phase-2c-frontend-v1`. Never commit to any other branch.
- Python: run tools from the repo root via `.venv/bin/…` (`.venv/bin/pytest`, `.venv/bin/alembic`, `.venv/bin/python`). Tests live in `backend/tests`, source in `backend/src/ledger`.
- The test suite runs on the `ledger_test` database automatically (see `backend/tests/conftest.py`). Never point tests at `ledger`. Postgres runs in Docker via Colima; if `docker ps` fails, run `colima start`, then `docker compose up -d --wait`.
- The domain core (`backend/src/ledger/domain/`) is pure: no I/O, no clock, no DB, Decimal only, ROUND_HALF_UP.
- Money in JSON is always a quoted decimal string; a missing value is JSON `null`, never `"0"`.
- The price store holds as-traded prices only. Never write an adjusted price to `prices`.
- The API and Vite bind to `127.0.0.1` only. No login in this phase.
- Frontend: money stays a string. Only `frontend/src/lib/chart.ts` may convert money to a number. `parseFloat`, `Number(…)`, `Number.parseFloat` and unary `+` are lint errors elsewhere in `frontend/src/`.
- Frontend dependency versions are pinned exactly as listed in Task 10. Do not upgrade them: TypeScript 6+/7 breaks typescript-eslint and openapi-typescript.
- Commit messages: imperative sentence, no `feat:` prefix (match `git log`), ending with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` after a blank line.
- Run the full backend suite (`.venv/bin/pytest`) before every backend commit; it must be green. Baseline at plan time: 343 passed.

## Milestones

| | Tasks | Gate |
|---|---|---|
| M1 Backend fixes | 1–4 | Opus milestone review + mutation eval |
| M2 Backend API | 5–9 | Opus milestone review + mutation eval |
| M3 Frontend foundation | 10–13 | Opus milestone review + mutation eval |
| M4 Dashboard, Holdings | 14–15 | Opus milestone review + mutation eval |
| M5 Remaining screens | 16–20 | Opus milestone review + mutation eval, then final whole-branch Opus review |

Every task: Sonnet implementer → Sonnet review (spec compliance, then code quality) → fix rounds until approved.

## File map

Backend (create C / modify M / delete D):

- M `backend/src/ledger/domain/corporate_actions.py` — `price_factor`
- M `backend/src/ledger/domain/valuation.py` — `PriceAdjustment`, `adjustments_from_events`, `carried_factor`, `price_adjusted`
- C `backend/src/ledger/domain/portfolio.py` — `pct`, `ClassWeight`, `allocation`, `priced_cost`
- M `backend/src/ledger/models/daily_valuation.py`, C `backend/alembic/versions/e4c3f5a6b7d8_daily_valuation_flags.py`
- M `backend/src/ledger/services/valuation.py` — adjustments wired in, `refresh_from`
- C `backend/src/ledger/services/portfolio.py` — `PortfolioService` (summary, holdings, open lots)
- M `backend/src/ledger/pricing/nse.py` — shared `NseArchiveClient` base
- C `backend/src/ledger/pricing/nse_indices.py` — index-close parser and adapter
- D `backend/src/ledger/pricing/yahoo.py`, D `backend/tests/pricing/test_yahoo.py`
- M `backend/src/ledger/services/pricing.py` — index routing, `earliest_price_date`
- M `backend/src/ledger/api/{schemas.py,deps.py,app.py}`, M `routers/{positions,valuations,transactions,prices}.py`, C `routers/portfolio.py`
- M `backend/src/ledger/repositories/transactions.py` — `list_filtered`, `reversal_map`
- M `backend/src/ledger/cli.py`, M `scripts/seed_demo.py`, C `scripts/export_openapi.py`, C `scripts/e2e_db.py`
- C `Makefile`, C `scripts/dev.sh`

Frontend (all created): `frontend/` per Tasks 10–19.

---

# Milestone M1 — Backend fixes

### Task 1: The ex-date price factor in the domain core

**Files:**
- Modify: `backend/src/ledger/domain/corporate_actions.py`
- Modify: `backend/src/ledger/domain/valuation.py`
- Test: `backend/tests/domain/test_corporate_actions.py` (append), `backend/tests/domain/test_valuation.py` (append)

**Interfaces:**
- Consumes: `LedgerEvent`, `effective_events` from `ledger.domain.replay`; `TxnType` from `ledger.domain.enums`; `money`, `price` from `ledger.domain.money`.
- Produces:
  - `price_factor(txn_type: TxnType, ratio_from: int, ratio_to: int) -> Decimal` in `corporate_actions.py`
  - In `valuation.py`: `@dataclass(frozen=True, slots=True) class PriceAdjustment: ex_date: date; factor: Decimal`
  - `adjustments_from_events(events: Iterable[LedgerEvent]) -> dict[str, tuple[PriceAdjustment, ...]]` (keyed by instrument_id, each tuple sorted by ex_date)
  - `carried_factor(adjustments: Sequence[PriceAdjustment], price_date: date, as_of: date) -> Decimal | None`
  - `value_position(position, point, as_of, adjustments: Sequence[PriceAdjustment] = ()) -> PositionValue`
  - `value_positions(positions, lookup, as_of, adjustments: Mapping[str, Sequence[PriceAdjustment]] | None = None)`
  - `PositionValue` gains a last field `price_adjusted: bool = False`
  - `PortfolioValue` gains a last field `adjusted: int = 0`; `summarize` fills it.

Background: the ledger applies SPLIT/BONUS to quantity from the ex-date (`trade_date` of the SPLIT/BONUS event). Prices are as-traded. If the latest price is dated BEFORE an ex-date that falls ON OR BEFORE the valuation date, the price must be scaled. Split `ratio_from` old → `ratio_to` new: factor `ratio_from/ratio_to`. Bonus `ratio_to` new per `ratio_from` held: factor `ratio_from/(ratio_from+ratio_to)`. A price dated ON the ex-date is already post-action: never scaled. An adjusted position is `stale=True` and `price_adjusted=True`. `market_value = money(quantity × close × factor)` from the unrounded product; reported `price = price(close × factor)` (4 dp, ROUND_HALF_UP).

- [ ] **Step 1: Write the failing tests for `price_factor`**

Append to `backend/tests/domain/test_corporate_actions.py` (add the imports at the top of the file if absent):

```python
from decimal import Decimal

import pytest

from ledger.domain.corporate_actions import price_factor
from ledger.domain.enums import TxnType


@pytest.mark.parametrize(
    ("txn_type", "ratio_from", "ratio_to", "expected"),
    [
        (TxnType.SPLIT, 1, 5, Decimal(1) / Decimal(5)),    # 1:5 split
        (TxnType.SPLIT, 10, 1, Decimal(10)),               # 10:1 reverse split
        (TxnType.SPLIT, 1, 2, Decimal("0.5")),
        (TxnType.BONUS, 1, 1, Decimal("0.5")),             # 1:1 bonus
        (TxnType.BONUS, 2, 1, Decimal(2) / Decimal(3)),    # 1 new per 2 held
        (TxnType.BONUS, 1, 4, Decimal(1) / Decimal(5)),    # 4 new per 1 held
    ],
)
def test_price_factor_undoes_the_quantity_change(txn_type, ratio_from, ratio_to, expected):
    assert price_factor(txn_type, ratio_from, ratio_to) == expected


def test_price_factor_rejects_a_non_corporate_action():
    with pytest.raises(ValueError, match="BUY"):
        price_factor(TxnType.BUY, 1, 1)


@pytest.mark.parametrize(("ratio_from", "ratio_to"), [(0, 1), (1, 0), (-1, 2)])
def test_price_factor_rejects_a_non_positive_ratio(ratio_from, ratio_to):
    with pytest.raises(ValueError, match="positive"):
        price_factor(TxnType.SPLIT, ratio_from, ratio_to)
```

- [ ] **Step 2: Run to verify failure**

Run: `.venv/bin/pytest backend/tests/domain/test_corporate_actions.py -q`
Expected: FAIL — `ImportError: cannot import name 'price_factor'`.

- [ ] **Step 3: Implement `price_factor`**

Add to `backend/src/ledger/domain/corporate_actions.py` (import `TxnType` from `ledger.domain.enums`):

```python
def price_factor(txn_type: TxnType, ratio_from: int, ratio_to: int) -> Decimal:
    """What to multiply a pre-ex-date price by to compare it with post-ex-date units.

    The inverse of the quantity change apply_split and apply_bonus make, so
    quantity x price is unchanged across the action. Used only inside a
    valuation; the price store never holds an adjusted price.
    """
    _check_ratio(ratio_from, ratio_to)
    if txn_type is TxnType.SPLIT:
        return Decimal(ratio_from) / Decimal(ratio_to)
    if txn_type is TxnType.BONUS:
        return Decimal(ratio_from) / Decimal(ratio_from + ratio_to)
    raise ValueError(f"{txn_type.value} is not a split or bonus")
```

- [ ] **Step 4: Run to verify pass**

Run: `.venv/bin/pytest backend/tests/domain/test_corporate_actions.py -q`
Expected: PASS.

- [ ] **Step 5: Write the failing valuation tests**

Append to `backend/tests/domain/test_valuation.py`. Read the top of that file first and reuse its existing imports and any position helper; the code below is self-contained if none fits:

```python
from datetime import date
from decimal import Decimal

from ledger.domain.enums import TxnType
from ledger.domain.replay import LedgerEvent, Position
from ledger.domain.valuation import (
    PriceAdjustment,
    PricePoint,
    adjustments_from_events,
    carried_factor,
    summarize,
    value_position,
    value_positions,
)

EX = date(2025, 8, 26)          # HDFC Bank 1:1 bonus ex-date
BEFORE, AFTER = date(2025, 8, 25), date(2025, 8, 27)
HALF = PriceAdjustment(EX, Decimal("0.5"))


def hdfc(qty="240", cost="198000.00"):
    return Position(account_id="ACC1", instrument_id="HDFCBANK",
                    quantity=Decimal(qty), cost_basis=Decimal(cost))


def event(txn_id, txn_type, day, ratio=(None, None), instrument="HDFCBANK",
          account="ACC1", reverses=None):
    return LedgerEvent(txn_id=txn_id, txn_type=txn_type, trade_date=day,
                       account_id=account, instrument_id=instrument,
                       quantity=Decimal("0"), price=Decimal("0"),
                       ratio_from=ratio[0], ratio_to=ratio[1], reverses_txn_id=reverses)


def test_a_price_carried_across_a_bonus_is_scaled_and_flagged():
    v = value_position(hdfc(), PricePoint(BEFORE, Decimal("1960.00")), EX, (HALF,))

    assert v.price == Decimal("980.0000")
    assert v.market_value == Decimal("235200.00")
    assert v.unrealized_gain == Decimal("37200.00")
    assert v.stale is True
    assert v.price_adjusted is True
    assert v.price_date == BEFORE      # the date of the close actually used


def test_a_price_dated_on_the_ex_date_is_never_scaled():
    v = value_position(hdfc(), PricePoint(EX, Decimal("985.50")), EX, (HALF,))

    assert v.price == Decimal("985.5000")
    assert v.market_value == Decimal("236520.00")
    assert v.stale is False
    assert v.price_adjusted is False


def test_an_action_after_the_valuation_date_is_ignored():
    v = value_position(hdfc("120", "198000.00"), PricePoint(BEFORE, Decimal("1960.00")),
                       BEFORE, (HALF,))

    assert v.price == Decimal("1960.0000")
    assert v.price_adjusted is False


def test_two_actions_between_price_and_valuation_compound():
    actions = (PriceAdjustment(date(2025, 8, 26), Decimal("0.5")),
               PriceAdjustment(date(2025, 8, 27), Decimal("0.5")))

    assert carried_factor(actions, BEFORE, AFTER) == Decimal("0.25")
    assert carried_factor(actions, EX, AFTER) == Decimal("0.5")   # only the 27th applies
    assert carried_factor(actions, AFTER, AFTER) is None
    assert carried_factor((), BEFORE, AFTER) is None


def test_market_value_uses_the_unrounded_scaled_price():
    """1/3 of 100.00 is 33.3333...; 3 units must be worth 100.00, not 99.9999."""
    third = PriceAdjustment(EX, Decimal(1) / Decimal(3))
    v = value_position(hdfc("3", "90.00"), PricePoint(BEFORE, Decimal("100.00")), EX, (third,))

    assert v.price == Decimal("33.3333")
    assert v.market_value == Decimal("100.00")


def test_an_unadjusted_price_is_not_flagged_and_keeps_the_age_rule():
    v = value_position(hdfc(), PricePoint(date(2025, 8, 1), Decimal("1000.00")), EX, ())

    assert v.price_adjusted is False
    assert v.stale is True     # 25 days old, older than STALE_AFTER_DAYS


def test_value_positions_applies_each_instruments_own_adjustments():
    infy = Position(account_id="ACC1", instrument_id="INFY",
                    quantity=Decimal("10"), cost_basis=Decimal("10000.00"))
    lookup = lambda _id, _on: PricePoint(BEFORE, Decimal("100.00"))  # noqa: E731

    values = value_positions([hdfc(), infy], lookup, EX, {"HDFCBANK": (HALF,)})

    assert [v.price_adjusted for v in values] == [True, False]
    assert values[1].price == Decimal("100.0000")


def test_summarize_counts_adjusted_positions():
    values = [value_position(hdfc(), PricePoint(BEFORE, Decimal("1960.00")), EX, (HALF,)),
              value_position(hdfc(), PricePoint(EX, Decimal("985.50")), EX, (HALF,))]

    total = summarize(values, EX)

    assert total.adjusted == 1
    assert total.stale == 1


def test_adjustments_come_from_splits_and_bonuses_only_sorted_by_ex_date():
    events = [
        event("b", TxnType.BONUS, date(2025, 8, 26), (1, 1)),
        event("s", TxnType.SPLIT, date(2019, 9, 19), (1, 2)),
        event("x", TxnType.BUY, date(2018, 1, 1)),
        event("i", TxnType.BONUS, date(2018, 9, 4), (1, 1), instrument="INFY"),
    ]

    found = adjustments_from_events(events)

    assert found == {
        "HDFCBANK": (PriceAdjustment(date(2019, 9, 19), Decimal("0.5")),
                     PriceAdjustment(date(2025, 8, 26), Decimal("0.5"))),
        "INFY": (PriceAdjustment(date(2018, 9, 4), Decimal("0.5")),),
    }


def test_a_reversed_bonus_is_not_an_adjustment():
    events = [
        event("b", TxnType.BONUS, EX, (1, 1)),
        event("r", TxnType.BONUS, EX, (1, 1), reverses="b"),
    ]

    assert adjustments_from_events(events) == {}


def test_the_same_action_booked_in_two_accounts_counts_once():
    events = [event("a", TxnType.BONUS, EX, (1, 1), account="ACC1"),
              event("b", TxnType.BONUS, EX, (1, 1), account="ACC2")]

    assert adjustments_from_events(events) == {"HDFCBANK": (HALF,)}
```

- [ ] **Step 6: Run to verify failure**

Run: `.venv/bin/pytest backend/tests/domain/test_valuation.py -q`
Expected: FAIL — `ImportError: cannot import name 'PriceAdjustment'`.

- [ ] **Step 7: Implement in `valuation.py`**

Edit `backend/src/ledger/domain/valuation.py`:

1. Imports become:

```python
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ledger.domain.corporate_actions import price_factor
from ledger.domain.enums import TxnType
from ledger.domain.money import ZERO, money, price
from ledger.domain.replay import LedgerEvent, Position, effective_events
```

2. Add after `PriceLookup`:

```python
@dataclass(frozen=True, slots=True)
class PriceAdjustment:
    """A split or bonus: prices dated before `ex_date` are multiplied by `factor`."""

    ex_date: date
    factor: Decimal


def adjustments_from_events(
    events: Iterable[LedgerEvent],
) -> dict[str, tuple[PriceAdjustment, ...]]:
    """Every live split and bonus, per instrument, oldest first.

    Reversed actions are dropped exactly as the replay drops them. A corporate
    action applies to the instrument, so one booked in two accounts is one
    adjustment, not two.
    """
    seen: set[tuple] = set()
    found: dict[str, list[PriceAdjustment]] = {}
    for e in effective_events(tuple(events)):
        if e.txn_type not in (TxnType.SPLIT, TxnType.BONUS):
            continue
        key = (e.instrument_id, e.trade_date, e.txn_type, e.ratio_from, e.ratio_to)
        if key in seen:
            continue
        seen.add(key)
        found.setdefault(e.instrument_id, []).append(
            PriceAdjustment(e.trade_date, price_factor(e.txn_type, e.ratio_from, e.ratio_to))
        )
    return {
        instrument_id: tuple(sorted(adjustments, key=lambda a: a.ex_date))
        for instrument_id, adjustments in found.items()
    }


def carried_factor(
    adjustments: Sequence[PriceAdjustment], price_date: date, as_of: date
) -> Decimal | None:
    """The product of every factor with price_date < ex_date <= as_of, or None."""
    factor: Decimal | None = None
    for a in adjustments:
        if price_date < a.ex_date <= as_of:
            factor = a.factor if factor is None else factor * a.factor
    return factor
```

3. `PositionValue`: add a last field `price_adjusted: bool = False` with a comment `# The price was carried across a split or bonus ex-date and scaled.`

4. `PortfolioValue`: add a last field `adjusted: int = 0`.

5. Replace `value_position` with:

```python
def value_position(
    position: Position,
    point: PricePoint | None,
    as_of: date,
    adjustments: Sequence[PriceAdjustment] = (),
) -> PositionValue:
    """Value one position on `as_of`, carrying an earlier price forward.

    With no price, the position is still returned, with its quantity and
    cost: a missing price must never make a holding disappear. A price
    carried across a split or bonus ex-date is scaled by that action's
    factor, and flagged both stale and price_adjusted (spec 2c §2).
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
    factor = carried_factor(adjustments, point.price_date, as_of)
    scaled = point.close if factor is None else point.close * factor
    # From the unrounded product: rounding the scaled price first would lose
    # value on every unit (3 x 33.3333 is 99.9999, not 100.00).
    market_value = money(position.quantity * scaled)
    return PositionValue(
        account_id=position.account_id,
        instrument_id=position.instrument_id,
        quantity=position.quantity,
        cost_basis=position.cost_basis,
        price=price(scaled),
        price_date=point.price_date,
        market_value=market_value,
        unrealized_gain=market_value - position.cost_basis,
        stale=factor is not None or (as_of - point.price_date).days > STALE_AFTER_DAYS,
        price_adjusted=factor is not None,
    )
```

Note `price=price(scaled)`: for an unadjusted close this is the stored close re-quantized to 4 dp, which is what it already is. If an existing test fails because it expected the raw close object with different exponent (e.g. `Decimal("731.00")` vs `Decimal("731.0000")`), the values are equal under `==`; only a `str()` comparison would differ. Fix such a test only if it compares strings, and say so in your report.

6. Replace `value_positions` with:

```python
def value_positions(
    positions: Iterable[Position],
    lookup: PriceLookup,
    as_of: date,
    adjustments: Mapping[str, Sequence[PriceAdjustment]] | None = None,
) -> tuple[PositionValue, ...]:
    adjustments = adjustments or {}
    return tuple(
        value_position(p, lookup(p.instrument_id, as_of), as_of,
                       adjustments.get(p.instrument_id, ()))
        for p in positions
    )
```

7. In `summarize`, add `adjusted=sum(1 for v in values if v.price_adjusted),` to the `PortfolioValue(...)` call.

Check for an import cycle: `corporate_actions.py` must not import `valuation.py`. It does not.

- [ ] **Step 8: Run the domain tests, then the whole suite**

Run: `.venv/bin/pytest backend/tests/domain -q` → PASS.
Run: `.venv/bin/pytest` → all green (343 + new tests).

- [ ] **Step 9: Commit**

```bash
git add backend/src/ledger/domain/corporate_actions.py backend/src/ledger/domain/valuation.py backend/tests/domain/test_corporate_actions.py backend/tests/domain/test_valuation.py
git commit -m "Scale a price carried across a split or bonus ex-date

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Wire the adjustment through the service, the series and the API

**Files:**
- Modify: `backend/src/ledger/models/daily_valuation.py`
- Create: `backend/alembic/versions/e4c3f5a6b7d8_daily_valuation_flags.py`
- Modify: `backend/src/ledger/services/valuation.py`
- Modify: `backend/src/ledger/api/schemas.py` (`PositionValueOut`, `ValuationPointOut`)
- Modify: `backend/src/ledger/cli.py` (`_position_line`, the `positions` total line)
- Test: `backend/tests/services/test_valuation.py` (append), `backend/tests/api/test_market_api.py` (append)

**Interfaces:**
- Consumes (Task 1): `adjustments_from_events`, `value_positions(..., adjustments)`, `PositionValue.price_adjusted`, `PortfolioValue.adjusted`.
- Produces:
  - `DailyValuation.stale: bool`, `DailyValuation.price_adjusted: bool` (non-null, default false)
  - `SeriesPoint` gains `stale: int`, `adjusted: int` (append after `unpriced`)
  - `ValuationService.value_as_of(as_of)` and `rebuild_daily(...)` apply adjustments
  - `PositionValueOut.price_adjusted: bool`; `ValuationPointOut.stale: int`, `ValuationPointOut.adjusted: int`

- [ ] **Step 1: Write the failing service tests**

Append to `backend/tests/services/test_valuation.py` (it already has `book`, `price` helpers and imports `TxnType`, `DailyValuation`, `ValuationService`, `select`):

```python
from ledger.services.ledger_service import LedgerService as _Ledger

EX_DATE = date(2025, 8, 26)


def hdfc_history(session):
    """The demo's real HDFC Bank trades: 120 held before the 1:1 bonus, 240 after."""
    book(session, TxnType.BUY, date(2021, 3, 12), "240", "1551.95")
    book(session, TxnType.BUY, date(2023, 8, 8), "180", "1649.90")
    book(session, TxnType.SELL, date(2025, 8, 1), "300", "2012.20")
    bonus = _Ledger(session).book(
        account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BONUS,
        trade_date=EX_DATE, quantity=Decimal("0"), price=Decimal("0"),
        ratio_from=1, ratio_to=1,
    )
    price(session, date(2025, 8, 25), "1960.00")
    session.commit()
    return bonus


def test_value_as_of_halves_a_pre_bonus_price_on_the_ex_date(seeded):
    hdfc_history(seeded)

    [v] = ValuationService(seeded).value_as_of(EX_DATE)

    assert v.quantity == Decimal("240")
    assert v.price == Decimal("980.0000")
    assert v.market_value == Decimal("235200.00")
    assert (v.stale, v.price_adjusted) == (True, True)


def test_value_as_of_uses_the_ex_date_close_unscaled(seeded):
    hdfc_history(seeded)
    price(seeded, EX_DATE, "985.50")
    seeded.commit()

    [v] = ValuationService(seeded).value_as_of(EX_DATE)

    assert v.price == Decimal("985.5000")
    assert (v.stale, v.price_adjusted) == (False, False)


def test_a_reversed_bonus_leaves_the_price_alone(seeded):
    bonus = hdfc_history(seeded)
    _Ledger(seeded).reverse(bonus.id, reason="booked in error")
    seeded.commit()

    [v] = ValuationService(seeded).value_as_of(EX_DATE)

    assert v.quantity == Decimal("120")
    assert v.price == Decimal("1960.0000")
    assert v.price_adjusted is False


def test_rebuild_daily_stores_the_flags(seeded):
    hdfc_history(seeded)
    svc = ValuationService(seeded)

    svc.rebuild_daily(start=date(2025, 8, 25), end=date(2025, 8, 26))
    seeded.commit()

    flags = seeded.execute(
        select(DailyValuation.valuation_date, DailyValuation.stale,
               DailyValuation.price_adjusted, DailyValuation.market_value)
        .order_by(DailyValuation.valuation_date)
    ).all()
    assert flags == [
        (date(2025, 8, 25), False, False, Decimal("235200.00")),   # 120 x 1960.00
        (date(2025, 8, 26), True, True, Decimal("235200.00")),     # 240 x 980.00
    ]


def test_the_series_counts_stale_and_adjusted_rows(seeded):
    hdfc_history(seeded)
    svc = ValuationService(seeded)
    svc.rebuild_daily(start=date(2025, 8, 25), end=date(2025, 9, 1))
    seeded.commit()

    points = {p.valuation_date: p for p in svc.series(date(2025, 8, 25), date(2025, 9, 1))}

    assert (points[date(2025, 8, 25)].stale, points[date(2025, 8, 25)].adjusted) == (0, 0)
    assert (points[date(2025, 8, 26)].stale, points[date(2025, 8, 26)].adjusted) == (1, 1)
```

The 25-Aug and 26-Aug market values are equal on purpose: that equality is the whole point of the fix. Before the fix, 26-Aug would read 470400.00.

- [ ] **Step 2: Run to verify failure**

Run: `.venv/bin/pytest backend/tests/services/test_valuation.py -q`
Expected: FAIL (no adjustment applied; `DailyValuation` has no `stale`).

- [ ] **Step 3: Model and migration**

In `backend/src/ledger/models/daily_valuation.py` add (import `Boolean` from sqlalchemy and `false` from `sqlalchemy.sql.expression`):

```python
    # Older than STALE_AFTER_DAYS, or carried across an ex-date. Written by
    # rebuild_daily from the domain's own rule, so SQL never restates it.
    stale: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    price_adjusted: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
```

Create `backend/alembic/versions/e4c3f5a6b7d8_daily_valuation_flags.py`:

```python
"""daily valuation stale and price_adjusted flags

Revision ID: e4c3f5a6b7d8
Revises: d3b2e4f5a6c7
Create Date: 2026-10-07 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e4c3f5a6b7d8"
down_revision: Union[str, Sequence[str], None] = "d3b2e4f5a6c7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for name in ("stale", "price_adjusted"):
        op.add_column(
            "daily_valuations",
            sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.false()),
        )


def downgrade() -> None:
    for name in ("price_adjusted", "stale"):
        op.drop_column("daily_valuations", name)
```

- [ ] **Step 4: Service**

In `backend/src/ledger/services/valuation.py`:

1. Import `adjustments_from_events` from `ledger.domain.valuation`.
2. `value_as_of`:

```python
    def value_as_of(self, as_of: date) -> tuple[PositionValue, ...]:
        """Every open position on `as_of`, at the latest price on or before it."""
        events = self._events()
        positions = replay(events, as_of=as_of).positions
        return value_positions(positions, self._latest, as_of, adjustments_from_events(events))
```

3. In `rebuild_daily`, compute `adjustments = adjustments_from_events(events)` once before the day loop, pass it as the fourth argument of `value_positions(...)`, and add to each row dict: `"stale": v.stale, "price_adjusted": v.price_adjusted,`.
4. `SeriesPoint`: append fields `stale: int` and `adjusted: int` after `unpriced`.
5. `series`: add two aggregates to the select after the unpriced count, and pass them through:

```python
                func.count().filter(dv.stale.is_(True)),
                func.count().filter(dv.price_adjusted.is_(True)),
```

```python
        return [
            SeriesPoint(day, money(value or ZERO), money(cost), money(gain or ZERO),
                        count, unpriced, stale, adjusted)
            for day, value, cost, gain, count, unpriced, stale, adjusted
            in self.session.execute(stmt)
        ]
```

- [ ] **Step 5: API schemas and CLI**

`backend/src/ledger/api/schemas.py`: add `price_adjusted: bool` after `stale` in `PositionValueOut`; add `stale: int` and `adjusted: int` after `unpriced` in `ValuationPointOut`.

`backend/src/ledger/cli.py`: `_position_line` appends `"  ADJUSTED"` when `v.price_adjusted` (after the STALE marker); the `positions` total line appends ` adjusted={total.adjusted}`.

- [ ] **Step 6: API tests**

Append to `backend/tests/api/test_market_api.py`:

```python
def test_positions_carry_the_price_adjusted_flag(client):
    r = client.get("/positions", params={"as_of": "2026-09-18"})

    assert by_instrument(r.json())["HDFCBANK"]["price_adjusted"] is False


def test_valuation_points_carry_stale_and_adjusted_counts(market, client):
    ValuationService(market).rebuild_daily(start=FRIDAY, end=date(2026, 9, 28))
    market.commit()

    r = client.get("/valuations", params={"from": "2026-09-18", "to": "2026-09-28"})

    points = {p["valuation_date"]: p for p in r.json()}
    assert (points["2026-09-18"]["stale"], points["2026-09-18"]["adjusted"]) == (0, 0)
    # Both holdings last priced on the 18th: more than five days old by the 24th.
    assert points["2026-09-24"]["stale"] == 2
    assert points["2026-09-24"]["adjusted"] == 0
```

- [ ] **Step 7: Run everything**

Run: `.venv/bin/pytest` → all green. Then apply the migration to the dev DB: `.venv/bin/alembic upgrade head` (expected: `Running upgrade d3b2e4f5a6c7 -> e4c3f5a6b7d8`).

- [ ] **Step 8: Commit**

```bash
git add backend/src/ledger/models/daily_valuation.py backend/alembic/versions/e4c3f5a6b7d8_daily_valuation_flags.py backend/src/ledger/services/valuation.py backend/src/ledger/api/schemas.py backend/src/ledger/cli.py backend/tests/services/test_valuation.py backend/tests/api/test_market_api.py
git commit -m "Apply ex-date adjustments in valuations, the daily series and the API

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: The NSE index-close adapter

**Files:**
- Modify: `backend/src/ledger/pricing/nse.py` (extract a shared base class)
- Create: `backend/src/ledger/pricing/nse_indices.py`
- Modify: `backend/tests/pricing/samples.py` (append index samples)
- Test: `backend/tests/pricing/test_nse_indices.py`

**Interfaces:**
- Consumes: `DayResult`, `_ARCHIVE` from `ledger.pricing.nse`; `PriceSourceError`, `Quote`, `positive_price` from `ledger.pricing.base`; `FetchOutcome`.
- Produces:
  - In `nse.py`: `class NseArchiveClient` with `__init__(self, client, *, today, sleep=time.sleep, attempts=3, backoff_seconds=2.0)`, `_get(url) -> httpx.Response`, `_no_file(day) -> DayResult`. `NseBhavcopyAdapter(NseArchiveClient)` keeps its public behaviour unchanged.
  - In `nse_indices.py`: `INDEX_SOURCE = "nse-index"`, `index_key(name: str) -> str`, `index_url(day: date) -> str`, `parse_index_close(text: str) -> tuple[dict[str, Quote], list[str]]` (quotes keyed by `index_key`, plus sorted conflicting keys), `class NseIndexAdapter(NseArchiveClient)` with `source = "nse-index"`, `supports(instrument) -> bool`, `fetch_day(day) -> DayResult`.

File format (verified 2026-10-07 from `ind_close_all_06102026.csv`, 167 rows), URL `https://nsearchives.nseindia.com/content/indices/ind_close_all_DDMMYYYY.csv`, plain CSV (not zipped):

```
Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value,Points Change,Change(%),Volume,Turnover (Rs. Cr.),P/E,P/B,Div Yield
```

Rules: `Index Date` is `DD-MM-YYYY`. Close is `Closing Index Value` parsed with `positive_price`. Identical duplicate rows collapse. Two rows for one index with different closes: that index is dropped for the day and its key listed in the conflicts. Blank or `-` close: no quote. Matching key: `" ".join(name.split()).casefold()`. 404 for a past day → `NO_TRADING`; for today or later → `DayResult(None, {}, "not published yet")`. Any other non-200 → `FAILED`. A body missing the three required columns (e.g. an HTML page with a 200) → `FAILED`. A row dated other than the requested day → `FAILED` for the whole file. Conflicts → `DayResult(OK, quotes, "conflicting closes for: <keys>")`.

- [ ] **Step 1: Extract `NseArchiveClient` in `nse.py` (refactor, no behaviour change)**

Move `__init__`, `_get` and `_no_file` from `NseBhavcopyAdapter` into a new base class defined just above it:

```python
class NseArchiveClient:
    """HTTP access to nsearchives.nseindia.com, shared by every NSE file.

    Retries transient failures with backoff, and knows that a 404 for a past
    day means "no trading" while a 404 for today means "not published yet".
    """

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

    def _no_file(self, day: date) -> DayResult:
        ...  # body moved unchanged from NseBhavcopyAdapter

    def _get(self, url: str) -> httpx.Response:
        ...  # body moved unchanged from NseBhavcopyAdapter
```

(The `...` above means: paste the existing method bodies verbatim.) `DayResult` must be defined above `NseArchiveClient`. Then `class NseBhavcopyAdapter(NseArchiveClient):` keeps only `source`, `supports` and `fetch_day`.

Run: `.venv/bin/pytest backend/tests/pricing -q` → all pass unchanged.

- [ ] **Step 2: Add the samples**

Append to `backend/tests/pricing/samples.py`. These rows are copied from the real 06-10-2026 file:

```python
# NSE index closes, from ind_close_all_06102026.csv. The real file lists
# Nifty 50 twice with identical values.
INDEX_HEADER = "Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value,Points Change,Change(%),Volume,Turnover (Rs. Cr.),P/E,P/B,Div Yield"
INDEX_NIFTY50 = "Nifty 50,06-10-2026,22603.25,22776.1,22561.6,22776.1,220.35,.98,328807304,28097.24,19.49,2.8,1.21"
INDEX_NEXT50 = "Nifty Next 50,06-10-2026,69331.2,69978,69177.35,69973.7,759.95,1.1,522699728,10130.85,18.34,3.36,1.04"
INDEX_BANK = "Nifty Bank,06-10-2026,54901.3,55201,54834.75,55128.4,414.3,.76,214784447,8292.26,13.07,1.66,.72"
INDEX_VIX = "India VIX,06-10-2026,14.775,14.775,13.52,13.61,-1.17,-7.9,-,-,-,-,-"
INDEX_CSV = "\n".join([INDEX_HEADER, INDEX_NIFTY50, INDEX_NEXT50, INDEX_NIFTY50, INDEX_BANK, INDEX_VIX]) + "\n"
```

- [ ] **Step 3: Write the failing tests**

Create `backend/tests/pricing/test_nse_indices.py`:

```python
from datetime import date
from decimal import Decimal

import httpx

from ledger.domain.enums import FetchOutcome
from ledger.models import Instrument
from ledger.pricing.http import make_client
from ledger.pricing.nse_indices import (
    INDEX_SOURCE,
    NseIndexAdapter,
    index_key,
    index_url,
    parse_index_close,
)

from .samples import INDEX_CSV, INDEX_HEADER, INDEX_NIFTY50

DAY = date(2026, 10, 6)      # the day INDEX_CSV is from
TODAY = date(2026, 10, 7)


def adapter(answers, today=TODAY):
    requested = []

    def handler(request):
        url = str(request.url)
        requested.append(url)
        answer = answers.get(url) or httpx.Response(404, text="Not Found")
        if isinstance(answer, Exception):
            raise answer
        return answer

    return NseIndexAdapter(make_client(transport=httpx.MockTransport(handler)),
                           today=today, sleep=lambda _s: None), requested


def instrument(**fields):
    return Instrument(id="X", name="X", asset_class="EQUITY",
                      valuation_method="MARKET_PRICE", currency="INR", **fields)


def test_the_url_is_dated_ddmmyyyy():
    assert index_url(DAY) == (
        "https://nsearchives.nseindia.com/content/indices/ind_close_all_06102026.csv"
    )


def test_index_key_ignores_case_and_spacing():
    assert index_key("  NIFTY   50 ") == index_key("Nifty 50") == "nifty 50"


def test_the_close_is_parsed_exactly_and_keyed_by_name():
    quotes, conflicts = parse_index_close(INDEX_CSV)

    nifty = quotes["nifty 50"]
    assert nifty.close == Decimal("22776.1000")
    assert nifty.price_date == DAY
    assert nifty.source == INDEX_SOURCE
    assert quotes["nifty bank"].close == Decimal("55128.4000")
    assert conflicts == []


def test_an_identical_duplicate_row_is_collapsed():
    quotes, conflicts = parse_index_close(INDEX_CSV)

    assert list(quotes).count("nifty 50") == 1
    assert conflicts == []


def test_conflicting_duplicates_drop_that_index_and_are_reported():
    other = INDEX_NIFTY50.replace(",22776.1,220.35", ",22700.0,220.35")
    quotes, conflicts = parse_index_close("\n".join([INDEX_HEADER, INDEX_NIFTY50, other]))

    assert "nifty 50" not in quotes
    assert conflicts == ["nifty 50"]


def test_a_blank_or_dash_close_yields_no_quote():
    rows = [INDEX_HEADER,
            "Nifty Alpha 50,06-10-2026,1,1,1,-,0,0,-,-,-,-,-",
            "Nifty IT,06-10-2026,1,1,1,,0,0,-,-,-,-,-"]
    quotes, _ = parse_index_close("\n".join(rows))

    assert quotes == {}


def test_a_trading_day_is_ok_with_its_quotes():
    nse, requested = adapter({index_url(DAY): httpx.Response(200, text=INDEX_CSV)})

    result = nse.fetch_day(DAY)

    assert result.outcome is FetchOutcome.OK
    assert result.quotes["nifty 50"].close == Decimal("22776.1000")
    assert result.detail is None
    assert requested == [index_url(DAY)]


def test_conflicts_are_ok_with_a_detail():
    other = INDEX_NIFTY50.replace(",22776.1,220.35", ",22700.0,220.35")
    body = "\n".join([INDEX_HEADER, INDEX_NIFTY50, other])
    nse, _ = adapter({index_url(DAY): httpx.Response(200, text=body)})

    result = nse.fetch_day(DAY)

    assert result.outcome is FetchOutcome.OK
    assert result.detail == "conflicting closes for: nifty 50"


def test_a_404_for_a_past_day_is_no_trading():
    nse, _ = adapter({})

    assert nse.fetch_day(DAY).outcome is FetchOutcome.NO_TRADING


def test_a_404_for_today_is_not_published_yet():
    nse, _ = adapter({})

    result = nse.fetch_day(TODAY)

    assert result.outcome is None
    assert result.detail == "not published yet"


def test_a_server_error_is_failed():
    nse, _ = adapter({index_url(DAY): httpx.Response(500, text="oops")})

    result = nse.fetch_day(DAY)

    assert result.outcome is FetchOutcome.FAILED
    assert "HTTP 500" in result.detail


def test_an_html_page_served_with_200_is_failed():
    nse, _ = adapter({index_url(DAY): httpx.Response(200, text="<html>Access Denied</html>")})

    assert nse.fetch_day(DAY).outcome is FetchOutcome.FAILED


def test_a_file_carrying_another_days_closes_is_failed():
    nse, _ = adapter({index_url(date(2026, 10, 5)): httpx.Response(200, text=INDEX_CSV)})

    result = nse.fetch_day(date(2026, 10, 5))

    assert result.outcome is FetchOutcome.FAILED
    assert "2026-10-06" in result.detail


def test_a_network_error_is_failed():
    nse, _ = adapter({index_url(DAY): httpx.ConnectError("refused")})

    assert nse.fetch_day(DAY).outcome is FetchOutcome.FAILED


def test_supports_index_instruments_with_a_symbol_only():
    nse, _ = adapter({})

    assert nse.supports(instrument(exchange="INDEX", symbol="Nifty 50")) is True
    assert nse.supports(instrument(exchange="INDEX", symbol=None)) is False
    assert nse.supports(instrument(exchange="NSE", symbol="INFY", isin="INE009A01021")) is False
```

- [ ] **Step 4: Run to verify failure**

Run: `.venv/bin/pytest backend/tests/pricing/test_nse_indices.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'ledger.pricing.nse_indices'`.

- [ ] **Step 5: Implement `nse_indices.py`**

```python
"""NSE index closes: one CSV per trading day, covering every NSE index.

Replaces Yahoo as the index source (spec 2c §3). Same host, pacing, retry and
404 rules as the bhavcopy, so it shares NseArchiveClient. Quotes are keyed by
the normalised index name, which an instrument carries as its `symbol`.
"""

import csv
import io
from datetime import date, datetime

import httpx

from ledger.domain.enums import FetchOutcome
from ledger.pricing.base import PriceSourceError, Quote, positive_price
from ledger.pricing.nse import _ARCHIVE, DayResult, NseArchiveClient

INDEX_SOURCE = "nse-index"
_COLUMNS = frozenset({"Index Name", "Index Date", "Closing Index Value"})


def index_key(name: str) -> str:
    """`Nifty 50`, ` NIFTY  50 ` and `nifty 50` are one index."""
    return " ".join(name.split()).casefold()


def index_url(day: date) -> str:
    return f"{_ARCHIVE}/indices/ind_close_all_{day:%d%m%Y}.csv"


def _cell(row: dict, name: str) -> str:
    return (row.get(name) or "").strip()


def parse_index_close(text: str) -> tuple[dict[str, Quote], list[str]]:
    """Every index's close, and the indices whose rows disagree.

    NSE's file repeats some rows verbatim; those collapse. Two different
    closes for one index cannot both be right, and picking one would store a
    guess, so that index gets no price for the day.
    """
    reader = csv.DictReader(io.StringIO(text))
    missing = _COLUMNS - set(reader.fieldnames or ())
    if missing:
        raise PriceSourceError(f"index file is missing columns {sorted(missing)}")
    found: dict[str, Quote] = {}
    conflicts: set[str] = set()
    for row in reader:
        name, close = _cell(row, "Index Name"), positive_price(_cell(row, "Closing Index Value"))
        if not name or close is None:
            continue
        key = index_key(name)
        if key in conflicts:
            continue
        day = datetime.strptime(_cell(row, "Index Date"), "%d-%m-%Y").date()
        quote = Quote(key, day, close, INDEX_SOURCE)
        prior = found.get(key)
        if prior is None:
            found[key] = quote
        elif prior != quote:
            conflicts.add(key)
            del found[key]
    return found, sorted(conflicts)


class NseIndexAdapter(NseArchiveClient):
    source = "nse-index"

    def supports(self, instrument) -> bool:
        return instrument.exchange == "INDEX" and bool(instrument.symbol)

    def fetch_day(self, day: date) -> DayResult:
        try:
            response = self._get(index_url(day))
            if response.status_code == 404:
                return self._no_file(day)
            if response.status_code != 200:
                return DayResult(
                    FetchOutcome.FAILED, {}, f"HTTP {response.status_code} from {response.url}"
                )
        except (httpx.HTTPError, ValueError) as exc:
            return DayResult(FetchOutcome.FAILED, {}, f"{type(exc).__name__}: {exc}")

        # As with the bhavcopy: a 200 body may still be unreadable, and
        # FAILED is always safe because the day is retried, never skipped.
        try:
            quotes, conflicts = parse_index_close(response.content.decode("utf-8-sig"))
        except Exception as exc:
            return DayResult(FetchOutcome.FAILED, {}, f"{type(exc).__name__}: {exc}")

        foreign = sorted({q.price_date for q in quotes.values()} - {day})
        if foreign:
            return DayResult(
                FetchOutcome.FAILED, {}, f"the file for {day} carries closes dated {foreign}"
            )
        detail = f"conflicting closes for: {', '.join(conflicts)}" if conflicts else None
        return DayResult(FetchOutcome.OK, quotes, detail)
```

Note: `_ARCHIVE` is `"https://nsearchives.nseindia.com/content"` in `nse.py`; importing a leading-underscore name from a sibling module is acceptable here (same package).

- [ ] **Step 6: Run to verify pass, then the full suite**

Run: `.venv/bin/pytest backend/tests/pricing -q` → PASS. Run: `.venv/bin/pytest` → green.

- [ ] **Step 7: Commit**

```bash
git add backend/src/ledger/pricing/nse.py backend/src/ledger/pricing/nse_indices.py backend/tests/pricing/samples.py backend/tests/pricing/test_nse_indices.py
git commit -m "Read index closes from NSE's daily index file

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Route indices to NSE and remove Yahoo

**Files:**
- Modify: `backend/src/ledger/services/pricing.py`
- Delete: `backend/src/ledger/pricing/yahoo.py`, `backend/tests/pricing/test_yahoo.py`
- Modify: `backend/src/ledger/pricing/base.py` (Quote docstring), `backend/src/ledger/pricing/http.py` (comment)
- Modify: `backend/src/ledger/cli.py` (unroutable hint, `nse days` label)
- Modify: `backend/tests/services/fakes.py`, `backend/tests/services/test_pricing.py`, `backend/tests/services/test_pricing_cli.py`
- Modify: `scripts/seed_demo.py` (NIFTY50 symbol), `README.md` (every Yahoo mention)

**Interfaces:**
- Consumes (Task 3): `NseIndexAdapter`, `index_key`.
- Produces:
  - `PriceService(session, *, nse, nse_index, amfi, mfapi, today, pause=...)` — the `yahoo` keyword is gone.
  - `PriceService.route(instrument) -> "nse" | "amfi" | "nse-index" | None` (order: nse, amfi, nse-index).
  - `FetchReport.earliest_price_date: date | None = None` — the earliest `price_date` stored in the run (used by Task 7).
  - Fetch log source for indices: `"nse-index"`. Failure lines: `f"{adapter.source} {day}: {detail}"` (equities unchanged: `"nse 2026-09-18: HTTP 503"`).

- [ ] **Step 1: Update the fakes**

In `backend/tests/services/fakes.py`: remove the Yahoo import and `FakeYahoo`; add:

```python
from ledger.pricing.nse_indices import NseIndexAdapter


class FakeNseIndex(NseIndexAdapter):
    def __init__(self, days=None):
        super().__init__(None, today=TODAY)
        self.days = days or {}
        self.asked = []

    def fetch_day(self, day):
        self.asked.append(day)
        return self.days.get(day, DayResult(FetchOutcome.NO_TRADING, {}))


def index_quote(name, day, close):
    return Quote(name.casefold(), day, close, "nse-index")
```

- [ ] **Step 2: Rewrite the Yahoo tests in `test_pricing.py` as index tests**

In `backend/tests/services/test_pricing.py`:

1. Imports: replace `FakeYahoo` with `FakeNseIndex, index_quote`.
2. `market` fixture: the index instrument becomes `instrument("NIFTY50", symbol="Nifty 50", exchange="INDEX")`.
3. `service(...)`:

```python
def service(session, nse=None, amfi=None, mfapi=None, nse_index=None, pause=None):
    return PriceService(
        session,
        nse=nse or FakeNse(),
        nse_index=nse_index or FakeNseIndex(),
        amfi=amfi or FakeAmfi(),
        mfapi=mfapi or FakeMfapi(),
        today=TODAY,
        pause=pause or (lambda: None),
    )
```

4. Replace each Yahoo-specific test as follows (keep every other test, changing only `yahoo=FakeYahoo({...})` arguments to `nse_index=FakeNseIndex({FRIDAY: ok_day(index_quote("Nifty 50", FRIDAY, Decimal("23346.40")))})`):

```python
def test_each_instrument_is_routed_to_one_source(market):
    svc = service(market)
    routes = {i: svc.route(market.get(Instrument, i))
              for i in ("INFY", "HDFCFLEXI", "NIFTY50", "HDFCBANK")}

    assert routes == {"INFY": "nse", "HDFCFLEXI": "amfi", "NIFTY50": "nse-index", "HDFCBANK": None}


def test_an_equity_symbol_never_routes_to_the_index_source():
    svc = service(None)

    assert svc.route(instrument("A", isin="INE040A01034", symbol="HDFCBANK", exchange="NSE")) == "nse"
    assert svc.route(instrument("B", symbol="HDFCBANK.NS")) is None


def test_route_order_is_nse_then_amfi_then_index():
    svc = service(None)

    assert svc.route(instrument(
        "A", isin="INE040A01034", symbol="HDFCBANK", exchange="NSE", amfi_scheme_code="118955"
    )) == "nse"
    assert svc.route(instrument(
        "B", amfi_scheme_code="118955", symbol="Nifty 50", exchange="INDEX"
    )) == "amfi"


def test_fetch_latest_asks_the_index_file_for_the_same_seven_days(market):
    nse_index = FakeNseIndex()
    service(market, nse_index=nse_index).fetch_latest()

    assert nse_index.asked == [TODAY - timedelta(days=n) for n in range(6, -1, -1)]


def test_an_index_day_is_logged_under_its_own_source(market):
    nse_index = FakeNseIndex({FRIDAY: ok_day(index_quote("Nifty 50", FRIDAY, Decimal("23346.40")))})

    service(market, nse_index=nse_index).fetch_latest()

    log = FetchLogRepository(market)
    assert log.outcome_for("nse-index", FRIDAY) is FetchOutcome.OK
    assert PriceRepository(market).latest_on_or_before("NIFTY50", TODAY).source == "nse-index"


def test_an_index_matches_its_symbol_ignoring_case(market):
    market.get(Instrument, "NIFTY50").symbol = "NIFTY 50"
    market.commit()
    nse_index = FakeNseIndex({FRIDAY: ok_day(index_quote("Nifty 50", FRIDAY, Decimal("23346.40")))})

    service(market, nse_index=nse_index).fetch_latest()

    assert PriceRepository(market).latest_on_or_before("NIFTY50", TODAY).close == Decimal("23346.4000")


def test_index_conflicts_are_reported_but_the_day_is_ok(market):
    nse_index = FakeNseIndex({FRIDAY: DayResult(FetchOutcome.OK, {}, "conflicting closes for: nifty 50")})

    report = service(market, nse_index=nse_index).fetch_latest()

    assert FetchLogRepository(market).outcome_for("nse-index", FRIDAY) is FetchOutcome.OK
    assert report.failures == ["nse-index 2026-09-18: conflicting closes for: nifty 50"]


def test_backfill_skips_settled_index_days_independently_of_equity_days(market):
    log = FetchLogRepository(market)
    log.record("nse", date(2026, 9, 14), FetchOutcome.OK)
    market.commit()
    nse_index = FakeNseIndex()

    service(market, nse_index=nse_index).backfill(date(2026, 9, 14), date(2026, 9, 15))

    assert nse_index.asked == [date(2026, 9, 14), date(2026, 9, 15)]


def test_requests_are_paced_but_the_first_is_not_delayed(market):
    pauses = []

    service(market, pause=lambda: pauses.append(1)).fetch_latest()

    # 7 NSE days + 1 AMFI file + 7 index days = 15 requests, so 14 pauses.
    assert len(pauses) == 14


def test_the_report_carries_the_earliest_price_date_stored(market):
    svc = service(
        market,
        nse=FakeNse({FRIDAY: ok_day(nse_quote(INFY_ISIN, FRIDAY, Decimal("1051.4000")))}),
        amfi=FakeAmfi({"118955": Quote("118955", date(2026, 9, 22), Decimal("2243.0140"), "amfi")}),
    )

    assert svc.fetch_latest().earliest_price_date == FRIDAY


def test_a_run_that_stores_nothing_has_no_earliest_date(market):
    assert service(market).fetch_latest().earliest_price_date is None
```

Delete `test_fetch_latest_asks_yahoo_for_the_same_seven_day_window`, `test_backfill_takes_index_history_from_yahoo_for_the_range`, `test_an_equity_is_never_routed_to_yahoo_even_when_it_has_a_symbol`, `test_route_order_is_nse_then_amfi_then_yahoo` and the old pacing test (replaced above). In `test_an_nse_crash_on_one_day_is_failed_and_later_days_still_fetch`, change its docstring's "plus AMFI and Yahoo" to "plus AMFI and the index file".

In `backend/tests/services/test_pricing_cli.py`, replace `yahoo=FakeYahoo()` with `nse_index=FakeNseIndex()` and fix the import. If a CLI test asserts on the `nse days:` label, update it to the new label from Step 3.

- [ ] **Step 3: Run to verify failure**

Run: `.venv/bin/pytest backend/tests/services -q`
Expected: FAIL (`PriceService` has no `nse_index` keyword).

- [ ] **Step 4: Update `services/pricing.py`**

1. Imports: drop `YahooIndexAdapter`; add `from ledger.pricing.nse_indices import NseIndexAdapter, index_key`.
2. `FetchReport`: add `earliest_price_date: date | None = None`.
3. `_Routes`: replace `yahoo` with `index: list[Instrument] = field(default_factory=list)`.
4. `__init__` signature: `(self, session, *, nse: NseBhavcopyAdapter, nse_index: NseIndexAdapter, amfi: AmfiNavAdapter, mfapi: MfapiHistoryAdapter, today: date, pause=...)`; store `self.nse_index = nse_index`; drop `self.yahoo`.
5. `route`: after amfi, `if self.nse_index.supports(instrument): return "nse-index"`. Update its docstring: "NSE, then AMFI, then NSE's index file."
6. `_begin`: map `{"nse": routes.nse, "amfi": routes.amfi, "nse-index": routes.index}`.
7. `_store`: after the upsert, track the earliest date:

```python
        if report.earliest_price_date is None or quote.price_date < report.earliest_price_date:
            report.earliest_price_date = quote.price_date
```

8. Generalise `_nse_days` into `_daily_files`, used for both NSE files:

```python
    def _daily_files(
        self, adapter, by_key: dict[str, str], days: list[date], report: FetchReport,
        *, skip_settled: bool,
    ) -> None:
        """One file per day from `adapter`, each quote matched to an instrument by key.

        Each day's prices and its fetch-log entry are committed together.
        """
        if not by_key:
            return
        for day in days:
            if skip_settled and self.log.outcome_for(adapter.source, day) in _SETTLED:
                report.days_skipped += 1
                continue
            self._pace()
            try:
                result = adapter.fetch_day(day)
            except Exception as exc:
                # An adapter bug or an escape from an unreadable response must
                # not stall the run: FAILED is retried, and never skipped.
                result = DayResult(FetchOutcome.FAILED, {}, f"{type(exc).__name__}: {exc}")
            if result.outcome is None:
                report.days_pending += 1   # not published yet: deliberately unrecorded
                continue
            if result.outcome is FetchOutcome.OK:
                self._answered.update(by_key.values())
                for key, instrument_id in by_key.items():
                    if (quote := result.quotes.get(key)) is not None:
                        self._store(instrument_id, quote, report)
                report.days_ok += 1
                if result.detail:
                    report.failures.append(f"{adapter.source} {day}: {result.detail}")
            elif result.outcome is FetchOutcome.NO_TRADING:
                report.days_no_trading += 1
            else:
                report.days_failed += 1
                report.failures.append(f"{adapter.source} {day}: {result.detail}")
            self.log.record(adapter.source, day, result.outcome, result.detail)
            self.session.commit()
```

9. `fetch_latest`:

```python
        window = _days(start, self.today)
        self._daily_files(self.nse, {i.isin: i.id for i in routes.nse}, window, report,
                          skip_settled=False)
        self._amfi_latest(routes.amfi, report)
        self._daily_files(self.nse_index, self._index_keys(routes.index), window, report,
                          skip_settled=False)
```

`backfill`:

```python
        days = _days(start, end)
        self._daily_files(self.nse, {i.isin: i.id for i in routes.nse}, days, report,
                          skip_settled=not force)
        self._fund_history(routes.amfi, start, end, report)
        self._daily_files(self.nse_index, self._index_keys(routes.index), days, report,
                          skip_settled=not force)
```

Add:

```python
    @staticmethod
    def _index_keys(instruments: list[Instrument]) -> dict[str, str]:
        return {index_key(i.symbol): i.id for i in instruments}
```

10. Delete `_nse_days` and `_index_history`.
11. `build_price_service`: replace `yahoo=YahooIndexAdapter(client)` with `nse_index=NseIndexAdapter(client, today=today)`.
12. Delete `backend/src/ledger/pricing/yahoo.py` and `backend/tests/pricing/test_yahoo.py` (`git rm`).

- [ ] **Step 5: Text updates**

- `pricing/base.py` `Quote` docstring: "`key` is an ISIN for NSE equities, an AMFI scheme code for AMFI and mfapi, and a normalised index name for NSE indices."
- `pricing/http.py` comment: "NSE's archive refuses requests that lack a browser User-Agent."
- `cli.py`: the unroutable hint becomes `"(set exchange=NSE with an ISIN, an AMFI scheme code, or exchange=INDEX with the NSE index name as symbol, e.g. 'Nifty 50')"`; the `nse days:` label becomes `daily files:`; the `prices fetch` docstring becomes "Latest prices: a week of NSE bhavcopies and index files, and AMFI's NAVs."
- `scripts/seed_demo.py`: NIFTY50's `symbol="^NSEI"` becomes `symbol="Nifty 50"`.
- `README.md`: `grep -n -i yahoo README.md` and rewrite each mention to describe NSE's index file (`ind_close_all_DDMMYYYY.csv`) as the index source. Remove any statement that Yahoo is used.

Verify nothing else refers to Yahoo: `grep -rn -i yahoo backend scripts README.md` → no output except historical migration names, if any.

- [ ] **Step 6: Run everything**

Run: `.venv/bin/pytest` → green.

- [ ] **Step 7: Live check (network)**

```bash
.venv/bin/python scripts/seed_demo.py
.venv/bin/ledger prices fetch
.venv/bin/ledger positions
```

Expected: the fetch report has no `FAILED` line for `nse-index`; `ledger positions` lists the three demo holdings. Then `.venv/bin/ledger valuations rebuild`. Paste the outputs into your report. If NSE is unreachable from this machine, say so in the report; do not change code to work around it.

- [ ] **Step 8: Commit**

```bash
git add -A backend/src/ledger backend/tests scripts/seed_demo.py README.md
git commit -m "Price indices from NSE's index file and remove the Yahoo adapter

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

**── Milestone M1 gate: Opus review + mutation eval of Tasks 1–4 ──**

---
# Milestone M2 — Backend API for the frontend

### Task 5: Portfolio summary and holdings endpoints

**Files:**
- Create: `backend/src/ledger/domain/portfolio.py`
- Create: `backend/src/ledger/services/portfolio.py`
- Create: `backend/src/ledger/api/routers/portfolio.py`
- Modify: `backend/src/ledger/api/schemas.py`, `backend/src/ledger/api/app.py`, `backend/src/ledger/api/deps.py`
- Modify: `backend/src/ledger/repositories/accounts.py` (add `list_all`)
- Test: `backend/tests/domain/test_portfolio.py`, `backend/tests/api/test_portfolio_api.py`

**Interfaces:**
- Consumes: `ValuationService.value_as_of(as_of) -> tuple[PositionValue, ...]`, `summarize(values, as_of) -> PortfolioValue` (with `adjusted`), `InstrumentRepository.list_all()`, `today_in_india()`.
- Produces:
  - `ledger.domain.portfolio`: `pct(part: Decimal, whole: Decimal) -> Decimal | None`; `@dataclass(frozen=True, slots=True) class ClassWeight: asset_class: str; market_value: Decimal; weight_pct: Decimal | None`; `allocation(values: Iterable[PositionValue], asset_class_of: Mapping[str, str]) -> tuple[ClassWeight, ...]`; `priced_cost(values: Iterable[PositionValue]) -> Decimal`.
  - `ledger.services.portfolio`: `Summary`, `Holding` dataclasses and `PortfolioService(session)` with `.summary(as_of: date) -> Summary` and `.holdings(as_of: date) -> list[Holding]`.
  - `AccountRepository.list_all() -> list[Account]` (every account, ordered by name).
  - `ledger.api.deps.get_today() -> date` (FastAPI dependency; tests override it).
  - Schemas: `ClassWeightOut`, `PortfolioSummaryOut`, `HoldingOut`.
  - Routes: `GET /portfolio/summary?as_of=` → `PortfolioSummaryOut`; `GET /holdings?as_of=` → `list[HoldingOut]`.

Rules (spec §4): every percentage is 2 dp ROUND_HALF_UP. `unrealized_gain_pct` = summary gain ÷ cost of the PRICED positions × 100, `null` when that cost is 0. `latest_price_date` = newest `price_date` among priced positions, or `null`. `by_asset_class` covers priced positions only, sorted by market value descending (ties by class name); `weight_pct` = class value ÷ total priced market value × 100. Holding `unrealized_gain_pct` = own gain ÷ own cost × 100 (`null` when unpriced or cost 0); `weight_pct` = own market value ÷ total priced market value × 100 (`null` when unpriced). Holdings sort: asset class ascending, then priced before unpriced, then market value descending, then instrument name, then account id.

- [ ] **Step 1: Failing domain tests**

Create `backend/tests/domain/test_portfolio.py`:

```python
from datetime import date
from decimal import Decimal

from ledger.domain.portfolio import ClassWeight, allocation, pct, priced_cost
from ledger.domain.valuation import PositionValue

DAY = date(2026, 9, 18)


def value(instrument_id, cost, market=None):
    market = None if market is None else Decimal(market)
    return PositionValue(
        account_id="ACC1", instrument_id=instrument_id, quantity=Decimal("1"),
        cost_basis=Decimal(cost), price=market, price_date=DAY if market else None,
        market_value=market,
        unrealized_gain=None if market is None else market - Decimal(cost),
        stale=False,
    )


def test_pct_rounds_half_up_to_two_places():
    assert pct(Decimal("1"), Decimal("3")) == Decimal("33.33")
    assert pct(Decimal("2"), Decimal("3")) == Decimal("66.67")
    assert pct(Decimal("3614.00"), Decimal("80000.00")) == Decimal("4.52")   # 4.5175
    assert pct(Decimal("-1300.00"), Decimal("70000.00")) == Decimal("-1.86")


def test_pct_of_zero_is_none_not_an_error():
    assert pct(Decimal("5"), Decimal("0")) is None
    assert pct(Decimal("0"), Decimal("0.00")) is None


def test_priced_cost_leaves_out_unpriced_positions():
    values = [value("A", "70000.00", "71300.00"), value("B", "10000.00")]

    assert priced_cost(values) == Decimal("70000.00")


def test_allocation_groups_priced_value_by_class_largest_first():
    values = [value("HDFC", "70000.00", "73100.00"), value("INFY", "10000.00", "10514.00"),
              value("GOLD", "5000.00", "5200.00"), value("UNPRICED", "1.00")]
    classes = {"HDFC": "EQUITY", "INFY": "EQUITY", "GOLD": "GOLD", "UNPRICED": "DEBT"}

    assert allocation(values, classes) == (
        ClassWeight("EQUITY", Decimal("83614.00"), Decimal("94.15")),
        ClassWeight("GOLD", Decimal("5200.00"), Decimal("5.85")),
    )


def test_allocation_breaks_ties_by_class_name():
    values = [value("B", "1.00", "50.00"), value("A", "1.00", "50.00")]

    result = allocation(values, {"A": "GOLD", "B": "DEBT"})

    assert [w.asset_class for w in result] == ["DEBT", "GOLD"]


def test_allocation_of_nothing_priced_is_empty():
    assert allocation([value("A", "1.00")], {"A": "EQUITY"}) == ()
```

Run: `.venv/bin/pytest backend/tests/domain/test_portfolio.py -q` → FAIL (`ModuleNotFoundError`).

- [ ] **Step 2: Implement `domain/portfolio.py`**

```python
"""Portfolio-level shares and percentages, on plain values.

Every percentage the API reports is computed here, so the browser never does
money arithmetic (spec 2c §4).
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from ledger.domain.money import ZERO, money
from ledger.domain.valuation import PositionValue

PCT_PLACES = Decimal("0.01")


def pct(part: Decimal, whole: Decimal) -> Decimal | None:
    """part / whole x 100 to 2 dp, or None when whole is zero."""
    if whole == ZERO:
        return None
    return (part / whole * 100).quantize(PCT_PLACES, rounding=ROUND_HALF_UP)


@dataclass(frozen=True, slots=True)
class ClassWeight:
    asset_class: str
    market_value: Decimal
    weight_pct: Decimal | None


def priced_cost(values: Iterable[PositionValue]) -> Decimal:
    """The cost of priced positions only: the denominator of a gain percentage."""
    return money(sum((v.cost_basis for v in values if v.market_value is not None), ZERO))


def allocation(
    values: Iterable[PositionValue], asset_class_of: Mapping[str, str]
) -> tuple[ClassWeight, ...]:
    """Priced market value per asset class, largest first.

    Weights are rounded independently, so they need not sum to exactly 100.00.
    """
    totals: dict[str, Decimal] = {}
    for v in values:
        if v.market_value is None:
            continue
        cls = asset_class_of[v.instrument_id]
        totals[cls] = totals.get(cls, ZERO) + v.market_value
    whole = sum(totals.values(), ZERO)
    weights = [ClassWeight(cls, money(total), pct(total, whole)) for cls, total in totals.items()]
    return tuple(sorted(weights, key=lambda w: (-w.market_value, w.asset_class)))
```

Run the domain test → PASS.

- [ ] **Step 3: Failing API tests**

Create `backend/tests/api/test_portfolio_api.py`:

```python
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from ledger.api.app import create_app
from ledger.api.deps import get_today
from ledger.domain.enums import TxnType
from ledger.models import Instrument
from ledger.repositories.prices import PriceRepository
from ledger.services.ledger_service import LedgerService

THURSDAY, FRIDAY = date(2026, 9, 17), date(2026, 9, 18)


def make(id, name, asset_class):
    return Instrument(id=id, name=name, asset_class=asset_class,
                      valuation_method="MARKET_PRICE", currency="INR")


@pytest.fixture
def book(seeded):
    """Beside the seeded HDFCBANK: INFY (equity) and GOLDBEES (gold).

    HDFCBANK 100 @ 700.00, INFY 10 @ 1000.00, GOLDBEES 100 @ 50.00, all on 1 Sep.
    Thursday: only HDFCBANK is priced (713.00). Friday: HDFCBANK 731.00,
    INFY 1051.40, GOLDBEES 52.00.
    """
    seeded.add_all([make("INFY", "Infosys", "EQUITY"), make("GOLDBEES", "Gold BeES", "GOLD")])
    seeded.commit()
    svc = LedgerService(seeded)
    for instrument_id, qty, px in (("HDFCBANK", "100", "700.00"), ("INFY", "10", "1000.00"),
                                   ("GOLDBEES", "100", "50.00")):
        svc.book(account_id="ACC1", instrument_id=instrument_id, txn_type=TxnType.BUY,
                 trade_date=date(2026, 9, 1), quantity=Decimal(qty), price=Decimal(px))
    prices = PriceRepository(seeded)
    prices.upsert("HDFCBANK", THURSDAY, Decimal("713.00"), "nse-udiff")
    for instrument_id, close in (("HDFCBANK", "731.00"), ("INFY", "1051.40"), ("GOLDBEES", "52.00")):
        prices.upsert(instrument_id, FRIDAY, Decimal(close), "nse-udiff")
    seeded.commit()
    return seeded


@pytest.fixture
def client(book):
    app = create_app()
    app.dependency_overrides[get_today] = lambda: FRIDAY
    return TestClient(app)


def test_summary_totals_and_percentages_are_computed_on_the_server(client):
    r = client.get("/portfolio/summary", params={"as_of": "2026-09-18"})

    assert r.status_code == 200
    assert r.json() == {
        "as_of": "2026-09-18",
        "market_value": "88814.00",
        "cost_basis": "85000.00",
        "unrealized_gain": "3814.00",
        "unrealized_gain_pct": "4.49",
        "latest_price_date": "2026-09-18",
        "positions": 3,
        "unpriced": 0,
        "stale": 0,
        "adjusted": 0,
        "by_asset_class": [
            {"asset_class": "EQUITY", "market_value": "83614.00", "weight_pct": "94.15"},
            {"asset_class": "GOLD", "market_value": "5200.00", "weight_pct": "5.85"},
        ],
    }


def test_summary_gain_pct_uses_the_cost_of_priced_positions_only(client):
    """Thursday: only HDFCBANK is priced. 1300 / 70000, not 1300 / 85000."""
    body = client.get("/portfolio/summary", params={"as_of": "2026-09-17"}).json()

    assert body["unrealized_gain"] == "1300.00"
    assert body["unrealized_gain_pct"] == "1.86"
    assert body["cost_basis"] == "85000.00"
    assert body["unpriced"] == 2
    assert body["latest_price_date"] == "2026-09-17"
    assert body["by_asset_class"] == [
        {"asset_class": "EQUITY", "market_value": "71300.00", "weight_pct": "100.00"},
    ]


def test_summary_defaults_to_today(client):
    assert client.get("/portfolio/summary").json()["as_of"] == "2026-09-18"


def test_summary_with_nothing_priced_has_null_pct_and_date(client):
    body = client.get("/portfolio/summary", params={"as_of": "2026-09-02"}).json()

    assert body["unrealized_gain_pct"] is None
    assert body["latest_price_date"] is None
    assert body["market_value"] == "0.00"
    assert body["by_asset_class"] == []


def test_holdings_are_enriched_and_sorted_by_class_then_value(client):
    r = client.get("/holdings", params={"as_of": "2026-09-18"})

    assert r.status_code == 200
    rows = r.json()
    assert [h["instrument_id"] for h in rows] == ["HDFCBANK", "INFY", "GOLDBEES"]
    hdfc = rows[0]
    assert hdfc["instrument_name"] == "HDFC Bank"
    assert hdfc["account_name"] == "Zerodha"
    assert hdfc["asset_class"] == "EQUITY"
    assert hdfc["market_value"] == "73100.00"
    assert hdfc["unrealized_gain_pct"] == "4.43"
    assert hdfc["weight_pct"] == "82.31"
    assert hdfc["price_adjusted"] is False
    assert (rows[1]["unrealized_gain_pct"], rows[1]["weight_pct"]) == ("5.14", "11.84")
    assert (rows[2]["unrealized_gain_pct"], rows[2]["weight_pct"]) == ("4.00", "5.85")


def test_an_unpriced_holding_sorts_last_in_its_class_with_null_figures(client):
    rows = client.get("/holdings", params={"as_of": "2026-09-17"}).json()

    assert [h["instrument_id"] for h in rows] == ["HDFCBANK", "INFY", "GOLDBEES"]
    infy = rows[1]
    assert infy["market_value"] is None
    assert infy["unrealized_gain_pct"] is None
    assert infy["weight_pct"] is None
    assert rows[0]["weight_pct"] == "100.00"
```

Run: `.venv/bin/pytest backend/tests/api/test_portfolio_api.py -q` → FAIL (`ImportError: get_today`).

- [ ] **Step 4: `get_today`, `AccountRepository.list_all`**

`backend/src/ledger/api/deps.py`, add:

```python
def get_today() -> date:
    """Today in India. A dependency, so tests can pin the date."""
    return today_in_india()
```

`backend/src/ledger/repositories/accounts.py`, add (import `select` if not imported):

```python
    def list_all(self) -> list[Account]:
        return list(self.session.scalars(select(Account).order_by(Account.name, Account.id)))
```

- [ ] **Step 5: Service**

Create `backend/src/ledger/services/portfolio.py`:

```python
"""Portfolio-level views the UI reads: the summary and enriched holdings."""

from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from ledger.domain.money import ZERO, money
from ledger.domain.portfolio import ClassWeight, allocation, pct, priced_cost
from ledger.domain.valuation import PositionValue, summarize
from ledger.repositories.accounts import AccountRepository
from ledger.repositories.instruments import InstrumentRepository
from ledger.services.valuation import ValuationService


@dataclass(frozen=True, slots=True)
class Summary:
    as_of: date
    market_value: Decimal
    cost_basis: Decimal
    unrealized_gain: Decimal
    unrealized_gain_pct: Decimal | None
    latest_price_date: date | None
    positions: int
    unpriced: int
    stale: int
    adjusted: int
    by_asset_class: tuple[ClassWeight, ...]


@dataclass(frozen=True, slots=True)
class Holding:
    account_id: str
    instrument_id: str
    quantity: Decimal
    cost_basis: Decimal
    price: Decimal | None
    price_date: date | None
    market_value: Decimal | None
    unrealized_gain: Decimal | None
    stale: bool
    price_adjusted: bool
    instrument_name: str
    asset_class: str
    account_name: str
    unrealized_gain_pct: Decimal | None
    weight_pct: Decimal | None


class PortfolioService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _values(self, as_of: date) -> tuple[PositionValue, ...]:
        return ValuationService(self.session).value_as_of(as_of)

    def summary(self, as_of: date) -> Summary:
        values = self._values(as_of)
        total = summarize(values, as_of)
        classes = {i.id: i.asset_class for i in InstrumentRepository(self.session).list_all()}
        dates = [v.price_date for v in values if v.market_value is not None]
        return Summary(
            as_of=as_of,
            market_value=total.market_value,
            cost_basis=total.cost_basis,
            unrealized_gain=total.unrealized_gain,
            unrealized_gain_pct=pct(total.unrealized_gain, priced_cost(values)),
            latest_price_date=max(dates) if dates else None,
            positions=total.positions,
            unpriced=total.unpriced,
            stale=total.stale,
            adjusted=total.adjusted,
            by_asset_class=allocation(values, classes),
        )

    def holdings(self, as_of: date) -> list[Holding]:
        values = self._values(as_of)
        instruments = {i.id: i for i in InstrumentRepository(self.session).list_all()}
        accounts = {a.id: a.name for a in AccountRepository(self.session).list_all()}
        whole = money(sum((v.market_value for v in values if v.market_value is not None), ZERO))
        rows = [
            Holding(
                **asdict(v),
                instrument_name=instruments[v.instrument_id].name,
                asset_class=instruments[v.instrument_id].asset_class,
                account_name=accounts[v.account_id],
                unrealized_gain_pct=(
                    None if v.unrealized_gain is None else pct(v.unrealized_gain, v.cost_basis)
                ),
                weight_pct=None if v.market_value is None else pct(v.market_value, whole),
            )
            for v in values
        ]
        return sorted(rows, key=lambda h: (
            h.asset_class,
            h.market_value is None,
            -(h.market_value or ZERO),
            h.instrument_name,
            h.account_id,
        ))
```

`asdict(v)` on a slots dataclass works and yields exactly `PositionValue`'s fields, which `Holding` repeats in the same names. If `PositionValue` ever gains a field, `Holding(**asdict(v), ...)` fails loudly, which is intended.

- [ ] **Step 6: Schemas and router**

Append to `backend/src/ledger/api/schemas.py`:

```python
class ClassWeightOut(BaseModel):
    asset_class: str
    market_value: Decimal
    weight_pct: Decimal | None

    @field_serializer("market_value")
    def _decimal_as_string(self, v: Decimal) -> str:
        return str(v)

    @field_serializer("weight_pct")
    def _optional_decimal_as_string(self, v: Decimal | None) -> str | None:
        return None if v is None else str(v)


class PortfolioSummaryOut(BaseModel):
    as_of: date
    market_value: Decimal
    cost_basis: Decimal
    unrealized_gain: Decimal
    unrealized_gain_pct: Decimal | None
    latest_price_date: date | None
    positions: int
    unpriced: int
    stale: int
    adjusted: int
    by_asset_class: list[ClassWeightOut]

    @field_serializer("market_value", "cost_basis", "unrealized_gain")
    def _decimal_as_string(self, v: Decimal) -> str:
        return str(v)

    @field_serializer("unrealized_gain_pct")
    def _optional_decimal_as_string(self, v: Decimal | None) -> str | None:
        return None if v is None else str(v)


class HoldingOut(PositionValueOut):
    instrument_name: str
    asset_class: str
    account_name: str
    unrealized_gain_pct: Decimal | None
    weight_pct: Decimal | None

    @field_serializer("unrealized_gain_pct", "weight_pct")
    def _optional_pct_as_string(self, v: Decimal | None) -> str | None:
        return None if v is None else str(v)
```

Create `backend/src/ledger/api/routers/portfolio.py`:

```python
from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ledger.api.deps import get_session, get_today
from ledger.api.schemas import HoldingOut, PortfolioSummaryOut
from ledger.services.portfolio import PortfolioService

router = APIRouter(tags=["portfolio"])


@router.get("/portfolio/summary", response_model=PortfolioSummaryOut)
def portfolio_summary(
    as_of: date | None = None,
    session: Session = Depends(get_session),
    today: date = Depends(get_today),
):
    """Net worth, cost, gain and allocation on `as_of`, by default today in India."""
    summary = PortfolioService(session).summary(as_of or today)
    return PortfolioSummaryOut.model_validate(summary, from_attributes=True)


@router.get("/holdings", response_model=list[HoldingOut])
def holdings(
    as_of: date | None = None,
    session: Session = Depends(get_session),
    today: date = Depends(get_today),
):
    """Every open position with its instrument, account, gain % and weight."""
    rows = PortfolioService(session).holdings(as_of or today)
    return [HoldingOut.model_validate(h, from_attributes=True) for h in rows]
```

`model_validate(summary, from_attributes=True)` must also convert the nested `ClassWeight` tuple; Pydantic does this with `from_attributes=True`. If it does not in this Pydantic version, build `by_asset_class=[ClassWeightOut.model_validate(w, from_attributes=True) for w in summary.by_asset_class]` explicitly.

Register it in `backend/src/ledger/api/app.py`: import `portfolio` from the routers package and add `app.include_router(portfolio.router)`.

- [ ] **Step 7: Run and commit**

Run: `.venv/bin/pytest` → green.

```bash
git add backend/src/ledger/domain/portfolio.py backend/src/ledger/services/portfolio.py backend/src/ledger/api backend/src/ledger/repositories/accounts.py backend/tests/domain/test_portfolio.py backend/tests/api/test_portfolio_api.py
git commit -m "Serve the portfolio summary and enriched holdings

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: Open tax lots endpoint

**Files:**
- Modify: `backend/src/ledger/services/portfolio.py` (add `OpenLot`, `open_lots`)
- Modify: `backend/src/ledger/api/schemas.py` (`LotOut`), `backend/src/ledger/api/routers/portfolio.py` (`GET /lots`)
- Test: `backend/tests/api/test_lots_api.py`

**Interfaces:**
- Consumes: `RecomputeService(session).ledger_events(instrument_id=None) -> list[LedgerEvent]`; `replay(events).lots -> tuple[LotRecord, ...]` (fields: `lot_id, account_id, instrument_id, acquired_on, original_quantity, remaining_quantity, total_cost, remaining_cost`); `price()` from `ledger.domain.money`.
- Produces:
  - `@dataclass(frozen=True, slots=True) class OpenLot: lot_id: str; account_id: str; instrument_id: str; acquired_on: date; remaining_quantity: Decimal; remaining_cost: Decimal; cost_per_unit: Decimal; is_bonus: bool`
  - `PortfolioService.open_lots(instrument_id: str | None = None, account_id: str | None = None) -> list[OpenLot]`
  - `LotOut` schema; `GET /lots?instrument_id=&account_id=` → `list[LotOut]`.

Lots are derived from a fresh replay of the ledger, not read from `tax_lots` (which is only refreshed by `ledger recompute`), so they are always current. A lot is open when `remaining_quantity > 0`. A bonus lot's `lot_id` is the BONUS transaction's id (see `replay.py`, `apply_bonus(..., new_lot_id=e.txn_id)`), so `is_bonus = lot_id in {ids of BONUS events}`. `cost_per_unit = price(remaining_cost / remaining_quantity)` (4 dp). Sort by `acquired_on`, then `lot_id`.

- [ ] **Step 1: Failing tests**

Create `backend/tests/api/test_lots_api.py`:

```python
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from ledger.api.app import create_app
from ledger.domain.enums import TxnType
from ledger.services.ledger_service import LedgerService


@pytest.fixture
def client(seeded):
    """The demo's real HDFC Bank trades, fees included."""
    svc = LedgerService(seeded)
    for day, txn_type, qty, px, fees in (
        (date(2021, 3, 12), TxnType.BUY, "240", "1551.95", "24.50"),
        (date(2023, 8, 8), TxnType.BUY, "180", "1649.90", "18.00"),
        (date(2025, 8, 1), TxnType.SELL, "300", "2012.20", "30.00"),
    ):
        svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=txn_type,
                 trade_date=day, quantity=Decimal(qty), price=Decimal(px), fees=Decimal(fees))
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=TxnType.BONUS,
             trade_date=date(2025, 8, 26), quantity=Decimal("0"), price=Decimal("0"),
             ratio_from=1, ratio_to=1)
    seeded.commit()
    return TestClient(create_app())


def test_open_lots_are_the_unsold_remainder_and_the_bonus_lot(client):
    r = client.get("/lots", params={"instrument_id": "HDFCBANK"})

    assert r.status_code == 200
    lots = r.json()
    # The 2021 lot was sold in full, so it is not open.
    assert [(lot["acquired_on"], lot["remaining_quantity"], lot["remaining_cost"],
             lot["cost_per_unit"], lot["is_bonus"]) for lot in lots] == [
        ("2023-08-08", "120.0000", "198000.00", "1650.0000", False),
        ("2025-08-26", "120.0000", "0.00", "0.0000", True),
    ]
    assert {lot["account_id"] for lot in lots} == {"ACC1"}


def test_lots_filter_by_account(client):
    assert client.get("/lots", params={"account_id": "NOPE"}).json() == []
    assert len(client.get("/lots", params={"account_id": "ACC1"}).json()) == 2


def test_lots_without_filters_cover_every_instrument(client):
    assert len(client.get("/lots").json()) == 2


def test_an_unknown_instrument_has_no_lots(client):
    assert client.get("/lots", params={"instrument_id": "NOPE"}).json() == []
```

Run → FAIL (404 for `/lots`).

- [ ] **Step 2: Implement**

In `backend/src/ledger/services/portfolio.py` add imports (`from ledger.domain.enums import TxnType`, `from ledger.domain.money import price`, `from ledger.domain.replay import replay`, `from ledger.services.recompute import RecomputeService`) and:

```python
@dataclass(frozen=True, slots=True)
class OpenLot:
    lot_id: str
    account_id: str
    instrument_id: str
    acquired_on: date
    remaining_quantity: Decimal
    remaining_cost: Decimal
    cost_per_unit: Decimal
    is_bonus: bool
```

and on `PortfolioService`:

```python
    def open_lots(
        self, instrument_id: str | None = None, account_id: str | None = None
    ) -> list[OpenLot]:
        """Every lot with units left, from a fresh replay of the ledger.

        Replayed rather than read from tax_lots, which only `ledger recompute`
        refreshes, so a transaction booked a moment ago is already here.
        """
        events = RecomputeService(self.session).ledger_events(instrument_id)
        bonus_ids = {e.txn_id for e in events if e.txn_type is TxnType.BONUS}
        lots = [
            OpenLot(
                lot_id=lot.lot_id,
                account_id=lot.account_id,
                instrument_id=lot.instrument_id,
                acquired_on=lot.acquired_on,
                remaining_quantity=lot.remaining_quantity,
                remaining_cost=lot.remaining_cost,
                cost_per_unit=price(lot.remaining_cost / lot.remaining_quantity),
                is_bonus=lot.lot_id in bonus_ids,
            )
            for lot in replay(events).lots
            if lot.remaining_quantity > ZERO
            and (account_id is None or lot.account_id == account_id)
        ]
        return sorted(lots, key=lambda lot: (lot.acquired_on, lot.lot_id))
```

`backend/src/ledger/api/schemas.py`:

```python
class LotOut(BaseModel):
    lot_id: str
    account_id: str
    instrument_id: str
    acquired_on: date
    remaining_quantity: Decimal
    remaining_cost: Decimal
    cost_per_unit: Decimal
    is_bonus: bool

    @field_serializer("remaining_quantity", "remaining_cost", "cost_per_unit")
    def _decimal_as_string(self, v: Decimal) -> str:
        return str(v)
```

`backend/src/ledger/api/routers/portfolio.py`:

```python
@router.get("/lots", response_model=list[LotOut])
def open_lots(
    instrument_id: str | None = None,
    account_id: str | None = None,
    session: Session = Depends(get_session),
):
    """Open tax lots, oldest first, optionally for one instrument and/or account."""
    lots = PortfolioService(session).open_lots(instrument_id, account_id)
    return [LotOut.model_validate(lot, from_attributes=True) for lot in lots]
```

If `remaining_quantity` serialises as `"120"` rather than `"120.0000"`, quantize it with `quantity()` from `ledger.domain.money` in `open_lots`; the test pins the 4-dp form the rest of the API uses.

- [ ] **Step 3: Run and commit**

Run: `.venv/bin/pytest` → green.

```bash
git add backend/src/ledger/services/portfolio.py backend/src/ledger/api backend/tests/api/test_lots_api.py
git commit -m "Serve open tax lots from a fresh replay

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: Rebuild the daily series after every write, and the price-refresh endpoint

**Files:**
- Modify: `backend/src/ledger/services/valuation.py` (add `refresh_from`)
- Modify: `backend/src/ledger/api/routers/transactions.py` (rebuild after create/reverse)
- Modify: `backend/src/ledger/api/routers/prices.py` (`POST /prices/fetch`)
- Modify: `backend/src/ledger/api/deps.py` (`get_price_service`)
- Modify: `backend/src/ledger/api/schemas.py` (`FetchReportOut`)
- Test: `backend/tests/services/test_valuation.py` (append), `backend/tests/api/test_rebuild_after_write.py`

**Interfaces:**
- Consumes: `ValuationService.rebuild_daily(*, end, start=None) -> DailyRebuildReport`; `FetchReport` (Task 4, with `earliest_price_date`); `build_price_service(session, client, today)`; `make_client()`; `get_today` (Task 5).
- Produces:
  - `ValuationService.refresh_from(start: date, today: date) -> DailyRebuildReport | None` — rebuilds `[max(start, first trade date), today]`; returns `None` (and does nothing) when the ledger is empty or the clamped start is after `today`. Never commits.
  - `get_price_service(session=Depends(get_session), today=Depends(get_today))` — a generator dependency yielding a `PriceService` wired to the real sources, closing its HTTP client afterwards.
  - `FetchReportOut`; route `POST /prices/fetch` → `FetchReportOut`.

- [ ] **Step 1: Failing service tests**

Append to `backend/tests/services/test_valuation.py`:

```python
def test_refresh_from_clamps_to_the_first_trade_and_ends_today(seeded):
    book(seeded, TxnType.BUY, date(2026, 9, 1), "100", "700.00")
    price(seeded, FRIDAY, "731.00")
    seeded.commit()

    report = ValuationService(seeded).refresh_from(date(2026, 1, 1), today=SUNDAY)

    assert (report.start, report.end) == (date(2026, 9, 1), SUNDAY)
    assert report.days == 20


def test_refresh_from_a_future_date_does_nothing(seeded):
    book(seeded, TxnType.BUY, date(2026, 9, 1), "100", "700.00")
    seeded.commit()

    assert ValuationService(seeded).refresh_from(date(2026, 12, 1), today=SUNDAY) is None


def test_refresh_from_an_empty_ledger_does_nothing(seeded):
    assert ValuationService(seeded).refresh_from(FRIDAY, today=SUNDAY) is None
```

Run → FAIL (`AttributeError: refresh_from`).

- [ ] **Step 2: Implement `refresh_from`**

In `backend/src/ledger/services/valuation.py`:

```python
    def refresh_from(self, start: date, today: date) -> DailyRebuildReport | None:
        """Rebuild the series from `start` to `today` after a write. The caller commits.

        A start before the first trade begins at the first trade instead. A
        start after today (a future-dated trade) has nothing to rebuild yet.
        """
        events = self._events()
        if not events:
            return None
        start = max(start, min(e.trade_date for e in events))
        if start > today:
            return None
        return self.rebuild_daily(start=start, end=today)
```

Run the service tests → PASS.

- [ ] **Step 3: Failing API tests**

Create `backend/tests/api/test_rebuild_after_write.py`:

```python
from datetime import date
from decimal import Decimal

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from ledger.api.app import create_app
from ledger.api.deps import get_price_service, get_session, get_today
from ledger.repositories.prices import PriceRepository
from ledger.services.pricing import FetchReport
from ledger.services.valuation import ValuationService

THURSDAY, FRIDAY, SUNDAY = date(2026, 9, 17), date(2026, 9, 18), date(2026, 9, 20)

BUY = {"account_id": "ACC1", "instrument_id": "HDFCBANK", "txn_type": "BUY",
       "trade_date": "2026-09-17", "quantity": "10", "price": "700.00"}


@pytest.fixture
def app(seeded):
    PriceRepository(seeded).upsert("HDFCBANK", FRIDAY, Decimal("731.00"), "nse-udiff")
    seeded.commit()
    app = create_app()
    app.dependency_overrides[get_today] = lambda: SUNDAY
    return app


@pytest.fixture
def client(app):
    return TestClient(app)


def series(client):
    return {p["valuation_date"]: p for p in
            client.get("/valuations", params={"from": "2026-09-17", "to": "2026-09-20"}).json()}


def test_a_new_transaction_is_in_the_series_at_once(client):
    assert client.post("/transactions", json=BUY).status_code == 201

    points = series(client)
    assert sorted(points) == ["2026-09-17", "2026-09-18", "2026-09-19", "2026-09-20"]
    assert points["2026-09-17"]["unpriced"] == 1          # no price on or before Thursday
    assert points["2026-09-18"]["market_value"] == "7310.00"
    assert points["2026-09-20"]["market_value"] == "7310.00"


def test_a_reversal_removes_the_transaction_from_the_series(client):
    txn = client.post("/transactions", json=BUY).json()

    r = client.post(f"/transactions/{txn['id']}/reverse", json={"reason": "typo"})

    assert r.status_code == 201
    assert series(client) == {}


def test_a_future_dated_transaction_is_accepted(client):
    r = client.post("/transactions", json={**BUY, "trade_date": "2026-12-01"})

    assert r.status_code == 201


def test_a_failed_rebuild_rolls_back_the_transaction(app, monkeypatch):
    def boom(self, start, today):
        raise RuntimeError("rebuild failed")

    monkeypatch.setattr(ValuationService, "refresh_from", boom)
    client = TestClient(app, raise_server_exceptions=False)

    assert client.post("/transactions", json=BUY).status_code == 500
    assert client.get("/transactions").json() == []


class StubPriceService:
    """Stores one price the way the real service would, and reports it."""

    def __init__(self, session, report):
        self.session, self.report = session, report

    def fetch_latest(self):
        if self.report.earliest_price_date is not None:
            PriceRepository(self.session).upsert(
                "HDFCBANK", self.report.earliest_price_date, Decimal("713.00"), "nse-udiff")
            self.session.commit()
        return self.report


def stub(app, report):
    def override(session=Depends(get_session)):
        return StubPriceService(session, report)
    app.dependency_overrides[get_price_service] = override


def test_fetch_returns_the_report_and_rebuilds_from_the_earliest_price(app, client):
    client.post("/transactions", json=BUY)
    stub(app, FetchReport(prices_written=1, days_ok=1, earliest_price_date=THURSDAY))

    r = client.post("/prices/fetch")

    assert r.status_code == 200
    body = r.json()
    assert body["prices_written"] == 1
    assert body["earliest_price_date"] == "2026-09-17"
    assert body["failures"] == []
    assert series(client)["2026-09-17"]["market_value"] == "7130.00"   # now priced


def test_fetch_failures_are_reported_with_200(app, client):
    stub(app, FetchReport(days_failed=1, failures=["nse 2026-09-18: HTTP 503"]))

    r = client.post("/prices/fetch")

    assert r.status_code == 200
    assert r.json()["failures"] == ["nse 2026-09-18: HTTP 503"]
    assert r.json()["earliest_price_date"] is None
```

Run → FAIL (`ImportError: get_price_service`).

- [ ] **Step 4: Implement**

`backend/src/ledger/api/deps.py` — add (imports: `Depends` from fastapi, `make_client` from `ledger.pricing.http`, `build_price_service` and `PriceService` from `ledger.services.pricing`):

```python
def get_price_service(
    session: Session = Depends(get_session), today: date = Depends(get_today)
) -> Iterator[PriceService]:
    """The price service wired to the real sources, for one request."""
    with make_client() as client:
        yield build_price_service(session, client, today)
```

`get_today` must be defined above `get_price_service`.

`backend/src/ledger/api/schemas.py`:

```python
class FetchReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    prices_written: int
    days_ok: int
    days_no_trading: int
    days_failed: int
    days_pending: int
    days_skipped: int
    failures: list[str]
    unroutable: list[str]
    unmatched: list[str]
    earliest_price_date: date | None
```

`backend/src/ledger/api/routers/prices.py` — add, ABOVE the `GET /{instrument_id}` route (imports: `PriceService`, `ValuationService`, `get_price_service`, `get_today`, `FetchReportOut`):

```python
@router.post("/fetch", response_model=FetchReportOut)
def fetch_prices(
    svc: PriceService = Depends(get_price_service),
    session: Session = Depends(get_session),
    today: date = Depends(get_today),
):
    """Fetch today's prices, as `ledger prices fetch` does, then refresh the series.

    A source that fails is reported in the body with a 200: the prices that
    did arrive are stored. The fetch commits day by day (Phase 2a), so the
    rebuild that follows commits on its own.
    """
    report = svc.fetch_latest()
    if report.earliest_price_date is not None:
        ValuationService(session).refresh_from(report.earliest_price_date, today)
        session.commit()
    return FetchReportOut.model_validate(report, from_attributes=True)
```

`backend/src/ledger/api/routers/transactions.py` — add `today: date = Depends(get_today)` to `create_transaction` and `reverse_transaction`; immediately before each `session.commit()` call:

```python
    # Same transaction as the write: if the rebuild fails, nothing is booked.
    ValuationService(session).refresh_from(txn.trade_date, today)
```

(in `reverse_transaction` use `mirror.trade_date`, which equals the original's).

- [ ] **Step 5: Run and commit**

Run: `.venv/bin/pytest` → green. Check that existing transaction API tests still pass; they now also rebuild the series, which is harmless.

```bash
git add backend/src/ledger/services/valuation.py backend/src/ledger/api backend/tests/services/test_valuation.py backend/tests/api/test_rebuild_after_write.py
git commit -m "Keep the daily series current after every write, and refresh prices over the API

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: Filtered, newest-first transaction listing

**Files:**
- Modify: `backend/src/ledger/repositories/transactions.py` (`list_filtered`, `reversal_map`)
- Modify: `backend/src/ledger/api/schemas.py` (`TransactionOut` gains `ratio_from`, `ratio_to`, `reversed_by`)
- Modify: `backend/src/ledger/api/routers/transactions.py` (`list_transactions`)
- Test: `backend/tests/api/test_transactions_api.py` (append; fix existing ordering assertions if any)

**Interfaces:**
- Produces:
  - `TransactionRepository.list_filtered(*, account_id: str | None = None, instrument_id: str | None = None, txn_type: str | None = None, start: date | None = None, end: date | None = None) -> list[Transaction]` ordered `trade_date DESC, created_at DESC, id DESC`.
  - `TransactionRepository.reversal_map() -> dict[str, str]` — original id → id of the entry that reverses it.
  - `TransactionOut`: `ratio_from: int | None`, `ratio_to: int | None`, `reversed_by: str | None = None`.
  - `GET /transactions?account_id=&instrument_id=&txn_type=&from=&to=` — all optional; `from` after `to` → 422 with detail `` "`from` must not be after `to`" ``; unknown `txn_type` → 422 (FastAPI enum validation).

- [ ] **Step 1: Failing tests**

Append to `backend/tests/api/test_transactions_api.py`. Read the file's existing fixtures first; this block defines its own:

```python
from datetime import date as _date
from decimal import Decimal as _D

from ledger.domain.enums import TxnType as _T
from ledger.models import Account as _Account
from ledger.services.ledger_service import LedgerService as _Ledger


@pytest.fixture
def ledger_rows(seeded):
    seeded.add(_Account(id="ACC2", name="Groww", institution="Groww",
                        account_type="DEMAT", currency="INR"))
    seeded.commit()
    svc = _Ledger(seeded)
    first = svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=_T.BUY,
                     trade_date=_date(2026, 9, 1), quantity=_D("10"), price=_D("700"))
    seeded.commit()
    svc.book(account_id="ACC2", instrument_id="HDFCBANK", txn_type=_T.BUY,
             trade_date=_date(2026, 9, 10), quantity=_D("5"), price=_D("720"))
    seeded.commit()
    svc.book(account_id="ACC1", instrument_id="HDFCBANK", txn_type=_T.BONUS,
             trade_date=_date(2026, 9, 20), quantity=_D("0"), price=_D("0"),
             ratio_from=1, ratio_to=1)
    seeded.commit()
    return first


def _types_and_dates(r):
    return [(t["txn_type"], t["trade_date"]) for t in r.json()]


def test_transactions_are_listed_newest_first(client, ledger_rows):
    r = client.get("/transactions")

    assert _types_and_dates(r) == [("BONUS", "2026-09-20"), ("BUY", "2026-09-10"),
                                   ("BUY", "2026-09-01")]


def test_transactions_filter_by_account_type_and_dates(client, ledger_rows):
    assert len(client.get("/transactions", params={"account_id": "ACC2"}).json()) == 1
    assert _types_and_dates(client.get("/transactions", params={"txn_type": "BONUS"})) == [
        ("BONUS", "2026-09-20")]
    r = client.get("/transactions", params={"from": "2026-09-05", "to": "2026-09-15"})
    assert _types_and_dates(r) == [("BUY", "2026-09-10")]


def test_a_reversed_transaction_names_its_reversal(client, ledger_rows):
    mirror = client.post(f"/transactions/{ledger_rows.id}/reverse", json={"reason": "typo"}).json()

    rows = {t["id"]: t for t in client.get("/transactions").json()}

    assert rows[ledger_rows.id]["reversed_by"] == mirror["id"]
    assert rows[mirror["id"]]["reverses_txn_id"] == ledger_rows.id
    assert rows[mirror["id"]]["reversed_by"] is None


def test_a_bonus_row_carries_its_ratio(client, ledger_rows):
    [bonus] = client.get("/transactions", params={"txn_type": "BONUS"}).json()

    assert (bonus["ratio_from"], bonus["ratio_to"]) == (1, 1)


def test_a_reversed_date_range_is_rejected(client, ledger_rows):
    r = client.get("/transactions", params={"from": "2026-09-20", "to": "2026-09-01"})

    assert r.status_code == 422


def test_an_unknown_type_is_rejected(client, ledger_rows):
    assert client.get("/transactions", params={"txn_type": "GIFT"}).status_code == 422
```

If the file has no `client` fixture usable with `seeded`, add one: `TestClient(create_app())`. If an existing test asserts oldest-first order, update it to newest-first and note it in your report.

Run → FAIL.

- [ ] **Step 2: Repository**

In `backend/src/ledger/repositories/transactions.py` (import `date`, and `select` if absent):

```python
    def list_filtered(
        self,
        *,
        account_id: str | None = None,
        instrument_id: str | None = None,
        txn_type: str | None = None,
        start: date | None = None,
        end: date | None = None,
    ) -> list[Transaction]:
        """The ledger as a person reads it: newest first."""
        stmt = select(Transaction)
        if account_id is not None:
            stmt = stmt.where(Transaction.account_id == account_id)
        if instrument_id is not None:
            stmt = stmt.where(Transaction.instrument_id == instrument_id)
        if txn_type is not None:
            stmt = stmt.where(Transaction.txn_type == txn_type)
        if start is not None:
            stmt = stmt.where(Transaction.trade_date >= start)
        if end is not None:
            stmt = stmt.where(Transaction.trade_date <= end)
        stmt = stmt.order_by(
            Transaction.trade_date.desc(), Transaction.created_at.desc(), Transaction.id.desc()
        )
        return list(self.session.scalars(stmt))

    def reversal_map(self) -> dict[str, str]:
        """Original transaction id -> the id of the entry that reverses it."""
        rows = self.session.execute(
            select(Transaction.reverses_txn_id, Transaction.id)
            .where(Transaction.reverses_txn_id.is_not(None))
        )
        return {original: mirror for original, mirror in rows}
```

- [ ] **Step 3: Schema and router**

`TransactionOut` gains, after `reverses_txn_id`:

```python
    ratio_from: int | None
    ratio_to: int | None
    # Set on an original that has been reversed: the id of its reversing entry.
    reversed_by: str | None = None
```

`list_transactions` becomes (imports: `date`, `Query`, `TxnType`):

```python
@router.get("", response_model=list[TransactionOut])
def list_transactions(
    account_id: str | None = None,
    instrument_id: str | None = None,
    txn_type: TxnType | None = None,
    start: date | None = Query(None, alias="from"),
    end: date | None = Query(None, alias="to"),
    session: Session = Depends(get_session),
):
    """The ledger, newest first. Both rows of a reversal are always listed."""
    if start and end and start > end:
        raise HTTPException(422, "`from` must not be after `to`")
    repo = TransactionRepository(session)
    reversed_by = repo.reversal_map()
    rows = repo.list_filtered(
        account_id=account_id,
        instrument_id=instrument_id,
        txn_type=txn_type.value if txn_type else None,
        start=start,
        end=end,
    )
    return [
        TransactionOut.model_validate(t, from_attributes=True).model_copy(
            update={"reversed_by": reversed_by.get(t.id)}
        )
        for t in rows
    ]
```

- [ ] **Step 4: Run and commit**

Run: `.venv/bin/pytest` → green.

```bash
git add backend/src/ledger/repositories/transactions.py backend/src/ledger/api backend/tests/api/test_transactions_api.py
git commit -m "Filter the transaction list and show each reversal's partner

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 9: OpenAPI snapshot and the Makefile

**Files:**
- Create: `scripts/export_openapi.py`
- Create: `frontend/src/api/openapi.json` (generated)
- Create: `Makefile`
- Test: `backend/tests/api/test_openapi_snapshot.py`

**Interfaces:**
- Produces: `frontend/src/api/openapi.json` — the API contract the frontend's types are generated from (Task 10). `make openapi` regenerates it (Task 10 extends the target to also regenerate the TypeScript types). `make test-backend`.

- [ ] **Step 1: Failing test**

Create `backend/tests/api/test_openapi_snapshot.py`:

```python
import json
import pathlib

from ledger.api.app import create_app

SNAPSHOT = pathlib.Path(__file__).resolve().parents[3] / "frontend" / "src" / "api" / "openapi.json"


def render() -> str:
    return json.dumps(create_app().openapi(), indent=2, sort_keys=True) + "\n"


def test_the_committed_openapi_snapshot_matches_the_api():
    """The frontend's types are generated from this file. Run `make openapi`."""
    assert SNAPSHOT.exists(), "run `make openapi` and commit frontend/src/api/openapi.json"
    assert SNAPSHOT.read_text() == render(), "the API changed: run `make openapi` and commit"
```

Run → FAIL (file missing).

- [ ] **Step 2: Export script**

Create `scripts/export_openapi.py`:

```python
"""Write the API's OpenAPI document to frontend/src/api/openapi.json.

The frontend's TypeScript types are generated from that file, and a backend
test fails when it falls behind the API. Run via `make openapi`.
"""

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))

from ledger.api.app import create_app  # noqa: E402

TARGET = ROOT / "frontend" / "src" / "api" / "openapi.json"


def main() -> None:
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(json.dumps(create_app().openapi(), indent=2, sort_keys=True) + "\n")
    print(f"wrote {TARGET.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 3: Makefile**

Create `Makefile` at the repo root (recipe lines are indented with a TAB):

```make
.PHONY: openapi test test-backend

PY := .venv/bin/python

openapi:
	$(PY) scripts/export_openapi.py

test-backend:
	.venv/bin/pytest

test: test-backend
```

- [ ] **Step 4: Generate, run, inspect**

Run: `make openapi` → `wrote frontend/src/api/openapi.json`. Then `.venv/bin/pytest` → green.

Inspect the snapshot: `python3 -c "import json;d=json.load(open('frontend/src/api/openapi.json'));print(sorted(d['components']['schemas']))"`. It must list at least `AccountCreate, AccountOut, ClassWeightOut, FetchReportOut, HoldingOut, InstrumentCreate, InstrumentOut, LotOut, PortfolioSummaryOut, PositionValueOut, PriceOut, ReverseRequest, TransactionCreate, TransactionOut, ValuationPointOut` and the enums `AccountType, AssetClass, TxnType, ValuationMethod`. Also confirm money fields in response schemas are `"type": "string"` (e.g. `HoldingOut.market_value` is `anyOf: [{type: string}, {type: null}]`). Paste the schema list and one money field's schema into your report. If any name differs from this list, report it: later tasks depend on these exact names.

- [ ] **Step 5: Commit**

```bash
git add scripts/export_openapi.py frontend/src/api/openapi.json Makefile backend/tests/api/test_openapi_snapshot.py
git commit -m "Snapshot the OpenAPI document the frontend is typed from

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

**── Milestone M2 gate: Opus review + mutation eval of Tasks 5–9. Any API change made in a fix round must be followed by `make openapi`. ──**

---
# Milestone M3 — Frontend foundation

Frontend conventions for every remaining task:

- Work in `frontend/`. Run `npm` from there. Use exactly the dependency versions in Task 10.
- Strict TypeScript. No `any`; no `@ts-ignore`.
- API types come only from `src/api/schema.d.ts` (generated) via the aliases in `src/api/client.ts`. Never hand-write an API type.
- Money and quantities are strings. Format with `src/lib/money.ts`. Only `src/lib/chart.ts` converts them to numbers.
- Tests: Vitest + Testing Library + MSW in `frontend/tests/`. Query by role/label/text, not by CSS class. Before each commit run `npm run lint && npm run typecheck && npm test` — all must pass.
- Styling: Tailwind utility classes. Palette: page `bg-slate-50`, cards `bg-white` with `border border-slate-200 rounded-xl`, text `text-slate-900`/`text-slate-500`; gains `text-emerald-700`, losses `text-rose-700`; dark mode via `dark:` variants (`dark:bg-slate-950`, cards `dark:bg-slate-900 dark:border-slate-800`, text `dark:text-slate-100`). Numbers right-aligned with `tabular-nums`. System font stack only (no web fonts).

### Task 10: Scaffold the frontend

**Files (all created):**
- `frontend/package.json`, `frontend/package-lock.json` (by `npm install`), `frontend/index.html`, `frontend/vite.config.ts`, `frontend/tsconfig.json`, `frontend/eslint.config.js`
- `frontend/src/main.tsx`, `frontend/src/App.tsx`, `frontend/src/index.css`, `frontend/src/vite-env.d.ts`
- `frontend/src/api/schema.d.ts` (generated)
- `frontend/tests/setup.ts`, `frontend/tests/msw/server.ts`, `frontend/tests/app.test.tsx`, `frontend/tests/lint.test.ts`
- `scripts/dev.sh`
- Modify: `Makefile`, `.gitignore`

**Interfaces:**
- Consumes: `frontend/src/api/openapi.json` (Task 9).
- Produces: `npm run dev|build|typecheck|lint|test|e2e|openapi`; `tests/setup.ts` (jest-dom matchers, MSW lifecycle, ResizeObserver stub); `tests/msw/server.ts` exporting `server`; `make dev`, `make test`, `make openapi` (now also regenerates `schema.d.ts`); Vite proxy `/api/*` → `$VITE_API_TARGET` (default `http://127.0.0.1:8000`) with the `/api` prefix stripped.

- [ ] **Step 1: `package.json`**

```json
{
  "name": "ledger-web",
  "private": true,
  "version": "0.1.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "tsc --noEmit && vite build",
    "typecheck": "tsc --noEmit",
    "lint": "eslint .",
    "test": "vitest run",
    "test:watch": "vitest",
    "e2e": "playwright test",
    "openapi": "openapi-typescript src/api/openapi.json -o src/api/schema.d.ts"
  },
  "dependencies": {
    "@tanstack/react-query": "5.104.1",
    "react": "19.3.0",
    "react-dom": "19.3.0",
    "react-is": "19.3.0",
    "react-router": "7.18.4",
    "recharts": "3.10.1"
  },
  "devDependencies": {
    "@eslint/js": "9.39.5",
    "@playwright/test": "1.63.0",
    "@tailwindcss/vite": "4.3.3",
    "@testing-library/dom": "10.4.2",
    "@testing-library/jest-dom": "6.10.0",
    "@testing-library/react": "16.3.3",
    "@testing-library/user-event": "14.6.7",
    "@types/node": "24.19.1",
    "@types/react": "19.3.0",
    "@types/react-dom": "19.3.0",
    "@vitejs/plugin-react": "5.2.0",
    "eslint": "9.39.5",
    "eslint-plugin-react-hooks": "7.1.1",
    "globals": "17.13.0",
    "jsdom": "26.1.0",
    "msw": "2.15.0",
    "openapi-typescript": "7.13.0",
    "tailwindcss": "4.3.3",
    "typescript": "5.9.3",
    "typescript-eslint": "8.71.1",
    "vite": "7.3.7",
    "vitest": "3.2.7"
  }
}
```

Run: `cd frontend && npm install`. Expected: completes; peer-dependency warnings are acceptable, errors are not. If `npm install` fails with ERESOLVE, report the exact message instead of changing versions or using `--force`/`--legacy-peer-deps`.

- [ ] **Step 2: Config files**

`frontend/index.html`:

```html
<!doctype html>
<html lang="en-IN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <meta name="color-scheme" content="light dark" />
    <title>Ledger</title>
  </head>
  <body class="bg-slate-50 text-slate-900 antialiased dark:bg-slate-950 dark:text-slate-100">
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>
```

`frontend/vite.config.ts`:

```ts
/// <reference types="vitest/config" />
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The API binds to 127.0.0.1 only; the browser reaches it through this proxy,
// so no CORS is needed. Playwright points it at the e2e API on another port.
const apiTarget = process.env.VITE_API_TARGET ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": {
        target: apiTarget,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./tests/setup.ts"],
    include: ["tests/**/*.test.{ts,tsx}"],
    css: false,
  },
});
```

`frontend/tsconfig.json`:

```json
{
  "compilerOptions": {
    "target": "ES2022",
    "lib": ["ES2022", "DOM", "DOM.Iterable"],
    "module": "ESNext",
    "moduleResolution": "bundler",
    "jsx": "react-jsx",
    "strict": true,
    "noEmit": true,
    "skipLibCheck": true,
    "isolatedModules": true,
    "resolveJsonModule": true,
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "noFallthroughCasesInSwitch": true,
    "types": ["vite/client", "node"]
  },
  "include": ["src", "tests", "e2e", "vite.config.ts", "playwright.config.ts"]
}
```

`frontend/eslint.config.js`:

```js
import js from "@eslint/js";
import reactHooks from "eslint-plugin-react-hooks";
import globals from "globals";
import tseslint from "typescript-eslint";

const MONEY =
  "Money and quantities stay decimal strings. Format them with src/lib/money.ts; " +
  "only src/lib/chart.ts may turn one into a number, to plot it.";

export default tseslint.config(
  { ignores: ["dist", "src/api/schema.d.ts", "playwright-report", "test-results"] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ["**/*.{ts,tsx}"],
    languageOptions: { globals: { ...globals.browser, ...globals.node } },
    plugins: { "react-hooks": reactHooks },
    rules: {
      "react-hooks/rules-of-hooks": "error",
      "react-hooks/exhaustive-deps": "warn",
    },
  },
  {
    files: ["src/**/*.{ts,tsx}"],
    ignores: ["src/lib/chart.ts"],
    rules: {
      "no-restricted-globals": ["error", { name: "parseFloat", message: MONEY }],
      "no-restricted-syntax": [
        "error",
        { selector: "CallExpression[callee.name='Number']", message: MONEY },
        {
          selector: "MemberExpression[object.name='Number'][property.name='parseFloat']",
          message: MONEY,
        },
        { selector: "UnaryExpression[operator='+']", message: MONEY },
      ],
    },
  },
);
```

`frontend/src/vite-env.d.ts`: `/// <reference types="vite/client" />`

`frontend/src/index.css`:

```css
@import "tailwindcss";

@theme {
  --font-sans: ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
}
```

`frontend/src/App.tsx` (replaced by the router in Task 13):

```tsx
export default function App() {
  return <h1 className="p-6 text-2xl font-semibold">Ledger</h1>;
}
```

`frontend/src/main.tsx`:

```tsx
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./index.css";

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 30_000, retry: 1 } },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>
  </StrictMode>,
);
```

- [ ] **Step 3: Test setup**

`frontend/tests/msw/server.ts`:

```ts
import { setupServer } from "msw/node";

// Default handlers are added in Task 12 (tests/msw/handlers.ts).
export const server = setupServer();
```

`frontend/tests/setup.ts`:

```ts
import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterAll, afterEach, beforeAll } from "vitest";
import { server } from "./msw/server";

// jsdom has no ResizeObserver; Recharts' ResponsiveContainer needs one.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= ResizeObserverStub as unknown as typeof ResizeObserver;

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => {
  server.resetHandlers();
  cleanup();
});
afterAll(() => server.close());
```

- [ ] **Step 4: Tests — the app renders, and the money lint rule bites**

`frontend/tests/app.test.tsx`:

```tsx
import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import App from "../src/App";

it("renders", () => {
  render(<App />);
  expect(screen.getByRole("heading", { name: "Ledger" })).toBeInTheDocument();
});
```

`frontend/tests/lint.test.ts`:

```ts
// @vitest-environment node
import { ESLint } from "eslint";
import { describe, expect, it } from "vitest";

const eslint = new ESLint({ cwd: process.cwd() });

async function ruleIds(code: string, filePath: string): Promise<(string | null)[]> {
  const [result] = await eslint.lintText(code, { filePath });
  return result.messages.map((m) => m.ruleId);
}

describe("the money rule", () => {
  it.each([
    ["parseFloat", "export const x = parseFloat('1.5');", "no-restricted-globals"],
    ["Number()", "export const x = Number('1.5');", "no-restricted-syntax"],
    ["Number.parseFloat", "export const x = Number.parseFloat('1.5');", "no-restricted-syntax"],
    ["unary plus", "const s = '1.5'; export const x = +s;", "no-restricted-syntax"],
  ])("rejects %s in src/", async (_name, code, rule) => {
    expect(await ruleIds(code, "src/pages/Example.ts")).toContain(rule);
  });

  it("allows conversion in src/lib/chart.ts", async () => {
    expect(await ruleIds("export const x = Number('1.5');", "src/lib/chart.ts")).toEqual([]);
  });

  it("allows conversion in tests", async () => {
    expect(await ruleIds("export const x = Number('1.5');", "tests/example.test.ts")).toEqual([]);
  });
});
```

- [ ] **Step 5: Generate types, run checks**

```bash
cd frontend
npm run openapi        # writes src/api/schema.d.ts
npm run lint && npm run typecheck && npm test && npm run build
```

Expected: all pass; `npm test` reports the app and lint tests passing. Confirm `src/api/schema.d.ts` contains `PortfolioSummaryOut` (`grep -c PortfolioSummaryOut src/api/schema.d.ts` ≥ 1).

- [ ] **Step 6: Dev script, Makefile, .gitignore**

`scripts/dev.sh` (then `chmod +x scripts/dev.sh`):

```bash
#!/usr/bin/env bash
# Database, API and web UI for development, all bound to 127.0.0.1.
set -euo pipefail
cd "$(dirname "$0")/.."

docker info >/dev/null 2>&1 || colima start
docker compose up -d --wait
.venv/bin/alembic upgrade head

.venv/bin/uvicorn ledger.api.app:app --host 127.0.0.1 --port 8000 --reload &
API_PID=$!
trap 'kill "$API_PID" 2>/dev/null || true' EXIT

echo "API  http://127.0.0.1:8000/docs"
echo "Web  http://127.0.0.1:5173"
(cd frontend && npm run dev)
```

`Makefile` becomes:

```make
.PHONY: dev openapi test test-backend test-frontend e2e

PY := .venv/bin/python

dev:
	scripts/dev.sh

openapi:
	$(PY) scripts/export_openapi.py
	cd frontend && npm run openapi

test-backend:
	.venv/bin/pytest

test-frontend:
	cd frontend && npm run lint && npm run typecheck && npm test

test: test-backend test-frontend

e2e:
	cd frontend && npm run e2e
```

Append to `.gitignore`:

```
frontend/node_modules/
frontend/dist/
frontend/playwright-report/
frontend/test-results/
```

- [ ] **Step 7: Smoke-run the dev server**

Run `make dev` in the background (or `scripts/dev.sh &`), wait ~10 s, then:

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:5173/
curl -s http://127.0.0.1:5173/api/health
```

Expected: `200`, then `{"status":"ok"}` (proven through the proxy). Stop the processes afterwards (kill the script's process group; check `lsof -i :8000 -i :5173` shows nothing). Paste the two outputs into your report.

- [ ] **Step 8: Commit**

```bash
git add frontend scripts/dev.sh Makefile .gitignore
git commit -m "Scaffold the frontend with typed API access and the money lint rule

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

Check `git status` afterwards: `frontend/node_modules` must not be staged.

---

### Task 11: Money and date formatting

**Files:**
- Create: `frontend/src/lib/money.ts`, `frontend/src/lib/dates.ts`, `frontend/src/lib/labels.ts`
- Test: `frontend/tests/lib/money.test.ts`, `frontend/tests/lib/dates.test.ts`

**Interfaces:**
- Produces:
  - `money.ts`: `DASH = "—"`; `formatINR(value: string | null | undefined, opts?: { places?: number; signed?: boolean }): string`; `formatQty(value: string | null | undefined): string`; `formatPct(value: string | null | undefined, opts?: { signed?: boolean }): string`; `compareDecimal(a: string, b: string): -1 | 0 | 1`; `signOf(value: string | null | undefined): -1 | 0 | 1` (null → 0).
  - `dates.ts`: `type Range = "1M" | "3M" | "6M" | "1Y" | "3Y" | "5Y" | "ALL"`; `RANGES: readonly Range[]`; `ALL_START = "2000-01-01"`; `rangeStart(range: Range, today: string): string`; `formatDate(iso: string | null | undefined): string`; `todayInIndia(now?: Date): string`.
  - `labels.ts`: `assetClassLabel(code: string): string`; `txnTypeLabel(code: string): string`.

All functions are pure. Money is never converted to a JS number: rounding uses `BigInt` on the digit string, half-up on the magnitude (so `-0.005` → `-0.01`, matching the backend's ROUND_HALF_UP).

- [ ] **Step 1: Failing tests**

`frontend/tests/lib/money.test.ts`:

```ts
import { describe, expect, it } from "vitest";
import { compareDecimal, DASH, formatINR, formatPct, formatQty, signOf } from "../../src/lib/money";

describe("formatINR", () => {
  it.each([
    ["617791.59", "₹6,17,791.59"],
    ["1234567.8", "₹12,34,567.80"],
    ["100", "₹100.00"],
    ["999.99", "₹999.99"],
    ["1000", "₹1,000.00"],
    ["100000", "₹1,00,000.00"],
    ["12345678901234567.89", "₹12,34,56,78,90,12,34,567.89"],
    ["0.5", "₹0.50"],
    ["999.995", "₹1,000.00"],
    ["2.345", "₹2.35"],
    ["2.344", "₹2.34"],
    ["-1300.00", "-₹1,300.00"],
    ["-0.005", "-₹0.01"],
    ["-0.004", "₹0.00"],
    ["0", "₹0.00"],
  ])("%s → %s", (input, expected) => {
    expect(formatINR(input)).toBe(expected);
  });

  it("shows a dash for a missing value, never ₹0", () => {
    expect(formatINR(null)).toBe(DASH);
    expect(formatINR(undefined)).toBe(DASH);
  });

  it("signs gains when asked, but never zero", () => {
    expect(formatINR("37200.00", { signed: true })).toBe("+₹37,200.00");
    expect(formatINR("-21060.00", { signed: true })).toBe("-₹21,060.00");
    expect(formatINR("0.00", { signed: true })).toBe("₹0.00");
  });

  it("formats prices to four places", () => {
    expect(formatINR("1670.672", { places: 4 })).toBe("₹1,670.6720");
    expect(formatINR("731.0000", { places: 4 })).toBe("₹731.0000");
  });

  it.each(["abc", "1e5", "1,000", "", " ", "1.2.3", "+5"])("rejects %j", (bad) => {
    expect(() => formatINR(bad)).toThrow();
  });
});

describe("formatQty", () => {
  it.each([
    ["240.0000", "240"],
    ["59.8562", "59.8562"],
    ["1500.5000", "1,500.5"],
    ["0.0000", "0"],
    ["100000", "1,00,000"],
    ["-10.2500", "-10.25"],
  ])("%s → %s", (input, expected) => {
    expect(formatQty(input)).toBe(expected);
  });

  it("shows a dash for a missing value", () => {
    expect(formatQty(null)).toBe(DASH);
  });
});

describe("formatPct", () => {
  it.each([
    ["34.25", {}, "34.25%"],
    ["34.25", { signed: true }, "+34.25%"],
    ["-1.86", { signed: true }, "-1.86%"],
    ["0.00", { signed: true }, "0.00%"],
    ["100", {}, "100.00%"],
  ])("%s %j → %s", (input, opts, expected) => {
    expect(formatPct(input, opts)).toBe(expected);
  });

  it("shows a dash for a missing value", () => {
    expect(formatPct(null)).toBe(DASH);
  });
});

describe("compareDecimal and signOf", () => {
  it("orders by value, not by text", () => {
    expect(compareDecimal("9.5", "10")).toBe(-1);
    expect(compareDecimal("10.00", "10")).toBe(0);
    expect(compareDecimal("-2", "-10")).toBe(1);
    expect(compareDecimal("0.0001", "0")).toBe(1);
    expect(["10", "9.5", "-1", "100"].sort(compareDecimal)).toEqual(["-1", "9.5", "10", "100"]);
  });

  it("reports the sign", () => {
    expect(signOf("-0.01")).toBe(-1);
    expect(signOf("0.00")).toBe(0);
    expect(signOf("-0.00")).toBe(0);
    expect(signOf("3")).toBe(1);
    expect(signOf(null)).toBe(0);
  });
});
```

`frontend/tests/lib/dates.test.ts`:

```ts
import { describe, expect, it } from "vitest";
import { ALL_START, formatDate, rangeStart, todayInIndia } from "../../src/lib/dates";

describe("rangeStart", () => {
  it.each([
    ["1M", "2026-10-07", "2026-09-07"],
    ["3M", "2026-01-15", "2025-10-15"],
    ["6M", "2026-10-07", "2026-04-07"],
    ["1Y", "2026-10-07", "2025-10-07"],
    ["3Y", "2026-10-07", "2023-10-07"],
    ["5Y", "2026-10-07", "2021-10-07"],
    ["1M", "2026-03-31", "2026-02-28"],
    ["1M", "2024-03-31", "2024-02-29"],
    ["1Y", "2024-02-29", "2023-02-28"],
  ] as const)("%s before %s is %s", (range, today, expected) => {
    expect(rangeStart(range, today)).toBe(expected);
  });

  it("ALL starts at a fixed early date", () => {
    expect(rangeStart("ALL", "2026-10-07")).toBe(ALL_START);
  });
});

describe("formatDate", () => {
  it("formats without a time zone shift", () => {
    expect(formatDate("2026-10-06")).toBe("06 Oct 2026");
    expect(formatDate("2025-01-01")).toBe("01 Jan 2025");
  });

  it("shows a dash for a missing date", () => {
    expect(formatDate(null)).toBe("—");
  });
});

describe("todayInIndia", () => {
  it("uses India's date, not UTC's", () => {
    expect(todayInIndia(new Date("2026-10-06T20:00:00Z"))).toBe("2026-10-07");
    expect(todayInIndia(new Date("2026-10-06T18:00:00Z"))).toBe("2026-10-06");
  });
});
```

Run: `npm test` → FAIL (modules missing).

- [ ] **Step 2: Implement `money.ts`**

```ts
/**
 * Money and quantities arrive from the API as decimal strings and stay that
 * way. Everything here works on the digits, via BigInt, never on a JS number:
 * a float cannot hold 0.1 exactly, and a portfolio total must not drift.
 */

export const DASH = "—";

const DECIMAL = /^(-)?(\d+)(?:\.(\d+))?$/;

interface Parsed {
  negative: boolean;
  units: bigint; // the digits without the point
  scale: number; // digits after the point
}

function parse(value: string): Parsed {
  const m = DECIMAL.exec(value);
  if (!m) throw new Error(`not a decimal string: ${JSON.stringify(value)}`);
  const [, minus, int, frac = ""] = m;
  return { negative: minus === "-", units: BigInt(int + frac), scale: frac.length };
}

/** The magnitude at `places` decimals, rounded half up. */
function rescale(p: Parsed, places: number): bigint {
  if (p.scale <= places) return p.units * 10n ** BigInt(places - p.scale);
  const divisor = 10n ** BigInt(p.scale - places);
  const quotient = p.units / divisor;
  return (p.units % divisor) * 2n >= divisor ? quotient + 1n : quotient;
}

/** 1234567 → 12,34,567: the last three digits, then pairs. */
function groupIndian(int: string): string {
  if (int.length <= 3) return int;
  const head = int.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",");
  return `${head},${int.slice(-3)}`;
}

function digits(units: bigint, places: number): string {
  const s = units.toString().padStart(places + 1, "0");
  const int = groupIndian(s.slice(0, s.length - places));
  return places > 0 ? `${int}.${s.slice(s.length - places)}` : int;
}

function signed(body: string, negative: boolean, units: bigint, showPlus: boolean): string {
  if (units === 0n) return body;
  if (negative) return `-${body}`;
  return showPlus ? `+${body}` : body;
}

export interface MoneyOptions {
  places?: number;
  signed?: boolean;
}

export function formatINR(
  value: string | null | undefined,
  { places = 2, signed: showPlus = false }: MoneyOptions = {},
): string {
  if (value == null) return DASH;
  const p = parse(value);
  const units = rescale(p, places);
  return signed(`₹${digits(units, places)}`, p.negative, units, showPlus);
}

export function formatQty(value: string | null | undefined): string {
  if (value == null) return DASH;
  const m = DECIMAL.exec(value);
  if (!m) throw new Error(`not a decimal string: ${JSON.stringify(value)}`);
  const [, minus, int, frac = ""] = m;
  const trimmed = frac.replace(/0+$/, "");
  const body = groupIndian(int.replace(/^0+(?=\d)/, "")) + (trimmed ? `.${trimmed}` : "");
  return minus && body !== "0" ? `-${body}` : body;
}

export function formatPct(
  value: string | null | undefined,
  { signed: showPlus = false }: { signed?: boolean } = {},
): string {
  if (value == null) return DASH;
  const p = parse(value);
  const units = rescale(p, 2);
  return signed(`${digits(units, 2)}%`, p.negative, units, showPlus);
}

function signedUnits(p: Parsed, scale: number): bigint {
  const magnitude = p.units * 10n ** BigInt(scale - p.scale);
  return p.negative ? -magnitude : magnitude;
}

export function compareDecimal(a: string, b: string): -1 | 0 | 1 {
  const pa = parse(a);
  const pb = parse(b);
  const scale = Math.max(pa.scale, pb.scale);
  const va = signedUnits(pa, scale);
  const vb = signedUnits(pb, scale);
  return va < vb ? -1 : va > vb ? 1 : 0;
}

export function signOf(value: string | null | undefined): -1 | 0 | 1 {
  if (value == null) return 0;
  const p = parse(value);
  if (p.units === 0n) return 0;
  return p.negative ? -1 : 1;
}
```

Note `formatINR(" ")` must throw: `parse` does not trim. `"+5"` must throw: the regex allows only `-`.

- [ ] **Step 3: Implement `dates.ts` and `labels.ts`**

`frontend/src/lib/dates.ts`:

```ts
/** Dates are ISO `YYYY-MM-DD` strings, handled as text so no time zone can shift them. */

export type Range = "1M" | "3M" | "6M" | "1Y" | "3Y" | "5Y" | "ALL";
export const RANGES: readonly Range[] = ["1M", "3M", "6M", "1Y", "3Y", "5Y", "ALL"];
export const ALL_START = "2000-01-01";

const MONTHS_BACK: Record<Exclude<Range, "ALL">, number> = {
  "1M": 1, "3M": 3, "6M": 6, "1Y": 12, "3Y": 36, "5Y": 60,
};
const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                     "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const ISO = /^(\d{4})-(\d{2})-(\d{2})$/;

const pad = (n: number) => String(n).padStart(2, "0");

function parts(iso: string): [number, number, number] {
  const m = ISO.exec(iso);
  if (!m) throw new Error(`not an ISO date: ${JSON.stringify(iso)}`);
  return [parseInt(m[1], 10), parseInt(m[2], 10), parseInt(m[3], 10)];
}

function daysInMonth(year: number, month: number): number {
  return new Date(Date.UTC(year, month, 0)).getUTCDate();
}

/** The same day `range` earlier, clamped to the month's last day (31 Mar − 1M = 28 Feb). */
export function rangeStart(range: Range, today: string): string {
  if (range === "ALL") return ALL_START;
  const [y, m, d] = parts(today);
  const total = y * 12 + (m - 1) - MONTHS_BACK[range];
  const year = Math.floor(total / 12);
  const month = (total % 12) + 1;
  return `${year}-${pad(month)}-${pad(Math.min(d, daysInMonth(year, month)))}`;
}

export function formatDate(iso: string | null | undefined): string {
  if (iso == null) return "—";
  const [y, m, d] = parts(iso);
  return `${pad(d)} ${MONTH_NAMES[m - 1]} ${y}`;
}

/** Today's date in India as YYYY-MM-DD ("en-CA" formats dates that way). */
export function todayInIndia(now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(now);
}
```

`frontend/src/lib/labels.ts`:

```ts
const ASSET_CLASSES: Record<string, string> = {
  EQUITY: "Equity", DEBT: "Debt", HYBRID: "Hybrid", GOLD: "Gold",
  REAL_ESTATE: "Real estate", CASH: "Cash", ALTERNATIVE: "Alternative",
};

const TXN_TYPES: Record<string, string> = {
  BUY: "Buy", SELL: "Sell", DIVIDEND: "Dividend", INTEREST: "Interest",
  CONTRIBUTION: "Contribution", WITHDRAWAL: "Withdrawal", FEE: "Fee", TAX: "Tax",
  SPLIT: "Split", BONUS: "Bonus", MERGER_IN: "Merger in", MERGER_OUT: "Merger out",
  TRANSFER_IN: "Transfer in", TRANSFER_OUT: "Transfer out", REVALUATION: "Revaluation",
};

export const assetClassLabel = (code: string): string => ASSET_CLASSES[code] ?? code;
export const txnTypeLabel = (code: string): string => TXN_TYPES[code] ?? code;
```

`String(n)` is allowed by the lint rule (only `Number(…)` is banned).

- [ ] **Step 4: Run and commit**

Run: `npm run lint && npm run typecheck && npm test` → all pass.

```bash
git add frontend/src/lib frontend/tests/lib
git commit -m "Format rupees, quantities, percentages and dates without floating point

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 12: The typed API client, query hooks and test fixtures

**Files:**
- Create: `frontend/src/api/client.ts`, `frontend/src/api/queries.ts`
- Create: `frontend/tests/msw/fixtures.ts`, `frontend/tests/msw/handlers.ts`, `frontend/tests/render.tsx`
- Modify: `frontend/tests/msw/server.ts` (install default handlers)
- Test: `frontend/tests/api/client.test.ts`, `frontend/tests/api/queries.test.tsx`

**Interfaces:**
- Consumes: `src/api/schema.d.ts` (Task 10).
- Produces (later tasks use these exact names):
  - Type aliases in `client.ts`: `Schemas = components["schemas"]`; `Summary`, `ClassWeight`, `Holding`, `Lot`, `ValuationPoint`, `Price`, `Transaction`, `TransactionCreate`, `Account`, `AccountCreate`, `Instrument`, `InstrumentCreate`, `FetchReport`, `AccountType`, `AssetClass`, `TxnType`, `ValuationMethod`.
  - `class ApiError extends Error { status: number; detail: string }`; `detailOf(body: unknown, status: number): string`.
  - `interface TransactionFilters { account_id?: string; instrument_id?: string; txn_type?: string; from?: string; to?: string }`.
  - `api` object: `summary(asOf?)`, `holdings(asOf?)`, `valuations(from, to?)`, `prices(instrumentId, from, to?)`, `lots(filter)`, `transactions(filters)`, `createTransaction(body)`, `reverseTransaction(id, reason)`, `accounts()`, `createAccount(body)`, `instruments()`, `instrument(id)`, `createInstrument(body)`, `fetchPrices()`.
  - Hooks in `queries.ts`: `useSummary()`, `useHoldings()`, `useValuations(from, to?)`, `usePrices(instrumentId, from)`, `useLots(filter)`, `useTransactions(filters)`, `useAccounts()`, `useInstruments()`, `useInstrument(id)`, `useCreateTransaction()`, `useReverseTransaction()`, `useCreateAccount()`, `useCreateInstrument()`, `useFetchPrices()`; `invalidateLedger(qc)`.
  - Test helpers: `tests/msw/fixtures.ts` (`summary`, `holdings`, `valuations`, `lots`, `transactions`, `accounts`, `instruments`, `prices`, `fetchReport`), `tests/msw/handlers.ts` (`API = "*/api"`, `defaultHandlers`), `tests/render.tsx` (`renderWithClient(ui)`, `renderRoute(path)` — the latter added in Task 13).

- [ ] **Step 1: `client.ts`**

```ts
import type { components } from "./schema";

export type Schemas = components["schemas"];
export type Summary = Schemas["PortfolioSummaryOut"];
export type ClassWeight = Schemas["ClassWeightOut"];
export type Holding = Schemas["HoldingOut"];
export type Lot = Schemas["LotOut"];
export type ValuationPoint = Schemas["ValuationPointOut"];
export type Price = Schemas["PriceOut"];
export type Transaction = Schemas["TransactionOut"];
export type TransactionCreate = Schemas["TransactionCreate"];
export type Account = Schemas["AccountOut"];
export type AccountCreate = Schemas["AccountCreate"];
export type Instrument = Schemas["InstrumentOut"];
export type InstrumentCreate = Schemas["InstrumentCreate"];
export type FetchReport = Schemas["FetchReportOut"];
export type AccountType = Schemas["AccountType"];
export type AssetClass = Schemas["AssetClass"];
export type TxnType = Schemas["TxnType"];
export type ValuationMethod = Schemas["ValuationMethod"];

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

interface ValidationItem {
  loc?: unknown;
  msg?: unknown;
}

/** FastAPI's `detail`: a string, or a 422's list of {loc, msg}, as readable lines. */
export function detailOf(body: unknown, status: number): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail
        .map((item: ValidationItem) => {
          const loc = Array.isArray(item.loc)
            ? item.loc.filter((part) => part !== "body").join(".")
            : "";
          const msg = String(item.msg ?? "invalid");
          return loc ? `${loc}: ${msg}` : msg;
        })
        .join("\n");
    }
  }
  return `HTTP ${status}`;
}

type Query = Record<string, string | null | undefined>;

function url(path: string, query?: Query): string {
  const u = new URL(`/api${path}`, window.location.origin);
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value != null && value !== "") u.searchParams.set(key, value);
  }
  return u.toString();
}

async function request<T>(
  method: "GET" | "POST",
  path: string,
  { query, body }: { query?: Query; body?: unknown } = {},
): Promise<T> {
  const response = await fetch(url(path, query), {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await response.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = text;
    }
  }
  if (!response.ok) throw new ApiError(response.status, detailOf(parsed, response.status));
  return parsed as T;
}

export interface TransactionFilters {
  account_id?: string;
  instrument_id?: string;
  txn_type?: string;
  from?: string;
  to?: string;
}

export interface LotFilter {
  instrument_id?: string;
  account_id?: string;
}

const id = encodeURIComponent;

export const api = {
  summary: (asOf?: string) =>
    request<Summary>("GET", "/portfolio/summary", { query: { as_of: asOf } }),
  holdings: (asOf?: string) => request<Holding[]>("GET", "/holdings", { query: { as_of: asOf } }),
  valuations: (from: string, to?: string) =>
    request<ValuationPoint[]>("GET", "/valuations", { query: { from, to } }),
  prices: (instrumentId: string, from: string, to?: string) =>
    request<Price[]>("GET", `/prices/${id(instrumentId)}`, { query: { from, to } }),
  lots: (filter: LotFilter) => request<Lot[]>("GET", "/lots", { query: { ...filter } }),
  transactions: (filters: TransactionFilters) =>
    request<Transaction[]>("GET", "/transactions", { query: { ...filters } }),
  createTransaction: (body: TransactionCreate) =>
    request<Transaction>("POST", "/transactions", { body }),
  reverseTransaction: (txnId: string, reason: string) =>
    request<Transaction>("POST", `/transactions/${id(txnId)}/reverse`, { body: { reason } }),
  accounts: () => request<Account[]>("GET", "/accounts"),
  createAccount: (body: AccountCreate) => request<Account>("POST", "/accounts", { body }),
  instruments: () => request<Instrument[]>("GET", "/instruments"),
  instrument: (instrumentId: string) =>
    request<Instrument>("GET", `/instruments/${id(instrumentId)}`),
  createInstrument: (body: InstrumentCreate) =>
    request<Instrument>("POST", "/instruments", { body }),
  fetchPrices: () => request<FetchReport>("POST", "/prices/fetch"),
};
```

If `typecheck` reports that a schema name above does not exist in `schema.d.ts`, open `schema.d.ts`, find the real name, and report the mismatch — do not invent a hand-written type.

- [ ] **Step 2: `queries.ts`**

```ts
import {
  type QueryClient,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  api,
  type AccountCreate,
  type InstrumentCreate,
  type LotFilter,
  type TransactionCreate,
  type TransactionFilters,
} from "./client";

export const keys = {
  summary: ["summary"] as const,
  holdings: ["holdings"] as const,
  valuations: (from: string, to?: string) => ["valuations", from, to ?? null] as const,
  prices: (instrumentId: string, from: string) => ["prices", instrumentId, from] as const,
  lots: (filter: LotFilter) => ["lots", filter] as const,
  transactions: (filters: TransactionFilters) => ["transactions", filters] as const,
  accounts: ["accounts"] as const,
  instruments: ["instruments"] as const,
  instrument: (instrumentId: string) => ["instruments", instrumentId] as const,
};

/** Everything derived from the ledger or the price store. */
const LEDGER_DERIVED = ["summary", "holdings", "valuations", "lots", "transactions", "prices"];

export function invalidateLedger(qc: QueryClient): Promise<void[]> {
  return Promise.all(LEDGER_DERIVED.map((key) => qc.invalidateQueries({ queryKey: [key] })));
}

export const useSummary = () => useQuery({ queryKey: keys.summary, queryFn: () => api.summary() });
export const useHoldings = () => useQuery({ queryKey: keys.holdings, queryFn: () => api.holdings() });
export const useValuations = (from: string, to?: string) =>
  useQuery({ queryKey: keys.valuations(from, to), queryFn: () => api.valuations(from, to) });
export const usePrices = (instrumentId: string, from: string) =>
  useQuery({ queryKey: keys.prices(instrumentId, from), queryFn: () => api.prices(instrumentId, from) });
export const useLots = (filter: LotFilter, enabled = true) =>
  useQuery({ queryKey: keys.lots(filter), queryFn: () => api.lots(filter), enabled });
export const useTransactions = (filters: TransactionFilters) =>
  useQuery({ queryKey: keys.transactions(filters), queryFn: () => api.transactions(filters) });
export const useAccounts = () => useQuery({ queryKey: keys.accounts, queryFn: api.accounts });
export const useInstruments = () => useQuery({ queryKey: keys.instruments, queryFn: api.instruments });
export const useInstrument = (instrumentId: string) =>
  useQuery({ queryKey: keys.instrument(instrumentId), queryFn: () => api.instrument(instrumentId) });

export function useCreateTransaction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: TransactionCreate) => api.createTransaction(body),
    onSuccess: () => invalidateLedger(qc),
  });
}

export function useReverseTransaction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) =>
      api.reverseTransaction(id, reason),
    onSuccess: () => invalidateLedger(qc),
  });
}

export function useFetchPrices() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: () => api.fetchPrices(), onSuccess: () => invalidateLedger(qc) });
}

export function useCreateAccount() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: AccountCreate) => api.createAccount(body),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.accounts }),
  });
}

export function useCreateInstrument() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: InstrumentCreate) => api.createInstrument(body),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.instruments }),
  });
}
```

- [ ] **Step 3: Fixtures, default handlers, render helper**

`frontend/tests/msw/fixtures.ts` — typed demo data every screen test can reuse:

```ts
import type {
  Account, FetchReport, Holding, Instrument, Lot, Price, Summary, Transaction, ValuationPoint,
} from "../../src/api/client";

export const summary: Summary = {
  as_of: "2026-10-07",
  market_value: "617791.59",
  cost_basis: "460172.58",
  unrealized_gain: "157619.01",
  unrealized_gain_pct: "34.25",
  latest_price_date: "2026-10-06",
  positions: 3,
  unpriced: 0,
  stale: 0,
  adjusted: 0,
  by_asset_class: [
    { asset_class: "EQUITY", market_value: "483090.00", weight_pct: "78.20" },
    { asset_class: "HYBRID", market_value: "134701.59", weight_pct: "21.80" },
  ],
};

const base = { account_id: "ZERODHA", account_name: "Zerodha", stale: false, price_adjusted: false,
               price_date: "2026-10-06" };

export const holdings: Holding[] = [
  { ...base, instrument_id: "INFY", instrument_name: "Infosys", asset_class: "EQUITY",
    quantity: "300.0000", cost_basis: "162172.50", price: "1020.5000", market_value: "306150.00",
    unrealized_gain: "143977.50", unrealized_gain_pct: "88.78", weight_pct: "49.56" },
  { ...base, instrument_id: "HDFCBANK", instrument_name: "HDFC Bank", asset_class: "EQUITY",
    quantity: "240.0000", cost_basis: "198000.00", price: "737.2500", market_value: "176940.00",
    unrealized_gain: "-21060.00", unrealized_gain_pct: "-10.64", weight_pct: "28.64" },
  { ...base, account_id: "KUVERA", account_name: "Kuvera", instrument_id: "HDFCFLEXI",
    instrument_name: "HDFC Flexi Cap Fund - Direct Growth", asset_class: "HYBRID",
    quantity: "59.8562", cost_basis: "100000.08", price: "2250.4200", market_value: "134701.59",
    unrealized_gain: "34701.51", unrealized_gain_pct: "34.70", weight_pct: "21.80" },
];

export const valuations: ValuationPoint[] = [
  { valuation_date: "2026-10-05", market_value: "612000.00", cost_basis: "460172.58",
    unrealized_gain: "151827.42", positions: 3, unpriced: 0, stale: 0, adjusted: 0 },
  { valuation_date: "2026-10-06", market_value: "617791.59", cost_basis: "460172.58",
    unrealized_gain: "157619.01", positions: 3, unpriced: 0, stale: 0, adjusted: 0 },
];

export const lots: Lot[] = [
  { lot_id: "lot-buy", account_id: "ZERODHA", instrument_id: "HDFCBANK", acquired_on: "2023-08-08",
    remaining_quantity: "120.0000", remaining_cost: "198000.00", cost_per_unit: "1650.0000",
    is_bonus: false },
  { lot_id: "lot-bonus", account_id: "ZERODHA", instrument_id: "HDFCBANK", acquired_on: "2025-08-26",
    remaining_quantity: "120.0000", remaining_cost: "0.00", cost_per_unit: "0.0000", is_bonus: true },
];

const txn = {
  account_id: "ZERODHA", fees: "0.00", taxes: "0.00", notes: null, reverses_txn_id: null,
  ratio_from: null, ratio_to: null, reversed_by: null,
};

export const transactions: Transaction[] = [
  { ...txn, id: "t-bonus", instrument_id: "HDFCBANK", txn_type: "BONUS", trade_date: "2025-08-26",
    quantity: "0.0000", price: "0.0000", gross_amount: "0.00", net_amount: "0.00",
    ratio_from: 1, ratio_to: 1 },
  { ...txn, id: "t-sell", instrument_id: "HDFCBANK", txn_type: "SELL", trade_date: "2025-08-01",
    quantity: "300.0000", price: "2012.2000", gross_amount: "603660.00", fees: "30.00",
    net_amount: "603630.00" },
  { ...txn, id: "t-buy", instrument_id: "HDFCBANK", txn_type: "BUY", trade_date: "2023-08-08",
    quantity: "180.0000", price: "1649.9000", gross_amount: "296982.00", fees: "18.00",
    net_amount: "297000.00" },
];

export const accounts: Account[] = [
  { id: "ZERODHA", name: "Zerodha", institution: "Zerodha", account_type: "DEMAT",
    currency: "INR", is_active: true },
  { id: "KUVERA", name: "Kuvera", institution: "Kuvera", account_type: "DEMAT",
    currency: "INR", is_active: true },
];

export const instruments: Instrument[] = [
  { id: "HDFCBANK", isin: "INE040A01034", symbol: "HDFCBANK", exchange: "NSE",
    amfi_scheme_code: null, name: "HDFC Bank", asset_class: "EQUITY",
    valuation_method: "MARKET_PRICE" },
  { id: "INFY", isin: "INE009A01021", symbol: "INFY", exchange: "NSE", amfi_scheme_code: null,
    name: "Infosys", asset_class: "EQUITY", valuation_method: "MARKET_PRICE" },
  { id: "HDFCFLEXI", isin: null, symbol: null, exchange: null, amfi_scheme_code: "118955",
    name: "HDFC Flexi Cap Fund - Direct Growth", asset_class: "HYBRID",
    valuation_method: "MARKET_PRICE" },
];

export const prices: Price[] = [
  { price_date: "2026-10-05", close: "730.1000", source: "nse-udiff" },
  { price_date: "2026-10-06", close: "737.2500", source: "nse-udiff" },
];

export const fetchReport: FetchReport = {
  prices_written: 12, days_ok: 5, days_no_trading: 2, days_failed: 0, days_pending: 0,
  days_skipped: 0, failures: [], unroutable: [], unmatched: [],
  earliest_price_date: "2026-10-01",
};
```

If a fixture fails to typecheck because a field is missing or misnamed, fix the fixture to match `schema.d.ts` — the schema is authoritative.

`frontend/tests/msw/handlers.ts`:

```ts
import { http, HttpResponse } from "msw";
import * as f from "./fixtures";

export const API = "*/api";

/** A happy-path answer for every endpoint; tests override per case with server.use(). */
export const defaultHandlers = [
  http.get(`${API}/portfolio/summary`, () => HttpResponse.json(f.summary)),
  http.get(`${API}/holdings`, () => HttpResponse.json(f.holdings)),
  http.get(`${API}/valuations`, () => HttpResponse.json(f.valuations)),
  http.get(`${API}/prices/:id`, () => HttpResponse.json(f.prices)),
  http.post(`${API}/prices/fetch`, () => HttpResponse.json(f.fetchReport)),
  http.get(`${API}/lots`, () => HttpResponse.json(f.lots)),
  http.get(`${API}/transactions`, () => HttpResponse.json(f.transactions)),
  http.post(`${API}/transactions`, () => HttpResponse.json(f.transactions[2], { status: 201 })),
  http.post(`${API}/transactions/:id/reverse`, () =>
    HttpResponse.json({ ...f.transactions[2], id: "t-mirror", reverses_txn_id: "t-buy" },
                      { status: 201 })),
  http.get(`${API}/accounts`, () => HttpResponse.json(f.accounts)),
  http.post(`${API}/accounts`, () => HttpResponse.json(f.accounts[0], { status: 201 })),
  http.get(`${API}/instruments`, () => HttpResponse.json(f.instruments)),
  http.get(`${API}/instruments/:id`, ({ params }) => {
    const found = f.instruments.find((i) => i.id === params.id);
    return found ? HttpResponse.json(found) : HttpResponse.json({ detail: "instrument not found" }, { status: 404 });
  }),
  http.post(`${API}/instruments`, () => HttpResponse.json(f.instruments[0], { status: 201 })),
];
```

Note: MSW matches `/prices/fetch` (POST) separately from `/prices/:id` (GET) because the methods differ.

`frontend/tests/msw/server.ts` becomes:

```ts
import { setupServer } from "msw/node";
import { defaultHandlers } from "./handlers";

export const server = setupServer(...defaultHandlers);
```

`frontend/tests/render.tsx`:

```tsx
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";

export function testQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  });
}

export function renderWithClient(ui: ReactElement, qc: QueryClient = testQueryClient()) {
  return { qc, ...render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>) };
}
```

- [ ] **Step 4: Tests**

`frontend/tests/api/client.test.ts`:

```ts
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { api, ApiError, detailOf } from "../../src/api/client";
import * as f from "../msw/fixtures";
import { API } from "../msw/handlers";
import { server } from "../msw/server";

describe("api", () => {
  it("returns typed JSON with money still as strings", async () => {
    const summary = await api.summary();
    expect(summary.market_value).toBe("617791.59");
    expect(typeof summary.market_value).toBe("string");
  });

  it("sends query parameters and drops empty ones", async () => {
    let seen = "";
    server.use(http.get(`${API}/transactions`, ({ request }) => {
      seen = new URL(request.url).search;
      return HttpResponse.json([]);
    }));

    await api.transactions({ account_id: "ZERODHA", txn_type: "", from: "2026-01-01" });

    expect(seen).toBe("?account_id=ZERODHA&from=2026-01-01");
  });

  it("posts JSON bodies", async () => {
    let body: unknown;
    server.use(http.post(`${API}/transactions/:id/reverse`, async ({ request, params }) => {
      body = { id: params.id, ...(await request.json() as object) };
      return HttpResponse.json(f.transactions[0], { status: 201 });
    }));

    await api.reverseTransaction("t-buy", "typo");

    expect(body).toEqual({ id: "t-buy", reason: "typo" });
  });

  it("raises ApiError with FastAPI's string detail", async () => {
    server.use(http.get(`${API}/instruments/:id`, () =>
      HttpResponse.json({ detail: "instrument not found" }, { status: 404 })));

    await expect(api.instrument("NOPE")).rejects.toMatchObject({
      name: "ApiError", status: 404, detail: "instrument not found",
    });
  });

  it("flattens a 422 validation list into readable lines", async () => {
    server.use(http.post(`${API}/transactions`, () => HttpResponse.json({
      detail: [
        { loc: ["body", "quantity"], msg: "Field required", type: "missing" },
        { loc: ["body", "price"], msg: "money must be sent as a quoted JSON string", type: "value_error" },
      ],
    }, { status: 422 })));

    const error = await api.createTransaction({} as never).catch((e: unknown) => e);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).detail).toBe(
      "quantity: Field required\nprice: money must be sent as a quoted JSON string");
  });

  it("survives a non-JSON error body", async () => {
    server.use(http.get(`${API}/holdings`, () =>
      new HttpResponse("Internal Server Error", { status: 500 })));

    await expect(api.holdings()).rejects.toMatchObject({ status: 500, detail: "HTTP 500" });
  });
});

describe("detailOf", () => {
  it("falls back to the status", () => {
    expect(detailOf(null, 502)).toBe("HTTP 502");
    expect(detailOf({ other: 1 }, 400)).toBe("HTTP 400");
  });
});
```

`frontend/tests/api/queries.test.tsx`:

```tsx
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import { useCreateTransaction, useSummary } from "../../src/api/queries";
import { testQueryClient } from "../render";

function wrapperFor(qc = testQueryClient()) {
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
  return { qc, wrapper };
}

describe("queries", () => {
  it("loads the summary", async () => {
    const { wrapper } = wrapperFor();
    const { result } = renderHook(() => useSummary(), { wrapper });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data?.unrealized_gain_pct).toBe("34.25");
  });

  it("invalidates everything derived from the ledger after a booking", async () => {
    const { qc, wrapper } = wrapperFor();
    const spy = vi.spyOn(qc, "invalidateQueries");
    const { result } = renderHook(() => useCreateTransaction(), { wrapper });

    await result.current.mutateAsync({
      account_id: "ZERODHA", instrument_id: "INFY", txn_type: "BUY",
      trade_date: "2026-10-01", quantity: "1", price: "1000",
    });

    const invalidated = spy.mock.calls.map(([arg]) => arg?.queryKey?.[0]);
    expect(invalidated).toEqual(expect.arrayContaining(
      ["summary", "holdings", "valuations", "lots", "transactions", "prices"]));
  });
});
```

If `TransactionCreate` requires fields the object above omits (e.g. `fees`), typecheck will say so; add them as `"0"` strings.

- [ ] **Step 5: Run and commit**

Run: `npm run lint && npm run typecheck && npm test` → all pass.

```bash
git add frontend/src/api frontend/tests
git commit -m "Add the typed API client, query hooks and shared test fixtures

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 13: App shell, routing and shared components

**Files:**
- Create: `frontend/src/router.tsx`, `frontend/src/components/AppShell.tsx`, `frontend/src/components/Card.tsx`, `frontend/src/components/Badge.tsx`, `frontend/src/components/Dialog.tsx`, `frontend/src/components/Field.tsx`, `frontend/src/components/States.tsx`, `frontend/src/components/PageHeader.tsx`
- Create: `frontend/src/pages/Dashboard.tsx`, `Holdings.tsx`, `Instrument.tsx`, `Transactions.tsx`, `Setup.tsx`, `NotFound.tsx` (placeholders, replaced by later tasks)
- Modify: `frontend/src/App.tsx`, `frontend/tests/render.tsx` (add `renderRoute`), `frontend/tests/app.test.tsx`
- Test: `frontend/tests/components/shell.test.tsx`, `frontend/tests/components/components.test.tsx`

**Interfaces:**
- Consumes: `testQueryClient`, `renderWithClient` (Task 12).
- Produces:
  - `routes: RouteObject[]` from `src/router.tsx` (paths `/`, `/holdings`, `/instruments/:id`, `/transactions`, `/setup`, `*`).
  - Components with these exact props:
    - `Card({ title?: string; children; className? })`
    - `Stat({ label: string; value: string; tone?: "gain" | "loss" | "neutral"; testId?: string; sub?: ReactNode })` (exported from `Card.tsx`)
    - `Badge({ tone: "warning" | "info" | "muted" | "danger"; children; title?: string })`
    - `Dialog({ title: string; open: boolean; onClose: () => void; children })` — renders `role="dialog"`, `aria-modal`, labelled by its title; Escape and backdrop click call `onClose`.
    - `TextField({ label: string; error?: string; ...InputHTMLAttributes })`, `SelectField({ label: string; error?: string; options: { value: string; label: string }[]; ...SelectHTMLAttributes })` — label associated by `useId`.
    - `Skeleton({ className? })`, `EmptyState({ title: string; children? })`, `ErrorState({ error: unknown; onRetry?: () => void })` — shows `ApiError.detail` or `error.message`.
    - `PageHeader({ title: string; actions?: ReactNode })` — renders an `h1`.
  - `renderRoute(path: string)` in `tests/render.tsx` → renders the full app at `path` with a memory router.
  - Navigation labels (used by e2e): "Dashboard", "Holdings", "Transactions", "Setup"; the desktop nav is `<nav aria-label="Primary">`, the phone nav `<nav aria-label="Primary (mobile)">`.

- [ ] **Step 1: Failing tests**

`frontend/tests/components/shell.test.tsx`:

```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { renderRoute } from "../render";

describe("the app shell", () => {
  it("has a desktop and a phone navigation with the same four links", () => {
    renderRoute("/");

    for (const name of ["Primary", "Primary (mobile)"]) {
      const nav = screen.getByRole("navigation", { name });
      expect(within(nav).getAllByRole("link").map((a) => a.textContent)).toEqual(
        ["Dashboard", "Holdings", "Transactions", "Setup"]);
    }
  });

  it("navigates between screens", async () => {
    renderRoute("/");
    const nav = screen.getByRole("navigation", { name: "Primary" });

    await userEvent.click(within(nav).getByRole("link", { name: "Holdings" }));

    expect(await screen.findByRole("heading", { level: 1, name: "Holdings" })).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "Holdings" })).toHaveAttribute("aria-current", "page");
  });

  it("shows a not-found page for an unknown path", async () => {
    renderRoute("/nowhere");

    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  });
});
```

`frontend/tests/components/components.test.tsx`:

```tsx
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../../src/api/client";
import { Dialog } from "../../src/components/Dialog";
import { SelectField, TextField } from "../../src/components/Field";
import { ErrorState } from "../../src/components/States";

describe("Dialog", () => {
  it("is a labelled modal that closes on Escape", async () => {
    const onClose = vi.fn();
    render(<Dialog title="New transaction" open onClose={onClose}><p>body</p></Dialog>);

    expect(screen.getByRole("dialog", { name: "New transaction" })).toHaveAttribute("aria-modal", "true");
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("renders nothing when closed", () => {
    render(<Dialog title="X" open={false} onClose={() => {}}><p>body</p></Dialog>);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

describe("fields", () => {
  it("associate their label and show an error", () => {
    render(<>
      <TextField label="Quantity" error="must be positive" defaultValue="" />
      <SelectField label="Type" options={[{ value: "BUY", label: "Buy" }]} />
    </>);

    expect(screen.getByLabelText("Quantity")).toHaveAccessibleDescription("must be positive");
    expect(screen.getByLabelText("Type")).toHaveValue("BUY");
  });
});

describe("ErrorState", () => {
  it("shows the API's message and retries", async () => {
    const onRetry = vi.fn();
    render(<ErrorState error={new ApiError(500, "database unavailable")} onRetry={onRetry} />);

    expect(screen.getByRole("alert")).toHaveTextContent("database unavailable");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(onRetry).toHaveBeenCalledOnce();
  });
});
```

Update `frontend/tests/app.test.tsx` to:

```tsx
import { screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { renderRoute } from "./render";

it("opens on the dashboard", async () => {
  renderRoute("/");
  expect(await screen.findByRole("heading", { level: 1, name: "Dashboard" })).toBeInTheDocument();
});
```

Run → FAIL.

- [ ] **Step 2: Components**

`frontend/src/components/Card.tsx`:

```tsx
import type { ReactNode } from "react";

export function Card({ title, children, className = "" }:
  { title?: string; children: ReactNode; className?: string }) {
  return (
    <section className={`rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900 ${className}`}>
      {title && <h2 className="mb-3 text-sm font-medium text-slate-500 dark:text-slate-400">{title}</h2>}
      {children}
    </section>
  );
}

const TONES = {
  gain: "text-emerald-700 dark:text-emerald-400",
  loss: "text-rose-700 dark:text-rose-400",
  neutral: "",
};

export function Stat({ label, value, tone = "neutral", testId, sub }: {
  label: string; value: string; tone?: "gain" | "loss" | "neutral"; testId?: string; sub?: ReactNode;
}) {
  return (
    <Card>
      <p className="text-sm text-slate-500 dark:text-slate-400">{label}</p>
      <p data-testid={testId} className={`mt-1 text-2xl font-semibold tabular-nums ${TONES[tone]}`}>{value}</p>
      {sub && <div className="mt-1 text-sm tabular-nums">{sub}</div>}
    </Card>
  );
}
```

`frontend/src/components/Badge.tsx`:

```tsx
import type { ReactNode } from "react";

const TONES = {
  warning: "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300",
  info: "bg-sky-100 text-sky-800 dark:bg-sky-900/40 dark:text-sky-300",
  muted: "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300",
  danger: "bg-rose-100 text-rose-800 dark:bg-rose-900/40 dark:text-rose-300",
};

export function Badge({ tone, children, title }:
  { tone: keyof typeof TONES; children: ReactNode; title?: string }) {
  return (
    <span title={title} className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ${TONES[tone]}`}>
      {children}
    </span>
  );
}
```

`frontend/src/components/Dialog.tsx`:

```tsx
import { type ReactNode, useEffect, useId } from "react";

/** A modal without <dialog>: jsdom does not implement showModal(). */
export function Dialog({ title, open, onClose, children }:
  { title: string; open: boolean; onClose: () => void; children: ReactNode }) {
  const titleId = useId();

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center bg-black/40 md:items-center"
      onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}
    >
      <div role="dialog" aria-modal="true" aria-labelledby={titleId}
        className="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-t-xl bg-white p-5 shadow-xl md:rounded-xl dark:bg-slate-900">
        <div className="mb-4 flex items-center justify-between">
          <h2 id={titleId} className="text-lg font-semibold">{title}</h2>
          <button type="button" aria-label="Close" onClick={onClose}
            className="rounded p-1 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800">✕</button>
        </div>
        {children}
      </div>
    </div>
  );
}
```

`frontend/src/components/Field.tsx`:

```tsx
import { type InputHTMLAttributes, type SelectHTMLAttributes, useId } from "react";

const CONTROL = "mt-1 block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm " +
  "focus:border-sky-500 focus:outline-none focus:ring-1 focus:ring-sky-500 " +
  "dark:border-slate-700 dark:bg-slate-950";

function FieldError({ id, error }: { id: string; error?: string }) {
  return error ? <p id={id} className="mt-1 text-sm text-rose-700 dark:text-rose-400">{error}</p> : null;
}

export function TextField({ label, error, ...input }:
  { label: string; error?: string } & InputHTMLAttributes<HTMLInputElement>) {
  const id = useId();
  return (
    <div className="block">
      <label htmlFor={id} className="text-sm font-medium">{label}</label>
      <input id={id} aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${id}-error` : undefined} className={CONTROL} {...input} />
      <FieldError id={`${id}-error`} error={error} />
    </div>
  );
}

export function SelectField({ label, error, options, ...select }: {
  label: string; error?: string; options: { value: string; label: string }[];
} & SelectHTMLAttributes<HTMLSelectElement>) {
  const id = useId();
  return (
    <div className="block">
      <label htmlFor={id} className="text-sm font-medium">{label}</label>
      <select id={id} aria-invalid={error ? true : undefined}
        aria-describedby={error ? `${id}-error` : undefined} className={CONTROL} {...select}>
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
      <FieldError id={`${id}-error`} error={error} />
    </div>
  );
}
```

`frontend/src/components/States.tsx`:

```tsx
import type { ReactNode } from "react";
import { ApiError } from "../api/client";

export function Skeleton({ className = "h-24" }: { className?: string }) {
  return <div aria-hidden="true" className={`animate-pulse rounded-xl bg-slate-200 dark:bg-slate-800 ${className}`} />;
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-xl border border-dashed border-slate-300 p-8 text-center dark:border-slate-700">
      <p className="font-medium">{title}</p>
      {children && <div className="mt-2 text-sm text-slate-500">{children}</div>}
    </div>
  );
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.detail;
  if (error instanceof Error) return error.message;
  return "Something went wrong";
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  return (
    <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-rose-800 dark:border-rose-900 dark:bg-rose-950 dark:text-rose-200">
      <p className="whitespace-pre-line">{errorMessage(error)}</p>
      {onRetry && (
        <button type="button" onClick={onRetry} className="mt-2 text-sm font-medium underline">Retry</button>
      )}
    </div>
  );
}
```

`frontend/src/components/PageHeader.tsx`:

```tsx
import type { ReactNode } from "react";

export function PageHeader({ title, actions }: { title: string; actions?: ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
      <h1 className="text-2xl font-semibold">{title}</h1>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}
```

`frontend/src/components/AppShell.tsx`:

```tsx
import { NavLink, Outlet } from "react-router";

const LINKS = [
  { to: "/", label: "Dashboard", end: true },
  { to: "/holdings", label: "Holdings", end: false },
  { to: "/transactions", label: "Transactions", end: false },
  { to: "/setup", label: "Setup", end: false },
];

const linkClass = ({ isActive }: { isActive: boolean }) =>
  `rounded-lg px-3 py-2 text-sm font-medium ${isActive
    ? "bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900"
    : "text-slate-600 hover:bg-slate-200 dark:text-slate-300 dark:hover:bg-slate-800"}`;

export function AppShell() {
  return (
    <div className="min-h-screen md:flex">
      <aside className="hidden w-56 shrink-0 border-r border-slate-200 p-4 md:block dark:border-slate-800">
        <p className="mb-6 px-3 text-lg font-semibold">Ledger</p>
        <nav aria-label="Primary" className="flex flex-col gap-1">
          {LINKS.map((l) => <NavLink key={l.to} to={l.to} end={l.end} className={linkClass}>{l.label}</NavLink>)}
        </nav>
      </aside>
      <main className="mx-auto w-full max-w-6xl flex-1 p-4 pb-24 md:p-8">
        <Outlet />
      </main>
      <nav aria-label="Primary (mobile)"
        className="fixed inset-x-0 bottom-0 z-40 grid grid-cols-4 border-t border-slate-200 bg-white md:hidden dark:border-slate-800 dark:bg-slate-900">
        {LINKS.map((l) => (
          <NavLink key={l.to} to={l.to} end={l.end}
            className={({ isActive }) => `py-3 text-center text-xs font-medium ${isActive ? "text-sky-700 dark:text-sky-400" : "text-slate-500"}`}>
            {l.label}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}
```

- [ ] **Step 3: Placeholder pages and router**

Each placeholder page renders only its header, e.g. `frontend/src/pages/Holdings.tsx`:

```tsx
import { PageHeader } from "../components/PageHeader";

export default function Holdings() {
  return <PageHeader title="Holdings" />;
}
```

Same pattern for `Dashboard` ("Dashboard"), `Instrument` ("Instrument"), `Transactions` ("Transactions"), `Setup` ("Accounts & instruments"). `NotFound.tsx`:

```tsx
import { Link } from "react-router";
import { PageHeader } from "../components/PageHeader";

export default function NotFound() {
  return (
    <>
      <PageHeader title="Page not found" />
      <Link to="/" className="text-sky-700 underline">Back to the dashboard</Link>
    </>
  );
}
```

`frontend/src/router.tsx`:

```tsx
import type { RouteObject } from "react-router";
import { AppShell } from "./components/AppShell";
import Dashboard from "./pages/Dashboard";
import Holdings from "./pages/Holdings";
import Instrument from "./pages/Instrument";
import NotFound from "./pages/NotFound";
import Setup from "./pages/Setup";
import Transactions from "./pages/Transactions";

export const routes: RouteObject[] = [
  {
    path: "/",
    element: <AppShell />,
    children: [
      { index: true, element: <Dashboard /> },
      { path: "holdings", element: <Holdings /> },
      { path: "instruments/:id", element: <Instrument /> },
      { path: "transactions", element: <Transactions /> },
      { path: "setup", element: <Setup /> },
      { path: "*", element: <NotFound /> },
    ],
  },
];
```

`frontend/src/App.tsx`:

```tsx
import { createBrowserRouter, RouterProvider } from "react-router";
import { routes } from "./router";

const router = createBrowserRouter(routes);

export default function App() {
  return <RouterProvider router={router} />;
}
```

Add to `frontend/tests/render.tsx`:

```tsx
import { createMemoryRouter, RouterProvider } from "react-router";
import { routes } from "../src/router";

export function renderRoute(path: string, qc: QueryClient = testQueryClient()) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  return { qc, router, ...render(<QueryClientProvider client={qc}><RouterProvider router={router} /></QueryClientProvider>) };
}
```

(merge the imports with the existing ones at the top of the file).

- [ ] **Step 4: Run, check in a browser, commit**

Run: `npm run lint && npm run typecheck && npm test` → all pass. Start `make dev`, open `http://127.0.0.1:5173` with a narrow and a wide window (or `curl` the page if no browser is available) and confirm the sidebar shows at ≥768 px and the bottom bar below that. Stop the servers.

```bash
git add frontend
git commit -m "Add the app shell, routes and shared components

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

**── Milestone M3 gate: Opus review + mutation eval of Tasks 10–13 ──**

---
# Milestone M4 — Dashboard and Holdings

### Task 14: Chart transforms and the Dashboard

**Files:**
- Create: `frontend/src/lib/chart.ts`
- Create: `frontend/src/pages/dashboard/freshness.ts`, `frontend/src/pages/dashboard/ValueChart.tsx`, `frontend/src/pages/dashboard/AllocationDonut.tsx`, `frontend/src/pages/dashboard/RefreshPrices.tsx`
- Replace: `frontend/src/pages/Dashboard.tsx`
- Test: `frontend/tests/lib/chart.test.ts`, `frontend/tests/pages/freshness.test.ts`, `frontend/tests/pages/dashboard.test.tsx`

**Interfaces:**
- Consumes: `useSummary`, `useValuations`, `useFetchPrices` (Task 12); `formatINR`, `formatPct`, `signOf` (Task 11); `rangeStart`, `RANGES`, `Range`, `formatDate` (Task 11); `assetClassLabel` (Task 11); `Card`, `Stat`, `Badge`, `PageHeader`, `Skeleton`, `EmptyState`, `ErrorState`, `errorMessage` (Task 13).
- Produces:
  - `chart.ts` (the ONLY module allowed to call `Number(…)` on money): `ValueDatum { date: string; value: number; cost: number; valueText: string; costText: string }`, `toValueSeries(points)`, `PriceDatum { date: string; close: number; closeText: string }`, `toPriceSeries(prices)`, `TradeMarker { date: string; price: number; kind: "BUY" | "SELL"; quantity: string }`, `tradeMarkers(txns, from: string)`, `Slice { key: string; name: string; value: number }`, `toSlices(classes)`, `compactINR(n: number): string`, `SLICE_COLORS: readonly string[]`.
  - `src/components/RangeButtons.tsx`: `RangeButtons({ value, onChange })` — a `role="group"` labelled "Range" with one `aria-pressed` button per `RANGES` entry. Reused by Task 16.
  - `freshness.ts`: `freshnessParts(s: Summary): { headline: string; warnings: string[] }`, `fetchOutcome(r: FetchReport): { tone: "ok" | "warning"; text: string; problems: string[] }`.
  - Dashboard test ids (used by e2e): `net-worth`, `invested`, `unrealized-gain`.

- [ ] **Step 1: Failing pure tests**

`frontend/tests/lib/chart.test.ts`:

```ts
import { describe, expect, it } from "vitest";
import { compactINR, toSlices, toValueSeries, tradeMarkers } from "../../src/lib/chart";
import * as f from "../msw/fixtures";

describe("chart transforms", () => {
  it("turns the valuation series into numbers, keeping the original text", () => {
    expect(toValueSeries(f.valuations)[1]).toEqual({
      date: "2026-10-06", value: 617791.59, cost: 460172.58,
      valueText: "617791.59", costText: "460172.58",
    });
  });

  it("marks live buys and sells only, oldest first, within the window", () => {
    const txns = [
      ...f.transactions,
      { ...f.transactions[2], id: "old", trade_date: "2020-01-01" },
      { ...f.transactions[2], id: "gone", trade_date: "2024-01-01", reversed_by: "m" },
      { ...f.transactions[2], id: "m", trade_date: "2024-01-01", reverses_txn_id: "gone" },
    ];

    expect(tradeMarkers(txns, "2021-01-01")).toEqual([
      { date: "2023-08-08", price: 1649.9, kind: "BUY", quantity: "180.0000" },
      { date: "2025-08-01", price: 2012.2, kind: "SELL", quantity: "300.0000" },
    ]);
  });

  it("labels allocation slices", () => {
    expect(toSlices(f.summary.by_asset_class)).toEqual([
      { key: "EQUITY", name: "Equity", value: 483090 },
      { key: "HYBRID", name: "Hybrid", value: 134701.59 },
    ]);
  });

  it.each([
    [617791.59, "₹6.18L"],
    [12500000, "₹1.25Cr"],
    [1500, "₹1.5K"],
    [999, "₹999"],
    [-250000, "-₹2.50L"],
    [0, "₹0"],
  ])("compactINR(%s) is %s", (n, expected) => {
    expect(compactINR(n)).toBe(expected);
  });
});
```

`frontend/tests/pages/freshness.test.ts`:

```ts
import { describe, expect, it } from "vitest";
import { fetchOutcome, freshnessParts } from "../../src/pages/dashboard/freshness";
import * as f from "../msw/fixtures";

describe("freshnessParts", () => {
  it("names the latest price date and nothing else when all is fresh", () => {
    expect(freshnessParts(f.summary)).toEqual({ headline: "Prices as of 06 Oct 2026", warnings: [] });
  });

  it("lists each non-zero problem count", () => {
    expect(freshnessParts({ ...f.summary, stale: 2, adjusted: 1, unpriced: 3 }).warnings)
      .toEqual(["2 stale", "1 adjusted", "3 unpriced"]);
  });

  it("says when there are no prices at all", () => {
    expect(freshnessParts({ ...f.summary, latest_price_date: null }).headline).toBe("No prices yet");
  });
});

describe("fetchOutcome", () => {
  it("is ok when nothing went wrong", () => {
    expect(fetchOutcome(f.fetchReport)).toEqual({ tone: "ok", text: "Stored 12 prices", problems: [] });
  });

  it("collects failures, misses and unroutable instruments as a warning", () => {
    const outcome = fetchOutcome({
      ...f.fetchReport, prices_written: 1, failures: ["nse 2026-10-06: HTTP 503"],
      unmatched: ["TCS"], unroutable: ["GOLD"],
    });

    expect(outcome).toEqual({
      tone: "warning",
      text: "Stored 1 price",
      problems: ["nse 2026-10-06: HTTP 503", "No price found for TCS", "No price source for GOLD"],
    });
  });
});
```

Run → FAIL.

- [ ] **Step 2: Implement `chart.ts`, `freshness.ts`, `RangeButtons.tsx`**

`frontend/src/lib/chart.ts`:

```ts
/**
 * The one module that turns money into JS numbers, and only to plot it.
 * Every figure a person reads is formatted from the original string
 * (`valueText`, `closeText`), never from these numbers.
 */
import type { ClassWeight, Price, Transaction, ValuationPoint } from "../api/client";
import { assetClassLabel } from "./labels";

export interface ValueDatum { date: string; value: number; cost: number; valueText: string; costText: string }
export interface PriceDatum { date: string; close: number; closeText: string }
export interface TradeMarker { date: string; price: number; kind: "BUY" | "SELL"; quantity: string }
export interface Slice { key: string; name: string; value: number }

export const SLICE_COLORS: readonly string[] =
  ["#0369a1", "#059669", "#d97706", "#7c3aed", "#db2777", "#475569", "#0d9488"];

export const toValueSeries = (points: ValuationPoint[]): ValueDatum[] =>
  points.map((p) => ({
    date: p.valuation_date,
    value: Number(p.market_value),
    cost: Number(p.cost_basis),
    valueText: p.market_value,
    costText: p.cost_basis,
  }));

export const toPriceSeries = (prices: Price[]): PriceDatum[] =>
  prices.map((p) => ({ date: p.price_date, close: Number(p.close), closeText: p.close }));

/** Buys and sells still in force (neither reversed nor a reversal), oldest first. */
export function tradeMarkers(txns: Transaction[], from: string): TradeMarker[] {
  return txns
    .filter((t) => (t.txn_type === "BUY" || t.txn_type === "SELL")
      && t.reverses_txn_id == null && t.reversed_by == null && t.trade_date >= from)
    .map((t) => ({
      date: t.trade_date,
      price: Number(t.price),
      kind: t.txn_type as "BUY" | "SELL",
      quantity: t.quantity,
    }))
    .sort((a, b) => a.date.localeCompare(b.date));
}

export const toSlices = (classes: ClassWeight[]): Slice[] =>
  classes.map((c) => ({ key: c.asset_class, name: assetClassLabel(c.asset_class), value: Number(c.market_value) }));

/** Axis labels: ₹6.18L, ₹1.25Cr. Never used for a figure a person reads as exact. */
export function compactINR(n: number): string {
  const sign = n < 0 ? "-" : "";
  const a = Math.abs(n);
  if (a >= 1e7) return `${sign}₹${(a / 1e7).toFixed(2)}Cr`;
  if (a >= 1e5) return `${sign}₹${(a / 1e5).toFixed(2)}L`;
  if (a >= 1e3) return `${sign}₹${(a / 1e3).toFixed(1)}K`;
  return `${sign}₹${a.toFixed(0)}`;
}
```

`frontend/src/pages/dashboard/freshness.ts`:

```ts
import type { FetchReport, Summary } from "../../api/client";
import { formatDate } from "../../lib/dates";

export function freshnessParts(s: Summary): { headline: string; warnings: string[] } {
  const headline = s.latest_price_date
    ? `Prices as of ${formatDate(s.latest_price_date)}`
    : "No prices yet";
  const warnings: string[] = [];
  if (s.stale) warnings.push(`${s.stale} stale`);
  if (s.adjusted) warnings.push(`${s.adjusted} adjusted`);
  if (s.unpriced) warnings.push(`${s.unpriced} unpriced`);
  return { headline, warnings };
}

export function fetchOutcome(r: FetchReport): { tone: "ok" | "warning"; text: string; problems: string[] } {
  const n = r.prices_written;
  const problems = [
    ...r.failures,
    ...r.unmatched.map((id) => `No price found for ${id}`),
    ...r.unroutable.map((id) => `No price source for ${id}`),
  ];
  return { tone: problems.length ? "warning" : "ok", text: `Stored ${n} price${n === 1 ? "" : "s"}`, problems };
}
```

`frontend/src/components/RangeButtons.tsx`:

```tsx
import { type Range, RANGES } from "../lib/dates";

export function RangeButtons({ value, onChange }: { value: Range; onChange: (r: Range) => void }) {
  return (
    <div role="group" aria-label="Range" className="inline-flex rounded-lg border border-slate-200 p-0.5 dark:border-slate-700">
      {RANGES.map((r) => (
        <button key={r} type="button" aria-pressed={r === value} onClick={() => onChange(r)}
          className={`rounded-md px-2.5 py-1 text-xs font-medium ${r === value
            ? "bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900"
            : "text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"}`}>
          {r === "ALL" ? "All" : r}
        </button>
      ))}
    </div>
  );
}
```

Run the pure tests → PASS.

- [ ] **Step 3: Failing page tests**

`frontend/tests/pages/dashboard.test.tsx`:

```tsx
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import * as f from "../msw/fixtures";
import { API } from "../msw/handlers";
import { server } from "../msw/server";
import { renderRoute } from "../render";

function captureValuationRequests() {
  const seen: string[] = [];
  server.use(http.get(`${API}/valuations`, ({ request }) => {
    seen.push(new URL(request.url).search);
    return HttpResponse.json(f.valuations);
  }));
  return seen;
}

describe("Dashboard", () => {
  it("shows net worth, invested and gain formatted from the server's strings", async () => {
    renderRoute("/");

    expect(await screen.findByTestId("net-worth")).toHaveTextContent("₹6,17,791.59");
    expect(screen.getByTestId("invested")).toHaveTextContent("₹4,60,172.58");
    expect(screen.getByTestId("unrealized-gain")).toHaveTextContent("+₹1,57,619.01");
    expect(screen.getByText("+34.25%")).toBeInTheDocument();
  });

  it("shows price freshness and its warnings", async () => {
    server.use(http.get(`${API}/portfolio/summary`, () =>
      HttpResponse.json({ ...f.summary, stale: 1, adjusted: 1 })));
    renderRoute("/");

    expect(await screen.findByText("Prices as of 06 Oct 2026")).toBeInTheDocument();
    expect(screen.getByText("1 stale")).toBeInTheDocument();
    expect(screen.getByText("1 adjusted")).toBeInTheDocument();
  });

  it("refreshes prices and reports the outcome", async () => {
    renderRoute("/");

    await userEvent.click(await screen.findByRole("button", { name: "Refresh prices" }));

    expect(await screen.findByRole("status")).toHaveTextContent("Stored 12 prices");
  });

  it("shows a refresh's problems as a warning", async () => {
    server.use(http.post(`${API}/prices/fetch`, () =>
      HttpResponse.json({ ...f.fetchReport, failures: ["nse 2026-10-06: HTTP 503"] })));
    renderRoute("/");

    await userEvent.click(await screen.findByRole("button", { name: "Refresh prices" }));

    const status = await screen.findByRole("status");
    expect(status).toHaveTextContent("nse 2026-10-06: HTTP 503");
  });

  it("asks for a year of history by default and the chosen range after a click", async () => {
    const seen = captureValuationRequests();
    renderRoute("/");

    await waitFor(() => expect(seen).toContain("?from=2025-10-07&to=2026-10-07"));
    await userEvent.click(within(screen.getByRole("group", { name: "Range" })).getByRole("button", { name: "3M" }));

    await waitFor(() => expect(seen).toContain("?from=2026-07-07&to=2026-10-07"));
    expect(screen.getByRole("button", { name: "3M" })).toHaveAttribute("aria-pressed", "true");
  });

  it("lists the allocation with value and weight", async () => {
    renderRoute("/");

    const legend = await screen.findByRole("list", { name: "Allocation" });
    expect(within(legend).getByText("Equity")).toBeInTheDocument();
    expect(within(legend).getByText("₹4,83,090.00")).toBeInTheDocument();
    expect(within(legend).getByText("78.20%")).toBeInTheDocument();
  });

  it("invites a first transaction when there are no holdings", async () => {
    server.use(http.get(`${API}/portfolio/summary`, () =>
      HttpResponse.json({ ...f.summary, positions: 0, market_value: "0.00", cost_basis: "0.00",
                          unrealized_gain: "0.00", unrealized_gain_pct: null, by_asset_class: [] })));
    renderRoute("/");

    expect(await screen.findByText("No holdings yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Add a transaction" })).toHaveAttribute("href", "/transactions");
  });

  it("shows the API's error with a retry", async () => {
    server.use(http.get(`${API}/portfolio/summary`, () =>
      HttpResponse.json({ detail: "database unavailable" }, { status: 503 })));
    renderRoute("/");

    expect(await screen.findByRole("alert")).toHaveTextContent("database unavailable");
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });
});
```

The dashboard derives "today" from `summary.as_of` (the server's date in India), which is why the expected `to` is `2026-10-07` from the fixture. Do not use the browser clock here.

Run → FAIL.

- [ ] **Step 4: Implement the Dashboard**

`frontend/src/pages/dashboard/RefreshPrices.tsx`:

```tsx
import { useFetchPrices } from "../../api/queries";
import { errorMessage } from "../../components/States";
import { fetchOutcome } from "./freshness";

export function RefreshPrices() {
  const refresh = useFetchPrices();
  const outcome = refresh.data ? fetchOutcome(refresh.data) : null;
  return (
    <div className="flex flex-col items-end gap-2">
      <button type="button" onClick={() => refresh.mutate()} disabled={refresh.isPending}
        className="rounded-lg bg-slate-900 px-3 py-2 text-sm font-medium text-white disabled:opacity-60 dark:bg-slate-100 dark:text-slate-900">
        {refresh.isPending ? "Refreshing…" : "Refresh prices"}
      </button>
      {outcome && (
        <div role="status" className={`max-w-md rounded-lg p-2 text-sm ${outcome.tone === "ok"
          ? "bg-emerald-50 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200"
          : "bg-amber-50 text-amber-900 dark:bg-amber-950 dark:text-amber-200"}`}>
          <p>{outcome.text}</p>
          {outcome.problems.length > 0 && (
            <ul className="mt-1 list-disc pl-5">{outcome.problems.map((p) => <li key={p}>{p}</li>)}</ul>
          )}
        </div>
      )}
      {refresh.isError && <p role="alert" className="text-sm text-rose-700">{errorMessage(refresh.error)}</p>}
    </div>
  );
}
```

`frontend/src/pages/dashboard/ValueChart.tsx`:

```tsx
import { useState } from "react";
import { Area, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useValuations } from "../../api/queries";
import { Card } from "../../components/Card";
import { RangeButtons } from "../../components/RangeButtons";
import { EmptyState, ErrorState, Skeleton } from "../../components/States";
import { compactINR, toValueSeries, type ValueDatum } from "../../lib/chart";
import { formatDate, type Range, rangeStart } from "../../lib/dates";
import { formatINR } from "../../lib/money";

function ValueTooltip({ active, payload }: { active?: boolean; payload?: { payload: ValueDatum }[] }) {
  if (!active || !payload?.length) return null;
  const d = payload[0].payload;
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-2 text-xs shadow dark:border-slate-700 dark:bg-slate-900">
      <p className="font-medium">{formatDate(d.date)}</p>
      <p>Value {formatINR(d.valueText)}</p>
      <p>Invested {formatINR(d.costText)}</p>
    </div>
  );
}

export function ValueChart({ today }: { today: string }) {
  const [range, setRange] = useState<Range>("1Y");
  const series = useValuations(rangeStart(range, today), today);

  return (
    <Card title="Value over time">
      <div className="mb-3 flex justify-end"><RangeButtons value={range} onChange={setRange} /></div>
      {series.isPending && <Skeleton className="h-72" />}
      {series.isError && <ErrorState error={series.error} onRetry={() => series.refetch()} />}
      {series.data && series.data.length === 0 && (
        <EmptyState title="No valuation history yet">Refresh prices, or run <code>ledger valuations rebuild</code>.</EmptyState>
      )}
      {series.data && series.data.length > 0 && (
        <div className="h-72">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={toValueSeries(series.data)} margin={{ left: 8, right: 8 }}>
              <CartesianGrid strokeDasharray="3 3" className="stroke-slate-200 dark:stroke-slate-800" />
              <XAxis dataKey="date" tickFormatter={(d: string) => formatDate(d).slice(3)} minTickGap={40} />
              <YAxis tickFormatter={compactINR} width={72} />
              <Tooltip content={<ValueTooltip />} />
              <Area type="monotone" dataKey="value" name="Value" stroke="#0369a1" fill="#0369a1" fillOpacity={0.15} />
              <Line type="stepAfter" dataKey="cost" name="Invested" stroke="#64748b" dot={false} strokeDasharray="4 4" />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      )}
    </Card>
  );
}
```

If Recharts' `Tooltip content` typing rejects `<ValueTooltip />`, type the props with Recharts' exported `TooltipProps<number, string>` instead and read `payload[0].payload as ValueDatum`. Do not use `any`.

`frontend/src/pages/dashboard/AllocationDonut.tsx`:

```tsx
import { Cell, Pie, PieChart, ResponsiveContainer } from "recharts";
import type { ClassWeight } from "../../api/client";
import { Card } from "../../components/Card";
import { SLICE_COLORS, toSlices } from "../../lib/chart";
import { assetClassLabel } from "../../lib/labels";
import { formatINR, formatPct } from "../../lib/money";

export function AllocationDonut({ classes }: { classes: ClassWeight[] }) {
  const slices = toSlices(classes);
  return (
    <Card title="Allocation">
      <div className="grid items-center gap-4 sm:grid-cols-2">
        <div className="h-48">
          <ResponsiveContainer width="100%" height="100%">
            <PieChart>
              <Pie data={slices} dataKey="value" nameKey="name" innerRadius="60%" outerRadius="90%" isAnimationActive={false}>
                {slices.map((s, i) => <Cell key={s.key} fill={SLICE_COLORS[i % SLICE_COLORS.length]} />)}
              </Pie>
            </PieChart>
          </ResponsiveContainer>
        </div>
        <ul aria-label="Allocation" className="space-y-2 text-sm">
          {classes.map((c, i) => (
            <li key={c.asset_class} className="flex items-center gap-2">
              <span aria-hidden="true" className="h-3 w-3 rounded-sm" style={{ background: SLICE_COLORS[i % SLICE_COLORS.length] }} />
              <span className="flex-1">{assetClassLabel(c.asset_class)}</span>
              <span className="tabular-nums">{formatINR(c.market_value)}</span>
              <span className="w-16 text-right tabular-nums text-slate-500">{formatPct(c.weight_pct)}</span>
            </li>
          ))}
        </ul>
      </div>
    </Card>
  );
}
```

`frontend/src/pages/Dashboard.tsx`:

```tsx
import { Link } from "react-router";
import { useSummary } from "../api/queries";
import { Badge } from "../components/Badge";
import { Stat } from "../components/Card";
import { PageHeader } from "../components/PageHeader";
import { EmptyState, ErrorState, Skeleton } from "../components/States";
import { formatINR, formatPct, signOf } from "../lib/money";
import { AllocationDonut } from "./dashboard/AllocationDonut";
import { freshnessParts } from "./dashboard/freshness";
import { RefreshPrices } from "./dashboard/RefreshPrices";
import { ValueChart } from "./dashboard/ValueChart";

const TONE = { 1: "gain", 0: "neutral", [-1]: "loss" } as const;

export default function Dashboard() {
  const summary = useSummary();

  if (summary.isPending) {
    return (<><PageHeader title="Dashboard" /><div className="grid gap-4 sm:grid-cols-3">
      <Skeleton /><Skeleton /><Skeleton /></div></>);
  }
  if (summary.isError) {
    return (<><PageHeader title="Dashboard" />
      <ErrorState error={summary.error} onRetry={() => summary.refetch()} /></>);
  }

  const s = summary.data;
  const fresh = freshnessParts(s);
  return (
    <>
      <PageHeader title="Dashboard" actions={<RefreshPrices />} />
      <div className="mb-4 flex flex-wrap items-center gap-2 text-sm text-slate-500">
        <span>{fresh.headline}</span>
        {fresh.warnings.map((w) => <Badge key={w} tone="warning">{w}</Badge>)}
      </div>
      {s.positions === 0 ? (
        <EmptyState title="No holdings yet">
          <Link to="/transactions" className="text-sky-700 underline">Add a transaction</Link>
        </EmptyState>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-3">
            <Stat label="Net worth" value={formatINR(s.market_value)} testId="net-worth" />
            <Stat label="Invested" value={formatINR(s.cost_basis)} testId="invested" />
            <Stat label="Unrealized gain" testId="unrealized-gain"
              value={formatINR(s.unrealized_gain, { signed: true })}
              tone={TONE[signOf(s.unrealized_gain)]}
              sub={formatPct(s.unrealized_gain_pct, { signed: true })} />
          </div>
          <ValueChart today={s.as_of} />
          <AllocationDonut classes={s.by_asset_class} />
        </div>
      )}
    </>
  );
}
```

- [ ] **Step 5: Run, look at it, commit**

Run: `npm run lint && npm run typecheck && npm test` → pass. Then `make dev` against the dev database (re-seed first if it is empty: `.venv/bin/python scripts/seed_demo.py`, `.venv/bin/ledger prices fetch`, `.venv/bin/ledger valuations rebuild`) and open `http://127.0.0.1:5173/`; confirm the cards, the chart and the donut render with real data. Report what you saw (and if you can, attach nothing — just describe). Stop the servers.

```bash
git add frontend
git commit -m "Build the dashboard: net worth, freshness, value over time and allocation

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 15: Holdings

**Files:**
- Create: `frontend/src/pages/holdings/group.ts`, `frontend/src/pages/holdings/LotsTable.tsx`, `frontend/src/pages/holdings/PriceBadges.tsx`
- Replace: `frontend/src/pages/Holdings.tsx`
- Test: `frontend/tests/pages/holdings-group.test.ts`, `frontend/tests/pages/holdings.test.tsx`

**Interfaces:**
- Consumes: `useHoldings`, `useSummary`, `useLots` (Task 12); `compareDecimal`, `formatINR`, `formatPct`, `formatQty`, `signOf` (Task 11); `formatDate`, `assetClassLabel` (Task 11); `Badge`, `PageHeader`, `Skeleton`, `EmptyState`, `ErrorState` (Task 13).
- Produces:
  - `group.ts`: `HoldingGroup { assetClass: string; label: string; marketValue: string | null; weightPct: string | null; rows: Holding[] }`; `groupHoldings(holdings: Holding[], classes: ClassWeight[]): HoldingGroup[]`; `type SortKey = "instrument_name" | "account_name" | "quantity" | "cost_basis" | "market_value" | "unrealized_gain" | "unrealized_gain_pct" | "weight_pct"`; `sortRows(rows: Holding[], key: SortKey, dir: "asc" | "desc"): Holding[]`.
  - `LotsTable({ instrumentId: string; accountId?: string })` — a table labelled "Open lots" (reused by Task 16).
  - `PriceBadges({ holding: { price: string | null; stale: boolean; price_adjusted: boolean } })` — "adjusted" (info, title "Price carried across a bonus or split ex-date and scaled"), else "stale" (warning, title "Last price is more than 5 days old"), or "no price" (muted). Reused by Task 16.

Groups follow the summary's `by_asset_class` order (largest first), then any class with only unpriced holdings, alphabetically, with `marketValue`/`weightPct` null. Rows keep the server's order unless the user sorts. Sorting: nulls always last whichever direction; text compares with `localeCompare`; numbers with `compareDecimal`; ties keep the previous order (stable sort).

- [ ] **Step 1: Failing pure tests**

`frontend/tests/pages/holdings-group.test.ts`:

```ts
import { describe, expect, it } from "vitest";
import type { Holding } from "../../src/api/client";
import { groupHoldings, sortRows } from "../../src/pages/holdings/group";
import * as f from "../msw/fixtures";

const unpricedGold: Holding = {
  ...f.holdings[0], instrument_id: "GOLDBEES", instrument_name: "Gold BeES", asset_class: "GOLD",
  price: null, price_date: null, market_value: null, unrealized_gain: null,
  unrealized_gain_pct: null, weight_pct: null,
};

describe("groupHoldings", () => {
  it("follows the summary's class order and carries its subtotals", () => {
    const groups = groupHoldings(f.holdings, f.summary.by_asset_class);

    expect(groups.map((g) => [g.label, g.marketValue, g.weightPct, g.rows.map((r) => r.instrument_id)]))
      .toEqual([
        ["Equity", "483090.00", "78.20", ["INFY", "HDFCBANK"]],
        ["Hybrid", "134701.59", "21.80", ["HDFCFLEXI"]],
      ]);
  });

  it("puts a class with only unpriced holdings last, without a subtotal", () => {
    const groups = groupHoldings([...f.holdings, unpricedGold], f.summary.by_asset_class);

    expect(groups.at(-1)).toMatchObject({ label: "Gold", marketValue: null, weightPct: null });
  });
});

describe("sortRows", () => {
  const rows = [...f.holdings, unpricedGold];

  it("sorts numbers by value, not text", () => {
    expect(sortRows(rows, "unrealized_gain_pct", "asc").map((r) => r.instrument_id))
      .toEqual(["HDFCBANK", "HDFCFLEXI", "INFY", "GOLDBEES"]);
  });

  it("keeps missing values last in both directions", () => {
    expect(sortRows(rows, "market_value", "desc").map((r) => r.instrument_id))
      .toEqual(["INFY", "HDFCBANK", "HDFCFLEXI", "GOLDBEES"]);
    expect(sortRows(rows, "market_value", "asc").at(-1)?.instrument_id).toBe("GOLDBEES");
  });

  it("sorts names alphabetically", () => {
    expect(sortRows(f.holdings, "instrument_name", "asc").map((r) => r.instrument_name))
      .toEqual(["HDFC Bank", "HDFC Flexi Cap Fund - Direct Growth", "Infosys"]);
  });

  it("does not mutate its input", () => {
    const before = rows.map((r) => r.instrument_id);
    sortRows(rows, "quantity", "desc");
    expect(rows.map((r) => r.instrument_id)).toEqual(before);
  });
});
```

Run → FAIL.

- [ ] **Step 2: Implement `group.ts`**

```ts
import type { ClassWeight, Holding } from "../../api/client";
import { assetClassLabel } from "../../lib/labels";
import { compareDecimal } from "../../lib/money";

export interface HoldingGroup {
  assetClass: string;
  label: string;
  marketValue: string | null;
  weightPct: string | null;
  rows: Holding[];
}

export function groupHoldings(holdings: Holding[], classes: ClassWeight[]): HoldingGroup[] {
  const byClass = new Map<string, Holding[]>();
  for (const h of holdings) byClass.set(h.asset_class, [...(byClass.get(h.asset_class) ?? []), h]);

  const groups: HoldingGroup[] = [];
  for (const c of classes) {
    const rows = byClass.get(c.asset_class);
    if (!rows) continue;
    groups.push({ assetClass: c.asset_class, label: assetClassLabel(c.asset_class),
                  marketValue: c.market_value, weightPct: c.weight_pct, rows });
    byClass.delete(c.asset_class);
  }
  for (const cls of [...byClass.keys()].sort()) {
    groups.push({ assetClass: cls, label: assetClassLabel(cls), marketValue: null, weightPct: null,
                  rows: byClass.get(cls)! });
  }
  return groups;
}

export type SortKey = "instrument_name" | "account_name" | "quantity" | "cost_basis"
  | "market_value" | "unrealized_gain" | "unrealized_gain_pct" | "weight_pct";

const TEXT_KEYS = new Set<SortKey>(["instrument_name", "account_name"]);

export function sortRows(rows: Holding[], key: SortKey, dir: "asc" | "desc"): Holding[] {
  const sign = dir === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => {
    const x = a[key];
    const y = b[key];
    if (x == null && y == null) return 0;
    if (x == null) return 1;   // missing values last, whichever direction
    if (y == null) return -1;
    const order = TEXT_KEYS.has(key) ? String(x).localeCompare(String(y)) : compareDecimal(String(x), String(y));
    return sign * order;
  });
}
```

Run the pure tests → PASS.

- [ ] **Step 3: Failing page tests**

`frontend/tests/pages/holdings.test.tsx`:

```tsx
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import * as f from "../msw/fixtures";
import { API } from "../msw/handlers";
import { server } from "../msw/server";
import { renderRoute } from "../render";

const rowIds = (table: HTMLElement) =>
  within(table).getAllByRole("link").map((a) => a.getAttribute("href"));

describe("Holdings", () => {
  it("groups by asset class with subtotals", async () => {
    renderRoute("/holdings");

    const equity = await screen.findByRole("table", { name: "Equity holdings" });
    expect(rowIds(equity)).toEqual(["/instruments/INFY", "/instruments/HDFCBANK"]);
    const heading = screen.getByRole("heading", { name: /Equity/ });
    expect(heading).toHaveTextContent("₹4,83,090.00");
    expect(heading).toHaveTextContent("78.20%");
    expect(screen.getByRole("table", { name: "Hybrid holdings" })).toBeInTheDocument();
  });

  it("formats each row and colours losses", async () => {
    renderRoute("/holdings");

    const equity = await screen.findByRole("table", { name: "Equity holdings" });
    const hdfc = within(equity).getByRole("row", { name: /HDFC Bank/ });
    expect(hdfc).toHaveTextContent("240");
    expect(hdfc).toHaveTextContent("₹1,76,940.00");
    expect(hdfc).toHaveTextContent("-₹21,060.00");
    expect(hdfc).toHaveTextContent("-10.64%");
    expect(hdfc).toHaveTextContent("28.64%");
  });

  it("sorts within a group when a column header is clicked, then reverses", async () => {
    renderRoute("/holdings");
    const equity = await screen.findByRole("table", { name: "Equity holdings" });

    await userEvent.click(within(equity).getByRole("button", { name: "Gain %" }));
    expect(rowIds(equity)).toEqual(["/instruments/HDFCBANK", "/instruments/INFY"]);
    expect(within(equity).getByRole("columnheader", { name: "Gain %" })).toHaveAttribute("aria-sort", "ascending");

    await userEvent.click(within(equity).getByRole("button", { name: "Gain %" }));
    expect(rowIds(equity)).toEqual(["/instruments/INFY", "/instruments/HDFCBANK"]);
  });

  it("shows a dash and a badge for an unpriced holding, never ₹0", async () => {
    server.use(http.get(`${API}/holdings`, () => HttpResponse.json([{
      ...f.holdings[1], price: null, price_date: null, market_value: null,
      unrealized_gain: null, unrealized_gain_pct: null, weight_pct: null,
    }])));
    renderRoute("/holdings");

    const row = within(await screen.findByRole("table", { name: "Equity holdings" }))
      .getByRole("row", { name: /HDFC Bank/ });
    expect(row).toHaveTextContent("no price");
    expect(row).toHaveTextContent("—");
    expect(row).not.toHaveTextContent("₹0.00");
  });

  it("flags an adjusted price", async () => {
    server.use(http.get(`${API}/holdings`, () =>
      HttpResponse.json([{ ...f.holdings[1], stale: true, price_adjusted: true }])));
    renderRoute("/holdings");

    const row = within(await screen.findByRole("table", { name: "Equity holdings" }))
      .getByRole("row", { name: /HDFC Bank/ });
    expect(within(row).getByText("adjusted")).toHaveAttribute("title", expect.stringContaining("bonus or split"));
    expect(within(row).queryByText("stale")).not.toBeInTheDocument();
  });

  it("expands a row to its open lots", async () => {
    renderRoute("/holdings");
    const equity = await screen.findByRole("table", { name: "Equity holdings" });

    await userEvent.click(within(equity).getByRole("button", { name: "Show lots for HDFC Bank" }));

    const lots = await screen.findByRole("table", { name: "Open lots" });
    expect(within(lots).getAllByRole("row")).toHaveLength(3);   // header + 2 lots
    expect(within(lots).getByText("bonus")).toBeInTheDocument();
    expect(within(lots).getByText("₹1,650.00")).toBeInTheDocument();
  });

  it("invites a first transaction when there are no holdings", async () => {
    server.use(http.get(`${API}/holdings`, () => HttpResponse.json([])));
    renderRoute("/holdings");

    expect(await screen.findByText("No holdings yet")).toBeInTheDocument();
  });
});
```

Run → FAIL.

- [ ] **Step 4: Implement**

`frontend/src/pages/holdings/PriceBadges.tsx`:

```tsx
import { Badge } from "../../components/Badge";

export function PriceBadges({ holding }: { holding: { price: string | null; stale: boolean; price_adjusted: boolean } }) {
  if (holding.price == null) return <Badge tone="muted">no price</Badge>;
  if (holding.price_adjusted) {
    return <Badge tone="info" title="Price carried across a bonus or split ex-date and scaled">adjusted</Badge>;
  }
  if (holding.stale) return <Badge tone="warning" title="Last price is more than 5 days old">stale</Badge>;
  return null;
}
```

`frontend/src/pages/holdings/LotsTable.tsx`:

```tsx
import { useLots } from "../../api/queries";
import { Badge } from "../../components/Badge";
import { ErrorState, Skeleton } from "../../components/States";
import { formatDate } from "../../lib/dates";
import { formatINR, formatQty } from "../../lib/money";

export function LotsTable({ instrumentId, accountId }: { instrumentId: string; accountId?: string }) {
  const lots = useLots({ instrument_id: instrumentId, account_id: accountId });
  if (lots.isPending) return <Skeleton className="h-16" />;
  if (lots.isError) return <ErrorState error={lots.error} onRetry={() => lots.refetch()} />;
  if (lots.data.length === 0) return <p className="text-sm text-slate-500">No open lots.</p>;
  return (
    <table aria-label="Open lots" className="w-full text-sm">
      <thead className="text-left text-slate-500">
        <tr><th className="py-1">Acquired</th><th className="text-right">Quantity</th>
          <th className="text-right">Cost</th><th className="text-right">Cost / unit</th></tr>
      </thead>
      <tbody>
        {lots.data.map((lot) => (
          <tr key={lot.lot_id} className="border-t border-slate-100 dark:border-slate-800">
            <td className="py-1">{formatDate(lot.acquired_on)} {lot.is_bonus && <Badge tone="muted">bonus</Badge>}</td>
            <td className="text-right tabular-nums">{formatQty(lot.remaining_quantity)}</td>
            <td className="text-right tabular-nums">{formatINR(lot.remaining_cost)}</td>
            <td className="text-right tabular-nums">{formatINR(lot.cost_per_unit)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
```

`frontend/src/pages/Holdings.tsx` — structure (implement fully; keep each group in its own component):

```tsx
import { Fragment, useState } from "react";
import { Link } from "react-router";
import type { Holding } from "../api/client";
import { useHoldings, useSummary } from "../api/queries";
import { PageHeader } from "../components/PageHeader";
import { EmptyState, ErrorState, Skeleton } from "../components/States";
import { formatDate } from "../lib/dates";
import { formatINR, formatPct, formatQty, signOf } from "../lib/money";
import { groupHoldings, type HoldingGroup, type SortKey, sortRows } from "./holdings/group";
import { LotsTable } from "./holdings/LotsTable";
import { PriceBadges } from "./holdings/PriceBadges";

const COLUMNS: { key: SortKey; label: string; numeric: boolean }[] = [
  { key: "instrument_name", label: "Instrument", numeric: false },
  { key: "account_name", label: "Account", numeric: false },
  { key: "quantity", label: "Quantity", numeric: true },
  { key: "cost_basis", label: "Cost", numeric: true },
  { key: "market_value", label: "Value", numeric: true },
  { key: "unrealized_gain", label: "Gain", numeric: true },
  { key: "unrealized_gain_pct", label: "Gain %", numeric: true },
  { key: "weight_pct", label: "Weight", numeric: true },
];

const gainClass = (v: string | null) =>
  ({ 1: "text-emerald-700 dark:text-emerald-400", 0: "", [-1]: "text-rose-700 dark:text-rose-400" })[signOf(v)];

function Group({ group }: { group: HoldingGroup }) {
  const [sort, setSort] = useState<{ key: SortKey; dir: "asc" | "desc" } | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const rows = sort ? sortRows(group.rows, sort.key, sort.dir) : group.rows;
  const toggle = (key: SortKey) =>
    setSort((s) => (s?.key === key ? { key, dir: s.dir === "asc" ? "desc" : "asc" } : { key, dir: "asc" }));
  const rowKey = (h: Holding) => `${h.account_id}/${h.instrument_id}`;

  return (
    <section className="rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
      <h2 className="flex items-baseline justify-between border-b border-slate-200 px-4 py-3 font-semibold dark:border-slate-800">
        <span>{group.label}</span>
        {group.marketValue && (
          <span className="text-sm font-normal tabular-nums text-slate-500">
            {formatINR(group.marketValue)} · {formatPct(group.weightPct)}
          </span>
        )}
      </h2>
      {/* Desktop table */}
      <table aria-label={`${group.label} holdings`} className="hidden w-full text-sm md:table">
        <thead>
          <tr className="text-left text-slate-500">
            <th className="w-8" aria-label="Lots" />
            {COLUMNS.map((c) => (
              <th key={c.key} className={`px-2 py-2 ${c.numeric ? "text-right" : ""}`}
                aria-sort={sort?.key === c.key ? (sort.dir === "asc" ? "ascending" : "descending") : undefined}>
                <button type="button" onClick={() => toggle(c.key)} className="font-medium hover:underline">{c.label}</button>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((h) => (
            <Fragment key={rowKey(h)}>
              <tr className="border-t border-slate-100 dark:border-slate-800">
                <td className="px-2">
                  <button type="button" aria-expanded={open === rowKey(h)}
                    aria-label={`${open === rowKey(h) ? "Hide" : "Show"} lots for ${h.instrument_name}`}
                    onClick={() => setOpen(open === rowKey(h) ? null : rowKey(h))}>{open === rowKey(h) ? "▾" : "▸"}</button>
                </td>
                <td className="px-2 py-2">
                  <Link to={`/instruments/${h.instrument_id}`} className="font-medium hover:underline">{h.instrument_name}</Link>{" "}
                  <PriceBadges holding={h} />
                  <div className="text-xs text-slate-500">
                    {h.price == null ? "—" : `${formatINR(h.price)} on ${formatDate(h.price_date)}`}
                  </div>
                </td>
                <td className="px-2">{h.account_name}</td>
                <td className="px-2 text-right tabular-nums">{formatQty(h.quantity)}</td>
                <td className="px-2 text-right tabular-nums">{formatINR(h.cost_basis)}</td>
                <td className="px-2 text-right tabular-nums">{formatINR(h.market_value)}</td>
                <td className={`px-2 text-right tabular-nums ${gainClass(h.unrealized_gain)}`}>{formatINR(h.unrealized_gain, { signed: true })}</td>
                <td className={`px-2 text-right tabular-nums ${gainClass(h.unrealized_gain_pct)}`}>{formatPct(h.unrealized_gain_pct, { signed: true })}</td>
                <td className="px-2 text-right tabular-nums">{formatPct(h.weight_pct)}</td>
              </tr>
              {open === rowKey(h) && (
                <tr><td colSpan={COLUMNS.length + 1} className="bg-slate-50 px-6 py-3 dark:bg-slate-950">
                  <LotsTable instrumentId={h.instrument_id} accountId={h.account_id} />
                </td></tr>
              )}
            </Fragment>
          ))}
        </tbody>
      </table>
      {/* Phone cards */}
      <ul aria-label={`${group.label} holdings (phone)`} className="divide-y divide-slate-100 md:hidden dark:divide-slate-800">
        {rows.map((h) => (
          <li key={rowKey(h)} className="px-4 py-3">
            <div className="flex justify-between gap-2">
              <Link to={`/instruments/${h.instrument_id}`} className="font-medium">{h.instrument_name}</Link>
              <span className="tabular-nums">{formatINR(h.market_value)}</span>
            </div>
            <div className="mt-1 flex justify-between text-sm text-slate-500">
              <span>{formatQty(h.quantity)} · {h.account_name} <PriceBadges holding={h} /></span>
              <span className={`tabular-nums ${gainClass(h.unrealized_gain)}`}>
                {formatINR(h.unrealized_gain, { signed: true })} ({formatPct(h.unrealized_gain_pct, { signed: true })})
              </span>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function Holdings() {
  const holdings = useHoldings();
  const summary = useSummary();

  if (holdings.isPending || summary.isPending) return <><PageHeader title="Holdings" /><Skeleton className="h-64" /></>;
  const error = holdings.error ?? summary.error;
  if (error) {
    return <><PageHeader title="Holdings" /><ErrorState error={error} onRetry={() => { holdings.refetch(); summary.refetch(); }} /></>;
  }
  if (holdings.data.length === 0) {
    return (<><PageHeader title="Holdings" /><EmptyState title="No holdings yet">
      <Link to="/transactions" className="text-sky-700 underline">Add a transaction</Link></EmptyState></>);
  }
  return (
    <>
      <PageHeader title="Holdings" />
      <div className="space-y-4">
        {groupHoldings(holdings.data, summary.data.by_asset_class).map((g) => <Group key={g.assetClass} group={g} />)}
      </div>
    </>
  );
}
```

Note on the row test `getByRole("row", { name: /HDFC Bank/ })`: a `<tr>`'s accessible name comes from its cell text, which includes the instrument name. In the "unpriced" test the price line renders `—`.

The "formats each row" test expects `"240"` (from `formatQty("240.0000")`) — the row text also contains other numbers, so `toHaveTextContent("240")` is a substring check; that is acceptable here.

- [ ] **Step 5: Run, look at it, commit**

Run: `npm run lint && npm run typecheck && npm test` → pass. With `make dev` running on the demo data, open `/holdings` at desktop and phone widths and confirm groups, badges and lot expansion work. Stop the servers.

```bash
git add frontend
git commit -m "Build the holdings screen: grouped, sortable, with lots and price badges

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

**── Milestone M4 gate: Opus review + mutation eval of Tasks 14–15 ──**

---

# Milestone M5 — Remaining screens, end-to-end tests, docs

### Task 16: Instrument detail

**Files:**
- Modify: `frontend/src/lib/labels.ts` (add `corporateActionText`)
- Create: `frontend/src/pages/instrument/PriceChart.tsx`
- Replace: `frontend/src/pages/Instrument.tsx`
- Test: `frontend/tests/lib/labels.test.ts`, `frontend/tests/pages/instrument.test.tsx`

**Interfaces:**
- Consumes: `useInstrument`, `usePrices`, `useTransactions`, `useHoldings` (Task 12); `toPriceSeries`, `tradeMarkers`, `compactINR` (Task 14); `RangeButtons` (Task 14); `LotsTable`, `PriceBadges` (Task 15); `todayInIndia`, `rangeStart`, `formatDate` (Task 11).
- Produces: `corporateActionText(txnType: string, ratioFrom: number | null | undefined, ratioTo: number | null | undefined): string | null` in `labels.ts` — BONUS → `"<to> new per <from> held"`, SPLIT → `"<from> → <to>"`, anything else or a missing ratio → `null`. Used by Task 17.

Screen (route `/instruments/:id`):
- Header (`PageHeader` title = instrument name). Under it: symbol, ISIN, AMFI scheme code (whichever exist), the asset class label, and the latest close from the price series formatted `formatINR(close)` with "as of <date>".
- "Price history" card: `RangeButtons` (default 1Y), chart of closes (`ComposedChart` with a `Line` of `close` and a `ReferenceDot` per trade marker: green for BUY, red for SELL), and a text legend "● Buy  ● Sell". The price query uses `rangeStart(range, todayInIndia())`.
- "Position" card: one row per account from `useHoldings()` filtered to this instrument: account, quantity, cost, value, gain (+%), `PriceBadges`. If none: "Not currently held."
- "Open lots" card: `<LotsTable instrumentId={id} />`.
- "Transactions" card: table labelled "Transactions" of `useTransactions({ instrument_id: id })`: date, type (`txnTypeLabel`), details (`corporateActionText(...)` for BONUS/SPLIT, otherwise `formatQty(quantity) @ formatINR(price)`), net amount, and a muted "reversed"/"reversal" badge where applicable.
- Unknown instrument → `ErrorState` showing the API's 404 detail.

- [ ] **Step 1: Failing tests**

`frontend/tests/lib/labels.test.ts`:

```ts
import { describe, expect, it } from "vitest";
import { corporateActionText } from "../../src/lib/labels";

describe("corporateActionText", () => {
  it.each([
    ["BONUS", 1, 1, "1 new per 1 held"],
    ["BONUS", 2, 1, "1 new per 2 held"],
    ["SPLIT", 1, 5, "1 → 5"],
    ["SPLIT", 10, 1, "10 → 1"],
  ] as const)("%s %s:%s", (type, from, to, expected) => {
    expect(corporateActionText(type, from, to)).toBe(expected);
  });

  it("is null for other types or missing ratios", () => {
    expect(corporateActionText("BUY", null, null)).toBeNull();
    expect(corporateActionText("BONUS", null, 1)).toBeNull();
  });
});
```

`frontend/tests/pages/instrument.test.tsx`:

```tsx
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { rangeStart, todayInIndia } from "../../src/lib/dates";
import * as f from "../msw/fixtures";
import { API } from "../msw/handlers";
import { server } from "../msw/server";
import { renderRoute } from "../render";

describe("Instrument detail", () => {
  it("shows the instrument, its latest close and identifiers", async () => {
    renderRoute("/instruments/HDFCBANK");

    expect(await screen.findByRole("heading", { level: 1, name: "HDFC Bank" })).toBeInTheDocument();
    expect(screen.getByText(/INE040A01034/)).toBeInTheDocument();
    expect(await screen.findByText(/₹737\.25/)).toBeInTheDocument();
  });

  it("lists corporate actions in words and trades with price", async () => {
    renderRoute("/instruments/HDFCBANK");

    const txns = await screen.findByRole("table", { name: "Transactions" });
    expect(within(txns).getByRole("row", { name: /Bonus/ })).toHaveTextContent("1 new per 1 held");
    expect(within(txns).getByRole("row", { name: /Sell/ })).toHaveTextContent("300 @ ₹2,012.20");
  });

  it("shows the position and open lots", async () => {
    renderRoute("/instruments/HDFCBANK");

    expect(await screen.findByRole("table", { name: "Open lots" })).toBeInTheDocument();
    expect(await screen.findByText("₹1,76,940.00")).toBeInTheDocument();
  });

  it("asks for the chosen range of prices", async () => {
    const seen: string[] = [];
    server.use(http.get(`${API}/prices/:id`, ({ request }) => {
      seen.push(new URL(request.url).search);
      return HttpResponse.json(f.prices);
    }));
    renderRoute("/instruments/HDFCBANK");

    await screen.findByRole("heading", { level: 1, name: "HDFC Bank" });
    await userEvent.click(within(screen.getByRole("group", { name: "Range" })).getByRole("button", { name: "5Y" }));

    await waitFor(() => expect(seen).toContain(`?from=${rangeStart("5Y", todayInIndia())}`));
  });

  it("shows the API's message for an unknown instrument", async () => {
    renderRoute("/instruments/NOPE");

    expect(await screen.findByRole("alert")).toHaveTextContent("instrument not found");
  });
});
```

The transactions request for this page is `GET /transactions?instrument_id=HDFCBANK`; the default MSW handler returns the HDFCBANK fixtures regardless of the query, which is fine.

Run → FAIL.

- [ ] **Step 2: Implement**

Add to `frontend/src/lib/labels.ts`:

```ts
export function corporateActionText(
  txnType: string, ratioFrom: number | null | undefined, ratioTo: number | null | undefined,
): string | null {
  if (ratioFrom == null || ratioTo == null) return null;
  if (txnType === "BONUS") return `${ratioTo} new per ${ratioFrom} held`;
  if (txnType === "SPLIT") return `${ratioFrom} → ${ratioTo}`;
  return null;
}
```

`frontend/src/pages/instrument/PriceChart.tsx`:

```tsx
import { useState } from "react";
import { CartesianGrid, ComposedChart, Line, ReferenceDot, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { Transaction } from "../../api/client";
import { usePrices } from "../../api/queries";
import { Card } from "../../components/Card";
import { RangeButtons } from "../../components/RangeButtons";
import { EmptyState, ErrorState, Skeleton } from "../../components/States";
import { compactINR, toPriceSeries, tradeMarkers } from "../../lib/chart";
import { formatDate, type Range, rangeStart, todayInIndia } from "../../lib/dates";

export function PriceChart({ instrumentId, transactions }: { instrumentId: string; transactions: Transaction[] }) {
  const [range, setRange] = useState<Range>("1Y");
  const from = rangeStart(range, todayInIndia());
  const prices = usePrices(instrumentId, from);
  const markers = tradeMarkers(transactions, from);

  return (
    <Card title="Price history">
      <div className="mb-3 flex items-center justify-between">
        <p className="text-xs text-slate-500">
          <span className="text-emerald-600">●</span> Buy <span className="ml-2 text-rose-600">●</span> Sell
        </p>
        <RangeButtons value={range} onChange={setRange} />
      </div>
      {prices.isPending && <Skeleton className="h-64" />}
      {prices.isError && <ErrorState error={prices.error} onRetry={() => prices.refetch()} />}
      {prices.data?.length === 0 && <EmptyState title="No prices in this range" />}
      {prices.data && prices.data.length > 0 && (
        <div className="h-64">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={toPriceSeries(prices.data)}>
              <CartesianGrid strokeDasharray="3 3" className="stroke-slate-200 dark:stroke-slate-800" />
              <XAxis dataKey="date" tickFormatter={(d: string) => formatDate(d).slice(3)} minTickGap={40} />
              <YAxis tickFormatter={compactINR} width={72} domain={["auto", "auto"]} />
              <Tooltip labelFormatter={(d) => formatDate(String(d))} />
              <Line type="monotone" dataKey="close" name="Close" stroke="#0369a1" dot={false} />
              {markers.map((m) => (
                <ReferenceDot key={`${m.kind}-${m.date}-${m.quantity}`} x={m.date} y={m.price} r={5}
                  fill={m.kind === "BUY" ? "#059669" : "#e11d48"} stroke="white" ifOverflow="extendDomain" />
              ))}
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      )}
    </Card>
  );
}
```

`frontend/src/pages/Instrument.tsx` — compose the header, `PriceChart`, Position card, `LotsTable` card and the Transactions table as described above. Use `useParams<{ id: string }>()`; `const id = params.id!`. The latest close is the last element of a separate `usePrices(id, rangeStart("1M", todayInIndia()))` query (shares its cache with the chart when the chart range is 1M) — or simpler and acceptable: take the matching holding's `price`/`price_date` when held, else "—". Pick the holding approach (fewer requests) and keep the test passing (`₹737.25` comes from the HDFCBANK holding fixture's `price`). Format the transaction details column as:

```tsx
const details = (t: Transaction) =>
  corporateActionText(t.txn_type, t.ratio_from, t.ratio_to)
  ?? `${formatQty(t.quantity)} @ ${formatINR(t.price)}`;
```

and mark rows: `t.reversed_by` → `<Badge tone="muted">reversed</Badge>`, `t.reverses_txn_id` → `<Badge tone="muted">reversal</Badge>`.

While the instrument query is pending show `Skeleton`; on error show `ErrorState` with the API's message (the 404 detail is "instrument not found").

- [ ] **Step 3: Run, look, commit**

Run: `npm run lint && npm run typecheck && npm test` → pass. Check `/instruments/HDFCBANK` in `make dev` on the demo data: the chart should show the 2025 bonus period without a cliff in value (prices are as-traded, so the price line itself halves on 26 Aug 2025 — that is correct and expected for a price chart). Stop the servers.

```bash
git add frontend
git commit -m "Build the instrument screen: price history with trades, position, lots and ledger

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 17: Transactions — ledger, entry and reversal

**Files:**
- Create: `frontend/src/pages/transactions/form.ts`, `frontend/src/pages/transactions/NewTransactionDialog.tsx`, `frontend/src/pages/transactions/ReverseDialog.tsx`
- Replace: `frontend/src/pages/Transactions.tsx`
- Test: `frontend/tests/pages/transaction-form.test.ts`, `frontend/tests/pages/transactions.test.tsx`

**Interfaces:**
- Consumes: `useTransactions`, `useAccounts`, `useInstruments`, `useCreateTransaction`, `useReverseTransaction` (Task 12); `TransactionCreate`, `Transaction`, `ApiError` (Task 12); `Dialog`, `TextField`, `SelectField`, `Badge`, `PageHeader`, `ErrorState`, `errorMessage` (Task 13); `corporateActionText`, `txnTypeLabel` (Tasks 11, 16); `formatINR`, `formatQty` (Task 11).
- Produces (UI contract used by e2e, Task 19):
  - Button "New transaction" opens a dialog titled "New transaction" with fields labelled exactly: "Type", "Account", "Instrument", "Trade date", then per type "Quantity", "Price", "Fees", "Taxes", "Amount", "Ratio from", "Ratio to", and always "Notes"; buttons "Cancel" and "Save".
  - Each live ledger row has a button named "Reverse" opening a dialog titled "Reverse transaction" with a "Reason" field and a "Confirm reversal" button.
  - The ledger table is labelled "Ledger"; its rows' accessible names include the instrument name.
  - `form.ts`: `FORM_TYPES = ["BUY", "SELL", "DIVIDEND", "INTEREST", "BONUS", "SPLIT"] as const`, `FormType`, `FieldName = "quantity" | "price" | "fees" | "taxes" | "amount" | "ratio_from" | "ratio_to"`, `FormValues` (all string fields: `txn_type, account_id, instrument_id, trade_date, quantity, price, fees, taxes, amount, ratio_from, ratio_to, notes`), `EMPTY_FORM: FormValues` (txn_type "BUY", others ""), `fieldsFor(type: FormType): FieldName[]`, `validate(v: FormValues): Partial<Record<keyof FormValues, string>>`, `buildPayload(v: FormValues): TransactionCreate`.

Rules:
- `fieldsFor`: BUY, SELL → `["quantity", "price", "fees", "taxes"]`; DIVIDEND, INTEREST → `["amount", "taxes"]`; BONUS, SPLIT → `["ratio_from", "ratio_to"]`.
- `validate`: `account_id`, `instrument_id`, `trade_date` required ("Required"). Decimal fields must match `/^\d+(\.\d+)?$/` ("Enter a number like 1500.50"). Required per type: BUY/SELL `quantity` and `price` (and not zero: "Must be more than zero"); DIVIDEND/INTEREST `amount` (not zero). Optional decimals (`fees`, `taxes`) may be empty. Ratios must match `/^[1-9]\d*$/` ("Enter a whole number above zero").
- `buildPayload` (money always strings; the API rejects bare JSON numbers for money):
  - every type: `account_id`, `instrument_id`, `txn_type`, `trade_date`, `notes` (trimmed; empty → `null`).
  - BUY/SELL: `quantity`, `price`, `fees` (empty → `"0"`), `taxes` (empty → `"0"`).
  - DIVIDEND/INTEREST: `quantity: "0"`, `price: "0"`, `amount`, `taxes` (empty → `"0"`).
  - BONUS/SPLIT: `quantity: "0"`, `price: "0"`, `ratio_from` and `ratio_to` as integers (`parseInt(v, 10)`).

- [ ] **Step 1: Failing form tests**

`frontend/tests/pages/transaction-form.test.ts`:

```ts
import { describe, expect, it } from "vitest";
import { buildPayload, EMPTY_FORM, fieldsFor, validate } from "../../src/pages/transactions/form";

const base = { ...EMPTY_FORM, account_id: "ZERODHA", instrument_id: "INFY", trade_date: "2026-10-01" };

describe("fieldsFor", () => {
  it.each([
    ["BUY", ["quantity", "price", "fees", "taxes"]],
    ["SELL", ["quantity", "price", "fees", "taxes"]],
    ["DIVIDEND", ["amount", "taxes"]],
    ["INTEREST", ["amount", "taxes"]],
    ["BONUS", ["ratio_from", "ratio_to"]],
    ["SPLIT", ["ratio_from", "ratio_to"]],
  ] as const)("%s", (type, fields) => {
    expect(fieldsFor(type)).toEqual(fields);
  });
});

describe("buildPayload", () => {
  it("sends a trade's money as strings with zero defaults", () => {
    expect(buildPayload({ ...base, quantity: "10", price: "1500.50", notes: "  " })).toEqual({
      account_id: "ZERODHA", instrument_id: "INFY", txn_type: "BUY", trade_date: "2026-10-01",
      notes: null, quantity: "10", price: "1500.50", fees: "0", taxes: "0",
    });
  });

  it("sends a dividend as an amount with zero quantity and price", () => {
    expect(buildPayload({ ...base, txn_type: "DIVIDEND", amount: "5000", taxes: "500", notes: "FY26 final" }))
      .toEqual({
        account_id: "ZERODHA", instrument_id: "INFY", txn_type: "DIVIDEND", trade_date: "2026-10-01",
        notes: "FY26 final", quantity: "0", price: "0", amount: "5000", taxes: "500",
      });
  });

  it("sends a bonus ratio as integers", () => {
    expect(buildPayload({ ...base, txn_type: "BONUS", ratio_from: "1", ratio_to: "1" })).toEqual({
      account_id: "ZERODHA", instrument_id: "INFY", txn_type: "BONUS", trade_date: "2026-10-01",
      notes: null, quantity: "0", price: "0", ratio_from: 1, ratio_to: 1,
    });
  });
});

describe("validate", () => {
  it("requires the common fields", () => {
    expect(validate({ ...EMPTY_FORM, quantity: "1", price: "1" })).toEqual({
      account_id: "Required", instrument_id: "Required", trade_date: "Required",
    });
  });

  it("requires a positive quantity and price for a trade", () => {
    expect(validate({ ...base, quantity: "0", price: "" })).toEqual({
      quantity: "Must be more than zero", price: "Required",
    });
  });

  it("rejects text, commas and negatives in money", () => {
    expect(validate({ ...base, quantity: "1,000", price: "-5", fees: "abc" })).toEqual({
      quantity: "Enter a number like 1500.50", price: "Enter a number like 1500.50",
      fees: "Enter a number like 1500.50",
    });
  });

  it("checks only the fields of the chosen type", () => {
    expect(validate({ ...base, txn_type: "DIVIDEND", amount: "5000", quantity: "junk" })).toEqual({});
  });

  it("requires whole-number ratios", () => {
    expect(validate({ ...base, txn_type: "SPLIT", ratio_from: "0", ratio_to: "1.5" })).toEqual({
      ratio_from: "Enter a whole number above zero", ratio_to: "Enter a whole number above zero",
    });
  });
});
```

Run → FAIL.

- [ ] **Step 2: Implement `form.ts`**

```ts
import type { TransactionCreate } from "../../api/client";

export const FORM_TYPES = ["BUY", "SELL", "DIVIDEND", "INTEREST", "BONUS", "SPLIT"] as const;
export type FormType = (typeof FORM_TYPES)[number];
export type FieldName = "quantity" | "price" | "fees" | "taxes" | "amount" | "ratio_from" | "ratio_to";

export interface FormValues {
  txn_type: FormType;
  account_id: string;
  instrument_id: string;
  trade_date: string;
  quantity: string;
  price: string;
  fees: string;
  taxes: string;
  amount: string;
  ratio_from: string;
  ratio_to: string;
  notes: string;
}

export const EMPTY_FORM: FormValues = {
  txn_type: "BUY", account_id: "", instrument_id: "", trade_date: "", quantity: "", price: "",
  fees: "", taxes: "", amount: "", ratio_from: "", ratio_to: "", notes: "",
};

export const FIELD_LABELS: Record<FieldName, string> = {
  quantity: "Quantity", price: "Price", fees: "Fees", taxes: "Taxes", amount: "Amount",
  ratio_from: "Ratio from", ratio_to: "Ratio to",
};

export function fieldsFor(type: FormType): FieldName[] {
  switch (type) {
    case "BUY":
    case "SELL":
      return ["quantity", "price", "fees", "taxes"];
    case "DIVIDEND":
    case "INTEREST":
      return ["amount", "taxes"];
    case "BONUS":
    case "SPLIT":
      return ["ratio_from", "ratio_to"];
  }
}

const DECIMAL = /^\d+(\.\d+)?$/;
const WHOLE = /^[1-9]\d*$/;
const REQUIRED: Record<FormType, FieldName[]> = {
  BUY: ["quantity", "price"], SELL: ["quantity", "price"],
  DIVIDEND: ["amount"], INTEREST: ["amount"],
  BONUS: ["ratio_from", "ratio_to"], SPLIT: ["ratio_from", "ratio_to"],
};

const isZero = (v: string) => /^0+(\.0+)?$/.test(v);

export function validate(v: FormValues): Partial<Record<keyof FormValues, string>> {
  const errors: Partial<Record<keyof FormValues, string>> = {};
  for (const key of ["account_id", "instrument_id", "trade_date"] as const) {
    if (!v[key]) errors[key] = "Required";
  }
  const required = REQUIRED[v.txn_type];
  for (const field of fieldsFor(v.txn_type)) {
    const value = v[field].trim();
    if (!value) {
      if (required.includes(field)) errors[field] = "Required";
      continue;
    }
    if (field === "ratio_from" || field === "ratio_to") {
      if (!WHOLE.test(value)) errors[field] = "Enter a whole number above zero";
    } else if (!DECIMAL.test(value)) {
      errors[field] = "Enter a number like 1500.50";
    } else if (required.includes(field) && isZero(value)) {
      errors[field] = "Must be more than zero";
    }
  }
  return errors;
}

export function buildPayload(v: FormValues): TransactionCreate {
  const base = {
    account_id: v.account_id,
    instrument_id: v.instrument_id,
    txn_type: v.txn_type,
    trade_date: v.trade_date,
    notes: v.notes.trim() || null,
  };
  const orZero = (s: string) => s.trim() || "0";
  switch (v.txn_type) {
    case "BUY":
    case "SELL":
      return { ...base, quantity: v.quantity.trim(), price: v.price.trim(), fees: orZero(v.fees), taxes: orZero(v.taxes) };
    case "DIVIDEND":
    case "INTEREST":
      return { ...base, quantity: "0", price: "0", amount: v.amount.trim(), taxes: orZero(v.taxes) };
    case "BONUS":
    case "SPLIT":
      return { ...base, quantity: "0", price: "0",
               ratio_from: parseInt(v.ratio_from, 10), ratio_to: parseInt(v.ratio_to, 10) };
  }
}
```

Run the form tests → PASS.

- [ ] **Step 3: Failing page tests**

`frontend/tests/pages/transactions.test.tsx`:

```tsx
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import * as f from "../msw/fixtures";
import { API } from "../msw/handlers";
import { server } from "../msw/server";
import { renderRoute } from "../render";

function capturePosts(path: string) {
  const bodies: unknown[] = [];
  server.use(http.post(`${API}${path}`, async ({ request }) => {
    bodies.push(await request.json());
    return HttpResponse.json(f.transactions[2], { status: 201 });
  }));
  return bodies;
}

describe("Transactions", () => {
  it("lists the ledger with names, not ids", async () => {
    renderRoute("/transactions");

    const ledger = await screen.findByRole("table", { name: "Ledger" });
    const bonus = within(ledger).getByRole("row", { name: /Bonus/ });
    expect(bonus).toHaveTextContent("HDFC Bank");
    expect(bonus).toHaveTextContent("Zerodha");
    expect(bonus).toHaveTextContent("1 new per 1 held");
  });

  it("filters through the API", async () => {
    const seen: string[] = [];
    server.use(http.get(`${API}/transactions`, ({ request }) => {
      seen.push(new URL(request.url).search);
      return HttpResponse.json(f.transactions);
    }));
    renderRoute("/transactions");
    await screen.findByRole("table", { name: "Ledger" });

    await userEvent.selectOptions(screen.getByLabelText("Filter by type"), "SELL");

    await waitFor(() => expect(seen.at(-1)).toBe("?txn_type=SELL"));
  });

  it("books a buy with money sent as strings", async () => {
    const bodies = capturePosts("/transactions");
    renderRoute("/transactions");

    await userEvent.click(await screen.findByRole("button", { name: "New transaction" }));
    const dialog = screen.getByRole("dialog", { name: "New transaction" });
    await userEvent.selectOptions(within(dialog).getByLabelText("Account"), "ZERODHA");
    await userEvent.selectOptions(within(dialog).getByLabelText("Instrument"), "INFY");
    await userEvent.type(within(dialog).getByLabelText("Trade date"), "2026-10-01");
    await userEvent.type(within(dialog).getByLabelText("Quantity"), "10");
    await userEvent.type(within(dialog).getByLabelText("Price"), "1500.50");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    await waitFor(() => expect(bodies).toEqual([{
      account_id: "ZERODHA", instrument_id: "INFY", txn_type: "BUY", trade_date: "2026-10-01",
      notes: null, quantity: "10", price: "1500.50", fees: "0", taxes: "0",
    }]));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("shows only the fields the chosen type uses", async () => {
    renderRoute("/transactions");
    await userEvent.click(await screen.findByRole("button", { name: "New transaction" }));
    const dialog = screen.getByRole("dialog", { name: "New transaction" });

    await userEvent.selectOptions(within(dialog).getByLabelText("Type"), "DIVIDEND");

    expect(within(dialog).getByLabelText("Amount")).toBeInTheDocument();
    expect(within(dialog).queryByLabelText("Quantity")).not.toBeInTheDocument();
  });

  it("shows validation errors without posting", async () => {
    const bodies = capturePosts("/transactions");
    renderRoute("/transactions");
    await userEvent.click(await screen.findByRole("button", { name: "New transaction" }));
    const dialog = screen.getByRole("dialog", { name: "New transaction" });

    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    expect(within(dialog).getByLabelText("Account")).toHaveAccessibleDescription("Required");
    expect(bodies).toEqual([]);
  });

  it("shows the server's rejection inline and keeps the dialog open", async () => {
    server.use(http.post(`${API}/transactions`, () =>
      HttpResponse.json({ detail: "unknown instrument_id 'INFY'" }, { status: 400 })));
    renderRoute("/transactions");
    await userEvent.click(await screen.findByRole("button", { name: "New transaction" }));
    const dialog = screen.getByRole("dialog", { name: "New transaction" });
    await userEvent.selectOptions(within(dialog).getByLabelText("Account"), "ZERODHA");
    await userEvent.selectOptions(within(dialog).getByLabelText("Instrument"), "INFY");
    await userEvent.type(within(dialog).getByLabelText("Trade date"), "2026-10-01");
    await userEvent.type(within(dialog).getByLabelText("Quantity"), "1");
    await userEvent.type(within(dialog).getByLabelText("Price"), "1");

    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent("unknown instrument_id 'INFY'");
  });

  it("reverses with a reason", async () => {
    const bodies = capturePosts("/transactions/:id/reverse");
    renderRoute("/transactions");
    const ledger = await screen.findByRole("table", { name: "Ledger" });

    await userEvent.click(within(within(ledger).getByRole("row", { name: /Sell/ })).getByRole("button", { name: "Reverse" }));
    const dialog = screen.getByRole("dialog", { name: "Reverse transaction" });
    await userEvent.type(within(dialog).getByLabelText("Reason"), "wrong quantity");
    await userEvent.click(within(dialog).getByRole("button", { name: "Confirm reversal" }));

    await waitFor(() => expect(bodies).toEqual([{ reason: "wrong quantity" }]));
  });

  it("offers no Reverse on a reversed transaction or a reversing entry", async () => {
    server.use(http.get(`${API}/transactions`, () => HttpResponse.json([
      { ...f.transactions[2], id: "orig", reversed_by: "mirror" },
      { ...f.transactions[2], id: "mirror", reverses_txn_id: "orig", txn_type: "BUY" },
    ])));
    renderRoute("/transactions");

    const ledger = await screen.findByRole("table", { name: "Ledger" });
    expect(within(ledger).queryByRole("button", { name: "Reverse" })).not.toBeInTheDocument();
    expect(within(ledger).getByText("reversed")).toBeInTheDocument();
    expect(within(ledger).getByText("reversal")).toBeInTheDocument();
  });
});
```

If `userEvent.type` does not set a `type="date"` input's value in jsdom, switch those lines to `fireEvent.change(input, { target: { value: "2026-10-01" } })` and say so in your report.

Run → FAIL.

- [ ] **Step 4: Implement the dialogs and the page**

`NewTransactionDialog({ open, onClose })`:
- Holds `FormValues` state (start from `EMPTY_FORM`) and `errors`.
- Fields: `SelectField` "Type" (options `FORM_TYPES` with `txnTypeLabel`), `SelectField` "Account" (first option `{ value: "", label: "Choose…" }` then accounts by name), `SelectField` "Instrument" (same pattern with instruments), `TextField` "Trade date" (`type="date"`), then one `TextField` per `fieldsFor(type)` with `FIELD_LABELS[field]` as label and `inputMode="decimal"` (ratios: `inputMode="numeric"`), then `TextField` "Notes".
- On Save: `const errs = validate(values)`; if any, set them and stop (each field shows its error through `error=`); else `create.mutate(buildPayload(values), { onSuccess: () => { reset; onClose(); } })`.
- If `create.isError`, render `<p role="alert">{errorMessage(create.error)}</p>` above the buttons.
- Buttons: "Cancel" (`type="button"`, calls `onClose`), "Save" (`type="submit"`, disabled while pending). Wrap fields in a `<form onSubmit>` with `noValidate`.
- Changing the type keeps common fields and clears the errors.

`ReverseDialog({ txn, onClose })` (open when `txn` is non-null):
- Shows a one-line summary: date, type label, instrument name.
- `TextField` "Reason" (required; error "Required" when empty on submit).
- Button "Confirm reversal" → `reverse.mutate({ id: txn.id, reason }, { onSuccess: onClose })`; inline `role="alert"` on error.

`Transactions` page:
- `PageHeader` "Transactions" with a "New transaction" button (actions).
- Filters row: `SelectField` "Filter by account" (All + accounts), "Filter by instrument" (All + instruments), "Filter by type" (All + `FORM_TYPES` — plus any other type is not offered), `TextField` "From" and "To" (`type="date"`). Filter state → `useTransactions({ account_id, instrument_id, txn_type, from, to })` (empty strings are dropped by the client).
- Desktop `table` labelled "Ledger" (hidden below md) with columns Date, Type, Account, Instrument, Details, Amount, and a last cell holding either the badges or the Reverse button:
  - Details: `corporateActionText(...) ?? \`${formatQty(t.quantity)} @ ${formatINR(t.price)}\``; for DIVIDEND/INTEREST use `formatINR(t.gross_amount)`.
  - Amount: `formatINR(t.net_amount)`.
  - `t.reversed_by` → `<Badge tone="muted">reversed</Badge>`; `t.reverses_txn_id` → `<Badge tone="muted">reversal</Badge>`; otherwise a "Reverse" button.
  - Account/instrument names come from the accounts/instruments queries (fallback to the id while loading).
- Phone: a `ul` labelled "Ledger (phone)" (md:hidden) with the same information per item, including the Reverse button.
- Loading, error (with Retry) and empty ("No transactions match these filters") states.

Note: the phone list duplicates "Reverse" buttons in the DOM. The tests scope queries to the "Ledger" table, so they are unaffected; the jsdom environment does not apply `md:hidden`.

- [ ] **Step 5: Run, try it, commit**

Run: `npm run lint && npm run typecheck && npm test` → pass. In `make dev` (demo data), book a small BUY, see it in Holdings and on the Dashboard, then reverse it. Report what you saw. Stop the servers. (Reversal leaves both rows in the ledger by design.)

```bash
git add frontend
git commit -m "Build the transactions screen: filtered ledger, typed entry form and reversal

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 18: Accounts & instruments

**Files:**
- Create: `frontend/src/lib/enums.ts`, `frontend/src/pages/setup/AddAccountDialog.tsx`, `frontend/src/pages/setup/AddInstrumentDialog.tsx`
- Replace: `frontend/src/pages/Setup.tsx`
- Test: `frontend/tests/lib/enums.test.ts`, `frontend/tests/pages/setup.test.tsx`

**Interfaces:**
- Consumes: `useAccounts`, `useInstruments`, `useCreateAccount`, `useCreateInstrument` (Task 12); `AccountType`, `AssetClass`, `ValuationMethod`, `AccountCreate`, `InstrumentCreate` (Task 12); `Dialog`, `TextField`, `SelectField`, `Card`, `PageHeader` (Task 13); `assetClassLabel` (Task 11).
- Produces: `enums.ts`: `ACCOUNT_TYPES: readonly AccountType[]`, `ASSET_CLASSES: readonly AssetClass[]`, `VALUATION_METHODS: readonly ValuationMethod[]`, `EXCHANGES = ["", "NSE", "INDEX"] as const`.

Screen (`/setup`, title "Accounts & instruments"):
- "Accounts" card: table labelled "Accounts" (Name, Institution, Type, Status "Active"/"Closed") and an "Add account" button → dialog "Add account": "ID", "Name", "Institution", "Type" (select of `ACCOUNT_TYPES`), "Opened on" (date, optional). Payload: `{ id, name, institution, account_type, opened_on }` with `opened_on` omitted when empty.
- "Instruments" card: table labelled "Instruments" (Name linking to `/instruments/:id`, Asset class, Symbol, ISIN, Exchange, AMFI code — "—" for empty) and "Add instrument" → dialog "Add instrument": "ID", "Name", "Asset class", "Valuation method" (default `MARKET_PRICE`), "ISIN", "Symbol", "Exchange" (options: "" → "None", "NSE", "INDEX"), "AMFI scheme code". Hint under Symbol: "For an index, set Exchange to INDEX and Symbol to the NSE index name, e.g. Nifty 50." Payload: empty optional strings become `null`.
- Required fields (ID, Name, Institution for accounts; ID, Name for instruments) show "Required" without posting. Server errors (e.g. 409 duplicate) show inline as `role="alert"` in the dialog.

- [ ] **Step 1: Failing tests**

`frontend/tests/lib/enums.test.ts`:

```ts
import { describe, expect, it } from "vitest";
import spec from "../../src/api/openapi.json";
import { ACCOUNT_TYPES, ASSET_CLASSES, VALUATION_METHODS } from "../../src/lib/enums";

const enumOf = (name: "AccountType" | "AssetClass" | "ValuationMethod") =>
  [...(spec.components.schemas[name] as { enum: string[] }).enum].sort();

describe("enum lists match the API", () => {
  it.each([
    ["AccountType", ACCOUNT_TYPES],
    ["AssetClass", ASSET_CLASSES],
    ["ValuationMethod", VALUATION_METHODS],
  ] as const)("%s", (name, list) => {
    expect([...list].sort()).toEqual(enumOf(name));
  });
});
```

`frontend/tests/pages/setup.test.tsx`:

```tsx
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import * as f from "../msw/fixtures";
import { API } from "../msw/handlers";
import { server } from "../msw/server";
import { renderRoute } from "../render";

describe("Accounts & instruments", () => {
  it("lists both", async () => {
    renderRoute("/setup");

    expect(within(await screen.findByRole("table", { name: "Accounts" })).getByText("Kuvera")).toBeInTheDocument();
    const instruments = await screen.findByRole("table", { name: "Instruments" });
    expect(within(instruments).getByRole("link", { name: "Infosys" })).toHaveAttribute("href", "/instruments/INFY");
  });

  it("adds an account", async () => {
    const bodies: unknown[] = [];
    server.use(http.post(`${API}/accounts`, async ({ request }) => {
      bodies.push(await request.json());
      return HttpResponse.json(f.accounts[0], { status: 201 });
    }));
    renderRoute("/setup");

    await userEvent.click(await screen.findByRole("button", { name: "Add account" }));
    const dialog = screen.getByRole("dialog", { name: "Add account" });
    await userEvent.type(within(dialog).getByLabelText("ID"), "GROWW");
    await userEvent.type(within(dialog).getByLabelText("Name"), "Groww");
    await userEvent.type(within(dialog).getByLabelText("Institution"), "Groww");
    await userEvent.selectOptions(within(dialog).getByLabelText("Type"), "DEMAT");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    await waitFor(() => expect(bodies).toEqual([
      { id: "GROWW", name: "Groww", institution: "Groww", account_type: "DEMAT" },
    ]));
  });

  it("adds an index instrument with empty fields sent as null", async () => {
    const bodies: unknown[] = [];
    server.use(http.post(`${API}/instruments`, async ({ request }) => {
      bodies.push(await request.json());
      return HttpResponse.json(f.instruments[0], { status: 201 });
    }));
    renderRoute("/setup");

    await userEvent.click(await screen.findByRole("button", { name: "Add instrument" }));
    const dialog = screen.getByRole("dialog", { name: "Add instrument" });
    await userEvent.type(within(dialog).getByLabelText("ID"), "NIFTY50");
    await userEvent.type(within(dialog).getByLabelText("Name"), "Nifty 50");
    await userEvent.selectOptions(within(dialog).getByLabelText("Asset class"), "EQUITY");
    await userEvent.selectOptions(within(dialog).getByLabelText("Exchange"), "INDEX");
    await userEvent.type(within(dialog).getByLabelText("Symbol"), "Nifty 50");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    await waitFor(() => expect(bodies).toEqual([{
      id: "NIFTY50", name: "Nifty 50", asset_class: "EQUITY", valuation_method: "MARKET_PRICE",
      isin: null, symbol: "Nifty 50", exchange: "INDEX", amfi_scheme_code: null,
    }]));
  });

  it("shows a duplicate rejection inline", async () => {
    server.use(http.post(`${API}/accounts`, () =>
      HttpResponse.json({ detail: "account 'ZERODHA' already exists" }, { status: 409 })));
    renderRoute("/setup");

    await userEvent.click(await screen.findByRole("button", { name: "Add account" }));
    const dialog = screen.getByRole("dialog", { name: "Add account" });
    await userEvent.type(within(dialog).getByLabelText("ID"), "ZERODHA");
    await userEvent.type(within(dialog).getByLabelText("Name"), "Zerodha");
    await userEvent.type(within(dialog).getByLabelText("Institution"), "Zerodha");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent("already exists");
  });

  it("requires the identifying fields", async () => {
    renderRoute("/setup");
    await userEvent.click(await screen.findByRole("button", { name: "Add instrument" }));
    const dialog = screen.getByRole("dialog", { name: "Add instrument" });

    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    expect(within(dialog).getByLabelText("ID")).toHaveAccessibleDescription("Required");
    expect(within(dialog).getByLabelText("Name")).toHaveAccessibleDescription("Required");
  });
});
```

The account dialog's "Type" select must default to `DEMAT` (first in `ACCOUNT_TYPES`) and the instrument "Asset class" to `EQUITY`; check the real 409 detail text in `backend/src/ledger/api/routers/accounts.py` — the test only matches "already exists", so if the backend's wording differs, change the test's mocked detail, not the backend.

Run → FAIL.

- [ ] **Step 2: Implement**

`frontend/src/lib/enums.ts`:

```ts
import type { AccountType, AssetClass, ValuationMethod } from "../api/client";

// Kept equal to the API's enums by tests/lib/enums.test.ts.
export const ACCOUNT_TYPES: readonly AccountType[] =
  ["DEMAT", "SAVINGS", "FD", "PPF", "EPF", "NPS", "PROPERTY", "PHYSICAL", "RSU", "OTHER"];
export const ASSET_CLASSES: readonly AssetClass[] =
  ["EQUITY", "DEBT", "HYBRID", "GOLD", "REAL_ESTATE", "CASH", "ALTERNATIVE"];
export const VALUATION_METHODS: readonly ValuationMethod[] =
  ["MARKET_PRICE", "ACCRUAL", "NAV_STATEMENT", "MANUAL_MARK"];
export const EXCHANGES = ["", "NSE", "INDEX"] as const;
```

Implement the two dialogs and the page as specified above, following the `NewTransactionDialog` pattern from Task 17 (form state, `noValidate` form, inline field errors, inline `role="alert"` for server errors, close and reset on success). `resolveJsonModule` is already on, so the enum test can import `openapi.json`.

- [ ] **Step 3: Run and commit**

Run: `npm run lint && npm run typecheck && npm test` → pass.

```bash
git add frontend
git commit -m "Build the accounts and instruments screen

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 19: End-to-end tests on a dedicated database

**Files:**
- Create: `scripts/e2e_db.py`, `frontend/playwright.config.ts`, `frontend/e2e/ledger.spec.ts`, `frontend/e2e/phone.spec.ts`
- Test: `backend/tests/test_e2e_db_guard.py`

**Interfaces:**
- Consumes: `development_url` from `backend/tests/dbsafety.py`; `LedgerService`, `PriceRepository`, `ValuationService`; UI labels from Tasks 13, 14, 15, 17.
- Produces: `python scripts/e2e_db.py` (reset `ledger_e2e`), `python scripts/e2e_db.py serve <port>` (reset, then exec uvicorn on 127.0.0.1:<port> against it); `e2e_url(dev_url: str) -> str`; `assert_e2e_database(name: str | None) -> None`; `npm run e2e` / `make e2e`.

The e2e database is reset to a fixed fixture at the start of every run. It is guarded like `ledger_test`: the script refuses to touch any database whose name does not end in `_e2e`.

Fixture: account `ZERODHA` ("Zerodha"); instruments `INFY` ("Infosys", NSE, ISIN `INE009A01021`, EQUITY) and `TCS` ("Tata Consultancy Services", NSE, ISIN `INE467B01029`, EQUITY); one BUY of 10 INFY @ 1000.00 on 2026-09-01; prices: INFY 2026-09-01 1000.00, 2026-09-15 1040.00, 2026-10-06 1020.50; TCS 2026-09-01 2900.00, 2026-09-15 3000.00, 2026-10-06 3050.00; then the daily series rebuilt from 2026-09-01 to today. Net worth at any date from 2026-10-06 on: 10 × 1020.50 = ₹10,205.00.

- [ ] **Step 1: Guard test (backend)**

`backend/tests/test_e2e_db_guard.py`:

```python
import importlib.util
import pathlib

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "e2e_db.py"


def load():
    spec = importlib.util.spec_from_file_location("e2e_db", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_e2e_url_points_at_a_database_named_e2e():
    e2e = load()

    assert e2e.e2e_url("postgresql+psycopg://u:p@localhost:5432/ledger") == (
        "postgresql+psycopg://u:p@localhost:5432/ledger_e2e")
    assert e2e.e2e_url("postgresql+psycopg://u:p@h/ledger_e2e").endswith("/ledger_e2e")


@pytest.mark.parametrize("name", ["ledger", "ledger_test", None, ""])
def test_the_guard_refuses_any_other_database(name):
    with pytest.raises(RuntimeError, match="_e2e"):
        load().assert_e2e_database(name)
```

Loading the module must NOT import `ledger` or touch a database (all of that happens inside `main()`), so this test is safe in the suite.

- [ ] **Step 2: `scripts/e2e_db.py`**

```python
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
    "corporate_actions", "instruments", "accounts",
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
        os.execv(uvicorn, [uvicorn, "ledger.api.app:app", "--host", "127.0.0.1", "--port", port])


if __name__ == "__main__":
    main(sys.argv[1:])
```

Run `.venv/bin/pytest backend/tests/test_e2e_db_guard.py -q` → PASS, then `.venv/bin/python scripts/e2e_db.py` → `reset ledger_e2e`. Confirm the dev database is untouched: `.venv/bin/ledger positions` still shows the demo holdings.

- [ ] **Step 3: Playwright config and specs**

Check the browser: `cd frontend && npx playwright install --dry-run chromium` — if the required Chromium build is not in `~/Library/Caches/ms-playwright`, run `npx playwright install chromium` and note it in your report.

`frontend/playwright.config.ts`:

```ts
import { defineConfig, devices } from "@playwright/test";

// A separate API (8001) on the ledger_e2e database and a separate Vite (5174),
// so a running `make dev` is never touched.
export default defineConfig({
  testDir: "e2e",
  workers: 1,
  fullyParallel: false,
  use: { baseURL: "http://127.0.0.1:5174", trace: "retain-on-failure" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
  ],
  webServer: [
    {
      command: "../.venv/bin/python ../scripts/e2e_db.py serve 8001",
      url: "http://127.0.0.1:8001/health",
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: "npx vite --port 5174",
      url: "http://127.0.0.1:5174",
      env: { VITE_API_TARGET: "http://127.0.0.1:8001" },
      reuseExistingServer: false,
    },
  ],
});
```

`frontend/e2e/ledger.spec.ts`:

```ts
import { expect, test } from "@playwright/test";

test.skip(({ isMobile }) => isMobile, "the booking flow runs once, on desktop");

test("a buy shows in holdings and net worth, and reversing it removes it", async ({ page }) => {
  const primary = page.getByRole("navigation", { name: "Primary" });

  await page.goto("/");
  await expect(page.getByTestId("net-worth")).toHaveText("₹10,205.00");

  await primary.getByRole("link", { name: "Transactions" }).click();
  await page.getByRole("button", { name: "New transaction" }).click();
  const dialog = page.getByRole("dialog", { name: "New transaction" });
  await dialog.getByLabel("Type").selectOption("BUY");
  await dialog.getByLabel("Account").selectOption("ZERODHA");
  await dialog.getByLabel("Instrument").selectOption("TCS");
  await dialog.getByLabel("Trade date").fill("2026-09-15");
  await dialog.getByLabel("Quantity").fill("5");
  await dialog.getByLabel("Price").fill("3000");
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(dialog).toBeHidden();

  await primary.getByRole("link", { name: "Holdings" }).click();
  await expect(page.getByRole("link", { name: "Tata Consultancy Services" })).toBeVisible();

  await primary.getByRole("link", { name: "Dashboard" }).click();
  await expect(page.getByTestId("net-worth")).toHaveText("₹25,455.00");   // + 5 x 3050.00

  await primary.getByRole("link", { name: "Transactions" }).click();
  const ledger = page.getByRole("table", { name: "Ledger" });
  await ledger.getByRole("row", { name: /Tata Consultancy Services/ })
    .getByRole("button", { name: "Reverse" }).click();
  const reverse = page.getByRole("dialog", { name: "Reverse transaction" });
  await reverse.getByLabel("Reason").fill("e2e test");
  await reverse.getByRole("button", { name: "Confirm reversal" }).click();
  await expect(reverse).toBeHidden();

  await primary.getByRole("link", { name: "Holdings" }).click();
  await expect(page.getByRole("link", { name: "Infosys" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Tata Consultancy Services" })).toHaveCount(0);

  await primary.getByRole("link", { name: "Dashboard" }).click();
  await expect(page.getByTestId("net-worth")).toHaveText("₹10,205.00");
});
```

`frontend/e2e/phone.spec.ts`:

```ts
import { expect, test } from "@playwright/test";

test.skip(({ isMobile }) => !isMobile, "phone layout only");

test("the phone layout uses a bottom tab bar and stacked holdings", async ({ page }) => {
  await page.goto("/holdings");

  await expect(page.getByRole("navigation", { name: "Primary (mobile)" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Primary" })).toBeHidden();
  await expect(page.getByRole("list", { name: "Equity holdings (phone)" })).toBeVisible();
  await expect(page.getByRole("table", { name: "Equity holdings" })).toBeHidden();

  await page.getByRole("navigation", { name: "Primary (mobile)" }).getByRole("link", { name: "Dashboard" }).click();
  await expect(page.getByTestId("net-worth")).toBeVisible();
});
```

`page.getByRole("navigation", { name: "Primary" })` uses substring matching by default and would also match "Primary (mobile)"; if Playwright reports a strict-mode violation, add `exact: true` to every `{ name: "Primary" }` lookup.

- [ ] **Step 4: Run**

Make sure nothing listens on 8001/5174 (`lsof -i :8001 -i :5174`). Run `make e2e`. Expected: 2 passed, 2 skipped (each spec skips on the other project). Fix any label mismatch by changing the TEST only if the label in the spec above differs from the interface contracts in Tasks 13–17; otherwise fix the UI. Report the Playwright summary line.

Run `.venv/bin/pytest` and `make test-frontend` → green.

- [ ] **Step 5: Commit**

```bash
git add scripts/e2e_db.py frontend/playwright.config.ts frontend/e2e backend/tests/test_e2e_db_guard.py
git commit -m "Add end-to-end tests on a dedicated, guarded database

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 20: README, demo refresh and full verification

**Files:**
- Modify: `README.md`

- [ ] **Step 1: README**

Update `README.md`:
- "Start from cold": replace the manual uvicorn line with `make dev` (it starts Colima if needed, the database, migrations, the API and the web UI) and say to open `http://127.0.0.1:5173` for the app and `http://127.0.0.1:8000/docs` for the API. Keep the seed and `ledger prices fetch` lines, and add `.venv/bin/ledger valuations rebuild` after the fetch.
- A new "The web app" section: one short paragraph per screen (Dashboard, Holdings, Instrument, Transactions, Accounts & instruments), stating what each shows; that the app is bound to 127.0.0.1 with no login until Phase 5; that money is never converted to a floating-point number in the browser.
- "Tests": `make test` (backend + frontend lint, typecheck and unit tests), `make e2e` (Playwright against `ledger_e2e`, reset each run), `make openapi` (after any API change; a backend test fails until it is run).
- Endpoints list: add `GET /portfolio/summary`, `GET /holdings`, `GET /lots`, `POST /prices/fetch`, and the new `/transactions` filters.
- Fix the parked figure: search for `157575.00` and change it to `162172.50` (the gross amount of the demo's real Infosys purchase, 150 × 1081.15).
- Mention the ex-date rule in the market-prices section: a price carried across a split or bonus ex-date is scaled for the valuation and flagged "adjusted"; the stored price is never changed.

Verify each command you document actually works as written.

- [ ] **Step 2: Full verification**

```bash
.venv/bin/pytest
make test-frontend
make e2e
```

All green. Then re-seed the demo and look at it end to end:

```bash
.venv/bin/python scripts/seed_demo.py
.venv/bin/ledger prices backfill --from 2026-09-01
.venv/bin/ledger valuations rebuild
.venv/bin/ledger positions
```

`ledger positions` must show three holdings and no `ADJUSTED` flag on today's date (the bonuses are long past). Paste the outputs.

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "Document the web app, the make targets and the ex-date rule

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

**── Milestone M5 gate: Opus review + mutation eval of Tasks 16–20, then the final whole-branch Opus review ──**
