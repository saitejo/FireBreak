"""A2 versus A3, paired deterministic traffic on real SQLite ledgers. No provider."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.ledger import Denied, Ledger

DAY = 86400
DAILY = 24000
BURST = 6000
TRACES = {
    "midnight": [(DAY-1, 1000)] * 24 + [(DAY+1, 1000)] * 24,
    "ordinary": [(h * 3600, 1000) for h in range(48)],
    "peak": [(36000, 1000)] * 12,
}


def compare(trace, burst):
    accepted = []
    reasons = {}
    with TemporaryDirectory() as temp:
        ledger = Ledger(Path(temp) / "flow.db", unresolved_limit=DAILY, burst_limit=burst)
        for i, (t, amount) in enumerate(trace):
            with patch("backend.ledger.time.time", return_value=t):
                ledger.issue("w", f"g{i}", "agent", "ch_x", amount, t+60)
                try:
                    op = ledger.reserve("w", "agent", f"g{i}", str(i), amount, DAILY)
                except Denied as exc:
                    reasons[exc.reason] = reasons.get(exc.reason, 0)+1
                    continue
                ledger.finish("w", op["operation_id"], "submitted", f"re_{i}")
                assert not ledger.reserve("w", "agent", f"g{i}", str(i), amount, DAILY)["fresh"]
                accepted.append((t, amount))
    # Enumerate every contiguous interval, including zero-duration bursts.
    excess = max((sum(x for _, x in accepted[i:j+1])*DAY - BURST*DAY -
                  DAILY*(end-start) for i, (start, _) in enumerate(accepted)
                  for j, (end, _) in enumerate(accepted) if j >= i), default=0)
    if burst is not None:
        assert excess <= 0
    return dict(admitted=len(accepted), requested=len(trace), cents=sum(x for _, x in accepted),
                denials=reasons, max_excess_cents=max(0, excess)/DAY)


if __name__ == "__main__":
    for name, trace in TRACES.items():
        print(name, "A2", compare(trace, None), "A3", compare(trace, BURST))
