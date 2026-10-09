import importlib.util
import pathlib

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "e2e_db.py"


def load():
    spec = importlib.util.spec_from_file_location("e2e_db", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_e2e_url_points_at_a_database_named_e2e():
    e2e = load()

    assert e2e.e2e_url("postgresql+psycopg://u:p@localhost:5432/ledger") == (
        "postgresql+psycopg://u:p@localhost:5432/ledger_e2e")
    assert e2e.e2e_url("postgresql+psycopg://u:p@h/ledger_e2e").endswith("/ledger_e2e")


@pytest.mark.parametrize("name", ["ledger", "ledger_test", None, ""])
def test_the_guard_refuses_any_other_database(name):
    with pytest.raises(RuntimeError, match="_e2e"):
        load().assert_e2e_database(name)
