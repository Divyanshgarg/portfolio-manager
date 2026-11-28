"""`ledger desktop run`: the process the Mac app's shell spawns and talks to.

It owns the private Postgres cluster, the backups, the schema upgrade and the
API + UI server on loopback. The shell reads exactly one line from stdout:

    ready <port>
    error already-running Ledger is already running
    error migration <message> backup=<path or none>
    error startup <message>

and after any `error` line the process exits with code 3. Everything else goes
to logs/api.log (and Postgres's own output to logs/postgres.log).

Single instance: an flock on `<root>/sidecar.lock`, held for the process's life
(the kernel drops it if the process dies). Only a held lock means "already
running". With the lock, any live postmaster on the data directory is an orphan
of a killed sidecar and is stopped before launch; after that, every postmaster on
it was started by this process, so stopping it never kills another instance's
database.
"""

from __future__ import annotations

import fcntl
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from contextlib import nullcontext
from datetime import date
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import TextIO

from ledger.desktop.backups import DAILY_KEEP, BackupFailed, daily_backup, prune
from ledger.desktop.migrate import MigrationFailed, current_revision, upgrade_safely
from ledger.desktop.paths import AppPaths, app_paths, resource_dir
from ledger.desktop.ports import free_loopback_port
from ledger.desktop.postgres import AlreadyRunning, PostgresCluster, PostgresError
from ledger.desktop.settings import database_url, load_or_create_settings

EXIT_ERROR = 3
HEALTH_TIMEOUT = 20.0  # seconds for the API to answer /api/health
PARENT_CHECK_INTERVAL = 1.0  # seconds
SERVER_JOIN_TIMEOUT = 15.0
LOG_TAIL_LINES = 20
_MAX_MESSAGE = 500  # characters of an error line's message; the full text is logged

log = logging.getLogger("ledger.desktop.sidecar")

_stop = threading.Event()


def request_stop() -> None:
    """Ask a running sidecar to shut down (the SIGTERM/SIGINT handler calls this)."""
    _stop.set()


def main(parent_pid: int | None) -> int:
    """The CLI entry: signal handlers (main thread only), then run_sidecar."""
    protocol = sys.stdout
    # Only protocol lines may reach stdout; a stray print() from any library
    # would be read by the shell as a malformed reply.
    sys.stdout = sys.stderr
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: request_stop())
    try:
        return run_sidecar(app_paths(), parent_pid, protocol)
    finally:
        sys.stdout = protocol


