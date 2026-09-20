# Personal Portfolio Management Platform — Design

**Date:** 2026-09-20
**Status:** Approved for planning

## 1. Purpose

A self-hosted platform to track a single investor's complete Indian portfolio —
equities, mutual funds, ETFs, fixed income, retirement accounts, and alternatives —
with full transaction history, correct tax-lot accounting, and period-wise return
analysis. Accessible from laptop and phone.

### Goals

- Every holding, gain figure, and return number is **derived from and traceable to**
  source transactions.
- Point-in-time reconstruction: "what did I hold, and what was it worth, on any past date."
- Tax-lot accuracy sufficient to prepare a capital gains statement.
- Returns computed with the right method for the question being asked
  (money-weighted for personal performance, time-weighted for benchmark comparison).
- Survivable: data recoverable from a plain-text export with no application running.

### Non-goals

- Trade execution or broker order placement.
- Real-time / intraday tick data. End-of-day pricing only.
- Multi-user or multi-tenant. Single investor, single login.
- Tax filing. The system produces figures; it does not file returns.
- Advice or recommendations. It reports; it does not suggest what to buy.

## 2. Architecture

```
React + TypeScript (Vite)          responsive: laptop + phone
        |  REST/JSON over HTTPS
FastAPI routers                    auth, request validation, serialization
        |
Service layer                      portfolio, analytics, tax, import, pricing
        |
+-- Domain core (PURE) -----------------------------------------+
|   xirr | twr | fifo_matcher | risk | allocation | tax_rules    |
|   No I/O. Decimal only. Deterministic. Fully unit-testable.    |
+----------------------------------------------------------------+
        |
SQLAlchemy repositories  ->  PostgreSQL 16 (NUMERIC)
        ^
APScheduler --> price adapters (AMFI | NSE | Yahoo fallback)
```

### Layer contracts

| Layer | Responsibility | Depends on | Must not |
|---|---|---|---|
| Domain core | Financial math on plain values | nothing | touch DB, network, clock, config |
| Repositories | Persistence and retrieval | SQLAlchemy, DB | contain business rules |
| Services | Orchestration, transactions, caching | domain core + repos | contain math |
| Routers | HTTP, auth, (de)serialization | services | contain logic |
| Adapters | External price sources | HTTP clients | know about domain types |

The purity of the domain core is the central design constraint. Financial math is
verified against known-answer fixtures with no database, no network, and no clock.
If a return figure is wrong, a unit test fails rather than a dashboard misleading
the user.

## 3. Data model

### Core entities

**Account** — a container at an institution.
`id, name, institution, account_type, currency, opened_on, closed_on, is_active`
Account types: `DEMAT, SAVINGS, FD, PPF, EPF, NPS, PROPERTY, PHYSICAL, RSU, OTHER`

**Instrument** — security master / reference data.
`id, isin, symbol, exchange, amfi_scheme_code, name, asset_class, sub_class,
valuation_method, currency, is_active`
- `asset_class`: `EQUITY, DEBT, HYBRID, GOLD, REAL_ESTATE, CASH, ALTERNATIVE`
- `sub_class`: e.g. `LARGE_CAP, MID_CAP, SMALL_CAP, LIQUID, GILT, CORPORATE_BOND`
- `valuation_method`: `MARKET_PRICE, ACCRUAL, NAV_STATEMENT, MANUAL_MARK`

**Transaction** — the immutable ledger. **Never updated, never deleted.**
`id, account_id, instrument_id, txn_type, trade_date, settlement_date, quantity,
price, gross_amount, fees, taxes, net_amount, currency, fx_rate, notes,
source (MANUAL|IMPORT|SYSTEM), external_ref, import_batch_id,
reverses_txn_id, created_at`

Transaction types:
`BUY, SELL, DIVIDEND, INTEREST, CONTRIBUTION, WITHDRAWAL, FEE, TAX,
SPLIT, BONUS, MERGER_IN, MERGER_OUT, TRANSFER_IN, TRANSFER_OUT, REVALUATION`

Corrections are made by booking a **reversing entry** (`reverses_txn_id` set),
then a fresh correct entry. History is append-only, giving a complete audit trail
and making every past figure reproducible.

**TaxLot** — derived from BUY-side transactions, consumed FIFO by sells.
`id, instrument_id, account_id, open_txn_id, acquired_on, original_quantity,
remaining_quantity, cost_per_unit, total_cost, grandfathered_fmv, is_closed`

