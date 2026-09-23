"""The suite must never run against a database that holds real data."""

import pathlib
import os
import subprocess
import sys

import pytest
from sqlalchemy import create_engine, text

import dbsafety
from dbsafety import NotATestDatabase, assert_test_database, derive_test_url
from ledger.db import engine


def test_the_suite_is_connected_to_a_test_database():
    assert engine.url.database.endswith("_test"), engine.url.database


@pytest.mark.parametrize("name", ["ledger", "production", "ledger_testing", "", None])
def test_the_guard_refuses_a_database_not_named_test(name):
    with pytest.raises(NotATestDatabase):
        assert_test_database(name)


def test_the_guard_accepts_a_test_database():
    assert_test_database("ledger_test")


def test_deriving_the_test_url_keeps_credentials_and_swaps_only_the_name():
    url = "postgresql+psycopg://ledger:s3cret@db.example:6543/ledger"
    assert derive_test_url(url) == (
        "postgresql+psycopg://ledger:s3cret@db.example:6543/ledger_test"
    )


def test_deriving_the_test_url_is_idempotent():
    url = "postgresql+psycopg://u:p@localhost:5432/ledger_test"
    assert derive_test_url(url) == url


def test_the_guard_stops_before_anything_is_created_or_migrated():
    """The guard must run before `_ensure_database_exists()` and the migration.

    `ledger_guard_probe` is deliberately a name that does not end in `_test`,
    so the guard must refuse it -- the same way it would refuse any other
    misconfiguration. It is derived from the real engine's own URL (same
    host, user and password), so this exercises an authentic connection
    rather than an unreachable one, but the database itself is a disposable
    probe that exists only for this test: if the guard were ever broken (for
    example, reordered to run after creation/migration), the worst outcome
    is that this empty, dedicated throwaway database gets created and
    migrated -- never `ledger`, and never anything holding real data. It is
    dropped again in `finally` regardless of outcome, so a broken guard
    can't even leave that behind.

    This single end-to-end test covers three properties at once: the guard
    stops the run with exit code 2 (a bare `except`/re-raise around it, or a
    dropped `pytest.exit`, would surface as a traceback and a different exit
    code instead); the guard runs strictly before any create-or-migrate call
    (reordering the fixture so those run first would let this probe database
    come into existence, which the `pg_database` check below would catch);
    and `TEST_DATABASE_URL` actually overrides the derived URL (a child that
    ignored it would fall back to `ledger_test`, run all its tests, and exit
    0, failing the returncode assertion).
    """
    probe_name = "ledger_guard_probe"
    probe_url = engine.url.set(database=probe_name).render_as_string(hide_password=False)
    admin = create_engine(engine.url.set(database="postgres"), isolation_level="AUTOCOMMIT")

    def _probe_exists() -> bool:
        with admin.connect() as conn:
            return bool(
                conn.execute(
                    text("SELECT 1 FROM pg_database WHERE datname = :name"),
                    {"name": probe_name},
                ).scalar()
            )

    try:
        # Defensive: clear out any leftover from a previously interrupted run
        # before we start, so a stale probe can't produce a false failure.
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{probe_name}"'))

        child_env = dict(os.environ)
        child_env["TEST_DATABASE_URL"] = probe_url
        result = subprocess.run(
            [
                sys.executable, "-m", "pytest",
                str(pathlib.Path(__file__).resolve()),
                "-q", "-p", "no:cacheprovider",
                "-k", "not test_the_guard_stops_before_anything_is_created_or_migrated",
            ],
            cwd=str(dbsafety.REPO_ROOT),
            env=child_env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        combined = result.stdout + result.stderr

        assert result.returncode == 2, combined
        assert f"refusing to run the test suite against {probe_name!r}" in combined, combined
        assert not _probe_exists(), (
            "the guard must stop the run before _ensure_database_exists() "
            "creates anything -- this probe database should never come "
            "into existence"
        )
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{probe_name}"'))
        admin.dispose()


def test_development_url_prefers_the_environment_variable_over_the_env_file(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(dbsafety, "REPO_ROOT", tmp_path)
    (tmp_path / ".env").write_text(
        "DATABASE_URL=postgresql+psycopg://u:p@h:1/from_file\n"
    )
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@h:1/from_env")

    assert dbsafety.development_url().endswith("/from_env")


def test_development_url_reads_the_env_file_and_strips_quotes_when_unset(
    monkeypatch, tmp_path
):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(dbsafety, "REPO_ROOT", tmp_path)
    (tmp_path / ".env").write_text(
        'APP_ENV=dev\nDATABASE_URL="postgresql+psycopg://u:p@h:1/from_file"\n'
    )

    assert dbsafety.development_url() == "postgresql+psycopg://u:p@h:1/from_file"


def test_development_url_falls_back_when_neither_is_set(monkeypatch, tmp_path):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(dbsafety, "REPO_ROOT", tmp_path)

    assert dbsafety.development_url() == dbsafety.FALLBACK_URL
