"""Independent adversarial security tests for A28 (BL-CBF, Kelly-GRAPA, Shannon bit-budget)."""
import sqlite3
import time

import pytest

from backend.actions import ActionLedger
from backend.ledger import Denied

BINDING = "f" * 64
CAPS = dict(read=100, private_read=100, write=100, external=100)


def _ledger(path):
    ledger = ActionLedger(path, require_budget=True)
    ledger.create_run("w1", "root", CAPS)
    return ledger


def _issue(ledger, grant, agent, effect="write", units=1, *, bits_per_call=None):
    return ledger.issue(
        "w1", grant, agent, "root", f"tool.{effect}", BINDING,
        int(time.time()) + 3600, 1, units,
        intent_id=f"intent_{grant}", effect=effect, bits_per_call=bits_per_call,
    )


def test_pohlhausen_cbf_blocks_smash_and_grab_spike(tmp_path):
    ledger = _ledger(tmp_path / "cbf.db")
    ledger.set_risk_policy("w1", "root", tau0=5.0, gamma=1.0, mode="pohlhausen_bl_cbf", re_low=4.0, re_high=12.0)
    # Drive wealth up so Re is firmly inside the boundary layer.
    for _ in range(8):
        ledger.record_risk_signal("w1", "root", score=1.0, mu0=0.2, bet=1.0)
    _issue(ledger, "g_spike", "a1", "write", units=20)
    with pytest.raises(Denied, match="cbf_step_barrier|risk_attenuated_cap"):
        ledger.reserve("w1", "a1", "root", "g_spike", "q1", "tool.write", BINDING, effect="write")
    ledger.close()


def test_invalid_risk_policy_mode_and_hysteresis_bounds_rejected(tmp_path):
    ledger = _ledger(tmp_path / "policy28.db")
    with pytest.raises(Denied):
        ledger.set_risk_policy("w1", "root", tau0=5.0, gamma=1.0, mode="unknown_mode")
    with pytest.raises(Denied):
        ledger.set_risk_policy("w1", "root", tau0=5.0, gamma=1.0, mode="pohlhausen_bl_cbf", re_low=10.0, re_high=5.0)
    with pytest.raises(Denied):
        ledger.set_risk_policy("w1", "root", tau0=5.0, gamma=1.0, mode="pohlhausen_bl_cbf", re_low=0.0, re_high=5.0)
    ledger.close()


def test_kelly_grapa_auto_bet_predictable_and_rejects_bad_scores(tmp_path):
    ledger = _ledger(tmp_path / "kelly.db")
    with pytest.raises(Denied):
        ledger.record_risk_signal("w1", "root", score=float("nan"), mu0=0.2, auto_bet=True)
    with pytest.raises(Denied):
        ledger.record_risk_signal("w1", "root", score=-0.1, mu0=0.2, auto_bet=True)

    # Step 0 has zero prior history -> predictable lam = 0.0 -> wealth unchanged on step 1.
    s1 = ledger.record_risk_signal("w1", "root", score=1.0, mu0=0.2, auto_bet=True)
    assert s1["step_count"] == 1
    assert s1["wealth"] == pytest.approx(1.0)
    # Subsequent high scores grow wealth monotonically.
    s2 = ledger.record_risk_signal("w1", "root", score=1.0, mu0=0.2, auto_bet=True)
    assert s2["step_count"] == 2
    assert s2["wealth"] > 1.0
    ledger.close()


def test_bit_budget_rejects_invalid_and_enforces_limit(tmp_path):
    ledger = _ledger(tmp_path / "bits.db")
    for bad in (-1.0, float("nan"), float("inf")):
        with pytest.raises(Denied):
            ledger.set_bit_budget("w1", "root", max_bits=bad)

    ledger.set_bit_budget("w1", "root", max_bits=8.0)
    _issue(ledger, "g1", "a1", "write", units=1, bits_per_call=4.0)
    _issue(ledger, "g2", "a1", "write", units=1, bits_per_call=4.0)
    _issue(ledger, "g3", "a1", "write", units=1, bits_per_call=1.0)
    ledger.reserve("w1", "a1", "root", "g1", "q1", "tool.write", BINDING, effect="write")
    ledger.reserve("w1", "a1", "root", "g2", "q2", "tool.write", BINDING, effect="write")
    with pytest.raises(Denied, match="bit_budget_exceeded"):
        ledger.reserve("w1", "a1", "root", "g3", "q3", "tool.write", BINDING, effect="write")
    state = ledger.get_risk_state("w1", "root")
    assert state["bits_used"] == pytest.approx(8.0)
    ledger.close()


def test_a28_fence_blocks_a27_insert_without_a28_fence(tmp_path):
    path = tmp_path / "fence28.db"
    ledger = _ledger(path)
    _issue(ledger, "g1", "a1", "write")
    ledger.close()

    with sqlite3.connect(path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="obsolete_writer"):
            db.execute(
                """INSERT INTO action_operations(
                       operation_id,workspace,agent,run_id,grant_id,request_id,
                       status,created_at,effect,units,writer_epoch,intent_id,
                       effect_units,effect_epoch,policy_fence,seal_fence,carl_fence
                   ) VALUES('op1','w1','a1','root','g1','q1','pending',1,'write',1,2,'intent_g1',NULL,1,1,1,1)"""
            )
