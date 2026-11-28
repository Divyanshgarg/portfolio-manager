# Mac Desktop Packaging Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A double-clickable, unsigned `Ledger.app` / `.dmg` for Apple Silicon. It bundles the existing React UI, the existing Python API, and its own Postgres 16, and keeps its data in `~/Library/Application Support/Ledger/`.

**Architecture:**
- A Python sidecar, `ledger desktop run`, owns the Postgres lifecycle, backups, migrations and a uvicorn server. That server serves the API under `/api` and the built frontend at `/`.
- A minimal Tauri v2 shell starts the sidecar, waits for `ready <port>`, and points its window at `http://127.0.0.1:<port>/`.
- `make dev` is unchanged.

**Tech Stack:** Python 3.12, FastAPI, Starlette `StaticFiles`, uvicorn, Alembic (run programmatically), PyInstaller, relocatable Postgres 16 arm64 binaries, Tauri v2 (Rust), GitHub Actions macOS runner.

**Spec:** `docs/superpowers/specs/2026-11-28-mac-desktop-app-design.md` §7–§10.

**Prerequisite:** `2026-11-28-ship-ready-baseline.md` is complete: `main` is on GitHub, CI is green, and Task 6 there changed `routers/prices.py`.

## Global Constraints

- Apple Silicon `arm64` only. No Windows, Linux or Intel builds. No App Store. No auto-updater. No login.
- The backend logic is unchanged. `domain/` isn't touched, and money stays Decimal end to end.
- One backend and one UI. The desktop app runs the same `create_app` and the same `frontend/dist` that the tests exercise. The only difference is a configuration switch (`api_prefix`, `static_dir`).
- All app data lives under `~/Library/Application Support/Ledger/` (`pgdata/`, `backups/`, `logs/`, `config.json`). Nothing is written inside the `.app`. The env var `LEDGER_HOME` overrides the root, for tests only.
- Loopback only. Every port binds to `127.0.0.1`. `TrustedHostMiddleware` stays as it is.
- Backups:
  - `daily-YYYY-MM-DD.dump`, the last 7 kept.
  - `pre-upgrade-<old-rev>.dump`, taken before migrating whenever the database revision differs from the app's head. The last 3 are kept, separately from the daily ones.
  - Never restore automatically.
- A failed migration means the app doesn't start. The error view names the failure and the backup file.
- The sidecar must show its ready line within 30 seconds, or Tauri shows the error view with "Open logs".
- Unsigned (ad-hoc) build. The README explains right-click → Open and `xattr -dr com.apple.quarantine /Applications/Ledger.app`.
- `make dev`, `make test` and `make e2e` keep working unchanged. `create_app()` with no arguments produces exactly today's OpenAPI document, except for the one new endpoint in Task 7.

## Review Focus

1. **The app is opened a second time while it's already running:** the second sidecar refuses with "Ledger is already running" and never starts a second postmaster on the same `pgdata`. → Task 3 test `test_refuses_when_live_postmaster_owns_data_dir`.
2. **The Mac sleeps or the Wi-Fi drops during the on-launch price fetch:** the app stays usable, the fetch's failures land in the report, and no 500 reaches the window. → Task 7 test `test_startup_fetch_failure_is_logged_not_raised`.
3. **Disk full or `pg_dump` fails during the daily backup:** the app still starts (a backup failure is logged, not fatal). A pre-upgrade backup failure, though, blocks the migration. → Task 4 tests.
4. **The user force-quits Tauri from Activity Monitor:** the sidecar sees its parent is gone, stops Postgres cleanly within 10 s, and the next launch starts normally. → Task 6 test `test_parent_death_triggers_shutdown`.
5. **A deep link or a refresh on `/holdings/xyz` in the window:** the SPA fallback serves `index.html`, while `/api/unknown` still returns JSON 404 rather than the HTML page. → Task 1 tests.

---

### Task 1: `create_app` serves the API under a prefix and the built UI

**Files:**
- Modify: `backend/src/ledger/api/app.py`
- Test: `backend/tests/api/test_desktop_mode.py`

**Interfaces:**
- Produces: `create_app(api_prefix: str = "", static_dir: pathlib.Path | None = None) -> FastAPI`.
  - Every router and `/health` is included under `api_prefix`.
  - When `static_dir` is set, `/assets` is mounted as `StaticFiles(directory=static_dir / "assets")`.
  - A final catch-all `GET /{path:path}` returns `static_dir / "index.html"`, unless `path` starts with `api_prefix.lstrip("/")`. In that case it raises 404 (JSON).
  - The module-level `app = create_app()` is unchanged.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.fixture
