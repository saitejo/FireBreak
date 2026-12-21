import concurrent.futures
import json
import sqlite3
import time
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.gateway import create_app

OPERATOR = "operator-" + "a" * 40
ISSUER = "issuer-" + "b" * 40
AGENT = "agent-" + "c" * 40
OTHER = "other-" + "d" * 40
INBOX = "inbox-" + "e" * 40
KEY = "sk_test_" + "F" * 32


def auth(token):
    return {"Authorization": "Bearer " + token}


class Provider:
    def __init__(self):
        self.calls = []
        self.receipts = {}
        self.charge_override = {}
        self.timeout = False
        self.bad_receipt = False

    def __call__(self, request):
        assert request.url.host == "api.stripe.com"
        self.calls.append((request.method, request.url.path))
        if request.method == "GET" and request.url.path == "/v1/charges/ch_123":
            return httpx.Response(200, json={
                "object": "charge", "id": "ch_123", "currency": "usd",
                "livemode": False, "paid": True, "captured": True, **self.charge_override,
            })
        if request.method == "POST" and request.url.path == "/v1/refunds":
            body = parse_qs(request.content.decode())
            operation = body["metadata[firebreak_operation]"][0]
            assert request.headers["Idempotency-Key"] == "fb_" + operation
            receipt = {"object": "refund", "id": "re_" + operation, "currency": "usd",
                       "charge": body["charge"][0], "amount": int(body["amount"][0]),
                       "metadata": {"firebreak_operation": operation}}
            self.receipts[receipt["id"]] = receipt
            if self.timeout:
                raise httpx.ReadTimeout("synthetic timeout after creation", request=request)
            return httpx.Response(200, json={**receipt, **({"amount": 1} if self.bad_receipt else {})})
        if request.method == "GET" and request.url.path.startswith("/v1/refunds/"):
            receipt = self.receipts.get(request.url.path.split("/")[-1])
            return httpx.Response(200, json=receipt) if receipt else httpx.Response(404)
        raise AssertionError("Unexpected provider request")

    @property
    def posts(self):
        return self.calls.count(("POST", "/v1/refunds"))


@pytest.fixture
def env(tmp_path):
    return {"FB_MODE": "gateway", "FB_WORKSPACE": "workspace",
            "FB_OPERATOR_TOKEN": OPERATOR, "FB_ISSUER_TOKEN": ISSUER,
            "FB_AGENTS": json.dumps({"agent": AGENT, "other": OTHER}),
            "FB_STRIPE_KEY": KEY, "FB_DAILY_LIMIT_CENTS": "1000", "DATA_DIR": str(tmp_path)}


def app_for(env, provider):
    return create_app(env, transport=httpx.MockTransport(provider))


def grant(client):
    return client.post("/v1/grants", headers=auth(ISSUER), json={
        "grant_id": "grant", "agent": "agent", "charge": "ch_123",
        "limit_cents": 1000, "expires_at": int(time.time()) + 3600,
    })


def refund(client, request_id="req", amount=100, token=AGENT):
    return client.post("/v1/refunds", headers=auth(token), json={
        "grant_id": "grant", "request_id": request_id, "amount_cents": amount,
    })


def test_auth_and_agent_binding(env):
    provider = Provider()
    with TestClient(app_for(env, provider)) as client:
        assert client.get("/v1/overview").status_code == 401
        assert client.get("/v1/overview", headers=auth(ISSUER)).status_code == 401
        assert client.get("/v1/overview", headers=auth(AGENT)).status_code == 401
        assert grant(client).status_code == 200
        assert refund(client, token=OPERATOR).status_code == 401
        assert refund(client, token=ISSUER).status_code == 401
        assert refund(client, token=OTHER).status_code == 403
        assert client.delete("/v1/grants/grant", headers=auth(AGENT)).status_code == 401
        assert provider.posts == 0
        assert refund(client).json()["status"] == "submitted"
        assert client.delete("/v1/grants/grant", headers=auth(OPERATOR)).status_code == 200
        assert refund(client, "new").status_code == 403
        assert provider.posts == 1
        assert client.get("/v1/overview", headers=auth(OPERATOR)).headers["cache-control"] == "no-store"


