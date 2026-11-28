# Ledger as a Mac App — Design

**Date:** 2026-11-28
**Status:** Draft, awaiting approval
**Builds on:** `2026-09-20-portfolio-platform-design.md`, `2026-10-07-phase-2c-frontend-v1-design.md`

## 1. Intent

Ledger today runs only as a developer setup: Colima, Postgres in Docker, a
`--reload` API and the Vite dev server, started with `make dev`. The goal is a
**double-clickable Mac app** that runs the same backend and UI with none of that,
so the project is something that ships, not just something that runs.

Why now: the owner is switching from a fintech Java role to SDE / AI engineer
roles. This project is the portfolio piece. AI features (Phase "AI layer") come
**after** the app ships, so they land on a stable, tested, installable base.

Two parts, in order:

1. **Ship-ready baseline.** The existing features merged, cleaned up and run by CI.
2. **Mac packaging.** A Tauri app that bundles the UI, the Python API and its own Postgres.

## 2. Goals

- One `Ledger.app` that starts with a double-click and needs no Docker, Colima,
  Homebrew Python or Node installed.
- Every existing feature (Phases 1, 2a, 2c) works the same in the app as under `make dev`.
- Data lives in `~/Library/Application Support/Ledger/` and survives app updates
  and reinstalls.
- The full test suite runs in CI on every push.
- `make dev` keeps working exactly as it does now for day-to-day development.

## 3. Non-goals

- Windows, Linux, Intel Macs (Apple Silicon `arm64` only).
- Mac App Store distribution.
- An auto-updater. A new version is installed by replacing the app.
- New portfolio features: Phase 2b (accruals, manual marks), 3 (returns), 4 (tax),
  5 (import), and the AI layer are all out.
- Login / auth. It is a single-user app on the owner's own machine.

## 4. Anti-goals (failure even if it "works")

- **Any loss of exactness.** The decimal-only rule, the append-only trigger and
  reversing-entry corrections stay exactly as they are. No backend logic is
  rewritten to suit packaging.
- **Losing data.** An app update, crash or forced quit must never lose or corrupt
  the ledger.
- **Two code paths.** The app must not run a different backend or a forked UI from
  what `make dev` and the tests exercise.
- **A launcher that only works on this Mac** because it leans on Colima, Homebrew or
  the repo checkout.

## 5. Approaches considered

| | Approach | Trade-off | Verdict |
|---|---|---|---|
| A | **Tauri + PyInstaller'd API + bundled Postgres 16** | Keeps every line of backend logic and all 431 tests valid. Heavier app (~150 MB), more packaging work | **Chosen** |
| B | Tauri + SQLite | Smaller, simpler runtime. But SQLite has no true decimal type; money columns, the append-only trigger and the price upserts would all need rework, putting exactness at risk | Rejected: conflicts with anti-goal 1 |
| C | Launcher that starts Colima + Docker Postgres + API | Fast to build, but depends on this Mac's dev setup | Rejected: not shippable |

Electron was considered for the shell instead of Tauri. It would mean a far larger
app and nothing gained, since the UI is already a plain web build.

## 6. Part 1 — Ship-ready baseline

1. **Merge history.** `phase-1-ledger-foundation` → `main`, then
   `phase-2c-frontend-v1` → `main`. Everything below happens on branches off `main`.
2. **GitHub remote.** Push the repo to GitHub (visibility: see §10).
3. **CI (GitHub Actions).** Backend: ruff + pytest against a Postgres 16 service
   container. Frontend: lint, typecheck, Vitest. E2E: Playwright against the e2e
   database. Runs on every push and PR.
4. **Close the review follow-ups** listed after Phase 2c:
   - NAVs shown at 2 dp → show the precision the price source gives (MF NAVs to 4 dp).
   - Dialog has no focus trap → trap focus, return it on close, Esc closes.
   - Concurrent writes can 500 → return a clear 409 "try again" instead (never corrupt; already true).
   - `POST /prices/fetch` would 500 if a legacy future-dated oversell exists → report it in the fetch report like other source problems.
   - Index-conflict detail making CLI `prices fetch` exit 1 for a week → treat it as a warning, exit 0.
   - Transactions type filter only offers the six form types → offer every `TxnType`.
   - npm audit dev-only vulns → upgrade Vitest when the test suite allows it; not a blocker.
5. **UI pass.** Walk every screen at laptop and phone width and fix what looks
   broken or unfinished. Each fix is listed in the plan with a before/after
   screenshot. No redesign.

## 7. Part 2 — Mac packaging

### 7.1 Shape of the running app

```
Ledger.app
 ├─ Tauri shell (Rust, minimal)        native window, menu, app lifecycle
 │     spawns ↓, waits for "ready <port>", opens window at http://127.0.0.1:<port>/
 ├─ ledger-desktop  (PyInstaller binary of the existing backend)
 │     1. start bundled Postgres on a free loopback port (initdb on first run)
 │     2. alembic upgrade head
 │     3. daily backup (pg_dump)
 │     4. uvicorn: API under /api + the built frontend as static files
 └─ postgres/  (relocatable Postgres 16 arm64 binaries)

~/Library/Application Support/Ledger/
 ├─ pgdata/      the database cluster
 ├─ backups/     pg_dump files, last 7 kept
 └─ logs/        api.log, postgres.log
```

