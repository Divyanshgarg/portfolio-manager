# Phase 2a — Market Prices and Valuation — Design

**Date:** 2026-09-23
**Status:** Approved for planning
**Builds on:** `2026-09-20-portfolio-platform-design.md` §7, and the Phase 1 ledger

## 1. Purpose

Give every equity, ETF and mutual fund holding a market value on any date, from
free public price sources, so the platform can report net worth and holdings at
market value, and so Phase 3 has a correct price history to compute returns over.

### Scope

In:

- A price store holding daily closes and NAVs.
- Adapters for NSE equities, AMFI mutual funds, and index benchmarks.
- CLI commands to fetch the latest prices and to backfill history.
- Valuation of a portfolio as of any date.
- A materialised daily valuation series.
- API endpoints for positions at market value, the valuation series, and price
  history.
- Moving the test suite onto its own database (§8).

Out, deferred to Phase 2b:

- Accrual valuation for FD, RD, PPF and EPF. This is a different mechanism
  built on rate schedules and compounding.
- Manual marks for property, physical gold, unlisted shares and RSUs.
- The nightly scheduler. Until it exists, fetching is run by hand.

Out entirely: intraday prices, and any currency other than INR.

## 2. The constraint everything else follows from

**The price store holds only as-traded prices. It never holds adjusted ones.**

The ledger already applies splits and bonuses to quantity: a 1:1 bonus doubles
the units held from its ex-date. If the price series is also back-adjusted for
that bonus, the corporate action is counted twice, and every valuation before
the ex-date comes out at half its true value.

This was checked against the fallback source named in the platform spec. On
18-Sep-2024, HDFC Bank traded at ₹1,694.80. Yahoo's `close` for that day is
₹847.40, back-adjusted for HDFC Bank's later 1:1 bonus, and Yahoo reports zero
split events over the same window. Valuing a pre-bonus holding with that price
halves it. Over a returns calculation it produces a false ~70% jump on the bonus
date.

Consequences:

- Equity prices come only from the NSE bhavcopy. It records what actually traded
  on the day, so it is unadjusted by construction.
- Yahoo is used only for indices. Indices do not split, so adjustment does not
  arise.
- Mutual fund NAVs are per-unit and unadjusted.
- No adapter may "correct" a price for a corporate action. The ledger alone owns
  corporate actions.

## 3. Sources

Every source below was verified reachable from this machine, and verified to
return real data, on 2026-09-23.

| Adapter | Covers | Keyed by | Verified detail |
|---|---|---|---|
| `NseBhavcopyAdapter` | equities, ETFs | ISIN | One zip per trading day covers the whole market. Two formats, see below. |
| `AmfiNavAdapter` | MF, latest NAV | AMFI scheme code | `NAVAll.txt`, about 14,400 schemes, semicolon-separated. |
| `MfapiHistoryAdapter` | MF, history | AMFI scheme code | `api.mfapi.in/mf/{code}`. One request returns the full history, back to 2013. |
| `YahooIndexAdapter` | benchmarks | Yahoo symbol | `^NSEI`, `^BSESN`. Indices only. |

### NSE bhavcopy has two formats

NSE changed its bhavcopy format in mid-2024, so the adapter carries two parsers
behind one interface.

| | UDiFF (current) | Legacy |
|---|---|---|
| URL | `nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{YYYYMMDD}_F_0000.csv.zip` | `nsearchives.nseindia.com/content/historical/EQUITIES/{YYYY}/{MON}/cm{DD}{MON}{YYYY}bhav.csv.zip` |
| Available | from late June 2024 | through at least late June 2024 |
| ISIN column | `ISIN` | `ISIN` |
| Close column | `ClsPric` | `CLOSE` |
| Series column | `SctySrs` | `SERIES` |

The adapter tries UDiFF first. On a 404 it falls back to legacy. Both formats
were confirmed to carry the same ISIN (`INE040A01034` for HDFC Bank). That lets
both feed one store under one key.

**Rows are matched by ISIN, not filtered to series `EQ`.** Filtering to `EQ`
would drop Sovereign Gold Bonds, which trade under series `GB`. The first
non-`EQ` row in the real 18-Sep-2026 file was `SGBJUN28`, a holding type this
platform must price. When one ISIN appears in more than one series, the `EQ`
row wins. That happens in practice: `INE010601016` trades under both `BL`, a
block deal, and `EQ`, and a block-deal price is not the close. Two ISINs in
the 18-Sep-2026 file had more than one series.

