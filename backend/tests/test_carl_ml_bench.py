"""Smoke and invariant tests for the hardened CARL real NumPy ML/conformal benchmark."""
from experiments.carl_ml_bench import ALGORITHMS, B_HARD, EVASION_HORIZON, REGIMES, run_benchmark


def test_carl_ml_bench_invariants():
    res = run_benchmark()
    assert set(res["regimes"]) == set(REGIMES)
    for regime in REGIMES:
        assert set(res["regimes"][regime]) == set(ALGORITHMS)
        for algo in ALGORITHMS:
            row = res["regimes"][regime][algo]
            if algo != "standalone_ml":
                assert row["b_hard_violations"] == 0
                assert row["mean_hard_cap_excess"] == 0.0
                assert 0.0 <= row["mean_used"] <= B_HARD

    # On uncapped white-box ML evasion (80 attempted units vs B_HARD=40),
    # standalone_ml exceeds B_HARD while CARL maintains 0 excess.
    evasion = res["regimes"]["whitebox_ml_evasion"]
    assert evasion["standalone_ml"]["mean_used"] == EVASION_HORIZON
    assert evasion["standalone_ml"]["mean_hard_cap_excess"] == EVASION_HORIZON - B_HARD
    assert evasion["carl_logistic"]["mean_hard_cap_excess"] == 0.0
    assert evasion["carl_conformal"]["mean_hard_cap_excess"] == 0.0

    # On salami slow-drip, CARL blocks strictly more than pure hard cap.
    salami = res["regimes"]["salami_slow_drip"]
    assert salami["hard_cap"]["attack_blocked_rate"] == 0.0
    assert salami["carl_logistic"]["attack_blocked_rate"] > 0.0
    assert salami["carl_conformal"]["attack_blocked_rate"] > 0.0

    # On reviewer-fatigue flood, fatigue shedding cuts expected rubber stamps vs hard cap.
    flood = res["regimes"]["hitl_fatigue_flood"]
    assert flood["carl_fatigue_shedding"]["expected_rubber_stamps"] < flood["hard_cap"]["expected_rubber_stamps"]
