"""The suite must never run against a database that holds real data."""

import pytest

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
