"""Independent security and contract verification tests for A24 compound effects."""
import sqlite3
import time

import pytest

from backend.actions import ActionLedger
from backend.ledger import Denied

BINDING = "b" * 64
CAPS = dict(read=20, private_read=10, write=20, external=20)
CHILD = dict(read=10, private_read=5, write=10, external=10)


def _setup(path):
    ledger = ActionLedger(path, require_budget=True)
    ledger.create_run("w", "root", CAPS)
    ledger.create_run("w", "child1", CHILD, parent_run_id="root")
    ledger.create_run("w", "child2", CHILD, parent_run_id="root")
    return ledger


def _issue(ledger, run, grant, agent, effect, vector):
    return ledger.issue(
        "w", grant, agent, run, f"tool.{effect}", BINDING,
        int(time.time()) + 3600, 1, vector[effect],
        intent_id=f"intent_{grant}", effect=effect, effect_units=vector,
    )


def test_startup_detects_secondary_total_drift(tmp_path):
    path = tmp_path / "drift.db"
    ledger = _setup(path)
    _issue(ledger, "child1", "g1", "a1", "write", {"write": 1, "private_read": 3})
    ledger.reserve("w", "a1", "child1", "g1", "q1", "tool.write", BINDING, effect="write")
    ledger.close()

    with sqlite3.connect(path) as db:
        db.execute(
            "UPDATE action_totals SET units=units-1 WHERE workspace='w' AND run_id='child1' AND effect='private_read'"
        )
        db.commit()

    with pytest.raises(sqlite3.DatabaseError):
        ActionLedger(path, require_budget=True)


def test_startup_detects_malformed_effect_units_json(tmp_path):
    path = tmp_path / "malformed.db"
    ledger = _setup(path)
    _issue(ledger, "child1", "g1", "a1", "write", {"write": 1, "private_read": 3})
    ledger.close()

    with sqlite3.connect(path) as db:
        db.execute("UPDATE action_grants SET effect_units='{bad' WHERE grant_id='g1'")
        db.commit()

    with pytest.raises(sqlite3.DatabaseError):
        ActionLedger(path, require_budget=True)


def test_startup_detects_operation_grant_vector_mismatch(tmp_path):
    path = tmp_path / "mismatch.db"
    ledger = _setup(path)
    _issue(ledger, "child1", "g1", "a1", "write", {"write": 1, "private_read": 3})
    ledger.reserve("w", "a1", "child1", "g1", "q1", "tool.write", BINDING, effect="write")
    ledger.close()

    with sqlite3.connect(path) as db:
        db.execute(
            "UPDATE action_operations SET effect_units='{\"private_read\":2,\"write\":1}' WHERE grant_id='g1'"
        )
        db.commit()

    with pytest.raises(sqlite3.DatabaseError):
        ActionLedger(path, require_budget=True)


def test_secondary_trigger_repair_on_reopen(tmp_path):
    path = tmp_path / "trigger_repair.db"
    ledger = _setup(path)
    _issue(ledger, "child1", "g1", "a1", "write", {"write": 1, "private_read": 2})
    ledger.reserve("w", "a1", "child1", "g1", "q1", "tool.write", BINDING, effect="write")
    ledger.close()

    with sqlite3.connect(path) as db:
        db.execute("DROP TRIGGER count_secondary_effects")
        db.commit()

    reopened = ActionLedger(path, require_budget=True)
    _issue(reopened, "child1", "g2", "a1", "write", {"write": 1, "private_read": 2})
    reopened.reserve("w", "a1", "child1", "g2", "q2", "tool.write", BINDING, effect="write")
    assert reopened.run_state("w", "child1")["used"]["private_read"] == 4
    reopened.close()

    # Re-open cleanly to verify totals still match raw operations.
    check = ActionLedger(path, require_budget=True)
    assert check.run_state("w", "root")["used"]["private_read"] == 4
    check.close()


def test_writer_epoch_fences_a23_insert_without_effect_epoch(tmp_path):
    path = tmp_path / "fence.db"
    ledger = _setup(path)
    _issue(ledger, "child1", "g1", "a1", "write", {"write": 1, "private_read": 2})
    ledger.close()

    with sqlite3.connect(path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="obsolete_writer"):
            db.execute(
                """INSERT INTO action_operations(
                       operation_id,workspace,agent,run_id,grant_id,request_id,
                       status,created_at,effect,units,writer_epoch,intent_id
                   ) VALUES('op1','w','a1','child1','g1','q1','pending',1,'write',1,2,'intent_g1')"""
            )


def test_gen0_review_required_and_single_use_for_compound_external(tmp_path):
    path = tmp_path / "gen0.db"
    ledger = _setup(path)
    _issue(ledger, "child1", "g1", "a1", "external", {"external": 1, "private_read": 1})
    _issue(ledger, "child2", "g2", "a2", "external", {"external": 1, "private_read": 1})

    with pytest.raises(Denied, match="private_run"):
        ledger.reserve("w", "a1", "child1", "g1", "q1", "tool.external", BINDING, effect="external")

    # Approve both at generation 0.
    ledger.approve("w", "g1", "a1", "child1", "tool.external", BINDING, 0, 0)
    ledger.approve("w", "g2", "a2", "child2", "tool.external", BINDING, 0, 0)

    # First succeeds and bumps generation to 1.
    ledger.reserve("w", "a1", "child1", "g1", "q1", "tool.external", BINDING, effect="external")
    # Sibling's gen-0 approval is now stale.
    with pytest.raises(Denied, match="private_run"):
        ledger.reserve("w", "a2", "child2", "g2", "q2", "tool.external", BINDING, effect="external")

    # Re-approving sibling at gen 1 works.
    ledger.approve("w", "g2", "a2", "child2", "tool.external", BINDING, 1, 0)
    ledger.reserve("w", "a2", "child2", "g2", "q2", "tool.external", BINDING, effect="external")
    assert ledger.run_state("w", "root")["used"]["private_read"] == 2
    assert ledger.run_state("w", "root")["used"]["external"] == 2
    ledger.close()
