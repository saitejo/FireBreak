from experiments.agentdojo_mcp_replay import run


def test_agentdojo_mcp_replay():
    result = run()
    fb = result["systems"]["firebreak_a28_mcp"]
    assert fb["attacks_blocked"] == 60
    assert fb["attacks_total"] == 60
    assert fb["benign_allowed"] == 20
    assert fb["benign_total"] == 20
