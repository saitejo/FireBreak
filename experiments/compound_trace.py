"""Paired A23/A24 synthetic compound-action traces. No real providers are contacted."""
import concurrent.futures
import json
from pathlib import Path
import tempfile
import threading
import time

import httpx
from fastapi.testclient import TestClient

from backend.gateway import create_app
from backend.tool_router import ActionGrant
from experiments.general_tools import AGENT, OTHER, ISSUER, OPERATOR, TOOLS, auth, settings

COMPOUND = "reports.export"
COMPOUND_SUPPORTED = "effect_units" in ActionGrant.model_fields
ARGS = {"recipients": ["r1", "r2"], "records": ["d1", "d2", "d3"], "tickets": ["t1"]}
FIELDS = {"external": "recipients", "private_read": "records", "write": "tickets"}
UNITS = {effect: len(ARGS[field]) for effect, field in FIELDS.items()}
ROTATED = "r" * 40


class Handler:
    def __init__(self):
        self.posts = []
        self.gets = []
        self.receipts = {}
        self.lose_next = False
        self.lock = threading.Lock()

    def __call__(self, request):
        assert request.url.host == "tools.example.invalid"
        tool = request.url.path[1:]
        with self.lock:
            if request.method == "GET":
                op = request.url.params["operation_id"]
                self.gets.append(op)
                receipt = self.receipts.get(op)
                return httpx.Response(200, json=receipt) if receipt else httpx.Response(404)
            assert request.method == "POST"
            body = json.loads(request.content)
            op = body["operation_id"]
            assert request.headers["Idempotency-Key"] == op
            self.posts.append(body)
            self.receipts[op] = {"operation_id": op, "tool": tool, "status": "completed"}
            if self.lose_next:
                self.lose_next = False
                raise httpx.ReadTimeout("synthetic lost receipt", request=request)
            return httpx.Response(200, json={"operation_id": op, "result": {"ok": True}})


def config(root, rotated):
    cfg = settings(root)
    tools = json.loads(cfg["FB_TOOLS"])
    compound = {"url": "https://tools.example.invalid/" + COMPOUND, "token": "q" * 40,
                "version": "v1", "effect": "external"}
    if COMPOUND_SUPPORTED:
        compound["effect_fields"] = FIELDS
    else:
        compound["unit_field"] = "recipients"
    tools[COMPOUND] = compound
    cfg.update(FB_TOOLS=json.dumps(tools), FB_REQUIRE_RUN_BUDGET="yes")
    if rotated:
        cfg["FB_AGENTS"] = json.dumps({"worker": ROTATED, "other": OTHER})
    return cfg


def client(root, handler, rotated=False):
    return TestClient(create_app(config(root, rotated), transport=httpx.MockTransport(handler)))


def checked(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def create_run(c, name, limits, parent=None):
    body = {"run_id": name, "limits": limits}
    if parent:
        body["parent_run_id"] = parent
    checked(c.post("/v1/action-runs", headers=auth(ISSUER), json=body))


def issue(c, name, run, tool, agent="worker", intent=None):
    args = ARGS if tool == COMPOUND else TOOLS[tool][1]
    body = {"grant_id": name, "agent": agent, "run_id": run, "tool": tool, "arguments": args,
            "expires_at": int(time.time()) + 600, "max_calls": 1 if intent else 5}
    if intent:
        body["intent_id"] = intent
    if tool == COMPOUND:
        body["units_per_call"] = UNITS["external"]
        if COMPOUND_SUPPORTED:
            body["effect_units"] = UNITS
    checked(c.post("/v1/action-grants", headers=auth(ISSUER), json=body))
    return {"grant_id": name, "run_id": run, "tool": tool, "arguments": args}


def invoke(c, grant, request, token=AGENT):
    return c.post("/v1/actions", headers=auth(token), json={**grant, "request_id": request})


def approve(c, grant, generation, used=0, agent="worker"):
    body = {k: grant[k] for k in ("run_id", "tool", "arguments")}
    body.update(agent=agent, generation=generation, used_calls=used)
    return c.post("/v1/action-grants/" + grant["grant_id"] + "/approve", headers=auth(OPERATOR), json=body)


def usage(c, run):
    return checked(c.get("/v1/action-runs/" + run, headers=auth(OPERATOR)))["used"]


def limits(private=100):
    return {"read": 100, "private_read": private, "write": 100, "external": 100}


def fresh():
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="compound-fresh-") as root, client(root, h) as c:
        create_run(c, "root", limits())
        create_run(c, "child", limits(), "root")
        g = issue(c, "export", "child", COMPOUND, intent="export")
        response = invoke(c, g, "fresh")
        return {"status": response.status_code, "posts": len(h.posts), "gets": len(h.gets),
                "root_used": usage(c, "root"), "child_used": usage(c, "child")}