### Source behaviours the adapters must handle

Each of these was observed, not assumed:

- **A non-trading day returns 404.** The bhavcopy URL for a weekend or exchange
  holiday returns 404 with an HTML body. That means "no trading", not an error.
  The adapter returns no prices for that date and records that it checked.
- **A 404 for the current date is not a holiday.** NSE publishes the bhavcopy
  after the evening close, so today's file 404s until then. Recording that as
  `no_trading` would make resumable backfill skip a real trading day for good,
  because the fetch log is what makes skipping safe. A 404 for the current
  date, taken in `Asia/Kolkata`, is therefore not recorded at all, and the next
  run tries again. Only a 404 for an earlier date is `no_trading`.
- **A network failure is not a 404.** A timeout, a connection error or a 5xx is
  retried with backoff, then reported as a failure. It is never recorded as a
  non-trading day, or a temporary outage would permanently hide a trading day.
- **AMFI redirects.** `www.amfiindia.com/spages/NAVAll.txt` returns a 302 to
  `portal.amfiindia.com`. The client must follow redirects.
- **Yahoo returns `null` bars, and not only at the end.** A 5-day `^NSEI`
  series fetched on 2026-09-23 had its `null` on Tuesday 22-Sep, mid-series,
  with a valid close after it. The adapter skips every `null`, wherever it
  falls.
- **Yahoo timestamps are converted in the exchange's timezone.** Each bar is
  stamped at 09:15 IST, the market open, which is 03:45 UTC. The calendar date
  agrees in both zones only because of that open time. The adapter converts
  using the `exchangeTimezoneName` Yahoo reports (`Asia/Kolkata`), so a
  different stamping time cannot shift a close onto the wrong date.
- **AMFI's file is untidy.** It uses CRLF line endings. It interleaves category
  headings and blank lines with the data rows. It contains UTF-8 punctuation.
  Some NAVs are printed with a trailing dot, such as `10.`. That is a valid
  number, and `Decimal("10.")` parses it. The parser keeps only rows with
  exactly 8 `;`-separated fields whose NAV parses as a finite, positive number.
- **AMFI carries NAVs dated years ago.** Wound-up and matured schemes stay in
  `NAVAll.txt` with their last NAV, dated as far back as 2016. Each row is
  stored under its own date, never today's.
- **The two fund sources format dates differently.** AMFI writes `22-Sep-2026`.
  mfapi writes `18-09-2026`. mfapi also lagged AMFI by several days in the
  verification, which is why AMFI supplies the latest NAV and mfapi supplies
  history.
- **NSE's main site returns 403.** Only `nsearchives.nseindia.com` works. The
  main site must not be used.
- **Requests need a browser User-Agent.** Both NSE and Yahoo were queried with
  one.

## 4. Routing: which adapter prices which instrument

Each adapter answers `supports(instrument)` from fields that already exist on
`Instrument`:

| Adapter | Supports an instrument when |
|---|---|
| `NseBhavcopyAdapter` | `exchange == "NSE"` and `isin` is set |
| `AmfiNavAdapter`, `MfapiHistoryAdapter` | `amfi_scheme_code` is set |
| `YahooIndexAdapter` | `exchange == "INDEX"` and `symbol` is set |

A benchmark is an ordinary `Instrument` row with `exchange = "INDEX"`, for
example `symbol = "^NSEI"`. It has no transactions, so it never appears in a
position. It exists only to carry a price series.

No schema change is needed for routing.

**An instrument no adapter supports is reported, never silently skipped.** An
equity created without `exchange = "NSE"` has no price source, so `ledger prices
fetch` lists it as unpriced. Its positions still appear, with a null price. A
holding with no price source and a holding whose source has no price for that
day are two different problems, and the user needs to see which one they have.

## 5. Data model

### `prices`

| Column | Type | Notes |
|---|---|---|
| `instrument_id` | FK → `instruments.id` | part of the primary key |
| `price_date` | date | part of the primary key. The trading date the close belongs to, not the fetch date. |
| `close` | `Numeric(18, 4)` | the as-traded close, or the NAV |
| `source` | string | the adapter that produced it, for example `nse-udiff`, `nse-legacy`, `amfi`, `mfapi`, `yahoo-index` |
| `fetched_at` | timestamptz | when it was stored |

Primary key `(instrument_id, price_date)`. Writes are upserts. A later fetch for
the same day replaces the earlier row, so a re-fetch after an exchange
correction wins.

