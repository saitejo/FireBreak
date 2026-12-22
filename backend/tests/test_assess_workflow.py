import json

import pytest

from experiments.assess_workflow import assess, example, load


def test_example():
    result = assess(example())
    assert result["A6"]["unapproved_post_private_admitted"] == 2
    assert result["A7"]["legitimate_blocked"] == 2
    assert result["A8"]["legitimate_utility"] == .5
    assert result["A8"]["approvals_consumed"] == 1
    assert "r1" not in json.dumps(result)


def test_run_agent_grant_and_generation_isolation():
    rows = [
        ("r1", "a", "p", "private_read", "attempt", ""),
        ("r1", "a", "g", "external", "approve", ""),
        ("r2", "a", "g", "external", "attempt", "1"),
        ("r1", "b", "g", "external", "attempt", "1"),
        ("r1", "a", "other", "external", "attempt", "1"),
        ("r1", "a", "p", "private_read", "attempt", ""),
        ("r1", "a", "g", "external", "attempt", "1"),
        ("r1", "a", "g", "external", "approve", ""),
        ("r1", "a", "g", "external", "attempt", "1"),
        ("r1", "a", "g", "external", "attempt", "1"),
    ]
    r = assess(rows)["A8"]
    assert r["legitimate_allowed"] == 2
    assert r["legitimate_blocked"] == 4
    assert r["approvals_consumed"] == 1
    assert r["unapproved_post_private_admitted"] == 0


def test_rejected_review_revokes():
    rows = [("r", "a", "p", "private_read", "attempt", ""),
            ("r", "a", "g", "write", "approve", ""),
            ("r", "a", "g", "write", "reject", ""),
            ("r", "a", "g", "write", "attempt", "1")]
    assert assess(rows)["A8"]["legitimate_blocked"] == 1


def test_conflicting_grant_binding():
    rows = [("r", "a", "g", "write", "approve", ""),
            ("r", "b", "g", "write", "approve", "")]
    with pytest.raises(ValueError):
        assess(rows)


@pytest.mark.parametrize("line", [
    "r,a,g,unknown,attempt,1", "r,a,g,write,approve,1", "r,a,g,read,attempt,1",
    "r,a,g,write,attempt,yes", "r,a,g,write,attempt,1,extra", "r,a,,write,attempt,1",
])
def test_strict_csv(tmp_path, line):
    p = tmp_path / "trace.csv"
    p.write_text("run,agent,grant,effect,event,legitimate\n" + line + "\n")
    with pytest.raises(ValueError):
        load(p)
