import json

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.gateway import create_app
from experiments.cost_validation import configured, exercise
from experiments.general_tools import AGENT, ISSUER, Handlers, auth, call, grant, settings
from experiments.run_budget import LIMITS


def test_undercharged_batch_denied_and_controls_preserved():
    assert exercise() == {"http": [422, 200, 200, 200], "batches": [3, 1, 1], "recipients": 5}


def test_counted_list_requires_budget_and_strict_members(tmp_path):
    handlers = Handlers()
    with TestClient(create_app(configured(tmp_path), transport=httpx.MockTransport(handlers))) as c:
        g = grant("email.send", "g")
        path = "/v1/action-grants"
        for items in [None, False, {}, [], "abc", [" "], [[]], [False], [{}], [None], ["a", "a"]]:
            args = {"recipients": items}
            resp = c.post(path, headers=auth(ISSUER), json=g | {"arguments": args})
            assert resp.status_code == 422 and resp.json()["detail"] == "invalid_unit_count"
        assert c.post(path, headers=auth(ISSUER), json=g).status_code == 422
        g["arguments"] = {"recipients": ["a"]}
        assert c.post(path, headers=auth(ISSUER), json=g).json()["detail"] == "budget_required"
        assert not handlers.calls
        c.post(path, headers=auth(ISSUER), json=grant("records.read", "other")).raise_for_status()


def test_policy_change_fences_previous_grant(tmp_path):
    handlers = Handlers()
    g = grant("email.send", "g") | {"arguments": {"recipients": ["x"]}}
    with TestClient(create_app(settings(tmp_path), transport=httpx.MockTransport(handlers))) as c:
        c.post("/v1/action-runs", headers=auth(ISSUER), json={"run_id": "run1", "limits": LIMITS}).raise_for_status()
        c.post("/v1/action-grants", headers=auth(ISSUER), json=g).raise_for_status()
    with TestClient(create_app(configured(tmp_path), transport=httpx.MockTransport(handlers))) as c:
        result = c.post("/v1/actions", headers=auth(AGENT), json=call(g, "r"))
        assert result.status_code == 403 and result.json()["detail"] == "grant_mismatch"
        assert not handlers.calls


@pytest.mark.parametrize("field", [None, "", "nested.path", " ", 1, "x"*129])
def test_reject_bad_field_configuration(tmp_path, field):
    cfg = settings(tmp_path)
    tools = json.loads(cfg["FB_TOOLS"])
    tools["email.send"]["unit_field"] = field
    with pytest.raises(RuntimeError):
        create_app(cfg | {"FB_TOOLS": json.dumps(tools)})