**LotConsumption** — the FIFO match record, one row per (sell, lot) pair.
`id, sell_txn_id, tax_lot_id, quantity, proceeds, cost_basis, realized_gain,
holding_days, gain_type (STCG|LTCG), tax_rule_version`

**Price** — historical price store.
`instrument_id, price_date, close_price, source, fetched_at`
Primary key `(instrument_id, price_date)`.

**CorporateAction** — `instrument_id, action_type, ex_date, ratio_from, ratio_to,
target_instrument_id, description`. Generates SPLIT/BONUS/MERGER transactions and
adjusts affected lots' quantity and cost-per-unit.

**DailyValuation** — materialized daily snapshot for fast charting.
`valuation_date, account_id, instrument_id, quantity, price, market_value,
cost_basis, unrealized_gain`
Rebuildable at any time from ledger + prices. A cache, never a source of truth.

**TargetAllocation** — `asset_class, sub_class, target_pct, drift_band_pct`

**RateSchedule** — for accrual-valued instruments (PPF, EPF, FD).
`instrument_id, effective_from, effective_to, annual_rate, compounding_frequency`

**TaxRule** — effective-dated tax parameters (see §6).

### Derivation chain

```
Transaction (source of truth)
  -> TaxLot + LotConsumption      (FIFO engine)
  -> Holdings                      (open lots aggregated)
  -> DailyValuation                (holdings x Price)
  -> Returns, risk, allocation     (analytics over valuations + cash flows)
```

Everything below the first line is rebuildable by a single `recompute` command.

### Valuation paths

| Path | Assets | Mechanism |
|---|---|---|
| `MARKET_PRICE` | equities, ETFs, MF | latest `Price` on or before the date |
| `ACCRUAL` | FD, RD, bonds, PPF, EPF | principal compounded per `RateSchedule` |
| `NAV_STATEMENT` | NPS | NAV feed plus statement-driven contributions |
| `MANUAL_MARK` | property, gold, unlisted, RSU | latest `REVALUATION` transaction |

## 4. Returns engine

### XIRR — money-weighted

Answers "what did **my money** earn, given when I invested it."

Implementation: Newton-Raphson with **bisection fallback**. Newton alone diverges
on irregular cash flow patterns — notably sign changes from large mid-period
withdrawals — and a diverged solve that silently returns a plausible-looking number
is a correctness failure, not a performance one. Bracket the root in
`[-0.9999, 10.0]`, attempt Newton for up to 100 iterations at tolerance `1e-10`,
fall back to bisection on non-convergence, and raise explicitly if the cash flow
series has no sign change (no solution exists).

Day count: Actual/365.

### TWR — time-weighted

Answers "how did my **selection** perform, independent of deposit timing."
This is the only figure legitimately comparable to a benchmark index.

Implementation: chain-linked Modified Dietz. Break the period at each external
cash flow, compute sub-period return, compound the sub-period factors.

> Comparing XIRR against a Nifty return is an apples-to-oranges error common in
> retail tools. The UI must label which metric is shown, and benchmark overlays
> must use TWR.

### Additional metrics

Return metrics, delivered in **Phase 3**:

- **CAGR** — for single-cash-flow positions.
- **Absolute return** — total P&L and percentage.
- **Period returns** — 1M, 3M, 6M, 1Y, 3Y, 5Y, YTD, current FY, custom range,
  since inception. Computed at portfolio, account, asset-class, and holding level.
- **Rolling returns** — 1Y/3Y rolling windows stepped daily.

Risk metrics, delivered in **Phase 4** (they depend on the benchmark and
risk-free series being populated, and are read together with allocation):

- **Max drawdown** — peak-to-trough on the daily valuation series.
- **Volatility** — annualised standard deviation of daily returns.
- **Sharpe ratio** — excess return over risk-free rate, annualised. Risk-free rate
  is configurable; defaults to the 10-year G-Sec yield stored as a benchmark series.
- **Beta** — covariance against the chosen benchmark.

### Cash as a first-class asset

Cash is modelled as an **Instrument** with `asset_class = CASH` and
`valuation_method = MARKET_PRICE` at a fixed price of 1.00, held inside a
`SAVINGS` account. It is not a property of the account. This keeps one uniform
derivation path — cash balances come from the same ledger replay as every other
holding, rather than a parallel mechanism.