This table is not append-only and needs no trigger. Prices are reference data
that can be re-fetched, not a ledger of what the investor did.

### `price_fetch_log`

| Column | Type | Notes |
|---|---|---|
| `source` | string | part of the primary key |
| `fetch_date` | date | part of the primary key. The date that was checked. |
| `outcome` | string | `ok`, `no_trading`, or `failed` |
| `detail` | string, nullable | the error, when `failed` |
| `checked_at` | timestamptz | |

This log makes backfill resumable. A date already recorded as `ok` or
`no_trading` is skipped on the next run. A `failed` date is retried. Without the
log, the only way to know a holiday was already checked would be to fetch it
again.

### `daily_valuations`

| Column | Type | Notes |
|---|---|---|
| `valuation_date` | date | part of the key |
| `account_id` | FK | part of the key |
| `instrument_id` | FK | part of the key |
| `quantity` | `Numeric(20, 4)` | |
| `price` | `Numeric(18, 4)`, nullable | null when there is no price on or before the date |
| `price_date` | date, nullable | the date that price belongs to |
| `market_value` | `Numeric(18, 2)`, nullable | null when `price` is null |
| `cost_basis` | `Numeric(18, 2)` | the **remaining** cost, see §6 |
| `unrealized_gain` | `Numeric(18, 2)`, nullable | |

This is derived state, like `tax_lots`. It can be dropped and rebuilt from the
ledger and the price store at any time.

### `tax_lots`: make the cost semantics explicit

The Phase 1 final review found that `tax_lots.total_cost` holds the lot's
**acquisition** cost, not its remaining cost, and nothing said so. Verified: a
lot bought as 3 units at ₹1,000 plus ₹1 fee, with one unit sold, persists
`total_cost = 3001.00`, while the true remaining cost is ₹2,000.67.

Two changes fix this:

- Add `remaining_cost Numeric(18, 2)`, written by `recompute` from the replay's
  remaining lot.
- Document `total_cost` on the model as acquisition cost.

Nothing reads `total_cost` as remaining cost today. The fix is to make the
correct figure available before something does.

## 6. Valuation

### Valuing one position on a date

For a date `D`:

1. Replay the ledger with `as_of = D`. That gives each position's quantity and
   its remaining cost basis.
2. Take the latest price for the instrument with `price_date <= D`.
3. Compute `market_value = quantity × price` and
   `unrealized_gain = market_value − cost_basis`.

**Cost basis comes from `Position.cost_basis`, the remaining cost the replay
already computes correctly.** It must not be `remaining_quantity × cost_per_unit`.
That formula diverges, giving ₹2,000.6666 against ₹2,000.67 in the example
above, because FIFO subtracts the exact consumed amount rather than a
proportional share.

### When the price is older than the date

A price dated before `D` is normal. Weekends and exchange holidays have no
bhavcopy. The valuation carries the latest price forward and reports it
honestly:

- `price_date` is always returned beside `price`, so a caller can see the price's
  age.
- `stale` is true when `D − price_date` exceeds **5 calendar days**. That covers a
  weekend plus a three-day holiday such as Diwali. Anything older is worth
  showing to the user.
- When there is no price on or before `D` at all, `price`, `market_value` and
  `unrealized_gain` are null. The position is still returned, with its quantity
  and cost basis, so a missing price never makes a holding disappear.

### Where the logic lives

Valuation is pure domain logic. The new `ledger.domain.valuation` module takes
positions and a price lookup and returns valuations. It performs no I/O, reads
no clock, and is tested without a database, like the Phase 1 domain.

## 7. Interfaces

### CLI

```
ledger prices fetch                        latest prices from every adapter
ledger prices backfill --from 2021-01-01   history, resumable
ledger prices backfill --from ... --to ...
ledger valuations rebuild                  materialise daily_valuations
ledger positions --as-of 2025-03-31        positions at market value on a date
```

**Backfill is rate-limited and resumable.** Five years of bhavcopies is about
1,250 trading days, one download each. The command waits between requests,
retries transient failures with backoff, skips any date the fetch log already
records as `ok` or `no_trading`, and can be interrupted and re-run safely.

Backfill for NSE fetches each trading day once and extracts every held ISIN from
that file, since one file covers the whole market. Backfill for mutual funds
makes one request per scheme, since one request returns the whole history.

### API

