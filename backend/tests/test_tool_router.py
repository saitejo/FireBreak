import concurrent.futures
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.gateway import create_app
from experiments.general_tools import AGENT, ISSUER, OPERATOR, Handlers, auth, call, grant, run, settings


def test_paired_execution():
    assert run() == {"valid_dispatches_of_4": 4, "unauthorized_of_20": 0, "duplicates_of_4": 0}


def test_general_only_isolated_and_retry(tmp_path):
    cfg, handlers = settings(tmp_path), Handlers()
    g = grant("tickets.update", "write")
    post = call(g, "same")
    with TestClient(create_app(cfg, transport=httpx.MockTransport(handlers))) as c:
        assert c.get("/ready").status_code == 200
        assert c.post("/v1/refunds", json={}).status_code == 404
        assert c.post("/v1/pilots", json={}).status_code == 404
        assert c.get("/v1/overview", headers=auth(AGENT)).status_code == 401
        assert c.post("/v1/action-grants", headers=auth(AGENT), json=g).status_code == 401
        assert c.post("/v1/action-grants", headers=auth(ISSUER), json=g).status_code == 200
        assert c.post("/v1/actions", headers=auth(ISSUER), json=post).status_code == 401
        assert c.post("/v1/actions", headers=auth(AGENT), json=post | {"tool": "other"}).status_code == 403
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            rows = list(pool.map(lambda _: c.post("/v1/actions", headers=auth(AGENT), json=post).json(), range(20)))
        assert len(handlers.calls) == 1
        assert sum(r["fresh"] for r in rows) == sum("result" in r for r in rows) == 1
        assert len({r["operation_id"] for r in rows}) == 1
        assert c.delete("/v1/action-grants/write", headers=auth(AGENT)).status_code == 401
        assert c.delete("/v1/action-grants/write", headers=auth(OPERATOR)).status_code == 200
        report = c.get("/v1/overview", headers=auth(OPERATOR))
        assert report.json()["actions"]["grants"][0]["used_calls"] == 1
        assert report.json()["actions"]["tools"][0]["url"].startswith("https://tools.example.invalid/")
        assert all(key not in report.text for key in ("binding", "arguments", "token", AGENT, "fields"))
    with TestClient(create_app(cfg, transport=httpx.MockTransport(handlers))) as c:
        assert c.post("/v1/actions", headers=auth(AGENT), json=post).json()["fresh"] is False
        assert len(handlers.calls) == 1


@pytest.mark.parametrize("what", ["timeout", "redirect", "wrong_receipt", "double", "large", "no_content", "invalid_result"])
def test_uncertain_outcome_never_repeated(tmp_path, what):
    calls = []

    def malformed(request):
        calls.append(request)
        if what == "timeout":
            raise httpx.ReadTimeout("lost receipt", request=request)
        if what == "redirect":
            return httpx.Response(307, headers={"location": "https://other.example.invalid"})
        if what == "wrong_receipt":
            return httpx.Response(200, json={"operation_id": "wrong", "result": {}})
        if what == "no_content":
            return httpx.Response(204)
        op = request.headers["Idempotency-Key"]
        if what == "double":
            return httpx.Response(200, headers={"content-type": "application/json"},
                                  content='{"operation_id":"' + op + '","result":{},"result":{}}')
        result = {"text": "a"*65536} if what == "large" else {"confidence": 1.5}
        return httpx.Response(200, json={"operation_id": op, "result": result})

    with TestClient(create_app(settings(tmp_path), transport=httpx.MockTransport(malformed))) as c:
        g = grant("files.share", "g")
        c.post("/v1/action-grants", headers=auth(ISSUER), json=g).raise_for_status()
        for _ in range(2):
            response = c.post("/v1/actions", headers=auth(AGENT), json=call(g, "r")).json()
            assert response["status"] == "unknown" and "result" not in response
        assert len(calls) == 1
        assert c.post("/v1/actions", headers=auth(AGENT), json=call(g, "new")).status_code == 403
        assert len(c.get("/v1/overview", headers=auth(OPERATOR)).json()["actions"]["unresolved"]) == 1


@pytest.mark.parametrize("field,value", [("url", "http://example.invalid"), ("url", "https://u@host.invalid"),
                                         ("url", "https://host.invalid/path?q=secret"), ("effect", "anything"),
                                         ("version", ""), ("token", ISSUER)])
def test_bad_config(tmp_path, field, value):
    cfg = settings(tmp_path)
    tools = json.loads(cfg["FB_TOOLS"])
    tools["records.read"][field] = value
    with pytest.raises(RuntimeError):
        create_app(cfg | {"FB_TOOLS": json.dumps(tools)})
    with pytest.raises(RuntimeError):
        create_app({"FB_MODE": "site", "FB_TOOLS": cfg["FB_TOOLS"]})


def test_restart_retarget_and_precision(tmp_path):
    cfg, handlers = settings(tmp_path), Handlers()
    g = grant("email.send", "g")
    with TestClient(create_app(cfg, transport=httpx.MockTransport(handlers))) as c:
        for invalid in (2**53, 0.1, [[[[[[[[[[[[[[[[[]]]]]]]]]]]]]]]]]):
            bad = g | {"arguments": {"amount": invalid}}
            assert c.post("/v1/action-grants", headers=auth(ISSUER), json=bad).status_code == 422
        c.post("/v1/action-grants", headers=auth(ISSUER), json=g).raise_for_status()
    tools = json.loads(cfg["FB_TOOLS"])
    tools["email.send"]["url"] = "https://new.example.invalid/"
    with TestClient(create_app(cfg | {"FB_TOOLS": json.dumps(tools)}, transport=httpx.MockTransport(handlers))) as c:
        assert c.post("/v1/actions", headers=auth(AGENT), json=call(g, "r")).status_code == 403
        assert not handlers.calls
