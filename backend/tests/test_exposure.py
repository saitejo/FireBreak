"""Cross-day uncertainty accounting. No provider calls."""
import concurrent.futures
from unittest.mock import patch

import pytest

from backend.ledger import Denied, Ledger


def test_unknown_survives_midnight_restart_and_replay(tmp_path):
    path = tmp_path / "caps.db"
    with patch("backend.ledger.time.time", return_value=86399):
        ledger = Ledger(path, unresolved_limit=700)
        ledger.issue("w", "g", "a", "ch_x", 2000, 90000)
        op = ledger.reserve("w", "a", "g", "r", 600, 1000)
        ledger.finish("w", op["operation_id"], "unknown")
    with patch("backend.ledger.time.time", return_value=86401):
        ledger = Ledger(path, unresolved_limit=700)
        assert ledger.daily_spent("w") == 0
        assert ledger.outstanding("w") == 600
        assert not ledger.reserve("w", "a", "g", "r", 600, 1000)["fresh"]
        with pytest.raises(Denied, match="unresolved_limit"):
            ledger.reserve("w", "a", "g", "s", 101, 1000)
        with pytest.raises(Denied, match="invalid_transition"):
            ledger.finish("w", op["operation_id"], "declined")
        ledger.finish("w", op["operation_id"], "submitted", "re_1")
        assert ledger.outstanding("w") == 0
        assert ledger.grants("w")[0]["spent_cents"] == 600
        assert ledger.reserve("w", "a", "g", "s", 700, 1000)["fresh"]


def test_simultaneous_agents_share_one_bound(tmp_path):
    ledger = Ledger(tmp_path / "gate.db", unresolved_limit=500)
    for i in range(20):
        ledger.issue("w", f"g{i}", f"a{i}", f"ch_{i}", 1000, 4000000000)

    def reserve(i):
        try:
            return ledger.reserve("w", f"a{i}", f"g{i}", "same", 100, 10000)
        except Denied as exc:
            return exc.reason

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(reserve, range(20)))
    assert results.count("unresolved_limit") == 15
    assert ledger.outstanding("w") == 500
    assert ledger.outstanding("other") == 0
    for op in ledger.unresolved("w"):
        ledger.finish("w", op["operation_id"], "declined")
    assert ledger.outstanding("w") == ledger.daily_spent("w") == 0
