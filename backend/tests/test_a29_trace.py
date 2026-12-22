from experiments.a29_trace import A29_SUPPORTED, run


def test_a29_trace():
    result = run()
    if A29_SUPPORTED:
        assert result["audit_chain"]["ok_before"] is True
        assert result["audit_chain"]["failed_reopen_on_tamper"] is True
        assert result["kinetic_proofreading"]["incomplete_status"] == 403
        assert result["kinetic_proofreading"]["after_complete_status"] == 200
        assert result["spectral_r0"]["before_subcritical"] is False
        assert result["spectral_r0"]["after_subcritical"] is True
