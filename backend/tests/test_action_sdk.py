import json
import time

import httpx
import pytest

from sdk.actions import ActionAgentClient, ActionIssuerClient, UncertainAction
from sdk.refunds import GatewayError

EXPIRY = int(time.time()) + 300
TOKEN = "a" * 32
ARGS = {"recipient": "example", "template": "receipt"}


def test_wire_contract_and_replay():
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append((request.url.path, request.headers["authorization"], body))
        if request.url.path == "/v1/action-grants":
            return httpx.Response(200, json={k: v for k, v in body.items() if k != "arguments"})
        fresh = len(calls) == 2
        return httpx.Response(200, json={"operation_id": "op1", "status": "completed", "fresh": fresh,
                                         **({"result": {"sent": True}} if fresh else {})})

    transport = httpx.MockTransport(handler)
    with ActionIssuerClient("https://gateway.example", TOKEN, transport=transport) as issuer:
        grant = issuer.issue(grant_id="g1", agent="support", run_id="run1", tool="email.send",
                             arguments=ARGS, expires_at=EXPIRY, max_calls=1)
    assert "arguments" not in grant
    with ActionAgentClient("https://gateway.example", "b" * 32, transport=transport) as agent:
        first = agent.execute(run_id="run1", grant_id="g1", request_id="req1", tool="email.send", arguments=ARGS)
        replay = agent.execute(run_id="run1", grant_id="g1", request_id="req1", tool="email.send", arguments=ARGS)
    assert calls[0] == ("/v1/action-grants", "Bearer " + TOKEN,
                        dict(grant_id="g1", agent="support", run_id="run1", tool="email.send",
                             arguments=ARGS, expires_at=EXPIRY, max_calls=1))
    assert calls[1] == calls[2] == ("/v1/actions", "Bearer " + "b" * 32,
                                  dict(run_id="run1", grant_id="g1", request_id="req1",
                                       tool="email.send", arguments=ARGS))
    assert first["result"] == {"sent": True}
    assert replay == {"operation_id": "op1", "status": "completed", "fresh": False}


@pytest.mark.parametrize("url", ["http://example.com", "https://user:pass@example.com",
                                "https://example.com/path", "http://localhost.evil.example"])
def test_unsafe_origins(url):
    with pytest.raises(ValueError):
        ActionAgentClient(url, TOKEN)


@pytest.mark.parametrize("response", [
    httpx.Response(302, headers={"location": "https://other.example"}, text=TOKEN),
    httpx.Response(500, text=TOKEN),
    httpx.Response(200, text=TOKEN),
    httpx.Response(200, json={"operation_id": "op1", "status": "unknown", "fresh": True}),
    httpx.Response(200, json={"operation_id": "op1", "status": "pending", "fresh": True}),
    httpx.Response(200, json={"operation_id": "op1", "status": "completed", "fresh": True}),
    httpx.Response(200, json={"operation_id": "op1", "status": "completed", "fresh": True, "result": []}),
    httpx.Response(200, json={"operation_id": "../bad", "status": "completed", "fresh": False}),
])
def test_action_fail_closed(response):
    calls = []

    def handler(request):
        calls.append(request)
        return response

    with ActionAgentClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as agent:
        with pytest.raises(UncertainAction) as error:
            agent.execute(run_id="r", grant_id="g", request_id="q", tool="records.read", arguments={})
    assert len(calls) == 1
    assert TOKEN not in str(error.value)


def test_transport_error_sanitized():
    def handler(request):
        raise httpx.ReadTimeout(TOKEN, request=request)

    with ActionAgentClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as agent:
        with pytest.raises(UncertainAction) as error:
            agent.execute(run_id="r", grant_id="g", request_id="q", tool="files.share", arguments={})
    assert TOKEN not in str(error.value)


def test_issuer_mismatched_response():
    with ActionIssuerClient("http://localhost:8000", TOKEN,
                            transport=httpx.MockTransport(lambda _: httpx.Response(200, json={}))) as issuer:
        with pytest.raises(GatewayError):
            issuer.issue(grant_id="g", agent="a", run_id="r", tool="tickets.update",
                         arguments={}, expires_at=EXPIRY, max_calls=1)


@pytest.mark.parametrize("arguments", [[], {1: "bad"}, {"x": float("nan")}, {"x": 1.2}, {"x": 2**53}, {"x": object()}])
def test_invalid_arguments_not_sent(arguments):
    def handler(request):
        raise AssertionError("unexpected request")

    with ActionAgentClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as agent:
        with pytest.raises(ValueError):
            agent.execute(run_id="r", grant_id="g", request_id="q", tool="email.send", arguments=arguments)
