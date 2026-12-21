"""One synthetic side effect, a lost response, verified recovery, then a separate intent."""
import json
import tempfile

import httpx
from fastapi.testclient import TestClient

from backend.gateway import create_app
from experiments.general_tools import AGENT, ISSUER, OPERATOR, Handlers, auth, call, grant, settings


class LostResponse(Handlers):
    def __init__(self):
        super().__init__()
        self.lookups = []
        self.failure = None

    def __call__(self, request):
        if request.method == "GET":
            self.lookups.append(request.url.params["operation_id"])
            assert request.headers["Authorization"] == "Bearer " + "2"*40
            assert request.url.path == "/tickets.update"
            receipt = {"operation_id": self.calls[0]["operation_id"], "tool": "tickets.update", "status": "completed"}
            if self.failure == "unavailable":
                raise httpx.ReadTimeout("unavailable")
            if self.failure == "redirect":
                return httpx.Response(302, headers={"location": "https://elsewhere.invalid/"})
            if self.failure == "oversize":
                return httpx.Response(200, json={**receipt, "extra": "a"*70000})
            if self.failure:
                receipt[self.failure] = "wrong"
            return httpx.Response(200, json=receipt)
        assert request.method == "POST"
        response = super().__call__(request)
        if len(self.calls) == 1:
            raise httpx.ReadTimeout("response lost after committing")
        return response


def run():
    handler = LostResponse()
    with tempfile.TemporaryDirectory() as root:
        with TestClient(create_app(settings(root), transport=httpx.MockTransport(handler))) as c:
            g = grant("tickets.update", "g", max_calls=2)
            c.post("/v1/action-grants", headers=auth(ISSUER), json=g).raise_for_status()
            original = c.post("/v1/actions", headers=auth(AGENT), json=call(g, "first")).json()
            assert original["status"] == "unknown"
            path = "/v1/action-operations/" + original["operation_id"] + "/reconcile"
            response = c.post(path, headers=auth(OPERATOR), json={"tool": g["tool"], "arguments": g["arguments"]})
            before = len(handler.calls)
            replay = c.post("/v1/actions", headers=auth(AGENT), json=call(g, "first")).json()
            assert len(handler.calls) == before
            new = c.post("/v1/actions", headers=auth(AGENT), json=call(g, "second"))
            return {"reconcile_http": response.status_code, "lookup_gets": len(handler.lookups),
                    "writes_through_replay": before, "original_status": replay["status"],
                    "independent_intent_http": new.status_code}


if __name__ == "__main__":
    print(json.dumps(run()))
