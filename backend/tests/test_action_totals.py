import sqlite3
import time

import pytest

from backend.actions import ActionLedger
from backend.ledger import Denied
from experiments.run_budget import LIMITS


@pytest.mark.parametrize("change", [
    "UPDATE action_totals SET calls=2",
    "UPDATE action_totals SET units=1",
    "DELETE FROM action_totals",
    "INSERT INTO action_totals VALUES('ws','other','external',1,1)",
])
def test_startup_rejects_derived_counter_drift(tmp_path, change):
    path = tmp_path / "totals.db"
    ledger = ActionLedger(path)
    ledger.create_run("ws", "run", LIMITS | {"private_read": 4})
    ledger.issue("ws", "g", "a", "run", "records", "a"*64, int(time.time())+3600, 5, units_per_call=3)
    args = ("ws", "a", "run", "g", "id", "records", "a"*64)
    op = ledger.reserve(*args, effect="private_read")
    assert not ledger.reserve(*args, effect="private_read")["fresh"]
    ledger.finish("ws", op["operation_id"], "unknown")
    with pytest.raises(Denied, match="run_limit"):
        ledger.reserve("ws", "a", "run", "g", "id2", "records", "a"*64, effect="private_read")
    original = ActionLedger(path)
    assert original.run_state("ws", "run")["used"]["private_read"] == 3
    assert original.overview("ws")["grants"][0]["generation"] == 1
    with sqlite3.connect(path) as db:
        db.execute(change)
    with pytest.raises(sqlite3.DatabaseError, match="inconsistent action totals"):
        ActionLedger(path)
