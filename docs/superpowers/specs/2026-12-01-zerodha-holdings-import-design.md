# Zerodha holdings import — Design

Status: draft for approval, 2026-12-01.

## 1. Intent

The owner wants the ledger to reflect what their Zerodha account holds today,
without typing each holding in. Past trades are deliberately left out: the ledger
starts from today's position, and trade-by-trade imports (the Console tradebook)
come later.

This is the first slice of the import feature in §8 of the platform design
(`2026-09-20-portfolio-platform-design.md`): investments only, one source (Zerodha
Console's Holdings report). Bank statements were deferred.

### Goals

- Upload Zerodha Console's Holdings report (`holdings-<client id>.xlsx`) in the app,
  preview what will be booked, and commit it in one step.
- Book each holding, equity and mutual fund, as an opening position at Zerodha's
  average price, dated the statement date.
- Create missing instruments automatically, so everything is priced by the existing
  NSE and AMFI adapters from the statement date onwards.
- Make the import undoable as a whole.
- Keep Zerodha's long-term quantity per holding, for the tax engine later.

### Non-goals

- Past trades, lot history, past prices. The ledger starts at the statement date.
- The tradebook import (next slice). Its cutoff needs care: shares bought on the
  trading day before the statement date may not have settled (T+1) and so may be
  missing from `Quantity Available`, which has no unsettled column. That slice must
  decide whether trades from that day are included, ideally by checking a real report
  taken the day after a purchase.
- Updating holdings from a later report. An account takes one snapshot; afterwards it
  changes only through transactions.
- Bank statements, CAS files, other brokers.
- Charges, dividends, corporate actions.

### Anti-goals (a failure even if it "works")

- Holdings counted twice (two snapshots, or a snapshot on top of existing entries).
- A partly applied import. A commit is all or nothing.
- A row silently dropped. Every row not booked appears in the preview with a reason.

### Known consequence, accepted by the owner

Every holding looks bought on the statement date. Cost and unrealised gain are right
(Zerodha's average price), but holding period is not: a sale of a years-old holding
will look short-term until the tax engine uses the stored long-term quantity (§4.5).
Returns (XIRR) start at the statement date.

## 2. Approaches considered

- **A. A Zerodha-specific reader plus an Import page (chosen).** The reader knows
  this report's layout; a generic preview/commit pipeline and an Import page sit on
  top. Nothing to configure. Each new source (tradebook, CAS) adds a reader beside it.
- **B. A general column-mapping wizard** (§8 of the platform design). Flexible but
  more screens and setup, and the report's layout (summary block above the table, two
  sheets) does not suit column mapping. Departs from §8 here; §8's batch id and
  reversible-batch rules still hold.
- **C. A CLI command first.** The owner uses the Mac app, not a terminal.

The owner first chose A for full trade history, then narrowed the scope to current
holdings; A still fits.

## 3. How it works today (what this touches)

- `transactions` has `source` (`MANUAL|IMPORT|SYSTEM`), `external_ref` (unique where
  not null) and `import_batch_id`. Nothing writes `import_batch_id` yet, and
  `LedgerService.book()` does not accept it.
- `POST /transactions` takes `lock_ledger_writes`, books, then runs
  `ValuationService.refresh_from(trade_date, today)` in the same DB transaction.
- `LedgerService.reverse()` mirrors a row (without its `external_ref`); the original
  keeps its `external_ref`.
- Instruments are created by hand (`POST /instruments`), matched by ISIN via
  `InstrumentRepository.by_isin`. NSE prices instruments with `exchange == "NSE"` and
  an ISIN; AMFI prices those with an `amfi_scheme_code`. AMFI's NAVAll.txt (already
  fetched by `pricing/amfi.py`) also lists each scheme's ISINs.
- README "Known gaps": `TRANSFER_IN` is untested and resets the holding period, so
  opening positions are booked as `BUY`.
- Accounts are created on the Setup page; the Zerodha account is `DEMAT`.
- No Excel reader and no multipart dependency is installed.

## 4. Design

### 4.1 The report (read from the owner's real export, 2026-12-01)

An `.xlsx` with sheets `Equity`, `Mutual Funds`, `Combined`. In each sheet:

