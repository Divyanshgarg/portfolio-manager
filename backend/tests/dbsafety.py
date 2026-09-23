"""Keep the test suite off any database that holds real data.

Imports nothing from `ledger`. The engine binds its URL when `ledger.config`
is first imported, so everything here has to run before that import, and so
must not trigger it.
"""

import os
import pathlib

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
FALLBACK_URL = "postgresql+psycopg://ledger:change-me-locally@localhost:5432/ledger"


class NotATestDatabase(RuntimeError):
    """Raised when the suite would connect to a database not named *_test."""


def development_url() -> str:
    """The URL the application itself would use, read without importing it."""
    if url := os.environ.get("DATABASE_URL"):
        return url
    env_file = REPO_ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() == "DATABASE_URL":
                return value.strip().strip("\"'")
    return FALLBACK_URL


def derive_test_url(dev_url: str) -> str:
    """Point a database URL at `<name>_test`, leaving credentials alone.

    Deriving it, rather than hard-coding a second URL, means a password
    changed in .env reaches the test suite automatically.
    """
    base, sep, name = dev_url.rpartition("/")
    if not sep or not name:
        raise ValueError(f"cannot find a database name in {dev_url!r}")
    return dev_url if name.endswith("_test") else f"{base}/{name}_test"


def assert_test_database(name: str | None) -> None:
    """The check that makes the protection reliable, whatever setup did.

    Redirecting the URL is the mechanism; this is the guarantee. If the
    redirect is ever broken, the suite stops instead of truncating real data.
    """
    if not name or not name.endswith("_test"):
        raise NotATestDatabase(
            f"refusing to run the test suite against {name!r}: the fixtures "
            "TRUNCATE every table, so the database name must end in _test"
        )
