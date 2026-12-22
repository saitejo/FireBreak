import json
import time

import httpx
import pytest

from sdk.actions import ActionIssuerClient
from sdk.refunds import GatewayError

TOKEN = "a" * 32
VECTOR = {"external": 2, "private_read": 3, "write": 1}


def grant():
    return dict(grant_id="g", agent="a", run_id="r", tool="email.send", arguments={"recipients": ["a", "b"]},
                expires_at=int(time.time()) + 300, max_calls=1)


def test_compound_wire_and_legacy():
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        result = {k: v for k, v in body.items() if k != "arguments"}
        if "effect_units" not in body:
            result["effect_units"] = None
        return httpx.Response(200, json=result)

    with ActionIssuerClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as issuer:
        legacy = issuer.issue(**grant())
        compound = issuer.issue(**grant(), intent_id="intent", units_per_call=2, effect_units=VECTOR)
    assert "effect_units" not in calls[0] and "effect_units" not in legacy
    assert calls[1]["effect_units"] == compound["effect_units"] == VECTOR
    assert calls[1]["units_per_call"] == 2


@pytest.mark.parametrize("changes", [
    {"effect_units": {}},
    {"effect_units": {"read": 1, "private_read": 1}},
    {"effect_units": {"write": 1, "other": 1}},
    {"effect_units": {"write": True, "read": 1}},
    {"effect_units": {"write": 0, "read": 1}},
    {"effect_units": {"write": 1_000_001, "read": 1}},
    {"effect_units": VECTOR, "units_per_call": 1},
    {"effect_units": VECTOR, "units_per_call": 2, "intent_id": None},
    {"effect_units": VECTOR, "units_per_call": 2, "max_calls": 2},
])
def test_invalid_compound_not_sent(changes):
    def handler(request):
        raise AssertionError("unexpected request")

    with ActionIssuerClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as issuer:
        with pytest.raises(ValueError):
            issuer.issue(**(grant() | {"intent_id": "intent", "units_per_call": 2} | changes))


@pytest.mark.parametrize("echo", [None, {}, VECTOR | {"write": True}, VECTOR | {"external": 3}])
def test_invalid_echo(echo):
    def handler(request):
        body = {k: v for k, v in json.loads(request.content).items() if k != "arguments"}
        return httpx.Response(200, json=body | {"effect_units": echo})

    with ActionIssuerClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as issuer:
        with pytest.raises(GatewayError):
            issuer.issue(**grant(), intent_id="intent", units_per_call=2, effect_units=VECTOR)


def test_legacy_rejects_unexpected_vector():
    def handler(request):
        body = {k: v for k, v in json.loads(request.content).items() if k != "arguments"}
        return httpx.Response(200, json=body | {"effect_units": VECTOR})

    with ActionIssuerClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as issuer:
        with pytest.raises(GatewayError):
            issuer.issue(**grant())
