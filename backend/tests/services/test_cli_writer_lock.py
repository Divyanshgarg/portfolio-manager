"""The CLI rebuilds take the same writer lock as the API's write routes."""

import threading
import time

from sqlalchemy import text
from typer.testing import CliRunner

from ledger import cli
from ledger.db import engine
from ledger.repositories.write_lock import LEDGER_WRITE_LOCK_KEY


def _blocks_until_lock_released(args):
    results = []

    def run():
        results.append(CliRunner().invoke(cli.app, args))

    with engine.connect() as holder:
        holder.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": LEDGER_WRITE_LOCK_KEY})
        thread = threading.Thread(target=run)
        thread.start()
        thread.join(timeout=0.7)
        blocked = thread.is_alive()
        holder.rollback()  # releases the transaction-scoped lock
    thread.join(timeout=10)
    assert not thread.is_alive()
    return blocked, results[0]


def test_recompute_waits_for_the_writer_lock(seeded):
    blocked, result = _blocks_until_lock_released(["recompute"])
    assert blocked, "recompute ran while another writer held the lock"
    assert result.exit_code == 0, result.output


def test_valuations_rebuild_waits_for_the_writer_lock(seeded):
    blocked, result = _blocks_until_lock_released(["valuations", "rebuild"])
    assert blocked, "valuations rebuild ran while another writer held the lock"
    assert result.exit_code == 0, result.output
