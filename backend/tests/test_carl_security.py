"""Independent adversarial security tests for A27 (CARL)."""
import math
import sqlite3
import time

import pytest

from backend.actions import ActionLedger
from backend.ledger import Denied

BINDING = "e" * 64
CAPS = dict(read=20, private_read=20, write=20, external=20)
CHILD = dict(read=20, private_read=20, write=20, external=20)


def _ledger(path):
    ledger = ActionLedger(path, require_budget=True)
    ledger.create_run("w1", "root", CAPS)
    ledger.create_run("w1", "child", CHILD, parent_run_id="root")
    return ledger


def _issue(ledger, run, grant, agent, effect="write", units=1):
    return ledger.issue(
        "w1", grant, agent, run, f"tool.{effect}", BINDING,
        int(time.time()) + 3600, 1, units,
        intent_id=f"intent_{grant}" if effect in ("write", "external") else None,
        effect=effect,
    )


@pytest.mark.parametrize("bad_score", [float("nan"), float("inf"), float("-inf"), -0.1, 1.1])
def test_invalid_risk_scores_rejected(tmp_path, bad_score):
    ledger = _ledger(tmp_path / "bad_score.db")
    with pytest.raises(Denied):
        ledger.record_risk_signal("w1", "root", score=bad_score, mu0=0.5, bet=0.5)
    ledger.close()


@pytest.mark.parametrize("bad_fatigue", [-0.01, 1.0, 1.5, float("nan"), float("inf")])
def test_invalid_fatigue_rejected(tmp_path, bad_fatigue):
    ledger = _ledger(tmp_path / "bad_fatigue.db")
    with pytest.raises(Denied):
        ledger.set_fatigue("w1", "root", fatigue=bad_fatigue)
    ledger.close()


@pytest.mark.parametrize("tau0,gamma", [
    (0.5, 1.0),
    (0.0, 1.0),
    (float("nan"), 1.0),
    (5.0, 0.0),
    (5.0, -1.0),
    (5.0, 11.0),
    (5.0, float("inf")),
])
def test_invalid_risk_policy_rejected(tmp_path, tau0, gamma):
    ledger = _ledger(tmp_path / "bad_policy.db")
    with pytest.raises(Denied):
        ledger.set_risk_policy("w1", "root", tau0=tau0, gamma=gamma)
    ledger.close()


def test_invalid_bet_and_attenuation_clamped_le_one(tmp_path):
    ledger = _ledger(tmp_path / "bet.db")
    ledger.set_risk_policy("w1", "root", tau0=10.0, gamma=1.0)
    with pytest.raises(Denied):
        ledger.record_risk_signal("w1", "root", score=0.0, mu0=0.5, bet=-0.5)
    with pytest.raises(Denied):
        # 1 + 2.5 * (0.0 - 0.5) = -0.25 <= 0
        ledger.record_risk_signal("w1", "root", score=0.0, mu0=0.5, bet=2.5)
    # Even with wealth < tau0, attenuation MUST be <= 1.0.
    state = ledger.get_risk_state("w1", "root")
    assert 0.0 <= state["attenuation"] <= 1.0
    assert math.isclose(state["attenuation"], 1.0)
    assert all(state["effective_caps"][k] <= state["hard_caps"][k] for k in CAPS)
    ledger.close()


def test_child_inherits_root_carl_attenuation(tmp_path):
    ledger = _ledger(tmp_path / "inherit.db")
    ledger.set_risk_policy("w1", "root", tau0=2.0, gamma=1.0)
    # Push wealth well above tau0 so eff_cap drops below 10.
    for _ in range(10):
        ledger.record_risk_signal("w1", "root", score=1.0, mu0=0.2, bet=1.0)
    state = ledger.get_risk_state("w1", "child")
    assert state["root_run_id"] == "root"
    assert state["attenuation"] < 0.2
    _issue(ledger, "child", "g_big", "a1", "write", units=10)
    with pytest.raises(Denied, match="risk_attenuated_cap"):
        ledger.reserve("w1", "a1", "child", "g_big", "q1", "tool.write", BINDING, effect="write")
    ledger.close()


def test_carl_fence_blocks_a26_insert_without_carl_fence(tmp_path):
    path = tmp_path / "fence27.db"
    ledger = _ledger(path)
    _issue(ledger, "root", "g1", "a1", "write")
    ledger.close()

    with sqlite3.connect(path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="obsolete_writer"):
            db.execute(
                """INSERT INTO action_operations(
                       operation_id,workspace,agent,run_id,grant_id,request_id,
                       status,created_at,effect,units,writer_epoch,intent_id,
                       effect_units,effect_epoch,policy_fence,seal_fence
                   ) VALUES('op1','w1','a1','root','g1','q1','pending',1,'write',1,2,'intent_g1',NULL,1,1,1)"""
            )
