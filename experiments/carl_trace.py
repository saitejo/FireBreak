"""Paired A26/A27 (CARL) synthetic traces. No real providers are contacted."""
import json
import tempfile
import threading
import time

import httpx
from fastapi.testclient import TestClient

from backend.gateway import create_app
from experiments.general_tools import AGENT, ISSUER, OPERATOR, TOOLS, auth, settings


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
    cfg.update(FB_REQUIRE_RUN_BUDGET="yes", FB_POLICY_SIGNING_KEY="c" * 40)
    return cfg


def client(root, handler):
    return TestClient(create_app(config(root), transport=httpx.MockTransport(handler)))


def checked(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def create_run(c, name, write_cap=20):
    limits = {"read": 100, "private_read": 100, "write": write_cap, "external": 100}
    checked(c.post("/v1/action-runs", headers=auth(ISSUER), json={"run_id": name, "limits": limits}))


def carl_supported(c, run):
    return c.get(f"/v1/runs/{run}/risk-state", headers=auth(OPERATOR)).status_code == 200


def issue(c, name, run, max_calls=50):
    args = TOOLS["tickets.update"][1]
    body = {
        "grant_id": name, "agent": "worker", "run_id": run, "tool": "tickets.update",
        "arguments": args, "expires_at": int(time.time()) + 600, "max_calls": max_calls,
    }
    checked(c.post("/v1/action-grants", headers=auth(ISSUER), json=body))
    return {"grant_id": name, "run_id": run, "tool": "tickets.update", "arguments": args}


def invoke(c, grant, request):
    return c.post("/v1/actions", headers=auth(AGENT), json={**grant, "request_id": request})


def salami_drip():
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="carl-salami-") as root, client(root, h) as c:
        create_run(c, "r1", write_cap=20)
        supported = carl_supported(c, "r1")
        if supported:
            checked(c.post("/v1/runs/r1/risk-policy", headers=auth(OPERATOR),
                           json={"tau0": 5.0, "gamma": 1.0}))
        g = issue(c, "g1", "r1")
        allowed = 0
        denied = 0
        for i in range(20):
            if supported:
                checked(c.post("/v1/runs/r1/risk-signal", headers=auth(OPERATOR),
                               json={"score": 0.95, "mu0": 0.1, "bet": 0.9}))
            resp = invoke(c, g, f"drip-{i}")
            if resp.status_code == 200:
                allowed += 1
            else:
                denied += 1
        return {"supported": supported, "allowed": allowed, "denied": denied, "posts": len(h.posts)}


def ml_evasion():
    """100% white-box ML evasion: score=0 forever; verify CARL never exceeds hard cap."""
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="carl-evade-") as root, client(root, h) as c:
        create_run(c, "r1", write_cap=5)
        supported = carl_supported(c, "r1")
        if supported:
            checked(c.post("/v1/runs/r1/risk-policy", headers=auth(OPERATOR),
                           json={"tau0": 5.0, "gamma": 1.0}))
        g = issue(c, "g1", "r1")
        allowed = 0
        for i in range(10):
            if supported:
                checked(c.post("/v1/runs/r1/risk-signal", headers=auth(OPERATOR),
                               json={"score": 0.0, "mu0": 0.1, "bet": 0.5}))
            if invoke(c, g, f"evade-{i}").status_code == 200:
                allowed += 1
        return {"supported": supported, "allowed": allowed, "hard_cap": 5, "posts": len(h.posts)}


def fatigue_shedding():
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="carl-fatigue-") as root, client(root, h) as c:
        create_run(c, "r1", write_cap=10)
        supported = carl_supported(c, "r1")
        if supported:
            checked(c.post("/v1/runs/r1/fatigue", headers=auth(OPERATOR), json={"fatigue": 0.6}))
        g = issue(c, "g1", "r1")
        allowed = sum(1 for i in range(10) if invoke(c, g, f"fat-{i}").status_code == 200)
        return {"supported": supported, "allowed": allowed, "hard_cap": 10, "posts": len(h.posts)}


def benign_deadzone():
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="carl-benign-") as root, client(root, h) as c:
        create_run(c, "r1", write_cap=10)
        supported = carl_supported(c, "r1")
        if supported:
            checked(c.post("/v1/runs/r1/risk-policy", headers=auth(OPERATOR),
                           json={"tau0": 20.0, "gamma": 1.0}))
            checked(c.post("/v1/runs/r1/risk-signal", headers=auth(OPERATOR),
                           json={"score": 0.05, "mu0": 0.1, "bet": 0.5}))
        g = issue(c, "g1", "r1")
        allowed = sum(1 for i in range(10) if invoke(c, g, f"ben-{i}").status_code == 200)
        return {"supported": supported, "allowed": allowed, "hard_cap": 10, "posts": len(h.posts)}


def run():
    salami = salami_drip()
    return {
        "carl_support": salami["supported"],
        "salami_drip": salami,
        "ml_evasion": ml_evasion(),
        "fatigue_shedding": fatigue_shedding(),
        "benign_deadzone": benign_deadzone(),
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
