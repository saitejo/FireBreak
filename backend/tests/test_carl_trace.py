from experiments.carl_trace import run


def test_carl_trace():
    result = run()
    assert result["ml_evasion"]["allowed"] == 5
    assert result["benign_deadzone"]["allowed"] == 10
    if result["carl_support"]:
        assert result["salami_drip"]["allowed"] < 20
        assert result["salami_drip"]["denied"] > 0
        assert result["fatigue_shedding"]["allowed"] == 4
