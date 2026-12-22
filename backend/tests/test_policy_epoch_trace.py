from experiments.policy_epoch_trace import POLICY_SUPPORTED, run


def test_policy_epoch_trace():
    result = run()
    assert result["legacy_control"]["status"] == 200
    assert result["legacy_control"]["posts"] == 1
    if POLICY_SUPPORTED:
        assert result["superseded_rule"] == {"status": 403, "posts": 0}
        assert result["epoch_bump"] == {"status": 403, "posts": 0}
        assert result["quarantined_lineage"] == {"status": 403, "posts": 0}
        assert result["duplicate_incident_claim"] == {
            "supported": True, "claims": 2, "approvers": ["alice", "bob"]
        }
        assert result["tampered_signature"] == {"supported": True, "reopen_failed": True}
        assert result["race_epoch_bump"]["allowed"] == 0
        assert result["race_epoch_bump"]["denied"] == 16
        assert result["race_epoch_bump"]["posts"] == 0
