import pytest
from alembic import command
from alembic.config import Config

from ledger.desktop.backups import BackupFailed
from ledger.desktop.migrate import (
    MigrationFailed,
    current_revision,
    head_revision,
    upgrade_safely,
)
from ledger.desktop.paths import resource_dir

ONE_BEFORE_HEAD = "f5e4a6b7c8d9"


def alembic_upgrade(url: str, rev: str) -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(resource_dir() / "backend" / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(cfg, rev)


def test_one_before_head_is_still_right():
    from alembic.script import ScriptDirectory

    cfg = Config()
    cfg.set_main_option("script_location", str(resource_dir() / "backend" / "alembic"))
    assert ScriptDirectory.from_config(cfg).get_revision(head_revision()).down_revision == (
        ONE_BEFORE_HEAD
    )


def test_fresh_database_migrates_without_a_backup(running_db, tmp_path):
    # Also proves env.py honours the code-set URL: the suite's DATABASE_URL points
    # at ledger_test, so a settings-driven migration would leave this DB empty.
    assert current_revision(running_db.url) is None
    assert upgrade_safely(running_db.url, running_db.pg_dump, tmp_path) is None
    assert current_revision(running_db.url) == head_revision()


def test_older_revision_is_backed_up_first(running_db, tmp_path):
    alembic_upgrade(running_db.url, ONE_BEFORE_HEAD)
    backup = upgrade_safely(running_db.url, running_db.pg_dump, tmp_path)
    assert backup.name == f"pre-upgrade-{ONE_BEFORE_HEAD}.dump"
    assert backup.stat().st_size > 0
    assert current_revision(running_db.url) == head_revision()


def test_at_head_no_backup(running_db, tmp_path):
    upgrade_safely(running_db.url, running_db.pg_dump, tmp_path)
    assert upgrade_safely(running_db.url, running_db.pg_dump, tmp_path) is None


def test_failed_backup_blocks_the_migration(running_db, tmp_path):
    alembic_upgrade(running_db.url, ONE_BEFORE_HEAD)
    with pytest.raises(BackupFailed):
        upgrade_safely(running_db.url, tmp_path / "no-such-pg_dump", tmp_path)
    assert current_revision(running_db.url) == ONE_BEFORE_HEAD


def test_failed_migration_names_its_backup(running_db, tmp_path, monkeypatch):
    alembic_upgrade(running_db.url, ONE_BEFORE_HEAD)
    # upgrade_safely looks the function up as `command.upgrade` at call time.
    monkeypatch.setattr(
        "alembic.command.upgrade", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
    )
    with pytest.raises(MigrationFailed) as e:
        upgrade_safely(running_db.url, running_db.pg_dump, tmp_path)
    assert e.value.backup.name == f"pre-upgrade-{ONE_BEFORE_HEAD}.dump"
    assert e.value.backup.exists()
    assert isinstance(e.value.__cause__, RuntimeError)
    assert "boom" in str(e.value) and e.value.backup.name in str(e.value)


def test_pre_upgrade_backups_are_pruned_to_three(running_db, tmp_path):
    for rev in ("a1", "a2", "a3", "a4"):
        (tmp_path / f"pre-upgrade-{rev}.dump").write_text("x")
    alembic_upgrade(running_db.url, ONE_BEFORE_HEAD)
    backup = upgrade_safely(running_db.url, running_db.pg_dump, tmp_path)
    remaining = list(tmp_path.glob("pre-upgrade-*.dump"))
    assert len(remaining) == 3 and backup in remaining

