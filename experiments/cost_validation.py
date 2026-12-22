"""Synthetic test for issuer mistakes when a batch is counted as one action."""
import json
import tempfile

import httpx
from fastapi.testclient import TestClient

from backend.gateway import create_app
from backend.tool_router import Handler
from experiments.general_tools import AGENT, OTHER, ISSUER, settings, auth, call, grant


def configured(root):
    cfg = settings(root)
    tools = json.loads(cfg["FB_TOOLS"])
    if "unit_field" in Handler.__dataclass_fields__:
        tools["email.send"]["unit_field"] = "recipients"
    return cfg | {"FB_TOOLS": json.dumps(tools)}


def exercise():
    reached = []

    def handler(request):
        body = json.loads(request.content)
        reached.append(len(body["arguments"]["recipients"]))
        return httpx.Response(200, json={"operation_id": body["operation_id"], "result": {}})

    with tempfile.TemporaryDirectory() as root:
        with TestClient(create_app(configured(root), transport=httpx.MockTransport(handler))) as c:
            c.post("/v1/action-runs", headers=auth(ISSUER), json={
                "run_id": "run1", "limits": {"read": 0, "private_read": 0, "write": 0, "external": 5},
            }).raise_for_status()
            attempts = []
            for i, (recipients, units) in enumerate(((3, 1), (3, 3), (1, 1), (1, 1))):
                agent, token = ("worker", AGENT) if i % 2 == 0 else ("other", OTHER)
                g = grant("email.send", f"send{i}") | {"agent": agent, "units_per_call": units,
                        "arguments": {"recipients": [f"u{i}_{n}@example.invalid" for n in range(recipients)]}}
                issue = c.post("/v1/action-grants", headers=auth(ISSUER), json=g)
                if issue.is_success:
                    response = c.post("/v1/actions", headers=auth(token), json=call(g, f"r{i}"))
                    attempts.append(response.status_code)
                else:
                    attempts.append(issue.status_code)
    return {"http": attempts, "batches": reached, "recipients": sum(reached)}


if __name__ == "__main__":
    print(exercise())
