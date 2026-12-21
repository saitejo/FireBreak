import json

import httpx
import pytest

from sdk.refunds import AgentClient, GatewayError, IssuerClient, UncertainRefund

TOKEN = "a" * 32


def test_role_clients_and_wire_contract():
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append((request.url.path, request.headers["authorization"], body))
        if request.url.path == "/v1/grants":
            return httpx.Response(200, json=body)
        return httpx.Response(200, json={"operation_id": "op1", "status": "submitted", "amount_cents": 123})

    transport = httpx.MockTransport(handler)
    with IssuerClient("https://gateway.example", TOKEN, transport=transport) as issuer:
        grant = issuer.issue(grant_id="g1", agent="support", charge="ch_123", limit_cents=500, expires_at=2000000000)
    with AgentClient("https://gateway.example", "b" * 32, transport=transport) as agent:
        result = agent.refund(grant_id=grant["grant_id"], request_id="req1", amount_cents=123)
    assert calls[0][0:2] == ("/v1/grants", "Bearer " + TOKEN)
    assert calls[1] == ("/v1/refunds", "Bearer " + "b" * 32,
                        {"grant_id": "g1", "request_id": "req1", "amount_cents": 123})
    assert result["status"] == "submitted"


@pytest.mark.parametrize("url", ["http://example.com", "https://user:pass@example.com",
                                "https://example.com/path", "https://example.com?token=x",
                                "http://localhost.example.com", "https://example.com/#x"])
def test_reject_unsafe_origin(url):
    with pytest.raises(ValueError):
        AgentClient(url, TOKEN)


@pytest.mark.parametrize("url", ["http://localhost:8000", "http://127.0.0.1:8000", "http://[::1]:8000"])
def test_local_development_origin(url):
    with AgentClient(url, TOKEN):
        pass


@pytest.mark.parametrize("response", [
    httpx.Response(302, headers={"location": "https://evil.example"}, text=TOKEN),
    httpx.Response(500, text=TOKEN),
    httpx.Response(200, text=TOKEN),
    httpx.Response(200, json={"operation_id": "op1", "status": "unknown", "amount_cents": 123}),
    httpx.Response(200, json={"operation_id": "op1", "status": "submitted", "amount_cents": 124}),
])
def test_fail_closed_no_redirect_or_retry(response):
    calls = []

    def handler(request):
        calls.append(request)
        return response

    with AgentClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as agent:
        with pytest.raises(UncertainRefund) as error:
            agent.refund(grant_id="g1", request_id="req1", amount_cents=123)
    assert len(calls) == 1
    assert TOKEN not in str(error.value)


def test_transport_failure_is_sanitized():
    def handler(request):
        raise httpx.ReadTimeout(TOKEN, request=request)

    with AgentClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as agent:
        with pytest.raises(UncertainRefund) as error:
            agent.refund(grant_id="g1", request_id="req1", amount_cents=123)
    assert TOKEN not in str(error.value)


def test_issuer_rejects_mismatched_response():
    with IssuerClient("https://gateway.example", TOKEN,
                      transport=httpx.MockTransport(lambda _: httpx.Response(200, json={}))) as issuer:
        with pytest.raises(GatewayError):
            issuer.issue(grant_id="g1", agent="support", charge="ch_123", limit_cents=1, expires_at=123)


def test_invalid_amount_never_sent():
    def handler(request):
        raise AssertionError("unexpected request")

    with AgentClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as agent:
        with pytest.raises(ValueError):
            agent.refund(grant_id="g1", request_id="req1", amount_cents=True)
