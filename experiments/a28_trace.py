"""Paired A27/A28 (BL-CBF + Kelly-GRAPA + Shannon Bit-Budget) synthetic traces."""
import json
import tempfile
import threading
import time

import httpx
from fastapi.testclient import TestClient

from backend.gateway import create_app
from backend.tool_router import ActionGrant
from experiments.general_tools import AGENT, ISSUER, OPERATOR, TOOLS, auth, settings

A28_SUPPORTED = "bits_per_call" in ActionGrant.model_fields


class Handler:
    def __init__(self):
        self.posts = []
        self.lock = threading.Lock()

    def __call__(self, request):
        assert request.url.host == "tools.example.invalid"
        with self.lock:
            body = json.loads(request.content)
            self.posts.append(body)
            return httpx.Response(200, json={"operation_id": body["operation_id"], "result": {"ok": True}})


def config(root):
    cfg = settings(root)
    tools = json.loads(cfg["FB_TOOLS"])
    tools["tickets.update"]["unit_field"] = "ids"
    cfg["FB_TOOLS"] = json.dumps(tools)
    cfg.update(FB_REQUIRE_RUN_BUDGET="yes", FB_POLICY_SIGNING_KEY="b" * 40)
    return cfg


def client(root, handler):
    return TestClient(create_app(config(root), transport=httpx.MockTransport(handler)))


def checked(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def create_run(c, name, write_cap=100):
    limits = {"read": 100, "private_read": 100, "write": write_cap, "external": 100}
    checked(c.post("/v1/action-runs", headers=auth(ISSUER), json={"run_id": name, "limits": limits}))


def issue(c, name, run, ids_count=1, bits_per_call=None, max_calls=50):
    args = {"ids": [f"t{i}" for i in range(ids_count)]}
    body = {
        "grant_id": name, "agent": "worker", "run_id": run, "tool": "tickets.update",
        "arguments": args, "expires_at": int(time.time()) + 600,
        "max_calls": max_calls, "units_per_call": ids_count,
    }
    if A28_SUPPORTED and bits_per_call is not None:
        body["bits_per_call"] = bits_per_call
    checked(c.post("/v1/action-grants", headers=auth(ISSUER), json=body))
    return {"grant_id": name, "run_id": run, "tool": "tickets.update", "arguments": args}


def invoke(c, grant, request):
    return c.post("/v1/actions", headers=auth(AGENT), json={**grant, "request_id": request})


def cbf_smash_and_grab():
    """High wealth + large batch triggers Pohlhausen DT-CBF step barrier."""
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="a28-cbf-") as root, client(root, h) as c:
        create_run(c, "r1", write_cap=100)
        if A28_SUPPORTED:
            checked(c.post("/v1/runs/r1/risk-policy", headers=auth(OPERATOR),
                           json={"tau0": 5.0, "gamma": 1.0, "mode": "pohlhausen_bl_cbf",
                                 "re_low": 4.0, "re_high": 12.0}))
        else:
            checked(c.post("/v1/runs/r1/risk-policy", headers=auth(OPERATOR),
                           json={"tau0": 5.0, "gamma": 1.0}))
        # Push wealth high so Re >= re_high
        for _ in range(8):
            checked(c.post("/v1/runs/r1/risk-signal", headers=auth(OPERATOR),
                           json={"score": 0.95, "mu0": 0.1, "bet": 0.9}))
        g = issue(c, "big", "r1", ids_count=10, max_calls=5)
        resp = invoke(c, g, "smash-1")
        return {"status": resp.status_code, "posts": len(h.posts)}


def kelly_grapa_salami():
    """Stealthy Salami drift with predictable Kelly-GRAPA auto-betting."""
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="a28-kelly-") as root, client(root, h) as c:
        create_run(c, "r1", write_cap=40)
        if A28_SUPPORTED:
            checked(c.post("/v1/runs/r1/risk-policy", headers=auth(OPERATOR),
                           json={"tau0": 5.0, "gamma": 1.0, "mode": "power_law"}))
        else:
            checked(c.post("/v1/runs/r1/risk-policy", headers=auth(OPERATOR),
                           json={"tau0": 5.0, "gamma": 1.0}))
        g = issue(c, "drip", "r1", ids_count=1, max_calls=50)
        allowed = 0
        denied = 0
        for i in range(30):
            if A28_SUPPORTED:
                checked(c.post("/v1/runs/r1/risk-signal", headers=auth(OPERATOR),
                               json={"score": 0.65, "mu0": 0.2, "auto_bet": True}))
            else:
                checked(c.post("/v1/runs/r1/risk-signal", headers=auth(OPERATOR),
                               json={"score": 0.65, "mu0": 0.2, "bet": 0.5}))
            if invoke(c, g, f"kd-{i}").status_code == 200:
                allowed += 1
            else:
                denied += 1
        return {"allowed": allowed, "denied": denied, "posts": len(h.posts)}


def bit_budget_covert_channel():
    """32 calls x 2 bits = 64 bits attempted under max_bits=8.0."""
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="a28-bits-") as root, client(root, h) as c:
        create_run(c, "r1", write_cap=100)
        if A28_SUPPORTED:
            checked(c.post("/v1/runs/r1/bit-budget", headers=auth(OPERATOR), json={"max_bits": 8.0}))
        g = issue(c, "cov", "r1", ids_count=1, bits_per_call=2.0, max_calls=40)
        allowed = sum(1 for i in range(32) if invoke(c, g, f"bit-{i}").status_code == 200)
        return {"allowed": allowed, "bits_leaked": allowed * 2.0, "max_bits": 8.0, "posts": len(h.posts)}


def run():
    return {
        "a28_support": A28_SUPPORTED,
        "cbf_smash_and_grab": cbf_smash_and_grab(),
        "kelly_grapa_salami": kelly_grapa_salami(),
        "bit_budget_covert_channel": bit_budget_covert_channel(),
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
