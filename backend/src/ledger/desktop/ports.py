"""Loopback port helpers."""

from __future__ import annotations

import socket
import time


def free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def preferred_loopback_port(preferred: int, *, wait: float = 3.0, sleep=time.sleep) -> int:
    """`preferred` if it is free on 127.0.0.1, else any free port.

    The desktop UI is served from http://127.0.0.1:<port>, and the webview keeps
    localStorage (theme, holdings sort) per origin. A port that stays the same
    from launch to launch keeps those settings; a random one loses them.

    Probes with SO_REUSEADDR, as uvicorn binds, so the last run's closed socket
    lingering in TIME_WAIT does not count as busy, and keeps trying for `wait`
    seconds in case the previous app is still shutting down.
    """
    deadline = time.monotonic() + wait
    while True:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", preferred))
                return preferred
            except OSError:
                pass
        if time.monotonic() >= deadline:
            return free_loopback_port()
        sleep(0.25)
