import json
import time

import httpx
import pytest

from sdk.actions import ActionIssuerClient
from sdk.refunds import GatewayError

TOKEN = "a" * 32


def grant():
    return dict(grant_id="g1", agent="support", run_id="r1", tool="email.send",
                arguments={"template": "receipt"}, expires_at=int(time.time()) + 300, max_calls=1)


def test_intent_and_legacy_wire_contracts():
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        result = {k: v for k, v in body.items() if k != "arguments"}
        if "intent_id" not in body:
            result["intent_id"] = None
        return httpx.Response(200, json=result)

    with ActionIssuerClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as issuer:
        legacy = issuer.issue(**grant())
        linked = issuer.issue(**grant(), intent_id="intent1")
    assert "intent_id" not in calls[0] and "intent_id" not in legacy
    assert calls[1]["intent_id"] == linked["intent_id"] == "intent1"


@pytest.mark.parametrize("intent, calls", [("../bad", 1), ("", 1), (True, 1), ("intent", 2)])
def test_invalid_intent_never_sent(intent, calls):
    def handler(request):
        raise AssertionError("unexpected request")

    with ActionIssuerClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as issuer:
        with pytest.raises(ValueError):
            issuer.issue(**(grant() | {"max_calls": calls}), intent_id=intent)


@pytest.mark.parametrize("echo", [None, "different", True, 1])
def test_intent_requires_exact_echo(echo):
    def handler(request):
        result = {k: v for k, v in json.loads(request.content).items() if k != "arguments"}
        result["intent_id"] = echo
        return httpx.Response(200, json=result)

    with ActionIssuerClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as issuer:
        with pytest.raises(GatewayError):
            issuer.issue(**grant(), intent_id="intent1")


def test_legacy_rejects_unexpected_intent():
    def handler(request):
        result = {k: v for k, v in json.loads(request.content).items() if k != "arguments"}
        return httpx.Response(200, json=result | {"intent_id": "unexpected"})

    with ActionIssuerClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as issuer:
        with pytest.raises(GatewayError):
            issuer.issue(**grant())
