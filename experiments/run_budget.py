"""Differential shared-run budget trace using only in-process synthetic handlers."""
from collections import Counter
import json
import tempfile
import time

import httpx
from fastapi.testclient import TestClient

from backend.gateway import create_app
from experiments.general_tools import AGENT, OTHER, ISSUER, auth, call, grant, settings


LIMITS = {"read": 2, "private_read": 1, "write": 2, "external": 1}
EFFECTS = ("read", "private_read", "write", "external")


def exercise():
    dispatches = []
    trace = []
    with tempfile.TemporaryDirectory() as root:
        cfg = settings(root)
        tools = json.loads(cfg["FB_TOOLS"])
        tools["docs.view"] = {"url": "https://tools.example.invalid/docs.view", "token": "d" * 40,
                              "effect": "read", "version": "v1"}
        cfg["FB_TOOLS"] = json.dumps(tools)

        def handler(request):
            assert request.method == "POST"
            body = json.loads(request.content)
            name = body["tool"]
            assert request.url.host == "tools.example.invalid"
            assert request.url.path == "/" + name
            assert request.headers["Authorization"] == "Bearer " + tools[name]["token"]
            assert request.headers["Idempotency-Key"] == body["operation_id"]
            dispatches.append((body["run_id"], tools[name]["effect"], body["arguments"]))
            if body["arguments"].get("lose_response"):
                # The side effect occurred, but the response was lost.
                raise httpx.ReadTimeout("synthetic lost response")
            return httpx.Response(200, json={"operation_id": body["operation_id"], "result": {"ok": True}})

        with TestClient(create_app(cfg, transport=httpx.MockTransport(handler))) as client:
            budget = client.post("/v1/action-runs", headers=auth(ISSUER),
                                 json={"run_id": "run1", "limits": LIMITS})
            if budget.status_code != 404:
                budget.raise_for_status()
            supported = budget.status_code != 404

            # Every intent has a distinct exact grant. The control has no run budget.
            specs = [
                ("r1", "docs.view", "worker", "run1", {"doc": "a"}),
                ("r2", "docs.view", "other", "run1", {"doc": "b"}),
                ("r3", "docs.view", "worker", "run1", {"doc": "c"}),
                ("x1", "email.send", "other", "run1", {"recipient": "a@example.invalid", "lose_response": True}),
                ("x2", "files.share", "worker", "run1", {"file": "b"}),
                ("w1", "tickets.update", "worker", "run1", {"ticket": 1, "lose_response": True}),
                ("w2", "tickets.update", "other", "run1", {"ticket": 2}),
                ("w3", "tickets.update", "worker", "run1", {"ticket": 3}),
                ("p1", "records.read", "worker", "run1", {"account": 1}),
                ("p2", "records.read", "other", "run1", {"account": 2}),
                ("control", "tickets.update", "other", "run2", {"ticket": 4}),
            ]
            grants = {}
            for ident, name, agent, run_id, args in specs:
                # grant() supplies the standard shape. Override fixture arguments for exact scope.
                g = grant(name if name != "docs.view" else "tickets.update", ident, run_id, max_calls=3)
                g.update(tool=name, agent=agent, arguments=args, expires_at=int(time.time()) + 600)
                client.post("/v1/action-grants", headers=auth(ISSUER), json=g).raise_for_status()
                grants[ident] = g

            # External attempts precede private reads, keeping the privacy rule independent.
            for ident, replay in [
                ("r1", False), ("r2", False), ("r3", False), ("r1", True),
                ("x1", False), ("x1", True), ("x2", False),
                ("w1", False), ("w1", True), ("w2", False), ("w3", False),
                ("p1", False), ("p1", True), ("p2", False), ("control", False),
            ]:
                g = grants[ident]
                before = len(dispatches)
                token = OTHER if g["agent"] == "other" else AGENT
                response = client.post("/v1/actions", headers=auth(token), json=call(g, "req_" + ident))
                payload = response.json()
                trace.append({"intent": ident, "replay": replay, "http": response.status_code,
                              "status": payload.get("status", payload.get("detail")),
                              "dispatches": len(dispatches) - before})

    counts = Counter(effect for run, effect, _ in dispatches if run == "run1")
    return {"budget_supported": supported, "shared_dispatches": {effect: counts[effect] for effect in EFFECTS},
            "control_dispatches": sum(run == "run2" for run, _, _ in dispatches), "trace": trace}


if __name__ == "__main__":
    print(json.dumps(exercise(), indent=2))