def run_sidecar(paths: AppPaths, parent_pid: int | None, out: TextIO) -> int:
    """Start everything, print one protocol line, serve until told to stop.

    Returns the exit code: 0 after a clean shutdown, EXIT_ERROR after an error line.
    """
    _configure_logging(paths.logs)
    log.info("sidecar starting (pid %d, parent %s, home %s)", os.getpid(), parent_pid, paths.root)

    def fail(kind: str, message: str) -> int:
        _emit(out, f"error {kind} {_one_line(message)}")
        return EXIT_ERROR

    lock = _acquire_instance_lock(paths.root / "sidecar.lock")
    if lock is None:
        log.warning("another sidecar holds %s", paths.root / "sidecar.lock")
        return fail("already-running", "Ledger is already running")

    cluster = PostgresCluster(
        resource_dir() / "postgres" / "bin", paths.pgdata, paths.logs / "postgres.log"
    )
    server = thread = None
    pg_started = False
    try:
        settings = load_or_create_settings(paths)
        _recover_postmaster(cluster)

        if not cluster.is_initialized():
            log.info("initialising a new cluster in %s", paths.pgdata)
            cluster.init(settings.db_user, settings.db_password)

        pg_port = free_loopback_port()
        try:
            pg_started = True  # from here on any postmaster on the dir is ours
            cluster.start(pg_port)
        except PostgresError as e:
            tail = _tail(cluster.log_file, LOG_TAIL_LINES)
            log.error("Postgres did not start: %s\nlast lines of %s:\n%s",
                      e, cluster.log_file, tail)
            _stop_cluster(cluster)  # pg_ctl may have timed out with a postmaster coming up
            pg_started = False
            return fail("startup", f"Postgres did not start: {_fatal_line(tail) or e}")
        log.info("Postgres listening on 127.0.0.1:%d", pg_port)

        cluster.ensure_database(settings.db_user, settings.db_password, pg_port, settings.db_name)
        url = database_url(settings, pg_port)
        _point_the_app_at(url)

        if current_revision(url) is not None:
            _daily_backup(cluster.pg_dump_path, url, paths.backups)

        try:
            backup = upgrade_safely(url, cluster.pg_dump_path, paths.backups)
        except (BackupFailed, MigrationFailed) as e:
            log.exception("schema upgrade refused")
            backup = getattr(e, "backup", None)
            _stop_cluster(cluster)
            pg_started = False
            return fail("migration", f"{_clip(_one_line(str(e)))} backup={backup or 'none'}")
        if backup is not None:
            log.info("schema upgraded; backed up first to %s", backup)

        # Imported only now: ledger.api pulls in the routers and services.
        from ledger.api.app import create_app

        app = create_app(api_prefix="/api", static_dir=resource_dir() / "frontend" / "dist")
        server, thread, port = _start_server(app)
        _wait_healthy(port, thread)
        _emit(out, f"ready {port}")
        log.info("ready on http://127.0.0.1:%d/", port)

        _start_launch_refresh()

        reason = _wait_for_stop(parent_pid)
        log.info("shutting down: %s", reason)
        _stop_server(server, thread)
        server = thread = None
        cluster.stop()
        pg_started = False
        log.info("sidecar stopped")
        return 0
    except Exception as e:
        log.exception("startup failed")
        if server is not None:
            _stop_server(server, thread)
        if pg_started:
            _stop_cluster(cluster)
        return fail("startup", _clip(_one_line(str(e)) or type(e).__name__))
    finally:
        os.close(lock)


def _recover_postmaster(cluster: PostgresCluster) -> None:
    """Clear the data dir for this launch: a stale pid file, or an orphaned postmaster.

    Called with sidecar.lock held, so no other sidecar is alive: a live postmaster
    on the data dir is an orphan of a previous sidecar that was killed (R12).
    """
    try:
        cluster.recover_stale_pid()
        return
    except AlreadyRunning as e:
        pid = _pid_file_pid(cluster)
        if pid is None or not _is_postgres(pid):
            # The PID was reused by an unrelated process after a crash or reboot.
            log.warning("%s, but it is not postgres; removing the stale pid file", e)
            (cluster.data_dir / "postmaster.pid").unlink(missing_ok=True)
            return
        log.warning("stopping an orphaned postmaster (PID %d) left by a previous sidecar", pid)
    try:
        cluster.stop()  # pg_ctl stop -m fast, waits 10 s
    except PostgresError as e:
        log.warning("fast shutdown of the orphan failed (%s); trying immediate", e)
        cluster._run("pg_ctl", "-D", str(cluster.data_dir), "-w", "-t", "10",
                     "stop", "-m", "immediate", timeout=30)
    cluster.recover_stale_pid()  # raises AlreadyRunning if it is somehow still alive


def _pid_file_pid(cluster: PostgresCluster) -> int | None:
    try:
        return int((cluster.data_dir / "postmaster.pid").read_text().splitlines()[0])
    except (OSError, ValueError, IndexError):
        return None


