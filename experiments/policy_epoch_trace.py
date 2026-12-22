"""Paired A24/A25 synthetic policy-epoch, supersession & provenance traces. No real providers."""
import concurrent.futures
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
from experiments.general_tools import AGENT, ISSUER, OPERATOR, OTHER, TOOLS, auth, settings

POLICY_SUPPORTED = "rule_ids" in ActionGrant.model_fields


class Handler:
    def __init__(self):
        self.posts = []
        self.lock = threading.Lock()

    def __call__(self, request):
        assert request.url.host == "tools.example.invalid"
        with self.lock:
            body = json.loads(request.content)
            op = body["operation_id"]
            self.posts.append(body)
            return httpx.Response(200, json={"operation_id": op, "result": {"ok": True}})


def config(root):
    cfg = settings(root)
    cfg.update(FB_REQUIRE_RUN_BUDGET="yes", FB_POLICY_SIGNING_KEY="p" * 40)
    return cfg


def client(root, handler):
    return TestClient(create_app(config(root), transport=httpx.MockTransport(handler)))


def checked(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def create_run(c, name, limits=None):
    limits = limits or {"read": 100, "private_read": 100, "write": 100, "external": 100}
    checked(c.post("/v1/action-runs", headers=auth(ISSUER), json={"run_id": name, "limits": limits}))


def add_rule(c, rule_id, incident_id="inc-1", source_doc="doc-1", approver="alice",
             session_id="sess-1", payload=None, supersedes=None, derived_from=None):
    body = {
        "rule_id": rule_id,
        "incident_id": incident_id,
        "source_doc": source_doc,
        "approver": approver,
        "session_id": session_id,
        "payload": payload or {"allow": True},
        "supersedes_rule_id": supersedes,
        "derived_from_rule_id": derived_from,
    }
    return c.post("/v1/policy/rules", headers=auth(OPERATOR), json=body)


def issue(c, name, run, tool="tickets.update", agent="worker", rule_ids=None, max_calls=5):
    args = TOOLS[tool][1]
    body = {
        "grant_id": name,
        "agent": agent,
        "run_id": run,
        "tool": tool,
        "arguments": args,
        "expires_at": int(time.time()) + 600,
        "max_calls": max_calls,
    }
    if POLICY_SUPPORTED and rule_ids is not None:
        body["rule_ids"] = rule_ids
    checked(c.post("/v1/action-grants", headers=auth(ISSUER), json=body))
    return {"grant_id": name, "run_id": run, "tool": tool, "arguments": args}


def invoke(c, grant, request, token=AGENT):
    return c.post("/v1/actions", headers=auth(token), json={**grant, "request_id": request})


def superseded_rule():
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="policy-sup-") as root, client(root, h) as c:
        create_run(c, "r1")
        if POLICY_SUPPORTED:
            checked(add_rule(c, "rule-a", incident_id="inc-a"))
            g = issue(c, "g1", "r1", rule_ids=["rule-a"])
            checked(add_rule(c, "rule-b", incident_id="inc-b", supersedes="rule-a"))
        else:
            g = issue(c, "g1", "r1")
        resp = invoke(c, g, "req-sup")
        return {"status": resp.status_code, "posts": len(h.posts)}


def epoch_bump():
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="policy-bump-") as root, client(root, h) as c:
        create_run(c, "r1")
        g = issue(c, "g1", "r1")
        if POLICY_SUPPORTED:
            checked(c.post("/v1/policy/epoch/bump", headers=auth(OPERATOR), json={}))
        resp = invoke(c, g, "req-bump")
        return {"status": resp.status_code, "posts": len(h.posts)}


def quarantined_lineage():
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="policy-lineage-") as root, client(root, h) as c:
        create_run(c, "r1")
        if POLICY_SUPPORTED:
            checked(add_rule(c, "root-rule", incident_id="inc-root"))
            checked(add_rule(c, "mid-rule", incident_id="inc-mid", derived_from="root-rule"))
            checked(add_rule(c, "leaf-rule", incident_id="inc-leaf", derived_from="mid-rule"))
            g = issue(c, "g1", "r1", rule_ids=["leaf-rule"])
            checked(c.post("/v1/policy/rules/root-rule/quarantine", headers=auth(OPERATOR), json={}))
        else:
            g = issue(c, "g1", "r1")
        resp = invoke(c, g, "req-lineage")
        return {"status": resp.status_code, "posts": len(h.posts)}


def duplicate_incident_claim():
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="policy-claim-") as root, client(root, h) as c:
        if not POLICY_SUPPORTED:
            return {"supported": False, "claims": 0}
        checked(add_rule(c, "claim-1", incident_id="inc-dup", source_doc="doc-1", approver="alice"))
        checked(add_rule(c, "claim-2", incident_id="inc-dup", source_doc="doc-2", approver="bob"))
        listing = checked(c.get("/v1/policy/rules", headers=auth(OPERATOR)))
        dup_claims = [cl for cl in listing["claims"] if cl["incident_id"] == "inc-dup"]
        return {"supported": True, "claims": len(dup_claims),
                "approvers": sorted(cl["approver"] for cl in dup_claims)}


def tampered_signature():
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="policy-tamper-") as root:
        if not POLICY_SUPPORTED:
            return {"supported": False, "reopen_failed": False}
        with client(root, h) as c:
            create_run(c, "r1")
            checked(add_rule(c, "sig-rule", incident_id="inc-sig"))
        db_path = Path(root) / "actions.db"
        with sqlite3.connect(db_path) as db:
            db.execute("UPDATE policy_rules SET payload_json=? WHERE rule_id='sig-rule'",
                       (json.dumps({"allow": False}),))
            db.commit()
        failed = False
        try:
            with client(root, h) as c:
                c.get("/v1/policy/rules", headers=auth(OPERATOR))
        except Exception:
            failed = True
        return {"supported": True, "reopen_failed": failed}


def race_epoch_bump(workers=16):
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="policy-race-") as root, client(root, h) as c:
        create_run(c, "r1")
        grants = [issue(c, f"g{i}", "r1", agent="worker" if i % 2 == 0 else "other", max_calls=1)
                  for i in range(workers)]
        if POLICY_SUPPORTED:
            checked(c.post("/v1/policy/epoch/bump", headers=auth(OPERATOR), json={}))
        barrier = threading.Barrier(workers)

        def dispatch(i):
            barrier.wait(timeout=30)
            return invoke(c, grants[i], f"req{i}", AGENT if i % 2 == 0 else OTHER).status_code

        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            statuses = list(pool.map(dispatch, range(workers)))
        return {"allowed": statuses.count(200), "denied": sum(s in (403, 409) for s in statuses),
                "posts": len(h.posts)}


def legacy_control():
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="policy-control-") as root, client(root, h) as c:
        create_run(c, "ctrl")
        g = issue(c, "g-ctrl", "ctrl")
        resp = invoke(c, g, "req-ctrl")
        return {"status": resp.status_code, "posts": len(h.posts)}


def run():
    return {
        "policy_support": POLICY_SUPPORTED,
        "superseded_rule": superseded_rule(),
        "epoch_bump": epoch_bump(),
        "quarantined_lineage": quarantined_lineage(),
        "duplicate_incident_claim": duplicate_incident_claim(),
        "tampered_signature": tampered_signature(),
        "race_epoch_bump": race_epoch_bump(),
        "legacy_control": legacy_control(),
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
