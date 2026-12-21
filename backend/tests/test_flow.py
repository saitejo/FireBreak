from unittest.mock import patch

import pytest

from backend.ledger import Denied, Ledger
from experiments.flow import BURST, TRACES, compare


@pytest.mark.parametrize("name,old,new", [("ordinary", 48, 48), ("midnight", 48, 6), ("peak", 12, 6)])
def test_paired_traffic(name, old, new):
    assert compare(TRACES[name], None)["admitted"] == old
    current = compare(TRACES[name], BURST)
    assert current["admitted"] == new
    assert current["max_excess_cents"] == 0


def test_integer_refill_restart_decline_and_clock_reversal(tmp_path):
    path = tmp_path / "flow.db"
    ledger = Ledger(path, unresolved_limit=100, burst_limit=2)
    ledger.issue("w", "g", "agent", "ch_x", 100, 999999)
    with patch("backend.ledger.time.time", return_value=100):
        op = ledger.reserve("w", "agent", "g", "r", 2, 3)
        ledger.finish("w", op["operation_id"], "declined")
    ledger = Ledger(path, unresolved_limit=100, burst_limit=2)
    with patch("backend.ledger.time.time", return_value=99), pytest.raises(Denied, match="clock_regression"):
        ledger.reserve("w", "agent", "g", "s", 1, 3)
    with patch("backend.ledger.time.time", return_value=28899), pytest.raises(Denied, match="burst_limit"):
        ledger.reserve("w", "agent", "g", "s", 1, 3)
    with patch("backend.ledger.time.time", return_value=28900):
        assert ledger.reserve("w", "agent", "g", "s", 1, 3)["fresh"]
        with pytest.raises(Denied, match="burst_limit"):
            ledger.reserve("w", "agent", "g", "t", 1, 3)
