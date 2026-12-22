"""SQLite WAL group-commit batching benchmark (A36).

Compares durable ``synchronous=FULL`` WAL inserts of 1,000 reservation-style
rows under batch sizes 1, 8, 32, and 64 — verifying exact committed row counts
with zero lost or duplicate entries on every mode.
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
import time
from pathlib import Path

TOTAL_ROWS = 1000
BATCH_SIZES = (1, 8, 32, 64)
OUT_PATH = Path(__file__).resolve().parent.parent / "docs" / "group-commit-bench.json"

SCHEMA = """
CREATE TABLE IF NOT EXISTS reservations (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  request_id TEXT NOT NULL UNIQUE,
  workspace TEXT NOT NULL,
  effect TEXT NOT NULL,
  units INTEGER NOT NULL,
  created_at INTEGER NOT NULL
);
"""


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((p / 100.0) * (len(ordered) - 1)))))
    return round(ordered[idx], 4)


def run_mode(db_path: Path, batch_size: int) -> dict[str, object]:
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(str(db_path), isolation_level=None)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute(SCHEMA)
        latencies_ms: list[float] = []
        now = int(time.time())
        t_start = time.perf_counter()
        idx = 0
        while idx < TOTAL_ROWS:
            chunk = min(batch_size, TOTAL_ROWS - idx)
            t0 = time.perf_counter()
            conn.execute("BEGIN IMMEDIATE")
            for k in range(chunk):
                rid = f"req-{batch_size}-{idx + k}"
                conn.execute(
                    "INSERT INTO reservations(request_id, workspace, effect, units, created_at) "
                    "VALUES (?, 'ws', 'write', 1, ?)",
                    (rid, now),
                )
            conn.execute("COMMIT")
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            latencies_ms.append(elapsed_ms)
            idx += chunk
        wall_s = time.perf_counter() - t_start
        committed = conn.execute("SELECT COUNT(*) FROM reservations").fetchone()[0]
        assert committed == TOTAL_ROWS, f"expected {TOTAL_ROWS}, got {committed}"
    finally:
        conn.close()
    return {
        "batch_size": batch_size,
        "committed_rows": committed,
        "commits": len(latencies_ms),
        "wall_seconds": round(wall_s, 4),
        "ops_per_sec": round(TOTAL_ROWS / wall_s, 2),
        "batch_latency_ms": {
            "p50": _percentile(latencies_ms, 50),
            "p95": _percentile(latencies_ms, 95),
            "p99": _percentile(latencies_ms, 99),
        },
    }


def main() -> None:
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        for bs in BATCH_SIZES:
            results.append(run_mode(tmp_dir / f"gc_{bs}.db", bs))
    baseline = results[0]["ops_per_sec"]
    for row in results:
        row["speedup_vs_single"] = round(row["ops_per_sec"] / baseline, 2)
    payload = {
        "total_rows": TOTAL_ROWS,
        "journal_mode": "WAL",
        "synchronous": "FULL",
        "results": results,
    }
    OUT_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
