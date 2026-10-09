from fastapi.testclient import TestClient

from ledger.api.app import create_app


def test_a_foreign_host_header_is_refused():
    r = TestClient(create_app()).get("/health", headers={"Host": "evil.example"})

    assert r.status_code == 400


def test_loopback_hosts_are_served():
    client = TestClient(create_app())

    assert client.get("/health").status_code == 200
    for host in ("127.0.0.1:8000", "localhost:8000"):
        assert client.get("/health", headers={"Host": host}).status_code == 200
