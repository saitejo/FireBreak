"""Measure startup overhead of A4 validation versus the A3 path on a shared fixture."""
import statistics
import tempfile
import time
from pathlib import Path

from backend.ledger import Ledger
from experiments.accounting import seed


class BeforeVerification(Ledger):
    @staticmethod
    def _verify_balances(db):
        pass


def run(n, pairs=15):
    with tempfile.TemporaryDirectory() as root:
        path = Path(root) / "ledger.db"
        seed(path, n, int(time.time()))
        values = {cls: [] for cls in (BeforeVerification, Ledger)}
        for i in range(pairs + 1):
            for cls in list(values)[::1 if i % 2 else -1]:
                start = time.perf_counter_ns()
                cls(path)
                if i:
                    values[cls].append((time.perf_counter_ns() - start) / 1e6)
        return [round(statistics.median(t), 4) for t in values.values()]


if __name__ == "__main__":
    for n in (100, 10000, 120000):
        print(n, "operations, A3 / A4 warm restart p50 ms", run(n))
