import os
import stat

import psycopg
import pytest

from ledger.desktop.ports import free_loopback_port
from ledger.desktop.postgres import AlreadyRunning, PostgresCluster


def test_init_start_stop_roundtrip(cluster):
    cluster.init("ledger", "pw")
    assert cluster.is_initialized()
    port = free_loopback_port()
    cluster.start(port)
    cluster.ensure_database("ledger", "pw", port, "ledger")
    with psycopg.connect(f"postgresql://ledger:pw@127.0.0.1:{port}/ledger") as c:
        assert c.execute("select 1").fetchone() == (1,)
    cluster.stop()
    assert not (cluster.data_dir / "postmaster.pid").exists()


def test_ensure_database_is_idempotent(cluster):
    cluster.init("ledger", "pw")
    port = free_loopback_port()
    cluster.start(port)
    cluster.ensure_database("ledger", "pw", port, "ledger")
    cluster.ensure_database("ledger", "pw", port, "ledger")
    cluster.stop()


def test_password_is_required(cluster):  # scram, not trust
    cluster.init("ledger", "pw")
    port = free_loopback_port()
    cluster.start(port)
    with pytest.raises(psycopg.OperationalError):
        psycopg.connect(f"postgresql://ledger:wrong@127.0.0.1:{port}/postgres")
    cluster.stop()


def test_init_leaves_no_password_file_behind(cluster, tmp_path):
    cluster.init("ledger", "pw")
    leftovers = [p for p in tmp_path.rglob("*") if p.is_file() and p.read_bytes() == b"pw"]
    assert leftovers == []
    assert stat.S_IMODE(cluster.data_dir.stat().st_mode) == 0o700


def test_stale_pid_is_removed(cluster):
    cluster.init("ledger", "pw")
    (cluster.data_dir / "postmaster.pid").write_text("999999\n")
    assert cluster.recover_stale_pid() is True
    assert not (cluster.data_dir / "postmaster.pid").exists()


def test_no_pid_file_is_nothing_to_recover(cluster):
    cluster.init("ledger", "pw")
    assert cluster.recover_stale_pid() is False


def test_refuses_when_live_postmaster_owns_data_dir(cluster):
    cluster.init("ledger", "pw")
    cluster.start(free_loopback_port())
    with pytest.raises(AlreadyRunning):
        cluster.recover_stale_pid()
    cluster.stop()


def test_stop_when_not_running_is_a_no_op(cluster):
    cluster.stop()  # not even initialized
    cluster.init("ledger", "pw")
    cluster.stop()


def test_binds_only_loopback(cluster):
    cluster.init("ledger", "pw")
    port = free_loopback_port()
    cluster.start(port)
    with psycopg.connect(f"postgresql://ledger:pw@127.0.0.1:{port}/postgres") as c:
        assert c.execute("SHOW listen_addresses").fetchone() == ("127.0.0.1",)
        assert c.execute("SHOW unix_socket_directories").fetchone() == ("",)
    assert not any(p.name.startswith(".s.PGSQL") for p in cluster.data_dir.iterdir())
    cluster.stop()


def test_password_never_reaches_argv(cluster, monkeypatch):
    import subprocess

    seen = []
    real_run = subprocess.run

    def spy(args, *a, **kw):
        seen.append(list(args))
        return real_run(args, *a, **kw)

    monkeypatch.setattr(subprocess, "run", spy)
    cluster.init("ledger", "s3cret-pw")
    cluster.start(free_loopback_port())
    cluster.stop()
    assert seen and not any("s3cret-pw" in arg for args in seen for arg in args)


def test_tool_paths_point_into_bin_dir(pg_bin, tmp_path):
    c = PostgresCluster(pg_bin, tmp_path / "pgdata", tmp_path / "log")
    assert c.pg_dump_path == pg_bin / "pg_dump"
    assert c.pg_restore_path == pg_bin / "pg_restore"
    assert os.fspath(c.data_dir) == os.fspath(tmp_path / "pgdata")


@pytest.mark.parametrize("tool", ["pg_dump_path", "pg_restore_path"])
def test_bundled_client_tools_exist_and_are_16(pg_bin, tmp_path, tool):
    import subprocess

    path = getattr(PostgresCluster(pg_bin, tmp_path / "pgdata", tmp_path / "log"), tool)
    assert path.is_file()
    out = subprocess.run([str(path), "--version"], capture_output=True, text=True, check=True)
    assert "(PostgreSQL) 16." in out.stdout


def test_a_cut_short_init_leaves_no_cluster_behind(cluster, monkeypatch):
    """initdb runs in a staging dir; until it completes, the data dir never appears."""
    import ledger.desktop.postgres as pg
    from ledger.desktop.postgres import PostgresError

    real_run = PostgresCluster._run

    def initdb_then_fail(self, tool, *args, timeout):
        real_run(self, tool, *args, timeout=timeout)
        raise PostgresError("initdb exited 1: cut short")

    monkeypatch.setattr(pg.PostgresCluster, "_run", initdb_then_fail)
    with pytest.raises(PostgresError):
        cluster.init("ledger", "pw")
    monkeypatch.undo()
    assert not cluster.is_initialized()
    assert not cluster.data_dir.with_name("pgdata.initdb").exists()
    cluster.init("ledger", "pw")  # the next attempt starts clean
    assert cluster.is_initialized()


def test_init_discards_a_staging_dir_left_by_a_killed_run(cluster):
    staging = cluster.data_dir.with_name("pgdata.initdb")
    staging.mkdir(parents=True)
    (staging / "PG_VERSION").write_text("16\n")
    cluster.init("ledger", "pw")
    assert cluster.is_initialized()
    assert not staging.exists()