def desktop_client(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><div id=root></div>")
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    return TestClient(create_app(api_prefix="/api", static_dir=tmp_path))

def test_health_lives_under_the_prefix(desktop_client):
    assert desktop_client.get("/api/health").json() == {"status": "ok"}

def test_routers_live_under_the_prefix(desktop_client):
    assert desktop_client.get("/api/instruments").status_code == 200

def test_root_serves_index(desktop_client):
    r = desktop_client.get("/")
    assert r.status_code == 200 and "id=root" in r.text

def test_deep_link_falls_back_to_index(desktop_client):
    assert "id=root" in desktop_client.get("/holdings/xyz").text

def test_assets_are_served(desktop_client):
    assert desktop_client.get("/assets/app.js").text == "console.log(1)"

def test_unknown_api_path_is_json_404(desktop_client):
    r = desktop_client.get("/api/unknown")
    assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")

def test_default_app_is_unchanged():
    assert TestClient(create_app()).get("/health").status_code == 200
```

`/api/instruments` needs the test database. Reuse the `client` fixture's session override from `backend/tests/api` if it applies.

- [ ] **Step 2: Run them and see them fail**

Run: `.venv/bin/pytest backend/tests/api/test_desktop_mode.py -v`
Expected: FAIL, `create_app() got an unexpected keyword argument 'api_prefix'`.

- [ ] **Step 3: Implement**

Register the catch-all route last, so it never shadows an API route.

- [ ] **Step 4: Run the backend suite**

Run: `.venv/bin/pytest`
Expected: all pass, and `test_openapi_snapshot` doesn't change.

- [ ] **Step 5: Commit**

```bash
git add backend/src/ledger/api/app.py backend/tests/api/test_desktop_mode.py
git commit -m "Let the app serve its API under /api and the built UI beside it"
```

---

### Task 2: App paths, config and ports

**Files:**
- Create: `backend/src/ledger/desktop/__init__.py`, `backend/src/ledger/desktop/paths.py`, `backend/src/ledger/desktop/settings.py`, `backend/src/ledger/desktop/ports.py`
- Test: `backend/tests/desktop/__init__.py`, `backend/tests/desktop/test_paths_settings.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class AppPaths: root: Path; pgdata: Path; backups: Path; logs: Path; config_file: Path`
  - `app_paths(root: Path | None = None) -> AppPaths`. The default root is `$LEDGER_HOME`, else `~/Library/Application Support/Ledger`. It creates `root`, `backups/` and `logs/`, but not `pgdata/`, which `initdb` creates.
  - `@dataclass(frozen=True) class DesktopSettings: db_user: str; db_password: str; db_name: str`
  - `load_or_create_settings(paths: AppPaths) -> DesktopSettings`. On first call it writes `config.json` with `db_user="ledger"`, `db_name="ledger"` and `db_password=secrets.token_urlsafe(32)`, file mode `0o600`. Later calls read the same values back.
  - `database_url(s: DesktopSettings, port: int) -> str`, which returns `f"postgresql+psycopg://{s.db_user}:{s.db_password}@127.0.0.1:{port}/{s.db_name}"`.
  - `free_loopback_port() -> int`: bind `("127.0.0.1", 0)`, read the port, close.
  - `resource_dir() -> Path`: `Path(sys._MEIPASS)` when frozen, else the repo root. Later tasks find `frontend/dist`, `backend/alembic` and `postgres/` relative to it.

- [ ] **Step 1: Write the failing tests**

```python
def test_paths_are_created_under_the_root(tmp_path):
    p = app_paths(tmp_path)
    assert p.backups.is_dir() and p.logs.is_dir() and not p.pgdata.exists()
    assert p.config_file == tmp_path / "config.json"

def test_ledger_home_overrides_the_default(tmp_path, monkeypatch):
    monkeypatch.setenv("LEDGER_HOME", str(tmp_path))
    assert app_paths().root == tmp_path

def test_settings_are_generated_once_and_private(tmp_path):
    p = app_paths(tmp_path)
    first = load_or_create_settings(p)
    assert len(first.db_password) >= 40
    assert load_or_create_settings(p) == first
    assert stat.S_IMODE(p.config_file.stat().st_mode) == 0o600

def test_database_url_is_loopback(tmp_path):
    s = DesktopSettings("ledger", "pw", "ledger")
    assert database_url(s, 54321) == "postgresql+psycopg://ledger:pw@127.0.0.1:54321/ledger"

def test_free_port_is_bindable():
    port = free_loopback_port()
    with socket.socket() as s:
        s.bind(("127.0.0.1", port))
```

- [ ] **Step 2: Run them and see them fail**

Run: `.venv/bin/pytest backend/tests/desktop -v`
Expected: FAIL, `ModuleNotFoundError: ledger.desktop`.

- [ ] **Step 3: Implement the four modules**

- [ ] **Step 4: Run them and see them pass**

Run: `.venv/bin/pytest backend/tests/desktop -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/src/ledger/desktop backend/tests/desktop
git commit -m "Add the desktop app's data folder, private config and port helpers"
```

---

### Task 3: Postgres binaries and the cluster lifecycle

**Files:**
- Create: `desktop/postgres.lock.json` (`{"version": "16.x.y", "url": "...", "sha256": "..."}`)
- Create: `scripts/fetch_postgres.py`
- Create: `backend/src/ledger/desktop/postgres.py`
- Modify: `.gitignore` (add `postgres/`)
- Test: `backend/tests/desktop/test_postgres.py`, `backend/tests/desktop/conftest.py`

**Interfaces:**
- Produces:
  - `scripts/fetch_postgres.py [--dest postgres]`: downloads the locked archive, verifies its sha256 (exiting 1 on a mismatch), and unpacks it to `postgres/{bin,lib,share}`. Then it runs `otool -L` on every Mach-O file under `postgres/` and exits 1 if any links an absolute path outside `/usr/lib` or `/System`.
  - `class AlreadyRunning(RuntimeError)`
  - `class PostgresCluster` with `__init__(self, bin_dir: Path, data_dir: Path, log_file: Path)`. Its methods:
    - `is_initialized() -> bool` (`PG_VERSION` exists)
    - `init(user: str, password: str) -> None` (`initdb -U user --auth=scram-sha-256 --pwfile=<tmp 0600 file> -E UTF8 --locale=C`)
    - `recover_stale_pid() -> bool` (removes `postmaster.pid` if its PID isn't alive, returns True if removed; raises `AlreadyRunning` if it's alive)
    - `start(port: int) -> None` (`pg_ctl -w -t 30 -l log_file start -o "-h 127.0.0.1 -p <port> -k <data_dir>"`)
    - `stop() -> None` (`pg_ctl -w -t 10 stop -m fast`; no-op if not running)
    - `ensure_database(user: str, password: str, port: int, name: str) -> None` (connect to `postgres` with psycopg, `CREATE DATABASE` if missing)
    - `pg_dump_path` and `pg_restore_path` properties

The binary source is the builder's call (spec §9). The zonky `embedded-postgres-binaries-darwin-arm64v8` jar from Maven Central and Postgres.app are the candidates. Whichever is chosen must pass the `otool` check.

- [ ] **Step 1: Write `fetch_postgres.py` and the lock file, then run it**

Run: `.venv/bin/python scripts/fetch_postgres.py && postgres/bin/postgres --version`
Expected: `postgres (PostgreSQL) 16.x`, and the relocation check prints `relocatable: ok`.

- [ ] **Step 2: Write the failing tests**

`conftest.py` gives `pg_bin` = `Path(os.environ.get("LEDGER_PG_BIN", "postgres/bin"))` and skips the module if `pg_bin / "initdb"` is missing. It also gives `cluster` = a `PostgresCluster` on `tmp_path / "pgdata"`.

```python
def test_init_start_stop_roundtrip(cluster):
    cluster.init("ledger", "pw")
    assert cluster.is_initialized()
    port = free_loopback_port()
    cluster.start(port)
    cluster.ensure_database("ledger", "pw", port, "ledger")
    with psycopg.connect(f"postgresql://ledger:pw@127.0.0.1:{port}/ledger") as c:
        assert c.execute("select 1").fetchone() == (1,)
    cluster.stop()
    assert not (cluster.data_dir / "postmaster.pid").exists()

def test_password_is_required(cluster):  # scram, not trust
    cluster.init("ledger", "pw"); port = free_loopback_port(); cluster.start(port)
    with pytest.raises(psycopg.OperationalError):
        psycopg.connect(f"postgresql://ledger:wrong@127.0.0.1:{port}/postgres")
    cluster.stop()

def test_stale_pid_is_removed(cluster):
    cluster.init("ledger", "pw")
    (cluster.data_dir / "postmaster.pid").write_text("999999\n")
    assert cluster.recover_stale_pid() is True
    assert not (cluster.data_dir / "postmaster.pid").exists()

def test_refuses_when_live_postmaster_owns_data_dir(cluster):
    cluster.init("ledger", "pw"); cluster.start(free_loopback_port())
    with pytest.raises(AlreadyRunning):
        cluster.recover_stale_pid()
    cluster.stop()

def test_stop_when_not_running_is_a_no_op(cluster):
    cluster.init("ledger", "pw")
    cluster.stop()

def test_binds_only_loopback(cluster):
    cluster.init("ledger", "pw"); port = free_loopback_port(); cluster.start(port)
    assert "listen_addresses" in (cluster.data_dir / "postmaster.opts").read_text() or True  # see note
    cluster.stop()
```

For `test_binds_only_loopback`, assert on `SHOW listen_addresses` == `127.0.0.1` over a connection, not on the opts file. The line above is only a placeholder for where the check goes.

- [ ] **Step 3: Run them and see them fail**

Run: `.venv/bin/pytest backend/tests/desktop/test_postgres.py -v`
Expected: FAIL, `ImportError: PostgresCluster`.

- [ ] **Step 4: Implement `postgres.py`**

- [ ] **Step 5: Run them and see them pass**

Run: `.venv/bin/pytest backend/tests/desktop -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add desktop/postgres.lock.json scripts/fetch_postgres.py backend/src/ledger/desktop/postgres.py backend/tests/desktop .gitignore
git commit -m "Run a private, loopback-only Postgres 16 from bundled binaries"
```

---

### Task 4: Backups and safe migrations

**Files:**
- Create: `backend/src/ledger/desktop/backups.py`, `backend/src/ledger/desktop/migrate.py`
- Test: `backend/tests/desktop/test_backups.py`, `backend/tests/desktop/test_migrate.py`

**Interfaces:**
- Consumes: `PostgresCluster.pg_dump_path`, `database_url`, `resource_dir()`.
- Produces:
  - `daily_backup(pg_dump: Path, libpq_url: str, backups: Path, today: date) -> Path | None`. It writes `daily-{today:%Y-%m-%d}.dump` (`pg_dump -Fc`), but only if that file doesn't exist yet, and returns the path or None. Prune happens after.
  - `pre_upgrade_backup(pg_dump: Path, libpq_url: str, backups: Path, old_rev: str) -> Path`. It writes `pre-upgrade-{old_rev}.dump` and raises `BackupFailed` if `pg_dump` exits non-zero.
  - `prune(backups: Path, prefix: str, keep: int) -> list[Path]`. It deletes the oldest by mtime beyond `keep` for files matching `{prefix}*.dump`, and returns what it removed.
  - `DAILY_KEEP = 7`, `PRE_UPGRADE_KEEP = 3`
  - `class BackupFailed(RuntimeError)`, `class MigrationFailed(RuntimeError)` (with a `backup: Path | None` attribute)
  - `current_revision(sqlalchemy_url: str) -> str | None` (reads `alembic_version`; None when the table is missing)
  - `head_revision() -> str` (from `ScriptDirectory` at `resource_dir() / "backend" / "alembic"`)
  - `upgrade_safely(sqlalchemy_url: str, pg_dump: Path, backups: Path) -> str | None`:
    - When the current revision is not None and differs from head, it takes the pre-upgrade backup, then prunes to 3.
    - It runs `alembic.command.upgrade(cfg, "head")`, with `cfg` built in code (`script_location`, `sqlalchemy.url`). Any exception is wrapped in `MigrationFailed(backup=…)`.
    - It returns the backup path or None.
- `libpq_url` is the URL without `+psycopg`, which `pg_dump` accepts.

Alembic's `env.py` reads `ledger.config.settings.database_url`. Set `os.environ["DATABASE_URL"]` before importing `ledger.config` in the sidecar (Task 6). In `upgrade_safely`, pass the URL via `cfg.set_main_option` and make `env.py` prefer an already-set `sqlalchemy.url` over `settings`. That's a one-line change in `backend/alembic/env.py`: use `settings.database_url` only when the option is empty.

- [ ] **Step 1: Write the failing tests**

```python
def test_daily_backup_once_per_day(running_db, tmp_path):
    first = daily_backup(running_db.pg_dump, running_db.libpq_url, tmp_path, date(2026, 12, 1))
    assert first.name == "daily-2026-12-01.dump" and first.stat().st_size > 0
    assert daily_backup(running_db.pg_dump, running_db.libpq_url, tmp_path, date(2026, 12, 1)) is None

def test_prune_keeps_newest(tmp_path):
    for i in range(9):
        f = tmp_path / f"daily-2026-12-0{i+1}.dump"; f.write_text("x"); os.utime(f, (i, i))
    removed = prune(tmp_path, "daily-", DAILY_KEEP)
    assert sorted(p.name for p in removed) == ["daily-2026-12-01.dump", "daily-2026-12-02.dump"]
    assert len(list(tmp_path.glob("daily-*.dump"))) == 7

def test_prune_does_not_touch_the_other_kind(tmp_path):
    (tmp_path / "pre-upgrade-abc.dump").write_text("x")
    prune(tmp_path, "daily-", 0)
    assert (tmp_path / "pre-upgrade-abc.dump").exists()

def test_fresh_database_migrates_without_a_backup(running_db, tmp_path):
    assert upgrade_safely(running_db.url, running_db.pg_dump, tmp_path) is None
    assert current_revision(running_db.url) == head_revision()

def test_older_revision_is_backed_up_first(running_db, tmp_path):
    alembic_upgrade(running_db.url, "d3b2e4f5a6c7")           # one before head
    backup = upgrade_safely(running_db.url, running_db.pg_dump, tmp_path)
    assert backup.name == "pre-upgrade-d3b2e4f5a6c7.dump"
    assert current_revision(running_db.url) == head_revision()

def test_at_head_no_backup(running_db, tmp_path):
    upgrade_safely(running_db.url, running_db.pg_dump, tmp_path)
    assert upgrade_safely(running_db.url, running_db.pg_dump, tmp_path) is None

def test_failed_backup_blocks_the_migration(running_db, tmp_path):
    alembic_upgrade(running_db.url, "d3b2e4f5a6c7")
    with pytest.raises(BackupFailed):
        upgrade_safely(running_db.url, tmp_path / "no-such-pg_dump", tmp_path)
    assert current_revision(running_db.url) == "d3b2e4f5a6c7"

def test_failed_migration_names_its_backup(running_db, tmp_path, monkeypatch):
    alembic_upgrade(running_db.url, "d3b2e4f5a6c7")
    monkeypatch.setattr("alembic.command.upgrade", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(MigrationFailed) as e:
        upgrade_safely(running_db.url, running_db.pg_dump, tmp_path)
    assert e.value.backup.name == "pre-upgrade-d3b2e4f5a6c7.dump"
```

- `running_db` is a fixture in `conftest.py`. It starts a `PostgresCluster` and exposes `url`, `libpq_url` and `pg_dump`.
- `alembic_upgrade(url, rev)` is a test helper.
- `d3b2e4f5a6c7` is the revision before `e4c3f5a6b7d8` (head today). Check it with `alembic history`, and use whatever is one before head when this runs.

- [ ] **Step 2: Run them and see them fail**

Run: `.venv/bin/pytest backend/tests/desktop/test_backups.py backend/tests/desktop/test_migrate.py -v`
Expected: FAIL on imports.

- [ ] **Step 3: Implement both modules and the `env.py` one-liner**

- [ ] **Step 4: Run the desktop tests and the full backend suite**

Run: `.venv/bin/pytest`
Expected: all pass. `make dev`'s `alembic upgrade head` still works, because the option is empty there.

- [ ] **Step 5: Commit**

```bash
git add backend/src/ledger/desktop backend/alembic/env.py backend/tests/desktop
git commit -m "Back up daily and before every schema upgrade, and refuse to start on a failed one"
```

---

### Task 5: Move the price refresh into a service

**Files:**
- Create: `backend/src/ledger/services/price_refresh.py`
- Modify: `backend/src/ledger/api/routers/prices.py` (`fetch_prices` delegates to the new service)
- Test: `backend/tests/services/test_price_refresh.py`

**Interfaces:**
- Produces:
  - `refresh_prices(svc: PriceService, session: Session, today: date) -> FetchReport`. It's exactly the body of `fetch_prices` after baseline Task 6: fetch, refresh valuations, commit, and an `InsufficientQuantity` appended to `failures`.
  - `last_weekday(today: date) -> date`: today if it's Monday to Friday, else the previous Friday.
  - `needs_refresh(latest_price_date: date | None, today: date) -> bool`: True when the date is None or `< last_weekday(today)`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("today,expected", [
    (date(2026, 12, 2), date(2026, 12, 2)),   # Wednesday
    (date(2026, 12, 5), date(2026, 12, 4)),   # Saturday → Friday
    (date(2026, 12, 6), date(2026, 12, 4)),   # Sunday → Friday
])
def test_last_weekday(today, expected):
    assert last_weekday(today) == expected

def test_needs_refresh():
    assert needs_refresh(None, date(2026, 12, 2))
    assert needs_refresh(date(2026, 12, 1), date(2026, 12, 2))
    assert not needs_refresh(date(2026, 12, 2), date(2026, 12, 2))
    assert not needs_refresh(date(2026, 12, 4), date(2026, 12, 6))  # Friday's price on Sunday
```

The existing `test_market_api.py` fetch tests, including the oversell one from baseline Task 6, must still pass unchanged. They're the behavioural test of `refresh_prices`.

- [ ] **Step 2: Run them and see them fail**

Run: `.venv/bin/pytest backend/tests/services/test_price_refresh.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement it, and make `fetch_prices` call `refresh_prices`**

- [ ] **Step 4: Run the backend suite**

Run: `.venv/bin/pytest`
Expected: all pass, and the OpenAPI snapshot doesn't change.

- [ ] **Step 5: Commit**

```bash
git add backend/src/ledger/services/price_refresh.py backend/src/ledger/api/routers/prices.py backend/tests/services/test_price_refresh.py
git commit -m "Move the price refresh into a service the desktop app can call on launch"
```

---

### Task 6: The `ledger desktop run` sidecar

**Files:**
- Create: `backend/src/ledger/desktop/sidecar.py`
- Modify: `backend/src/ledger/cli.py` (add a `desktop` Typer group with `run`)
- Test: `backend/tests/desktop/test_sidecar.py`

**Interfaces:**
- Consumes: Tasks 1–5.
- Produces:
  - `ledger desktop run [--parent-pid INT]`.
  - Protocol on stdout, one line each, flushed:
    - `ready <port>` once `GET http://127.0.0.1:<port>/api/health` returns 200.
    - `error already-running Ledger is already running`
    - `error migration <message> backup=<path or none>`
    - `error startup <message>`
  - After any `error …` line it exits with code 3.
  - Logs go to `logs/api.log` (Python logging, rotating at 5 MB × 3) and `logs/postgres.log`.
  - `run_sidecar(paths: AppPaths, parent_pid: int | None, out: TextIO) -> int` holds the testable core and returns the exit code.

Order, from spec §7.3:
1. Load settings.
2. Recover a stale pid (`AlreadyRunning` → the error line).
3. `init` on first run.
4. Start Postgres on `free_loopback_port()`.
5. `ensure_database`.
6. If `current_revision` is not None, take the daily backup (logged if it fails, never fatal), then prune to 7.
7. `upgrade_safely` (`BackupFailed` or `MigrationFailed` → `error migration …` → stop Postgres → exit 3).
8. Set `os.environ["DATABASE_URL"]`.
9. Import `ledger.api.app` lazily and build `create_app(api_prefix="/api", static_dir=resource_dir() / "frontend" / "dist")`.
10. Start `uvicorn.Server` on another `free_loopback_port()` with `host="127.0.0.1"`, in its own thread.
11. Poll `/api/health` until it answers (at most 20 s), then print `ready <port>`.
12. Start the background price refresh (Task 7).
13. Wait for SIGTERM or SIGINT, or for the parent to die (`os.getppid() != parent_pid`, checked every 1 s). Then set `server.should_exit = True`, join the server thread, and call `cluster.stop()`. Return 0.

`ledger.db` builds its engine at import time from settings, so nothing under `ledger.api`, `ledger.db` or `ledger.services` may be imported at module level in `sidecar.py`. Add a test that guards this.

- [ ] **Step 1: Write the failing tests** (skipped without `pg_bin`, like Task 3)

```python
def run_in_thread(tmp_path, parent_pid=None):
    out = LineBuffer()  # io.StringIO subclass with wait_for(prefix, timeout)
    t = threading.Thread(target=run_sidecar, args=(app_paths(tmp_path), parent_pid, out), daemon=True)
    t.start(); return t, out

def test_first_launch_prints_ready_and_serves(tmp_path):
    t, out = run_in_thread(tmp_path)
    port = int(out.wait_for("ready ", 30).split()[1])
    assert httpx.get(f"http://127.0.0.1:{port}/api/health").json() == {"status": "ok"}
    signal_sidecar_stop(); t.join(15)
    assert not (tmp_path / "pgdata" / "postmaster.pid").exists()

def test_second_launch_takes_a_daily_backup(tmp_path): ...   # launch, stop, launch → backups/daily-<today>.dump exists
def test_already_running_is_refused(tmp_path): ...           # second run_sidecar on same root → "error already-running" and returns 3
def test_failed_migration_refuses_to_start(tmp_path, monkeypatch): ...  # upgrade_safely raises MigrationFailed → "error migration … backup=…", returns 3, Postgres stopped
def test_parent_death_triggers_shutdown(tmp_path): ...       # parent_pid = a short-lived subprocess's pid; kill it → run_sidecar returns 0 within 10 s
def test_sidecar_module_does_not_import_the_engine():
    import importlib, sys
    for m in [m for m in sys.modules if m.startswith("ledger.")]: sys.modules.pop(m)
    importlib.import_module("ledger.desktop.sidecar")
    assert "ledger.db" not in sys.modules
```

`signal_sidecar_stop()` is a test hook. Expose `request_stop()` from `sidecar.py`, which the signal handler also calls.

- [ ] **Step 2: Run them and see them fail**

Run: `.venv/bin/pytest backend/tests/desktop/test_sidecar.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement `sidecar.py` and the CLI group**

- [ ] **Step 4: Run it by hand against a scratch home**

Run: `cd frontend && npm run build && cd .. && LEDGER_HOME=$(mktemp -d) .venv/bin/ledger desktop run`
Expected: `ready <port>` within a few seconds, the full UI at `http://127.0.0.1:<port>/`, and Ctrl-C exits cleanly.

- [ ] **Step 5: Run the backend suite**

Run: `.venv/bin/pytest`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add backend/src/ledger/desktop/sidecar.py backend/src/ledger/cli.py backend/tests/desktop/test_sidecar.py
git commit -m "Add the desktop sidecar: private Postgres, safe migrations, API and UI on loopback"
```

---

### Task 7: Refresh prices on launch, and show it in the UI

**Files:**
- Create: `backend/src/ledger/desktop/startup_fetch.py`
- Create: `backend/src/ledger/api/routers/refresh_status.py`
- Modify: `backend/src/ledger/api/app.py` (include the router), `backend/src/ledger/api/schemas.py` (`RefreshStatusOut`)
- Modify: `backend/src/ledger/desktop/sidecar.py` (start it after `ready`)
- Regenerate: `make openapi`
- Modify: `frontend/src/api/client.ts`, `frontend/src/api/queries.ts`, `frontend/src/pages/dashboard/RefreshPrices.tsx`, `frontend/tests/msw/handlers.ts`
- Test: `backend/tests/desktop/test_startup_fetch.py`, `backend/tests/api/test_refresh_status.py`, `frontend/tests/pages/dashboard.test.tsx`

**Interfaces:**
- Produces:
  - `RefreshState`, a module-level singleton in `ledger/services/price_refresh.py` with a `running: bool` field behind a lock, and a `last_report: FetchReport | None` field.
  - `GET /prices/refresh-status → RefreshStatusOut {running: bool, last_report: FetchReportOut | None}`. Under `make dev` it always returns `running: false`, unless the button is mid-fetch. Make `refresh_prices` set and clear `running` too, so the button and the launch fetch share the flag.
  - `start_startup_fetch(today: date) -> threading.Thread | None`: opens its own session and `make_client()`, reads the newest price date, and when `needs_refresh` is True runs `refresh_prices` in a daemon thread. Any exception is logged and stored in `last_report.failures`, never raised.
  - Frontend: `useRefreshStatus()` polls `GET /api/prices/refresh-status` every 2 s while `running` is true, and invalidates the ledger queries when `running` flips to false. `RefreshPrices` shows "Refreshing…" and a disabled button while `running` is true, and shows `last_report` through the existing `fetchOutcome`.

- [ ] **Step 1: Write the failing tests**

```python
def test_startup_fetch_runs_when_prices_are_old(monkeypatch, session_with_latest_price(date(2026, 12, 1))):
    called = []
    monkeypatch.setattr(price_refresh, "refresh_prices", lambda *a, **k: called.append(1) or FetchReport())
    start_startup_fetch(date(2026, 12, 2)).join(5)
    assert called == [1]

def test_startup_fetch_skips_when_fresh(...):  # latest 2026-12-04, today 2026-12-06 → returns None
def test_startup_fetch_failure_is_logged_not_raised(monkeypatch, ...):
    monkeypatch.setattr(price_refresh, "refresh_prices", raises(httpx.ConnectError("offline")))
    start_startup_fetch(date(2026, 12, 2)).join(5)
    assert REFRESH_STATE.running is False
    assert "offline" in REFRESH_STATE.last_report.failures[0]

def test_refresh_status_defaults_idle(client):
    assert client.get("/prices/refresh-status").json() == {"running": False, "last_report": None}
```

Frontend test: MSW returns `running: true` and then `running: false` with a report. The button shows "Refreshing…" and is disabled, and then the report's `Stored N prices` status appears.

- [ ] **Step 2: Run them and see them fail**

Run: `.venv/bin/pytest backend/tests -k "startup_fetch or refresh_status" -v` and `cd frontend && npx vitest run tests/pages/dashboard.test.tsx`
Expected: FAIL.

- [ ] **Step 3: Implement the backend, run `make openapi`, then implement the frontend**

- [ ] **Step 4: Run both suites**

Run: `make test`
Expected: all pass, including the regenerated OpenAPI snapshot.

- [ ] **Step 5: Commit**

```bash
git add backend frontend/src frontend/tests
git commit -m "Refresh stale prices when the app opens and show the refresh on the dashboard"
```

---

### Task 8: `ledger desktop import-dump`

**Files:**
- Create: `backend/src/ledger/desktop/importer.py`
- Modify: `backend/src/ledger/cli.py` (`desktop import-dump FILE`)
- Modify: `README.md` ("Moving your data into the app")
- Test: `backend/tests/desktop/test_importer.py`

**Interfaces:**
- Produces:
  - `import_dump(paths: AppPaths, dump: Path) -> None`. It raises `AlreadyRunning` if the app is open, and `NotEmpty` if `accounts`, `instruments` or `transactions` has any row.
  - Otherwise, with its own cluster start and stop, it:
    1. drops and recreates the `ledger` database;
    2. runs `pg_restore --no-owner --no-privileges -d <libpq_url> dump`;
    3. runs `upgrade_safely`, since the dump may predate head;
    4. runs `ValuationService(session).rebuild()`, which is what `ledger valuations rebuild` calls (check the method name in `cli.py:valuations_rebuild`).
  - `class NotEmpty(RuntimeError)`.
  - README: `docker compose exec -T db pg_dump -U ledger -Fc ledger > ledger.dump`, then `/Applications/Ledger.app/Contents/MacOS/ledger-desktop desktop import-dump ledger.dump` with the app closed.

- [ ] **Step 1: Write the failing tests**

```python
def test_imports_into_an_empty_app(tmp_path, dump_of_seeded_db):
    import_dump(app_paths(tmp_path), dump_of_seeded_db)
    # start cluster, connect: the seeded transactions and a non-empty daily_valuations are present
def test_refuses_a_non_empty_app(tmp_path, dump_of_seeded_db): ...   # import once, then again → NotEmpty, data unchanged
def test_refuses_while_the_app_runs(tmp_path, dump_of_seeded_db): ... # live postmaster → AlreadyRunning
def test_old_dump_is_migrated_to_head(tmp_path, dump_at_revision("d3b2e4f5a6c7")): ...
```

`dump_of_seeded_db` runs the demo seed from `scripts/seed_demo.py` against a scratch cluster and `pg_dump -Fc`s it.

- [ ] **Step 2: Run them and see them fail**

Run: `.venv/bin/pytest backend/tests/desktop/test_importer.py -v`
Expected: FAIL on import.

- [ ] **Step 3: Implement it, add the CLI command and the README section**

- [ ] **Step 4: Run the backend suite**

Run: `.venv/bin/pytest`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add backend/src/ledger/desktop/importer.py backend/src/ledger/cli.py backend/tests/desktop/test_importer.py README.md
git commit -m "Move an existing ledger into the app with a one-time dump import"
```

---

### Task 9: PyInstaller build of `ledger-desktop`

**Files:**
- Create: `desktop/ledger-desktop.spec`, `desktop/entry.py` (`from ledger.cli import app; app()`)
- Create: `scripts/smoke_sidecar.py`
- Modify: `pyproject.toml` (add `pyinstaller` to a new `desktop` optional-dependency group)

**Interfaces:**
- Produces:
  - `dist/ledger-desktop/ledger-desktop` (one-dir mode, the builder's call per spec §9). Its data files are `frontend/dist/**`, `backend/alembic/**` and `postgres/**`, all laid out so that `resource_dir()` resolves them.
  - `scripts/smoke_sidecar.py <binary>`:
    1. runs `<binary> desktop run` with a temp `LEDGER_HOME`;
    2. waits for `ready` (30 s);
    3. asserts `/api/health` returns 200 and `/` contains `<div id="root">`;
    4. sends SIGTERM;
    5. asserts exit 0 within 15 s and no `postmaster.pid` left;
    6. exits non-zero with the reason on any failure.

- [ ] **Step 1: Build**

Run: `cd frontend && npm run build && cd .. && .venv/bin/python scripts/fetch_postgres.py && .venv/bin/pyinstaller desktop/ledger-desktop.spec --noconfirm`
Expected: `dist/ledger-desktop/ledger-desktop` exists.

- [ ] **Step 2: Smoke test it**

Run: `.venv/bin/python scripts/smoke_sidecar.py dist/ledger-desktop/ledger-desktop`
Expected: `smoke: ok`. Fix hidden imports (psycopg, uvicorn's loops and protocols, alembic) in the spec until it passes.

- [ ] **Step 3: Commit**

```bash
git add desktop/ledger-desktop.spec desktop/entry.py scripts/smoke_sidecar.py pyproject.toml
git commit -m "Package the sidecar with PyInstaller and smoke-test the binary"
```

---

### Task 10: Tauri v2 shell

**Files:**
- Create: `desktop/src-tauri/` (`Cargo.toml`, `tauri.conf.json`, `src/main.rs`, `capabilities/default.json`, `icons/`)
- Create: `desktop/ui/index.html` (loading and error views, plain HTML/CSS in the app's slate palette)

**Interfaces:**
- Consumes: the `ready` / `error` stdout protocol from Task 6, and `dist/ledger-desktop/` from Task 9, bundled as a Tauri `resources` entry. Because the build is one-dir, spawn it with `std::process::Command` from the resource path. Don't use `externalBin`.
- Produces: `Ledger.app` with bundle id `in.ledger.desktop` (the builder may choose another reverse-DNS id, but it must not imitate a real company's domain). Its behaviour:
  - On launch it shows `ui/index.html` ("Starting Ledger…") and spawns `ledger-desktop desktop run --parent-pid <own pid>`.
  - On `ready <port>` it navigates the main window to `http://127.0.0.1:<port>/`.
  - On an `error …` line, a child exit, or no `ready` within 30 s, it shows the error view with the message and an **Open logs** button. That button opens `~/Library/Application Support/Ledger/logs` with `tauri-plugin-opener`.
  - On window close or ⌘Q it sends SIGTERM to the child, waits up to 10 s, and then exits.
  - Single instance: `tauri-plugin-single-instance` focuses the existing window.

Keep `main.rs` small. Every decision about Postgres, data or migrations belongs to the sidecar.

- [ ] **Step 1: Scaffold and implement**

Run: `cd desktop && npm create tauri-app@latest` is not needed. Write the files by hand to the shape above, with `tauri = "2"`, `tauri-plugin-opener = "2"` and `tauri-plugin-single-instance = "2"`.

- [ ] **Step 2: Run it in dev**

Run: `cd desktop/src-tauri && cargo tauri dev`
Expected: the loading view, then the dashboard. Quitting leaves no `postgres` process (`pgrep -fl "Ledger/pgdata"` prints nothing).

- [ ] **Step 3: Check the failure path by hand**

Temporarily make the sidecar print `error startup test` and exit 3, then run again.
Expected: the error view shows "test" and Open logs works. Then revert the change.

- [ ] **Step 4: Commit**

```bash
git add desktop/src-tauri desktop/ui
git commit -m "Add the Tauri shell: loading and error views, sidecar lifecycle, single instance"
```

---

### Task 11: `make app`, macOS CI on tags, README and release checklist

**Files:**
- Modify: `Makefile` (`app` target), `.github/workflows/ci.yml` (`release` job)
- Create: `scripts/build_app.sh`, `docs/release-checklist.md`
- Modify: `README.md` ("Installing the Mac app")

**Interfaces:**
- Produces:
  - `make app` → `scripts/build_app.sh`. The script builds the frontend, fetches Postgres, runs PyInstaller, runs `smoke_sidecar.py`, then runs `cargo tauri build --bundles app,dmg`, and finally prints the `.dmg` path.
  - CI `release` job on `push` of tags `v*`, on `macos-14` (arm64). It installs Rust stable, Node and Python 3.12, runs `make app`, then `gh release create $GITHUB_REF_NAME <dmg> --generate-notes`.
  - The backend CI job sets `LEDGER_PG_BIN=/usr/lib/postgresql/16/bin`, so the desktop lifecycle tests run on Linux too. Install `postgresql-16` with apt if the runner lacks it.
  - README section:
    - download the `.dmg`;
    - drag the app to Applications;
    - the first open is right-click → Open, or `xattr -dr com.apple.quarantine /Applications/Ledger.app`, because the build is unsigned;
    - where the data lives;
    - how backups work;
    - how to import from Docker (link to the Task 8 section).
  - `docs/release-checklist.md`, each item with its expected result:
    - fresh install on a clean `LEDGER_HOME`;
    - upgrade over the previous version with data (a pre-upgrade backup appears, and the data is intact);
    - force-quit Tauri, then relaunch (it starts normally);
    - delete the app and reinstall (the data is still there);
    - open it twice (it focuses the existing window);
    - offline launch (the app opens, and the refresh shows a failure).

- [ ] **Step 1: Write `build_app.sh` and the Make target, then run it**

Run: `make app`
Expected: `smoke: ok`, then a `.dmg` path under `desktop/src-tauri/target/release/bundle/dmg/`.

- [ ] **Step 2: Walk the release checklist by hand on this Mac**

Expected: every item matches its expected result. Note any deviation in the checklist and fix it before continuing.

- [ ] **Step 3: Add the CI job, tag a pre-release and watch it**

Run: `git tag v0.2.0-rc1 && git push origin v0.2.0-rc1 && gh run watch`
Expected: the release job is green, and the release has the `.dmg` attached.

- [ ] **Step 4: Commit**

```bash
git add Makefile scripts/build_app.sh .github/workflows/ci.yml docs/release-checklist.md README.md
git commit -m "Build the Mac app with make app and publish it from CI on tags"
```
