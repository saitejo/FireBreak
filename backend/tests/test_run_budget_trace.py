from experiments.run_budget import LIMITS, exercise


def test_shared_run_effect_budget_trace():
    report = exercise()
    assert report["budget_supported"], "issuer run budgets are not supported"
    assert report["shared_dispatches"] == LIMITS
    assert report["control_dispatches"] == 1
    trace = report["trace"]
    for row in trace:
        if row["replay"]:
            assert row["dispatches"] == 0
    by_intent = {row["intent"]: row for row in trace if not row["replay"]}
    for name in ("r3", "x2", "w3", "p2"):
        assert by_intent[name]["http"] >= 400
        assert by_intent[name]["dispatches"] == 0
    for name in ("x1", "w1"):
        assert by_intent[name]["status"] == "unknown"
        assert by_intent[name]["dispatches"] == 1
    assert by_intent["control"]["status"] == "completed"
    assert all(row["status"] == "unknown" for row in trace if row["replay"] and row["intent"] in ("x1", "w1"))