**Who manages what.** The Python sidecar owns Postgres, migrations and the API.
Tauri only starts the sidecar, shows the window and stops the sidecar on quit.
This keeps the Rust code to a few dozen lines and puts the interesting logic in
Python, where it can be tested with pytest. *(My call: keeps the stack in the
language the owner is learning.)*

### 7.2 Serving the UI

The frontend already calls the API at `/api/...` (today via the Vite proxy). In
the app, FastAPI serves both: routers mounted under `/api`, and `frontend/dist`
as static files with an SPA fallback to `index.html`. The window loads
`http://127.0.0.1:<port>/`, so the UI and API share an origin: no CORS, and the
existing `TrustedHostMiddleware` loopback guard still applies unchanged.

Under `make dev` nothing changes: routers stay at the root and Vite proxies
`/api`. The `/api` mount for the desktop build is a config switch, not a second app.
*(My call.)*

### 7.3 Startup and shutdown

- Ports: Postgres and the API each take a free loopback port per launch, so
  nothing clashes with a running `make dev`.
- First run: `initdb` into `pgdata/` with a generated password stored in
  `Application Support/Ledger/config.json`; create the `ledger` database; migrate.
- Every launch: if `postmaster.pid` is stale (crash or forced quit), recover
  cleanly; take a backup if none exists for today; prune daily backups to the last 7; then migrate.
- **Upgrade safety.** If the database's Alembic revision differs from the app's
  head, take a `pre-upgrade-<old-rev>.dump` backup *before* migrating. These are
  kept separately from the daily seven, last 3 kept. If a migration fails, the
  app does not start: the error view names the failure and the backup file. It
  never restores automatically. *(My call: a silent restore could discard data
  the owner wants to keep; refusing to start is the safe failure.)*
- The sidecar prints `ready <port>` once `/api/health` answers. Tauri shows a small
  loading view until then, and an error view with "Open logs" if it does not arrive
  within 30 seconds.
- Quit (⌘Q, window close, or menu): Tauri signals the sidecar, which stops
  uvicorn and runs `pg_ctl stop -m fast`. If Tauri dies, the sidecar notices its
  parent is gone and shuts down the same way.

### 7.4 Prices in the app

Same as today: the Refresh prices button. Additionally, on launch, if the newest
price is older than the last weekday (there is no holiday calendar yet; a fetch
on a holiday simply finds nothing new), the app runs the same fetch in the
background and the dashboard's freshness indicator shows it updating. No
scheduler. *(My call: the app is not running at a fixed time, so on-launch is the
trigger that matches how it is used.)*

### 7.5 Moving existing data in

A one-off `ledger desktop import-dump <file>` restores a `pg_dump` taken from the
Docker dev database into the app's database (only when the app database is
empty), then runs `valuations rebuild`. Documented in the README. Required, see §10.

### 7.6 Building

- `make app` builds the frontend, runs PyInstaller for `ledger-desktop`, fetches
  pinned Postgres 16 arm64 binaries (checksum-verified), and runs `tauri build`
  to produce `Ledger.app` and a `.dmg`.
- Postgres binaries must be relocatable (no absolute `/opt/homebrew` dylib
  paths). Choosing the source is left to the builder; candidates are the
  zonky `embedded-postgres-binaries` darwin-arm64 archive and Postgres.app's
  bundle. The PostgreSQL license allows bundling.
- CI gains a macOS job that runs `make app` on tagged releases and attaches the `.dmg`.
- Signing: unsigned / ad-hoc only (see §10).

### 7.7 Testing the packaging

- pytest for the sidecar's lifecycle logic (port choice, first-run init, stale
  pid recovery, backup pruning) with Postgres binaries in a temp directory.
- A smoke test that launches the built app's sidecar, waits for `ready`, hits
  `/api/health` and `/`, and shuts it down cleanly. Runs in the macOS CI job.
- A manual release checklist: fresh install, upgrade over a previous version with
  data, force-quit then relaunch, delete app then reinstall (data still there).

## 8. Constraints

- Python 3.12, FastAPI, SQLAlchemy, Alembic and Postgres 16 stay as they are.
- The domain core stays pure; nothing in this work touches `domain/`.
- All app data under `~/Library/Application Support/Ledger/`; nothing written
  inside the `.app` bundle.
- Loopback only. No port is ever bound to a non-loopback address.

## 9. Left to the builder

- Source of the relocatable Postgres binaries (§7.6).
- PyInstaller mode (one-file vs one-dir) and how static files are located inside it.
- Tauri project layout (`desktop/` at the repo root is suggested) and Tauri v2 sidecar config.
- Exact wording and look of the loading and error views, within the existing UI style.

## 10. Owner decisions

- **Audience: the owner's Mac only.** The build is unsigned (ad-hoc signed by
  Tauri). The README explains opening it the first time (right-click → Open, or
  `xattr -dr com.apple.quarantine`). No Developer ID, no notarization, no
  first-run demo mode. Signing can be added later without design changes.
- **Repo: public on GitHub.** Before the first push, audit the full history and
  test fixtures for personal data (real holdings, account numbers, `.env`
  contents). If anything turns up, it is removed from history *before* the push.
  The audit result is reported to the owner, and the push waits for the owner's go-ahead.
- **Real data lives in the app.** Once it ships, the app's database is the
  record. §7.5's `import-dump` is required: a one-time cutover from the Docker
  database, refused if the app database is not empty. The Docker database then
  serves development and tests only, on demo data. There is no sync between them.
