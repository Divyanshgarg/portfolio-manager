"""`ledger desktop import-dump`: a one-time move of an existing ledger into the app.

import_dump runs in-process: it builds its own engine on the app's cluster and
never touches ledger.db's SessionLocal (bound to ledger_test here).
"""

from __future__ import annotations

import hashlib
import os
import signal
import subprocess
import sys
import textwrap
from pathlib import Path

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from typer.testing import CliRunner

from ledger.desktop.importer import ImportFailed, NotEmpty, import_dump
from ledger.desktop.migrate import head_revision, upgrade_safely
from ledger.desktop.paths import app_paths, resource_dir
from ledger.desktop.ports import free_loopback_port
from ledger.desktop.postgres import AlreadyRunning, PostgresCluster
from ledger.desktop.settings import load_or_create_settings

ONE_BEFORE_HEAD = "e4c3f5a6b7d8"
REPO = resource_dir()
SCRATCH_PASSWORD = "importer-scratch-secret"


@pytest.fixture(scope="module")
def bin_dir(pg_bin) -> Path:
    """import_dump finds Postgres under resource_dir(), as the app does."""
    if pg_bin != REPO / "postgres" / "bin":
        pytest.skip("import_dump uses <repo>/postgres/bin, not $LEDGER_PG_BIN")
    return pg_bin


class ScratchDb:
    """A throwaway cluster standing in for the Docker dev database."""

    def __init__(self, bin_dir: Path, root: Path) -> None:
        self.cluster = PostgresCluster(bin_dir, root / "pgdata", root / "postgres.log")
        self.cluster.init("ledger", SCRATCH_PASSWORD)
        self.port = free_loopback_port()
        self.cluster.start(self.port)
        self.cluster.ensure_database("ledger", SCRATCH_PASSWORD, self.port, "ledger")
        self.url = (
            f"postgresql+psycopg://ledger:{SCRATCH_PASSWORD}@127.0.0.1:{self.port}/ledger"
        )

    def dump(self, target: Path) -> Path:
        env = dict(os.environ, PGPASSWORD=SCRATCH_PASSWORD)
        subprocess.run(
            [str(self.cluster.pg_dump_path), "-Fc", "--no-password", "-f", str(target),
             "--host", "127.0.0.1", "--port", str(self.port), "--username", "ledger",
             "--dbname", "ledger"],
            check=True, capture_output=True, env=env, timeout=120,
        )
        return target


@pytest.fixture(scope="module")
def dump_of_seeded_db(bin_dir, tmp_path_factory) -> Path:
    """`scripts/seed_demo.py` run against a scratch cluster at head, then pg_dump -Fc."""
    root = tmp_path_factory.mktemp("seeded")
    db = ScratchDb(bin_dir, root)
    try:
        upgrade_safely(db.url, db.cluster.pg_dump_path, root)
        env = dict(os.environ, DATABASE_URL=db.url)
        subprocess.run(
            [sys.executable, str(REPO / "scripts" / "seed_demo.py")],
            check=True, capture_output=True, env=env, cwd=root, timeout=120,
        )
        # One price, so the rebuilt series carries a market value.
        with psycopg.connect(db.url.replace("+psycopg", "")) as conn:
            conn.execute(
                "INSERT INTO prices (instrument_id, price_date, close, source, fetched_at) "
                "SELECT id, DATE '2024-01-02', 1500, 'test', now() FROM instruments "
                "WHERE id = (SELECT instrument_id FROM transactions LIMIT 1)"
            )
        return db.dump(root / "seeded.dump")
    finally:
        db.cluster.stop()


@pytest.fixture(scope="module")
def dump_at_old_revision(bin_dir, tmp_path_factory) -> Path:
    """A dump one migration behind head, holding one account."""
    root = tmp_path_factory.mktemp("old")
    db = ScratchDb(bin_dir, root)
    try:
        cfg = Config()
        cfg.set_main_option("script_location", str(REPO / "backend" / "alembic"))
        cfg.set_main_option("sqlalchemy.url", db.url.replace("%", "%%"))
        command.upgrade(cfg, ONE_BEFORE_HEAD)
        with psycopg.connect(db.url.replace("+psycopg", "")) as conn:
            conn.execute(
                "INSERT INTO accounts (id, name, institution, account_type, currency, is_active) "
                "VALUES ('OLD', 'Old', 'Old Bank', 'DEMAT', 'INR', true)"
            )
        return db.dump(root / "old.dump")
    finally:
        db.cluster.stop()