Consequences, all intended:
- A buy debits cash and credits the security within the same account, so idle
  cash is always visible.
- Uninvested cash is included in return denominators. Tools that exclude idle
  cash systematically overstate returns.
- Cash appears in allocation as its own asset class and can carry a target
  weight like any other.

## 5. Allocation

Actual allocation computed by `asset_class` and `sub_class` from current market
values. Compared against `TargetAllocation`; positions outside `drift_band_pct`
are flagged. Rebalancing output is a list of buy/sell amounts per asset class
that would return the portfolio to target — presented as arithmetic, not advice.

## 6. Tax engine (India)

### Design principle

**All rates, thresholds, and holding periods live in the effective-dated
`TaxRule` table — never as constants in code.** Indian capital gains rules have
changed materially in several recent budgets. A rule change must be a data
migration, not a code change, and historical gains must continue to compute under
the rules in force at the time of sale.

`TaxRule` columns:
`asset_category, effective_from, effective_to, short_term_months,
short_term_rate, long_term_rate, exemption_limit, indexation_allowed,
grandfathering_date, notes`

Every `LotConsumption` records the `tax_rule_version` applied, so any past
computation can be explained and reproduced.

### Rules to seed

Seeded from the rules below, which reflect the position as at **May 2026**.
This basis was chosen by the user. The rows are seeded with
`effective_from` dates and an open-ended `effective_to`, so a later rule change
is added as a new effective-dated row rather than an edit to these — historical
gains continue to compute under the rules in force at the time of each sale.

The Tax screen shows the active rule-set version and the date its basis was
captured, so a stale basis is visible rather than silent.

| Category | Short-term | Long-term | Notes |
|---|---|---|---|
| Listed equity / equity MF (STT paid) | <= 12 months, 20% (15% before 23-Jul-2024) | > 12 months, 12.5% over 1.25L exemption (10% over 1L before 23-Jul-2024) | Grandfathering applies |
| Debt MF bought on/after 01-Apr-2023 | always short-term, slab rate | n/a | no indexation |
| Debt MF bought before 01-Apr-2023 | <= 36 months, slab | > 36 months, 12.5% without indexation | |
| Unlisted shares | <= 24 months, slab | > 24 months, 12.5% | |
| Real estate | <= 24 months, slab | > 24 months, 12.5%; 20% with indexation available for pre-23-Jul-2024 acquisitions | |
| Physical gold | <= 24 months, slab | > 24 months, 12.5% | |
| SGB | slab if sold on exchange | tax-free on redemption at maturity | |
| Dividends | slab rate in investor's hands | n/a | TDS 10% above 5,000 |

### Grandfathering (equity acquired before 31-Jan-2018)

Cost basis = **higher of**:
- actual acquisition cost, and
- **lower of** (FMV on 31-Jan-2018, actual sale price).

`TaxLot.grandfathered_fmv` stores the 31-Jan-2018 FMV where applicable.

### Outputs

- FY-wise (1 Apr – 31 Mar) capital gains statement, STCG/LTCG split.
- Realized vs unrealized gains, per holding and per account.
- Exemption utilisation against the LTCG threshold.
- Dividend and interest income summary per FY.
- CSV export of the gains statement.

## 7. Price data layer

All sources are free and public.

| Asset | Primary source | Fallback | Cadence |
|---|---|---|---|
| Mutual funds | AMFI `NAVAll.txt` + historical NAV API | — | nightly 23:00 IST |
| Equities / ETFs | NSE bhavcopy | Yahoo Finance (`.NS` / `.BO`) | nightly post-close |
| Benchmarks | Nifty 50, Nifty 500, Sensex | Yahoo Finance | nightly |
| Gold | IBJA / SGB reference rates | — | nightly |
| G-Sec yield | RBI published yields | — | nightly |

### Adapter interface

```python
class PriceAdapter(Protocol):
    def supports(self, instrument: InstrumentRef) -> bool: ...
    def fetch_latest(self, instruments: list[InstrumentRef],
                     on: date) -> list[PriceQuote]: ...
    def fetch_history(self, instrument: InstrumentRef,
                      start: date, end: date) -> list[PriceQuote]: ...
```

