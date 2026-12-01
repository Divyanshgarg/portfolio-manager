import socket
import stat

from ledger.desktop.paths import app_paths, resource_dir
from ledger.desktop.ports import free_loopback_port
from ledger.desktop.settings import DesktopSettings, database_url, load_or_create_settings


def test_paths_are_created_under_the_root(tmp_path):
    p = app_paths(tmp_path)
    assert p.backups.is_dir() and p.logs.is_dir() and not p.pgdata.exists()
    assert p.config_file == tmp_path / "config.json"


def test_ledger_home_overrides_the_default(tmp_path, monkeypatch):
    monkeypatch.setenv("LEDGER_HOME", str(tmp_path))
    assert app_paths().root == tmp_path


def test_settings_are_generated_once_and_private(tmp_path):
    p = app_paths(tmp_path)
    first = load_or_create_settings(p)
    assert len(first.db_password) >= 40
    assert load_or_create_settings(p) == first
    assert stat.S_IMODE(p.config_file.stat().st_mode) == 0o600


def test_database_url_is_loopback(tmp_path):
    s = DesktopSettings("ledger", "pw", "ledger")
    assert database_url(s, 54321) == "postgresql+psycopg://ledger:pw@127.0.0.1:54321/ledger"


def test_free_port_is_bindable():
    port = free_loopback_port()
    with socket.socket() as s:
        s.bind(("127.0.0.1", port))


def test_resource_dir_unfrozen_is_the_repo_root():
    assert (resource_dir() / "pyproject.toml").is_file()
