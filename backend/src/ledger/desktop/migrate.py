"""Alembic migrations for the desktop app, with a backup before every schema upgrade."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, pool

from ledger.desktop.backups import PRE_UPGRADE_KEEP, pre_upgrade_backup, prune
from ledger.desktop.paths import resource_dir


class MigrationFailed(RuntimeError):
    """The schema upgrade failed; `backup` is the dump taken just before it, if any."""

    def __init__(self, message: str, backup: Path | None = None) -> None:
        super().__init__(message)
        self.backup = backup


def _alembic_config(sqlalchemy_url: str | None = None) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(resource_dir() / "backend" / "alembic"))
    if sqlalchemy_url is not None:
        # ConfigParser interpolates %, so escape it.
        cfg.set_main_option("sqlalchemy.url", sqlalchemy_url.replace("%", "%%"))
    return cfg


def current_revision(sqlalchemy_url: str) -> str | None:
    """The database's alembic revision; None when alembic_version doesn't exist."""
    engine = create_engine(sqlalchemy_url, poolclass=pool.NullPool)
    try:
        with engine.connect() as conn:
            return MigrationContext.configure(conn).get_current_revision()
    finally:
        engine.dispose()


def head_revision() -> str:
    head = ScriptDirectory.from_config(_alembic_config()).get_current_head()
    if head is None:
        raise RuntimeError("no alembic head revision found")
    return head


def upgrade_safely(sqlalchemy_url: str, pg_dump: Path, backups: Path) -> str | None:
    """Upgrade to head, backing up first when an existing schema is behind.

    Raises BackupFailed (nothing migrated) or MigrationFailed (with `.backup`).
    Returns the pre-upgrade backup path, or None when none was needed.
    """
    current = current_revision(sqlalchemy_url)
    backup: Path | None = None
    if current is not None and current != head_revision():
        libpq_url = sqlalchemy_url.replace("postgresql+psycopg://", "postgresql://", 1)
        backup = pre_upgrade_backup(pg_dump, libpq_url, backups, current)
        prune(backups, "pre-upgrade-", PRE_UPGRADE_KEEP)
    try:
        command.upgrade(_alembic_config(sqlalchemy_url), "head")
    except Exception as e:
        where = f"; the database was backed up first to {backup}" if backup else ""
        raise MigrationFailed(
            f"database migration from {current or 'an empty database'} to head failed: "
            f"{e}{where}",
            backup=backup,
        ) from e
    return backup