Free endpoints change format and break without notice. Adapters are swappable,
independently testable against recorded fixtures, and report health status.

### Scheduler behaviour

- Nightly job fetches prices for all active instruments, then rebuilds
  `DailyValuation` for affected dates.
- Market holidays produce no new price; the last available close is carried
  forward for valuation, and the carry-forward is flagged in the response so
  the UI can mark stale prices.
- Failures are recorded per adapter with timestamp and error, surfaced on the
  settings screen. A failed fetch never corrupts existing prices.
- Backfill is a separate explicit command, rate-limited, resumable.

## 8. Data entry and import

### Manual entry

Typed forms per transaction type with instrument autocomplete against the
instrument master. Validation: no sell exceeding held quantity as of the trade
date, no trade before account opening, no future-dated trades.

### CSV / Excel import

Wizard: upload -> detect or choose a column mapping profile -> preview parsed
rows with validation errors -> commit.

- Mapping profiles are saved per source (broker tradebook, MF statement) and
  reused on subsequent uploads.
- **Idempotent**: each row hashes to a deterministic `external_ref`
  (account + instrument + date + type + quantity + amount). Re-uploading an
  overlapping file inserts nothing new. Re-importing the same file is safe.
- Every import writes an `import_batch_id`; a batch can be reversed wholesale.
- Rows failing validation are reported with row numbers and reasons; a partial
  import commits valid rows only if the user explicitly chooses to.

### Reconciliation

Compare computed holdings and quantities against a broker statement snapshot.
Report differences per instrument. This is the check that catches a missed
corporate action or a duplicated transaction.

## 9. Backup and restore

Local-only, as specified.

**Nightly, automated:**
1. `pg_dump -Fc` to `backups/db/portfolio-YYYYMMDD.dump`
2. Plain-text export to `backups/export/` — `transactions.csv`, `accounts.csv`,
   `instruments.csv`, `corporate_actions.csv`, `manual_marks.csv`
3. Retention: 7 daily, 4 weekly, 12 monthly. Pruning is part of the job.
4. Each backup writes a `manifest.json` with row counts and a SHA-256 per file.

**The CSV export is the primary insurance.** It is human-readable and
database-independent; it restores a portfolio even if this application no longer
runs or the Postgres version can no longer be started. Price history is
regenerable from public sources, so the export deliberately excludes it, keeping
the file small enough to inspect by eye.

**Restore drill.** `scripts/restore_drill.sh` restores the latest dump into a
scratch database, runs row-count and checksum assertions against the manifest,
and recomputes a known portfolio value to confirm the analytics chain works.
This runs in CI on a fixture dataset.

> A backup that has never been restored is an assumption, not a backup. The drill
> script is a deliverable of Phase 5, not an optional extra.

## 10. Auth and deployment

- Single user. **No signup flow.** The user is seeded by a CLI command.
- Password hashed with Argon2id. JWT in an httpOnly, Secure, SameSite=Strict
  cookie. Short-lived access token plus refresh token.
- Optional TOTP second factor, enabled from settings.
- Rate-limited login. Failed attempts logged.
- Docker Compose: `db` (Postgres 16), `api` (FastAPI), `web` (static build),
  `proxy` (Caddy, automatic HTTPS).
- Postgres data on a named volume; `backups/` bind-mounted to the host so
  backups survive container removal.
- Secrets via `.env`, never committed. `.env.example` is committed.

## 11. Screens

| # | Screen | Contents |
|---|---|---|
| 1 | Dashboard | Net worth, day/period change, allocation donut, value-over-time with benchmark overlay, top movers, drift alerts, data-freshness indicator |
| 2 | Holdings | Grouped by asset class, sortable, expandable to tax lots, unrealized P&L, weight |
| 3 | Instrument detail | Price history with buys/sells overlaid, position XIRR, lot table, corporate action history |
| 4 | Transactions | Filterable ledger, entry forms, CSV import wizard, batch reversal |
| 5 | Analytics | Period-return matrix, TWR vs benchmark, drawdown chart, rolling returns, risk metric table |
| 6 | Tax | FY capital gains, realized/unrealized, STCG/LTCG breakdown, exemption usage, CSV export |
| 7 | Allocation | Actual vs target treemap, drift table, rebalancing arithmetic |
| 8 | Income | Dividend/interest calendar, yield on cost, FY income summary |
| 9 | Settings | Accounts, targets, tax rule versions, backup status, price-source health, TOTP |

