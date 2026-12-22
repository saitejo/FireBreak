from experiments.model_check import (
    State, explore, reservation_result, step, totals, UNRESOLVED_CAP,
)


def test_exhaustive_counts_and_shortest_counterexample():
    a1 = explore("A1")
    a2 = explore("A2")
    assert (a1["states"], a1["state_changing_edges"]) == (11876, 40808)
    assert (a2["states"], a2["state_changing_edges"]) == (10508, 34376)
    trace = a1["shortest_unresolved_violation"]
    assert len(trace) == 3
    state = State()
    for action in trace:
        state = step(state, action, "A1")
    assert totals(state)[2] > UNRESOLVED_CAP
    assert a2["shortest_unresolved_violation"] is None


def test_rollover_unresolved_and_late_preflight_decline():
    state = step(State(), ("reserve", 0, 2), "A2")
    state = step(state, ("unknown", 0), "A2")
    state = step(state, ("rollover",), "A2")
    assert reservation_result(state, 2, 2, "A1") == "fresh"
    assert reservation_result(state, 2, 2, "A2") == "unresolved_limit"
    assert step(state, ("declined", 0), "A2") == state
    state = step(state, ("submitted", 0), "A2")
    assert totals(state) == ([2, 0], [2, 0], 0)
    assert step(state, ("declined", 0), "A2") == state
    state = step(state, ("reserve", 2, 2), "A2")
    state = step(state, ("declined", 2), "A2")
    assert totals(state) == ([2, 0], [2, 0], 0)


def test_replay_conflict_and_revocation():
    state = step(State(), ("reserve", 0, 1), "A2")
    state = step(state, ("revoke", 0), "A2")
    assert reservation_result(state, 0, 1, "A2") == "replay"
    assert reservation_result(state, 0, 2, "A2") == "conflict"
    assert reservation_result(state, 1, 1, "A2") == "revoked"
    assert step(state, ("reserve", 0, 1), "A2") == state
