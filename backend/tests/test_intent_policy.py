import json
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.actions import ActionLedger
from backend.gateway import create_app
from experiments.general_tools import AGENT, ISSUER, OPERATOR, OTHER, auth, call, grant, settings
from experiments.intent_trace import Handler, LIMITS

GRANTS = "/v1/action-grants"


def client(cfg, h):
    return TestClient(create_app(cfg, transport=httpx.MockTransport(h)))


def issue(c, g):
    return c.post(GRANTS, headers=auth(ISSUER), json=g)


def execute(c, g, request, token=AGENT):
    return c.post("/v1/actions", headers=auth(token), json=call(g, request))


def test_strict_migration_replay_and_explicit_scope(tmp_path):
    cfg = settings(tmp_path)
    h = Handler()
    legacy = grant("tickets.update", "old", max_calls=3)
    with client(cfg, h) as c:
        issue(c, legacy).raise_for_status()
        op = execute(c, legacy, "first").raise_for_status().json()
    with pytest.raises(RuntimeError):
        create_app(cfg | {"FB_REQUIRE_ACTION_INTENT": "true"})
    with client(cfg | {"FB_REQUIRE_ACTION_INTENT": "yes"}, h) as c:
        assert execute(c, legacy, "first").json() == {
            "operation_id": op["operation_id"], "status": "completed", "fresh": False}
        assert execute(c, legacy, "second").json()["detail"] == "intent_required"
        assert issue(c, grant("email.send", "unlinked")).json()["detail"] == "intent_required"
        private = grant("records.read", "private")
        issue(c, private).raise_for_status()
        assert execute(c, private, "read").raise_for_status().json()["fresh"]
        assert issue(c, private | {"grant_id": "bad", "intent_id": "intent"}).json()["detail"] == "invalid_intent"
        g = grant("tickets.update", "new") | {"intent_id": "intent"}
        assert issue(c, g | {"max_calls": 2}).json()["detail"] == "invalid_intent"
        for value in [None, 1, False, "", "x"*129, "bad space"]:
            assert issue(c, g | {"intent_id": value}).status_code == 422
        assert issue(c, g).raise_for_status().json()["intent_id"] == "intent"
        assert c.post("/v1/actions", headers=auth(AGENT),
                      json=call(g, "spoof") | {"intent_id": "override"}).status_code == 422
        assert len(h.posts) == 2


def test_failed_lookup_preserves_consumption_and_other_agent_receives_no_receipt(tmp_path):
    h = Handler()
    h.lose_next = True
    a = grant("tickets.update", "a") | {"intent_id": "same"}
    b = a | {"grant_id": "b", "agent": "other"}
    with client(settings(tmp_path), h) as c:
        for g in (a, b):
            issue(c, g).raise_for_status()
        lost = execute(c, a, "same_request").json()
        assert lost["status"] == "unknown"
        h.receipts.clear()
        lookup = c.post(f"/v1/action-operations/{lost['operation_id']}/reconcile", headers=auth(OPERATOR),
                        json={"tool": a["tool"], "arguments": a["arguments"]})
        assert lookup.status_code == 409
        c.delete(GRANTS + "/a", headers=auth(OPERATOR)).raise_for_status()
        assert execute(c, b, "same_request", OTHER).json() == {"detail": "intent_consumed"}
        assert issue(c, b | {"grant_id": "c"}).json() == {"detail": "intent_consumed"}
        assert issue(c, b).is_success
        assert execute(c, a, "same_request").json()["operation_id"] == lost["operation_id"]
        overview = c.get("/v1/overview", headers=auth(OPERATOR)).json()["actions"]
        assert [row["intent_status"] for row in overview["grants"]] == ["unknown"] * 2
        assert len(overview["unresolved"]) == len(h.posts) == 1


def test_intent_conflicts_and_handler_rotation(tmp_path):
    cfg = settings(tmp_path)
    original = grant("tickets.update", "original") | {"intent_id": "business"}
    second = original | {"grant_id": "other"}
    h = Handler()
    with client(cfg, h) as c:
        c.post("/v1/action-runs", headers=auth(ISSUER), json={"run_id": "run1", "limits": LIMITS}).raise_for_status()
        issue(c, original).raise_for_status()
        for different in [{"arguments": {"ticket": 2}}, {"tool": "email.send"}, {"units_per_call": 2}]:
            assert issue(c, second | different).json()["detail"] == "intent_conflict"
        assert issue(c, original | {"intent_id": "new"}).json()["detail"] == "grant_conflict"
    for update in [{"version": "v2"}, {"url": "https://tools.example.invalid/elsewhere"}, {"effect": "external"}]:
        tools = json.loads(cfg["FB_TOOLS"])
        tools["tickets.update"].update(update)
        with client(cfg | {"FB_TOOLS": json.dumps(tools)}, h) as c:
            assert issue(c, second).json()["detail"] == "intent_conflict"
    tools = json.loads(cfg["FB_TOOLS"])
    tools["tickets.update"]["token"] = "z9"*24
    with client(cfg | {"FB_TOOLS": json.dumps(tools)}, h) as c:
        issue(c, second).raise_for_status()
        assert execute(c, second, "r").is_success
        assert execute(c, original, "another").json()["detail"] == "intent_consumed"


@pytest.mark.parametrize("change", [
    "UPDATE action_operations SET intent_id=NULL",
    "UPDATE action_grants SET binding='x' WHERE grant_id='b'",
    "UPDATE action_grants SET max_calls=2 WHERE grant_id='a'",
    "UPDATE action_grants SET intent_effect='external' WHERE grant_id='a'",
])
def test_startup_refuses_broken_intent_history(tmp_path, change):
    g = grant("tickets.update", "a") | {"intent_id": "one"}
    with client(settings(tmp_path), Handler()) as c:
        issue(c, g).raise_for_status()
        issue(c, g | {"grant_id": "b"}).raise_for_status()
        execute(c, g, "r").raise_for_status()
    with sqlite3.connect(tmp_path / "actions.db") as db:
        db.execute(change)
    with pytest.raises(sqlite3.DatabaseError, match="inconsistent action intent"):
        ActionLedger(tmp_path / "actions.db")


def test_strict_policy_applies_to_existing_and_restarted_permissive_workers(tmp_path):
    cfg = settings(tmp_path)
    h = Handler()
    g = grant("tickets.update", "old")
    with client(cfg, h) as before:
        issue(before, g).raise_for_status()
        with client(cfg | {"FB_REQUIRE_ACTION_INTENT": "yes"}, h) as strict:
            assert issue(strict, g).json()["detail"] == "intent_required"
            assert execute(before, g, "r").json()["detail"] == "intent_required"
    with client(cfg, h) as restarted:
        assert issue(restarted, g | {"grant_id": "new"}).json()["detail"] == "intent_required"
        assert execute(restarted, g, "r").json()["detail"] == "intent_required"
        assert not h.posts
        new = g | {"grant_id": "keyed", "intent_id": "business"}
        issue(restarted, new).raise_for_status()
        assert execute(restarted, new, "authorized").is_success