All screens responsive to phone width. Detailed layouts are produced in the
screen design phase that follows this spec.

## 12. Testing strategy

| Layer | Approach |
|---|---|
| Domain core | Known-answer fixtures. XIRR and TWR verified against independently computed reference values. FIFO verified against hand-worked examples including partial lot consumption, splits mid-holding, and grandfathered lots. |
| Property-based | Invariants via Hypothesis: sum of open lot quantities equals holding quantity; realized + unrealized equals total P&L; replaying the ledger twice yields identical state; reversing a transaction restores prior state exactly. |
| Tax engine | Per-rule-version scenario table with expected gain and tax figures, including boundary dates (holding period exactly at the threshold, sale on the day a rule changes). |
| Adapters | Recorded fixtures. No live network in tests. |
| Services | Integration tests against a real Postgres in CI. |
| API | Contract tests per endpoint including auth failures. |
| Frontend | Component tests for chart data transforms; Playwright for the import wizard and transaction entry flows. |
| Backup | Restore drill executed in CI against a fixture dataset. |

Decimal discipline is enforced by a test that asserts no `float` appears in any
monetary field across the ORM models.

## 13. Phases

**Phase 1 — Ledger foundation.** Schema and migrations, account/instrument/
transaction CRUD, FIFO lot engine, corporate action handling, holdings
derivation, reversing-entry corrections, `recompute` command.

**Phase 2 — Pricing and history.** Price adapters (AMFI, NSE, Yahoo fallback),
scheduler, historical backfill, `DailyValuation` materialisation, as-of-date
queries, accrual valuation for FD/PPF/EPF, manual marks. **Benchmark and
risk-free series are fetched here** — they are ordinary price series and use the
same adapter path; Phases 3 and 4 only consume them.

**Phase 3 — Analytics.** XIRR, TWR, CAGR, period returns at every aggregation
level, per-holding attribution, TWR-vs-benchmark comparison.

**Phase 4 — Tax, risk, allocation.** Tax rule tables and verification against
current law, FY capital gains statement, grandfathering, risk metrics
(drawdown, volatility, Sharpe, beta), allocation vs target, drift and
rebalancing, income tracking.

**Phase 5 — Import, backup, polish.** CSV/Excel import wizard with mapping
profiles and dedupe, reconciliation, nightly backup job, restore drill, retention
pruning, settings screen, deployment hardening.

Frontend screens are built incrementally alongside the phase that supplies their
data, rather than as a separate final phase.

## 14. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Free price endpoints change format or disappear | Adapter interface with fallback chain; health surfaced in UI; prices are cached historically so a broken adapter degrades freshness, not history |
| Tax rules change or are seeded incorrectly | Effective-dated rule tables; `tax_rule_version` recorded per computation; explicit verification task in Phase 4; figures labelled as computed, not filed |
| Float creeping into monetary math | Decimal end-to-end, NUMERIC columns, enforced by test |
| Broker CSV formats vary | Mapping profiles rather than hardcoded parsers; preview before commit |
| Silent data corruption from a bad import | Idempotent dedupe, reversible batches, reconciliation against statements |
| Backup that cannot be restored | Restore drill in CI; plain-CSV export independent of the database |
| Corporate actions missed, skewing cost basis | Reconciliation surfaces quantity mismatches; corporate action history visible per instrument |

## 15. Tax rate maintenance

The seeded rate set is `IN-CG.2026-05`, the position as at May 2026, chosen as
the basis by the user. It is not an open question for implementation.

Keeping it current is an ongoing data task, not a code change:

- Adding a rule change means inserting a new `TaxRule` row with the new
  `effective_from` and closing the prior row's `effective_to` the day before.
  Nothing in the engine is edited, and no historical figure moves.
- `scripts/seed_tax_rules.py` holds the seed set, one row per
  (asset category, effective period), with the source and capture date in a
  `notes` column on every row.
- The Tax screen displays the active rule-set id and its capture date, so a
  basis that has fallen behind a budget is visible on the screen rather than
  silently assumed.
- Boundary tests pin the behaviour: a sale on the day a rule takes effect, and
  a holding period landing exactly on a threshold, must both resolve to the
  intended rule version.

Figures remain labelled as computed for planning. The system does not file
returns.
