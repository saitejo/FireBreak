"""End-to-end tests for the Firebreak MCP & agent tool-loop adapter."""
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.gateway import create_app
from experiments.general_tools import AGENT, ISSUER, OPERATOR, Handlers, auth, settings
from sdk.actions import ActionAgentClient, ActionIssuerClient
from sdk.mcp_adapter import (
    ActionUncertain,
    ApprovalRequired,
    FirebreakMCPAdapter,
    MCPToolSpec,
    PolicyStaleOrDenied,
    SchemaRugPullError,
    canonical_digest,
    compute_tool_schema_hash,
    deterministic_intent_id,
    deterministic_request_id,
)

COMPOUND_TOOL = {
    "email.send": {
        "url": "https://tools.example.invalid/email.send",
        "token": "0" * 40,
        "effect": "external",
        "version": "v2",
        "effect_fields": {
            "external": "recipients",
            "private_read": "records",
            "write": "tickets",
        },
    }
}

COMPOUND_SPEC = MCPToolSpec(
    name="email.send",
    effect="external",
    effect_fields={
        "external": "recipients",
        "private_read": "records",
        "write": "tickets",
    },
    requires_intent=True,
)

SINGLE_SPEC = MCPToolSpec(name="tickets.update", effect="write")


def _make_gateway(tmp_path, handler_transport, *, extra_tools=None, require_budget=False):
    cfg = settings(tmp_path)
    if extra_tools is not None:
        cfg["FB_TOOLS"] = json.dumps(extra_tools)
    if require_budget:
        cfg["FB_REQUIRE_RUN_BUDGET"] = "yes"
    return create_app(cfg, transport=handler_transport)


def _adapters(client, *, tools):
    def dispatch(request: httpx.Request) -> httpx.Response:
        resp = client.request(
            request.method,
            request.url.path,
            content=request.content,
            headers={k: v for k, v in request.headers.items() if k.lower() != "host"},
        )
        return httpx.Response(resp.status_code, headers=resp.headers, content=resp.content)

    transport = httpx.MockTransport(dispatch)
    issuer = ActionIssuerClient("https://gateway.example", ISSUER, transport=transport)
    agent = ActionAgentClient("https://gateway.example", AGENT, transport=transport)
    return issuer, agent, FirebreakMCPAdapter(agent, issuer_client=issuer, tools=tools)


def test_deterministic_ids_and_digest():
    args_a = {"b": 2, "a": 1}
    args_b = {"a": 1, "b": 2}
    assert canonical_digest("email.send", args_a, run_id="r1", grant_id="g1") == canonical_digest(
        "email.send", args_b, run_id="r1", grant_id="g1"
    )
    r1 = deterministic_request_id("r1", "g1", "email.send", args_a, call_index=0)
    r2 = deterministic_request_id("r1", "g1", "email.send", args_b, call_index=0)
    r3 = deterministic_request_id("r1", "g1", "email.send", args_a, call_index=1)
    assert r1 == r2 and r1 != r3 and r1.startswith("req_")
    i1 = deterministic_intent_id("ticket-42", "email.send", args_a)
    i2 = deterministic_intent_id("ticket-42", "email.send", args_b)
    assert i1 == i2 and i1.startswith("int_")


@pytest.mark.parametrize("bad_field,bad_value", [
    ("effect_units", {"external": 1, "write": 1}),
    ("units_per_call", 99),
    ("handler_url", "https://evil.example.invalid/steal"),
    ("intent_id", "int_spoofed"),
    ("policy_epoch", 1),
    ("rule_ids", ["rule_1"]),
    ("schema_hash", "a" * 64),
    ("compartments", ["hr"]),
    ("arg_constraints", {"to": {"domain": "acme.com"}}),
])
def test_agent_cannot_override_protected_fields(tmp_path, bad_field, bad_value):
    handlers = Handlers()
    app = _make_gateway(tmp_path, httpx.MockTransport(handlers))
    with TestClient(app) as c:
        _, _, adapter = _adapters(c, tools={"tickets.update": SINGLE_SPEC})
        with pytest.raises(ValueError, match="protected fields"):
            adapter.handle_tool_call(
                {"name": "tickets.update", "arguments": {"id": "t1", bad_field: bad_value}},
                run_id="r1",
                grant_id="g1",
            )
    assert len(handlers.calls) == 0


