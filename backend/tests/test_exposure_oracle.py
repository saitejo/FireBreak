import random
from dataclasses import FrozenInstanceError, replace

import pytest

from experiments.exposure_oracle import Caps, EFFECTS, Grant, Oracle, Request, enumerate_traces, fixture


def test_caps_and_dimensions():
    caps = Caps((2, 2, 1, 1))
    with pytest.raises(FrozenInstanceError):
        caps.values = (9, 9, 9, 9)
    for values in ((1, 2), (1, 2, 3, -1), (1, 2, 3, True)):
        with pytest.raises(ValueError):
            Caps(values)


def test_shared_cross_agent_replay_and_no_credit():
    grants = fixture()
    model = Oracle(Caps((2, 2, 1, 1)), grants, True)
    first = Request(grants[3], "q1", 1)
    other = Request(grants[7], "q2", 1)
    assert model.reserve(first) == "admitted"
    for status in ("unknown", "completed"):
        model.settle(first, status)
        assert model.reserve(first) == "replay"
        assert model.reserve(other) == "denied"
    assert model.reserve(replace(first, units=2)) == "conflict"
    with pytest.raises(ValueError):
        model.settle(first, "unknown")
    independent = Oracle(Caps((2, 2, 1, 1)), grants, False)
    assert independent.reserve(first) == independent.reserve(other) == "admitted"


def test_run_and_dimension_isolation():
    grants = fixture() + (Grant("other", "a", "external", "external"),)
    model = Oracle(Caps((0, 1, 1, 1)), grants, True)
    assert model.reserve(Request(grants[0], "q", 1)) == "denied"
    assert model.reserve(Request(grants[1], "q", 1)) == "admitted"
    assert model.reserve(Request(grants[3], "q2", 1)) == "admitted"
    assert model.reserve(Request(grants[-1], "q2", 1)) == "admitted"
    assert model.reserve(Request(replace(grants[3], agent="b"), "q3", 1)) == "denied"


def test_enumerated_and_randomized_safety():
    counts = enumerate_traces()
    assert counts["traces"] == 1296
    assert counts["independent_cap_violations"] > 0
    assert counts["shared_cap_violations"] == 0
    rng = random.Random(112)
    grants = fixture()
    for _ in range(100):
        model = Oracle(Caps((5, 4, 3, 2)), grants, True)
        for i in range(100):
            r = Request(rng.choice(grants), f"q{i}", rng.randrange(1, 4))
            if model.reserve(r) == "admitted":
                model.settle(r, rng.choice(("unknown", "completed")))
                assert model.reserve(r) == "replay"
            for effect, cap in zip(EFFECTS, model.caps.values):
                assert model.spent.get(("run", "r", effect), 0) <= cap
