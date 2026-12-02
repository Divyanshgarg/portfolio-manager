# Kite-style redesign — design

Date: 2026-12-01 · Status: draft for approval

## Intent

Ledger works end to end (holdings import, NSE/BSE/AMFI prices, Groww funds),
but the frontend looks dated and is awkward to move around in: inner pages
have no way back, there is no page for one account, and Import is reachable
only by URL. The owner wants it to look and feel like Zerodha Kite — a
modern, calm, number-first finance app — in both light and dark themes, and
wants Kite's two signature signals: each holding's change since the previous
close, and a NIFTY ticker in the top bar.

Success: opening Ledger feels like opening Kite. Every page is reachable from
the top bar, every inner page has a back arrow, and "how did my portfolio do
today?" is answered on the first screen.

## Goals

1. A Kite-style visual system (colours, type, spacing, tables) in light and
   dark, applied to every page.
2. New shell: top bar with tabs, a persistent holdings panel on the left,
   search, theme toggle.
3. Back navigation and breadcrumbs on inner pages.
4. A new Accounts list and Account detail page.
5. Day change per holding, per account and for the whole portfolio.
6. NIFTY 50 in the top bar with its day change.

## Non-goals

- SENSEX (needs a new BSE index source — a follow-up).
- Live/intraday prices. Prices stay end-of-day closes; "today" means the
  latest close against the one before it.
- New features beyond navigation and day change (no watchlists, alerts,
  orders, charts beyond what exists).
- Changing how anything is calculated other than adding day change.

## Anti-goals

- Decoration that hides numbers: no gradients, heavy shadows, big hero
  banners, illustrations. Kite's look is restraint.
- A theme that only half works: no page, dialog, chart or badge may be
  unreadable in dark mode.
- Losing what works: the phone layouts, tests, accessibility labels and
  data hooks stay; this is a restyle, not a rewrite.

## Approaches considered

1. **Restyle in place — chosen.** Kite-style design tokens (light + dark) in
   the existing Tailwind 4 `@theme`, rebuild the shared components and the
   shell, then move each page onto them. No new UI libraries.
2. Adopt shadcn/ui + Radix. Polished primitives and a command palette, but a
   dozen dependencies and every dialog/form rewritten, for gains used in two
   or three places.
3. Rewrite the frontend. Cleanest, but throws away working pages, tests and
   the typed API layer.

The owner chose 1. NIFTY 50 now; SENSEX later.

## Visual system

Tokens defined once as CSS variables in `frontend/src/index.css`, with a dark
set, and exposed to Tailwind via `@theme` so components use semantic names
(`bg-surface`, `text-muted`, `border-line`, `text-gain`), never raw slate/sky.

| Token | Light | Dark | Use |
|---|---|---|---|
| canvas | #ffffff | #191919 | page background |
| surface | #ffffff | #1f1f1f | panels, cards, dialogs |
| surface-alt | #f9f9f9 | #262626 | table header, hover row |
| line | #eeeeee | #333333 | 1px dividers, borders |
| text | #444444 | #e6e6e6 | body |
| text-strong | #222222 | #ffffff | headings, key numbers |
| muted | #999999 | #8a8a8a | labels, secondary |
| accent | #387ed1 | #4a90e2 | links, active tab, primary button |
| brand | #e8572a | #ff6b3d | Ledger wordmark only |
| gain | #16a34a | #22c55e | positive numbers |
| loss | #dc2626 | #ef4444 | negative numbers |

(Exact hex values are the builder's to tune for contrast; WCAG AA for text
on its background in both themes is the rule.)

- Type: system font, base 13px, labels 11–12px uppercase muted, headings
  16–20px regular weight (Kite uses light, not bold, headings). All numbers
  `tabular-nums`. Big portfolio figure ~30px light.
- Shape: 3–4px radius, 1px `line` borders, no shadows except dialogs/menus.
- Density: table rows ~36px; panel rows ~44px with a second muted line.
- Colour is reserved for gain/loss and the accent. Badges (stale, adjusted,
  reversed, source) become small outlined pills in muted colours.
- Charts (Recharts: value chart, allocation donut, price chart) read colours
  from the same tokens so they switch with the theme. Allocation uses accent
  shades (Kite-style blues), not a rainbow.

### Theme

A Light / Dark / System toggle in the top bar (icon button, cycles or small
menu). Stored in `localStorage`; default System (follows macOS). Implemented
by a `dark` class on `<html>` with Tailwind's class-based dark variant, set
before first paint (inline script in `index.html`) so there is no flash.

## Layout and navigation

