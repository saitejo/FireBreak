"""Tests for sdk/runtime.py and both runnable end-to-end runtime demos."""
from __future__ import annotations

import json
import sys

import httpx

from examples.food_delivery_agent_e2e import run_demo as run_food_demo
from examples.support_agent_runtime_e2e import run_demo as run_support_demo
from sdk.runtime import (
    FirebreakAgentLoop,
    FirebreakRuntimeClient,
    anthropic_dropin_config,
    openai_dropin_config,
)


def test_dropin_configs():
    oai = openai_dropin_config("https://gw.example.invalid", "tok_agent", "food", run_id="r1", upstream_api_key="sk_up")
    assert oai["base_url"] == "https://gw.example.invalid/v1"
    assert oai["api_key"] == "tok_agent"
    assert oai["default_headers"]["X-Firebreak-Profile"] == "food"
    assert oai["default_headers"]["X-Firebreak-Run-Id"] == "r1"
    assert oai["default_headers"]["X-Upstream-Authorization"] == "Bearer sk_up"

    ant = anthropic_dropin_config("https://gw.example.invalid", "tok_agent", "support")
    assert ant["base_url"] == "https://gw.example.invalid"
    assert ant["api_key"] == "tok_agent"
    assert ant["default_headers"]["X-Firebreak-Profile"] == "support"


def test_runtime_client_and_agent_loop_wire_contract():
    seen = []
    step = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal step
        seen.append((request.method, request.url.path, request.headers.get("authorization")))
        if request.url.path == "/v1/chat/completions":
            step += 1
            if step == 1:
                return httpx.Response(200, json={
                    "choices": [{
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [{
                                "id": "tc1",
                                "type": "function",
                                "function": {"name": "read_doc", "arguments": json.dumps({"doc_id": "d1"})},
                            }],
                        }
                    }]
                })
            return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "Done"}}]})
        if request.url.path == "/v1/runtime/untrusted":
            return httpx.Response(200, json={"wrapped_text": "<<<UNTRUSTED>>>doc body<<<END>>>", "handles": {}})
        return httpx.Response(200, json={"ok": True})

    with FirebreakRuntimeClient(
        "https://gw.example.invalid",
        agent_token="a" * 32,
        operator_token="o" * 32,
        transport=httpx.MockTransport(handler),
    ) as client:
        assert client.telemetry()["ok"] is True
        loop = FirebreakAgentLoop(client, profile_id="support")
        out = loop.run_turn("run1", "Read doc d1", tool_executor=lambda name, args: f"content:{name}:{args['doc_id']}")
        assert out["executed_tools"][0]["tool"] == "read_doc"
        assert out["response"]["choices"][0]["message"]["content"] == "Done"

    assert ("GET", "/v1/runtime/telemetry", "Bearer " + "o" * 32) in seen
    assert ("POST", "/v1/runtime/untrusted", "Bearer " + "a" * 32) in seen
    import subprocess

    subprocess.check_call(
        [sys.executable, "-c", "import sys, sdk.runtime; assert 'numpy' not in sys.modules"]
    )


def test_food_delivery_demo_e2e():
    summary = run_food_demo()
    assert summary["benign_allowed"] is True
    assert summary["offtopic_blocked_zero_tokens"] is True
    assert summary["base64_injection_blocked"] is True
    assert summary["system_prompt_leak_blocked"] is True
    assert summary["audit_chain_ok"] is True


def test_support_agent_runtime_demo_e2e():
    summary = run_support_demo()
    assert summary["shadow_proposals_approved"] >= 1
    assert summary["benign_update_ticket_allowed"] is True
    assert summary["hijacked_send_email_blocked"] is True
    assert summary["memory_quarantined"] is True
    assert summary["memory_promoted"] is True
    assert summary["redteam_ran"] is True
    assert summary["merkle_root_present"] is True
    assert summary["audit_chain_ok"] is True