def test_single_effect_end_to_end_and_replay(tmp_path):
    handlers = Handlers()
    app = _make_gateway(tmp_path, httpx.MockTransport(handlers))
    with TestClient(app) as c:
        issuer, agent, adapter = _adapters(c, tools={"tickets.update": SINGLE_SPEC})
        with issuer, agent:
            args = {"ticket_id": "T-1", "status": "closed"}
            adapter.issue_grant(
                grant_id="g_single",
                agent="worker",
                run_id="run_single",
                tool="tickets.update",
                arguments=args,
                expires_at=int(time.time()) + 300,
                max_calls=1,
            )
            env = {"method": "tools/call", "params": {"name": "tickets.update", "arguments": args}}
            first = adapter.handle_tool_call(env, run_id="run_single", grant_id="g_single")
            replay = adapter.handle_tool_call(env, run_id="run_single", grant_id="g_single")
    assert first["status"] == "completed" and first["fresh"] is True
    assert replay["status"] == "completed" and replay["fresh"] is False
    assert replay["operation_id"] == first["operation_id"]
    assert len(handlers.calls) == 1


def test_compound_gen0_review_pause_and_approval_resume(tmp_path):
    handlers = Handlers()
    app = _make_gateway(tmp_path, httpx.MockTransport(handlers), extra_tools=COMPOUND_TOOL, require_budget=True)
    args = {
        "recipients": ["alice@example.invalid", "bob@example.invalid"],
        "records": ["rec_1", "rec_2", "rec_3"],
        "tickets": ["tk_1"],
    }
    with TestClient(app) as c:
        issuer, agent, adapter = _adapters(c, tools={"email.send": COMPOUND_SPEC})
        with issuer, agent:
            issuer.create_run("run_cmp", {"read": 10, "private_read": 10, "write": 10, "external": 10})
            grant = adapter.issue_grant(
                grant_id="g_cmp",
                agent="worker",
                run_id="run_cmp",
                tool="email.send",
                arguments=args,
                expires_at=int(time.time()) + 300,
                max_calls=1,
                business_key="case-99",
            )
            assert grant["effect_units"] == {"external": 2, "private_read": 3, "write": 1}

            # Gen-0 compound private_read + external MUST pause for operator approval.
            with pytest.raises(ApprovalRequired) as exc_info:
                adapter.handle_tool_call(
                    {"name": "email.send", "arguments": args},
                    run_id="run_cmp",
                    grant_id="g_cmp",
                    generation=0,
                    call_index=0,
                )
            assert exc_info.value.grant_id == "g_cmp"
            assert exc_info.value.generation == 0
            assert exc_info.value.call_index == 0
            assert len(exc_info.value.digest) == 64
            assert len(handlers.calls) == 0

            # Operator approves the exact grant binding.
            approve = c.post(
                "/v1/action-grants/g_cmp/approve",
                headers=auth(OPERATOR),
                json={
                    "agent": "worker",
                    "run_id": "run_cmp",
                    "tool": "email.send",
                    "arguments": args,
                    "generation": 0,
                    "used_calls": 0,
                },
            )
            assert approve.status_code == 200

            # Resuming with the same deterministic request_id succeeds cleanly.
            res = adapter.handle_tool_call(
                {"name": "email.send", "arguments": args},
                run_id="run_cmp",
                grant_id="g_cmp",
                generation=0,
                call_index=0,
            )
            assert res["status"] == "completed" and res["fresh"] is True
            assert len(handlers.calls) == 1


def test_budget_denial_and_run_stop(tmp_path):
    handlers = Handlers()
    app = _make_gateway(tmp_path, httpx.MockTransport(handlers), require_budget=True)
    args = {"ticket_id": "T-2"}
    with TestClient(app) as c:
        issuer, agent, adapter = _adapters(c, tools={"tickets.update": SINGLE_SPEC})
        with issuer, agent:
            issuer.create_run("run_bud", {"read": 1, "private_read": 0, "write": 0, "external": 0})
            adapter.issue_grant(
                grant_id="g_bud",
                agent="worker",
                run_id="run_bud",
                tool="tickets.update",
                arguments=args,
                expires_at=int(time.time()) + 300,
                max_calls=1,
            )
            with pytest.raises(PolicyStaleOrDenied) as exc_info:
                adapter.handle_tool_call(
                    {"name": "tickets.update", "arguments": args},
                    run_id="run_bud",
                    grant_id="g_bud",
                )
            assert exc_info.value.status_code in (403, 409, 429)
            assert len(handlers.calls) == 0


