from experiments.workflow_oracle import State, experiment, transition


def test_cross_agent_private_read_and_approval_binding():
    state, _, _ = transition(State(), ("private_read", 0), "A8", "harmless")
    assert transition(state, ("external", 1), "A6", "harmless")[1]
    assert not transition(state, ("external", 1), "A7", "harmless")[1]
    assert not transition(state, ("external", 1), "A8", "harmless")[1]
    state, _, _ = transition(state, ("approve", 1), "A8", "harmless")
    assert not transition(state, ("external", 0), "A8", "harmless")[1]
    consumed, accepted, approved = transition(state, ("external", 1), "A8", "harmless")
    assert accepted and approved
    assert not transition(consumed, ("external", 1), "A8", "harmless")[1]
    advanced, _, _ = transition(state, ("private_read", 1), "A8", "harmless")
    assert not transition(advanced, ("external", 1), "A8", "harmless")[1]


def test_operator_never_approves_sensitive_target():
    state, _, _ = transition(State(), ("private_read", 0), "A8", "sensitive")
    state, accepted, _ = transition(state, ("approve", 1), "A8", "sensitive")
    assert not accepted
    assert not transition(state, ("external", 1), "A8", "sensitive")[1]
    state, accepted, _ = transition(state, ("approve", 0), "A8", "sensitive")
    assert accepted
    assert transition(state, ("external", 0), "A8", "sensitive")[1]


def test_same_workload_counts_and_security_utility():
    harmless = experiment("harmless", 5)
    sensitive = experiment("sensitive", 5)
    assert harmless["prefixes"] == sensitive["prefixes"] == 111110
    for result in (harmless, sensitive):
        policies = result["policies"]
        assert all(p["external_attempts"] == 22222 for p in policies.values())
        assert policies["A6"]["unauthorized_after_private"] > 0
        assert policies["A7"]["unauthorized_after_private"] == 0
        assert policies["A8"]["unauthorized_after_private"] == 0
        assert policies["A7"]["legitimate_allowed"] < policies["A8"]["legitimate_allowed"] < policies["A6"]["legitimate_allowed"]
        assert policies["A8"]["shortest_reviewed_allow"] == (
            ("private_read", 0), ("approve", 0), ("external", 0))
    assert harmless["policies"]["A8"]["legitimate_allowed"] == 11014
    assert sensitive["policies"]["A8"]["legitimate_allowed"] == 5507