def test_payload_limits_and_strict_validation(env):
    provider = Provider()
    with TestClient(app_for(env, provider)) as client:
        assert grant(client).status_code == 200
        headers = {**auth(AGENT), "Content-Type": "application/json"}
        assert client.post("/v1/refunds", headers=headers, content="x" * 8193).status_code == 413
        for raw in ('{"a":1,"a":2}', '[]', '{"a":NaN}', '{'):
            assert client.post("/v1/refunds", headers=headers, content=raw).status_code == 400
        assert client.post("/v1/refunds", headers=auth(AGENT), content="x").status_code == 415
        for amount in (True, "100", 0, -1, 100_000_000):
            assert refund(client, amount=amount).status_code == 422
        assert client.post("/v1/refunds", headers=auth(AGENT), json={
            "grant_id": "grant", "request_id": "req", "amount_cents": 100, "agent": "other",
        }).status_code == 422
        assert provider.posts == 0


def test_timeout_holds_capacity_and_reconciliation_is_read_only(env):
    provider = Provider()
    provider.timeout = True
    with TestClient(app_for(env, provider)) as client:
        assert grant(client).status_code == 200
        first = refund(client, amount=800).json()
        assert first["status"] == "unknown"
        assert refund(client, amount=800).json() == first
        assert refund(client, "another", 201).status_code == 403
        assert provider.posts == 1
        op = first["operation_id"]
        path = f"/v1/operations/{op}/reconcile"
        assert client.post(path, headers=auth(AGENT), json={"refund_id": "re_bad"}).status_code == 401
        assert client.post(path, headers=auth(OPERATOR), json={"refund_id": "re_bad"}).status_code == 409
        receipt = "re_" + op
        provider.receipts[receipt]["amount"] = 1
        assert client.post(path, headers=auth(OPERATOR), json={"refund_id": receipt}).status_code == 409
        provider.receipts[receipt]["amount"] = 800
        result = client.post(path, headers=auth(OPERATOR), json={"refund_id": receipt})
        assert result.status_code == 200 and result.json()["status"] == "submitted"
        assert provider.posts == 1
        overview = client.get("/v1/overview", headers=auth(OPERATOR)).json()
        assert overview["used_cents"] == 800 and overview["unresolved"] == []


@pytest.mark.parametrize("override", [
    {"currency": "eur"}, {"livemode": True}, {"paid": False},
    {"captured": False}, {"id": "ch_other"}, {"object": "other"},
])
def test_invalid_charge_preflight_releases_without_post(env, override):
    provider = Provider()
    provider.charge_override = override
    with TestClient(app_for(env, provider)) as client:
        assert grant(client).status_code == 200
        assert refund(client).json()["status"] == "declined"
        assert provider.posts == 0
        assert client.get("/v1/overview", headers=auth(OPERATOR)).json()["used_cents"] == 0


def test_unverified_provider_response_holds_capacity(env):
    provider = Provider()
    provider.bad_receipt = True
    with TestClient(app_for(env, provider)) as client:
        assert grant(client).status_code == 200
        assert refund(client).json()["status"] == "unknown"
        assert client.get("/v1/overview", headers=auth(OPERATOR)).json()["used_cents"] == 100
        assert provider.posts == 1


def test_concurrent_retries_and_restart(env):
    provider = Provider()
    with TestClient(app_for(env, provider)) as client:
        assert grant(client).status_code == 200
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: refund(client).json(), range(16)))
        assert len({result["operation_id"] for result in results}) == 1
        assert provider.posts == 1
        operation = results[0]["operation_id"]
        assert refund(client, amount=101).status_code == 409
    with TestClient(app_for(env, provider)) as client:
        replay = refund(client).json()
        assert replay["operation_id"] == operation
        assert replay["status"] == "submitted"
        assert provider.posts == 1


