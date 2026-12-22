"""Tests for backend.preflight Production Deployment Preflight & Security Doctor."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from backend.preflight import run_preflight

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def _good_env() -> dict[str, str]:
    return {
        "FB_ISSUER_TOKEN": "iss_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6",
        "FB_AGENT_TOKEN": "agt_" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4",
        "FB_OPERATOR_TOKEN": "opr_" + "Q1w2E3r4T5y6U7i8O9p0A1s2D3f4G5h6",
        "FB_REFUND_AGENT_TOKEN": "ref_" + "M1n2B3v4C5x6Z7l8K9j0H1g2F3d4S5a6",
        "FB_REQUIRE_RUN_BUDGET": "yes",
        "FB_REQUIRE_ACTION_INTENT": "yes",
        "FB_POLICY_SIGNING_KEY": "k9F#m2L$p8Q@v5X&z1W*c4R!t7Y^u0N3",
        "FB_TOOLS": json.dumps(
            [
                {
                    "name": "refund_order",
                    "handler_url": "https://billing.internal.acme.io/refund",
                    "effect_fields": ["amount"],
                    "compartments": ["billing"],
                    "schema_hash": "a1b2c3d4e5f67890",
                }
            ]
        ),
    }


def test_preflight_passes_clean_production_config() -> None:
    report = run_preflight(env=_good_env(), prod=True)
    assert report["ok"] is True
    assert report["summary"]["fail"] == 0
    assert report["summary"]["warn"] == 0


def test_preflight_fails_shared_and_weak_credentials() -> None:
    env = _good_env()
    env["FB_AGENT_TOKEN"] = env["FB_ISSUER_TOKEN"]
    report = run_preflight(env=env, prod=True)
    assert report["ok"] is False
    names = {c["name"]: c["status"] for c in report["checks"]}
    assert names["credential_separation"] == "fail"

    env2 = _good_env()
    env2["FB_OPERATOR_TOKEN"] = "short"
    report2 = run_preflight(env=env2, prod=True)
    assert report2["ok"] is False
    names2 = {c["name"]: c["status"] for c in report2["checks"]}
    assert names2["credential_strength"] == "fail"


def test_preflight_fails_insecure_flags_and_weak_signing_key() -> None:
    env = _good_env()
    env["FB_REQUIRE_RUN_BUDGET"] = "no"
    env["FB_REQUIRE_ACTION_INTENT"] = ""
    env["FB_POLICY_SIGNING_KEY"] = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    report = run_preflight(env=env, prod=True)
    assert report["ok"] is False
    names = {c["name"]: c["status"] for c in report["checks"]}
    assert names["fb_require_run_budget"] == "fail"
    assert names["fb_require_action_intent"] == "fail"
    assert names["policy_signing_key"] == "fail"


def test_preflight_fails_non_https_and_placeholder_tools() -> None:
    env = _good_env()
    env["FB_TOOLS"] = json.dumps(
        [{"name": "bad_tool", "handler_url": "http://example.com/hook"}]
    )
    report = run_preflight(env=env, prod=True)
    assert report["ok"] is False
    names = {c["name"]: c["status"] for c in report["checks"]}
    assert names["fb_tools_registry"] == "fail"


def test_preflight_cli_json_exit_code() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "backend.preflight", "--json", "--env", "dev"],
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        check=False,
    )
    payload = json.loads(proc.stdout)
    assert "ok" in payload
    assert "checks" in payload


def test_preflight_runtime_os_prod_valid_and_loopback_scorer() -> None:
    env = _good_env()
    env.update(
        {
            "FB_RUNTIME_OS": "yes",
            "FB_LLM_MAX_BODY_BYTES": "262144",
            "FB_LLM_UPSTREAM_URL": "https://api.openai.com/v1/chat/completions",
            "FB_ANTHROPIC_UPSTREAM_URL": "https://api.anthropic.com/v1/messages",
            "FB_EXTERNAL_SCORER_URL": "http://127.0.0.1:11434/v1/chat/completions",
            "FB_LLM_UPSTREAM_API_KEY": "llm_" + "X1y2Z3a4B5c6D7e8F9g0H1i2J3k4L5m6",
        }
    )
    report = run_preflight(env=env, prod=True)
    assert report["ok"] is True
    assert report["summary"]["fail"] == 0
    assert report["summary"]["warn"] == 0


def test_preflight_runtime_os_rejects_bad_limits_http_upstream_and_key_reuse() -> None:
    env = _good_env()
    env.update(
        {
            "FB_RUNTIME_OS": "yes",
            "FB_LLM_MAX_BODY_BYTES": "9999999",
            "FB_LLM_UPSTREAM_URL": "http://llm.internal.acme.io/v1/chat/completions",
            "FB_EXTERNAL_SCORER_URL": "http://scorer.internal.acme.io/score",
            "FB_LLM_UPSTREAM_API_KEY": env["FB_OPERATOR_TOKEN"],
        }
    )
    report = run_preflight(env=env, prod=True)
    assert report["ok"] is False
    statuses = {c["name"]: c["status"] for c in report["checks"]}
    assert statuses["runtime_max_body_bytes"] == "fail"
    assert statuses["fb_llm_upstream_url"] == "fail"
    assert statuses["fb_external_scorer_url"] == "fail"
    assert statuses["runtime_upstream_key_separation"] == "fail"


def test_preflight_runtime_os_shadow_mode_warns_without_tools_in_dev() -> None:
    env = _good_env()
    env["FB_RUNTIME_OS"] = "yes"
    env["FB_TOOLS"] = ""
    report = run_preflight(env=env, prod=False)
    assert report["ok"] is True
    statuses = {c["name"]: c["status"] for c in report["checks"]}
    assert statuses["runtime_shadow_onboarding"] == "warn"
