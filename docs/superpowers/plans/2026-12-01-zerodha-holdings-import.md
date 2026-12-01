# Zerodha Holdings Import Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upload Zerodha Console's Holdings report in the app and book each holding as an opening position, with preview, commit and undo.

**Architecture:** A pure reader turns the `.xlsx` into a `HoldingsSnapshot`; a planner checks it against the DB and decides instruments, blockers and warnings; a service commits the plan (or undoes a batch) in one DB transaction. A FastAPI router exposes preview/commit/list/undo; a React Import page drives it. After commit, a background thread backfills prices for created instruments.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16, openpyxl (new), React + TanStack Query, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-01-zerodha-holdings-import-design.md`

## Global Constraints

- The ledger is append-only: never UPDATE/DELETE `transactions`; undo is `LedgerService.reverse()`.
- `Decimal` end to end; no float columns (`backend/tests/test_no_float_columns.py` must pass). Quantities quantised to 4 dp (`Quantity = Numeric(20, 4)`), prices to 4 dp.
- Every write path takes `lock_ledger_writes(session)` and runs `ValuationService(session).refresh_from(start, today)` in the same DB transaction before commit.
- Opening positions are `TxnType.BUY`, `source=TxnSource.IMPORT`, fees and taxes 0, notes `"Opening balance from Zerodha holdings as on <YYYY-MM-DD>"`.
- `external_ref` = `"zerodha-holdings:<client_id>:<as_of>:<ISIN>"`; after an undo, re-imports append `~2`, `~3`, ….
- The owner's real report never enters the repo; fixtures are generated with made-up holdings.
- New dependency `openpyxl` goes in `pyproject.toml` dependencies and `constraints.txt` (pinned), and must survive `make app` (PyInstaller + smoke test).
- Run `make openapi` after API changes; `make test` and `make e2e` green at the end.

## Review Focus

1. **A report whose header row moved** (Zerodha adds a summary line) — reader finds the header by the `Symbol` cell, not row 23. Test in Task 1.
2. **A Mutual Funds sheet with no data rows** (equity-only account) — reader returns no fund rows, planner never calls the AMFI lookup. Tests in Tasks 1 and 3.
3. **Average prices stored as binary floats** (`1551.9500000000001`) — booked as `1551.9500`. Test in Task 1.
4. **Committing twice by double-clicking** — the second commit is refused as "account not empty", not booked twice. Test in Task 5.
5. **Undo after the owner has booked a sale by hand** — refused with a message, nothing reversed. Test in Task 5.

---

## File Structure

- `backend/src/ledger/importing/__init__.py` — package.
- `backend/src/ledger/importing/zerodha_holdings.py` — reader: bytes → `HoldingsSnapshot`.
- `backend/src/ledger/importing/holdings_plan.py` — planner: snapshot + DB → `HoldingsPlan`.
- `backend/src/ledger/importing/holdings_service.py` — commit and undo.
- `backend/src/ledger/importing/import_prices.py` — post-commit background backfill.
- `backend/src/ledger/models/import_batch.py` — `ImportBatch` model.
- `backend/alembic/versions/f5e4a6b7c8d9_import_batches.py` — migration.
- `backend/src/ledger/pricing/amfi.py` — add ISIN → scheme index.
- `backend/src/ledger/services/ledger_service.py` — `book(import_batch_id=…)`.
- `backend/src/ledger/services/pricing.py` — `backfill(instrument_ids=…)`.
- `backend/src/ledger/repositories/transactions.py` — live-transaction and ref helpers.
- `backend/src/ledger/api/routers/imports.py`, `backend/src/ledger/api/schemas.py`, `backend/src/ledger/api/app.py`.
- `backend/tests/importing/holdings_fixture.py` — builds report `.xlsx` bytes for tests.
- `scripts/make_holdings_fixture.py` — writes `frontend/e2e/fixtures/holdings-sample.xlsx`.
- `frontend/src/pages/Import.tsx`, `frontend/src/pages/import/*`, `frontend/src/api/{client,queries}.ts`, `frontend/src/router.tsx`, `frontend/src/pages/Transactions.tsx`, `frontend/e2e/import.spec.ts`.

---

### Task 1: Read the holdings report

**Files:**
- Modify: `pyproject.toml` (add `"openpyxl>=3.1"` to `dependencies`), `constraints.txt` (pin the version `pip` resolves)
- Create: `backend/src/ledger/importing/__init__.py`, `backend/src/ledger/importing/zerodha_holdings.py`
- Create: `backend/tests/importing/__init__.py`, `backend/tests/importing/holdings_fixture.py`, `backend/tests/importing/test_zerodha_holdings.py`

**Interfaces:**
- Produces:
  ```python
  Sheet = Literal["equity", "mf"]

  @dataclass(frozen=True)
  class HoldingRow:
      sheet: Sheet
      row_number: int              # 1-based Excel row
      symbol: str                  # equity symbol, or fund scheme name
      isin: str
      category: str                # equity "Sector"; fund "Instrument Type"
      quantity: Decimal            # Quantity Available, 4 dp
      average_price: Decimal       # 4 dp
      long_term_quantity: Decimal | None   # equity only
      flags: tuple[str, ...]       # e.g. ("check this quantity",)

  @dataclass(frozen=True)
  class SkippedRow:
      sheet: Sheet; row_number: int; symbol: str; reason: str

  @dataclass(frozen=True)
  class HoldingsSnapshot:
      client_id: str
      as_of: date
      rows: tuple[HoldingRow, ...]
      skipped: tuple[SkippedRow, ...]
      reported_invested: dict[Sheet, Decimal]   # each sheet's "Invested Value"

  class NotAHoldingsReport(ValueError): ...

  def read_holdings(data: bytes) -> HoldingsSnapshot
  ```
- Test helper: `build_holdings_xlsx(equity: list[dict], funds: list[dict], *, as_of="2026-12-01", client_id="AB1234", header_row=23) -> bytes` writes sheets `Equity`, `Mutual Funds`, `Combined` with the spec §4.1 layout (client id row 7 col B/C, title row 11, summary rows 13–18 including `Invested Value` = sum of qty × avg, header at `header_row` from column B). Row dicts use the spec's header names as keys; missing numeric keys default to 0.

- [ ] **Step 1: Add openpyxl** — add to `pyproject.toml`, `.venv/bin/pip install -c constraints.txt -e '.[dev,desktop]'` after pinning the resolved version in `constraints.txt`. Expected: `.venv/bin/python -c "import openpyxl"` exits 0.

- [ ] **Step 2: Write the fixture helper and the failing tests** in `test_zerodha_holdings.py`:

```python
EQ_ROW = {"Symbol": "INFY", "ISIN": "INE009A01021", "Sector": "IT",
          "Quantity Available": 10, "Quantity Long Term": 6, "Average Price": 1450.5}

def test_reads_equity_and_fund_rows():
    data = build_holdings_xlsx(
        equity=[{"Symbol": "INFY", "ISIN": "INE009A01021", "Sector": "IT",
                 "Quantity Available": 10, "Quantity Long Term": 6, "Average Price": 1450.5}],
        funds=[{"Symbol": "Parag Parikh Flexi Cap Fund - Direct Plan", "ISIN": "INF879O01027",
                "Instrument Type": "Equity - Flexi Cap", "Quantity Available": 12.345,
                "Average Price": 80.1234}])
    snap = read_holdings(data)
    assert snap.client_id == "AB1234" and snap.as_of == date(2026, 12, 1)
    eq, mf = snap.rows
    assert (eq.sheet, eq.isin, eq.quantity, eq.average_price, eq.long_term_quantity) == \
        ("equity", "INE009A01021", Decimal("10.0000"), Decimal("1450.5000"), Decimal("6.0000"))
    assert (mf.sheet, mf.quantity, mf.long_term_quantity, mf.category) == \
        ("mf", Decimal("12.3450"), None, "Equity - Flexi Cap")
    assert snap.reported_invested["equity"] == Decimal("14505.00")

def test_float_artefacts_are_quantised():           # Review Focus 3
    data = build_holdings_xlsx(equity=[EQ_ROW | {"Average Price": 1551.9500000000001}], funds=[])
    assert read_holdings(data).rows[0].average_price == Decimal("1551.9500")

def test_header_found_when_shifted():                # Review Focus 1
    assert len(read_holdings(build_holdings_xlsx(equity=[EQ_ROW], funds=[], header_row=25)).rows) == 1

def test_empty_fund_sheet_gives_no_fund_rows():      # Review Focus 2
    assert {r.sheet for r in read_holdings(build_holdings_xlsx(equity=[EQ_ROW], funds=[])).rows} == {"equity"}

def test_zero_quantity_is_skipped_with_reason(): ...  # reason == "quantity is 0"
def test_pledged_or_discrepant_is_flagged(): ...      # flags == ("check this quantity",)
def test_missing_column_rejects_file(): ...           # NotAHoldingsReport, message names "Average Price"
def test_sheets_with_different_dates_rejected(): ...  # NotAHoldingsReport
def test_not_an_xlsx_rejected(): ...                  # read_holdings(b"symbol,isin\n") raises NotAHoldingsReport
```

- [ ] **Step 3: Run** `.venv/bin/pytest backend/tests/importing/test_zerodha_holdings.py -v`. Expected: FAIL (module not found).

- [ ] **Step 4: Implement `read_holdings`** with `openpyxl.load_workbook(BytesIO(data), read_only=True, data_only=True)`. Find the header as the first row whose first non-empty cell is `Symbol`; read data rows until the first row with an empty `Symbol`. Numbers: `Decimal(str(value)).quantize(Decimal("0.0001"))`. `as_of` from the regex `as on (\d{4}-\d{2}-\d{2})` in any cell above the header; `client_id` from the cell right of `Client ID`. Ignore the `Combined` sheet. Any `zipfile.BadZipFile`/`InvalidFileException` becomes `NotAHoldingsReport("not a Zerodha holdings report (.xlsx)")`.

- [ ] **Step 5: Run** the tests. Expected: PASS.

- [ ] **Step 6: Commit** — `git commit -m "Read Zerodha's holdings report into a snapshot"`.

---

### Task 2: Look up a fund's scheme by ISIN

**Files:**
- Modify: `backend/src/ledger/pricing/amfi.py`
- Test: `backend/tests/pricing/test_funds.py` (extend; reuse the NAVAll sample in `backend/tests/pricing/samples.py`)

**Interfaces:**
- Produces:
  ```python
  @dataclass(frozen=True)
  class SchemeInfo:
      code: str          # AMFI scheme code
      name: str          # scheme name from NAVAll
  def parse_navall_isins(text: str) -> dict[str, SchemeInfo]   # keyed by every ISIN on the row
  # on AmfiNavAdapter:
  def fetch_isin_index(self) -> dict[str, SchemeInfo]           # raises PriceSourceError like fetch_latest
  ```

- [ ] **Step 1: Failing tests** — `parse_navall_isins(SAMPLE)` maps both the growth ISIN and the reinvestment ISIN of one sample row to the same `SchemeInfo(code, name)`; a `-` or blank ISIN field is not a key; header and category lines are skipped. Use the field positions the existing sample proves (ISIN columns 1 and 2, name column 3; confirm against `samples.py` before writing assertions).
- [ ] **Step 2: Run** `.venv/bin/pytest backend/tests/pricing/test_funds.py -v` — FAIL.
- [ ] **Step 3: Implement** both functions; `fetch_isin_index` shares the HTTP/decoding path of `fetch_latest` (extract a private `_download()`).
- [ ] **Step 4: Run** — PASS. Existing pricing tests still pass.
- [ ] **Step 5: Commit** — `git commit -m "Index AMFI schemes by ISIN"`.

---

### Task 3: Import batches table and booking with a batch id

**Files:**
- Create: `backend/src/ledger/models/import_batch.py`, `backend/alembic/versions/f5e4a6b7c8d9_import_batches.py` (`down_revision = "e4c3f5a6b7d8"`)
- Modify: `backend/src/ledger/models/__init__.py`, `backend/src/ledger/services/ledger_service.py`, `backend/src/ledger/repositories/transactions.py`, `backend/tests/conftest.py` (add `"import_batches"` to `TABLES`)
- Test: `backend/tests/test_schema.py` (extend), `backend/tests/services/test_ledger_service.py` (extend), `backend/tests/repositories/test_transactions.py` (extend)

**Interfaces:**
- Produces:
  ```python
  class ImportBatch(Base):  # __tablename__ = "import_batches"
      id: str (36, pk); source: str (40); account_id: FK accounts.id; client_id: str (40)
      as_of: date; file_name: str (255); committed_at: datetime tz (server_default now())
      undone_at: datetime tz | None; rows: JSONB   # snapshot rows, Decimals as strings
  # LedgerService.book(..., import_batch_id: str | None = None) -> Transaction
  # TransactionRepository:
  def live_in_account(self, account_id: str) -> list[Transaction]
      # rows in the account that are not reversals and have not been reversed
  def live_in_batch(self, batch_id: str) -> list[Transaction]   # same filter, by import_batch_id
  def free_external_ref(self, base: str) -> str
      # base if unused, else first of base~2, base~3, … that is unused
  ```
- Index: `ix_import_batches_client_live` on `(client_id)` where `undone_at IS NULL`.

- [ ] **Step 1: Failing tests** — `book(..., import_batch_id="B1")` stores it; `live_in_account` excludes a reversed BUY and its mirror but includes an untouched one; `free_external_ref("x")` → `"x"`, then `"x~2"` after `x` exists, then `"x~3"`; `import_batches` exists after `alembic upgrade head` and has no float columns.
- [ ] **Step 2: Run** `.venv/bin/pytest backend/tests/services/test_ledger_service.py backend/tests/repositories/test_transactions.py backend/tests/test_schema.py -v` — FAIL.
- [ ] **Step 3: Implement** model, migration (upgrade and downgrade), `book` parameter, repository methods.
- [ ] **Step 4: Run** `make test-backend` — PASS.
- [ ] **Step 5: Commit** — `git commit -m "Add import batches and book transactions into one"`.

---

### Task 4: Plan a holdings import

**Files:**
- Create: `backend/src/ledger/importing/holdings_plan.py`
- Test: `backend/tests/importing/test_holdings_plan.py`

**Interfaces:**
- Consumes: `HoldingsSnapshot`, `HoldingRow` (Task 1); `SchemeInfo` (Task 2); `TransactionRepository.live_in_account`, `ImportBatch` (Task 3); `InstrumentRepository.by_isin`.
- Produces:
  ```python
  SchemeLookup = Callable[[], dict[str, SchemeInfo]]
  class SchemeIndexUnavailable(RuntimeError): ...

  @dataclass(frozen=True)
  class NewInstrument:
      isin: str; name: str; symbol: str | None; exchange: str | None
      amfi_scheme_code: str | None; asset_class: AssetClass; flags: tuple[str, ...]

  @dataclass(frozen=True)
  class PlannedHolding:
      row: HoldingRow
      instrument_id: str | None     # existing instrument; None → created from new_instruments[row.isin]
      cost: Decimal                 # money(quantity * average_price)

  @dataclass(frozen=True)
  class HoldingsPlan:
      snapshot: HoldingsSnapshot; account_id: str
      holdings: tuple[PlannedHolding, ...]
      new_instruments: dict[str, NewInstrument]     # by ISIN
      blocking: tuple[str, ...]; warnings: tuple[str, ...]
      totals: dict[Sheet, Decimal]

  def plan_holdings_import(session: Session, snapshot: HoldingsSnapshot, account_id: str, *,
                           today: date, scheme_lookup: SchemeLookup,
                           asset_classes: Mapping[str, AssetClass] = {}) -> HoldingsPlan
  ```
- Rules (exact copy for messages):
  - Equity new instrument: `symbol=row.symbol, exchange="NSE", name=row.symbol, asset_class=EQUITY`.
  - Fund new instrument: `scheme_lookup()` called once, only if some fund ISIN has no instrument; exception → `SchemeIndexUnavailable("Could not reach AMFI to identify your funds. Try again when online.")`. Found → `name=info.name, amfi_scheme_code=info.code, symbol=None, exchange=None`. Not found → `name=row.symbol`, no code, flag `"no price source"`. Asset class from `row.category` prefix before `" - "`: `Equity`→EQUITY, `Debt`→DEBT, `Hybrid`→HYBRID, else EQUITY with flag `"check asset class"`.
  - `asset_classes[isin]` overrides any new instrument's class (and clears the "check asset class" flag). Ignored for existing instruments.
  - Blocking: account not found or not `DEMAT` → `"Choose a demat account."`; `live_in_account` non-empty → `"This account already has transactions. Holdings can only be imported into an empty account."`; a batch with same `client_id` and `undone_at IS NULL` in another account → `"Holdings for Zerodha client <id> are already imported into <account name>."`; `as_of > today` → `"The statement date <as_of> is in the future."`.
  - Warnings: `(today - as_of).days > 7` → `"This report is from <as_of>. Export a fresh one for an accurate starting point."`; per sheet, `abs(totals[s] - reported_invested[s]) > Decimal("1.00")` → `"<Equity|Mutual fund> cost adds up to ₹<x>, but the report says ₹<y>."`.

- [ ] **Step 1: Failing tests** (use the `seeded` fixture's `ACC1` DEMAT and `HDFCBANK` instrument; `scheme_lookup` is a fake):
  - existing ISIN reused (`instrument_id == "HDFCBANK"`, not in `new_instruments`);
  - new equity created with the rules above;
  - fund found in lookup; fund missing → `"no price source"`; `Others - Index Funds/ETFs` → EQUITY + `"check asset class"`; override to `GOLD` clears the flag;
  - equity-only snapshot never calls `scheme_lookup` (fake raises if called) — Review Focus 2;
  - lookup raising → `SchemeIndexUnavailable`;
  - each blocking rule, each warning, exact messages;
  - `totals["equity"]` equals the sum of `cost`.
- [ ] **Step 2: Run** `.venv/bin/pytest backend/tests/importing/test_holdings_plan.py -v` — FAIL.
- [ ] **Step 3: Implement** `plan_holdings_import`. It only reads.
- [ ] **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** — `git commit -m "Plan a holdings import: instruments, blockers, warnings"`.

---

### Task 5: Commit and undo

**Files:**
- Create: `backend/src/ledger/importing/holdings_service.py`
- Test: `backend/tests/importing/test_holdings_service.py`

**Interfaces:**
- Consumes: `HoldingsPlan`, `plan_holdings_import` (Task 4); `ImportBatch`, `book(import_batch_id=)`, `free_external_ref`, `live_in_account`, `live_in_batch` (Task 3).
- Produces:
  ```python
  class ImportBlocked(Exception): messages: tuple[str, ...]
  class ImportNotFound(Exception): ...
  class UndoBlocked(Exception): ...

  @dataclass(frozen=True)
  class CommitResult:
      batch: ImportBatch
      created_instrument_ids: tuple[str, ...]

  def commit_holdings_import(session: Session, snapshot: HoldingsSnapshot, account_id: str, *,
                             file_name: str, today: date, scheme_lookup: SchemeLookup,
                             asset_classes: Mapping[str, AssetClass] = {}) -> CommitResult
  def undo_import(session: Session, batch_id: str, *, today: date) -> ImportBatch
  ```
- Commit: `lock_ledger_writes`; re-run `plan_holdings_import` (so the empty-account check happens under the lock); `blocking` → `ImportBlocked`; create instruments (`id = str(uuid4())`, `valuation_method=MARKET_PRICE`, `currency="INR"`); create the batch (`source="zerodha_holdings"`, `rows` = snapshot rows as JSON with Decimals as strings, including `long_term_quantity`); book one BUY per holding per Global Constraints with `external_ref=repo.free_external_ref(base)`; `ValuationService(session).refresh_from(as_of, today)`; `session.commit()`. Any exception → `session.rollback()` and re-raise.
- Undo: `lock_ledger_writes`; batch missing → `ImportNotFound`; already undone → `UndoBlocked("This import was already undone.")`; any `live_in_account(batch.account_id)` row whose `import_batch_id != batch.id` → `UndoBlocked("Reverse the transactions entered after this import first.")`; reverse each `live_in_batch` row with reason `f"undo import {batch.id}"`; set `undone_at`; `refresh_from(batch.as_of, today)`; commit.

- [ ] **Step 1: Failing tests:**
  - commit books one BUY per holding with the exact notes, `source="IMPORT"`, `import_batch_id`, `external_ref`; holdings for the account match quantities and cost; batch row stores `long_term_quantity` as a string;
  - second commit of the same snapshot → `ImportBlocked` with the "already has transactions" message, ledger unchanged — Review Focus 4;
  - failure mid-commit (monkeypatch `LedgerService.book` to raise on the 2nd call) → no instruments, batch or transactions left;
  - undo reverses all rows, sets `undone_at`, account has no live rows; re-commit afterwards books refs ending `~2`;
  - undo with a later manual SELL in the account → `UndoBlocked`, nothing reversed — Review Focus 5;
  - second undo → `UndoBlocked`.
- [ ] **Step 2: Run** `.venv/bin/pytest backend/tests/importing/test_holdings_service.py -v` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** — PASS; `make test-backend` PASS.
- [ ] **Step 5: Commit** — `git commit -m "Commit and undo a holdings import"`.

---

### Task 6: Backfill prices for created instruments

**Files:**
- Modify: `backend/src/ledger/services/pricing.py`, `backend/src/ledger/config.py`
- Create: `backend/src/ledger/importing/import_prices.py`
- Test: `backend/tests/services/test_pricing.py` (extend), `backend/tests/importing/test_import_prices.py`

**Interfaces:**
- Produces:
  ```python
  # PriceService
  def backfill(self, start: date, end: date, force: bool = False,
               instrument_ids: Collection[str] | None = None) -> FetchReport
      # None = all instruments, as today; otherwise _begin routes only these ids
  # config.Settings
  import_backfill: bool = True      # env LEDGER_IMPORT_BACKFILL
  # import_prices.py
  def start_import_backfill(instrument_ids: Collection[str], start: date, today: date) -> threading.Thread | None
      # None when instrument_ids is empty or settings.import_backfill is False.
      # Daemon thread: REFRESH_STATE.begin(); SessionLocal + make_client(); build_price_service(...).backfill(start, today, instrument_ids=ids);
      # then lock_ledger_writes + ValuationService.refresh_from(start, today) + commit; REFRESH_STATE.end(report).
      # Never raises; failures go to REFRESH_STATE as in startup_fetch.
  ```
- [ ] **Step 1: Failing tests** — `backfill(..., instrument_ids={"A"})` with fake adapters asks only for `A`; `start_import_backfill([], …)` returns None; with `import_backfill=False` returns None; with a fake service (monkeypatch `build_price_service` on the module) the thread runs backfill with the given ids and ends `REFRESH_STATE` not running.
- [ ] **Step 2: Run** `.venv/bin/pytest backend/tests/services/test_pricing.py backend/tests/importing/test_import_prices.py -v` — FAIL.
- [ ] **Step 3: Implement**, following `desktop/startup_fetch.py`'s structure.
- [ ] **Step 4: Run** — PASS.
- [ ] **Step 5: Commit** — `git commit -m "Backfill prices for instruments an import created"`.

---

### Task 7: Imports API

**Files:**
- Create: `backend/src/ledger/api/routers/imports.py`
- Modify: `backend/src/ledger/api/schemas.py`, `backend/src/ledger/api/app.py` (register router), `backend/src/ledger/api/deps.py` (add `get_scheme_lookup`)
- Test: `backend/tests/api/test_imports_api.py`; regenerate `frontend/src/api/openapi.json` + `schema.d.ts` via `make openapi`

**Interfaces:**
- Consumes: Tasks 1, 4, 5, 6.
- Produces (all under the API prefix):
  - `POST /imports/zerodha-holdings/preview` body `HoldingsUpload {account_id: str, file_name: str, content_base64: str, asset_classes: dict[str, AssetClass] = {}}` → `HoldingsPreviewOut {client_id, as_of, holdings: list[PlannedHoldingOut], new_instruments: list[NewInstrumentOut], skipped: list[SkippedRowOut], blocking: list[str], warnings: list[str], totals: dict[str, MoneyStr]}`. Decimals as JSON strings, as other routes do.
  - `POST /imports/zerodha-holdings/commit` same body → 201 `ImportBatchOut {id, source, account_id, client_id, as_of, file_name, committed_at, undone_at, transaction_count}`; then `start_import_backfill(created_instrument_ids, as_of, today)`.
  - `GET /imports` → `list[ImportBatchOut]`, newest first.
  - `POST /imports/{id}/undo` → `ImportBatchOut`.
  - `get_scheme_lookup()` → callable using `make_client()` + `AmfiNavAdapter.fetch_isin_index`; overridable in tests.
- Errors: `NotAHoldingsReport` and bad base64 → 400 with its message; `SchemeIndexUnavailable` → 502 with its message; `ImportBlocked` → 409 with the messages joined by `" "`; `ImportNotFound` → 404; `UndoBlocked` → 409; `InsufficientQuantity` during undo → 422.

- [ ] **Step 1: Failing tests** (TestClient with `app.dependency_overrides[get_scheme_lookup]` and `get_today` pinned to 2026-12-01; monkeypatch `start_import_backfill` to record calls): preview returns holdings and writes nothing; commit returns 201 and `transaction_count`; `GET /transactions` shows the BUYs; commit again → 409; undo → 200 then 409; garbage file → 400; lookup failure → 502; backfill started with created ids only.
- [ ] **Step 2: Run** `.venv/bin/pytest backend/tests/api/test_imports_api.py -v` — FAIL.
- [ ] **Step 3: Implement**; run `make openapi`.
- [ ] **Step 4: Run** `make test-backend` — PASS (includes the OpenAPI snapshot test).
- [ ] **Step 5: Commit** — `git commit -m "Expose holdings import over the API"`.

---

### Task 8: Import page

**Files:**
- Create: `frontend/src/pages/Import.tsx`, `frontend/src/pages/import/HoldingsPreview.tsx`, `frontend/src/pages/import/PastImports.tsx`, `frontend/e2e/import.spec.ts`, `scripts/make_holdings_fixture.py`, `frontend/e2e/fixtures/holdings-sample.xlsx` (generated)
- Modify: `frontend/src/api/client.ts`, `frontend/src/api/queries.ts`, `frontend/src/router.tsx` (route `import`), `frontend/src/pages/Transactions.tsx` (an "Import" link-button beside "New transaction"), `scripts/e2e_db.py` (add an empty DEMAT account `id="KITE", name="Kite (empty)"`; serve with `LEDGER_IMPORT_BACKFILL=false`)
- Test: component tests beside existing ones (`npm test`), `frontend/e2e/import.spec.ts`

**Interfaces:**
- Consumes: Task 7 endpoints and generated types.
- Produces: `api.previewHoldings(body)`, `api.commitHoldings(body)`, `api.imports()`, `api.undoImport(id)`; hooks `usePreviewHoldings()`, `useCommitHoldings()` (invalidates ledger queries like `useCreateTransaction`), `useImports()`, `useUndoImport()`.
- Page flow (one page, `/import`, heading "Import holdings"): select "Account" (DEMAT accounts only) → file input "Holdings report (.xlsx)" → the page reads the file as base64 and calls preview → `HoldingsPreview` shows statement date, client id, a table "Holdings" (name, ISIN, quantity, average price, cost, "New"/"Existing"), new instruments with an "Asset class" select each (changing one re-runs preview with `asset_classes`), skipped/flagged rows, warnings (amber), blocking messages (red, and the "Import" button disabled) → "Import" commits → success state "Imported N holdings" with a link to Holdings. `PastImports` lists batches (date, account, file, status) with an "Undo" button that confirms in a `Dialog` and shows the 409 message on refusal.
- `scripts/make_holdings_fixture.py` writes the e2e file with `build_holdings_xlsx` from `backend/tests/importing/holdings_fixture.py`: two made-up equities (one ISIN matching an instrument the e2e seed already has, one new) and an empty fund sheet, `as_of` = the e2e's pinned date if any, else today's date at generation (the >7-day warning is acceptable in e2e).

- [ ] **Step 1: Failing component test** — `HoldingsPreview` with a blocking message disables "Import"; with warnings only, "Import" is enabled.
- [ ] **Step 2: Failing e2e** `import.spec.ts` (desktop only, like `ledger.spec.ts`): Transactions → "Import" → choose "Kite (empty)" → set input file `e2e/fixtures/holdings-sample.xlsx` → table "Holdings" has 2 rows → "Import" → "Imported 2 holdings" → Holdings page shows the new equity → back to Import → "Undo" → confirm → status "Undone".
- [ ] **Step 3: Run** `cd frontend && npm test` and `make e2e` — FAIL.
- [ ] **Step 4: Implement** the API client, hooks, page and components with existing `Card`, `Dialog`, `Field`, `States`, `PageHeader`.
- [ ] **Step 5: Run** `make test-frontend` and `make e2e` — PASS, including the existing `ledger.spec.ts` and `phone.spec.ts` with the extra seed account.
- [ ] **Step 6: Commit** — `git commit -m "Import page for Zerodha holdings"`.

---

### Task 9: Bundle and docs

**Files:**
- Modify: `README.md` (a short "Import your Zerodha holdings" section under running it, and remove nothing from "Known gaps"), `desktop/ledger-desktop.spec` only if PyInstaller misses openpyxl
- Test: `make app`

- [ ] **Step 1: Run** `LEDGER_INSTALL=0 make app`. Expected: `smoke: ok`, both `ok: ... app seal valid` lines. If the sidecar fails to import openpyxl, add it to `hiddenimports` in `desktop/ledger-desktop.spec` and rerun.
- [ ] **Step 2: Write the README section**: export from Console (Portfolio → Holdings → Download), Transactions → Import, the empty-account rule, undo, and that holdings start on the statement date (holding periods begin there).
- [ ] **Step 3: Run** `make test` and `make e2e` — PASS.
- [ ] **Step 4: Commit** — `git commit -m "Document the holdings import; bundle openpyxl"`.
