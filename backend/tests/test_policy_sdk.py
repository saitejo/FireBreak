import json
import time

import httpx
import pytest

from sdk.actions import ActionIssuerClient, PolicyOperatorClient
from sdk.refunds import GatewayError

TOKEN = "a" * 32


def _grant():
    return dict(
        grant_id="g1", agent="a", run_id="r", tool="tickets.update",
        arguments={"ticket_id": "t1"}, expires_at=int(time.time()) + 300, max_calls=1,
    )


def test_issuer_rule_ids_canonicalized_and_echoed():
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        return httpx.Response(200, json={
            **{k: v for k, v in body.items() if k != "arguments"},
            "rule_ids": json.dumps(body["rule_ids"], separators=(",", ":")),
        })

    with ActionIssuerClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as issuer:
        result = issuer.issue(**_grant(), rule_ids=["r2", "r1", "r2"])
    assert calls[0]["rule_ids"] == ["r1", "r2"]
    assert result["rule_ids"] == ["r1", "r2"]


@pytest.mark.parametrize("bad_rules", [[], ["bad id"], [123], "r1"])
def test_issuer_rejects_invalid_rule_ids(bad_rules):
    def handler(request):
        raise AssertionError("unexpected request")

    with ActionIssuerClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as issuer:
        with pytest.raises(ValueError):
            issuer.issue(**_grant(), rule_ids=bad_rules)


def test_policy_operator_client_routes():
    seen = []

    def handler(request):
        body = json.loads(request.content) if request.content else None
        seen.append((request.method, request.url.path, body))
        if request.method == "GET":
            return httpx.Response(200, json={"workspace": "w", "policy_epoch": 2, "rules": [], "claims": []})
        return httpx.Response(200, json={"ok": True, "policy_epoch": 2})

    with PolicyOperatorClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as op:
        op.create_policy_rule(
            rule_id="r1", incident_id="inc1", source_doc="doc://1",
            approver="alice", session_id="s1", payload={"allow": True},
        )
        listed = op.list_policy_rules()
        op.quarantine_policy_rule("r1")
        op.revoke_policy_rule("r1")
        op.bump_policy_epoch()

    assert listed["policy_epoch"] == 2
    assert [(m, p) for m, p, _ in seen] == [
        ("POST", "/v1/policy/rules"),
        ("GET", "/v1/policy/rules"),
        ("POST", "/v1/policy/rules/r1/quarantine"),
        ("POST", "/v1/policy/rules/r1/revoke"),
        ("POST", "/v1/policy/epoch/bump"),
    ]


def test_policy_operator_client_raises_on_http_error():
    def handler(request):
        return httpx.Response(403, json={"detail": "denied"})

    with PolicyOperatorClient("https://gateway.example", TOKEN, transport=httpx.MockTransport(handler)) as op:
        with pytest.raises(GatewayError):
            op.list_policy_rules()
