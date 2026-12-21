import sqlite3

import pytest

from backend.ledger import Ledger


@pytest.mark.parametrize("damage", [
    "DELETE FROM refund_grant_spend", "UPDATE refund_day_spend SET cents=0",
    "UPDATE refund_outstanding SET cents=0",
])
def test_restart_rejects_counter_drift(tmp_path, damage):
    path = tmp_path / "recovery.db"
    ledger = Ledger(path, unresolved_limit=500, burst_limit=500)
    ledger.issue("ws", "g", "a", "ch_x", 500, 4000000000)
    ledger.reserve("ws", "a", "g", "r", 100, 500)
    assert Ledger(path).outstanding("ws") == 100
    with sqlite3.connect(path) as db:
        db.execute(damage)
    with pytest.raises(sqlite3.IntegrityError, match="ledger mismatch"):
        Ledger(path)