class App:
    """The app's LEDGER_HOME; `query` starts its cluster just long enough to read."""

    def __init__(self, bin_dir: Path, root: Path) -> None:
        self.paths = app_paths(root)
        self.cluster = PostgresCluster(
            bin_dir, self.paths.pgdata, self.paths.logs / "postgres.log"
        )

    def query(self, sql: str):
        s = load_or_create_settings(self.paths)
        port = free_loopback_port()
        self.cluster.start(port)
        try:
            with psycopg.connect(host="127.0.0.1", port=port, user=s.db_user,
                                 password=s.db_password, dbname=s.db_name) as conn:
                cur = conn.execute(sql)
                return cur.fetchall() if cur.description else None
        finally:
            self.cluster.stop()

    def count(self, table: str) -> int:
        return self.query(f"SELECT count(*) FROM {table}")[0][0]


@pytest.fixture
def app(bin_dir, tmp_path):
    a = App(bin_dir, tmp_path / "Ledger Home")  # a space, like "Application Support"
    try:
        yield a
    finally:
        a.cluster.stop()  # never leave a postmaster behind


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _postmaster_running(app: App) -> bool:
    return (app.paths.pgdata / "postmaster.pid").exists()


def test_imports_into_an_empty_app(app, dump_of_seeded_db):
    before = _sha(dump_of_seeded_db)
    summary = import_dump(app.paths, dump_of_seeded_db)

    assert not _postmaster_running(app)  # its own start and stop
    assert _sha(dump_of_seeded_db) == before
    assert summary.transactions == app.count("transactions") > 0
    assert summary.valuation_rows == app.count("daily_valuations") > 0
    assert app.query("SELECT count(*) FROM daily_valuations WHERE market_value IS NOT NULL")[0][0]
    assert app.count("accounts") > 0 and app.count("instruments") > 0


def test_first_import_sets_up_the_app_like_a_first_launch(app, dump_of_seeded_db):
    assert not app.paths.pgdata.exists()
    import_dump(app.paths, dump_of_seeded_db)
    assert app.paths.config_file.exists()
    assert app.cluster.is_initialized()
    s = load_or_create_settings(app.paths)
    assert app.query("SELECT current_database(), current_user")[0] == (s.db_name, s.db_user)


def test_refuses_a_non_empty_app(app, dump_of_seeded_db):
    import_dump(app.paths, dump_of_seeded_db)
    app.query("DELETE FROM daily_valuations")  # a visible change the import would undo
    before = app.count("transactions")

    with pytest.raises(NotEmpty):
        import_dump(app.paths, dump_of_seeded_db)

    assert not _postmaster_running(app)
    assert app.count("transactions") == before
    assert app.count("daily_valuations") == 0  # untouched: no restore, no rebuild


def test_refuses_while_the_app_runs(app, dump_of_seeded_db):
    s = load_or_create_settings(app.paths)
    app.cluster.init(s.db_user, s.db_password)
    port = free_loopback_port()
    app.cluster.start(port)  # the running app's postmaster
    pid = int((app.paths.pgdata / "postmaster.pid").read_text().splitlines()[0])
    holder = _hold_lock(app.paths.root / "sidecar.lock")
    try:
        with pytest.raises(AlreadyRunning):
            import_dump(app.paths, dump_of_seeded_db)
        os.kill(pid, 0)  # the app's database was left running
    finally:
        holder.kill()
        holder.wait(10)


