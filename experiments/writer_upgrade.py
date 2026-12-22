"""Run archived SQLite writers against a temporary upgraded ledger. No handlers."""
import argparse
import importlib.util
import json
from pathlib import Path
import sqlite3
import tempfile
import time

from backend.actions import ActionLedger
from backend.ledger import Denied

LIMITS = dict(read=4, private_read=4, write=1, external=4)
BINDING = "a"*64


def load_ledger(archive):
    spec = importlib.util.spec_from_file_location("prior_actions", Path(archive)/"backend"/"actions.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ActionLedger


def issue(ledger, run, name):
    ledger.issue("ws", name, "agent", run, "tool", BINDING, int(time.time())+600, 4)


def reserve(ledger, run, name, request, effect):
    return ledger.reserve("ws", "agent", run, name, request, "tool", BINDING, effect=effect)


def attempt(fn):
    try:
        fn()
    except sqlite3.IntegrityError as exc:
        assert "obsolete_writer" in str(exc), str(exc)
        return "fenced"
    except sqlite3.OperationalError as exc:
        if "columns but" in str(exc) and "values were supplied" in str(exc):
            return "fenced_schema_mismatch"
        raise
    except Denied as exc:
        return exc.reason
    return "accepted"


def trial(prior, timing, scenario):
    with tempfile.TemporaryDirectory() as root:
        path = Path(root)/"upgrade.db"
        old = prior(path)
        old.create_run("ws", "root", LIMITS)
        old.create_run("ws", "independent", LIMITS)
        issue(old, "independent", "original")
        first = reserve(old, "independent", "original", "r0", "read")
        ledger = ActionLedger(path)
        ledger.create_run("ws", "a", LIMITS, parent_run_id="root")
        ledger.create_run("ws", "b", LIMITS, parent_run_id="root")
        issue(ledger, "a", "source")
        issue(ledger, "b", "sink")
        issue(ledger, "b", "local")
        if scenario == "stop":
            ledger.stop("ws", "root")
        elif scenario == "cap":
            reserve(ledger, "a", "source", "cost", "write")
        elif scenario in ("private", "approval"):
            reserve(ledger, "a" if scenario == "private" else "b", "source" if scenario == "private" else "local",
                    "private", "private_read")
        if timing == "after":
            old = prior(path)
        before = ledger.run_state("ws", "root")
        if scenario == "issue":
            result = attempt(lambda: issue(old, "b", "created_by_legacy"))
        elif scenario == "approval":
            result = attempt(lambda: old.approve("ws", "sink", "agent", "b", "tool", BINDING, 1, 0))
        elif scenario == "independent":
            result = attempt(lambda: reserve(old, "independent", "original", "old", "read"))
        else:
            effect = {"private": "external", "stop": "read", "cap": "write"}[scenario]
            result = attempt(lambda: reserve(old, "b", "sink", "old", effect))
        with sqlite3.connect(path) as db:
            commits = db.execute("SELECT count(*) FROM action_operations WHERE request_id='old'").fetchone()[0]
            reviews = db.execute("SELECT count(*) FROM action_reviews").fetchone()[0]
            issued = db.execute("SELECT count(*) FROM action_grants WHERE grant_id='created_by_legacy'").fetchone()[0]
            usage = db.execute("SELECT sum(used_calls) FROM action_grants").fetchone()[0]
        assert usage == 1 + int(scenario in ("cap", "private", "approval")) + commits
        assert commits + reviews + issued == int(result == "accepted")
        if result != "accepted":
            assert ledger.run_state("ws", "root") == before
        if scenario == "cap" and commits:
            # A18 discovers the legacy admission only after commit, upon restart.
            try:
                ActionLedger(path)
            except sqlite3.DatabaseError as exc:
                assert "inconsistent delegated budget" in str(exc)
                return "accepted_then_restart_failed"
            raise AssertionError("over-cap restart should fail")
        reopened = ActionLedger(path)
        replay = reserve(reopened, "independent", "original", "r0", "read")
        assert replay["operation_id"] == first["operation_id"] and not replay["fresh"]
        assert reserve(reopened, "independent", "original", "control", "read")["fresh"]
        return result


def run(prior):
    return {timing: {s: trial(prior, timing, s) for s in
                     ("stop", "cap", "private", "independent", "issue", "approval")}
            for timing in ("before", "after")}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    print(json.dumps(run(load_ledger(parser.parse_args().archive)), sort_keys=True))
