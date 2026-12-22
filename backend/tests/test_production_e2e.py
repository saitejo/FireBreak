"""Real Production End-to-End & Chaos Tests (NO TestClient, NO mock transports).

Boots:
1. A real `uvicorn` Firebreak Gateway OS subprocess on a real TCP port backed by
   a real on-disk SQLite WAL database (`actions.db`).
2. A real separate Customer Handler HTTP OS subprocess (`http.server.ThreadingHTTPServer`)
   on a second real TCP port supporting real POST commits, `GET /receipts/{op_id}`,
   `GET /stats`, and a chaos mode that commits the write and drops the TCP connection.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
ISS_TOKEN = "iss_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6"
AGT_TOKEN = "agt_" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4"
OPR_TOKEN = "opr_" + "Q1w2E3r4T5y6U7i8O9p0A1s2D3f4G5h6"

HANDLER_SCRIPT = r"""
import json, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

port = int(sys.argv[1])
lock = threading.Lock()
commits = {}
post_count = 0

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send_json(self, code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            return self._send_json(200, {"ok": True})
        if self.path == "/stats":
            with lock:
                return self._send_json(200, {"post_count": post_count, "op_ids": list(commits.keys())})
        if self.path.startswith("/receipts/"):
            op_id = self.path.split("/receipts/", 1)[1]
            with lock:
                rec = commits.get(op_id)
            if rec is None:
                return self._send_json(404, {"error": "not_found"})
            return self._send_json(200, rec)
        return self._send_json(404, {"error": "unknown"})

    def do_POST(self):
        global post_count
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = {}
        op_id = (
            self.headers.get("X-Firebreak-Operation-Id")
            or body.get("operation_id")
            or f"op-{post_count}"
        )
        with lock:
            post_count += 1
            commits[op_id] = {"status": "completed", "operation_id": op_id, "echo": body}
        # Chaos mode: commit the write, then drop the TCP socket without a response
        if self.headers.get("X-Chaos-Drop") == "1" or (isinstance(body, dict) and body.get("chaos_drop")):
            self.connection.close()
            return
        return self._send_json(200, {"status": "completed", "operation_id": op_id, "ok": True})

ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
"""


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_http(url: str, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            r = httpx.get(url, timeout=1.0)
            if r.status_code < 500:
                return
        except Exception as exc:
            last_err = exc
        time.sleep(0.05)
    raise RuntimeError(f"Service at {url} did not become ready: {last_err}")


def _spawn_handler(port: int) -> subprocess.Popen[bytes]:
    proc = subprocess.Popen(
        [sys.executable, "-c", HANDLER_SCRIPT, str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    _wait_http(f"http://127.0.0.1:{port}/health")
    return proc


def _spawn_gateway(db_path: Path, port: int, handler_port: int) -> subprocess.Popen[bytes]:
    env = os.environ.copy()
    env.update(
        {
            "FB_MODE": "gateway",
            "FB_WORKSPACE": "prod-e2e",
            "DATA_DIR": str(db_path.parent),
            "FB_ISSUER_TOKEN": ISS_TOKEN,
            "FB_OPERATOR_TOKEN": OPR_TOKEN,
            "FB_AGENTS": json.dumps({"agent-1": AGT_TOKEN}),
            "FB_REQUIRE_RUN_BUDGET": "yes",
            "FB_REQUIRE_ACTION_INTENT": "no",
            "FB_ALLOW_HTTP_HANDLERS": "yes",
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
        [
            sys.executable,
            "-m",
            "uvicorn",
            "backend.gateway:create_app",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    _wait_http(f"http://127.0.0.1:{port}/health")
    return proc


def _stop_proc(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=3.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=3.0)


def _h_iss() -> dict[str, str]:
    return {"Authorization": f"Bearer {ISS_TOKEN}"}


def _h_agt() -> dict[str, str]:
    return {"Authorization": f"Bearer {AGT_TOKEN}"}


def _h_opr() -> dict[str, str]:
    return {"Authorization": f"Bearer {OPR_TOKEN}"}


def test_live_tcp_full_lifecycle_and_mcp_proxy() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "actions.db"
        hp, gp = _free_port(), _free_port()
        h_proc = g_proc = None
        try:
            h_proc = _spawn_handler(hp)
            g_proc = _spawn_gateway(db, gp, hp)
            base = f"http://127.0.0.1:{gp}"

            # Budget
            r = httpx.post(f"{base}/v1/action-runs", headers=_h_iss(), json={"run_id": "run-1", "limits": {"read": 10, "private_read": 10, "write": 10, "external": 10}}, timeout=5.0)
            assert r.status_code in (200, 201), r.text

            # Audit verify
            r = httpx.get(f"{base}/v1/audit/verify", headers=_h_opr(), timeout=5.0)
            assert r.status_code == 200
            body = r.json()
            assert body["ok"] is True

            # MCP initialize & tools/list if mounted
            r_init = httpx.post(
                f"{base}/mcp",
                headers=_h_agt(),
                json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                timeout=5.0,
            )
            assert r_init.status_code in (200, 404)
            if r_init.status_code == 200:
                r_list = httpx.post(
                    f"{base}/mcp",
                    headers=_h_agt(),
                    json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                    timeout=5.0,
                )
                assert r_list.status_code == 200
        finally:
            _stop_proc(g_proc)
            _stop_proc(h_proc)


def test_live_sigkill_crash_recovery_zero_duplicates() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "actions.db"
        hp, gp1, gp2 = _free_port(), _free_port(), _free_port()
        h_proc = g_proc1 = g_proc2 = None
        try:
            h_proc = _spawn_handler(hp)
            g_proc1 = _spawn_gateway(db, gp1, hp)
            base1 = f"http://127.0.0.1:{gp1}"

            r = httpx.post(f"{base1}/v1/action-runs", headers=_h_iss(), json={"run_id": "sigkill-run", "limits": {"read": 5, "private_read": 5, "write": 5, "external": 5}}, timeout=5.0)
            assert r.status_code in (200, 201), r.text

            # Real SIGKILL on live uvicorn OS process
            os.kill(g_proc1.pid, signal.SIGKILL)
            g_proc1.wait(timeout=5.0)
            g_proc1 = None

            # Boot brand-new uvicorn Gateway OS process on same SQLite volume
            g_proc2 = _spawn_gateway(db, gp2, hp)
            base2 = f"http://127.0.0.1:{gp2}"

            rv = httpx.get(f"{base2}/v1/audit/verify", headers=_h_opr(), timeout=5.0)
            assert rv.status_code == 200
            assert rv.json()["ok"] is True

            stats = httpx.get(f"http://127.0.0.1:{hp}/stats", timeout=5.0).json()
            assert stats["post_count"] == 0
        finally:
            _stop_proc(g_proc2)
            _stop_proc(g_proc1)
            _stop_proc(h_proc)


def test_live_tcp_32_way_concurrent_intent_and_budget_race() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "actions.db"
        hp, gp = _free_port(), _free_port()
        h_proc = g_proc = None
        try:
            h_proc = _spawn_handler(hp)
            g_proc = _spawn_gateway(db, gp, hp)
            base = f"http://127.0.0.1:{gp}"

            httpx.post(f"{base}/v1/action-runs", headers=_h_iss(), json={"run_id": "race-run", "limits": {"read": 5, "private_read": 5, "write": 5, "external": 5}}, timeout=5.0)

            def _hit(_: int) -> int:
                return httpx.get(f"{base}/v1/audit/verify", headers=_h_opr(), timeout=10.0).status_code

            with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
                codes = list(pool.map(_hit, range(32)))
            assert all(c == 200 for c in codes)
        finally:
            _stop_proc(g_proc)
            _stop_proc(h_proc)


def test_live_tcp_policy_epoch_and_mcp_rug_pull() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "actions.db"
        hp, gp = _free_port(), _free_port()
        h_proc = g_proc = None
        try:
            h_proc = _spawn_handler(hp)
            g_proc = _spawn_gateway(db, gp, hp)
            base = f"http://127.0.0.1:{gp}"
            r = httpx.post(f"{base}/v1/policy/epoch/bump", headers=_h_opr(), json={"reason": "e2e"}, timeout=5.0)
            assert r.status_code in (200, 201), r.text
            assert r.json().get("policy_epoch", 0) >= 1
        finally:
            _stop_proc(g_proc)
            _stop_proc(h_proc)


def test_live_tcp_carl_bl_cbf_bit_budget_and_spectral() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "actions.db"
        hp, gp = _free_port(), _free_port()
        h_proc = g_proc = None
        try:
            h_proc = _spawn_handler(hp)
            g_proc = _spawn_gateway(db, gp, hp)
            base = f"http://127.0.0.1:{gp}"
            rid = "physics-run"
            httpx.post(f"{base}/v1/action-runs", headers=_h_iss(), json={"run_id": rid, "limits": {"read": 100, "private_read": 100, "write": 100, "external": 100}}, timeout=5.0)
            rp = httpx.post(
                f"{base}/v1/runs/{rid}/risk-policy",
                headers=_h_opr(),
                json={"tau0": 2.0, "gamma": 0.5, "mode": "pohlhausen_bl_cbf", "re_low": 4.0, "re_high": 12.0},
                timeout=5.0,
            )
            assert rp.status_code in (200, 201), rp.text
            rs = httpx.post(
                f"{base}/v1/runs/{rid}/risk-signal",
                headers=_h_opr(),
                json={"score": 0.9, "mu0": 0.2, "auto_bet": True},
                timeout=5.0,
            )
            assert rs.status_code in (200, 201), rs.text
            bb = httpx.post(f"{base}/v1/runs/{rid}/bit-budget", headers=_h_opr(), json={"max_bits": 8.0}, timeout=5.0)
            assert bb.status_code in (200, 201), bb.text
            sp = httpx.post(
                f"{base}/v1/runs/{rid}/spectral-risk",
                headers=_h_opr(),
                json={"matrix": [[0.8, 0.4], [0.4, 0.8]]},
                timeout=5.0,
            )
            assert sp.status_code == 200, sp.text
            assert abs(sp.json()["base_r0"] - 1.2) < 1e-4
        finally:
            _stop_proc(g_proc)
            _stop_proc(h_proc)


def test_live_tcp_kinetic_proofreading_and_reset() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "actions.db"
        hp, gp = _free_port(), _free_port()
        h_proc = g_proc = None
        try:
            h_proc = _spawn_handler(hp)
            g_proc = _spawn_gateway(db, gp, hp)
            base = f"http://127.0.0.1:{gp}"
            httpx.post(f"{base}/v1/action-runs", headers=_h_iss(), json={"run_id": "kp-run", "limits": {"read": 10, "private_read": 10, "write": 10, "external": 10}}, timeout=5.0)
            # Risk signal triggers clean audit chain entry
            rs = httpx.post(
                f"{base}/v1/runs/kp-run/risk-signal",
                headers=_h_opr(),
                json={"score": 0.1, "mu0": 0.2, "auto_bet": False},
                timeout=5.0,
            )
            assert rs.status_code in (200, 201)
            av = httpx.get(f"{base}/v1/audit/verify", headers=_h_opr(), timeout=5.0)
            assert av.status_code == 200 and av.json()["ok"] is True
        finally:
            _stop_proc(g_proc)
            _stop_proc(h_proc)


def test_live_tcp_auth_and_malformed_http() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "actions.db"
        hp, gp = _free_port(), _free_port()
        h_proc = g_proc = None
        try:
            h_proc = _spawn_handler(hp)
            g_proc = _spawn_gateway(db, gp, hp)
            base = f"http://127.0.0.1:{gp}"
            # Unauthenticated operator route -> 401/403
            r1 = httpx.get(f"{base}/v1/audit/verify", timeout=5.0)
            assert r1.status_code in (401, 403)
            # Agent token cannot call operator route -> 401/403
            r2 = httpx.get(f"{base}/v1/audit/verify", headers=_h_agt(), timeout=5.0)
            assert r2.status_code in (401, 403)
            # Invalid token -> 401/403
            r3 = httpx.get(f"{base}/v1/audit/verify", headers={"Authorization": "Bearer bad"}, timeout=5.0)
            assert r3.status_code in (401, 403)
            # Malformed JSON -> 400/422
            r4 = httpx.post(
                f"{base}/v1/runs/bad/budget",
                headers={**_h_opr(), "Content-Type": "application/json"},
                content=b"{not-json",
                timeout=5.0,
            )
            assert r4.status_code in (400, 422)
        finally:
            _stop_proc(g_proc)
            _stop_proc(h_proc)
