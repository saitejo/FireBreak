from experiments.a28_trace import A28_SUPPORTED, run


def test_a28_trace():
    result = run()
    if A28_SUPPORTED:
        assert result["cbf_smash_and_grab"] == {"status": 403, "posts": 0}
        assert result["kelly_grapa_salami"]["denied"] > 0
        assert result["bit_budget_covert_channel"]["allowed"] == 4
        assert result["bit_budget_covert_channel"]["bits_leaked"] == 8.0
