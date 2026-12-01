"""The `ledger desktop run` sidecar, driven as a real subprocess.

Each test gets its own LEDGER_HOME with a private Postgres cluster. The sidecar
is never run inside the pytest process: it rebinds ledger.db's engine.
"""

from __future__ import annotations

import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from datetime import date
from pathlib import Path

import httpx
import psycopg
import pytest

from ledger.desktop.paths import resource_dir
from ledger.desktop.ports import free_loopback_port
from ledger.desktop.postgres import PostgresCluster

BOGUS_REVISION = "deadbeef0000"


@pytest.fixture
def bundle(pg_bin):
    """The sidecar finds Postgres and the UI under resource_dir(); skip without them."""
    if pg_bin != resource_dir() / "postgres" / "bin":
        pytest.skip("the sidecar uses <repo>/postgres/bin, not $LEDGER_PG_BIN")
    if not (resource_dir() / "frontend" / "dist" / "index.html").exists():
        pytest.skip("no built UI; run `npm run build` in frontend/")
    return pg_bin


class Sidecar:
    def __init__(self, home: Path, *args: str) -> None:
        env = dict(os.environ)
        env.pop("DATABASE_URL", None)
        env["LEDGER_HOME"] = str(home)
        # A new database already tracks NIFTY 50, so a launch fetch asks NSE.
        # Point every outbound request at a dead port: nothing leaves the machine.
        env.update(HTTP_PROXY="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9",
                   ALL_PROXY="http://127.0.0.1:9", NO_PROXY="127.0.0.1,localhost",
                   LEDGER_TEST_NO_BACKOFF="tests-only-unsafe")  # no retry backoff or pacing: fail fast
        home.parent.mkdir(parents=True, exist_ok=True)
        self.stderr = open(home.parent / f"{home.name}-stderr-{time.monotonic_ns()}.txt", "w")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "ledger.cli", "desktop", "run", *args],
            stdout=subprocess.PIPE,
            stderr=self.stderr,
            stdin=subprocess.DEVNULL,
            text=True,
            env=env,
            cwd=home.parent,  # away from the repo's .env
        )
        self.lines: queue.Queue[str | None] = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        for line in self.proc.stdout:
            self.lines.put(line.rstrip("\n"))
        self.lines.put(None)

    def next_line(self, timeout: float = 60) -> str | None:
        try:
            return self.lines.get(timeout=timeout)
        except queue.Empty:
            pytest.fail(f"no stdout line within {timeout} s")

    def ready_port(self, timeout: float = 60) -> int:
        line = self.next_line(timeout)
        assert line is not None and line.startswith("ready "), line
        return int(line.split()[1])

    def stop(self, timeout: float = 20) -> int:
        self.proc.send_signal(signal.SIGTERM)
        return self.proc.wait(timeout)

    def kill(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(10)
        self.stderr.close()


class Home:
    """A scratch LEDGER_HOME (`home / "pgdata"` works) that launches sidecars on it."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.started: list[Sidecar] = []

    def __truediv__(self, other: str) -> Path:
        return self.root / other

    def launch(self, *args: str) -> Sidecar:
        s = Sidecar(self.root, *args)
        self.started.append(s)
        return s


@pytest.fixture
def home(bundle, tmp_path):
    h = Home(tmp_path / "Ledger Home")  # a space, like "Application Support"
    try:
        yield h
    finally:
        for s in h.started:
            s.kill()
        # Never leave a postmaster behind, even when a test failed.
        PostgresCluster(bundle, h / "pgdata", h / "logs" / "postgres.log").stop()


def postmaster_pid(home: Home) -> Path:
    return home / "pgdata" / "postmaster.pid"


def test_first_launch_prints_ready_and_serves(home):
    s = home.launch()
    port = s.ready_port()
    assert httpx.get(f"http://127.0.0.1:{port}/api/health").json() == {"status": "ok"}
    page = httpx.get(f"http://127.0.0.1:{port}/")
    assert page.status_code == 200 and 'id="root"' in page.text
    assert httpx.get(f"http://127.0.0.1:{port}/api/accounts").status_code == 200
    assert s.stop() == 0
    assert s.next_line(5) is None  # nothing else on stdout
    assert not postmaster_pid(home).exists()
    log = (home / "logs" / "api.log").read_text()
    assert "Uvicorn running" in log or "Application startup complete" in log


def test_launch_with_no_prices_runs_the_refresh_and_reports_it(home):
    """A new database has no prices, so the launch fetch runs. Its only instrument is
    NIFTY 50, whose source is unreachable here (see Sidecar), so it writes nothing and
    reports the failed days; the report still arrives."""
    s = home.launch()
    port = s.ready_port()
    status_url = f"http://127.0.0.1:{port}/api/prices/refresh-status"
    first = httpx.get(status_url).json()  # the UI's first poll already sees it
    assert first["running"] or first["last_report"] is not None, first
    deadline = time.monotonic() + 15
    while (body := httpx.get(status_url).json())["last_report"] is None:
        assert time.monotonic() < deadline, f"no launch refresh report: {body}"
        time.sleep(0.1)
    assert body["running"] is False
    assert body["last_report"]["prices_written"] == 0
    assert body["last_report"]["failures"]
    assert s.stop() == 0
    assert "launch price refresh done" in (home / "logs" / "api.log").read_text()


def test_second_launch_takes_a_daily_backup(home):
    first = home.launch()
    first.ready_port()
    assert first.stop() == 0
    assert not list((home / "backups").glob("daily-*.dump"))  # fresh: nothing to back up
    second = home.launch()
    second.ready_port()
    assert (home / "backups" / f"daily-{date.today():%Y-%m-%d}.dump").stat().st_size > 0
    assert second.stop() == 0


def test_already_running_is_refused_and_the_first_keeps_running(home):
    first = home.launch()
    port = first.ready_port()
    second = home.launch()
    assert second.next_line(30) == "error already-running Ledger is already running"
    assert second.proc.wait(10) == 3
    assert first.proc.poll() is None
    assert httpx.get(f"http://127.0.0.1:{port}/api/health").status_code == 200
    with psycopg.connect(_libpq_kwargs(home)) as conn:  # its database is still up
        assert conn.execute("SELECT 1").fetchone() == (1,)
    assert first.stop() == 0


def test_orphaned_postgres_from_a_killed_sidecar_is_recovered(home):
    first = home.launch()
    first.ready_port()
    orphan = int(postmaster_pid(home).read_text().splitlines()[0])
    first.proc.kill()  # SIGKILL: no shutdown, its postmaster lives on
    first.proc.wait(10)
    try:
        assert _alive(orphan)
        second = home.launch()
        port = second.ready_port(30)
        assert httpx.get(f"http://127.0.0.1:{port}/api/health").status_code == 200
        assert not _alive(orphan)
        assert len(_postmasters(home)) == 1
        assert second.stop() == 0
        assert not _postmasters(home)
    finally:
        if _alive(orphan):
            os.kill(orphan, signal.SIGQUIT)  # immediate shutdown of the orphan


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _postmasters(home: Home) -> list[str]:
    """Postmaster processes for this home's data dir (children don't carry -D)."""
    ps = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout
    pgdata = str(home / "pgdata")
    return [line for line in ps.splitlines() if "/postgres " in line and pgdata in line]


def test_failed_migration_refuses_to_start(home, bundle):
    first = home.launch()
    first.ready_port()
    assert first.stop() == 0
    _stamp_revision(home, bundle, BOGUS_REVISION)

    s = home.launch()
    line = s.next_line()
    assert line is not None and line.startswith("error migration "), line
    backup = home / "backups" / f"pre-upgrade-{BOGUS_REVISION}.dump"
    assert line.endswith(f" backup={backup}")
    assert backup.stat().st_size > 0
    assert s.proc.wait(20) == 3
    assert s.next_line(5) is None
    assert not postmaster_pid(home).exists()


def test_parent_death_triggers_shutdown(home):
    parent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    try:
        s = home.launch("--parent-pid", str(parent.pid))
        s.ready_port()
        time.sleep(2.5)  # several parent checks while the parent lives
        assert s.proc.poll() is None
    finally:
        parent.kill()
        parent.wait(10)  # reap it, or its pid stays a zombie that looks alive
    assert s.proc.wait(10) == 0
    assert not postmaster_pid(home).exists()


def test_sigterm_shuts_down_cleanly(home):
    s = home.launch()
    port = s.ready_port()
    s.proc.send_signal(signal.SIGTERM)
    assert s.proc.wait(20) == 0
    assert not postmaster_pid(home).exists()
    with pytest.raises(httpx.TransportError):
        httpx.get(f"http://127.0.0.1:{port}/api/health", timeout=2)


def test_postgres_start_failure_reports_startup_error(home, bundle):
    # A config file postgres refuses to parse: the cluster initialises, then won't start.
    first = home.launch()
    first.ready_port()
    assert first.stop() == 0
    with open(home / "pgdata" / "postgresql.conf", "a") as f:
        f.write("\nthis is not a setting\n")

    s = home.launch()
    line = s.next_line()
    assert line is not None and line.startswith("error startup "), line
    assert "\n" not in line
    assert s.proc.wait(20) == 3
    assert not postmaster_pid(home).exists()
    log = (home / "logs" / "api.log").read_text()
    assert "postgres.log" in log and "syntax error" in log  # the server log tail


def _settings(home: Home) -> dict:
    return json.loads((home / "config.json").read_text())


def _libpq_kwargs(home: Home) -> str:
    # The live cluster's port is the first line after the data dir in postmaster.pid.
    pid_lines = postmaster_pid(home).read_text().splitlines()
    port = int(pid_lines[3])
    s = _settings(home)
    return (
        f"host=127.0.0.1 port={port} user={s['db_user']} "
        f"password={s['db_password']} dbname={s['db_name']}"
    )


def _stamp_revision(home: Home, pg_bin: Path, revision: str) -> None:
    cluster = PostgresCluster(pg_bin, home / "pgdata", home / "logs" / "postgres.log")
    port = free_loopback_port()
    cluster.start(port)
    try:
        s = _settings(home)
        with psycopg.connect(
            host="127.0.0.1", port=port, user=s["db_user"], password=s["db_password"],
            dbname=s["db_name"], autocommit=True,
        ) as conn:
            conn.execute("UPDATE alembic_version SET version_num = %s", (revision,))
    finally:
        cluster.stop()


def _wait_for_log(home: Home, text: str, timeout: float = 30) -> None:
    log = home / "logs" / "api.log"
    deadline = time.monotonic() + timeout
    while not (log.exists() and text in log.read_text()):
        assert time.monotonic() < deadline, f"{text!r} never appeared in {log}"
        time.sleep(0.01)


def test_sigterm_during_startup_stops_without_ready(home):
    """Asked to quit mid-startup (here: during the first launch's initdb), it stops
    Postgres and exits 0 without a protocol line; the next launch is a clean one."""
    s = home.launch()
    _wait_for_log(home, "initialising a new cluster")  # signal handlers are installed
    s.proc.send_signal(signal.SIGTERM)
    assert s.proc.wait(30) == 0
    assert s.next_line(5) is None  # no `ready`, no `error`
    assert not postmaster_pid(home).exists()
    assert not _postmasters(home)
    assert not (home / "pgdata.initdb").exists()
    assert "shutting down during startup: stop requested" in (home / "logs" / "api.log").read_text()

    again = home.launch()
    again.ready_port()
    assert again.stop() == 0


def test_a_dead_parent_stops_startup_before_ready(home):
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait(10)
    s = home.launch("--parent-pid", str(gone.pid))
    assert s.proc.wait(30) == 0
    assert s.next_line(5) is None
    assert not postmaster_pid(home).exists()
    assert f"parent {gone.pid} exited" in (home / "logs" / "api.log").read_text()


def test_sigterm_with_a_slow_request_in_flight_stops_within_budget(home):
    """A request stuck on a lock must not hold shutdown past the shell's patience."""
    s = home.launch()
    port = s.ready_port()
    locker = psycopg.connect(_libpq_kwargs(home))
    watcher = psycopg.connect(_libpq_kwargs(home), autocommit=True)
    try:
        locker.execute("LOCK TABLE accounts IN ACCESS EXCLUSIVE MODE")  # held, uncommitted
        result: list[object] = []

        def slow_get() -> None:
            try:
                result.append(httpx.get(f"http://127.0.0.1:{port}/api/accounts", timeout=60))
            except httpx.HTTPError as e:
                result.append(e)

        threading.Thread(target=slow_get, daemon=True).start()
        deadline = time.monotonic() + 15
        while not watcher.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'"
        ).fetchone()[0]:
            assert time.monotonic() < deadline, "the request never blocked on the lock"
            time.sleep(0.05)

        started = time.monotonic()
        s.proc.send_signal(signal.SIGTERM)
        assert s.proc.wait(20) == 0
        assert time.monotonic() - started < 10  # the old shell's 10 s; it now waits 30
        assert not postmaster_pid(home).exists()
        assert not _postmasters(home)
    finally:
        for conn in (locker, watcher):
            try:
                conn.close()
            except psycopg.Error:
                pass


def test_import_marker_blocks_startup(home):
    (home.root).mkdir(parents=True, exist_ok=True)
    (home / "import-in-progress").touch()
    s = home.launch()
    assert s.next_line() == (
        "error startup An earlier import did not finish; run import-dump again"
    )
    assert s.proc.wait(20) == 3
    assert not (home / "pgdata").exists()


def test_wait_for_stop_returns_when_the_server_thread_dies():
    from ledger.desktop.sidecar import _Parent, _wait_for_stop

    dead = threading.Thread(target=lambda: None)
    dead.start()
    dead.join()
    started = time.monotonic()
    assert _wait_for_stop(_Parent(None), dead) == "the API server exited on its own"
    assert time.monotonic() - started < 5
