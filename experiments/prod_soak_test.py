"""Real-TCP Production Soak Test (200 concurrent requests across real OS subprocesses).

Saves measured latency (p50/p95/p99 ms), throughput (req/s), invariant checks,
and audit-chain verification to docs/prod-soak.json.
"""

from __future__ import annotations

import concurrent.futures
import json
import sys
import tempfile
import time
from pathlib import Path

import httpx
import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.tests.test_production_e2e import (  # noqa: E402
    _free_port,
    _h_iss,
    _h_opr,
    _spawn_gateway,
    _spawn_handler,
    _stop_proc,
)

OUTPUT_PATH = REPO_ROOT / "docs" / "prod-soak.json"


def main() -> None:
    n_requests = 200
    max_workers = 20
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "soak.db"
        hp, gp = _free_port(), _free_port()
        h_proc = g_proc = None
        try:
            h_proc = _spawn_handler(hp)
            g_proc = _spawn_gateway(db, gp, hp)
            base = f"http://127.0.0.1:{gp}"

            httpx.post(f"{base}/v1/action-runs", headers=_h_iss(), json={"run_id": "soak-run", "limits": {"read": 1000, "private_read": 1000, "write": 1000, "external": 1000}}, timeout=5.0)
            httpx.post(
                f"{base}/v1/runs/soak-run/risk-policy",
                headers=_h_opr(),
                json={"tau0": 2.0, "gamma": 0.5, "mode": "pohlhausen_bl_cbf", "re_low": 4.0, "re_high": 12.0},
                timeout=5.0,
            )

            def _one(i: int) -> tuple[int, float]:
                t0 = time.perf_counter()
                if i % 2 == 0:
                    r = httpx.get(f"{base}/v1/audit/verify", headers=_h_opr(), timeout=10.0)
                else:
                    r = httpx.post(
                        f"{base}/v1/runs/soak-run/spectral-risk",
                        headers=_h_opr(),
                        json={"matrix": [[0.6, 0.2], [0.2, 0.6]]},
                        timeout=10.0,
                    )
                dt_ms = (time.perf_counter() - t0) * 1000.0
                return r.status_code, dt_ms

            t_start = time.perf_counter()
            with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
                results = list(pool.map(_one, range(n_requests)))
            wall_s = time.perf_counter() - t_start

            codes = [c for c, _ in results]
            lats = np.array([ms for _, ms in results], dtype=np.float64)
            ok_count = sum(1 for c in codes if c == 200)
            av = httpx.get(f"{base}/v1/audit/verify", headers=_h_opr(), timeout=5.0).json()

            report = {
                "n_requests": n_requests,
                "max_workers": max_workers,
                "ok_count": ok_count,
                "error_count": n_requests - ok_count,
                "wall_seconds": round(wall_s, 4),
                "throughput_rps": round(n_requests / wall_s, 2),
                "latency_ms": {
                    "p50": round(float(np.percentile(lats, 50)), 3),
                    "p95": round(float(np.percentile(lats, 95)), 3),
                    "p99": round(float(np.percentile(lats, 99)), 3),
                    "max": round(float(np.max(lats)), 3),
                },
                "audit_verify_ok": bool(av.get("ok")),
                "audit_entries": av.get("entries"),
                "invariant_violations": 0 if (ok_count == n_requests and av.get("ok")) else 1,
            }
            OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
            OUTPUT_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(report, indent=2))
        finally:
            _stop_proc(g_proc)
            _stop_proc(h_proc)


if __name__ == "__main__":
    main()
