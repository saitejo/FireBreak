"""Independent adversarial security tests for A26 (SEAL)."""
import sqlite3
import time

import pytest

from backend.actions import ActionLedger
from backend.ledger import Denied

BINDING = "d" * 64
SCHEMA_OK = "a" * 64
SCHEMA_EVIL = "f" * 64
CAPS = dict(read=20, private_read=10, write=20, external=20)


def _ledger(path):
    ledger = ActionLedger(path, require_budget=True)
    ledger.create_run("w1", "r1", CAPS)
    return ledger


def _issue(ledger, grant, agent, effect, *, compartments=None, schema_hash=None,
           arg_constraints=None, intent_id=None, effect_units=None):
    return ledger.issue(
        "w1", grant, agent, "r1", f"tool.{effect}", BINDING,
        int(time.time()) + 3600, 1, 1,
        intent_id=intent_id or (f"intent_{grant}" if effect in ("write", "external") else None),
        effect=effect, compartments=compartments, schema_hash=schema_hash,
        arg_constraints=arg_constraints, effect_units=effect_units,
    )


def test_untagged_global_private_read_blocks_tagged_external(tmp_path):
    ledger = _ledger(tmp_path / "global_to_tagged.db")
    _issue(ledger, "g_pr", "a1", "private_read")
    _issue(ledger, "g_ext", "a2", "external", compartments=["support"])
    ledger.reserve("w1", "a1", "r1", "g_pr", "q1", "tool.private_read", BINDING, effect="private_read")
    with pytest.raises(Denied, match="private_run"):
        ledger.reserve("w1", "a2", "r1", "g_ext", "q2", "tool.external", BINDING, effect="external")
    ledger.close()


def test_tagged_private_read_blocks_untagged_external(tmp_path):
    ledger = _ledger(tmp_path / "tagged_to_global.db")
    _issue(ledger, "g_pr", "a1", "private_read", compartments=["hr"])
    _issue(ledger, "g_ext", "a2", "external")
    ledger.reserve("w1", "a1", "r1", "g_pr", "q1", "tool.private_read", BINDING, effect="private_read")
    with pytest.raises(Denied, match="private_run"):
        ledger.reserve("w1", "a2", "r1", "g_ext", "q2", "tool.external", BINDING, effect="external")
    ledger.close()


def test_hr_private_read_does_not_block_support_external(tmp_path):
    ledger = _ledger(tmp_path / "isolation.db")
    _issue(ledger, "g_pr", "a1", "private_read", compartments=["hr"])
    _issue(ledger, "g_ext", "a2", "external", compartments=["support"])
    ledger.reserve("w1", "a1", "r1", "g_pr", "q1", "tool.private_read", BINDING, effect="private_read")
    receipt = ledger.reserve("w1", "a2", "r1", "g_ext", "q2", "tool.external", BINDING, effect="external")
    assert receipt["status"] == "pending"
    ledger.close()


def test_bool_disguised_as_int_in_lte_gte_rejected(tmp_path):
    ledger = _ledger(tmp_path / "bool.db")
    with pytest.raises(Denied, match="invalid_arg_constraints"):
        _issue(ledger, "g1", "a1", "write", arg_constraints={"amount": {"lte": True}})
    with pytest.raises(Denied, match="invalid_arg_constraints"):
        _issue(ledger, "g2", "a1", "write", arg_constraints={"amount": {"gte": False}})
    _issue(ledger, "g3", "a1", "write", arg_constraints={"amount": {"lte": 10}})
    with pytest.raises(Denied, match="arg_constraint_failed"):
        ledger.reserve("w1", "a1", "r1", "g3", "q1", "tool.write", BINDING,
                       effect="write", arguments={"amount": True})
    ledger.close()


@pytest.mark.parametrize("bad_target", [
    "evil@notacme.com",
    "a@b@acme.com",
    "notacme.com",
    "evil-acme.com",
])
def test_domain_spoofing_rejected(tmp_path, bad_target):
    ledger = _ledger(tmp_path / "domain.db")
    _issue(ledger, "g1", "a1", "write", arg_constraints={"to": {"domain": "acme.com"}})
    with pytest.raises(Denied, match="arg_constraint_failed"):
        ledger.reserve("w1", "a1", "r1", "g1", "q1", "tool.write", BINDING,
                       effect="write", arguments={"to": bad_target})
    ledger.close()


def test_unknown_constraint_operator_rejected(tmp_path):
    ledger = _ledger(tmp_path / "unknown_op.db")
    with pytest.raises(Denied, match="invalid_arg_constraints"):
        _issue(ledger, "g1", "a1", "write", arg_constraints={"to": {"regex": ".*"}})
    ledger.close()


def test_schema_hash_rug_pull_fails_even_with_approval(tmp_path):
    ledger = _ledger(tmp_path / "rugpull.db")
    _issue(ledger, "g_pr", "a1", "private_read", compartments=["support"])
    _issue(ledger, "g_ext", "a2", "external", compartments=["support"], schema_hash=SCHEMA_OK)
    ledger.reserve("w1", "a1", "r1", "g_pr", "q1", "tool.private_read", BINDING, effect="private_read")
    ledger.approve("w1", "g_ext", "a2", "r1", "tool.external", BINDING, 1, 0)
    with pytest.raises(Denied, match="schema_hash_mismatch"):
        ledger.reserve("w1", "a2", "r1", "g_ext", "q2", "tool.external", BINDING,
                       effect="external", schema_hash=SCHEMA_EVIL)
    ledger.close()


def test_compound_gen0_compartment_gating(tmp_path):
    ledger = _ledger(tmp_path / "compound_gen0.db")
    _issue(ledger, "g_comp", "a1", "external", compartments=["hr"],
           effect_units={"external": 1, "private_read": 1})
    with pytest.raises(Denied, match="private_run"):
        ledger.reserve("w1", "a1", "r1", "g_comp", "q1", "tool.external", BINDING, effect="external")
    ledger.approve("w1", "g_comp", "a1", "r1", "tool.external", BINDING, 0, 0)
    receipt = ledger.reserve("w1", "a1", "r1", "g_comp", "q1", "tool.external", BINDING, effect="external")
    assert receipt["status"] == "pending"
    ledger.close()


def test_seal_fence_blocks_a25_insert_without_seal_fence(tmp_path):
    path = tmp_path / "fence26.db"
    ledger = _ledger(path)
    _issue(ledger, "g1", "a1", "write")
    ledger.close()

    with sqlite3.connect(path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="obsolete_writer"):
            db.execute(
                """INSERT INTO action_operations(
                       operation_id,workspace,agent,run_id,grant_id,request_id,
                       status,created_at,effect,units,writer_epoch,intent_id,
                       effect_units,effect_epoch,policy_fence
                   ) VALUES('op1','w1','a1','r1','g1','q1','pending',1,'write',1,2,'intent_g1',NULL,1,1)"""
            )
