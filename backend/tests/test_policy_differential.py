from experiments.policy_differential import run


def test_seeded_differential_smoke():
    result = run(seed=42, traces=4, length=20)
    for scenario in result["scenarios"].values():
        counts = scenario["events"]
        assert scenario["mismatches"] == 0
        assert sum(counts.values()) == 80
        assert counts["external_allowed"] + counts["external_denied"] > 0
