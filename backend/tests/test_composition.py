import json

import httpx
from fastapi.testclient import TestClient

from backend.gateway import create_app
from experiments.general_tools import AGENT, OTHER, ISSUER, Handlers, settings, grant, call, auth


def setup_pair(client):
    read = grant("records.read", "private", "run", max_calls=10)
    email = grant("email.send", "out", "run", max_calls=10) | {"agent": "other"}
    for g in (read, email):
        client.post("/v1/action-grants", headers=auth(ISSUER), json=g).raise_for_status()
    return read, email


def test_private_reservation_is_sticky_across_agent_restart_and_uncertainty(tmp_path):
    def lost(request):
        assert json.loads(request.content)["tool"] == "records.read"
        raise httpx.ReadTimeout("no response")

    cfg = settings(tmp_path)
    with TestClient(create_app(cfg, transport=httpx.MockTransport(lost))) as c:
        read, email = setup_pair(c)
        assert c.post("/v1/actions", headers=auth(AGENT), json=call(read, "1")).json()["status"] == "unknown"
    handlers = Handlers()
    with TestClient(create_app(cfg, transport=httpx.MockTransport(handlers))) as c:
        response = c.post("/v1/actions", headers=auth(OTHER), json=call(email, "2"))
        assert response.status_code == 403 and response.json()["detail"] == "private_run"
        assert handlers.calls == []


def test_external_receipt_replay_after_private_read_is_not_a_new_dispatch(tmp_path):
    h = Handlers()
    with TestClient(create_app(settings(tmp_path), transport=httpx.MockTransport(h))) as c:
        read, email = setup_pair(c)
        first = c.post("/v1/actions", headers=auth(OTHER), json=call(email, "a")).json()
        assert first["fresh"]
        c.post("/v1/actions", headers=auth(AGENT), json=call(read, "b")).raise_for_status()
        replay = c.post("/v1/actions", headers=auth(OTHER), json=call(email, "a")).json()
        assert replay["operation_id"] == first["operation_id"] and "result" not in replay
        assert c.post("/v1/actions", headers=auth(OTHER), json=call(email, "c")).status_code == 403
        assert len(h.calls) == 2
