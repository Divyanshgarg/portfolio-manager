"""The desktop app's private config: a generated database password."""

from __future__ import annotations

import json
import os
import secrets
from dataclasses import asdict, dataclass

from ledger.desktop.paths import AppPaths


@dataclass(frozen=True)
class DesktopSettings:
    db_user: str
    db_password: str
    db_name: str


def load_or_create_settings(paths: AppPaths) -> DesktopSettings:
    try:
        # O_EXCL + 0o600 at creation: the password is never readable by others.
        fd = os.open(paths.config_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return DesktopSettings(**json.loads(paths.config_file.read_text()))
    settings = DesktopSettings("ledger", secrets.token_urlsafe(32), "ledger")
    with os.fdopen(fd, "w") as f:
        json.dump(asdict(settings), f)
    return settings


def database_url(s: DesktopSettings, port: int) -> str:
    return f"postgresql+psycopg://{s.db_user}:{s.db_password}@127.0.0.1:{port}/{s.db_name}"
