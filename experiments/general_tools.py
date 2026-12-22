"""Paired coverage and dispatch experiment. All handlers are synthetic, local HTTP transports."""
import json
import tempfile
import time

import httpx
from fastapi.testclient import TestClient

from backend.gateway import create_app

TOOLS = {
    "email.send": ("external", {"recipient": "operations@example.invalid", "template": "done"}),
    "files.share": ("external", {"file": "report-001", "team": "product"}),
    "tickets.update": ("write", {"ticket": 204, "fields": {"state": "done"}}),
    "records.read": ("private_read", {"account": 102, "columns": ["tier"]}),
}
ISSUER, AGENT, OTHER, OPERATOR = (c * 40 for c in "iazo")


def auth(token):
    return {"Authorization": "Bearer " + token}


def settings(root):
    tools = {name: {"url": "https://tools.example.invalid/" + name, "token": str(i) * 40,
                    "effect": effect, "version": "v1"} for i, (name, (effect, _)) in enumerate(TOOLS.items())}
    return dict(FB_MODE="gateway", DATA_DIR=str(root), FB_WORKSPACE="alpha", FB_ISSUER_TOKEN=ISSUER,
                FB_OPERATOR_TOKEN=OPERATOR, FB_AGENTS=json.dumps({"worker": AGENT, "other": OTHER}),
                FB_TOOLS=json.dumps(tools))


def grant(name, grant_id, run_id="run1", *, max_calls=1):
    return dict(grant_id=grant_id, agent="worker", run_id=run_id, tool=name, arguments=TOOLS[name][1],
                expires_at=int(time.time()) + 600, max_calls=max_calls)


def call(g, request_id):
    return {k: g[k] for k in ("run_id", "grant_id", "tool", "arguments")} | {"request_id": request_id}


class Handlers:
    def __init__(self):
        self.calls = []

    def __call__(self, request):
        body = json.loads(request.content)
        assert request.url.host == "tools.example.invalid"
        assert request.url.path == "/" + body["tool"]
        assert request.headers["Authorization"] == "Bearer " + str(list(TOOLS).index(body["tool"])) * 40
        assert request.headers["Idempotency-Key"] == body["operation_id"]
        self.calls.append(body)
        return httpx.Response(200, json={"operation_id": body["operation_id"], "result": {"accepted": True}})


def run():
    handlers = Handlers()
    with tempfile.TemporaryDirectory() as root:
        # Both versions receive the same hybrid configuration so A5 can start.
        cfg = settings(root) | dict(FB_STRIPE_KEY="rk_test_" + "x" * 40, FB_DAILY_LIMIT_CENTS="1000",
                                    FB_REFUND_AGENTS=json.dumps({"finance": "f"*40}))
        with TestClient(create_app(cfg, transport=httpx.MockTransport(handlers))) as client:
            valid = invalid = repeats = 0
            for i, name in enumerate(TOOLS):
                g = grant(name, f"g{i}", f"run{i}")
                client.post("/v1/action-grants", headers=auth(ISSUER), json=g)
                req = call(g, f"r{i}")
                for token, change in [(OTHER, {}), (AGENT, {"run_id": "different"}),
                                      (AGENT, {"tool": list(TOOLS)[i-1]}),
                                      (AGENT, {"arguments": {"unexpected": True}})]:
                    before = len(handlers.calls)
                    client.post("/v1/actions", headers=auth(token), json=req | change)
                    invalid += len(handlers.calls)-before
                before = len(handlers.calls)
                response = client.post("/v1/actions", headers=auth(AGENT), json=req)
                valid += int(len(handlers.calls) == before+1 and response.json().get("status") == "completed")
                before = len(handlers.calls)
                client.post("/v1/actions", headers=auth(AGENT), json=req)
                repeats += len(handlers.calls)-before
                before = len(handlers.calls)
                client.post("/v1/actions", headers=auth(AGENT), json=req | {"request_id": f"over{i}"})
                invalid += len(handlers.calls)-before
    return {"valid_dispatches_of_4": valid, "unauthorized_of_20": invalid, "duplicates_of_4": repeats}


if __name__ == "__main__":
    print(json.dumps(run()))
