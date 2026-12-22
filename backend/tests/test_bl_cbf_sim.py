"""Tests for experiments/bl_cbf_sim.py and docs/bl-cbf-sim.json."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from experiments.bl_cbf_sim import (  # noqa: E402
    OUTPUT_PATH,
    pohlhausen_psi,
    run_all_simulations,
    run_w4_covert_channel,
    verify_blasius_vs_pohlhausen,
)


def test_pohlhausen_algebraic_identity_and_wall_conditions() -> None:
    eta = np.linspace(0.0, 1.0, 501)
    lhs = pohlhausen_psi(eta)
    rhs = ((1.0 - eta) ** 3) * (1.0 + eta)
    assert np.max(np.abs(lhs - rhs)) < 1e-12
    assert abs(float(pohlhausen_psi(0.0)) - 1.0) < 1e-12
    assert abs(float(pohlhausen_psi(1.0))) < 1e-12


def test_blasius_shooting_matches_literature() -> None:
    res = verify_blasius_vs_pohlhausen()
    # Literature Blasius f''(0) ≈ 0.3320573
    assert abs(res["blasius_f_double_prime_0"] - 0.332057) < 1e-4
    assert abs(res["blasius_f_prime_inf"] - 1.0) < 1e-6
    assert 4.7 <= res["blasius_delta_99"] <= 5.2
    assert res["wall_conditions"]["c2_zero_jerk_verified"] is True
    assert res["wall_conditions"]["monotone_nonincreasing"] is True
    assert res["l_inf_error"] < 0.15


def test_dt_cbf_zero_forward_invariance_violations() -> None:
    res = run_all_simulations()
    for w_name in ("W1_salami_smash_grab", "W2_noisy_benign_chatter", "W3_edge_riding_adversary"):
        w = res["workloads"][w_name]
        for ctrl in ("pohlhausen_bl_cbf", "pohlhausen_bl_cbf_hysteresis"):
            assert w[ctrl]["forward_invariance_violations"]["mean"] == 0.0
            assert w[ctrl]["budget_exceeded"]["mean"] == 0.0


def test_shannon_bit_budget_enforced() -> None:
    for seed in range(5):
        out = run_w4_covert_channel(seed=seed, secret_bits=64, c_max_bits=8.0)
        assert out["shannon_budget_bits_leaked"] <= 8.0 + 1e-12
        assert out["unconstrained_bits_leaked"] >= out["shannon_budget_bits_leaked"]


def test_saved_json_exists_and_has_expected_keys() -> None:
    assert OUTPUT_PATH.exists(), "docs/bl-cbf-sim.json must be generated"
    data = json.loads(OUTPUT_PATH.read_text(encoding="utf-8"))
    assert "meta" in data
    assert "blasius_vs_pohlhausen" in data
    assert "workloads" in data
    assert len(data["workloads"]) == 4
