"""Compare A22 and current startup integrity on isolated synthetic SQLite fixtures."""
import argparse
import importlib.util
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time

from backend.actions import ActionLedger

BINDING = "a" * 64
CAPS = dict(read=10, private_read=10, write=10, external=10)


def previous_class(root):
    source = Path(root) / "backend" / "actions.py"
    spec = importlib.util.spec_from_file_location("a22_actions", source)
    if spec is None or spec.loader is None:
        raise ValueError("cannot load A22 source")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ActionLedger


def seed(path, ledger_class):
    ledger = ledger_class(path, require_budget=True)
    try:
        ledger.create_run("w", "root", CAPS)
        ledger.create_run("w", "child", CAPS | {"read": 4}, parent_run_id="root")
        ledger.issue("w", "childread", "a", "child", "tool.read", BINDING,
                     int(time.time()) + 3600, 3, 2)
        ledger.issue("w", "rootread", "a", "root", "tool.read", BINDING,
                     int(time.time()) + 3600, 3, 2)
        ledger.issue("w", "intentwrite", "a", "root", "tool.write", BINDING,
                     int(time.time()) + 3600, 1, 1, intent_id="intent1", effect="write")
        for grant, run, tool, effect, request in (
            ("childread", "child", "tool.read", "read", "q1"),
            ("childread", "child", "tool.read", "read", "q2"),
            ("rootread", "root", "tool.read", "read", "q3"),
            ("intentwrite", "root", "tool.write", "write", "q4"),
        ):
            op = ledger.reserve("w", "a", run, grant, request, tool, BINDING, effect=effect)
            ledger.finish("w", op["operation_id"], "completed")
    finally:
        ledger.close()


CORRUPTIONS = {
    "intact": (),
    "orphan_operation": ("UPDATE action_operations SET grant_id='missing' WHERE request_id='q1'",),
    "wrong_grant_usage": ("UPDATE action_grants SET used_calls=0 WHERE grant_id='childread'",),
    "local_only_over_cap": ("UPDATE action_budgets SET read=3 WHERE run_id='child'",),
    "family_over_cap": ("UPDATE action_budgets SET read=5 WHERE run_id='root'",),
    "drifted_totals": ("UPDATE action_totals SET units=units+1 WHERE run_id='child' AND effect='read'",),
    "invalid_intent": ("UPDATE action_grants SET max_calls=2 WHERE grant_id='intentwrite'",),
    "missing_trigger": ("DROP TRIGGER count_action_reservation",),
    "incorrect_trigger": (
        "DROP TRIGGER count_action_reservation",
        """CREATE TRIGGER count_action_reservation AFTER INSERT ON action_operations BEGIN
           UPDATE action_totals SET units=units+999 WHERE workspace=NEW.workspace
           AND run_id=NEW.run_id AND effect=NEW.effect; END""",
    ),
}


def corrupt(path, statements):
    with sqlite3.connect(path) as db:
        for statement in statements:
            db.execute(statement)


def totals_match(path):
    with sqlite3.connect(path) as db:
        actual = set(db.execute("""SELECT workspace,run_id,effect,count(*),sum(units)
                                  FROM action_operations GROUP BY workspace,run_id,effect"""))
        recorded = set(db.execute("SELECT workspace,run_id,effect,calls,units FROM action_totals"))
    return actual == recorded


def exercise(path, ledger_class, fixture):
    try:
        ledger = ledger_class(path, require_budget=True)
    except (sqlite3.Error, ValueError) as exc:
        return {"startup": "rejected", "error": type(exc).__name__,
                "invalid_accepted": False}
    result = {"startup": "accepted", "invalid_accepted": fixture not in
              ("intact", "missing_trigger", "incorrect_trigger")}
    try:
        if fixture in ("intact", "missing_trigger", "incorrect_trigger"):
            op = ledger.reserve("w", "a", "root", "rootread", "after_restart", "tool.read",
                                BINDING, effect="read")
            result["fresh_reservation"] = op["fresh"]
            result["totals_correct_after_reservation"] = totals_match(path)
            if not result["totals_correct_after_reservation"] or not op["fresh"]:
                result["invalid_accepted"] = True
    except (sqlite3.Error, ValueError) as exc:
        result["followup_error"] = type(exc).__name__
        result["invalid_accepted"] = True
    finally:
        ledger.close()
    return result


def run(archive):
    old = previous_class(archive)
    results = {}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        base = tmp / "base.db"
        seed(base, old)
        for fixture, statements in CORRUPTIONS.items():
            template = tmp / (fixture + ".db")
            shutil.copyfile(base, template)
            corrupt(template, statements)
            results[fixture] = {}
            for label, cls in (("A22", old), ("current", ActionLedger)):
                target = tmp / (fixture + "_" + label + ".db")
                shutil.copyfile(template, target)
                results[fixture][label] = exercise(target, cls, fixture)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=Path(".venv/firebreak-eval/a22"))
    args = parser.parse_args()
    print(json.dumps(run(args.archive), indent=2))


if __name__ == "__main__":
    main()
