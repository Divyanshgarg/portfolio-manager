import json
import pathlib

from ledger.api.app import create_app

SNAPSHOT = pathlib.Path(__file__).resolve().parents[3] / "frontend" / "src" / "api" / "openapi.json"


def render() -> str:
    return json.dumps(create_app().openapi(), indent=2, sort_keys=True) + "\n"


def test_the_committed_openapi_snapshot_matches_the_api():
    """The frontend's types are generated from this file. Run `make openapi`."""
    assert SNAPSHOT.exists(), "run `make openapi` and commit frontend/src/api/openapi.json"
    assert SNAPSHOT.read_text() == render(), "the API changed: run `make openapi` and commit"
