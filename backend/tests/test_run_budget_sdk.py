import json

import httpx
import pytest

from sdk.actions import ActionIssuerClient
from sdk.refunds import GatewayError

TOKEN = "a" * 32
LIMITS = {"read": 10, "private_read": 3, "write": 2, "external": 0}


def test_create_run_contract():
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append((request.url.path, request.headers["authorization"], body))
        return httpx.Response(200, json=body)

    with ActionIssuerClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as issuer:
        result = issuer.create_run("run1", LIMITS)
    assert result == {"run_id": "run1", "limits": LIMITS}
    assert calls == [("/v1/action-runs", "Bearer " + TOKEN, result)]


@pytest.mark.parametrize("limits", [
    {}, LIMITS | {"extra": 1}, LIMITS | {"read": True}, LIMITS | {"read": -1},
    LIMITS | {"write": 1_000_001}, LIMITS | {"external": 1.0},
])
def test_invalid_limits_not_sent(limits):
    def handler(request):
        raise AssertionError("unexpected request")

    with ActionIssuerClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as issuer:
        with pytest.raises(ValueError):
            issuer.create_run("run1", limits)


@pytest.mark.parametrize("body", [
    {"run_id": "wrong", "limits": LIMITS},
    {"run_id": "run1", "limits": LIMITS | {"external": False}},
    {"run_id": "run1", "limits": LIMITS | {"write": 3}},
    {"run_id": "run1", "limits": LIMITS, "extra": 1},
    {"run_id": "run1", "limits": {}},
])
def test_mismatched_response_rejected(body):
    with ActionIssuerClient("https://gateway.example", TOKEN,
                            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body))) as issuer:
        with pytest.raises(GatewayError):
            issuer.create_run("run1", LIMITS)


def test_no_redirect_or_retry():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(302, headers={"location": "https://other.example"}, text=TOKEN)

    with ActionIssuerClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as issuer:
        with pytest.raises(GatewayError) as exc:
            issuer.create_run("run1", LIMITS)
    assert len(calls) == 1
    assert TOKEN not in str(exc.value)
