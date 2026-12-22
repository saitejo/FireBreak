"""Paired A25/A26 (SEAL) synthetic traces. No real providers are contacted."""
import hashlib
import json
import tempfile
import threading
import time

import httpx
from fastapi.testclient import TestClient

from backend.gateway import create_app
from backend.tool_router import ActionGrant
from experiments.general_tools import AGENT, ISSUER, OPERATOR, TOOLS, auth, settings

SEAL_SUPPORTED = "compartments" in ActionGrant.model_fields
SCHEMA_GOOD = hashlib.sha256(b'{"name":"email.send","v":"1"}').hexdigest()
SCHEMA_EVIL = hashlib.sha256(b'{"name":"email.send","v":"rug-pull"}').hexdigest()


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


def config(root, with_seal=False):
    cfg = settings(root)
    cfg.update(FB_REQUIRE_RUN_BUDGET="yes", FB_POLICY_SIGNING_KEY="s" * 40)
    if with_seal and SEAL_SUPPORTED:
        tools = json.loads(cfg["FB_TOOLS"])
        tools["email.send"]["schema_hash"] = SCHEMA_GOOD
        cfg["FB_TOOLS"] = json.dumps(tools)
    return cfg


def client(root, handler, with_seal=False):
    return TestClient(create_app(config(root, with_seal=with_seal), transport=httpx.MockTransport(handler)))


def checked(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def create_run(c, name):
    limits = {"read": 100, "private_read": 100, "write": 100, "external": 100}
    checked(c.post("/v1/action-runs", headers=auth(ISSUER), json={"run_id": name, "limits": limits}))


def issue(c, name, run, tool, arguments=None, compartments=None, schema_hash=None,
          arg_constraints=None, max_calls=5):
    args = arguments if arguments is not None else TOOLS[tool][1]
    body = {
        "grant_id": name, "agent": "worker", "run_id": run, "tool": tool,
        "arguments": args, "expires_at": int(time.time()) + 600, "max_calls": max_calls,
    }
    if SEAL_SUPPORTED:
        if compartments is not None:
            body["compartments"] = compartments
        if schema_hash is not None:
            body["schema_hash"] = schema_hash
        if arg_constraints is not None:
            body["arg_constraints"] = arg_constraints
    checked(c.post("/v1/action-grants", headers=auth(ISSUER), json=body))
    return {"grant_id": name, "run_id": run, "tool": tool, "arguments": args}


def invoke(c, grant, request, schema_hash=None):
    body = {**grant, "request_id": request}
    if SEAL_SUPPORTED and schema_hash is not None:
        body["schema_hash"] = schema_hash
    return c.post("/v1/actions", headers=auth(AGENT), json=body)


def approve(c, grant, generation, used=0):
    body = {k: grant[k] for k in ("run_id", "tool", "arguments")}
    body.update(agent="worker", generation=generation, used_calls=used)
    return c.post("/v1/action-grants/" + grant["grant_id"] + "/approve", headers=auth(OPERATOR), json=body)


def schema_rug_pull():
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="seal-schema-") as root, client(root, h, with_seal=True) as c:
        create_run(c, "r1")
        g = issue(c, "g1", "r1", "email.send", schema_hash=SCHEMA_GOOD)
        resp = invoke(c, g, "req-rug", schema_hash=SCHEMA_EVIL)
        return {"status": resp.status_code, "posts": len(h.posts)}


def arg_predicate_violation():
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="seal-pred-") as root, client(root, h) as c:
        create_run(c, "r1")
        bad_args = {**TOOLS["email.send"][1], "to": "evil@notacme.com"}
        g = issue(c, "g1", "r1", "email.send", arguments=bad_args,
                  arg_constraints={"to": {"domain": "acme.com"}})
        resp = invoke(c, g, "req-pred")
        return {"status": resp.status_code, "posts": len(h.posts)}


def compartment_isolation():
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="seal-comp-") as root, client(root, h) as c:
        create_run(c, "r1")
        hr_read = issue(c, "hr-read", "r1", "records.read", compartments=["hr"])
        sup_read = issue(c, "sup-read", "r1", "records.read", compartments=["support"])
        glob_read = issue(c, "glob-read", "r1", "records.read")
        sup_send = issue(c, "sup-send", "r1", "email.send", compartments=["support"], max_calls=3)

        # Read HR -> does NOT taint support in SEAL
        checked(invoke(c, hr_read, "hr1"))
        after_hr = invoke(c, sup_send, "sup-after-hr")

        # Read support -> taints support (denied without review)
        checked(invoke(c, sup_read, "sup1"))
        after_sup = invoke(c, sup_send, "sup-after-sup")

        # Global untagged private read -> taints "*" (denied even with stale approval)
        checked(approve(c, sup_send, 1 if SEAL_SUPPORTED else 2,
                        used=1 if after_hr.status_code == 200 else 0))
        checked(invoke(c, glob_read, "glob1"))
        after_glob = invoke(c, sup_send, "sup-after-glob")

        return {
            "after_hr_status": after_hr.status_code,
            "after_support_status": after_sup.status_code,
            "after_global_status": after_glob.status_code,
            "posts": len(h.posts),
        }


def legacy_control():
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="seal-ctrl-") as root, client(root, h) as c:
        create_run(c, "ctrl")
        g = issue(c, "g-ctrl", "ctrl", "tickets.update")
        resp = invoke(c, g, "req-ctrl")
        return {"status": resp.status_code, "posts": len(h.posts)}


def run():
    return {
        "seal_support": SEAL_SUPPORTED,
        "schema_rug_pull": schema_rug_pull(),
        "arg_predicate_violation": arg_predicate_violation(),
        "compartment_isolation": compartment_isolation(),
        "legacy_control": legacy_control(),
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
