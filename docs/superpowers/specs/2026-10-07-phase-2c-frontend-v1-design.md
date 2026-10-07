# Phase 2c — Valuation Fixes and Frontend v1 — Design

**Date:** 2026-10-07
**Status:** Approved for planning
**Builds on:** `2026-09-20-portfolio-platform-design.md` §2, §11 and §12, and
`2026-09-23-phase-2a-market-prices-design.md`

## 1. Purpose

Close the two valuation gaps the Phase 2a final review left open, then give the
platform its first browser UI over the data that already exists: net worth,
holdings, price history, and the transaction ledger, including entering and
reversing transactions.

### Scope

In:

- Carrying a price forward across a split or bonus ex-date (§2).
- NSE as the only index price source; the Yahoo adapter is removed (§3).
- Backend endpoints the screens need, and keeping `daily_valuations` current
  after every write (§4).
- The `frontend/` app: Dashboard, Holdings, Instrument detail, Transactions,
  and Accounts & instruments (§5, §6).
- Frontend unit tests and Playwright end-to-end tests (§8).
- `make dev`, `make test` and `make e2e` (§9).

Out:

- Login. The API and the web server bind to `127.0.0.1` only; nothing on the LAN
  can reach them. Auth arrives with deployment in Phase 5, before phone access.
- Benchmark overlay, top movers, and any return figure: Phase 3. The platform
  spec requires a benchmark comparison to use TWR, which does not exist yet.
- Drift alerts, allocation targets, tax, income: Phase 4.
- Accrual valuation, manual marks and the nightly scheduler: Phase 2b.
- The CSV import wizard and the full Settings screen: Phase 5.

## 2. Fix 1 — carrying a price across an ex-date

### The defect

The ledger applies splits and bonuses to quantity from the ex-date. The price
store holds as-traded prices only (Phase 2a §2). When the latest price for an
instrument is dated before an ex-date that falls on or before the valuation
date, `value_position` multiplies the post-action quantity by a pre-action
price. For HDFC Bank's 1:1 bonus, ex 2025-08-26, a 25-Aug close carried onto
26-Aug values the holding at twice its worth, and nothing flags it.

### The rule

When the carried price is dated **before** an ex-date that is **on or before**
the valuation date, scale the price by the factor of every such corporate
action, in ex-date order:

| Action | Ledger ratio | Price factor |
|---|---|---|
| SPLIT | `ratio_from` old become `ratio_to` new | `ratio_from / ratio_to` |
| BONUS | `ratio_to` new per `ratio_from` held | `ratio_from / (ratio_from + ratio_to)` |

So a 1:5 split gives ×1/5, a 10:1 reverse split ×10, and a 1:1 bonus ×1/2.

A price dated **on** the ex-date is already post-action and is never scaled.

The adjusted position is returned with `stale = true` and a new field
`price_adjusted = true`, so the UI can say why it is flagged. When no
adjustment applies, `price_adjusted = false`.

Rounding: `market_value = money(quantity × close × factor)`, computed from the
unrounded product. The reported `price` is `close × factor` rounded to 4 decimal
places, ROUND_HALF_UP. `unrealized_gain` is `market_value − cost_basis` as now.

Stored prices are never modified. The adjustment exists only inside a valuation.

### Where it lives

`domain/valuation.py` stays pure. It receives, per instrument, the sorted
sequence of `(ex_date, factor)` pairs. The service builds that sequence from
the same ledger events the replay consumes, so a reversed corporate action is
excluded exactly as the replay excludes it. The factor arithmetic lives in the
domain, next to `apply_split` and `apply_bonus`, and is tested on plain values.

`daily_valuations` gains two non-null booleans, `stale` and `price_adjusted`
(both default false), by migration, and `rebuild_daily` writes them. Storing
`stale` keeps the 5-day rule in the domain rather than repeating it in SQL.

### Known answers

- HDFC Bank: 120 held before the 1:1 bonus ex 2025-08-26 and 240 after, latest
  price dated 2025-08-25.
  Valued on 2025-08-26 the price is the 25-Aug close × 1/2, `stale = true`,
  `price_adjusted = true`.
- The same holding with a price dated 2025-08-26: unscaled, `price_adjusted = false`.
- Two actions between the price date and the valuation date compound: a 1:1
  bonus then a 1:2 split give ×1/2 × 1/2 = ×1/4.
- An action dated after the valuation date is ignored.

## 3. Fix 2 — NSE as the index price source

Yahoo returned HTTP 429 from this IP for every request on 2026-09-24, and it
was the only index source, so `ledger prices fetch` failed. Yahoo is removed.

