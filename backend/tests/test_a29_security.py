"""Independent adversarial security tests for A29 (Audit Chain, Proofreading, Spectral R0)."""
import sqlite3
import time

import numpy as np
import pytest

from backend.actions import ActionLedger
from backend.ledger import Denied

BINDING = "1" * 64
CAPS = dict(read=100, private_read=100, write=100, external=100)


def _ledger(path):
    ledger = ActionLedger(path, require_budget=True)
    ledger.create_run("w1", "root", CAPS)
    return ledger


def _issue(ledger, grant, agent="a1", effect="write", *, compartments=None,
           rule_ids=None, proofread_stages=0):
    return ledger.issue(
        "w1", grant, agent, "root", f"tool.{effect}", BINDING,
        int(time.time()) + 3600, 1, 1,
        intent_id=f"intent_{grant}" if effect in ("write", "external") else None,
        effect=effect, compartments=compartments, rule_ids=rule_ids,
        proofread_stages=proofread_stages,
    )


def test_audit_chain_detects_field_modify(tmp_path):
    path = tmp_path / "chain_mod.db"
    ledger = _ledger(path)
    _issue(ledger, "g1")
    ok = ledger.verify_audit_chain("w1")
    assert ok["ok"] is True and ok["entries"] >= 2 and ok["broken_seq"] is None
    ledger.close()

    with sqlite3.connect(path) as db:
        seq = db.execute("SELECT seq FROM action_events WHERE workspace='w1' ORDER BY seq LIMIT 1 OFFSET 1").fetchone()[0]
        db.execute("UPDATE action_events SET event='forged_event' WHERE seq=?", (seq,))
        db.commit()

    with pytest.raises(sqlite3.DatabaseError, match="audit_chain_tampered"):
        ActionLedger(path, require_budget=True)


def test_audit_chain_detects_row_delete(tmp_path):
    path = tmp_path / "chain_del.db"
    ledger = _ledger(path)
    _issue(ledger, "g1")
    _issue(ledger, "g2")
    ledger.close()

    with sqlite3.connect(path) as db:
        seq = db.execute("SELECT seq FROM action_events WHERE workspace='w1' ORDER BY seq LIMIT 1 OFFSET 1").fetchone()[0]
        db.execute("DELETE FROM action_events WHERE seq=?", (seq,))
        db.commit()

    with pytest.raises(sqlite3.DatabaseError, match="audit_chain_tampered"):
        ActionLedger(path, require_budget=True)


def test_audit_chain_detects_row_swap(tmp_path):
    path = tmp_path / "chain_swap.db"
    ledger = _ledger(path)
    _issue(ledger, "g1")
    _issue(ledger, "g2")
    ledger.close()

    with sqlite3.connect(path) as db:
        rows = db.execute("SELECT seq, entry_hash FROM action_events WHERE workspace='w1' ORDER BY seq LIMIT 2").fetchall()
        (s1, h1), (s2, h2) = rows
        db.execute("UPDATE action_events SET entry_hash=? WHERE seq=?", (h2, s1))
        db.execute("UPDATE action_events SET entry_hash=? WHERE seq=?", (h1, s2))
        db.commit()

    with pytest.raises(sqlite3.DatabaseError, match="audit_chain_tampered"):
        ActionLedger(path, require_budget=True)


def test_proofreading_incomplete_and_reset_invariants(tmp_path):
    ledger = _ledger(tmp_path / "proof.db")
    ledger.create_policy_rule(
        "w1", "r1", incident_id="inc1", source_doc="doc1",
        approver="op1", session_id="s1", payload={"ok": True},
    )
    _issue(ledger, "g1", effect="external", compartments=["hr"], rule_ids=["r1"], proofread_stages=2)

    with pytest.raises(Denied, match="proofread_incomplete"):
        ledger.reserve("w1", "a1", "root", "g1", "q1", "tool.external", BINDING, effect="external")

    s1 = ledger.proofread_step("w1", "g1", reviewer="alice")
    assert s1["proofread_progress"] == 1 and s1["ready"] is False
    # Epoch bump resets progress to 0.
    ledger.bump_policy_epoch("w1")
    with sqlite3.connect(ledger.path) as db:
        prog = db.execute("SELECT proofread_progress FROM action_grants WHERE grant_id='g1'").fetchone()[0]
    assert prog == 0

    # Risk anomaly (score > mu0) resets progress to 0.
    ledger.proofread_step("w1", "g1", reviewer="alice")
    ledger.record_risk_signal("w1", "root", score=0.9, mu0=0.2, bet=0.5)
    with sqlite3.connect(ledger.path) as db:
        prog = db.execute("SELECT proofread_progress FROM action_grants WHERE grant_id='g1'").fetchone()[0]
    assert prog == 0

    # Complete all stages on a fresh grant and verify admission succeeds.
    _issue(ledger, "g2", effect="write", proofread_stages=2)
    ledger.proofread_step("w1", "g2", reviewer="alice")
    s2 = ledger.proofread_step("w1", "g2", reviewer="bob")
    assert s2["ready"] is True
    receipt = ledger.reserve("w1", "a1", "root", "g2", "q2", "tool.write", BINDING, effect="write")
    assert receipt["status"] == "pending"
    ledger.close()


def test_spectral_radius_matches_numpy_and_flips_subcritical(tmp_path):
    ledger = _ledger(tmp_path / "spectral.db")
    sym = [[0.8, 0.4, 0.1], [0.4, 0.9, 0.3], [0.1, 0.3, 0.5]]
    asym = [[0.5, 1.2, 0.2], [0.3, 0.4, 0.9], [0.6, 0.1, 0.7]]
    for mat in (sym, asym):
        expected = float(np.max(np.abs(np.linalg.eigvals(np.array(mat)))))
        res = ledger.check_spectral_risk("w1", "root", matrix=mat)
        assert abs(res["base_r0"] - expected) < 1e-6

    # Reject invalid matrices.
    for bad in (
        [[-0.1, 0.2], [0.2, 0.1]],
        [[float("nan"), 0.0], [0.0, 1.0]],
        [[1.0, 2.0]],
        [[0.0] * 17 for _ in range(17)],
    ):
        with pytest.raises(Denied):
            ledger.check_spectral_risk("w1", "root", matrix=bad)

    # Supercritical matrix flips to subcritical under CARL attenuation.
    ledger.set_risk_policy("w1", "root", tau0=2.0, gamma=1.0)
    before = ledger.check_spectral_risk("w1", "root", matrix=sym)
    assert before["subcritical"] is False
    for _ in range(5):
        ledger.record_risk_signal("w1", "root", score=1.0, mu0=0.2, bet=1.0)
    after = ledger.check_spectral_risk("w1", "root", matrix=sym)
    assert after["subcritical"] is True
    assert after["eff_r0"] < 1.0
    ledger.close()


def test_a29_fence_blocks_a28_insert_without_a29_fence(tmp_path):
    path = tmp_path / "fence29.db"
    ledger = _ledger(path)
    _issue(ledger, "g1")
    ledger.close()

    with sqlite3.connect(path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="obsolete_writer"):
            db.execute(
                """INSERT INTO action_operations(
                       operation_id,workspace,agent,run_id,grant_id,request_id,
                       status,created_at,effect,units,writer_epoch,intent_id,
                       effect_units,effect_epoch,policy_fence,seal_fence,carl_fence,a28_fence
                   ) VALUES('op1','w1','a1','root','g1','q1','pending',1,'write',1,2,'intent_g1',NULL,1,1,1,1,1)"""
            )
