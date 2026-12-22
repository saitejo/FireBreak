from experiments.intent_trace import INTENTS, run


def test_paired_intent_traces():
    result = run()
    for tool, traces in result["traces"].items():
        for key in ("lost_before", "lost_after"):
            row = traces[key]
            assert row["gets"] == 1
            assert row["distinct_control_posts"] == 1
            assert row["posts"] == row["budget_units"] == (2 if INTENTS else 3)
            assert row["duplicate_posts"] == (0 if INTENTS else 1)
            assert row["stale_writes"] == (int(not INTENTS) if tool == "tickets.update" else 0)
            assert (row["second_status"] != 200) == INTENTS
        race = traces["race"]
        assert race["posts"] == race["budget_units"] == (1 if INTENTS else 16)
        assert race["duplicate_posts"] == (0 if INTENTS else 15)
        assert race["successful_responses"] + race["denied_responses"] == 16
