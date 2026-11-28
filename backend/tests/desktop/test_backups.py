import os
import subprocess
from datetime import date

import pytest

from ledger.desktop import backups
from ledger.desktop.backups import (
    DAILY_KEEP,
    PRE_UPGRADE_KEEP,
    BackupFailed,
    daily_backup,
    pre_upgrade_backup,
    prune,
)


def test_daily_backup_once_per_day(running_db, tmp_path):
    first = daily_backup(running_db.pg_dump, running_db.libpq_url, tmp_path, date(2026, 12, 1))
    assert first.name == "daily-2026-12-01.dump" and first.stat().st_size > 0
    assert daily_backup(running_db.pg_dump, running_db.libpq_url, tmp_path, date(2026, 12, 1)) is None


def test_prune_keeps_newest(tmp_path):
    for i in range(9):
        f = tmp_path / f"daily-2026-12-0{i+1}.dump"
        f.write_text("x")
        os.utime(f, (i, i))
    removed = prune(tmp_path, "daily-", DAILY_KEEP)
    assert sorted(p.name for p in removed) == ["daily-2026-12-01.dump", "daily-2026-12-02.dump"]
    assert len(list(tmp_path.glob("daily-*.dump"))) == 7


def test_prune_does_not_touch_the_other_kind(tmp_path):
    (tmp_path / "pre-upgrade-abc.dump").write_text("x")
    prune(tmp_path, "daily-", 0)
    assert (tmp_path / "pre-upgrade-abc.dump").exists()


def test_prune_ignores_partial_files(tmp_path):
    partial = tmp_path / "daily-2026-12-01.dump.partial"
    partial.write_text("x")
    assert prune(tmp_path, "daily-", 0) == []
    assert partial.exists()


def test_keep_constants():
    assert (DAILY_KEEP, PRE_UPGRADE_KEEP) == (7, 3)


def _failing_pg_dump(tmp_path):
    """A fake pg_dump that writes half a file to its -f target, then exits 1."""
    script = tmp_path / "bin" / "pg_dump"
    script.parent.mkdir()
    script.write_text(
        '#!/bin/sh\nwhile [ $# -gt 0 ]; do\n'
        '  case "$1" in -f) echo half > "$2"; shift;; esac; shift\ndone\n'
        'echo "pg_dump: error: connection failed" >&2\nexit 1\n'
    )
    script.chmod(0o755)
    return script


def test_failed_daily_backup_leaves_no_dump(tmp_path):
    out = tmp_path / "backups"
    url = "postgresql://ledger:pw@127.0.0.1:1/ledger"
    with pytest.raises(BackupFailed, match="connection failed"):
        daily_backup(_failing_pg_dump(tmp_path), url, out, date(2026, 12, 1))
    assert list(out.iterdir()) == []  # no daily-*.dump, no .partial


def test_failed_pre_upgrade_backup_leaves_no_dump(tmp_path):
    out = tmp_path / "backups"
    url = "postgresql://ledger:pw@127.0.0.1:1/ledger"
    with pytest.raises(BackupFailed):
        pre_upgrade_backup(_failing_pg_dump(tmp_path), url, out, "abc")
    assert list(out.iterdir()) == []


def test_missing_pg_dump_is_a_backup_failure(tmp_path):
    with pytest.raises(BackupFailed):
        pre_upgrade_backup(tmp_path / "no-such-pg_dump", "postgresql://u:p@127.0.0.1:1/d",
                           tmp_path, "abc")


def test_password_never_reaches_argv(running_db, tmp_path, monkeypatch):
    calls = []
    real_run = subprocess.run

    def spy(args, *a, **k):
        calls.append((list(args), k.get("env") or {}))
        return real_run(args, *a, **k)

    monkeypatch.setattr(backups.subprocess, "run", spy)
    daily_backup(running_db.pg_dump, running_db.libpq_url, tmp_path, date(2026, 12, 1))
    pre_upgrade_backup(running_db.pg_dump, running_db.libpq_url, tmp_path, "abc")
    assert len(calls) == 2
    for argv, env in calls:
        assert not any(running_db.password in arg for arg in argv), argv
        assert env.get("PGPASSWORD") == running_db.password
