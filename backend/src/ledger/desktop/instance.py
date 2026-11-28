"""Who owns the app's data folder: the instance lock, and orphan recovery.

Whatever runs the app's cluster (the sidecar, or a one-off command such as
`desktop import-dump`) takes an flock on `<root>/sidecar.lock` first and holds it
until it is done. The kernel drops it if the process dies. Only a held lock means
"Ledger is running". With the lock, a live postmaster on the data directory is an
orphan of a killed process and is stopped (ruling R12).
"""

from __future__ import annotations

import fcntl
import logging
import os
import subprocess
from pathlib import Path

from ledger.desktop.paths import AppPaths, resource_dir
from ledger.desktop.postgres import AlreadyRunning, PostgresCluster, PostgresError

LOCK_NAME = "sidecar.lock"
# Written by import-dump before it restores and removed once the database is whole
# or emptied again. While it exists the database may be half-filled: the sidecar
# refuses to start, and the next import-dump empties the database and goes on.
IMPORT_MARKER = "import-in-progress"

log = logging.getLogger("ledger.desktop.instance")


def app_cluster(paths: AppPaths) -> PostgresCluster:
    """The app's private cluster, run with the bundled Postgres binaries."""
    return PostgresCluster(
        resource_dir() / "postgres" / "bin", paths.pgdata, paths.logs / "postgres.log"
    )


def acquire_instance_lock(root: Path) -> int | None:
    """The held lock's fd (close it to release), or None if another process holds it."""
    fd = os.open(Path(root) / LOCK_NAME, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    return fd


def recover_postmaster(cluster: PostgresCluster) -> None:
    """Clear the data dir for this run: a stale pid file, or an orphaned postmaster.

    Call it with the instance lock held, so no other instance is alive: a live
    postmaster on the data dir is an orphan of a previous one that was killed (R12).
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
        log.warning("stopping an orphaned postmaster (PID %d) left by a previous run", pid)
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
