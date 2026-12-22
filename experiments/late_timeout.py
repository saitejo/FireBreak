"""Coordinate a late transport timeout after a verified independent receipt."""
import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import httpx
from fastapi.testclient import TestClient

from backend.gateway import create_app
from experiments.general_tools import AGENT, ISSUER, OPERATOR, settings, grant, call, auth


def exercise(verified=True):
    accepted, release = Event(), Event()
    writes = []

    def handler(request):
        if request.method == "POST":
            writes.append(json.loads(request.content)["operation_id"])
            accepted.set()
            assert release.wait(10)
            raise httpx.ReadTimeout("late")
        assert request.method == "GET" and request.url.params["operation_id"] == writes[0]
        return httpx.Response(200 if verified else 404, json={
            "tool": "tickets.update", "operation_id": writes[0], "status": "completed"})

    with tempfile.TemporaryDirectory() as root:
        with TestClient(create_app(settings(root), transport=httpx.MockTransport(handler))) as c:
            g = grant("tickets.update", "g")
            c.post("/v1/action-grants", headers=auth(ISSUER), json=g).raise_for_status()
            with ThreadPoolExecutor(max_workers=1) as pool:
                req = call(g, "late")
                f = pool.submit(c.post, "/v1/actions", headers=auth(AGENT), json=req)
                try:
                    assert accepted.wait(10)
                    lookup = c.post(f"/v1/action-operations/{writes[0]}/reconcile", headers=auth(OPERATOR),
                                    json={"tool": g["tool"], "arguments": g["arguments"]})
                finally:
                    release.set()
                worker = f.result()
            replay = c.post("/v1/actions", headers=auth(AGENT), json=req).raise_for_status().json()
            return {"agent_http": worker.status_code, "status": worker.json().get("status"),
                    "has_result": "result" in worker.json(), "fresh": worker.json().get("fresh"),
                    "lookup": lookup.status_code, "stored": replay["status"], "posts": len(writes)}


if __name__ == "__main__":
    print(exercise(), exercise(False))
