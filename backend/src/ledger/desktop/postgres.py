"""The desktop app's private Postgres cluster: init, start, stop, recover.

The cluster listens on 127.0.0.1 only, over TCP, with no Unix socket. Passwords
never appear on a command line (argv is visible to every local user via `ps`):
initdb reads it from a 0600 file that is deleted straight after.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import psycopg
from psycopg import sql

# pg_ctl status exit codes: 3 = not running, 4 = no accessible data directory.
_PG_CTL_NOT_RUNNING = {3, 4}


class AlreadyRunning(RuntimeError):
    """A live postmaster already owns the data directory."""


class PostgresError(RuntimeError):
    """A Postgres tool exited non-zero."""


class PostgresCluster:
    def __init__(self, bin_dir: Path, data_dir: Path, log_file: Path) -> None:
        self.bin_dir = Path(bin_dir)
        self.data_dir = Path(data_dir)
        self.log_file = Path(log_file)

    @property
    def pg_dump_path(self) -> Path:
        return self.bin_dir / "pg_dump"

    @property
    def pg_restore_path(self) -> Path:
        return self.bin_dir / "pg_restore"

    @property
    def _pid_file(self) -> Path:
        return self.data_dir / "postmaster.pid"

    def is_initialized(self) -> bool:
        return (self.data_dir / "PG_VERSION").exists()

    def init(self, user: str, password: str) -> None:
        """initdb into a staging dir beside the data dir, renamed into place once complete.

        initdb writes PG_VERSION early, so a run cut short in place would leave a
        half-made cluster that is_initialized() trusts. Staged, the data dir only
        ever appears whole; a staging dir left by a killed run is discarded.
        """
        self.data_dir.parent.mkdir(parents=True, exist_ok=True)
        staging = self.data_dir.with_name(self.data_dir.name + ".initdb")
        shutil.rmtree(staging, ignore_errors=True)
        # mkstemp creates the file 0600; it sits beside the data dir, never inside it
        # (initdb wants an empty or absent data dir).
        fd, pwfile = tempfile.mkstemp(prefix=".pwfile-", dir=self.data_dir.parent)
        try:
            with os.fdopen(fd, "w") as f:
                f.write(password)
            self._run(
                "initdb",
                "-D", str(staging),
                "-U", user,
                "--auth=scram-sha-256",
                f"--pwfile={pwfile}",
                "-E", "UTF8",
                "--locale=C",
                timeout=300,
            )
            try:
                os.rename(staging, self.data_dir)  # replaces an absent or empty data dir
            except OSError as e:
                raise PostgresError(f"could not move the new cluster into {self.data_dir}: {e}") \
                    from e
        finally:
            os.unlink(pwfile)
            shutil.rmtree(staging, ignore_errors=True)

    def recover_stale_pid(self) -> bool:
        """Remove postmaster.pid left by a crash. Raises AlreadyRunning if its PID is alive."""
        try:
            first = self._pid_file.read_text().splitlines()[:1]
        except FileNotFoundError:
            return False
        try:
            pid = int(first[0].strip()) if first else 0
        except ValueError:
            pid = 0  # unreadable: no postmaster could have written it
        if pid > 0:  # never os.kill(0 or negative): that targets process groups
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                pass  # dead: the file is stale
            except PermissionError:
                raise AlreadyRunning(f"PID {pid} in {self._pid_file} is alive") from None
            else:
                raise AlreadyRunning(f"PID {pid} in {self._pid_file} is alive")
        self._pid_file.unlink(missing_ok=True)
        return True

    def start(self, port: int) -> None:
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        # TCP on 127.0.0.1 only; no Unix socket (macOS caps socket paths at 103 chars).
        opts = f"-c listen_addresses=127.0.0.1 -p {int(port)} -c unix_socket_directories=''"
        self._run(
            "pg_ctl",
            "-D", str(self.data_dir),
            "-w", "-t", "30",
            "-l", str(self.log_file),
            "start",
            "-o", opts,
            timeout=60,
        )

    def stop(self) -> None:
        """Fast shutdown; a no-op when the cluster isn't running (or doesn't exist)."""
        if not self._pid_file.exists():
            return
        status = subprocess.run(
            [str(self.bin_dir / "pg_ctl"), "-D", str(self.data_dir), "status"],
            capture_output=True, text=True, timeout=30,
        )
        if status.returncode in _PG_CTL_NOT_RUNNING:
            return
        self._run("pg_ctl", "-D", str(self.data_dir), "-w", "-t", "10", "stop", "-m", "fast",
                  timeout=30)

    def ensure_database(self, user: str, password: str, port: int, name: str) -> None:
        with psycopg.connect(
            host="127.0.0.1", port=port, user=user, password=password,
            dbname="postgres", autocommit=True,
        ) as conn:
            exists = conn.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s", (name,)
            ).fetchone()
            if not exists:
                conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))

    def _run(self, tool: str, *args: str, timeout: float) -> None:
        result = subprocess.run(
            [str(self.bin_dir / tool), *args], capture_output=True, text=True, timeout=timeout
        )
        if result.returncode != 0:
            raise PostgresError(
                f"{tool} exited {result.returncode}: {(result.stderr or result.stdout).strip()}"
            )
