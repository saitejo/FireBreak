"""Open real A17-format synthetic ledgers on the candidate without switching branches."""
import argparse
import importlib.util
from pathlib import Path
import tempfile
import time

from backend.actions import ActionLedger
from backend.ledger import Denied


def exercise(archive):
    source = Path(archive) / "backend" / "actions.py"
    spec = importlib.util.spec_from_file_location("a17_actions", source)
    previous = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(previous)
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary) / "migration.db"
        old = previous.ActionLedger(path)
        caps = dict(read=1, private_read=2, write=1, external=3)
        for run in ("one", "two"):
            old.create_run("ws", run, caps)
            old.issue("ws", run, "agent", run, "send", "a"*64, int(time.time())+600, 3)
        old.issue("ws", "g", "agent", "one", "private", "b"*64, int(time.time())+600, 1, 2)
        op = old.reserve("ws", "agent", "one", "g", "prior", "private", "b"*64, effect="private_read")
        old.finish("ws", op["operation_id"], "unknown")
        old.approve("ws", "one", "agent", "one", "send", "a"*64, 1, 0)
        before = old.run_state("ws", "one")
        with old._connection() as db:
            assert "parent_run_id" not in {r["name"] for r in db.execute("PRAGMA table_info(action_budgets)")}
        new = ActionLedger(path)
        assert new.run_state("ws", "one") == before
        assert new.reserve("ws", "agent", "one", "g", "prior", "private", "b"*64, effect="private_read")["status"] == "unknown"
        for run in ("one", "two"):
            assert new.reserve("ws", "agent", run, run, run, "send", "a"*64)["fresh"]
        try:
            new.create_run("ws", "two", caps, parent_run_id="one")
        except Denied as exc:
            assert exc.reason == "budget_conflict"
        else:
            raise AssertionError("A prior independent run was reparented")
        new.create_run("ws", "child", caps, parent_run_id="one")
        assert ActionLedger(path).run_state("ws", "child")["parent_run_id"] == "one"
        print("A17 migration passed for two independent roots, weighted read, unknown replay, approval and new child.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    exercise(parser.parse_args().archive)
