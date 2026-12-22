"""Independent adversarial security tests for A25 policy epochs and signed provenance."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3
from threading import Barrier
import time

import pytest

from backend.actions import ActionLedger
from backend.ledger import Denied

BINDING = "c" * 64
CAPS = dict(read=20, private_read=10, write=20, external=20)


def _ledger(path):
    ledger = ActionLedger(path, require_budget=True)
    ledger.create_run("w1", "r1", CAPS)
    return ledger


def _rule(ledger, ws, rule_id, *, incident="inc_1", source="doc_1", approver="op_1",
          session="s1", payload=None, supersedes=None, derived=None):
    return ledger.create_policy_rule(
        ws, rule_id, incident_id=incident, source_doc=source, approver=approver,
        session_id=session, payload=payload or {"allow": True},
        supersedes_rule_id=supersedes, derived_from_rule_id=derived,
    )


def _issue(ledger, ws, grant, agent, run, effect="write", rule_ids=None):
    return ledger.issue(
        ws, grant, agent, run, f"tool.{effect}", BINDING,
        int(time.time()) + 3600, 1, 1,
        intent_id=f"intent_{grant}", effect=effect, rule_ids=rule_ids,
    )


def test_lineage_self_cycle_and_cross_workspace_rejected(tmp_path):
    ledger = _ledger(tmp_path / "lineage.db")
    _rule(ledger, "w1", "rule_a")

    with pytest.raises(Denied):
        _rule(ledger, "w1", "rule_b", supersedes="rule_b")
    with pytest.raises(Denied):
        _rule(ledger, "w1", "rule_c", derived="rule_c")
    with pytest.raises(Denied):
        _rule(ledger, "w2", "rule_w2", supersedes="rule_a")
    with pytest.raises(Denied):
        _rule(ledger, "w2", "rule_w2_d", derived="rule_a")
    ledger.create_run("w2", "r2", CAPS)
    with pytest.raises(Denied):
        _issue(ledger, "w2", "g_cross", "a1", "r2", rule_ids=["rule_a"])
    ledger.close()


def test_multihop_derived_lineage_quarantine_and_supersession(tmp_path):
    ledger = _ledger(tmp_path / "multihop.db")
    _rule(ledger, "w1", "rule_a")
    _rule(ledger, "w1", "rule_b", derived="rule_a")
    _rule(ledger, "w1", "rule_c", derived="rule_b")
    _issue(ledger, "w1", "g1", "a1", "r1", rule_ids=["rule_c"])

    # Quarantine ancestor A -> grant bound to C must be denied.
    ledger.quarantine_policy_rule("w1", "rule_a")
    with pytest.raises(Denied) as exc:
        ledger.reserve("w1", "a1", "r1", "g1", "q1", "tool.write", BINDING, effect="write")
    assert exc.value.reason in ("policy_epoch_stale", "rule_quarantined")

    # Separate test for supersession of ancestor without quarantine.
    ledger2 = _ledger(tmp_path / "multihop_sup.db")
    _rule(ledger2, "w1", "s_a")
    _rule(ledger2, "w1", "s_b", derived="s_a")
    _rule(ledger2, "w1", "s_c", derived="s_b")
    _issue(ledger2, "w1", "gs1", "a1", "r1", rule_ids=["s_c"])
    _rule(ledger2, "w1", "s_a2", supersedes="s_a")
    with pytest.raises(Denied) as exc2:
        ledger2.reserve("w1", "a1", "r1", "gs1", "qs1", "tool.write", BINDING, effect="write")
    assert exc2.value.reason in ("policy_epoch_stale", "rule_superseded")
    ledger.close()
    ledger2.close()


def test_no_silent_merges_on_duplicate_incident_id(tmp_path):
    ledger = _ledger(tmp_path / "claims.db")
    r1 = _rule(ledger, "w1", "r_one", incident="inc_shared", source="doc_a", approver="op_a")
    r2 = _rule(ledger, "w1", "r_two", incident="inc_shared", source="doc_b", approver="op_b")
    assert r1["claim_id"] != r2["claim_id"]
    state = ledger.list_policy_rules("w1")
    inc_claims = [c for c in state["claims"] if c["incident_id"] == "inc_shared"]
    assert len(inc_claims) == 2
    assert {c["approver"] for c in inc_claims} == {"op_a", "op_b"}
    assert {c["source_doc"] for c in inc_claims} == {"doc_a", "doc_b"}
    ledger.close()


def test_tampered_rule_signature_fails_closed_on_startup(tmp_path):
    path = tmp_path / "tamper.db"
    ledger = _ledger(path)
    _rule(ledger, "w1", "rule_ok", payload={"allow": True})
    ledger.close()

    with sqlite3.connect(path) as db:
        db.execute("UPDATE policy_rules SET payload_json='{\"allow\":false}' WHERE rule_id='rule_ok'")
        db.commit()

    with pytest.raises(sqlite3.DatabaseError):
        ActionLedger(path, require_budget=True)


def test_stale_approval_rejected_after_epoch_bump(tmp_path):
    ledger = _ledger(tmp_path / "stale_review.db")
    _rule(ledger, "w1", "rule_ext")
    ledger.issue(
        "w1", "g_ext", "a1", "r1", "tool.external", BINDING,
        int(time.time()) + 3600, 1, 1,
        intent_id="intent_ext", effect="external", rule_ids=["rule_ext"],
    )
    # Trigger private read so review is required.
    ledger.issue("w1", "g_pr", "a1", "r1", "tool.private_read", BINDING, int(time.time()) + 3600, 1, 1, effect="private_read")
    ledger.reserve("w1", "a1", "r1", "g_pr", "q_pr", "tool.private_read", BINDING, effect="private_read")
    ledger.approve("w1", "g_ext", "a1", "r1", "tool.external", BINDING, 1, 0)
    ledger.bump_policy_epoch("w1")
    with pytest.raises(Denied, match="policy_epoch_stale"):
        ledger.reserve("w1", "a1", "r1", "g_ext", "q_ext", "tool.external", BINDING, effect="external")
    ledger.close()


def test_policy_fence_blocks_a24_insert_without_policy_fence(tmp_path):
    path = tmp_path / "fence25.db"
    ledger = _ledger(path)
    _issue(ledger, "w1", "g1", "a1", "r1")
    ledger.close()

    with sqlite3.connect(path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="obsolete_writer"):
            db.execute(
                """INSERT INTO action_operations(
                       operation_id,workspace,agent,run_id,grant_id,request_id,
                       status,created_at,effect,units,writer_epoch,intent_id,effect_units,effect_epoch
                   ) VALUES('op1','w1','a1','r1','g1','q1','pending',1,'write',1,2,'intent_g1',NULL,1)"""
            )


def test_race_against_mid_run_epoch_bump(tmp_path):
    path = tmp_path / "race25.db"
    ledger = _ledger(path)
    _rule(ledger, "w1", "rule_r")
    grants = []
    for i in range(16):
        g = f"g{i}"
        _issue(ledger, "w1", g, f"a{i}", "r1", rule_ids=["rule_r"])
        grants.append((g, f"a{i}"))

    # Open independent ledgers for each worker + 1 bumper.
    workers = [ActionLedger(path, require_budget=True) for _ in grants]
    bumper = ActionLedger(path, require_budget=True)
    barrier = Barrier(len(workers) + 1)

    def attempt(w, g, a):
        barrier.wait(timeout=20)
        try:
            w.reserve("w1", a, "r1", g, "q", "tool.write", BINDING, effect="write")
            return "admitted"
        except Denied as exc:
            return exc.reason

    def bump():
        barrier.wait(timeout=20)
        bumper.bump_policy_epoch("w1")
        return "bumped"

    with ThreadPoolExecutor(max_workers=len(workers) + 1) as pool:
        futs = [pool.submit(attempt, w, g, a) for w, (g, a) in zip(workers, grants)]
        bfut = pool.submit(bump)
        results = [f.result() for f in futs]
        assert bfut.result() == "bumped"

    # After race settles, any new attempt on remaining grants MUST be denied as policy_epoch_stale.
    for w, (_g, _a), res in zip(workers, grants, results):
        if res != "admitted":
            assert res == "policy_epoch_stale"
        w.close()
    bumper.close()
    ledger.close()