```
┌───────────────────────────────────────────────────────────────────────┐
│ Ledger   NIFTY 50 24,812.40 +0.42%     Dashboard Holdings Accounts    │
│                                        Transactions Import Setup  ◐   │
├──────────────────────┬────────────────────────────────────────────────┤
│ [ Search ⌘K        ] │  ← Holdings › HDFC Bank                        │
│ HOLDINGS (18)   DAY  │                                                │
│ HDFCBANK    1,742.30 │   page content                                 │
│ Zerodha·40   +0.81%  │                                                │
│ PPFAS FLEXI    92.41 │                                                │
│ Groww·2,210  +0.30%  │                                                │
│ …                    │                                                │
└──────────────────────┴────────────────────────────────────────────────┘
```

- **Top bar** (fixed, 48px): wordmark (→ Dashboard), NIFTY 50 ticker, tabs
  Dashboard · Holdings · Accounts · Transactions · Import · Setup, theme
  toggle at the far right. Active tab in accent colour.
- **Holdings panel** (left, ~300px, its own scroll): one row per instrument
  held (merged across accounts): short name, accounts + quantity muted
  underneath, last close and day change % on the right, coloured. Header
  shows count and sort (by name / value / day change). Clicking a row opens
  the instrument page and highlights the row. Unpriced/stale rows show a
  muted marker.
- **Search** at the top of the panel; ⌘K (and Ctrl+K) focuses it from
  anywhere. Typing filters the panel list and also lists matching *non-held*
  instruments and accounts below a divider; Enter/click opens the result,
  Esc clears. Built in-house (no library).
- **Back + breadcrumb**: every page below a tab shows `←` then a breadcrumb
  (`Holdings › HDFC Bank`, `Accounts › Groww`). `←` goes to the previous
  in-app page if there is one (history), else to the parent tab. Breadcrumb
  parts are links.
- **Narrow windows / phone**: below ~1100px the holdings panel collapses to
  a toggle button in the top bar (slide-over). Below the `md` breakpoint the
  tabs move to a bottom bar (as today) and the ticker hides. Existing phone
  table→list layouts are kept and restyled.

## Pages

- **Dashboard**: left block — Current value (big), Invested, Total P&L
  (₹ and %), Day's change (₹ and %). Right block — allocation bar + legend, and an
  Accounts list (name, value, day change) linking to account pages. Below:
  the existing value-over-time chart and price-freshness/refresh controls,
  restyled. Empty state unchanged in meaning.
- **Holdings**: full-width table: Instrument, Account, Qty, Avg cost, LTP
  (last close), Current value, P&L, P&L %, Day change %. Grouped by asset
  class as today; group header shows subtotal. Rows link to the instrument.
- **Accounts (new)**: table of accounts — name, institution, type, value,
  invested, P&L, day change, holdings count. Row → Account page.
- **Account detail (new)** at `/accounts/:id`: back + `Accounts › Groww`;
  header with institution/type and the account's value, P&L, day change;
  that account's holdings table, then its transactions (reusing the
  Transactions list filtered by account). Inactive accounts are shown,
  muted.
- **Instrument**: back + breadcrumb (parent = where you came from, default
  Holdings); header = name, exchange/asset pills, last close, day change,
  "as of <date> · Source: <src>"; then existing chart, position, lots,
  transactions, restyled. Account names in the position table link to the
  account page.
- **Transactions, Import, Setup**: restyled onto the new tables, pills,
  buttons, fields and dialogs; behaviour unchanged. Transactions gains an
  account filter if it lacks one (needed by Account detail).
- **NotFound**: restyled, with a link back to Dashboard.

## Day change (backend)

Definition, per holding (account × instrument), as of the latest close `d`
for that instrument:

- `prev_close` = the instrument's stored close on the latest date before `d`.
- Units held at the end of the previous close date get
  `units × (close − prev_close)`.
- Units acquired after the previous close date (bought on `d`) get
  `units × (close − their cost per unit)` — Kite's rule, so a same-day buy
  does not count yesterday's move.
- Units sold on `d` are not in the holding; their effect is not shown (no
  realised day P&L in this version).
- `day_change_pct` = `day_change / (value at prev close of units held then +
  cost of units bought since)`.
- No `prev_close` (first ever price) or no `close` → `null`; the UI shows a
  dash.
- A stale price (instrument not priced on the market's latest date, e.g. a
  fund whose NAV is a day behind) still reports the change between its own
  last two closes, and the UI keeps the existing stale marker.

API additions (no breaking changes):

- `HoldingOut`: `prev_close`, `day_change`, `day_change_pct` (nullable).
- `PortfolioSummaryOut`: `day_change`, `day_change_pct` — sums over
  holdings with a non-null day change; pct over the same base.
