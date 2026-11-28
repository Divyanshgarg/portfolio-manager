"""pg_dump backups for the desktop app: one a day, and one before every schema upgrade.

Each dump is written to a `.partial` name and renamed into place only once pg_dump
succeeds, so a failed or killed dump never leaves a file that looks complete (and
would block that day's backup). The password never appears on pg_dump's command
line (argv is visible to every local user via `ps`): it travels in PGPASSWORD.
"""

from __future__ import annotations

import os
import subprocess
from datetime import date
from pathlib import Path
from urllib.parse import unquote, urlsplit

DAILY_KEEP = 7
PRE_UPGRADE_KEEP = 3

_PG_DUMP_TIMEOUT = 600  # seconds


class BackupFailed(RuntimeError):
    """pg_dump could not produce a backup."""


def daily_backup(pg_dump: Path, libpq_url: str, backups: Path, today: date) -> Path | None:
    """Write today's `daily-YYYY-MM-DD.dump` unless it exists, then prune to DAILY_KEEP.

    Returns the new dump, or None when today's was already taken.
    """
    target = Path(backups) / f"daily-{today:%Y-%m-%d}.dump"
    if target.exists():
        return None
    _dump(pg_dump, libpq_url, target)
    prune(backups, "daily-", DAILY_KEEP)
    return target


def pre_upgrade_backup(pg_dump: Path, libpq_url: str, backups: Path, old_rev: str) -> Path:
    """Write `pre-upgrade-{old_rev}.dump`; raises BackupFailed if pg_dump fails."""
    target = Path(backups) / f"pre-upgrade-{old_rev}.dump"
    _dump(pg_dump, libpq_url, target)
    return target


def prune(backups: Path, prefix: str, keep: int) -> list[Path]:
    """Delete the oldest (by mtime) `{prefix}*.dump` files beyond `keep`; return them."""
    dumps = sorted(
        (p for p in Path(backups).glob(f"{prefix}*.dump") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    removed = dumps[max(keep, 0):]
    for p in removed:
        p.unlink(missing_ok=True)
    return removed


def _dump(pg_dump: Path, libpq_url: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".partial")
    args, env = _pg_dump_command(Path(pg_dump), libpq_url, partial)
    try:
        result = subprocess.run(
            args, capture_output=True, text=True, timeout=_PG_DUMP_TIMEOUT, env=env
        )
    except (OSError, subprocess.SubprocessError) as e:
        partial.unlink(missing_ok=True)
        raise BackupFailed(f"pg_dump could not run for {target.name}: {e}") from e
    if result.returncode != 0:
        partial.unlink(missing_ok=True)
        detail = (result.stderr or result.stdout).strip()
        raise BackupFailed(f"pg_dump exited {result.returncode} for {target.name}: {detail}")
    os.replace(partial, target)


def _pg_dump_command(pg_dump: Path, libpq_url: str, out: Path) -> tuple[list[str], dict[str, str]]:
    """Split the URL into password-free flags plus a PGPASSWORD environment."""
    u = urlsplit(libpq_url)
    env = dict(os.environ)
    env.pop("PGPASSWORD", None)
    args = [str(pg_dump), "-Fc", "--no-password", "-f", str(out)]
    if u.hostname:
        args += ["--host", u.hostname]
    if u.port:
        args += ["--port", str(u.port)]
    if u.username:
        args += ["--username", unquote(u.username)]
    if u.password is not None:
        env["PGPASSWORD"] = unquote(u.password)
    dbname = unquote(u.path.lstrip("/"))
    if dbname:
        args += ["--dbname", dbname]
    return args, env
