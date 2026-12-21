import concurrent.futures
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend.gateway import create_app
from backend.tests.test_composition import setup_pair
from experiments.action_sequences import exercise
from experiments.general_tools import AGENT, OTHER, ISSUER, OPERATOR, Handlers, settings, call, auth


def approve(client, email, generation=1, used=0, token=OPERATOR, **changes):
    fields = {k: email[k] for k in ("agent", "tool", "run_id", "arguments")}
    body = fields | {"generation": generation, "used_calls": used} | changes
    return client.post("/v1/action-grants/out/approve", headers=auth(token), json=body)


def test_paired_trace():
    assert exercise() == {"unapproved": 0, "separate_run": 1, "internal_write": 1,
                          "reviewed": 1, "replay": 0, "already_consumed": 0, "stale_review": 0}


def test_only_operator_review_of_exact_action_once_under_race(tmp_path):
    h = Handlers()
    with TestClient(create_app(settings(tmp_path), transport=httpx.MockTransport(h))) as c:
        read, email = setup_pair(c)
        c.post("/v1/actions", headers=auth(AGENT), json=call(read, "r")).raise_for_status()
        for token in (AGENT, OTHER, ISSUER):
            assert approve(c, email, token=token).status_code == 401
        for mismatch in ({"arguments": {"recipient": "other"}}, {"run_id": "wrong"},
                         {"agent": "worker"}, {"generation": 2}, {"used": 1}):
            assert approve(c, email, **mismatch).status_code == 403
        expiry = approve(c, email).json()["approved_until"]
        assert approve(c, email).json()["approved_until"] == expiry
        rows = c.get("/v1/overview", headers=auth(OPERATOR)).json()["actions"]["grants"]
        assert next(g for g in rows if g["grant_id"] == "out")["approved_until"] == expiry

        def send(i):
            return c.post("/v1/actions", headers=auth(OTHER), json=call(email, f"m{i}")).status_code

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            codes = list(pool.map(send, range(16)))
        assert codes.count(200) == 1 and codes.count(403) == 15
        assert approve(c, email).status_code == 403
        assert len(h.calls) == 2
        assert approve(c, email, used=1).status_code == 200
        assert send(17) == 200


def test_expired_review_and_revocation(tmp_path):
    h = Handlers()
    with TestClient(create_app(settings(tmp_path), transport=httpx.MockTransport(h))) as c:
        read, email = setup_pair(c)
        c.post("/v1/actions", headers=auth(AGENT), json=call(read, "r")).raise_for_status()
        expires = approve(c, email).json()["approved_until"]
        with patch("backend.actions.time.time", return_value=expires):
            assert c.post("/v1/actions", headers=auth(OTHER), json=call(email, "s")).status_code == 403
            assert approve(c, email).status_code == 403
        c.delete("/v1/action-grants/out", headers=auth(OPERATOR)).raise_for_status()
        assert approve(c, email).status_code == 403
        assert len(h.calls) == 1
