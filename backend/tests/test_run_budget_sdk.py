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


def test_weighted_grant_and_default_wire_format():
    import time

    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        return httpx.Response(200, json={k: v for k, v in body.items() if k != "arguments"})

    common = dict(grant_id="g1", agent="support", run_id="run1", tool="records.read",
                  arguments={"records": ["a", "b"]}, expires_at=int(time.time()) + 300, max_calls=1)
    with ActionIssuerClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as issuer:
        plain = issuer.issue(**common)
        weighted = issuer.issue(**common, units_per_call=2)
        issuer.issue(**common, units_per_call=1)
    assert "units_per_call" not in calls[0] and "units_per_call" not in calls[2]
    assert "units_per_call" not in plain
    assert calls[1]["units_per_call"] == weighted["units_per_call"] == 2


@pytest.mark.parametrize("units", [True, False, 0, -1, 1_000_001, 1.5, "2"])
def test_invalid_weight_not_sent(units):
    import time

    def handler(request):
        raise AssertionError("unexpected request")

    with ActionIssuerClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as issuer:
        with pytest.raises(ValueError):
            issuer.issue(grant_id="g", agent="a", run_id="r", tool="records.read", arguments={},
                         expires_at=int(time.time()) + 300, max_calls=1, units_per_call=units)


@pytest.mark.parametrize("returned", [None, True, 1, 3, "2"])
def test_weighted_grant_requires_exact_response(returned):
    import time

    def handler(request):
        body = {k: v for k, v in json.loads(request.content).items() if k != "arguments"}
        if returned is None:
            body.pop("units_per_call")
        else:
            body["units_per_call"] = returned
        return httpx.Response(200, json=body)

    with ActionIssuerClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as issuer:
        with pytest.raises(GatewayError):
            issuer.issue(grant_id="g", agent="a", run_id="r", tool="records.read", arguments={},
                         expires_at=int(time.time()) + 300, max_calls=1, units_per_call=2)


def test_child_run_contract():
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append((request.url.path, request.headers["authorization"], body))
        return httpx.Response(200, json=body)

    with ActionIssuerClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as issuer:
        child = issuer.create_run("child", LIMITS, parent_run_id="root")
    assert child == {"run_id": "child", "limits": LIMITS, "parent_run_id": "root"}
    assert calls == [("/v1/action-runs", "Bearer " + TOKEN, child)]


@pytest.mark.parametrize("parent", ["child", "", "../root", True, 5])
def test_invalid_parent_not_sent(parent):
    def handler(request):
        raise AssertionError("unexpected request")

    with ActionIssuerClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as issuer:
        with pytest.raises(ValueError):
            issuer.create_run("child", LIMITS, parent_run_id=parent)


@pytest.mark.parametrize("body", [
    {"run_id": "child", "limits": LIMITS},
    {"run_id": "child", "limits": LIMITS, "parent_run_id": "other"},
    {"run_id": "child", "limits": LIMITS, "parent_run_id": None},
    {"run_id": "child", "limits": LIMITS, "parent_run_id": "root", "extra": 1},
])
def test_child_requires_exact_echo(body):
    with ActionIssuerClient("https://gateway.example", TOKEN,
                            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body))) as issuer:
        with pytest.raises(GatewayError):
            issuer.create_run("child", LIMITS, parent_run_id="root")