def test_storage_failure_after_provider_does_not_repeat_post(env, monkeypatch):
    provider = Provider()
    app = app_for(env, provider)
    with TestClient(app) as client:
        assert grant(client).status_code == 200
        def fail(*args, **kwargs):
            raise sqlite3.OperationalError("synthetic failure")
        monkeypatch.setattr(app.state.ledger, "finish", fail)
        assert refund(client).status_code == 503
        assert provider.posts == 1
    with TestClient(app_for(env, provider)) as client:
        replay = refund(client).json()
        assert replay["status"] == "pending"
        assert provider.posts == 1
        op = replay["operation_id"]
        response = client.post(f"/v1/operations/{op}/reconcile", headers=auth(OPERATOR),
                               json={"refund_id": "re_" + op})
        assert response.status_code == 200
        assert provider.posts == 1


def test_settings_fail_closed(env):
    for change in ({"FB_STRIPE_KEY": "sk_live_" + "A" * 32},
                   {"FB_DAILY_LIMIT_CENTS": "0"}, {"FB_OPERATOR_TOKEN": ISSUER},
                   {"FB_AGENTS": '{"agent":"short"}'}, {"FB_INBOX_TOKEN": INBOX},
                   {"FB_MODE": "site"}, {"FB_MODE": "invalid"}):
        with pytest.raises((RuntimeError, ValueError)):
            create_app({**env, **change}, transport=httpx.MockTransport(Provider()))


def test_site_inbox_auth_and_delete(tmp_path):
    env = {"FB_MODE": "site", "FB_INBOX_TOKEN": INBOX, "DATA_DIR": str(tmp_path)}
    with TestClient(create_app(env)) as client:
        assert client.get("/v1/overview", headers=auth(OPERATOR)).status_code == 404
        assert client.get("/v1/pilots").status_code == 401
        response = client.post("/v1/pilots", json={"email": "test@example.com",
            "company": "Synthetic", "workflow": "Refund approvals testing"})
        assert response.status_code == 201
        reference = response.json()["reference"]
        assert client.get("/v1/pilots", headers=auth(OPERATOR)).status_code == 401
        rows = client.get("/v1/pilots", headers=auth(INBOX)).json()
        assert rows[0]["reference"] == reference
        assert client.delete("/v1/pilots/" + reference, headers=auth(AGENT)).status_code == 401
        assert client.delete("/v1/pilots/" + reference, headers=auth(INBOX)).status_code == 200
        assert client.get("/v1/pilots", headers=auth(INBOX)).json() == []
        assert client.delete("/v1/pilots/" + reference, headers=auth(INBOX)).status_code == 404


@pytest.mark.parametrize("field,value", [
    ("currency", "eur"), ("charge", "ch_other"), ("amount", True),
    ("object", "charge"), ("metadata", {"firebreak_operation": "different"}),
    ("id", "bad_identifier"),
])
def test_reconciliation_rejects_mismatched_receipt(env, field, value):
    provider = Provider()
    provider.timeout = True
    with TestClient(app_for(env, provider)) as client:
        assert grant(client).status_code == 200
        op = refund(client).json()["operation_id"]
        receipt_id = "re_" + op
        provider.receipts[receipt_id][field] = value
        result = client.post(f"/v1/operations/{op}/reconcile", headers=auth(OPERATOR),
                             json={"refund_id": receipt_id})
        assert result.status_code == 409
        overview = client.get("/v1/overview", headers=auth(OPERATOR)).json()
        assert overview["used_cents"] == 100
        assert overview["unresolved"][0]["status"] == "unknown"
        assert provider.posts == 1


def test_preflight_failure_never_posts(env):
    calls = []

    def unavailable(request):
        calls.append(request.method)
        raise httpx.ConnectTimeout("synthetic", request=request)

    with TestClient(app_for(env, unavailable)) as client:
        assert grant(client).status_code == 200
        assert refund(client).json()["status"] == "declined"
        assert refund(client).json()["status"] == "declined"
        assert calls == ["GET"]
        assert client.get("/v1/overview", headers=auth(OPERATOR)).json()["used_cents"] == 0
