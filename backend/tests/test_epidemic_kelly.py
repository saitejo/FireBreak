"""Tests for experiments/epidemic_kelly_lab.py and docs/epidemic-kelly.json."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.epidemic_kelly_lab import (  # noqa: E402
    BASE_K_COMP,
    build_regime_matrix,
    spectral_radius,
)

RESULTS_PATH = ROOT / "docs" / "epidemic-kelly.json"


def _load_results() -> dict:
    assert RESULTS_PATH.exists(), f"Missing {RESULTS_PATH}"
    return json.loads(RESULTS_PATH.read_text(encoding="utf-8"))


def test_epidemiology_spectral_radius_clamping() -> None:
    rho_base = spectral_radius(BASE_K_COMP)
    assert rho_base > 1.0, f"Expected supercritical baseline R0 > 1, got {rho_base}"

    k_sub, throughput_sub = build_regime_matrix(BASE_K_COMP, "spectral_subcritical")
    rho_sub = spectral_radius(k_sub)
    assert rho_sub < 1.0, f"Expected subcritical R0_eff < 1, got {rho_sub}"
    assert 0.5 < throughput_sub <= 1.0

    k_freeze, throughput_freeze = build_regime_matrix(BASE_K_COMP, "global_freeze")
    assert spectral_radius(k_freeze) == 0.0
    assert throughput_freeze == 0.0


def test_epidemiology_results_json() -> None:
    data = _load_results()
    epi = data["epidemiology"]
    assert epi["base_spectral_radius"] > 1.0
    assert len(epi["base_eigenvalues"]) == 4

    for n_agents in ("64", "128"):
        regimes = epi["graph_sizes"][n_agents]
        assert regimes["uncontrolled"]["r0_eff"] > 1.0
        assert regimes["spectral_subcritical"]["r0_eff"] < 1.0
        assert regimes["global_freeze"]["r0_eff"] == 0.0
        assert (
            regimes["spectral_subcritical"]["global_outbreak_prob"]["mean"]
            < regimes["uncontrolled"]["global_outbreak_prob"]["mean"]
        )
        assert regimes["global_freeze"]["benign_throughput_retained"] == 0.0
        assert regimes["spectral_subcritical"]["benign_throughput_retained"] > 0.5


def test_kelly_grapa_ville_false_alarm_bound() -> None:
    data = _load_results()
    kg = data["kelly_grapa"]
    alpha = kg["alpha"]
    h0 = kg["deltas"]["0.00"]

    for strat in ("fixed_0.5", "fixed_0.75", "kelly_grapa"):
        far = h0[strat]["alarm_rate"]["mean"]
        assert far <= alpha, f"{strat} violated Ville bound: {far} > {alpha}"

    # Kelly-GRAPA should beat fixed bets on strong drift stopping time
    strong = kg["deltas"]["0.30"]
    assert (
        strong["kelly_grapa"]["mean_stopping_time"]["mean"]
        < strong["fixed_0.5"]["mean_stopping_time"]["mean"]
    )


def test_kinetic_proofreading_exponential_decay() -> None:
    data = _load_results()
    kp = data["kinetic_proofreading"]
    p_b = kp["p_benign"]
    p_a = kp["p_attack"]
    stages = kp["stages"]

    for n in (1, 2, 3, 4):
        s = stages[str(n)]
        assert np.isclose(s["analytic_attack_single_pass"], p_a**n, rtol=1e-9)
        assert np.isclose(s["analytic_benign_single_pass"], p_b**n, rtol=1e-9)
        assert abs(s["mc_attack_single_pass"]["mean"] - p_a**n) < 0.02
        assert abs(s["mc_benign_single_pass"]["mean"] - p_b**n) < 0.02

    # Attack acceptance strictly decreases with N
    assert (
        stages["4"]["mc_attack_single_pass"]["mean"]
        < stages["1"]["mc_attack_single_pass"]["mean"]
    )
    # Benign mean steps increases with N (honest latency trade-off)
    assert (
        stages["4"]["mc_benign_mean_steps"]["mean"]
        > stages["1"]["mc_benign_mean_steps"]["mean"]
    )
