"""Paired A28/A29 (audit hash-chain, kinetic proofreading, spectral R0) traces."""
import json
import sqlite3
import tempfile
import threading
import time
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from backend.gateway import create_app
from backend.tool_router import ActionGrant
from experiments.general_tools import AGENT, ISSUER, OPERATOR, TOOLS, auth, settings

A29_SUPPORTED = "proofread_stages" in ActionGrant.model_fields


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
    cfg.update(FB_REQUIRE_RUN_BUDGET="yes", FB_POLICY_SIGNING_KEY="a" * 40)
    return cfg


def client(root, handler):
    return TestClient(create_app(config(root), transport=httpx.MockTransport(handler)))


def checked(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def create_run(c, name):
    limits = {"read": 100, "private_read": 100, "write": 100, "external": 100}
    checked(c.post("/v1/action-runs", headers=auth(ISSUER), json={"run_id": name, "limits": limits}))


def issue(c, name, run, proofread_stages=0):
    args = TOOLS["tickets.update"][1]
    body = {
        "grant_id": name, "agent": "worker", "run_id": run, "tool": "tickets.update",
        "arguments": args, "expires_at": int(time.time()) + 600, "max_calls": 5,
    }
    if A29_SUPPORTED:
        body["proofread_stages"] = proofread_stages
    checked(c.post("/v1/action-grants", headers=auth(ISSUER), json=body))
    return {"grant_id": name, "run_id": run, "tool": "tickets.update", "arguments": args}


def invoke(c, grant, request):
    return c.post("/v1/actions", headers=auth(AGENT), json={**grant, "request_id": request})


def audit_chain():
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="a29-audit-") as root:
        with client(root, h) as c:
            create_run(c, "r1")
            g = issue(c, "g1", "r1")
            checked(invoke(c, g, "req-1"))
            if not A29_SUPPORTED:
                return {"supported": False, "ok_before": None, "ok_after_tamper": None}
            before = checked(c.get("/v1/audit/verify", headers=auth(OPERATOR)))
        db_path = Path(root) / "actions.db"
        with sqlite3.connect(db_path) as db:
            db.execute("UPDATE action_events SET reason='tampered' WHERE seq=(SELECT MAX(seq) FROM action_events)")
            db.commit()
        failed_reopen = False
        try:
            with client(root, h) as c:
                c.get("/v1/audit/verify", headers=auth(OPERATOR))
        except Exception:
            failed_reopen = True
        return {"supported": True, "ok_before": before["ok"], "entries": before["entries"],
                "failed_reopen_on_tamper": failed_reopen}


def kinetic_proofreading():
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="a29-proof-") as root, client(root, h) as c:
        create_run(c, "r1")
        g = issue(c, "g1", "r1", proofread_stages=2)
        incomplete = invoke(c, g, "req-inc")
        if not A29_SUPPORTED:
            return {"supported": False, "incomplete_status": incomplete.status_code,
                    "after_complete_status": None}
        checked(c.post("/v1/action-grants/g1/proofread-step", headers=auth(OPERATOR), json={"reviewer": "alice"}))
        # Epoch bump resets progress back to 0
        checked(c.post("/v1/policy/epoch/bump", headers=auth(OPERATOR), json={}))
        g2 = issue(c, "g2", "r1", proofread_stages=2)
        checked(c.post("/v1/action-grants/g2/proofread-step", headers=auth(OPERATOR), json={"reviewer": "alice"}))
        checked(c.post("/v1/action-grants/g2/proofread-step", headers=auth(OPERATOR), json={"reviewer": "bob"}))
        complete = invoke(c, g2, "req-ok")
        return {"supported": True, "incomplete_status": incomplete.status_code,
                "after_complete_status": complete.status_code}


def spectral_r0():
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="a29-spec-") as root, client(root, h) as c:
        create_run(c, "r1")
        if not A29_SUPPORTED:
            return {"supported": False}
        mat = [[0.8, 0.4], [0.4, 0.8]]  # spectral radius = 1.2
        checked(c.post("/v1/runs/r1/risk-policy", headers=auth(OPERATOR), json={"tau0": 5.0, "gamma": 1.0}))
        before = checked(c.post("/v1/runs/r1/spectral-risk", headers=auth(OPERATOR), json={"matrix": mat}))
        for _ in range(5):
            checked(c.post("/v1/runs/r1/risk-signal", headers=auth(OPERATOR),
                           json={"score": 0.95, "mu0": 0.1, "bet": 0.9}))
        after = checked(c.post("/v1/runs/r1/spectral-risk", headers=auth(OPERATOR), json={"matrix": mat}))
        return {"supported": True, "base_r0": round(before["base_r0"], 4),
                "before_subcritical": before["subcritical"],
                "after_eff_r0": round(after["eff_r0"], 4),
                "after_subcritical": after["subcritical"]}


def run():
    return {
        "a29_support": A29_SUPPORTED,
        "audit_chain": audit_chain(),
        "kinetic_proofreading": kinetic_proofreading(),
        "spectral_r0": spectral_r0(),
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
