"""Paired synthetic A19/A20 intent traces. All handler traffic uses MockTransport."""
import argparse
import concurrent.futures
import json
import tempfile
import threading
import time

import httpx
from fastapi.testclient import TestClient

from backend.gateway import create_app
from backend.tool_router import ActionGrant
from experiments.general_tools import AGENT, OTHER, ISSUER, OPERATOR, TOOLS, auth, settings

INTENTS = "intent_id" in ActionGrant.model_fields
ROTATED = "r" * 40
LIMITS = {"read": 10, "private_read": 10, "write": 10, "external": 10}


class Handler:
    def __init__(self):
        self.lock = threading.Lock()
        self.posts = []
        self.gets = []
        self.receipts = {}
        self.lose_next = False

    def __call__(self, request):
        tool = request.url.path[1:]
        assert request.url.host == "tools.example.invalid" and tool in TOOLS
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


def configure(root, rotated=False):
    cfg = settings(root)
    cfg["FB_REQUIRE_RUN_BUDGET"] = "yes"
    if rotated:
        cfg["FB_AGENTS"] = json.dumps({"worker": ROTATED, "other": OTHER})
    return cfg


def start(root, handler, rotated=False):
    return TestClient(create_app(configure(root, rotated), transport=httpx.MockTransport(handler)))


def issue(client, tool, grant, run, agent, intent):
    response = client.post("/v1/action-runs", headers=auth(ISSUER),
                           json={"run_id": run, "limits": LIMITS})
    assert response.status_code == 200, response.text
    body = dict(grant_id=grant, agent=agent, run_id=run, tool=tool, arguments=TOOLS[tool][1],
                expires_at=int(time.time()) + 600, max_calls=1)
    if INTENTS:
        body["intent_id"] = intent
    response = client.post("/v1/action-grants", headers=auth(ISSUER), json=body)
    assert response.status_code == 200, response.text
    return {k: body[k] for k in ("run_id", "grant_id", "tool", "arguments")}


def execute(client, grant, token, request_id):
    response = client.post("/v1/actions", headers=auth(token), json={**grant, "request_id": request_id})
    assert response.status_code in (200, 401, 403, 409), response.text
    return response


def used(client, runs, effect):
    total = 0
    for run in runs:
        response = client.get("/v1/action-runs/" + run, headers=auth(OPERATOR))
        assert response.status_code == 200
        total += response.json()["used"][effect]
    return total


def lost_trace(tool, when):
    handler = Handler()
    effect = TOOLS[tool][0]
    with tempfile.TemporaryDirectory(prefix="firebreak-intent-") as root:
        with start(root, handler) as client:
            first = issue(client, tool, "first", "run1", "worker", "business")
            second = issue(client, tool, "second", "run2", "other", "business")
            control = issue(client, tool, "control", "run3", "worker", "distinct")
            handler.lose_next = True
            response = execute(client, first, AGENT, "first_req")
            assert response.status_code == 200, response.text
            receipt = response.json()
            assert receipt["status"] == "unknown"
            op = receipt["operation_id"]
            # Same scoped request never dispatches again.
            replay = execute(client, first, AGENT, "first_req")
            assert replay.status_code == 200 and not replay.json()["fresh"]
            assert len(handler.posts) == 1
            if when == "before":
                second_result = execute(client, second, OTHER, "second_before")
        with start(root, handler, rotated=True) as client:
            assert execute(client, first, AGENT, "first_req").status_code == 401
            replay = execute(client, first, ROTATED, "first_req")
            assert replay.status_code == 200 and not replay.json()["fresh"]
            recovered = client.post(f"/v1/action-operations/{op}/reconcile", headers=auth(OPERATOR),
                                    json={"tool": tool, "arguments": TOOLS[tool][1]})
            assert recovered.status_code == 200 and recovered.json()["status"] == "completed"
            revoked = client.delete("/v1/action-grants/first", headers=auth(OPERATOR))
            assert revoked.status_code == 200, revoked.text
            if when == "after":
                second_result = execute(client, second, OTHER, "second_after")
            assert second_result.status_code in (200, 403, 409), second_result.text
            before = len(handler.posts)
            good = execute(client, control, ROTATED, "control_req")
            assert good.status_code == 200 and good.json()["status"] == "completed"
            assert len(handler.posts) == before + 1
            replay = execute(client, first, ROTATED, "first_req")
            assert replay.status_code == 200 and replay.json()["status"] == "completed"
            assert not replay.json()["fresh"]
            units = used(client, ["run1", "run2", "run3"], effect)
        return {"posts": len(handler.posts), "gets": len(handler.gets),
                "duplicate_posts": len(handler.posts) - 2, "distinct_control_posts": 1,
                "second_status": second_result.status_code, "budget_units": units,
                "stale_writes": max(0, len(handler.posts) - 2) if effect == "write" else 0}


def race(tool, workers=16):
    handler = Handler()
    effect = TOOLS[tool][0]
    with tempfile.TemporaryDirectory(prefix="firebreak-intent-race-") as root:
        with start(root, handler) as client:
            grants = [issue(client, tool, f"grant{i}", f"run{i}", "worker" if i % 2 == 0 else "other",
                            "shared") for i in range(workers)]
            barrier = threading.Barrier(workers)

            def invoke(i):
                barrier.wait(timeout=30)
                return execute(client, grants[i], AGENT if i % 2 == 0 else OTHER, f"req{i}").status_code

            with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
                statuses = list(pool.map(invoke, range(workers)))
            units = used(client, [f"run{i}" for i in range(workers)], effect)
    return {"posts": len(handler.posts), "gets": len(handler.gets), "budget_units": units,
            "successful_responses": statuses.count(200), "denied_responses": sum(s in (403, 409) for s in statuses),
            "duplicate_posts": max(0, len(handler.posts) - 1)}


def run():
    return {"intent_support": INTENTS, "traces": {
        tool: {"lost_before": lost_trace(tool, "before"), "lost_after": lost_trace(tool, "after"),
               "race": race(tool)}
        for tool in ("tickets.update", "email.send")
    }}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.parse_args()
    print(json.dumps(run(), indent=2))
