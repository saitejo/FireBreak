"""Schema stability must coexist with repairing incompatible reservation triggers."""
import sqlite3
import time

import pytest

from backend.actions import ActionLedger


def version(path):
    with sqlite3.connect(path) as db:
        return db.execute("PRAGMA schema_version").fetchone()[0]


def test_healthy_restart_leaves_schema_unchanged(tmp_path):
    path = tmp_path / "ledger.db"
    ActionLedger(path).close()
    original = version(path)
    ActionLedger(path).close()
    assert version(path) == original


@pytest.mark.parametrize("name", [
    "count_action_reservation", "fence_action_operations_v1", "fence_action_events_v1"
])
def test_restart_repairs_stale_trigger_exactly_once(tmp_path, name):
    path = tmp_path / "ledger.db"
    first = ActionLedger(path)
    first.create_run("ws", "r", dict(read=1, private_read=0, write=0, external=0))
    first.issue("ws", "g", "agent", "r", "list", "a"*64, int(time.time())+600, 1)
    first.close()
    query = "SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?"
    with sqlite3.connect(path) as db:
        sql = db.execute(query, (name,)).fetchone()[0]
        db.execute(f"DROP TRIGGER {name}")
        db.execute(f"CREATE TRIGGER {name} AFTER INSERT ON action_operations BEGIN SELECT 1; END")
    reopened = ActionLedger(path)
    with sqlite3.connect(path) as db:
        assert db.execute(query, (name,)).fetchone()[0] == sql
    reopened.reserve("ws", "agent", "r", "g", "q", "list", "a"*64, effect="read")
    assert reopened.run_state("ws", "r")["used"]["read"] == 1
    reopened.close()
    repaired = version(path)
    ActionLedger(path).close()
    assert version(path) == repaired
