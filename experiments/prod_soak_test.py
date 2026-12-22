"""Real-TCP Production Write Soak Test (200 concurrent mutating POST /v1/actions writes).

Boots:
1. A real `uvicorn` Firebreak Gateway OS subprocess on a real TCP port backed by
   an on-disk SQLite WAL database (`soak.db`).
2. A real separate Customer Handler HTTP OS subprocess (`http.server.ThreadingHTTPServer`)
   on a second real TCP port.

Note: `tool_router.registry()` enforces strict HTTPS-only URLs on port 443. The
gateway subprocess uses a thin `httpx.BaseTransport` URL-rewriter that forwards
`https://handler.internal.local/*` over real TCP sockets to `http://127.0.0.1:<handler_port>/*`
without weakening `tool_router.py` production validation.

Saves measured latency (p50/p95/p99 ms), throughput (req/s), exact handler POST
count, budget conservation, and audit-chain verification to docs/prod-soak-writes.json.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import subprocess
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
    AGT_TOKEN,
    ISS_TOKEN,
    OPR_TOKEN,
    _free_port,
    _h_agt,
    _h_iss,
    _h_opr,
    _spawn_handler,
    _stop_proc,
    _wait_http,
)

OUTPUT_PATH = REPO_ROOT / "docs" / "prod-soak-writes.json"

GATEWAY_RUNNER = r"""
import json, os, sys
import httpx, uvicorn
from backend.gateway import create_app

port = int(sys.argv[1])
handler_port = int(sys.argv[2])

class _LocalTCPRewriteTransport(httpx.BaseTransport):
    def __init__(self, target_port: int):
        self._target_port = target_port
        self._inner = httpx.HTTPTransport(retries=0)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url.copy_with(scheme="http", host="127.0.0.1", port=self._target_port)
        rewritten = httpx.Request(
            request.method,
            url,
            headers=request.headers,
            content=request.content,
            extensions=request.extensions,
        )
        return self._inner.handle_request(rewritten)

app = create_app(os.environ, transport=_LocalTCPRewriteTransport(handler_port))
uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
"""


def _spawn_soak_gateway(db_path: Path, port: int, handler_port: int) -> subprocess.Popen[bytes]:
    env = os.environ.copy()
    env.update(
        {
            "FB_MODE": "gateway",
            "FB_WORKSPACE": "prod-soak",
            "DATA_DIR": str(db_path.parent),
            "FB_ISSUER_TOKEN": ISS_TOKEN,
            "FB_OPERATOR_TOKEN": OPR_TOKEN,
            "FB_AGENTS": json.dumps({"agent-1": AGT_TOKEN}),
            "FB_REQUIRE_RUN_BUDGET": "yes",
            "FB_REQUIRE_ACTION_INTENT": "no",
            "FB_TOOLS": json.dumps(
                {
                    "refund_order": {
                        "url": "https://handler.internal.local/tool",
                        "token": "tol_" + "T1u2V3w4X5y6Z7a8B9c0D1e2F3g4H5i6",
                        "effect": "write",
                        "version": "v1",
                    }
                }
            ),
        }
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", GATEWAY_RUNNER, str(port), str(handler_port)],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    _wait_http(f"http://127.0.0.1:{port}/health")
    return proc


def main() -> None:
    n_requests = 200
    max_workers = 20
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "soak.db"
        hp, gp = _free_port(), _free_port()
        h_proc = g_proc = None
        try:
            h_proc = _spawn_handler(hp)
            g_proc = _spawn_soak_gateway(db, gp, hp)
            base = f"http://127.0.0.1:{gp}"

            # 1. Create run budget for 200 writes
            r_run = httpx.post(
                f"{base}/v1/action-runs",
                headers=_h_iss(),
                json={"run_id": "soak-run", "limits": {"read": 0, "private_read": 0, "write": n_requests, "external": 0}},
                timeout=5.0,
            )
            assert r_run.status_code in (200, 201), r_run.text

            # 2. Issue 200 distinct single-use write grants sequentially (fast setup)
            grant_ids: list[str] = []
            expires_at = int(time.time()) + 600
            for i in range(n_requests):
                gid = f"soak-g-{i:04d}"
                r_g = httpx.post(
                    f"{base}/v1/action-grants",
                    headers=_h_iss(),
                    json={
                        "grant_id": gid,
                        "agent": "agent-1",
                        "run_id": "soak-run",
                        "tool": "refund_order",
                        "arguments": {"amount": 1, "idx": i},
                        "expires_at": expires_at,
                        "max_calls": 1,
                    },
                    timeout=5.0,
                )
                assert r_g.status_code in (200, 201), f"grant {i}: {r_g.status_code} {r_g.text}"
                grant_ids.append(gid)

            # 3. Fire 200 concurrent mutating POST /v1/actions writes over real TCP
            def _write(i: int) -> tuple[int, float]:
                t0 = time.perf_counter()
                r = httpx.post(
                    f"{base}/v1/actions",
                    headers=_h_agt(),
                    json={
                        "run_id": "soak-run",
                        "grant_id": grant_ids[i],
                        "request_id": f"soak-req-{i:04d}",
                        "tool": "refund_order",
                        "arguments": {"amount": 1, "idx": i},
                    },
                    timeout=15.0,
                )
                dt_ms = (time.perf_counter() - t0) * 1000.0
                return r.status_code, dt_ms

            t_start = time.perf_counter()
            with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
                results = list(pool.map(_write, range(n_requests)))
            wall_s = time.perf_counter() - t_start

            codes = [c for c, _ in results]
            lats = np.array([ms for _, ms in results], dtype=np.float64)
            ok_count = sum(1 for c in codes if c == 200)

            stats = httpx.get(f"http://127.0.0.1:{hp}/stats", timeout=5.0).json()
            handler_posts = int(stats["post_count"])
            av = httpx.get(f"{base}/v1/audit/verify", headers=_h_opr(), timeout=10.0).json()
            run_state = httpx.get(f"{base}/v1/action-runs/soak-run", headers=_h_opr(), timeout=5.0).json()

            used_write = int(run_state.get("used", {}).get("write", -1))
            violations = 0
            if ok_count != n_requests or handler_posts != n_requests or used_write != n_requests or not av.get("ok"):
                violations = 1

            report = {
                "workload": "200_concurrent_mutating_writes",
                "n_requests": n_requests,
                "max_workers": max_workers,
                "ok_count": ok_count,
                "error_count": n_requests - ok_count,
                "handler_posts": handler_posts,
                "duplicates_or_lost": handler_posts - n_requests,
                "used_write_budget": used_write,
                "wall_seconds": round(wall_s, 4),
                "throughput_rps": round(n_requests / wall_s, 2),
                "latency_ms": {
                    "p50": round(float(np.percentile(lats, 50)), 3),
                    "p95": round(float(np.percentile(lats, 95)), 3),
                    "p99": round(float(np.percentile(lats, 99)), 3),
                    "max": round(float(np.max(lats)), 3),
                },
                "audit_verify_ok": bool(av.get("ok")),
                "audit_entries": int(av.get("entries", 0)),
                "invariant_violations": violations,
            }
            OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
            OUTPUT_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(report, indent=2))
            if violations:
                sys.exit(1)
        finally:
            _stop_proc(g_proc)
            _stop_proc(h_proc)


if __name__ == "__main__":
    main()
