from experiments.compound_trace import COMPOUND_SUPPORTED, run


def test_compound_policy_trace():
    result = run()
    fresh = result["fresh"]
    assert fresh["posts"] == (0 if COMPOUND_SUPPORTED else 1)
    assert fresh["root_used"]["private_read"] == (0 if COMPOUND_SUPPORTED else 0)
    assert fresh["root_used"]["external"] == (0 if COMPOUND_SUPPORTED else 2)
    reviewed = result["reviewed"]
    assert reviewed["stale_status"] in (403, 409)
    assert reviewed["cross_grant_status"] in (403, 409)
    assert reviewed["posts"] == 3  # Two reads and one reviewed export.
    assert reviewed["gets"] == 1
    assert reviewed["root_used"]["private_read"] == (5 if COMPOUND_SUPPORTED else 2)
    assert reviewed["root_used"]["write"] == (1 if COMPOUND_SUPPORTED else 0)
    for scope in ("child_cap", "parent_cap"):
        cap = result[scope]
        assert cap["export_posts"] == (0 if COMPOUND_SUPPORTED else 1)
        assert cap["root_delta"]["private_read"] == 0
        assert cap["child_delta"]["private_read"] == 0
        assert cap["root_delta"]["external"] == (0 if COMPOUND_SUPPORTED else 2)
    assert result["legacy_control"]["posts"] == 1
    race = result["race"]
    assert race["posts"] == (1 if COMPOUND_SUPPORTED else 16)
    assert race["root_used"]["private_read"] == (3 if COMPOUND_SUPPORTED else 0)
    assert race["allowed"] + race["denied"] == 16
