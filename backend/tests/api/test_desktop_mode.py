import pytest
from fastapi.testclient import TestClient

from ledger.api.app import create_app
from ledger.api.deps import get_session


@pytest.fixture
def desktop_client(tmp_path, session):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><div id=root></div>")
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "theme-init.js").write_text("paint()")
    app = create_app(api_prefix="/api", static_dir=tmp_path)
    app.dependency_overrides[get_session] = lambda: session
    return TestClient(app)


def test_health_lives_under_the_prefix(desktop_client):
    assert desktop_client.get("/api/health").json() == {"status": "ok"}


def test_routers_live_under_the_prefix(desktop_client):
    assert desktop_client.get("/api/instruments").status_code == 200


def test_root_serves_index(desktop_client):
    r = desktop_client.get("/")
    assert r.status_code == 200 and "id=root" in r.text


def test_deep_link_falls_back_to_index(desktop_client):
    assert "id=root" in desktop_client.get("/holdings/xyz").text


def test_assets_are_served(desktop_client):
    assert desktop_client.get("/assets/app.js").text == "console.log(1)"


def test_unknown_api_path_is_json_404(desktop_client):
    r = desktop_client.get("/api/unknown")
    assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")
    assert r.json() == {"detail": "Not Found"}


def test_bare_api_path_is_json_404(desktop_client):
    r = desktop_client.get("/api")
    assert r.status_code == 404 and r.json() == {"detail": "Not Found"}


def test_path_merely_starting_with_api_is_a_ui_path(desktop_client):
    assert "id=root" in desktop_client.get("/apiary").text


def test_default_app_is_unchanged():
    assert TestClient(create_app()).get("/health").status_code == 200


def test_top_level_files_are_served_as_themselves(desktop_client):
    """Vite copies public/ (theme-init.js) to the root of the build; it must not get index.html."""
    r = desktop_client.get("/theme-init.js")
    assert r.text == "paint()"
    assert r.headers["content-type"].startswith(("text/javascript", "application/javascript"))


def test_paths_outside_the_ui_folder_fall_back_to_index(desktop_client):
    assert "id=root" in desktop_client.get("/..%2F..%2Fetc%2Fpasswd").text
    assert "id=root" in desktop_client.get("/assets").text