def _is_postgres(pid: int) -> bool:
    """Whether PID runs a postgres binary (unknown → True: err towards stopping via pg_ctl)."""
    try:
        result = subprocess.run(["ps", "-p", str(pid), "-o", "comm="],
                                capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return True
    if result.returncode != 0:
        return True
    return Path(result.stdout.strip()).name == "postgres"


def _stop_cluster(cluster: PostgresCluster) -> None:
    try:
        cluster.stop()
    except Exception:
        log.exception("could not stop Postgres")


def _point_the_app_at(url: str) -> None:
    """Rebind everything that read DATABASE_URL at import time (cli.py imports ledger.db)."""
    import ledger.db
    from ledger.config import settings

    os.environ["DATABASE_URL"] = url
    settings.database_url = url
    ledger.db.rebind_engine(url)


def _daily_backup(pg_dump: Path, url: str, backups: Path) -> None:
    """Today's backup, then prune. Never fatal: a failure is logged and launch goes on."""
    libpq_url = url.replace("postgresql+psycopg://", "postgresql://", 1)
    try:
        taken = daily_backup(pg_dump, libpq_url, backups, date.today())
        prune(backups, "daily-", DAILY_KEEP)
    except Exception:
        log.exception("daily backup failed; continuing without it")
        return
    if taken is not None:
        log.info("daily backup written to %s", taken)


def _start_launch_refresh() -> None:
    """Refresh old prices in a daemon thread. Never fatal: a failure is logged.

    Not joined at shutdown: Postgres's fast stop ends its connection, and a
    daemon thread does not hold the process open.
    """
    try:
        from ledger.clock import today_in_india
        from ledger.desktop.startup_fetch import start_startup_fetch

        start_startup_fetch(today_in_india())
    except Exception:
        log.exception("could not start the launch price refresh; continuing without it")


def _start_server(app):
    import uvicorn

    class Server(uvicorn.Server):
        # It runs in a worker thread; the main thread's handlers own SIGTERM/SIGINT.
        def capture_signals(self):
            return nullcontext()

    port = free_loopback_port()
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_config=None,  # uvicorn's loggers propagate to the api.log handler
        lifespan="on",
    )
    server = Server(config)
    thread = threading.Thread(target=server.run, name="uvicorn", daemon=True)
    thread.start()
    return server, thread, port


def _wait_healthy(port: int, thread: threading.Thread) -> None:
    import httpx

    url = f"http://127.0.0.1:{port}/api/health"
    deadline = time.monotonic() + HEALTH_TIMEOUT
    while time.monotonic() < deadline:
        if not thread.is_alive():
            raise RuntimeError(f"the API server on port {port} exited during startup")
        try:
            if httpx.get(url, timeout=1.0, trust_env=False).status_code == 200:
                return
        except httpx.TransportError:
            pass
        time.sleep(0.1)
    raise RuntimeError(f"the API did not answer {url} within {HEALTH_TIMEOUT:.0f} s")


def _stop_server(server, thread: threading.Thread) -> None:
    server.should_exit = True
    thread.join(SERVER_JOIN_TIMEOUT)
    if thread.is_alive():
        log.warning("API server did not stop within %.0f s", SERVER_JOIN_TIMEOUT)


def _wait_for_stop(parent_pid: int | None) -> str:
    # A child of the shell is reparented (to launchd) when the shell dies; the
    # liveness check also covers a --parent-pid that isn't our direct parent.
    is_child = parent_pid is not None and os.getppid() == parent_pid
    while not _stop.wait(PARENT_CHECK_INTERVAL):
        if parent_pid is None:
            continue
        if is_child and os.getppid() != parent_pid:
            return f"parent {parent_pid} exited (reparented to {os.getppid()})"
        if not _pid_alive(parent_pid):
            return f"parent {parent_pid} exited"
    return "stop requested"


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _acquire_instance_lock(path: Path) -> int | None:
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    return fd


def _configure_logging(logs: Path) -> None:
    root = logging.getLogger()
    target = str(logs / "api.log")
    if any(getattr(h, "baseFilename", None) == os.path.abspath(target) for h in root.handlers):
        return
    handler = RotatingFileHandler(target, maxBytes=5 * 1024 * 1024, backupCount=3)
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s [%(threadName)s] %(message)s")
    )
    root.addHandler(handler)
    root.setLevel(logging.INFO)


def _emit(out: TextIO, line: str) -> None:
    out.write(line + "\n")
    out.flush()


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _clip(text: str) -> str:
    return text if len(text) <= _MAX_MESSAGE else text[: _MAX_MESSAGE - 1] + "…"


def _tail(path: Path, lines: int) -> str:
    try:
        return "\n".join(path.read_text(errors="replace").splitlines()[-lines:])
    except OSError as e:
        return f"(could not read {path}: {e})"


def _fatal_line(tail: str) -> str | None:
    for line in reversed(tail.splitlines()):
        if "FATAL" in line:
            return line.strip()
    return None