### The NSE index-close file

`https://nsearchives.nseindia.com/content/indices/ind_close_all_DDMMYYYY.csv`,
one file per trading day, from the same host as the bhavcopy. Its header
(verified 2026-10-07 against the 06-10-2026 file, 167 rows):

```
Index Name,Index Date,Open Index Value,High Index Value,Low Index Value,Closing Index Value,Points Change,Change(%),Volume,Turnover (Rs. Cr.),P/E,P/B,Div Yield
Nifty 50,06-10-2026,22603.25,22776.1,22561.6,22776.1,220.35,.98,328807304,28097.24,19.49,2.8,1.21
```

- `Index Date` is `DD-MM-YYYY`.
- The close is `Closing Index Value`, parsed as `Decimal` from the text.
- A file may repeat a row (the 06-10-2026 file lists Nifty 50 twice with
  identical values). Identical duplicates are collapsed; two rows for the same
  index with **different** closes are a parse error for that index on that day,
  logged and skipped, never resolved by picking one.
- A row whose close is blank or `-` yields no price for that index.

### Matching and routing

An instrument is an index when `exchange == "INDEX"`. It is matched to a row by
comparing its `symbol` with `Index Name`, trimmed and case-insensitive. The demo
seed's NIFTY50 instrument changes its symbol from `^NSEI` to `Nifty 50`.

The adapter follows the bhavcopy's rules exactly: the same HTTP client, pacing,
and headers; a 404 for a past day is recorded as `no_trading`; a 404 for today
is not recorded; one file serves every index instrument for that day. Backfill
walks the same daily files and commits each day's prices and its fetch-log entry
together, as the bhavcopy backfill does.

### Removal

`pricing/yahoo.py`, its route in `services/pricing.py`, its fixtures and its
tests are deleted, and `README.md` stops mentioning Yahoo. Price rows already
stored with `source = 'yahoo'` stay: they are as-traded closes and remain
valid history.

## 4. Backend API for the frontend

All money in responses stays a JSON string, as today. Every total, percentage
and weight is computed on the server; the browser never does money arithmetic.

### `GET /portfolio/summary?as_of=`

`as_of` defaults to today in India.

```json
{
  "as_of": "2026-10-07",
  "market_value": "617791.59",
  "cost_basis": "460172.58",
  "unrealized_gain": "157619.01",
  "unrealized_gain_pct": "34.25",
  "latest_price_date": "2026-10-06",
  "positions": 3,
  "unpriced": 0,
  "stale": 0,
  "adjusted": 0,
  "by_asset_class": [
    {"asset_class": "EQUITY", "market_value": "483090.00", "weight_pct": "78.20"}
  ]
}
```

- `unrealized_gain_pct` is `unrealized_gain / cost of the priced positions × 100`,
  2 dp ROUND_HALF_UP, or `null` when that cost is zero.
- `latest_price_date` is the newest `price_date` among priced positions, or `null`.
- `by_asset_class` covers priced positions only, sorted by market value
  descending; `weight_pct` is each class's share of `market_value`, 2 dp. Weights
  are rounded independently and need not sum to exactly 100.00.
- The figures in the example are illustrative, not known answers.

### `GET /holdings?as_of=`

One row per open position, the `/positions` fields plus:
`instrument_name`, `asset_class`, `account_name`, `price_adjusted`,
`unrealized_gain_pct` (against that position's own cost, 2 dp, `null` when
unpriced or the cost is zero), and `weight_pct` (share of the portfolio's priced
market value, 2 dp, `null` when unpriced). Sorted by asset class, then market
value descending, unpriced last.

`/positions` also gains `price_adjusted`.

### `GET /lots?instrument_id=&account_id=`

Open tax lots — remaining quantity greater than zero — both filters optional:
`lot_id`, `account_id`, `instrument_id`, `acquired_on`, `remaining_quantity`,
`remaining_cost`, `cost_per_unit` (remaining cost ÷ remaining quantity, 4 dp),
and `is_bonus` (true for a zero-cost bonus lot). Sorted by `acquired_on`, then
`lot_id`.

### `POST /prices/fetch`

Runs today's fetch, the same work as `ledger prices fetch`, and returns the
FetchReport as JSON: counts per source, the instruments with no price, and any
errors. A source failure is reported in the body with HTTP 200; only an
unexpected exception is a 500. It backs the Refresh prices button.

### `/valuations`

Each point gains `stale` and `adjusted` counts, read from `daily_valuations`.