- New per-account summary for the Accounts page: either
  `GET /accounts/summary` or account fields on the existing summary — the
  builder's call, but one request for the Accounts list.

## NIFTY ticker (backend + frontend)

- NIFTY 50 is an instrument with `exchange = "INDEX"`, symbol `Nifty 50`,
  priced daily by the existing NSE index source. A data migration creates it
  if no INDEX instrument with that symbol exists (idempotent; never touches
  an existing one). Its history backfills through the normal price backfill.
- Ticker shows last close and change % vs previous close (same `prev_close`
  rule, no units). Clicking it opens the NIFTY instrument page (chart).
- Endpoint: a small `GET /market/ticker` returning the INDEX instruments to
  show (for now, NIFTY 50) with close, prev_close, date — or reuse prices;
  builder's call, one request.
- If NIFTY has no price yet, the ticker shows the name and a dash, not an
  error.
- SENSEX later: needs a BSE index source; the ticker is built to list more
  than one index so it slots in.

## Constraints

- Stack stays: React 19, React Router 7, TanStack Query, Recharts,
  Tailwind 4, Vite. No new UI dependency. Backend FastAPI/SQLAlchemy;
  Decimal end to end; money and percentages computed in the backend, not JS.
- Desktop window min width is 900px (Tauri); the layout must work from 900px
  up, and the phone layout keeps working.
- Existing accessibility: tables keep `aria-label`s, buttons are buttons,
  focus is visible in both themes, keyboard reaches every control.
- Existing frontend (Vitest + Testing Library + MSW) and backend (pytest)
  tests keep passing; tests that assert class names or old copy are updated,
  not deleted.
- Make it deliverable in slices that each leave the app working (e.g.
  tokens+shell, pages, accounts, day change, ticker).

## Decisions settled after review (designer's calls)

1. **Splits and bonuses.** Prices are stored as traded and quantities are
   adjusted by the ledger, so on an ex-date `units × (close − prev_close)`
   would show a false move. When a SPLIT or BONUS for the instrument has an
   ex-date after the previous close date and on or before `d`, `prev_close`
   is scaled before the day change is computed: a split of `ratio_from` old
   into `ratio_to` new scales it by `ratio_from / ratio_to`; a bonus of
   `ratio_to` new per `ratio_from` held scales it by
   `ratio_from / (ratio_from + ratio_to)`. Bonus units count as held at the
   previous close (not as a zero-cost purchase). Tests cover a split day and a bonus day.
2. **Index instruments elsewhere.** The NIFTY row uses asset class EQUITY
   (it is never held, so it never reaches allocation or totals). INDEX
   instruments are already excluded from the transaction form; they stay
   listed in Setup (so they can be managed), appear in ⌘K search under
   "Indices", and their instrument page hides the Position / Open lots /
   Transactions cards and shows only the header and chart.
3. **Previous close availability.** `prev_close` is the latest earlier
   stored row for that instrument, nothing more. Until two closes exist the
   UI shows a dash. The NIFTY migration needs no special backfill: the
   normal backfill already fills history for every priced instrument. No
   extra guarantee is added.
4. **Mixed dates in the portfolio day change.** The summary sums each
   holding's own last-two-closes change (equities may be on today, a fund a
   day behind). The Dashboard labels it **"Day's change"**, not "Today",
   with a muted "since each holding's previous close" hint on hover — the
   same convention Kite uses for mixed NAV dates.
5. **Accounts list.** Shows every account, including ones with no holdings
   (value ₹0 / dash) and inactive ones (muted, sorted last). Portfolio
   totals are holdings-based as today, so an inactive account that still
   holds units still counts; the Dashboard Accounts block lists only
   accounts with holdings.
6. **Tests in scope.** Vitest unit tests and the three Playwright e2e specs
   (`frontend/e2e/{ledger,import,phone}.spec.ts`) must pass at the end of
   every slice; selectors move to roles/labels where they relied on old
   classes or copy.
7. **No-flash theme script and Tauri's CSP.** The desktop build enforces
   `script-src 'self'`, which blocks inline scripts. The theme bootstrap is
   a tiny external file (`frontend/public/theme-init.js`) loaded by a
   `<script src>` in `index.html` before the app bundle.
8. The transactions API already filters by `account_id`; only the frontend
   needs the account filter.

## Left to the builder

- Exact token hex values within the contrast rule; icon set (inline SVG).
- Holdings-panel default sort; how the theme toggle looks (cycle vs menu).
- Shape of the per-account summary and ticker endpoints.
- Whether the panel list and the Holdings page share one component.
- Order of slices.
