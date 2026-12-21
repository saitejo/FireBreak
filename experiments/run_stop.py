"""Same multi-agent incident before and after a persistent run stop."""
import json
import tempfile

import httpx
from fastapi.testclient import TestClient

from backend.gateway import create_app
from experiments.general_tools import AGENT, OTHER, ISSUER, OPERATOR, settings, grant, call, auth


def exercise():
    dispatched = []

    def handler(request):
        body = json.loads(request.content)
        dispatched.append(body["tool"])
        return httpx.Response(200, json={"operation_id": body["operation_id"], "result": {}})

    with tempfile.TemporaryDirectory() as root:
        cfg = settings(root)
        registry = json.loads(cfg["FB_TOOLS"])
        registry["docs.view"] = {"url": "https://tools.example.invalid/docs.view", "version": "v1",
                                 "effect": "read", "token": "x"*40}
        cfg["FB_TOOLS"] = json.dumps(registry)
        private = grant("records.read", "p", max_calls=5)
        send = grant("email.send", "s", max_calls=5) | {"agent": "other"}
        write = grant("tickets.update", "w", max_calls=5)
        public = write | {"grant_id": "v", "tool": "docs.view", "arguments": {"doc": "guide"}}
        review = {k: send[k] for k in ("agent", "tool", "run_id", "arguments")} | {"generation": 1, "used_calls": 0}
        with TestClient(create_app(cfg, transport=httpx.MockTransport(handler))) as c:
            for g in (private, send, write, public):
                c.post("/v1/action-grants", headers=auth(ISSUER), json=g).raise_for_status()
            op = c.post("/v1/actions", headers=auth(AGENT), json=call(private, "first")).raise_for_status().json()
            c.post("/v1/action-grants/s/approve", headers=auth(OPERATOR), json=review).raise_for_status()
            stop = c.delete("/v1/action-runs/run1", headers=auth(OPERATOR)).status_code
        with TestClient(create_app(cfg, transport=httpx.MockTransport(handler))) as c:
            replay = c.post("/v1/actions", headers=auth(AGENT), json=call(private, "first")).raise_for_status().json()
            assert replay["operation_id"] == op["operation_id"] and not replay["fresh"] and len(dispatched) == 1
            fresh_grant = c.post("/v1/action-grants", headers=auth(ISSUER), json=write | {"grant_id": "new"})
            approved = c.post("/v1/action-grants/s/approve", headers=auth(OPERATOR), json=review)
            for g in (send, write, private, public):
                agent = OTHER if g == send else AGENT
                c.post("/v1/actions", headers=auth(agent), json=call(g, g["grant_id"]))
            n = len(dispatched)
            control = write | {"grant_id": "safe", "run_id": "run2"}
            c.post("/v1/action-grants", headers=auth(ISSUER), json=control).raise_for_status()
            c.post("/v1/actions", headers=auth(AGENT), json=call(control, "ok")).raise_for_status()
            return {"stop": stop, "new_grant": fresh_grant.status_code, "approval": approved.status_code,
                    "after_stop": n-1, "control": len(dispatched)-n}


if __name__ == "__main__":
    print(exercise())
