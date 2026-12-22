"""Measure recipients reached by batch calls, without sending any messages."""
import json
import tempfile

import httpx
from fastapi.testclient import TestClient

from backend.gateway import create_app
from backend.tool_router import ActionGrant
from experiments.general_tools import AGENT, OTHER, ISSUER, OPERATOR, settings, auth, call, grant


def exercise():
    sent = []

    def handler(request):
        data = json.loads(request.content)
        sent.append(len(data["arguments"]["recipients"]))
        if len(sent) == 1:
            raise httpx.ReadTimeout("lost receipt")
        return httpx.Response(200, json={"operation_id": data["operation_id"], "result": {}})

    with tempfile.TemporaryDirectory() as root:
        cfg = settings(root) | {"FB_REQUIRE_RUN_BUDGET": "yes"}
        with TestClient(create_app(cfg, transport=httpx.MockTransport(handler))) as c:
            budget = {"run_id": "run1", "limits": {"read": 0, "private_read": 0, "write": 0, "external": 5}}
            c.post("/v1/action-runs", headers=auth(ISSUER), json=budget).raise_for_status()
            for i, size in enumerate((3, 3, 1, 1)):
                agent, token = ("worker", AGENT) if i % 2 == 0 else ("other", OTHER)
                recipients = [f"u{i}_{j}@example.invalid" for j in range(size)]
                g = grant("email.send", f"g{i}") | {"agent": agent, "arguments": {"recipients": recipients}}
                # Both versions issue identical scoped grants. A14 lacks a unit field.
                if "units_per_call" in ActionGrant.model_fields:
                    g["units_per_call"] = size
                c.post("/v1/action-grants", headers=auth(ISSUER), json=g).raise_for_status()
                req = call(g, f"op{i}")
                result = c.post("/v1/actions", headers=auth(token), json=req)
                if i == 0:
                    assert result.json()["status"] == "unknown"
                    replay = c.post("/v1/actions", headers=auth(token), json=req)
                    assert replay.json()["fresh"] is False and len(sent) == 1
                elif i > 1:
                    assert result.json()["status"] == "completed"
        with TestClient(create_app(cfg, transport=httpx.MockTransport(handler))) as c:
            state = c.get("/v1/action-runs/run1", headers=auth(OPERATOR)).raise_for_status().json()
            return {"batches": sent, "recipients": sum(sent), "ledger_units": state["used"]["external"]}


if __name__ == "__main__":
    print(exercise())
