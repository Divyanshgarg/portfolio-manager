# Ledger — personal portfolio manager

![CI](https://github.com/Divyanshgarg/portfolio-manager/actions/workflows/ci.yml/badge.svg)

Phase 1: the transaction ledger and everything derived from it.

The ledger is append-only. Holdings, tax lots and FIFO consumptions are not
stored as facts — they are computed from the transactions and can be rebuilt
at any time. A correction is never an edit; it is a reversing entry, and both
rows stay in the ledger forever.

Phase 2a adds market prices. Every equity, ETF and mutual fund can be valued
on any date, from free public sources. Phase 2c adds a web app over all of it.
There are no returns and no tax engine yet; those are Phases 3 and 4.

---

## Running it

### Prerequisites

Already installed on this machine:

- **Colima** providing Docker (not Docker Desktop — its download is blocked here)
- **Python 3.12** via Homebrew, with a virtualenv at `.venv/`
- **PostgreSQL 16** running as a container

### Start from cold

```bash
cd ~/Developer/playground/portfolio-manager
make dev                          # Colima if needed, Postgres, migrations, API, web UI
```

`make dev` runs `scripts/dev.sh`: it starts Colima if `docker info` fails, brings
up Postgres on :5432, applies the migrations, then runs the API on
127.0.0.1:8000 (with `--reload`) and the Vite dev server on 127.0.0.1:5173. Leave
it running while you poke at the code. Open **<http://127.0.0.1:5173>** for the
app and **<http://127.0.0.1:8000/docs>** for the API.

In a second terminal, load the demo and its prices:

```bash
.venv/bin/python scripts/seed_demo.py
.venv/bin/ledger prices fetch     # needs internet; the last week of prices
.venv/bin/ledger valuations rebuild
```

### Stop

```bash
# Ctrl-C the `make dev` terminal (that stops the web UI and the API), then:
docker compose down        # add -v to delete the database volume too
```

### Build the Mac app

```bash
make app        # frontend, Postgres, the sidecar, its smoke test, then Ledger.app and a .dmg
```

`make app` runs `scripts/build_app.sh`, installs the verified `Ledger.app` into
`/Applications` (replacing the older copy), and ends by printing the `.dmg` path, under
`desktop/src-tauri/target/release/bundle/dmg/`. Quit Ledger first: the install step
refuses to replace a running app. `LEDGER_INSTALL=0 make app` builds without
installing, which is also the default when `CI` is set. It needs Rust (`cargo`), the Tauri
CLI (`cargo install tauri-cli --version '^2' --locked`), npm, and the virtualenv with
the desktop extra: `.venv/bin/pip install -c constraints.txt -e '.[desktop]'`. The
Postgres zip is downloaded once and kept in `build/postgres-cache/`. The build fails if
the copy of the sidecar inside the app differs in any byte from `dist/ledger-desktop/`,
or if EDB's signature on the bundled `postgres` no longer verifies. Pushing a `v*` tag
whose version matches `tauri.conf.json` builds the same `.dmg` in CI and attaches it to
a GitHub release; `docs/release-checklist.md` is what to check by hand first.

---

## What to look at

### The interactive API — <http://127.0.0.1:8000/docs>

Swagger UI. Every endpoint has a **Try it out** button that issues a real
request against the running server.

Four things worth trying, because each demonstrates a decision rather than a
feature:

**1. Money crosses the wire as a string.**
`GET /transactions` and look at `gross_amount`. It is `"162172.50"`, quoted —
not `162172.5`. A JSON number is parsed as a float by nearly every client,
which would defeat the exactness the whole stack is built on. Requests are
held to the same rule: post `"quantity": 240.5` (unquoted) and you get a 422.
An integer like `240` is fine — integers carry no fractional imprecision.

**2. The ledger refuses to delete.**
`DELETE /transactions/{id}` returns **405** with a message pointing at the
reverse endpoint. The route exists purely so the refusal explains itself; a
missing route would return 404, which reads as "no such transaction" rather
than "this ledger does not delete".

**3. A correction leaves a trail.**
`POST /transactions/{id}/reverse` books a mirror entry. The original is never
touched. Try reversing the same transaction twice — the second attempt is a
409. Try reversing a reversal — also a 409, because undoing a correction means
booking a fresh entry, not reversing the reversal.

**4. A dividend has an amount but no quantity.**
`POST /transactions` with `"txn_type": "DIVIDEND"`, `"amount": "5000"`,
`"taxes": "500"` and zero quantity/price. It returns `net_amount: "4500.00"` —
TDS reduces what arrives. On a purchase the same fees would be *added* to the
outlay.

**5. Holdings at market value, on any date.**
`GET /positions?as_of=2025-03-31` values every holding at the latest price on
or before that date, and says how old the price is: `price_date` travels with
`price`, and `stale` is true beyond 5 days. A holding with no price comes back
with `null`s for its value — never `0`, which would read as worthless.

`GET /valuations?from=&to=` is the daily series (run `ledger valuations
rebuild` first), `GET /prices/{id}` is one instrument's price history, and
`GET /instruments` lists every instrument.

The web app is built on a few more endpoints:

- `GET /portfolio/summary?as_of=` — net worth, cost, gain and the allocation by
  asset class.
- `GET /holdings?as_of=` — every open position with its instrument, account,
  gain % and weight.
- `GET /lots?instrument_id=&account_id=&as_of=` — open tax lots on `as_of` (by
  default today in India), oldest first.
- `POST /prices/fetch` — what `ledger prices fetch` does, then refreshes the
  daily series. A source that fails is reported in the body, with a 200.
- `GET /transactions` takes `account_id`, `instrument_id`, `txn_type`, `from`
  and `to`, lists newest first, and carries `reversed_by` on a row that has
  been reversed.

A write that cannot stand — selling more than is held, or reversing a buy that
a later sell depends on — is refused with a 422, even when the sell is dated in
the future. The daily series is rebuilt after every write.

### The CLI

```bash
.venv/bin/ledger positions            # holdings derived from the ledger
.venv/bin/ledger recompute            # rebuild all derived state
.venv/bin/ledger recompute --instrument INFY   # just one holding
```

`recompute` is the interesting one. It deletes every tax lot and consumption
and rebuilds them from the transactions alone. Run it twice — the numbers do
not move. That is the property the whole design rests on: if derived state is
ever wrong, you throw it away and recompute.

`positions` never touches the derived tables; it replays the ledger live. It
values holdings as of today by default, so a trade dated in the future is not
included.

### Upgrading an existing database

After pulling a newer version, run `.venv/bin/alembic upgrade head`, then
`.venv/bin/ledger valuations rebuild` once: older `daily_valuations` rows
predate the ex-date and adjusted-price flag columns. If the NIFTY50 instrument
still has the symbol `^NSEI`, re-seed it or update its symbol to `Nifty 50`
(the NSE index name the index source looks up).

The CLI's `ledger prices fetch` and `ledger prices backfill` do not rebuild the
daily series; the web app's Refresh prices does. After a CLI backfill, run
`ledger valuations rebuild`.

### The database

```bash
docker compose exec db psql -U ledger -d ledger
```

```sql
-- the immutable record, including the mistake and its reversal
SELECT txn_type, trade_date, quantity, price, net_amount,
       reverses_txn_id IS NOT NULL AS is_reversal
FROM transactions ORDER BY trade_date, created_at;

-- derived from it: lots, with what remains of each
SELECT instrument_id, acquired_on, original_quantity,
       remaining_quantity, total_cost, is_closed
FROM tax_lots ORDER BY acquired_on;

-- try to cheat. the database refuses.
UPDATE transactions SET quantity = 1;
DELETE FROM transactions;
```

Both of those last two raise
`transactions is append-only: book a reversing entry instead of UPDATE`.
That is a trigger, not application code — nothing can route around it.

---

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
| BSE-only equity | BSE bhavcopy, as traded | `exchange = "BSE"` and an `isin`, or `exchange = "NSE"` for one NSE has never priced |
| Mutual fund | AMFI (latest NAV), mfapi.in (history) | `amfi_scheme_code` |
| Benchmark index | NSE index file (`ind_close_all_DDMMYYYY.csv`) | `exchange = "INDEX"` and the NSE index name as `symbol`, such as `Nifty 50` |

**Prices are stored as traded, never adjusted** for later splits or bonuses.
The ledger already applies those to quantity, so an adjusted price would count
each one twice and halve every earlier valuation. That is why equities are
priced only from the exchanges' bhavcopies, never from a source that adjusts them.

**BSE is a fallback, never a second opinion.** Imported equities are all marked
NSE, so a stock listed only on BSE (NSE Ltd's own shares, for one) never
appears in NSE's file. After NSE, BSE's file is read for instruments marked BSE
and for NSE-marked ones that have no NSE price at all; once NSE has priced an
instrument, BSE never touches it. BSE answers a holiday with a web page rather
than a 404, so it is only asked about days NSE recorded as trading (or weekdays
NSE has no record of), and a missing BSE file is a failure that is retried.

**The ex-date rule.** A valuation sometimes has to use a price from before a
split or bonus's ex-date, because no later price exists yet. Quantity has
already been scaled by then, so that price is scaled too, for the valuation
only, and flagged `ADJUSTED` (`adjusted` in the API, an "adjusted" badge in the
web app). The stored price is never changed.

**Backfill is slow, and safe to interrupt.** It downloads one bhavcopy and one
index file per calendar day, pausing between requests, so five years takes
around an hour. The fetch log records each day as it completes; a re-run skips those and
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

After upgrading an existing database, run `ledger recompute` to fill the new
`tax_lots.remaining_cost`.

Re-running `seed_demo.py` erases fetched prices with everything else.

## The demo data

`scripts/seed_demo.py` loads one Zerodha account and three holdings, chosen so
each entry shows something a plain holdings table could not do. Every trade
is dated on a real trading day at HDFC Bank's or Infosys's real NSE close,
and both bonuses are the real ones each stock paid, at the real ex-date — so
the demo reads true once real prices are fetched.

| What | Why it is there |
|---|---|
| HDFC Bank: 240 @ ₹1,551.95, then 180 @ ₹1,649.90 | two lots at different costs |
| HDFC Bank: sell 300 @ ₹2,012.20 | FIFO spans both lots — the first is consumed whole, the second partially |
| HDFC Bank: a real 1:1 bonus (ex-date 2025-08-26) | doubles the remaining units at zero cost; cost is conserved exactly |
| HDFC Bank: ₹5,000 dividend, ₹500 TDS | an amount with no quantity; nets to ₹4,500 |
| Infosys: 150 @ ₹1,081.15, then a real 1:1 bonus (ex-date 2018-09-04) | 150 units become 300, cost stays exactly ₹1,62,172.50 |
| Infosys: a 9,999-unit "fat finger", then its reversal | both rows live in the ledger; neither affects any position |
| HDFC Flexi Cap Fund: 59.8562 units | a mutual fund, in fractional units |
| NIFTY 50 | a benchmark: priced, never held |

After seeding, and before any prices are fetched, `ledger positions` shows
each holding at cost, with a dash for its value:

```
ZERODHA    HDFCBANK       qty=      240.0000 cost=     198000.00 price=           - on=         - value=             - gain=           -
ZERODHA    HDFCFLEXI      qty=       59.8562 cost=     100000.08 price=           - on=         - value=             - gain=           -
ZERODHA    INFY           qty=      300.0000 cost=     162172.50 price=           - on=         - value=             - gain=           -
total      value=          0.00 cost=     460172.58 gain=        0.00 unpriced=3 stale=0 adjusted=0
```

HDFC Bank: 420 bought and 300 sold leaves 120, then the 1:1 bonus doubles
that to 240 — at the same ₹1,98,000 cost, because a bonus adds units at zero
cost. Infosys: 150 units become 300 after its own 1:1 bonus, at the same
₹1,62,172.50 total cost — a bonus changes how many units you hold, never what
you paid. Run `ledger prices fetch` and the dashes fill in.

---

## The web app

Open <http://127.0.0.1:5173> after `make dev`. It is bound to 127.0.0.1 and has
no login: that arrives in Phase 5, so do not expose it. Money is a decimal
string from the API to the screen and is never converted to a floating-point
number in the browser; the one exception is the chart code, which converts to
plot and nothing else.

**Navigation** — a fixed top bar carries the *Ledger* wordmark (back to the
Dashboard), the page tabs (Dashboard, Holdings, Accounts, Transactions, Import,
Setup), the NIFTY 50 ticker (from 1024px up) and the theme toggle. Below 768px
the tabs move to a bottom bar, and the theme toggle lives under *More*. A
holdings panel (last close and day change per holding; click one to open it)
sits at the left of every page from 1100px up; between 768px and 1100px a
*Holdings* button in the top bar opens it as a drawer. From 768px up, ⌘K
searches instruments and accounts; index instruments are listed under
"Indices".

**Dashboard** — net worth, amount invested, unrealized gain and the **Day's
change**, how fresh the prices are, a portfolio-value chart over a choosable
range, the allocation by asset class and a list of the accounts that hold
something, with their value and day change. *Refresh prices* fetches the latest prices and rebuilds
the series.

**Holdings** — every open position grouped by asset class, sortable, with
quantity, cost, last close, value, gain, gain % and day change % (*Day %*),
and a subtotal per group. Expand a row to see its open tax lots. A price that is stale,
missing or adjusted is badged rather than hidden.

**Accounts** — every account, including empty ones; inactive accounts are
muted and listed after the active ones, which are ordered by value. Each shows its value, invested amount, gain, day change and holdings count. Open one for its own header, holdings and transactions; the
Back button returns to the page you came from.

**Instrument** — one instrument: its header with last close and day change,
its price chart with your trades marked on it, the position per account, its
open lots and its transactions. Index instruments show only the header and
chart.

**Transactions** — the whole ledger, newest first, filterable by account,
instrument, type and date. Add a transaction here, or reverse one; a reversed
row stays in the list, linked to its reversal.

**Accounts & instruments** — create accounts and instruments, including the
fields each price source needs (the ISIN, the AMFI scheme code, the index
name).

### Day change

Day change is the move since the previous close, for the units you hold:

- Units you held at the previous close earn `units x (close - previous close)`.
- Lots acquired after the previous close and on or before the latest price
  date earn `units x (close - your cost per unit)`, so a same-day buy does not
  claim yesterday's move (Kite's rule). Lots dated after the latest price
  contribute nothing.
- Units sold that day are no longer a holding and are not shown; there is no
  realised day P&L in this version.
- The percentage is the change over the value at the previous close of the
  units held then, plus the cost of units bought since.
- With fewer than two stored closes, or no close at all, the screen shows a
  dash; so does a price that is split-adjusted.

**Splits and bonuses.** Prices are stored as traded, so on the ex-date the
previous close is first scaled to the new share count (a 1:2 split halves it; a
1:1 bonus halves it) and bonus units count as held at the previous close.
Without this a split would show a false 50% loss.

**"Day's change", not "Today".** Each holding uses its own last two closes: a
share may be priced today and a mutual fund only up to yesterday. The portfolio
total adds those up, so it is labelled *Day's change* (hover for "since each
holding's previous close"), and a stale price keeps its stale marker.

### NIFTY ticker and theme

The top bar shows NIFTY 50 with its last close and day change. It is the
`Nifty 50` index instrument (`exchange = "INDEX"`), created by a migration if
missing and priced by the NSE index source; with no price yet it shows a dash
rather than an error. Click it for the index chart. SENSEX is future work: it
needs a BSE index source, and the ticker is built to list more than one index.

To keep the ticker current the app fetches the NSE index closes (a few extra
requests) on its first launch and on every price refresh. A first launch with
no network therefore shows a refresh failure; the app still works from stored
prices once it is back online and you refresh.

The desktop app refreshes prices in the background when it opens and the
newest close is older than the last weekday. Today's closes appear only in the
evening, so to avoid re-reading the same week on every relaunch it skips that
launch refresh if any price fetch (a launch or the Refresh prices button) ran
in the last 3 hours. Refresh prices always fetches.

The theme toggle in the top bar cycles light, dark and system, and the choice
is remembered per browser. The dark class is set before the app loads, so there
is no flash of the wrong theme.

### Import your Zerodha holdings

1. In Zerodha Console, go to Portfolio → Holdings and download the `.xlsx`.
2. In the app, open Transactions → Import. Pick an empty demat account and the
   file. A Zerodha client can be imported into only one account at a time.
3. Review the preview. Instruments the ledger has not seen yet are created; you
   can change their asset class before importing. Warnings are things worth a
   look but do not stop the import; blockers do, and each one says what to fix.
4. Click Import.

Holdings start on the statement date, so their holding period starts there
too. The long-term quantity in the report is kept for later. Prices for the
newly created instruments are fetched in the background, from the statement
date.

You can undo an import straight after running it. Once you have entered later
transactions in that account, undo is refused.

### Installing the Mac app

1. Download `Ledger_<version>_aarch64.dmg` from the GitHub release. It is for Apple
   silicon Macs on macOS 13 or later.
2. Open it and drag **Ledger** to **Applications**.
3. The build is not signed with an Apple Developer ID, so macOS refuses a plain
   double-click the first time ("Apple could not verify Ledger"). Either
   right-click **Ledger** in Applications, choose **Open**, then **Open** again (on
   macOS 15 and later: try to open it once, then **System Settings → Privacy &
   Security → Open Anyway**); or run once in Terminal:

   ```bash
   xattr -dr com.apple.quarantine /Applications/Ledger.app
   ```

   After that it opens normally. The first open after installing can take around
   30 seconds while macOS checks the bundled programs. The window shows "Starting
   Ledger…" meanwhile; only after 60 seconds does it say "Ledger is taking too long
   to start", and it still opens if the start finishes later.

The app runs its own private Postgres and serves the web app to its window, on
127.0.0.1 only. Quitting the app (⌘Q or closing the window) stops both. Opening it a
second time brings the existing window forward.

**Where your data lives.** Everything is in `~/Library/Application Support/Ledger/`:
`pgdata/` (the database), `backups/`, `logs/` (`api.log`, `postgres.log`) and
`config.json` (the database password the app generated; keep it with `pgdata/`).
Deleting or replacing the app leaves this folder alone, so a reinstall or an upgrade
finds your data where it was. To start over from nothing, quit the app and delete the
folder.

**Backups.** The app backs up its database with `pg_dump` into `backups/`:

- `daily-YYYY-MM-DD.dump` on the first launch of each day; the newest 7 are kept.
- `pre-upgrade-<revision>.dump` just before a new version upgrades the database
  schema, named after the schema it is leaving; the newest 3 are kept. If the upgrade
  fails, the error the app shows names this file.

Backups are never restored automatically. To restore one by hand, quit Ledger, move
the current database aside, and import the backup into the now-empty app. The import
restores it with the app's bundled `pg_restore`, upgrades it to the app's schema if it
is older, and rebuilds the valuation series:

```bash
cd ~/Library/Application\ Support/Ledger
mv pgdata pgdata.before-restore
/Applications/Ledger.app/Contents/Resources/ledger-desktop/ledger-desktop \
  desktop import-dump backups/daily-2026-11-28.dump
```

Once the app looks right, delete `pgdata.before-restore`. To undo instead, quit the
app, delete `pgdata` and rename `pgdata.before-restore` back to `pgdata`.

Your existing Docker ledger can be moved in the same way, once: see the next
section.

### Moving your data into the app

The Mac app keeps its own private database; it does not read the Docker one.
To carry your existing ledger over, once:

1. With the Docker Postgres up (`make dev` starts it), dump the dev database from the repo folder:

   ```bash
   docker compose exec -T db pg_dump -U ledger -Fc ledger > ledger.dump
   ```

2. Quit Ledger (the import refuses with "Close Ledger first." while it is open),
   then import the dump:

   ```bash
   /Applications/Ledger.app/Contents/Resources/ledger-desktop/ledger-desktop desktop import-dump ledger.dump
   ```

It prints how many transactions came over and how many daily valuation rows it
rebuilt. The dump is restored as is, upgraded to the app's schema if it is
older, and the valuation series is rebuilt, the same as `ledger valuations rebuild`.

This is a one-time move, not a sync. If the app already holds any account,
instrument or transaction, the import is refused and nothing changes. If the
dump will not restore, the app's database is left empty, so its next launch is a
clean first run. Your dump file and the Docker database are never modified.

---

## Running the tests

```bash
make test           # backend ruff + pytest, then frontend lint, typecheck and unit tests
make test-backend   # just the backend (ruff, then .venv/bin/pytest)
make test-frontend  # just the frontend lint, typecheck and unit tests
make e2e            # Playwright against ledger_e2e
make openapi        # regenerate the API snapshot and the frontend types
make app            # build Ledger.app and the .dmg, install to /Applications (see "Build the Mac app")
```

The backend suite runs against its own `ledger_test` database, created on first run,
and never touches `ledger`. That matters: the fixtures `TRUNCATE` every table
before each test. A guard refuses to run against any database whose name does
not end in `_test`, so a misconfiguration stops the suite rather than erasing
your data. Point it elsewhere with `TEST_DATABASE_URL`.

`make e2e` drives the real web app in a browser. It resets and reseeds
`ledger_e2e` on every run, starts its own API on :8001 and Vite on :5174, and
never touches `ledger`.

CI (GitHub Actions, `.github/workflows/ci.yml`) runs the same three suites —
backend, frontend and e2e — against a Postgres 16 service on every push and
pull request. The desktop tests run there too, with the Ubuntu Postgres 16
binaries (`LEDGER_PG_BIN`); the ones that need the bundled macOS Postgres or a
built UI skip with the reason. A `v*` tag also runs the `release` job on a macOS
runner: `make app`, then a GitHub release with the `.dmg`.

The desktop tests use `postgres/bin` (from `scripts/fetch_postgres.py`) or
`$LEDGER_PG_BIN`, and skip when neither has Postgres.

Run `make openapi` after any API change. The frontend's request types are
generated from the committed OpenAPI snapshot, and a backend test fails until
the snapshot is regenerated.

---

## Where things live

```
backend/src/ledger/
  domain/        pure financial logic — no database, network, clock or config
    money.py     Decimal quantization; rejects float and non-finite input
    fifo.py      FIFO lot matching, exact fee allocation
    replay.py    turns the transaction ledger into lots and positions
  models/        SQLAlchemy ORM, all money columns NUMERIC
  repositories/  persistence only, and they never commit
  clock.py       the one place the application reads the clock
  pricing/       price-source adapters: NSE (equities and indices), BSE, AMFI, mfapi
  services/      booking, corrections, recompute, prices, valuation
  api/           FastAPI routers
  desktop/       the Mac app's sidecar: private Postgres, backups, migrations, import
docs/superpowers/
  specs/         the design this was built from
  plans/         the implementation plans
  design/        screen mockups
frontend/        the web app: React, TypeScript, Vite
desktop/
  ledger-desktop.spec   PyInstaller build of the sidecar
  src-tauri/            the Tauri shell (Ledger.app)
scripts/
  seed_demo.py   the demo portfolio above
  dev.sh         what `make dev` runs
  build_app.sh   what `make app` runs
docs/release-checklist.md   what to check by hand before a release
```

The `domain/` layer imports nothing but the standard library. That is what
makes the financial maths testable without a database, and it is worth
preserving.

---

## Troubleshooting

**`docker: Cannot connect to the Docker daemon`** — run `colima start`. This
machine uses Colima; Docker Desktop's installer is blocked here, so do not try
to install it.

**`port 8000` or `port 5173` already in use** — `make dev` stops with a message
naming the port. Find what holds it with `lsof -nP -iTCP:8000 -sTCP:LISTEN`
(or `:5173`), stop that process yourself, and run `make dev` again.

**Tests fail with connection refused** — Postgres is not up.
`docker compose up -d --wait`.

**`docker context` points somewhere unexpected** — this machine also has a
`winbox` context for a remote Docker over VPN. `docker context use colima` to
come back.

---

## Known gaps

Recorded honestly rather than discovered later, from the Phase 1 review notes.

- `TRANSFER_IN`/`TRANSFER_OUT` and `MERGER_IN`/`MERGER_OUT` are wired into the
  derivation but untested. A broker-to-broker transfer currently fabricates a
  realized gain and resets the holding period. Booking one is not safe yet.
- A `SPLIT` or `BONUS` booked with no ratio is accepted by the API and then
  breaks `recompute` for that instrument until a reversing entry is booked.
- Negative quantities are accepted and then silently ignored by derivation.
- `apply_corporate_action` has no CLI or API entry point — the demo script
  calls it directly.
- Two lots opened by a single batch-import transaction share a `created_at`
  and so order arbitrarily against each other. Booking one at a time is fine.
