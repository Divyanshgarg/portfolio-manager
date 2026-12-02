# Kite-style Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restyle Ledger's frontend to a Kite-like look in light and dark, add back navigation, an Accounts section, day change, and a NIFTY 50 ticker.

**Architecture:** Backend first: a pure day-change module, wired into the portfolio service and API, plus a per-account summary and a market ticker endpoint backed by a NIFTY 50 instrument seeded by migration. Frontend second: semantic design tokens and a class-based theme, restyled shared components, a new shell (top bar, holdings panel, search), then each page moved onto them.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, pytest · React 19, React Router 7, TanStack Query, Recharts, Tailwind 4, Vitest + Testing Library + MSW, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-01-kite-style-redesign-design.md` (read its "Decisions settled after review" section; it overrides earlier sections where they differ).

## Global Constraints

- No new runtime dependencies in `frontend/package.json` or the backend.
- Decimal end to end in the backend; money and percentages are computed in the backend and serialised as strings, as existing `*Out` schemas do. The frontend never does money arithmetic beyond formatting.
- Percentages use `ledger.domain.portfolio.pct` (2 dp, ROUND_HALF_UP; `None` when the base is zero).
- After any API schema change run `make openapi` and commit `frontend/src/api/openapi.json` and `frontend/src/api/schema.d.ts`; `tests/api/test_openapi_snapshot.py` must pass.
- Components use semantic tokens (`bg-canvas`, `bg-surface`, `bg-surface-alt`, `border-line`, `text-fg`, `text-strong`, `text-muted`, `text-accent`, `text-brand`, `text-gain`, `text-loss`), never raw `slate-*`/`sky-*`/`emerald-*`/`rose-*` classes. A lint test enforces it from Task 4 on.
- Text contrast meets WCAG AA in both themes; focus rings visible in both.
- Desktop window minimum width 900px; the phone layout (< `md`) keeps working.
- Tauri CSP is `script-src 'self'`: no inline scripts anywhere.
- Existing `aria-label`s on tables/lists keep their names unless a task renames them; tests select by role and label.
- Each task ends with `make test-backend` (backend tasks) or `make test-frontend` (frontend tasks) green. Tasks 10 and 12 also run `make e2e`.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Never commit real statement files or the owner's data; fixtures are made up.

## Review Focus

1. **Split/bonus on the latest day** — day change must not show a false ±50% move. Pinned by Task 1 tests `test_split_day_*`, `test_bonus_day_*`.
2. **Holding bought on the latest price date** (exactly what the Groww import did on 1 Dec) — change is `units × (close − cost per unit)`, not yesterday's move. Pinned by Task 1 `test_units_bought_on_close_date_use_their_cost`.
3. **Only one stored close** (new instrument, fresh install) — `day_change` is `null` and the UI shows `—`, never `0.00%` or `NaN`. Pinned by Task 1 `test_no_previous_close_is_none` and Task 9 `shows a dash when day change is null`.
4. **Theme flash and persistence** — reloading in dark mode with System = light must not paint light first; the choice survives restart. Pinned by Task 5 `theme-init applies the stored choice before render` and the e2e check in Task 12.
5. **900px window** — holdings panel collapses instead of squeezing the content; nothing overflows horizontally. Pinned by Task 8 test `collapses the panel below 1100px` and Task 12 e2e viewport check.

---

### Task 1: Day-change maths (pure domain)

**Files:**
- Create: `backend/src/ledger/domain/day_change.py`
- Test: `backend/tests/domain/test_day_change.py`

**Interfaces:**
- Produces:
  - `CorporateAction(kind: Literal["SPLIT", "BONUS"], ratio_from: int, ratio_to: int)` frozen dataclass.
  - `NewUnits(quantity: Decimal, cost_per_unit: Decimal)` frozen dataclass.
  - `adjust_previous_close(prev_close: Decimal, actions: Sequence[CorporateAction]) -> Decimal` — applies each action's price factor in order (split `from/to`, bonus `from/(from+to)`), unrounded.
  - `DayChange(prev_close: Decimal, change: Decimal, change_pct: Decimal | None)` frozen dataclass.
  - `day_change(quantity: Decimal, close: Decimal | None, prev_close: Decimal | None, actions: Sequence[CorporateAction], new_units: Sequence[NewUnits]) -> DayChange | None` — `None` when `close` or `prev_close` is `None`. `held = quantity − Σ new_units.quantity`; `adj = adjust_previous_close(...)`; `change = money(held × (close − adj) + Σ n.quantity × (close − n.cost_per_unit))`; base `= held × adj + Σ n.quantity × n.cost_per_unit`; `change_pct = pct(change, money(base))`; `prev_close` field is `price(adj)`.
  - `index_change(close, prev_close) -> DayChange | None` — no units: `change = price(close − prev_close)`, `change_pct = pct(change, prev_close)`.

- [ ] **Step 1: Write the failing tests** in `test_day_change.py`:
  - `test_held_units_move_with_the_close`: qty 40, close 1742.30, prev 1728.30 → change `Decimal("560.00")`, pct `Decimal("0.81")`.
  - `test_units_bought_on_close_date_use_their_cost`: qty 881.714, close 92.41, prev 90.00, new_units `[NewUnits(881.714, 90.7279)]` → change `money(881.714 × (92.41 − 90.7279))` = `Decimal("1483.13")`.
  - `test_mixed_old_and_new_units`: qty 15, 10 held + `NewUnits(5, 101)`, close 102, prev 100 → change `Decimal("25.00")` (20 + 5), pct over base 1505 → `Decimal("1.66")`.
  - `test_split_day_adjusts_previous_close`: 1:2 split, prev 200, close 101, qty 20 → adj 100, change `Decimal("20.00")`.
  - `test_bonus_day_adjusts_previous_close`: 1:1 bonus, prev 200, close 99, qty 20 → adj 100, change `Decimal("-20.00")`.
  - `test_no_previous_close_is_none` and `test_no_close_is_none`.
  - `test_zero_base_has_no_pct`: all units new at cost 0 → `change_pct is None`.
  - `test_index_change`: close 24812.40, prev 24708.65 → change `Decimal("103.75")`, pct `Decimal("0.42")`.
- [ ] **Step 2:** `cd backend && .venv/bin/pytest tests/domain/test_day_change.py -v` → FAIL (module missing).
- [ ] **Step 3:** Implement the module using `money`, `price` from `ledger.domain.money` and `pct` from `ledger.domain.portfolio`.
- [ ] **Step 4:** Same command → PASS.
- [ ] **Step 5:** Commit `Add day-change calculation`.

### Task 2: Day change in holdings and the summary

**Files:**
- Modify: `backend/src/ledger/repositories/prices.py` (add method), `backend/src/ledger/services/portfolio.py`, `backend/src/ledger/api/schemas.py`, `frontend/src/api/openapi.json`, `frontend/src/api/schema.d.ts`
- Test: `backend/tests/repositories/test_prices_repo.py` (or the existing prices repo test file), `backend/tests/api/test_portfolio_api.py`

**Interfaces:**
- Consumes: Task 1 `day_change`, `CorporateAction`, `NewUnits`.
- Produces:
  - `PriceRepository.previous_closes(points: Iterable[tuple[str, date]]) -> dict[str, StoredPrice]` — for each `(instrument_id, on)`, the latest stored price strictly before `on`. One query (window or lateral), not one per instrument.
  - `Holding` gains `prev_close: Decimal | None`, `day_change: Decimal | None`, `day_change_pct: Decimal | None`, and `avg_cost: Decimal | None` (`price(cost_basis / quantity)`, `None` when quantity is zero); `HoldingOut` serialises them as strings/null.
  - `Summary` / `PortfolioSummaryOut` gain `day_change: Decimal | None`, `day_change_pct: Decimal | None` = sum over holdings with non-null change, pct over the sum of their bases (`None` if no holding has a change).
- Rules: corporate actions are the instrument's live (not reversed) SPLIT/BONUS transactions with `prev_date < trade_date ≤ price_date`, oldest first. New units are the account×instrument open lots from `PortfolioService.open_lots` with `acquired_on > prev_date` and `is_bonus` false. Compute per holding inside `PortfolioService.holdings`; `summary` reuses the same per-holding results (extract a private `_with_day_change(as_of)` both call).

- [ ] **Step 1: Write failing API tests** in `test_portfolio_api.py`:
  - `test_holdings_carry_day_change`: buy 10 on Thursday at 700, prices Thursday 700 and Friday 714 → holding `prev_close "700.0000"`-format matching existing price serialisation, `day_change "140.00"`, `day_change_pct "2.00"`.
  - `test_buy_on_latest_close_date_uses_cost`: buy on Friday at 710, Friday close 714, Thursday close 700 → `day_change "40.00"`.
  - `test_single_close_has_null_day_change`.
  - `test_holdings_carry_avg_cost`: 10 at 700 + 10 at 720 → `avg_cost "710.0000"` (match existing price serialisation).
  - `test_summary_sums_day_change` over two holdings, one with null change excluded.
  - `test_split_on_latest_day_has_no_false_loss`: 10 held, Thursday 200, 1:2 split dated Friday, Friday close 101 → `day_change "20.00"`.
- [ ] **Step 2:** `.venv/bin/pytest tests/api/test_portfolio_api.py -v` → new tests FAIL.
- [ ] **Step 3:** Add a repository test for `previous_closes` (two instruments, three dates each; asks with different `on` dates) and implement it.
- [ ] **Step 4:** Implement the service and schema changes.
- [ ] **Step 5:** `make openapi`, then `make test-backend` → PASS (snapshot test included).
- [ ] **Step 6:** Commit `Report day change for holdings and the portfolio`.

### Task 3: Per-account summary endpoint

**Files:**
- Modify: `backend/src/ledger/services/portfolio.py`, `backend/src/ledger/api/schemas.py`, `backend/src/ledger/api/routers/portfolio.py`, OpenAPI files
- Test: `backend/tests/api/test_portfolio_api.py`

**Interfaces:**
- Consumes: Task 2 holdings with day change.
- Produces: `GET /portfolio/accounts?as_of=` → `list[AccountSummaryOut]`, fields: `account_id, name, institution, account_type, is_active, holdings (int), market_value, cost_basis, unrealized_gain, unrealized_gain_pct, day_change, day_change_pct` (money/pct as strings, nullable where a holding set gives none). Every account is listed, including ones with no holdings (`holdings 0`, money `"0.00"`, pcts null). Sorted: active first, then by market value descending, then name. `as_of` defaults like `/portfolio/summary`.

- [ ] **Step 1:** Failing tests: `test_accounts_summary_lists_every_account` (one with holdings, one empty, one inactive → order and zero values), `test_accounts_summary_totals_match_holdings`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement `PortfolioService.accounts(as_of) -> list[AccountSummary]` by grouping Task 2's per-holding results; route and schema.
- [ ] **Step 4:** `make openapi && make test-backend` → PASS.
- [ ] **Step 5:** Commit `Add per-account portfolio summary`.

### Task 4: NIFTY 50 instrument and the market ticker endpoint

**Files:**
- Create: `backend/alembic/versions/<rev>_nifty50_index.py` (down_revision `f5e4a6b7c8d9`), `backend/src/ledger/api/routers/market.py`
- Modify: `backend/src/ledger/api/app.py` (include router), schemas, OpenAPI files
- Test: `backend/tests/test_schema.py` or a new `backend/tests/test_nifty_migration.py`; `backend/tests/api/test_ticker_api.py`

**Interfaces:**
- Consumes: Task 1 `index_change`; Task 2 `PriceRepository.previous_closes`.
- Produces:
  - Migration inserts `Instrument(id="NIFTY50", name="NIFTY 50", symbol="Nifty 50", exchange="INDEX", asset_class="EQUITY", valuation_method="MARKET_PRICE", currency="INR")` only if no row has `exchange='INDEX'` and `index_key(symbol) == "nifty 50"` and no row has id `NIFTY50`. Downgrade deletes it only if it has no prices and no transactions.
  - `GET /market/ticker` → `list[TickerOut]`: `instrument_id, name, close, prev_close, price_date, change, change_pct` (all but id/name nullable). Lists every instrument with `exchange == "INDEX"`, NIFTY 50 first then by name.

- [ ] **Step 1:** Failing tests: migration upgrade creates NIFTY50 once and is a no-op when an INDEX instrument with symbol ` NIFTY  50 ` already exists; `test_ticker_reports_close_and_change` (two closes → change/pct); `test_ticker_without_prices_has_nulls`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement migration, router, schema. Index the router at `/market` prefix like the others in `app.py`.
- [ ] **Step 4:** `make openapi && make test-backend` → PASS.
- [ ] **Step 5:** Commit `Track NIFTY 50 and serve a market ticker`.

### Task 5: Design tokens, theme switching, no-flash bootstrap

**Files:**
- Modify: `frontend/src/index.css`, `frontend/index.html`
- Create: `frontend/public/theme-init.js`, `frontend/src/lib/theme.ts`, `frontend/src/components/ThemeToggle.tsx`
- Test: `frontend/tests/lib/theme.test.ts`, `frontend/tests/lint.test.ts` (extend)

**Interfaces:**
- Produces:
  - CSS variables in `:root` and `html.dark` for: `canvas, surface, surface-alt, line, fg, strong, muted, accent, brand, gain, loss` (light/dark starting values from the spec table; `fg` = the spec's "text"), exposed with `@theme` as `--color-canvas` etc.; `@custom-variant dark (&:where(.dark, .dark *));` so `dark:` follows the class.
  - `type ThemeChoice = "light" | "dark" | "system"`; `readTheme(): ThemeChoice` (localStorage key `ledger.theme`, default `"system"`); `applyTheme(choice: ThemeChoice): void` (toggles `dark` on `document.documentElement` using `matchMedia("(prefers-color-scheme: dark)")` for system, persists); `useTheme(): [ThemeChoice, (c: ThemeChoice) => void]` which also follows OS changes while on `system`.
  - `public/theme-init.js`: same resolution logic as `applyTheme`, plain JS, no module; loaded by `<script src="/theme-init.js"></script>` in `<head>` before the app bundle.
  - `ThemeToggle`: a button labelled `Theme: Light|Dark|System` that cycles light → dark → system.
  - `index.html` body classes become `bg-canvas text-fg antialiased`, base font size 13px set in `index.css`.

- [ ] **Step 1:** Failing tests: `readTheme defaults to system`; `applyTheme("dark") adds the class and stores it`; `system follows prefers-color-scheme` (mock matchMedia); `theme-init applies the stored choice before render` (evaluate `public/theme-init.js` source in jsdom with `ledger.theme=dark` → `<html>` has `dark`); `ThemeToggle cycles and updates its label`.
- [ ] **Step 2:** `cd frontend && npx vitest run tests/lib/theme.test.ts` → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Extend `tests/lint.test.ts` with a check that fails on `/\b(slate|sky|emerald|rose)-\d{2,3}\b/` in `src/**/*.tsx` — mark it `it.todo` here; Task 11 turns it on once all pages are migrated.
- [ ] **Step 5:** `make test-frontend` → PASS.
- [ ] **Step 6:** Commit `Add Kite-style design tokens and theme switching`.

### Task 6: Restyle shared components and charts

**Files:**
- Modify: `frontend/src/components/{Card,Badge,Dialog,Field,PageHeader,RangeButtons,States}.tsx`, `frontend/src/pages/dashboard/{AllocationDonut,ValueChart}.tsx`, `frontend/src/pages/instrument/PriceChart.tsx`, `frontend/src/lib/` (new `chartColors.ts`)
- Create: `frontend/src/components/Button.tsx`, `frontend/src/components/Change.tsx`
- Test: `frontend/tests/components/components.test.tsx`, `frontend/tests/lib/chart.test.ts`

**Interfaces:**
- Produces:
  - `Button({ variant: "primary" | "secondary" | "ghost", ...buttonProps })` — primary = accent fill, others outlined/plain; 3px radius.
  - `Change({ value: string | null, pct?: string | null, kind?: "money" | "price" })` — renders signed, coloured `text-gain`/`text-loss`, `—` when `value` is null; uses existing `formatINR`/`formatPrice`/`formatPct`.
  - `Badge` keeps its `tone` prop but renders a small outlined pill with token colours.
  - `chartColors(): { line, grid, axis, accent, gain, loss, series: string[] }` read from computed CSS variables, plus `useChartColors()` that re-reads when the theme changes (observe `class` on `<html>`). Allocation series = accent shades.
  - `Card`: `bg-surface border border-line rounded-[4px]`, title as 11–12px uppercase muted label; no shadow.
  - `PageHeader` gains optional `back?: { to: string; label: string }` and `crumbs?: { label: string; to?: string }[]`; renders `←` as a link/button named `Back to <label>` that does `navigate(-1)` when `window.history.state?.idx > 0`, else navigates to `back.to`.

- [ ] **Step 1:** Failing tests: `Change` shows `+₹560.00 (+0.81%)` with gain class, `−` with loss class, `—` for null; `PageHeader back button goes to parent with no history`; `chartColors reads CSS variables`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement; move chart components onto `useChartColors`.
- [ ] **Step 4:** `make test-frontend` → PASS (update existing assertions on old classes to roles/labels).
- [ ] **Step 5:** Commit `Restyle shared components and charts`.

### Task 7: New shell — top bar, tabs, ticker, routes

**Files:**
- Modify: `frontend/src/components/AppShell.tsx`, `frontend/src/router.tsx`, `frontend/src/api/{client,queries}.ts`, `frontend/tests/msw/{handlers,fixtures}.ts`
- Create: `frontend/src/components/TopBar.tsx`, `frontend/src/components/Ticker.tsx`
- Test: `frontend/tests/components/shell.test.tsx`

**Interfaces:**
- Consumes: Task 4 `GET /market/ticker`; Task 5 `ThemeToggle`.
- Produces:
  - `api.ticker()`, `useTicker()` (key `["ticker"]`, added to `LEDGER_DERIVED` invalidation alongside prices refresh), `api.accountSummaries(asOf?)`, `useAccountSummaries()` (key `["account-summaries"]`, in `LEDGER_DERIVED`).
  - Routes: add `accounts` → `Accounts`, `accounts/:id` → `Account` (placeholder pages rendering a `PageHeader` until Task 10).
  - Desktop nav `aria-label="Primary"` with links in order: Dashboard, Holdings, Accounts, Transactions, Import, Setup. Phone nav `aria-label="Primary (mobile)"` with Dashboard, Holdings, Accounts, Transactions, More (More opens a menu with Import, Setup, Theme) — keeps 44px targets.
  - `Ticker`: for each ticker row, a link to `/instruments/<id>` showing name, close (`formatPrice`), and `Change` pct; `—` when null; hidden below `md`.
  - Top bar: fixed 48px, `Ledger` wordmark in `text-brand` linking to `/`, ticker, tabs, `ThemeToggle` at the right.

- [ ] **Step 1:** Update `shell.test.tsx` first: link lists above; `the ticker shows NIFTY 50 with its change`; `the ticker shows a dash without prices`; `Import is reachable from the top bar`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement; add MSW handlers/fixtures for `/market/ticker` and `/portfolio/accounts` with made-up data.
- [ ] **Step 4:** `make test-frontend` → PASS.
- [ ] **Step 5:** Commit `Add the Kite-style top bar, ticker and Accounts routes`.

### Task 8: Holdings panel and ⌘K search

**Files:**
- Create: `frontend/src/components/HoldingsPanel.tsx`, `frontend/src/components/Search.tsx`, `frontend/src/lib/panel.ts`
- Modify: `frontend/src/components/AppShell.tsx`
- Test: `frontend/tests/components/panel.test.tsx`, `frontend/tests/lib/panel.test.ts`

**Interfaces:**
- Consumes: `useHoldings` (now with day change), `useInstruments`, `useAccounts`.
- Produces:
  - `mergeByInstrument(holdings: Holding[]): PanelRow[]` in `lib/panel.ts` — one row per instrument: `instrument_id, name, holdings: { account_name, quantity }[]` (shown muted as `Zerodha · 40`, joined with `, `; no quantity summing in JS), `market_value` for sorting (the largest account row's string is fine for ordering only — compare with `Number()` for sort, never display), `price, price_date, day_change_pct` (from the first priced row; an instrument has one close per day), `stale` (any row stale).
  - `PanelRow` sort modes `"name" | "value" | "day"`; default `"value"`; choice stored in localStorage `ledger.panelSort`.
  - `HoldingsPanel`: `aside` labelled `Holdings panel`, header `Holdings (N)` + sort control, list of links to `/instruments/:id`; current instrument row has `aria-current="page"`.
  - `Search`: input labelled `Search`, placeholder `Search instruments, accounts  ⌘K`; ⌘K/Ctrl+K focuses it from anywhere; typing filters the panel rows and shows a listbox of non-held instruments (non-INDEX), `Indices` (INDEX instruments) and accounts; ↑/↓ moves, Enter opens, Esc clears and blurs.
  - Below 1100px viewport (`matchMedia("(min-width: 1100px)")`) the panel is hidden and a top-bar button `Holdings` opens it as a slide-over dialog (closes on navigation/Esc). Below `md` it is not shown at all.

- [ ] **Step 1:** Failing tests: `mergeByInstrument merges two PPFAS folios into one row`; `sorts by day change with nulls last`; `panel marks the open instrument`; `⌘K focuses search`; `search finds a non-held instrument and an account`; `Enter opens the highlighted result`; `collapses the panel below 1100px` (mock matchMedia).
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement and mount in `AppShell` (grid: panel 300px | content).
- [ ] **Step 4:** `make test-frontend` → PASS.
- [ ] **Step 5:** Commit `Add the holdings panel and search`.

### Task 9: Dashboard and Holdings pages

**Files:**
- Modify: `frontend/src/pages/Dashboard.tsx`, `frontend/src/pages/dashboard/*`, `frontend/src/pages/Holdings.tsx`, `frontend/src/pages/holdings/*`
- Test: `frontend/tests/pages/dashboard.test.tsx`, `frontend/tests/pages/holdings.test.tsx`

**Interfaces:**
- Consumes: Task 2 summary/holdings fields, Task 3 `useAccountSummaries`, Task 6 `Change`, `Card`, chart colours.
- Produces (copy is exact):
  - Dashboard left block labels: `Current value`, `Invested`, `Total P&L`, `Day's change` (with `title="Since each holding's previous close"`). Right block: `Allocation` bar + legend, `Accounts` list (only accounts with `holdings > 0`) linking to `/accounts/:id`. Then existing value chart and freshness/refresh, restyled.
  - Holdings table columns in order: `Instrument, Account, Qty, Avg cost, LTP, Current value, P&L, P&L %, Day %`; `Avg cost` is Task 2's `avg_cost`; asset-class group headers keep their subtotals.
  - Account cells link to `/accounts/:id`. Phone list layout kept, restyled, showing Day %.

- [ ] **Step 1:** Failing tests: `dashboard shows Day's change from the summary`; `dashboard lists accounts with holdings and links them`; `holdings shows Day % per row`; `shows a dash when day change is null`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `make test-frontend` → PASS.
- [ ] **Step 5:** Commit `Restyle the dashboard and holdings with day change`.

### Task 10: Accounts list and Account detail

**Files:**
- Create: `frontend/src/pages/Accounts.tsx`, `frontend/src/pages/Account.tsx` (replace Task 7 placeholders)
- Modify: `frontend/src/pages/Transactions.tsx` (export the list as `TransactionsTable({ filters })` and add an Account filter select)
- Test: `frontend/tests/pages/accounts.test.tsx`, `frontend/tests/pages/transactions.test.tsx`

**Interfaces:**
- Consumes: Task 3 `useAccountSummaries`, `useHoldings`, `useTransactions({ account_id })`.
- Produces:
  - Accounts table `aria-label="Accounts"`, columns `Account, Institution, Type, Holdings, Current value, Invested, P&L, Day %`; inactive rows muted with an `Inactive` badge; rows link to `/accounts/:id`.
  - Account page: `PageHeader` title = account name, `back={{ to: "/accounts", label: "Accounts" }}`, crumbs `Accounts › <name>`; summary strip (value, invested, P&L, day change); holdings table filtered to the account (`aria-label="<name> holdings"`); `TransactionsTable` filtered by `account_id`. Unknown id → the existing not-found/error state with a link to Accounts.

- [ ] **Step 1:** Failing tests: `accounts lists every account with inactive last`; `account page shows only its holdings and transactions`; `back from account goes to Accounts`; `transactions can be filtered by account`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `make test-frontend && make e2e` → PASS (update e2e selectors that assumed the old sidebar to roles/labels).
- [ ] **Step 5:** Commit `Add Accounts and account pages`.

### Task 11: Instrument page and remaining pages

**Files:**
- Modify: `frontend/src/pages/Instrument.tsx`, `frontend/src/pages/{Transactions,Import,Setup,NotFound}.tsx`, `frontend/src/pages/{import,setup,transactions}/*`, `frontend/tests/lint.test.ts`
- Test: `frontend/tests/pages/instrument.test.tsx`, existing page tests

**Interfaces:**
- Consumes: Task 6 `PageHeader` back/crumbs, `Change`, `Badge`; Task 2 holding `day_change`; Task 4 ticker (for INDEX day change).
- Produces:
  - Instrument header: back + crumbs `Holdings › <name>` (parent from `location.state?.from` when the link came from an account or search — set `state={{ from: { to, label } }}` on those links — else Holdings); name; pills for exchange and asset class; last close; `Change` for day change (from the holding, or from the ticker row for INDEX); `as of <date> · Source: <src>` (keep existing source logic).
  - Instruments with `exchange === "INDEX"` render only header and chart (no Position, Open lots, Transactions cards).
  - Position table account names link to `/accounts/:id`.
  - Transactions, Import, Setup, NotFound restyled on tokens/`Button`/`Card`; behaviour unchanged; NotFound links to Dashboard.
  - Turn the Task 5 `it.todo` raw-colour lint check into a real test; it must pass.

- [ ] **Step 1:** Failing tests: `instrument back goes to the page it came from`; `index instrument shows no position cards`; `instrument header shows day change`; the raw-colour lint test.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** `make test-frontend` → PASS.
- [ ] **Step 5:** Commit `Restyle the instrument page and remaining pages`.

### Task 12: End-to-end checks, docs, build

**Files:**
- Modify: `frontend/e2e/{ledger,import,phone}.spec.ts`, `README.md`
- Create: `frontend/e2e/theme.spec.ts`

**Interfaces:**
- Consumes: everything above.

- [ ] **Step 1:** Add `theme.spec.ts`: set `ledger.theme=dark` in localStorage, reload, assert `<html>` has class `dark` on first `DOMContentLoaded` and the body background is the dark canvas colour; at a 900×800 viewport assert `document.documentElement.scrollWidth <= 900` on Dashboard, Holdings and an Instrument page; navigate Holdings → instrument → Back returns to Holdings.
- [ ] **Step 2:** `make e2e` → new spec FAILS only if something is wrong; fix until all e2e pass.
- [ ] **Step 3:** README: describe the new navigation, Accounts, day change rule (with split/bonus note), NIFTY ticker, theme toggle; note SENSEX as future work.
- [ ] **Step 4:** `make test && make e2e` → PASS. Then build the app in the background: `PATH="/opt/homebrew/opt/rustup/bin:$HOME/.cargo/bin:$PATH" LEDGER_INSTALL=0 make app` → build succeeds (no install; installing is the owner's call).
- [ ] **Step 5:** Commit `Update e2e checks and README for the redesign`.
