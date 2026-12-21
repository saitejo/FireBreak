import concurrent.futures
import json
import time
from unittest.mock import patch

import pytest

from backend.actions import ActionLedger
from backend.ledger import Denied

BINDING = "a" * 64
OTHER_BINDING = "b" * 64


@pytest.fixture
def setup(tmp_path):
    path = str(tmp_path / "actions.db")
    ledger = ActionLedger(path)
    expiry = int(time.time()) + 3600
    ledger.issue("ws", "grant", "agent", "run", "send_email", BINDING, expiry, 3)
    return ledger, path, expiry


def denied(reason, fn, *args):
    with pytest.raises(Denied) as caught:
        fn(*args)
    assert caught.value.reason == reason


def reserve(ledger, request="req"):
    return ledger.reserve("ws", "agent", "run", "grant", request, "send_email", BINDING)


def test_immutable_grants_and_no_binding_in_overview(setup):
    ledger, _, expiry = setup
    same = ledger.issue("ws", "grant", "agent", "run", "send_email", BINDING, expiry, 3)
    assert same["used_calls"] == 0
    assert "binding" not in same
    denied("grant_conflict", ledger.issue, "ws", "grant", "agent", "run",
           "send_email", OTHER_BINDING, expiry, 3)
    denied("grant_conflict", ledger.issue, "ws", "grant", "agent", "run",
           "send_email", BINDING, expiry, 4)
    reserve(ledger)
    overview = ledger.overview("ws")
    assert overview["grants"][0]["used_calls"] == 1
    assert overview["unresolved"][0]["status"] == "pending"
    assert overview["events"][0]["event"] == "reserved"
    assert BINDING not in json.dumps(overview)
    assert OTHER_BINDING not in json.dumps(overview)
    assert any(e["reason"] == "grant_conflict" for e in overview["events"])


def test_workspace_agent_run_tool_binding_isolation(setup):
    ledger, _, _ = setup
    denied("grant_not_found", ledger.reserve, "other", "agent", "run", "grant",
           "req", "send_email", BINDING)
    for agent, run, tool, binding in (
        ("other", "run", "send_email", BINDING),
        ("agent", "other", "send_email", BINDING),
        ("agent", "run", "delete_file", BINDING),
        ("agent", "run", "send_email", OTHER_BINDING),
    ):
        denied("grant_mismatch", ledger.reserve, "ws", agent, run, "grant", "req", tool, binding)
    op = reserve(ledger)["operation_id"]
    denied("operation_not_found", ledger.finish, "other", op, "completed")
    denied("grant_not_found", ledger.revoke, "other", "grant")
    assert ledger.overview("other")["grants"] == []
    assert ledger.overview("other")["unresolved"] == []
    assert ledger.overview("ws")["grants"][0]["used_calls"] == 1


def test_replay_revocation_expiry_and_conflict(setup):
    ledger, _, expiry = setup
    first = reserve(ledger)
    assert first["fresh"] and first["status"] == "pending"
    ledger.revoke("ws", "grant")
    with patch("backend.actions.time.time", return_value=expiry):
        replay = reserve(ledger)
        assert replay == {**first, "fresh": False}
        denied("grant_revoked", reserve, ledger, "new")
    ledger.issue("ws", "grant2", "agent", "run", "send_email", BINDING, expiry, 2)
    denied("request_conflict", ledger.reserve, "ws", "agent", "run", "grant2", "req",
           "send_email", BINDING)
    with patch("backend.actions.time.time", return_value=expiry):
        denied("grant_expired", ledger.reserve, "ws", "agent", "run", "grant2", "new",
               "send_email", BINDING)


def test_finish_unknown_holds_capacity_and_completion_is_terminal(setup):
    ledger, path, _ = setup
    first = reserve(ledger)
    op = first["operation_id"]
    assert ledger.finish("ws", op, "unknown")["status"] == "unknown"
    assert reserve(ledger)["status"] == "unknown"
    denied("unresolved_action", reserve, ledger, "second")
    assert ledger.finish("ws", op, "completed")["status"] == "completed"
    assert ledger.finish("ws", op, "completed")["fresh"] is False
    assert ledger.finish("ws", op, "unknown")["status"] == "completed"
    second = reserve(ledger, "second")
    ledger.finish("ws", second["operation_id"], "completed")
    reserve(ledger, "third")
    denied("call_limit", reserve, ledger, "fourth")
    assert len(ledger.overview("ws")["unresolved"]) == 1
    restarted = ActionLedger(path)
    assert reserve(restarted)["operation_id"] == op
    assert reserve(restarted)["status"] == "completed"
    denied("call_limit", reserve, restarted, "fourth")