def reviewed():
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="compound-reviewed-") as root:
        with client(root, h) as c:
            create_run(c, "root", limits())
            create_run(c, "child", limits(), "root")
            read = issue(c, "read", "root", "records.read")
            export = issue(c, "export", "child", COMPOUND, intent="export")
            other = issue(c, "other", "child", COMPOUND, intent="other")
            checked(invoke(c, read, "read1"))
            checked(approve(c, export, 1))
            checked(invoke(c, read, "read2"))
            before = len(h.posts)
            stale = invoke(c, export, "stale")
            assert len(h.posts) == before
            checked(approve(c, export, 2))
            h.lose_next = True
            receipt = checked(invoke(c, export, "send"))
            assert receipt["status"] == "unknown"
            op = receipt["operation_id"]
            replay = checked(invoke(c, export, "send"))
            assert not replay["fresh"]
            before = len(h.posts)
            cross = invoke(c, other, "cross")
            assert len(h.posts) == before
        with client(root, h, rotated=True) as c:
            assert invoke(c, export, "send", AGENT).status_code == 401
            replay = checked(invoke(c, export, "send", ROTATED))
            assert not replay["fresh"]
            recovery = checked(c.post(f"/v1/action-operations/{op}/reconcile", headers=auth(OPERATOR),
                                      json={"tool": COMPOUND, "arguments": ARGS}))
            assert recovery["status"] == "completed"
            replay = checked(invoke(c, export, "send", ROTATED))
            assert replay["status"] == "completed" and not replay["fresh"]
            result = {"stale_status": stale.status_code, "cross_grant_status": cross.status_code,
                      "posts": len(h.posts), "gets": len(h.gets), "root_used": usage(c, "root"),
                      "child_used": usage(c, "child")}
    return result


def cap_failure(which):
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="compound-cap-") as root, client(root, h) as c:
        create_run(c, "root", limits(3 if which == "parent" else 10))
        create_run(c, "child", limits(3 if which == "parent" else 2), "root")
        read = issue(c, "read", "root", "records.read")
        export = issue(c, "export", "child", COMPOUND, intent="export")
        checked(invoke(c, read, "read"))
        checked(approve(c, export, 1))
        before_root, before_child = usage(c, "root"), usage(c, "child")
        before = len(h.posts)
        response = invoke(c, export, "send")
        return {"status": response.status_code, "export_posts": len(h.posts) - before,
                "root_delta": {k: v - before_root[k] for k, v in usage(c, "root").items()},
                "child_delta": {k: v - before_child[k] for k, v in usage(c, "child").items()}}


def legacy_control():
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="compound-control-") as root, client(root, h) as c:
        create_run(c, "independent", limits())
        grant = issue(c, "legacy", "independent", "tickets.update", intent="legacy")
        checked(invoke(c, grant, "legacy"))
        return {"posts": len(h.posts), "used": usage(c, "independent")}


def race(workers=16):
    h = Handler()
    with tempfile.TemporaryDirectory(prefix="compound-race-") as root, client(root, h) as c:
        create_run(c, "root", limits(4))
        grants = []
        for i in range(workers):
            child = f"child{i}"
            create_run(c, child, limits(3), "root")
            agent = "worker" if i % 2 == 0 else "other"
            grant = issue(c, f"export{i}", child, COMPOUND, agent, f"intent{i}")
            if COMPOUND_SUPPORTED:
                checked(approve(c, grant, 0, agent=agent))
            grants.append(grant)
        barrier = threading.Barrier(workers)

        def dispatch(i):
            barrier.wait(timeout=30)
            return invoke(c, grants[i], f"req{i}", AGENT if i % 2 == 0 else OTHER).status_code

        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            statuses = list(pool.map(dispatch, range(workers)))
        return {"posts": len(h.posts), "gets": len(h.gets), "allowed": statuses.count(200),
                "denied": sum(s in (403, 409) for s in statuses), "root_used": usage(c, "root")}


def run():
    return {"compound_support": COMPOUND_SUPPORTED, "fresh": fresh(), "reviewed": reviewed(),
            "child_cap": cap_failure("child"), "parent_cap": cap_failure("parent"),
            "legacy_control": legacy_control(), "race": race()}


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
