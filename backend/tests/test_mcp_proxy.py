"""End-to-end tests for the native Firebreak MCP JSON-RPC 2.0 proxy gateway."""
import json
import time

import httpx
import pytest
from fastapi import Header, HTTPException
from fastapi.testclient import TestClient

from backend.gateway import create_app
from backend.mcp_proxy import create_mcp_router
from backend.tool_router import registry
from experiments.general_tools import AGENT, ISSUER, OPERATOR, Handlers, auth, settings

PINNED_HASH = "a" * 64


def _build_app(tmp_path, handler_transport, *, extra_tools=None, require_budget=False):
    cfg = settings(tmp_path)
    if extra_tools is not None:
        cfg["FB_TOOLS"] = json.dumps(extra_tools)
    if require_budget:
        cfg["FB_REQUIRE_RUN_BUDGET"] = "yes"
    app = create_app(cfg, transport=handler_transport)
    tools = registry(cfg["FB_TOOLS"])

    def worker(authorization: str | None = Header(default=None)):
        if authorization == "Bearer " + AGENT:
            return "worker"
        raise HTTPException(401, "unauthorized")

    app.include_router(
        create_mcp_router(
            workspace=cfg["FB_WORKSPACE"],
            tools=tools,
            worker=worker,
            transport=handler_transport,
        )
    )
    return app


def test_mcp_initialize_and_tools_list(tmp_path):
    handlers = Handlers()
    app = _build_app(tmp_path, httpx.MockTransport(handlers))
    with TestClient(app) as c:
        unauth = c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert unauth.status_code == 401

        init = c.post("/mcp", headers=auth(AGENT), json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert init.status_code == 200
        body = init.json()
        assert body["result"]["serverInfo"]["name"] == "firebreak-mcp-proxy"

        listing = c.post("/mcp", headers=auth(AGENT), json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert listing.status_code == 200
        names = [t["name"] for t in listing.json()["result"]["tools"]]
        assert "tickets.update" in names
        assert all(len(t["schema_hash"]) == 64 for t in listing.json()["result"]["tools"])


def test_mcp_tools_call_allow_and_replay(tmp_path):
    handlers = Handlers()
    app = _build_app(tmp_path, httpx.MockTransport(handlers))
    args = {"ticket_id": "T-10", "state": "closed"}
    with TestClient(app) as c:
        g = c.post(
            "/v1/action-grants",
            headers=auth(ISSUER),
            json={
                "grant_id": "g_mcp_1",
                "agent": "worker",
                "run_id": "r_mcp_1",
                "tool": "tickets.update",
                "arguments": args,
                "expires_at": int(time.time()) + 300,
                "max_calls": 1,
            },
        )
        assert g.status_code == 200

        rpc = {
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {
                "name": "tickets.update",
                "arguments": args,
                "_meta": {"grant_id": "g_mcp_1", "run_id": "r_mcp_1", "request_id": "req_mcp_1"},
            },
        }
        first = c.post("/mcp", headers=auth(AGENT), json=rpc).json()
        replay = c.post("/mcp", headers=auth(AGENT), json=rpc).json()
        assert first["result"]["structuredContent"]["fresh"] is True
        assert replay["result"]["structuredContent"]["fresh"] is False
        assert len(handlers.calls) == 1


def test_mcp_rug_pull_and_anti_override(tmp_path):
    extra = {
        "tickets.update": {
            "url": "https://tools.example.invalid/tickets.update",
            "token": "2" * 40,
            "effect": "write",
            "version": "v1",
            "schema_hash": PINNED_HASH,
        }
    }
    handlers = Handlers()
    app = _build_app(tmp_path, httpx.MockTransport(handlers), extra_tools=extra)
    with TestClient(app) as c:
        # Anti-override rejection (-32602).
        bad_override = c.post(
            "/mcp",
            headers=auth(AGENT),
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "tickets.update",
                    "arguments": {"effect_units": {"write": 1}},
                    "_meta": {"grant_id": "g", "run_id": "r", "request_id": "q"},
                },
            },
        ).json()
        assert bad_override["error"]["code"] == -32602

        # Rug-pull schema mismatch (-32002).
        rug_pull = c.post(
            "/mcp",
            headers=auth(AGENT),
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "tickets.update",
                    "arguments": {"ticket_id": "T-1"},
                    "_meta": {
                        "grant_id": "g",
                        "run_id": "r",
                        "request_id": "q",
                        "schema_hash": "b" * 64,
                    },
                },
            },
        ).json()
        assert rug_pull["error"]["code"] == -32002
        assert rug_pull["error"]["data"]["reason"] == "schema_hash_mismatch"
        assert len(handlers.calls) == 0


def test_mcp_approval_required_error_code(tmp_path):
    extra = {
        "email.send": {
            "url": "https://tools.example.invalid/email.send",
            "token": "0" * 40,
            "effect": "external",
            "version": "v2",
            "effect_fields": {"external": "recipients", "private_read": "records"},
        }
    }
    handlers = Handlers()
    app = _build_app(tmp_path, httpx.MockTransport(handlers), extra_tools=extra, require_budget=True)
    args = {"recipients": ["a@example.invalid"], "records": ["rec_1"]}
    with TestClient(app) as c:
        c.post(
            "/v1/action-runs",
            headers=auth(ISSUER),
            json={"run_id": "r_app", "limits": {"read": 10, "private_read": 10, "write": 10, "external": 10}},
        )
        g = c.post(
            "/v1/action-grants",
            headers=auth(ISSUER),
            json={
                "grant_id": "g_app",
                "agent": "worker",
                "run_id": "r_app",
                "tool": "email.send",
                "arguments": args,
                "expires_at": int(time.time()) + 300,
                "max_calls": 1,
                "intent_id": "int_app",
                "effect_units": {"external": 1, "private_read": 1},
            },
        )
        assert g.status_code == 200

        res = c.post(
            "/mcp",
            headers=auth(AGENT),
            json={
                "jsonrpc": "2.0",
                "id": 99,
                "method": "tools/call",
                "params": {
                    "name": "email.send",
                    "arguments": args,
                    "_meta": {"grant_id": "g_app", "run_id": "r_app", "request_id": "req_app"},
                },
            },
        ).json()
        assert res["error"]["code"] == -32001
        assert len(handlers.calls) == 0
