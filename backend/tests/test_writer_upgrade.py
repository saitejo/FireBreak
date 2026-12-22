"""Check stale SQL shapes without requiring git or an archived backend in CI."""
import sqlite3
import time

import pytest

from backend.actions import ActionLedger
from experiments.run_budget import LIMITS


class StaleEvents(ActionLedger):
    @staticmethod
    def _event(db, workspace, event, reason=None, grant_id=None, operation_id=None, run_id=None, parent_run_id=None, **_):
        # A18 insert shape. A17 did not include parent_run_id either.
        db.execute("""INSERT INTO action_events(workspace,event,reason,grant_id,operation_id,timestamp,run_id,parent_run_id)
                      VALUES(?,?,?,?,?,?,?,?)""",
                   (workspace, event, reason, grant_id, operation_id, int(time.time()), run_id, parent_run_id))


def test_older_mutations_rollback_on_event_failure(tmp_path):
    path = tmp_path / "ledger.db"
    ledger = ActionLedger(path)
    ledger.create_run("ws", "root", LIMITS)
    ledger.create_run("ws", "child", LIMITS, parent_run_id="root")
    args = ("ws", "a", "child", "g", "r", "edit", "a"*64)
    grant = ("a", "child", "edit", "a"*64, int(time.time())+300, 2)
    ledger.issue("ws", "g", *grant)
    old = StaleEvents(path)
    for fn, values in [(old.issue, ("ws", "new", *grant)), (old.stop, ("ws", "root")),
                       (old.revoke, ("ws", "g"))]:
        with pytest.raises(sqlite3.IntegrityError, match="obsolete_writer"):
            fn(*values)
    # Even a successful reservation insert must roll back with a missing event marker.
    with pytest.raises(sqlite3.IntegrityError, match="obsolete_writer"):
        old.reserve(*args, effect="write")
    ledger = ActionLedger(path)
    assert ledger.run_state("ws", "root")["used"]["write"] == 0
    overview = ledger.overview("ws")
    assert len(overview["grants"]) == 1 and not overview["unresolved"]
    receipt = ledger.reserve(*args, effect="write")
    assert receipt["fresh"]
    with pytest.raises(sqlite3.IntegrityError, match="obsolete_writer"):
        old.finish("ws", receipt["operation_id"], "completed")
    assert ledger.reserve(*args, effect="write")["status"] == "pending"
    ledger.finish("ws", receipt["operation_id"], "completed")
    assert ActionLedger(path).run_state("ws", "root")["used"]["write"] == 1


@pytest.mark.parametrize("epoch", [None, 0, 1, 3])
def test_stale_operation_sql_cannot_reach_totals(tmp_path, epoch):
    path = tmp_path / "ledger.db"
    ledger = ActionLedger(path)
    ledger.create_run("ws", "root", LIMITS)
    ledger.issue("ws", "g", "a", "root", "read", "a"*64, int(time.time())+300, 2)
    with sqlite3.connect(path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="obsolete_writer"):
            db.execute("""INSERT INTO action_operations
                          (operation_id,workspace,agent,run_id,grant_id,request_id,status,created_at,effect,units,writer_epoch)
                          VALUES('o','ws','a','root','g','r','pending',0,'read',1,?)""", (epoch,))
        assert db.execute("SELECT count(*) FROM action_totals").fetchone()[0] == 0
    assert ActionLedger(path).run_state("ws", "root")["used"]["read"] == 0
