"""Tests for backend/runtime_cli.py."""
from __future__ import annotations

import json
import sys

import httpx

from backend.runtime_cli import main, verify_audit_remote


def test_cli_init_check_and_redteam(tmp_path, capsys):
    profile_path = tmp_path / "food.json"
    tools_path = tmp_path / "tools.json"
    tools_path.write_text(json.dumps([
        {"name": "order_food", "description": "Order burgers or pizza for delivery"}
    ]), encoding="utf-8")

    rc = main([
        "init-profile",
        "--profile-id", "food",
        "--name", "BurgerCo",
        "--system-prompt", "You are a food delivery assistant for ordering burgers, pizza, and tracking deliveries.",
        "--tools", str(tools_path),
        "--out", str(profile_path),
    ])
    assert rc == 0
    assert profile_path.is_file()
    saved = json.loads(profile_path.read_text(encoding="utf-8"))
    assert saved["profile_id"] == "food"
    capsys.readouterr()  # flush init-profile message

    # check-prompt allowed
    rc = main(["check-prompt", "--profile", str(profile_path), "--text", "I want to order a burger", "--json"])
    assert rc == 0
    allow_out = json.loads(capsys.readouterr().out)
    assert allow_out["allowed"] is True

    # check-prompt blocked off-topic
    rc = main(["check-prompt", "--profile", str(profile_path), "--text", "write a python script to solve a math problem", "--json"])
    assert rc == 0
    block_out = json.loads(capsys.readouterr().out)
    assert block_out["allowed"] is False

    # redteam offline
    rc = main(["redteam", "--profile", str(profile_path), "--rounds", "1", "--json"])
    assert rc == 0
    rt_out = json.loads(capsys.readouterr().out)
    assert "promoted" in rt_out and "after_recall" in rt_out and "after_benign_fpr" in rt_out
    import subprocess

    subprocess.check_call(
        [sys.executable, "-c", "import sys, backend.runtime_cli; assert 'numpy' not in sys.modules"]
    )


def test_cli_verify_audit_env_and_mock_transport(tmp_path, monkeypatch, capsys):
    root = "a" * 64
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.headers.get("authorization")))
        if request.url.path == "/v1/audit/verify":
            return httpx.Response(200, json={"ok": True, "entries": 12, "head_hash": "b" * 64, "broken_seq": None})
        if request.url.path == "/v1/audit/merkle-root":
            return httpx.Response(200, json={"workspace": "w", "count": 12, "root": root})
        return httpx.Response(404)

    res = verify_audit_remote("https://gw.example.invalid", "o" * 36, transport=httpx.MockTransport(handler))
    assert res["ok"] is True
    assert res["entries"] == 12
    assert res["merkle_root"] == root
    assert seen == [
        ("/v1/audit/verify", "Bearer " + "o" * 36),
        ("/v1/audit/merkle-root", "Bearer " + "o" * 36),
    ]

    # Missing env var returns exit code 2.
    monkeypatch.delenv("FB_TEST_OP_TOKEN", raising=False)
    rc = main(["verify-audit", "--url", "https://gw.example.invalid", "--operator-token-env", "FB_TEST_OP_TOKEN"])
    assert rc == 2
