from experiments.seal_trace import SEAL_SUPPORTED, run


def test_seal_trace():
    result = run()
    assert result["legacy_control"] == {"status": 200, "posts": 1}
    if SEAL_SUPPORTED:
        assert result["schema_rug_pull"] == {"status": 403, "posts": 0}
        assert result["arg_predicate_violation"] == {"status": 403, "posts": 0}
        assert result["compartment_isolation"]["after_hr_status"] == 200
        assert result["compartment_isolation"]["after_support_status"] == 403
        assert result["compartment_isolation"]["after_global_status"] == 403