| Endpoint | Returns |
|---|---|
| `GET /positions?as_of=YYYY-MM-DD` | each position with quantity, remaining cost basis, price, price date, market value, unrealized gain and `stale`. `as_of` defaults to today in `Asia/Kolkata`. The router computes that date and passes it in; the domain never reads a clock. |
| `GET /valuations?from=&to=` | one row per date, summed across every account and instrument: market value, cost basis and unrealized gain, from `daily_valuations` |
| `GET /prices/{instrument_id}?from=&to=` | an instrument's price history |
| `GET /instruments` | the instrument list. Phase 1 had only get-by-id, so a client could not populate a picker. |

Money serialises as quoted JSON strings, as in Phase 1.

## 8. The test suite gets its own database

**Today, running `pytest` erases the development database.** The fixtures
`TRUNCATE` every table before each test, and the suite connects to the same
`ledger` database that the demo data, and eventually real holdings, live in.
This was observed on 2026-09-23: after a test run, `ledger positions` showed test
fixture data where the demo portfolio had been.

For a system whose premise is an append-only ledger that is never lost, this is
the one existing gap that destroys data. It is fixed at the start of Phase 2a,
before anything else is built on top of it.

- Tests connect to a `ledger_test` database. It is created on demand if absent,
  because the existing data volume will not re-run Postgres init scripts.
- The test URL is set in the environment before `ledger.config` is first
  imported. The engine binds at import time, so setting it any later has no
  effect.
- **A guard refuses to run the suite unless the connected database name ends in
  `_test`.** This check, not the environment setup, is what makes the protection
  reliable. A misconfiguration fails the suite loudly instead of truncating real
  data.

## 9. Testing

| Area | Approach |
|---|---|
| Adapters | Parse **recorded fixtures**: real bhavcopy extracts in both formats, a real `NAVAll.txt` extract, a real mfapi response, and a real Yahoo response including a `null` bar. No test touches the network. |
| Adapter edge cases | A 404 for a past date is `no_trading`, a 404 for today is not recorded, a 5xx is `failed` and never `no_trading`, a redirect is followed, a `null` Yahoo bar is skipped, and a multi-series ISIN takes its `EQ` row, and a non-`EQ` ISIN such as an SGB is still priced. |
| The adjustment constraint | A test values a pre-bonus holding against an as-traded price, and asserts the result is not halved. It guards §2 directly. |
| Valuation | Pure domain tests: carry-forward across a weekend, the stale threshold at exactly 5 and 6 days, a missing price, and remaining cost basis matching replay on a partly-sold lot. |
| Backfill resumability | An interrupted backfill resumes without re-fetching recorded dates, and a `failed` date is retried. |
| Test isolation | The guard rejects a non-`_test` database, and running the suite leaves the development database untouched. |
| API | Endpoint contract tests. Money is asserted on the raw wire text, as in Phase 1. |

Mutation testing, run by evaluation agents as in Phase 1, is expected for the
adapters and the valuation module.

## 10. Risks

| Risk | Mitigation |
|---|---|
| A free source changes format or disappears | The adapter protocol isolates each source. Recorded fixtures make a format change fail a test rather than corrupt the store. The fetch log reports failures per source. |
| An adjusted price enters the store | Equities come only from NSE. Yahoo is restricted to `exchange == "INDEX"`. A test guards the halving case directly. |
| NSE rate-limits or blocks backfill | Backfill waits between requests, backs off on failure, uses a browser User-Agent, and resumes from the log. |
| A temporary outage looks like a holiday | Only a 404 is `no_trading`. Every other failure is `failed` and is retried. |
| A stale price is shown as current | `price_date` is always returned, and `stale` flags anything older than 5 days. |
| Tests destroy real data | Tests use a separate database, and a guard refuses any non-`_test` database. |

## 11. Known limitations carried forward

These are recorded rather than solved:

- **Mutual fund NAV dates can lag.** AMFI sometimes publishes a NAV dated the
  previous business day. The store records the NAV's own date, so valuation is
  correct, but a same-day MF price may be a day old and will read as such.
- **Two lots opened in one database transaction still order arbitrarily
  against each other.** This is unchanged from Phase 1. It is harmless for
  holdings booked one at a time, and will matter when Phase 5's importer exists.
- **The Phase 1 parked findings still stand.** Transfers and mergers are
  untested and unsafe to book, a ratio-less split breaks `recompute`, and negative
  quantities are accepted. Phase 2a does not change them, and none of them
  affects valuing a holding that was bought and sold normally.