def test_an_orphaned_postmaster_is_stopped_and_the_import_goes_on(app, dump_of_seeded_db):
    s = load_or_create_settings(app.paths)
    app.cluster.init(s.db_user, s.db_password)
    app.cluster.start(free_loopback_port())  # a killed sidecar's postmaster; no lock held
    orphan = int((app.paths.pgdata / "postmaster.pid").read_text().splitlines()[0])
    try:
        import_dump(app.paths, dump_of_seeded_db)
        assert not _alive(orphan)
        assert not _postmaster_running(app)
        assert app.count("transactions") > 0
    finally:
        if _alive(orphan):
            os.kill(orphan, signal.SIGQUIT)


def test_old_dump_is_migrated_to_head(app, dump_at_old_revision):
    summary = import_dump(app.paths, dump_at_old_revision)
    assert summary.transactions == 0
    assert app.query("SELECT version_num FROM alembic_version") == [(head_revision(),)]
    assert app.query("SELECT id FROM accounts") == [("OLD",)]


def test_a_bad_dump_leaves_the_app_empty(app, tmp_path, dump_of_seeded_db):
    bad = tmp_path / "not-a-dump.dump"
    bad.write_bytes(b"this is not a pg_dump archive\n")
    with pytest.raises(ImportFailed, match="pg_restore"):
        import_dump(app.paths, bad)
    assert bad.read_bytes() == b"this is not a pg_dump archive\n"
    assert not _postmaster_running(app)
    assert app.query(
        "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'"
    ) == [(0,)]
    # A clean first run: a good import still goes through.
    import_dump(app.paths, dump_of_seeded_db)
    assert app.count("transactions") > 0


def test_a_failed_migration_leaves_the_app_empty(app, dump_at_old_revision, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("migration boom")

    monkeypatch.setattr("ledger.desktop.importer.upgrade_safely", boom)
    with pytest.raises(ImportFailed, match="migration boom"):
        import_dump(app.paths, dump_at_old_revision)
    assert not _postmaster_running(app)
    assert app.query("SELECT count(*) FROM pg_tables WHERE schemaname = 'public'") == [(0,)]


def test_a_missing_dump_is_refused_before_anything_starts(app, tmp_path):
    with pytest.raises(ImportFailed, match="no such file"):
        import_dump(app.paths, tmp_path / "missing.dump")
    assert not app.paths.pgdata.exists()


def test_the_password_stays_off_the_command_line(app, dump_of_seeded_db, monkeypatch):
    import ledger.desktop.importer as importer

    seen: list[list[str]] = []
    real_run = importer.subprocess.run

    def spy(args, *a, **k):
        seen.append([str(x) for x in args])
        return real_run(args, *a, **k)

    monkeypatch.setattr(importer.subprocess, "run", spy)
    import_dump(app.paths, dump_of_seeded_db)
    password = load_or_create_settings(app.paths).db_password
    assert any("pg_restore" in args[0] for args in seen)
    assert not any(password in arg for args in seen for arg in args)


# --- the CLI -----------------------------------------------------------------


def _cli(monkeypatch, root: Path, *args: str):
    from ledger.cli import app as cli_app

    monkeypatch.setenv("LEDGER_HOME", str(root))
    return CliRunner().invoke(cli_app, ["desktop", "import-dump", *args])


def test_cli_prints_a_summary(app, dump_of_seeded_db, monkeypatch):
    result = _cli(monkeypatch, app.paths.root, str(dump_of_seeded_db))
    assert result.exit_code == 0, result.output
    assert f"transactions={app.count('transactions')}" in result.output
    assert f"valuation_rows={app.count('daily_valuations')}" in result.output


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (NotEmpty("x"), "The app already has data; import refused."),
        (AlreadyRunning("x"), "Close Ledger first."),
        (ImportFailed("pg_restore exited 1: bad"), "Import failed: pg_restore exited 1: bad"),
    ],
)
def test_cli_errors_are_one_line_and_non_zero(monkeypatch, tmp_path, error, message):
    def raise_it(paths, dump):
        raise error

    monkeypatch.setattr("ledger.desktop.importer.import_dump", raise_it)
    result = _cli(monkeypatch, tmp_path / "home", str(tmp_path / "x.dump"))
    assert result.exit_code == 1
    assert result.output.strip() == message


