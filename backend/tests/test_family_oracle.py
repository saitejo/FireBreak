from experiments.family_oracle import run


def test_family_differential_smoke():
    result = run(trials=3, steps=100, seed=731)
    counts = result["decisions"]
    assert result["safety_mismatches"] == 0
    assert result["denial_reason_mismatches"] == 0
    assert counts["restarts"] == 3
    for key in ("reserve_admitted", "reserve_denied", "approval_ok", "approval_denied",
                "reserve_replay", "finishes", "stops"):
        assert counts[key] > 0
