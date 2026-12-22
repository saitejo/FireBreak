import httpx
import pytest
from fastapi.testclient import TestClient

from backend.gateway import create_app
from experiments.general_tools import AGENT, ISSUER, OPERATOR, auth, call, grant, settings
from experiments.action_recovery import LostResponse, run


def test_recover_original_without_resending():
    assert run() == {"reconcile_http": 200, "lookup_gets": 1, "writes_through_replay": 1,
                     "original_status": "completed", "independent_intent_http": 200}


@pytest.mark.parametrize("failure", ["operation_id", "tool", "status", "extra", "unavailable", "oversize", "redirect"])
def test_receipt_failures_never_clear_hold(tmp_path, failure):
    handler = LostResponse()
    handler.failure = failure
    with TestClient(create_app(settings(tmp_path), transport=httpx.MockTransport(handler))) as c:
        g = grant("tickets.update", "g", max_calls=2)
        c.post("/v1/action-grants", headers=auth(ISSUER), json=g).raise_for_status()
        original = c.post("/v1/actions", headers=auth(AGENT), json=call(g, "r")).json()
        path = "/v1/action-operations/" + original["operation_id"] + "/reconcile"
        body = {"tool": g["tool"], "arguments": g["arguments"]}
        for token in (ISSUER, AGENT):
            assert c.post(path, headers=auth(token), json=body).status_code == 401
        for change in ({"tool": "email.send"}, {"arguments": {"ticket": 900}}):
            assert c.post(path, headers=auth(OPERATOR), json=body | change).status_code == 403
        assert not handler.lookups
        assert c.post(path, headers=auth(OPERATOR), json=body).status_code == 409
        assert handler.lookups == [original["operation_id"]]
        assert c.post("/v1/actions", headers=auth(AGENT), json=call(g, "another")).status_code == 403
        assert len(handler.calls) == 1


@pytest.mark.parametrize("verified", [True, False])
def test_delayed_timeout_is_weaker_evidence_than_receipt(verified):
    from experiments.late_timeout import exercise

    state = "completed" if verified else "unknown"
    assert exercise(verified) == {
        "agent_http": 200, "status": state, "has_result": False, "fresh": not verified,
        "lookup": 200 if verified else 409, "stored": state, "posts": 1,
    }