def _hold_lock(path: Path) -> subprocess.Popen:
    """Another process holding sidecar.lock, as a running app does."""
    code = textwrap.dedent(f"""
        import fcntl, os, sys, time
        fd = os.open({str(path)!r}, os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        print("locked", flush=True)
        time.sleep(600)
    """)
    p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "locked"
    return p


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_a_postgres_that_will_not_start_is_reported(app, dump_of_seeded_db, monkeypatch):
    from ledger.desktop.postgres import PostgresError

    def fail(self, port):
        raise PostgresError("pg_ctl exited 1: could not start server")

    monkeypatch.setattr(PostgresCluster, "start", fail)
    with pytest.raises(ImportFailed, match="could not start server"):
        import_dump(app.paths, dump_of_seeded_db)
    assert not _postmaster_running(app)


# --- interrupted imports ------------------------------------------------------


def _public_tables(app: App) -> int:
    return app.query("SELECT count(*) FROM pg_tables WHERE schemaname = 'public'")[0][0]


def test_an_interrupted_restore_leaves_the_app_empty(app, dump_of_seeded_db, monkeypatch):
    import ledger.desktop.importer as importer

    real_restore = importer._restore

    def restore_then_ctrl_c(*a, **k):
        real_restore(*a, **k)  # the data is in, as far as a later step could see
        raise KeyboardInterrupt

    monkeypatch.setattr(importer, "_restore", restore_then_ctrl_c)
    with pytest.raises(KeyboardInterrupt):
        import_dump(app.paths, dump_of_seeded_db)
    monkeypatch.undo()

    assert not _postmaster_running(app)
    assert _public_tables(app) == 0
    assert not (app.paths.root / "import-in-progress").exists()  # emptied: nothing to finish
    import_dump(app.paths, dump_of_seeded_db)  # a clean first run, not NotEmpty
    assert app.count("transactions") > 0


def test_a_killed_import_is_finished_by_the_next_one(app, dump_of_seeded_db):
    """Killed before it could clean up: the marker stays, so the next import empties
    the half-filled database instead of refusing it as not empty."""
    import_dump(app.paths, dump_of_seeded_db)
    expected = app.count("transactions")
    (app.paths.root / "import-in-progress").touch()  # as a killed import leaves it

    import_dump(app.paths, dump_of_seeded_db)

    assert app.count("transactions") == expected  # replaced, not appended
    assert not (app.paths.root / "import-in-progress").exists()
    assert not _postmaster_running(app)


def test_the_restore_is_one_transaction(app, dump_of_seeded_db, monkeypatch):
    import ledger.desktop.importer as importer

    seen: list[list[str]] = []
    real_run = importer.subprocess.run

    def spy(args, *a, **k):
        seen.append([str(x) for x in args])
        return real_run(args, *a, **k)

    monkeypatch.setattr(importer.subprocess, "run", spy)
    import_dump(app.paths, dump_of_seeded_db)
    restore = next(args for args in seen if "pg_restore" in args[0])
    assert "--single-transaction" in restore


def test_a_stop_failure_does_not_mask_not_empty(app, dump_of_seeded_db, monkeypatch):
    from ledger.desktop.postgres import PostgresError

    import_dump(app.paths, dump_of_seeded_db)
    real_stop = PostgresCluster.stop

    def stop_then_fail(self):
        real_stop(self)  # really stopped, so nothing is left running
        raise PostgresError("pg_ctl exited 1: stop failed")

    monkeypatch.setattr(PostgresCluster, "stop", stop_then_fail)
    with pytest.raises(NotEmpty):
        import_dump(app.paths, dump_of_seeded_db)
    monkeypatch.undo()
    assert not _postmaster_running(app)


def test_a_stop_failure_does_not_fail_a_good_import(app, dump_of_seeded_db, monkeypatch):
    from ledger.desktop.postgres import PostgresError

    real_stop = PostgresCluster.stop

    def stop_then_fail(self):
        real_stop(self)
        raise PostgresError("pg_ctl exited 1: stop failed")

    monkeypatch.setattr(PostgresCluster, "stop", stop_then_fail)
    summary = import_dump(app.paths, dump_of_seeded_db)
    monkeypatch.undo()
    assert summary.transactions == app.count("transactions") > 0