### Keeping `daily_valuations` current

After a transaction is created, after one is reversed, and after
`POST /prices/fetch` stores any price, `daily_valuations` is rebuilt from the
earliest affected date to today in India:

- for a transaction, its `trade_date` (for a reversal, the original's);
- for a fetch, the earliest `price_date` stored.

For a transaction, the rebuild runs inside the same database transaction as
the write, so a failed rebuild rolls back the write too. A price fetch commits
each day as it goes (Phase 2a §5, for resumability), so its rebuild runs after
the fetch and commits on its own; if it fails, the prices stay stored and
`ledger valuations rebuild` repairs the series. The ledger is small, so this is
synchronous. A rebuild range starting before the ledger's first trade date
starts at that date instead.

### OpenAPI snapshot

`frontend/src/api/schema.d.ts` is generated from FastAPI's `/openapi.json` with
`openapi-typescript`. The OpenAPI document is also committed as
`frontend/src/api/openapi.json`. A backend test fails when
`create_app().openapi()` differs from the committed JSON, so a schema change
cannot land without regenerating the frontend types.

### CORS

None. In development Vite proxies `/api/*` to `http://127.0.0.1:8000/*`,
stripping the prefix. The API's routes are unchanged.

## 5. Frontend architecture

```
frontend/
  src/
    api/          openapi.json, schema.d.ts (generated), client.ts, queries.ts
    lib/          money.ts (formatINR, formatQty, formatPct), dates.ts, chart.ts
    components/   AppShell, Card, DataTable, Badge, Dialog, Field, Skeleton, EmptyState
    pages/        Dashboard, Holdings, Instrument, Transactions, Setup
    main.tsx, router.tsx
  tests/          Vitest unit tests (MSW handlers in tests/msw/)
  e2e/            Playwright specs
```

Stack: Vite, React 19, TypeScript in strict mode, React Router, TanStack Query,
Tailwind CSS v4, Recharts. Vitest with Testing Library and MSW, and Playwright.
Pin exact versions in `package.json`. Node is v24 on this machine.

### Money in the browser

- Amounts arrive as decimal strings and stay strings in state and props.
- `formatINR("617791.59")` returns `₹6,17,791.59`: Indian lakh and crore
  grouping, 2 dp, a leading minus for negatives, and `—` for `null`. It formats
  by string manipulation and never converts the amount to a number.
- `formatQty` trims trailing zeros (`"240.0000"` → `240`; `"59.8562"` stays).
- `formatPct("34.25")` returns `34.25%`; gains are signed (`+34.25%`).
- Only `lib/chart.ts` may turn a money string into a number, to plot it. A
  lint rule (`no-restricted-syntax` / `no-restricted-globals`) rejects
  `parseFloat`, `Number(` and unary `+` on strings everywhere else in `src/`.

### Data fetching

`client.ts` is a thin typed wrapper over `fetch` using the generated types. A
non-2xx response throws an `ApiError` carrying the status and FastAPI's
`detail` (a string, or the 422 validation list flattened to readable lines).
`queries.ts` holds every query key and hook. After a transaction or price
mutation succeeds, the summary, holdings, lots, valuations and transactions
queries are invalidated.

## 6. Screens

Laptop: a left sidebar. Phone width (under 768 px): a bottom tab bar, and
tables collapse to stacked cards. Every screen has a loading skeleton, an error
state that shows the API's message, and an empty state.

1. **Dashboard** (`/`)
   - Cards: net worth, invested cost, unrealized gain with its %.
   - A freshness chip: "Prices as of <latest_price_date>", plus stale, adjusted
     and unpriced counts when non-zero. A Refresh prices button calls
     `POST /prices/fetch` and shows the report's outcome.
   - Value over time: an area chart of `market_value` with a line for
     `cost_basis`, range buttons 1M, 3M, 6M, 1Y, 3Y, 5Y, All (default 1Y), and a
     tooltip with both figures in INR.
   - Allocation: a donut of `by_asset_class` with a legend of class, value and
     weight.
2. **Holdings** (`/holdings`)
   - Grouped by asset class with a subtotal row per group taken from the
     summary's `by_asset_class`.
   - Columns: instrument (links to its detail page), account, quantity, cost,
     price with its date, market value, gain, gain %, weight.
   - Badges: `stale`, `adjusted` (tooltip: "price carried across a bonus or
     split"), `no price`.
   - Sortable by any column within a group. A row expands to its open lots.
3. **Instrument detail** (`/instruments/:id`)
   - Header: name, symbol or scheme code, asset class, and the latest price.
   - A price-history line chart with range buttons, and buy and sell markers
     from the instrument's transactions.
   - Position summary per account, its open lots, and its transactions,
     including bonus and split rows.
4. **Transactions** (`/transactions`)
   - A ledger table filtered by account, instrument, type and date range,
     newest first; reversed and reversing rows are visibly marked.
   - New transaction: a dialog whose fields follow the type —
     BUY and SELL: quantity, price, fees, taxes;
     DIVIDEND and INTEREST: amount;
     SPLIT and BONUS: ratio from and ratio to;
     every type: account, instrument, trade date, notes.
     Inputs are submitted as strings. Server errors appear inline.
   - Reverse: a confirm dialog with a required reason. A reversing entry and an
     already-reversed transaction offer no Reverse action.
5. **Accounts & instruments** (`/setup`)
   - Two lists, each with an Add dialog that posts to `/accounts` or
     `/instruments`.

## 7. Error handling

- 4xx: the `detail` message is shown where the user acted — inline on a form, or
  as a toast for a button.
- 5xx and network failures: the screen's error state, with a Retry button.
- An unpriced holding shows `—` for price, value, gain and weight, never ₹0.
- A Refresh prices run whose report contains failures shows them as a warning,
  not an error: the prices that did arrive are stored.

## 8. Testing

### Backend (pytest, on `ledger_test`)

- Known-answer tests for the ex-date factors and every case in §2.
- The NSE index parser against a recorded fixture trimmed from the real
  06-10-2026 file (header, Nifty 50 including its duplicate, two other rows),
  plus constructed cases for a conflicting duplicate and a blank close.
- Routing: an `INDEX` instrument goes to the NSE index adapter; nothing routes
  to Yahoo.
- A contract test per new endpoint, including each `null` rule in §4.
- The rebuild after a write: create a backdated transaction, and the series from
  its trade date reflects it in the same response cycle; a failing rebuild rolls
  back the write.
- The OpenAPI snapshot test.

### Frontend (Vitest, Testing Library, MSW)

- `formatINR`: lakh and crore grouping (`1234567.8` → `₹12,34,567.80`),
  negatives, zero, `null`, values below 1000.
- `formatQty` and `formatPct`.
- `lib/chart.ts`: series transforms and range windows.
- The transaction dialog: the fields for each type, the values sent, and a 422
  message shown inline.
- Holdings: grouping, sorting, badges, and `—` for unpriced rows.
- The Dashboard's freshness chip for each count combination.

### End-to-end (Playwright)

Against the real API on a separate `ledger_e2e` database, created, migrated,
seeded with a fixed fixture and guarded the same way as `ledger_test`. No live
price fetch. Covers:

- Create a BUY; it appears in Holdings and in the Dashboard's net worth.
- Reverse it with a reason; the holding disappears.
- The phone-width layout shows the bottom tab bar and stacked cards.

## 9. Running it

- `make dev`: starts the database through Colima, then the API with uvicorn on
  `127.0.0.1:8000` and Vite on `127.0.0.1:5173`.
- `make test`: the backend and frontend unit suites.
- `make e2e`: Playwright, against `ledger_e2e`.
- `make openapi`: regenerates `openapi.json` and `schema.d.ts`.

## 10. How it is built

The plan is a sequence of tasks, each small enough for one implementer's context.

- **Implementation:** a Sonnet 5.5 subagent per task.
- **Stage review:** after each task, a Sonnet subagent reviews it — against
  this spec, then for code quality. Findings go back to an implementer as a fix
  round and are re-reviewed.
- **Milestone review and eval:** at each milestone an Opus subagent reviews the
  whole diff since the previous milestone, and evaluates its tests by mutation:
  it breaks the code on purpose and checks that a test fails. Its findings
  become fix tasks before the next milestone starts.
- Never more than one agent writes to the working tree at a time.

Milestones:

| | Milestone | Contents |
|---|---|---|
| M1 | Backend fixes | §2 ex-date adjustment; §3 NSE index adapter, Yahoo removed |
| M2 | Backend API | §4 endpoints, rebuild after writes, OpenAPI snapshot |
| M3 | Frontend foundation | scaffold, API client, money formatting, lint rule, app shell, `make` targets |
| M4 | Dashboard and Holdings | §6 screens 1 and 2 |
| M5 | Remaining screens | §6 screens 3–5, Playwright, README; final whole-branch Opus review |

Work happens on the branch `phase-2c-frontend-v1`, cut from
`phase-1-ledger-foundation`.
