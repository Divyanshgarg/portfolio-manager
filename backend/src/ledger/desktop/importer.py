"""`ledger desktop import-dump`: move an existing ledger into the app, once.

The owner's data lives in the Docker dev database; a `pg_dump -Fc` of it is
restored into the app's own cluster. It is a one-time move, not a sync: an app
that already holds any account, instrument or transaction refuses the import.

It runs with the app closed. It takes the same instance lock the app does and
holds it throughout, so the app cannot start mid-import. It starts and stops the
cluster itself; on a first run it sets the cluster up exactly as a first launch
would. The restore runs in one transaction. If it, the schema upgrade or the
rebuild fails or is interrupted, the database is dropped and recreated empty, so
the app's next launch is a clean first run. An `import-in-progress` marker covers
the case where even that cleanup never ran (the process was killed): the app
refuses to start, and the next import-dump empties the database instead of
refusing it as not empty. The dump file is only ever read.
"""

from __future__ import annotations

import logging
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import psycopg
from psycopg import sql
from sqlalchemy import create_engine, pool, text
from sqlalchemy.orm import Session

from ledger.desktop.instance import (
    IMPORT_MARKER,
    acquire_instance_lock,
    app_cluster,
    recover_postmaster,
)
from ledger.desktop.migrate import upgrade_safely
from ledger.desktop.paths import AppPaths
from ledger.desktop.ports import free_loopback_port
from ledger.desktop.postgres import AlreadyRunning, PostgresError
from ledger.desktop.settings import DesktopSettings, database_url, load_or_create_settings

log = logging.getLogger("ledger.desktop.importer")

DATA_TABLES = ("accounts", "instruments", "transactions")
_PG_RESTORE_TIMEOUT = 1800  # seconds


class NotEmpty(RuntimeError):
    """The app already holds data; the import was refused and nothing changed."""


class ImportFailed(RuntimeError):
    """The import could not finish; the app's data was left empty or untouched."""


@dataclass(frozen=True)
class ImportSummary:
    transactions: int
    valuation_rows: int


def import_dump(paths: AppPaths, dump: Path) -> ImportSummary:
    """Restore `dump` into the app's empty database, upgrade it, rebuild valuations.

    Raises AlreadyRunning (the app is open), NotEmpty (it already has data) or
    ImportFailed (a bad dump or a failed migration; the database is left empty).
    """
    dump = Path(dump)
    if not dump.is_file():
        raise ImportFailed(f"no such file: {dump}")

    lock = acquire_instance_lock(paths.root)
    if lock is None:
        raise AlreadyRunning("Ledger is running; close it first")
    try:
        return _import_locked(paths, dump)
    except (PostgresError, psycopg.Error) as e:  # the cluster would not set up or start
        raise ImportFailed(" ".join(str(e).split())) from e
    finally:
        os.close(lock)


def _import_locked(paths: AppPaths, dump: Path) -> ImportSummary:
    cluster = app_cluster(paths)
    settings = load_or_create_settings(paths)
    recover_postmaster(cluster)
    if not cluster.is_initialized():
        log.info("initialising a new cluster in %s", paths.pgdata)
        cluster.init(settings.db_user, settings.db_password)

    marker = paths.root / IMPORT_MARKER
    port = free_loopback_port()
    try:
        # Inside the try: pg_ctl can time out with a postmaster still coming up.
        cluster.start(port)
        cluster.ensure_database(settings.db_user, settings.db_password, port,
                                settings.db_name)
        url = database_url(settings, port)
        if marker.exists():
            log.warning("%s exists: an earlier import was cut short; emptying the database",
                        marker)
        elif _has_data(url):
            raise NotEmpty("the app already has data")

        marker.touch()
        _recreate_database(settings, port)
        try:
            _restore(cluster.pg_restore_path, settings, port, dump)
            upgrade_safely(url, cluster.pg_dump_path, paths.backups)
            summary = _rebuild_valuations(url)
        except BaseException as e:  # KeyboardInterrupt too: never leave it half-filled
            log.exception("import failed; leaving the database empty")
            message = " ".join(str(e).split()) or type(e).__name__
            try:
                _recreate_database(settings, port)
            except Exception as cleanup:
                log.exception("could not empty the database after a failed import")
                message += f" (and the database could not be emptied: {cleanup})"
            else:
                marker.unlink(missing_ok=True)
            if not isinstance(e, Exception):
                raise
            raise ImportFailed(message) from e
        marker.unlink(missing_ok=True)
    finally:
        try:
            cluster.stop()
        except Exception:  # must not replace the outcome (NotEmpty, ImportFailed, success)
            log.exception("could not stop Postgres after the import")
    return summary


def _has_data(url: str) -> bool:
    """Whether any of DATA_TABLES has a row (a missing table counts as empty)."""
    engine = create_engine(url, poolclass=pool.NullPool)
    try:
        with engine.connect() as conn:
            for table in DATA_TABLES:
                if conn.execute(text("SELECT to_regclass(:t)"), {"t": f"public.{table}"}).scalar():
                    if conn.execute(text(f"SELECT EXISTS (SELECT 1 FROM {table})")).scalar():
                        return True
        return False
    finally:
        engine.dispose()


def _recreate_database(s: DesktopSettings, port: int) -> None:
    with psycopg.connect(
        host="127.0.0.1", port=port, user=s.db_user, password=s.db_password,
        dbname="postgres", autocommit=True,
    ) as conn:
        name = sql.Identifier(s.db_name)
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(name))
        conn.execute(sql.SQL("CREATE DATABASE {}").format(name))


def _restore(pg_restore: Path, s: DesktopSettings, port: int, dump: Path) -> None:
    """pg_restore into the fresh database; the password travels in PGPASSWORD (R4)."""
    env = dict(os.environ, PGPASSWORD=s.db_password)
    args = [
        str(pg_restore), "--no-owner", "--no-privileges", "--exit-on-error",
        "--single-transaction", "--no-password",
        "--host", "127.0.0.1", "--port", str(port), "--username", s.db_user,
        "--dbname", s.db_name, str(dump),
    ]
    try:
        result = subprocess.run(args, capture_output=True, text=True,
                                timeout=_PG_RESTORE_TIMEOUT, env=env)
    except (OSError, subprocess.SubprocessError) as e:
        raise ImportFailed(f"pg_restore could not run: {e}") from e
    if result.returncode != 0:
        detail = " ".join((result.stderr or result.stdout).split())
        raise ImportFailed(f"pg_restore exited {result.returncode}: {detail}")


def _rebuild_valuations(url: str) -> ImportSummary:
    """What `ledger valuations rebuild` does, on the app's own engine (R7)."""
    from ledger.clock import today_in_india
    from ledger.repositories.write_lock import lock_ledger_writes
    from ledger.services.valuation import ValuationService

    engine = create_engine(url, poolclass=pool.NullPool)
    try:
        with Session(engine) as session:
            lock_ledger_writes(session)
            report = ValuationService(session).rebuild_daily(end=today_in_india())
            session.commit()
            transactions = session.execute(text("SELECT count(*) FROM transactions")).scalar()
        return ImportSummary(transactions=transactions, valuation_rows=report.rows)
    finally:
        engine.dispose()