@pytest.mark.parametrize("binding", ["", "A" * 64, "a" * 63, "g" * 64, None, b"a" * 64])
def test_invalid_binding(setup, binding):
    ledger, _, expiry = setup
    denied("invalid_input", ledger.issue, "ws", "new", "agent", "run", "tool", binding, expiry, 1)
    denied("invalid_input", ledger.reserve, "ws", "agent", "run", "grant", "req", "send_email", binding)
    assert ledger.overview("ws")["grants"][0]["used_calls"] == 0


def test_invalid_inputs_and_failed_finish_are_audited(setup):
    ledger, _, expiry = setup
    for count in (True, 0, -1, "3", 2**63):
        denied("invalid_input", ledger.issue, "ws", "new", "agent", "run", "tool", BINDING, expiry, count)
    denied("invalid_input", ledger.reserve, "ws", "agent", "run", "grant", "bad id", "send_email", BINDING)
    op = reserve(ledger)["operation_id"]
    denied("invalid_input", ledger.finish, "ws", op, "declined")
    overview = ledger.overview("ws")
    assert overview["events"][0]["event"] == "finish_denied"
    assert overview["unresolved"][0]["status"] == "pending"
    assert "bad id" not in json.dumps(overview)


def test_concurrent_distinct_write_requests_are_serialized(setup):
    _, path, _ = setup

    def attempt(i):
        ledger = ActionLedger(path)
        try:
            return reserve(ledger, "req" + str(i))
        except Denied as exc:
            return exc.reason

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(attempt, range(20)))
    assert sum(isinstance(result, dict) and result["fresh"] for result in results) == 1
    assert results.count("unresolved_action") == 19
    overview = ActionLedger(path).overview("ws")
    assert overview["grants"][0]["used_calls"] == 1
    assert len(overview["unresolved"]) == 1


def test_concurrent_distinct_read_requests_never_exceed_limit(setup):
    ledger, _, expiry = setup
    ledger.issue("ws", "reads", "agent", "run2", "records.read", BINDING, expiry, 3)

    def attempt(i):
        try:
            return ledger.reserve("ws", "agent", "run2", "reads", f"req{i}", "records.read", BINDING,
                                  effect="private_read")["fresh"]
        except Denied as exc:
            return exc.reason

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(attempt, range(20)))
    assert results.count(True) == 3
    assert results.count("call_limit") == 17


def test_concurrent_retries_only_one_fresh(setup):
    _, path, _ = setup
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(lambda _: reserve(ActionLedger(path)), range(20)))
    assert sum(result["fresh"] for result in results) == 1
    assert len({result["operation_id"] for result in results}) == 1
    assert ActionLedger(path).overview("ws")["grants"][0]["used_calls"] == 1


def test_dotted_tool_names_are_scoped_and_validated(setup):
    ledger, _, expiry = setup
    ledger.issue("ws", "email", "agent", "run", "email.send", BINDING, expiry, 1)
    assert ledger.reserve("ws", "agent", "run", "email", "mail", "email.send", BINDING)["fresh"]
    denied("grant_mismatch", ledger.reserve, "ws", "agent", "run", "email", "other",
           "tickets.update", BINDING)
    for tool in ("", ".email", "email.", "email..send", "email/send", "x" * 129):
        denied("invalid_input", ledger.issue, "ws", "bad", "agent", "run", tool, BINDING, expiry, 1)


@pytest.mark.parametrize("corruption", [
    "UPDATE action_grants SET used_calls=0",
    "UPDATE action_grants SET used_calls=2",
    "UPDATE action_grants SET max_calls=0",
    "DELETE FROM action_grants",
    "UPDATE action_operations SET run_id='wrong'",
])
def test_startup_refuses_inconsistent_accounting(setup, corruption):
    import sqlite3
    ledger, path, _ = setup
    reserve(ledger)
    with sqlite3.connect(path) as db:
        db.execute(corruption)
    with pytest.raises(sqlite3.DatabaseError, match="inconsistent action ledger"):
        ActionLedger(path)
