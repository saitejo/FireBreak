"""Paired synthetic dispatch counts after missing receipts and during simultaneous work."""
import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import httpx
from fastapi.testclient import TestClient

from backend.gateway import create_app
from experiments.general_tools import AGENT, ISSUER, Handlers, auth, call, grant, settings


def run(effect, outcome):
    with tempfile.TemporaryDirectory() as root:
        handlers, entered, release = Handlers(), Event(), Event()
        cfg = settings(root)
        tools = json.loads(cfg["FB_TOOLS"])
        tools["tickets.update"]["effect"] = effect
        cfg["FB_TOOLS"] = json.dumps(tools)

        def handler(req):
            row = handlers(req)
            if len(handlers.calls) == 1:
                if outcome == "missing":
                    raise httpx.ReadTimeout("lost response")
                if outcome == "held":
                    entered.set()
                    assert release.wait(5)
            return row

        with TestClient(create_app(cfg, transport=httpx.MockTransport(handler))) as client:
            g = grant("tickets.update", "g", max_calls=2)
            client.post("/v1/action-grants", headers=auth(ISSUER), json=g).raise_for_status()

            def attempt(ident):
                return client.post("/v1/actions", headers=auth(AGENT), json=call(g, ident))

            with ThreadPoolExecutor(max_workers=1) as pool:
                first = pool.submit(attempt, "one")
                if outcome == "held":
                    assert entered.wait(5)
                else:
                    first.result().raise_for_status()
                try:
                    second = attempt("two")
                finally:
                    release.set()
                original = first.result().json()
                assert attempt("one").json()["operation_id"] == original["operation_id"]
                return len(handlers.calls), second.status_code


if __name__ == "__main__":
    for mode in ("missing", "held", "success"):
        for effect in ("read", "write", "external"):
            print(mode, effect, run(effect, mode))
