import pytest

from experiments.uncertainty import run


@pytest.mark.parametrize("effect", ["read", "write", "external", "private_read"])
@pytest.mark.parametrize("outcome", ["held", "missing", "success"])
def test_second_request(effect, outcome):
    blocked = outcome != "success" and effect in ("external", "write")
    assert run(effect, outcome) == ((1, 403) if blocked else (2, 200))