- row 7: `Client ID | <id>`;
- row 11: `<Equity|Mutual Funds|Combined> Holdings Statement as on YYYY-MM-DD`;
- rows 13–18: a summary (`Invested Value`, `Present Value`, …);
- row 23: the header; data from row 24 until the first empty row; columns start at B.

Equity header: `Symbol, ISIN, Sector, Quantity Available, Quantity Discrepant,
Quantity Long Term, Quantity Pledged (Margin), Quantity Pledged (Loan), Average Price,
Previous Closing Price, Unrealized P&L, Unrealized P&L Pct.`

Mutual Funds header: `Symbol, ISIN, Instrument Type, Quantity Available, Quantity
Discrepant, Quantity Pledged (Margin), Quantity Pledged (Loan), Average Price,
Previous Closing Price, Unrealized P&L, Unrealized P&L Pct.` (no long-term column).
`Symbol` is the scheme name; `Instrument Type` reads like `Equity - Small Cap`,
`Hybrid - Arbitrage`, `Others - Index Funds/ETFs`. Fund quantities are fractional.

Numbers are stored as numeric cells. Average prices have up to 4 decimals.

### 4.2 Reader (`ledger/importing/zerodha_holdings.py`)

Pure, no DB. Bytes in → `HoldingsSnapshot(client_id, as_of, rows, skipped)`.

- Reads the `Equity` and `Mutual Funds` sheets; ignores `Combined` (same rows).
- Finds the header row by its first cell `Symbol`, not by fixed row number; checks
  required columns by name. A sheet missing one rejects the whole file, naming it.
- Takes `as_of` from the "as on" title; both sheets must agree. `client_id` from row 7.
- Numeric cells become `Decimal` from the cell's stored text, then quantised (quantity
  to the ledger's quantity scale, price to 4 decimals), so float artefacts like
  `1551.9500000000001` never reach the ledger.
- Quantity booked = `Quantity Available`. A row with non-zero `Discrepant` or
  `Pledged` quantity is flagged "check this quantity" in the preview (design call:
  whether Zerodha counts pledged units inside Available is not confirmed; the owner's
  report has none, so we flag rather than guess).
- A row with quantity 0 is skipped with a reason.
- Uses `openpyxl` (read-only mode). Add it to the dependencies and constraints, and
  confirm the PyInstaller build and smoke test still pass.

### 4.3 Instruments

Matched by ISIN; a missing one is created.

- **Equity:** `isin`, `symbol`, `exchange = "NSE"`, `name = symbol`,
  `asset_class = EQUITY`, `valuation_method = MARKET_PRICE`.
- **Mutual fund:** ISIN looked up in NAVAll.txt (either ISIN column) for
  `amfi_scheme_code` and the official scheme name (`parse_navall` keeps only code and
  NAV today, so a small ISIN → scheme parser is added beside it). `name` = the
  scheme name; `symbol` left empty (the column is 40 characters, too short for scheme
  names); `valuation_method = MARKET_PRICE`
  as for existing funds. `asset_class` from `Instrument Type`'s prefix:
  `Equity` → EQUITY, `Debt` → DEBT, `Hybrid` → HYBRID; `Others` and anything else →
  EQUITY, flagged. If NAVAll cannot be fetched, the preview fails with a clear message.
  If the ISIN is not in NAVAll, the fund is created without a scheme code and flagged
  "no price source".
- In the preview the owner can change the asset class of any instrument that will be
  created (there is no instrument edit screen today, so this is the moment to get it
  right). Existing instruments are used as they are.

### 4.4 Preview

The owner picks a `DEMAT` account and the file. Shown:

- statement date and client id;
- per holding: name, ISIN, quantity, average price, cost (quantity × price), and
  whether its instrument exists or will be created (with editable asset class);
- totals per sheet, checked against the report's own `Invested Value` (a mismatch
  beyond rounding is shown as a warning);
- skipped and flagged rows with reasons.

**Blocking problems** (commit disabled): the file is not a recognisable holdings
report; the chosen account already has any transaction that is not reversed (design
call: this is what prevents double counting, both from a second snapshot and from a
snapshot on top of hand-entered entries); a live (not undone) holdings batch for the
same Zerodha client id exists in any account (design call: stops the same holdings
landing in two accounts; `client_id` is stored on `import_batches`); the statement
date is in the future.

