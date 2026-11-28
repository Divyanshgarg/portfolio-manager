"""Smoke-test a built sidecar binary: start it, hit the API and UI, stop it cleanly.

    python scripts/smoke_sidecar.py dist/ledger-desktop/ledger-desktop

Runs `<binary> desktop run` against a throwaway LEDGER_HOME (with a space in its path, like
"Application Support"), waits for `ready <port>`, checks /api/health and /, sends SIGTERM and
expects exit 0 with no postmaster.pid left. Prints `smoke: ok`, or `smoke: FAIL <reason>` and
exits 1. The child (and any Postgres it left behind) is always killed and the temp dir removed.
"""

from __future__ import annotations

import os
import queue
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

READY_TIMEOUT = 60.0  # the shell waits 60 s too; a first exec after a build can take ~30 s
EXIT_TIMEOUT = 15.0


class SmokeFailed(Exception):
    pass


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: smoke_sidecar.py <binary>", file=sys.stderr)
        return 2
    binary = Path(argv[1]).resolve()
    if not binary.is_file():
        print(f"smoke: FAIL binary not found: {binary}", file=sys.stderr)
        return 1

    home = Path(tempfile.mkdtemp(prefix="ledger smoke "))
    stderr_path = home.parent / f"{home.name}.stderr.log"
    proc: subprocess.Popen[str] | None = None
    try:
        env = dict(os.environ)
        env.pop("DATABASE_URL", None)
        env["LEDGER_HOME"] = str(home)
        with open(stderr_path, "w") as stderr_file:
            started = time.monotonic()
            proc = subprocess.Popen(
                [str(binary), "desktop", "run"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=stderr_file,
                env=env,
                text=True,
            )
            try:
                run_checks(proc, home, started)
            except SmokeFailed as exc:
                print(f"smoke: FAIL {exc}", file=sys.stderr)
                print_tail("child stderr", stderr_path)
                print_tail("api.log", home / "logs" / "api.log")
                return 1
        print("smoke: ok")
        return 0
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
        kill_orphan_postmaster(home / "pgdata")
        shutil.rmtree(home, ignore_errors=True)
        stderr_path.unlink(missing_ok=True)


def run_checks(proc: subprocess.Popen[str], home: Path, started: float) -> None:
    # 1-2. wait for the one protocol line
    lines: queue.Queue[str | None] = queue.Queue()
    threading.Thread(target=_pump, args=(proc, lines), daemon=True).start()
    try:
        line = lines.get(timeout=READY_TIMEOUT)
    except queue.Empty:
        raise SmokeFailed(f"no protocol line within {READY_TIMEOUT:.0f} s") from None
    if line is None:
        raise SmokeFailed(f"exited ({proc.wait()}) before printing a protocol line")
    parts = line.split()
    if len(parts) != 2 or parts[0] != "ready" or not parts[1].isdigit():
        raise SmokeFailed(f"expected 'ready <port>', got {line!r}")
    port = int(parts[1])
    print(f"smoke: ready on port {port} after {time.monotonic() - started:.1f} s")

    # 3. API and UI answer
    status, _ = get(f"http://127.0.0.1:{port}/api/health")
    if status != 200:
        raise SmokeFailed(f"/api/health returned {status}")
    status, body = get(f"http://127.0.0.1:{port}/")
    if status != 200 or '<div id="root">' not in body:
        raise SmokeFailed(f"/ returned {status} without <div id=\"root\">")

    # 4-5. clean shutdown
    proc.send_signal(signal.SIGTERM)
    try:
        code = proc.wait(timeout=EXIT_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise SmokeFailed(f"still running {EXIT_TIMEOUT:.0f} s after SIGTERM") from None
    if code != 0:
        raise SmokeFailed(f"exit code {code} after SIGTERM")
    pid_file = home / "pgdata" / "postmaster.pid"
    if pid_file.exists():
        raise SmokeFailed(f"{pid_file} left behind after shutdown")


def _pump(proc: subprocess.Popen[str], lines: queue.Queue[str | None]) -> None:
    assert proc.stdout is not None
    for raw in proc.stdout:
        lines.put(raw.rstrip("\n"))
    lines.put(None)


def get(url: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except OSError as exc:
        raise SmokeFailed(f"GET {url} failed: {exc}") from None


def kill_orphan_postmaster(pgdata: Path) -> None:
    """If a killed sidecar left Postgres running, shut it down (immediate) so nothing leaks."""
    try:
        pid = int((pgdata / "postmaster.pid").read_text().splitlines()[0])
    except (OSError, ValueError, IndexError):
        return
    try:
        os.kill(pid, signal.SIGQUIT)
    except OSError:
        return
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            return
        time.sleep(0.1)
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


def print_tail(label: str, path: Path, lines: int = 30) -> None:
    try:
        tail = path.read_text(errors="replace").splitlines()[-lines:]
    except OSError:
        return
    if tail:
        print(f"--- {label} (last {len(tail)} lines) ---", file=sys.stderr)
        print("\n".join(tail), file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