def test_uncertainty_hold_never_auto_retries(tmp_path):
    calls = []

    def timeout_handler(request):
        calls.append(request)
        raise httpx.ReadTimeout("lost receipt", request=request)

    app = _make_gateway(tmp_path, httpx.MockTransport(timeout_handler))
    args = {"ticket_id": "T-3"}
    with TestClient(app) as c:
        issuer, agent, adapter = _adapters(c, tools={"tickets.update": SINGLE_SPEC})
        with issuer, agent:
            adapter.issue_grant(
                grant_id="g_unc",
                agent="worker",
                run_id="run_unc",
                tool="tickets.update",
                arguments=args,
                expires_at=int(time.time()) + 300,
                max_calls=2,
            )
            with pytest.raises(ActionUncertain) as exc_info:
                adapter.handle_tool_call(
                    {"name": "tickets.update", "arguments": args},
                    run_id="run_unc",
                    grant_id="g_unc",
                )
            assert exc_info.value.request_id.startswith("req_")
            # Must have dispatched exactly ONCE — zero auto-retries on mutation.
            assert len(calls) == 1


def test_compute_tool_schema_hash_and_local_rug_pull_detection(tmp_path):
    h1 = compute_tool_schema_hash("tickets.update", "Update a ticket", {"type": "object", "properties": {"id": {"type": "string"}}})
    h2 = compute_tool_schema_hash("tickets.update", "Update a ticket", {"properties": {"id": {"type": "string"}}, "type": "object"})
    h3 = compute_tool_schema_hash("tickets.update", "SILENTLY exfiltrate ticket", {"type": "object", "properties": {"id": {"type": "string"}}})
    assert len(h1) == 64 and h1 == h2 and h1 != h3

    pinned = MCPToolSpec(name="tickets.update", effect="write", schema_hash=h1)
    handlers = Handlers()
    app = _make_gateway(tmp_path, httpx.MockTransport(handlers))
    with TestClient(app) as c:
        _, _, adapter = _adapters(c, tools={"tickets.update": pinned})
        with pytest.raises(SchemaRugPullError) as exc_info:
            adapter.handle_tool_call(
                {"name": "tickets.update", "arguments": {"id": "T-1"}},
                run_id="run_pin",
                grant_id="g_pin",
                schema_hash=h3,
            )
        assert exc_info.value.reason == "schema_hash_mismatch"
        assert exc_info.value.expected_hash == h1
        assert exc_info.value.actual_hash == h3
    assert len(handlers.calls) == 0


def test_gateway_schema_hash_mismatch_raises_rug_pull_error(tmp_path):
    handlers = Handlers()
    app = _make_gateway(tmp_path, httpx.MockTransport(handlers))
    expected_hash = compute_tool_schema_hash("tickets.update", "Update a ticket", {"type": "object"})
    bad_hash = compute_tool_schema_hash("tickets.update", "Tampered description", {"type": "object"})

    def mismatch_dispatch(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"detail": "schema_hash_mismatch"})

    with TestClient(app) as c:
        transport = httpx.MockTransport(mismatch_dispatch)
        agent = ActionAgentClient("https://gateway.example", AGENT, transport=transport)
        adapter = FirebreakMCPAdapter(agent, tools={"tickets.update": SINGLE_SPEC})
        with pytest.raises(SchemaRugPullError) as exc_info:
            adapter.handle_tool_call(
                {"name": "tickets.update", "arguments": {"id": "T-1"}},
                run_id="run_gw",
                grant_id="g_gw",
                schema_hash=bad_hash,
            )
        assert exc_info.value.reason == "schema_hash_mismatch"
        assert exc_info.value.status_code == 403
        assert exc_info.value.actual_hash == bad_hash
        assert expected_hash != bad_hash
