"""Hardening checks: workspace isolation, admin fail-closed, traversal, limits, headers, ReDoS."""

import pytest
from fastapi.testclient import TestClient

from backend.tests.test_firebreak import client  # noqa: F401  (fixture re-export)


def test_other_workspace_needs_its_key(client):  # noqa: F811
    from backend import main

    _, key = main.svc().store.create_workspace("acme")
    ws = main.svc().store.workspace_for_key(key)["id"]
    assert client.get("/api/incidents", headers={"X-Workspace": ws}).status_code == 403
    assert client.get("/api/incidents", headers={"X-Workspace": ws, "X-Firebreak-Key": key}).status_code == 200
    _, other = main.svc().store.create_workspace("other")
    assert client.get("/api/incidents", headers={"X-Workspace": ws, "X-Firebreak-Key": other}).status_code == 403


def test_platform_admin_is_closed_without_a_token(client):  # noqa: F811
    assert client.post("/api/workspaces", json={"name": "x"}).status_code == 403
    assert client.post("/api/workspaces/demo/rotate-key").status_code == 403


def test_policy_changes_on_real_workspaces_need_admin(client):  # noqa: F811
    from backend import main

    _, key = main.svc().store.create_workspace("acme")
    ws = main.svc().store.workspace_for_key(key)["id"]
    r = client.post("/api/arena/reset", headers={"X-Workspace": ws, "X-Firebreak-Key": key})
    assert r.status_code == 403


def test_static_files_cannot_escape_dist(client):  # noqa: F811
    r = client.get("/..%2f..%2fbackend%2fconfig.py")
    assert "GROQ_API_KEY" not in r.text


def test_security_headers_and_body_limit(client):  # noqa: F811
    r = client.get("/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    big = "a" * (300 * 1024)
    assert client.post("/v1/guard", content=f'{{"text":"{big}"}}', headers={"Content-Type": "application/json"}).status_code == 413


def test_expensive_endpoints_are_rate_limited(client):  # noqa: F811
    codes = [client.post("/api/benchmark").status_code for _ in range(6)]
    assert 429 in codes


def test_tool_policy_rejects_backtracking_regex(client):  # noqa: F811
    bad = {"tool": "t", "args": {"x": {"pattern": "(a+)+$"}}}
    assert client.put("/api/tool-policies/t", json=bad).status_code in (400, 422)