**Warnings** (commit allowed): the statement date is more than 7 days old ("export a
fresh report for an accurate starting point"); totals differ from the report's
`Invested Value`; flagged rows and instruments.

The preview writes nothing. Commit re-reads the same file plus the owner's asset-class
choices and recomputes the plan, so preview and commit cannot drift.

### 4.5 Commit

One DB transaction: `lock_ledger_writes`; re-check the account is empty; create
instruments; book one `BUY` per holding via `LedgerService.book(source=IMPORT,
trade_date=as_of, quantity, price=average price, notes="Opening balance from Zerodha
holdings as on <date>", external_ref="zerodha-holdings:<client id>:<as_of>:<ISIN>",
import_batch_id=…)`; `refresh_from(as_of, today)`; commit. `book()` gains
`import_batch_id`. Fees and taxes are zero.

New `import_batches` table (one migration): `id, source ("zerodha_holdings"),
account_id, client_id, as_of, file_name, committed_at, undone_at, rows` where `rows`
is JSON of the parsed snapshot (Decimals as strings), including each equity holding's
`Quantity Long Term`. That keeps the long-term figure for the tax engine without a
schema decision about lots now.

Prices (design call): valuations from the statement date need prices from that date.
The startup fetch only covers NSE's last 7 days and AMFI's latest NAV, so after commit
the app runs the existing `PriceService.backfill(as_of, today)` for the instruments
this import created, in the background, then rebuilds valuations from `as_of`. Reports
are normally exported the same day, so the range is short. Until it finishes, the
opening days show as unpriced, as any new instrument does today.

### 4.6 Undo

"Undo this import" reverses every non-reversed transaction in the batch through
`LedgerService.reverse()`, in one DB transaction, reason `undo import <batch id>`,
rebuilds valuations from `as_of`, and sets `undone_at`. Instruments stay.

Undo is refused while the account has any live transaction outside the batch (design
call), with a message saying to reverse those first. Undoing under later activity
would fail on replay (a later sale would oversell) or leave the account non-empty,
which would block a re-import. Undo is for "wrong file or wrong account", caught
straight after importing. The account is then empty again (all rows
reversed), so a fresh snapshot is allowed. Re-importing the same report would reuse
the same `external_ref`s, which the unique index refuses; so (design call) a re-import
after undo appends `~n` to each key (`~2`, `~3`, …), and the empty-account rule is
what guards against double counting.

### 4.7 API and UI

- `POST /imports/zerodha-holdings/preview` → plan JSON.
- `POST /imports/zerodha-holdings/commit` → batch summary.
- `GET /imports`; `POST /imports/{id}/undo`.
- File sent as JSON `{account_id, file_name, content_base64, asset_classes}`, so no
  multipart dependency (builder may switch if simpler).
- Frontend: an **Import** button on the Transactions page opens an Import page:
  choose account → choose file → preview (with asset-class pickers for new
  instruments) → commit. Past imports listed with Undo. Existing `Card`, `Dialog`,
  `States` components. Run `make openapi` after the API change.

## 5. Constraints

- Append-only ledger: no update/delete; corrections are reversals.
- `Decimal` end to end; a test forbids float columns.
- Writes take `lock_ledger_writes` and rebuild valuations in the same DB transaction.
- New dependencies must survive the PyInstaller build and smoke test.
- The owner's real report never enters the repo. Test fixtures are built
  programmatically with the same layout and made-up holdings.

## 6. Testing

- Reader: equity and MF sheets; header found when shifted; missing column; date
  mismatch between sheets; float artefacts quantised; zero quantity; pledged/discrepant
  flagged; fractional fund units.
- Instruments: existing ISIN reused; equity created; fund created via faked NAVAll;
  fund missing from NAVAll; asset-class mapping and override.
- Commit: all-or-nothing on a failure mid-batch; refused for a non-empty account;
  totals match the report; batch row with long-term quantities stored.
- Undo: all rows reversed; holdings empty; re-import after undo books with `~2`;
  refused while a later manual transaction exists in the account.
- Same client id refused in a second account while a live batch exists.
- Backfill after commit requested for created instruments only, from `as_of`.
- Playwright: choose account → upload fixture → preview → commit → holdings visible →
  undo.

## 7. Left to the builder

- Ledger quantity scale for quantising fund units (use the existing `Quantity` type).
- Exact way to trigger the post-commit price fetch.
- Page layout within the existing app shell.
