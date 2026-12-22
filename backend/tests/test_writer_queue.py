"""Local serialization is an optimization. SQLite remains the cross-instance arbiter."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3
from threading import Barrier
import time
from unittest.mock import patch

import pytest

from backend.actions import ActionLedger
from backend.ledger import Denied
from experiments.run_budget import LIMITS


def test_timeout_does_not_charge_and_next_call_succeeds(tmp_path):
    ledger = ActionLedger(tmp_path / "wait.db")
    ledger.create_run("ws", "r", LIMITS)
    ledger.issue("ws", "g", "a", "r", "edit", "a"*64, int(time.time())+600, 1,
                 intent_id="once", effect="write")
    args = ("ws", "a", "r", "g", "req", "edit", "a"*64)
    with ledger._writer, patch("backend.actions.WRITER_WAIT_SECONDS", .02):
        with pytest.raises(sqlite3.OperationalError, match="local writer wait expired"):
            ledger.reserve(*args, effect="write")
        assert ledger.run_state("ws", "r")["used"]["write"] == 0
    with patch.object(ledger, "_connection", side_effect=sqlite3.OperationalError("temporary")):
        with pytest.raises(sqlite3.OperationalError, match="temporary"):
            ledger.reserve(*args, effect="write")
    assert not ledger._writer.locked()
    assert ledger.reserve(*args, effect="write")["fresh"]
    assert ledger.run_state("ws", "r")["used"]["write"] == 1


def test_two_independent_writer_locks_cannot_duplicate_an_intent(tmp_path):
    path = tmp_path / "separate.db"
    ledgers = (ActionLedger(path), ActionLedger(path))
    assert ledgers[0]._writer is not ledgers[1]._writer
    ledgers[0].create_run("ws", "r", LIMITS)
    for i in range(16):
        ledgers[i % 2].issue("ws", str(i), "a", "r", "edit", "b"*64, int(time.time())+600, 1,
                             intent_id="one", effect="write")
    barrier = Barrier(16)

    def attempt(i):
        barrier.wait(timeout=10)
        try:
            return ledgers[i % 2].reserve("ws", "a", "r", str(i), str(i), "edit", "b"*64, effect="write")["fresh"]
        except Denied as exc:
            assert exc.reason == "intent_consumed"
            return False

    with ThreadPoolExecutor(max_workers=16) as pool:
        assert sum(pool.map(attempt, range(16))) == 1
    assert ActionLedger(path).run_state("ws", "r")["used"]["write"] == 1
