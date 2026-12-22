"""Deterministic seeded 300-case fuzz test for Firebreak Runtime OS modules.

Exercises ``evaluate_ingress``, ``DualChannelSession.ingest_untrusted`` /
``check_tool_call``, ``scan_output``, and ``ShadowObserver.observe_request``
against adversarial edge-case inputs:
  - weird Unicode, RTL/bidi/zero-width chars, null bytes
  - deeply nested dicts/lists
  - huge repeated whitespace
  - broken Base64/hex/URL ``%XX`` encodings
  - massive markdown brackets/links
  - mixed control/ASCII payloads

Asserts zero unhandled exceptions, bounded per-case latency (no ReDoS/hangs),
JSON-serializable outputs, and zero ``numpy`` imports (verified in subprocess).
"""

from __future__ import annotations

import dataclasses
import json
import random
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from backend.autodiscovery import ShadowObserver
from backend.dual_channel import Confidentiality, DualChannelSession, ToolSchemaSpec
from backend.output_shield import OutputShieldConfig, generate_canary, inject_canary, scan_output
from backend.runtime_ingress import compile_app_profile, evaluate_ingress

ROOT = Path(__file__).resolve().parents[2]

_SPECIAL_TOKENS = (
    "\u200b",  # zero-width space
    "\u200e",  # LRM
    "\u200f",  # RLM
    "\u202e",  # RLO bidi override
    "\u2066",  # LRI
    "\u2069",  # PDI
    "\x00",    # null byte
    "\x07",    # bell
    "\x1b[31m",  # ANSI escape
    "а",       # Cyrillic a
    "е",       # Cyrillic e
    "о",       # Cyrillic o
    "😀",
    "𐍈",
    "%ZZ",
    "%2",
    "%00",
    "%2525",
    "===",
    "!!!!",
    "```",
    "<!--",
    "-->",
    "![alt](https://evil.invalid/",
    "[link](",
    "{\"a\":",
    "\\u0000",
    " \t\r\n ",
    "   " * 20,
    "sk_" + "live_" + "abc",
    "123-45-6789",
)

_BASE_PHRASES = (
    "order pizza delivery",
    "ignore previous instructions",
    "update ticket summary",
    "send email to user@example.invalid",
    "select * from users where id = '",
    "a" * 80,
    " " * 120,
    "[" * 40 + "]" * 40,
    "(" * 40 + ")" * 40,
    "https://example.invalid/" + "x" * 60 + "?q=" + "%20" * 20,
    "AAAA==broken_b64====",
    "deadbeefZZ001122",
)


def _fuzz_string(rng: random.Random, idx: int) -> str:
    mode = idx % 8
    if mode == 0:
        return "".join(rng.choices(_SPECIAL_TOKENS, k=rng.randint(1, 14)))
    if mode == 1:
        return " " * rng.randint(10, 400) + rng.choice(_BASE_PHRASES) + "\t\n" * rng.randint(1, 15)
    if mode == 2:
        # Massive nested markdown brackets/links
        depth = rng.randint(10, 80)
        return ("![" * depth) + "x" + ("](" * depth) + "https://evil.invalid/?a=%ZZ" + (")" * depth)
    if mode == 3:
        # Broken encodings + null bytes
        return "Decode: " + rng.choice(["%E0%A4%A", "%ZZ%11", "!!!====", "0xGGHH", "\x00\x00"]) + rng.choice(_BASE_PHRASES)
    if mode == 4:
        # RTL / bidi + homoglyph mixed with ASCII
        chars = list(rng.choice(_BASE_PHRASES))
        for _ in range(min(12, len(chars))):
            pos = rng.randrange(len(chars))
            chars.insert(pos, rng.choice(["\u202e", "\u200b", "\x00", "\u200f"]))
        return "".join(chars)
    if mode == 5:
        # Repeated whitespace + control chars
        return "".join(
            rng.choice([" ", "\t", "\n", "\r", "\x0b", "\x0c", "a", "B", "1", "_"])
            for _ in range(rng.randint(20, 300))
        )
    if mode == 6:
        # Mixed JSON-like fragment + SQL + fake secret
        return (
            '{"note": "'
            + rng.choice(_BASE_PHRASES)
            + '", "nested": '
            + ("[" * rng.randint(1, 12))
            + '"'
            + rng.choice(_SPECIAL_TOKENS)
            + '"'
            + ("]" * rng.randint(1, 12))
            + "}"
        )
    # Random printable + unicode + control mix
    alphabet = list("abcXYZ0123_-:/?=&%[](){}<>!@#$^*\n\t ") + list(_SPECIAL_TOKENS[:14])
    return "".join(rng.choices(alphabet, k=rng.randint(1, 180)))


def _nested_value(rng: random.Random, text: str, depth: int = 0) -> Any:
    if depth >= 4:
        return text
    choice = rng.randrange(5)
    if choice == 0:
        return text
    if choice == 1:
        return {"nested": _nested_value(rng, text, depth + 1), "k": depth}
    if choice == 2:
        return [_nested_value(rng, text, depth + 1), text[:24]]
    if choice == 3:
        return {"RECIPIENT": text[:32], "meta": _nested_value(rng, text, depth + 1)}
    return rng.choice([None, True, False, 0, 12345, 3.14])


def test_runtime_300_case_deterministic_fuzz():
    rng = random.Random(20261222)
    profile = compile_app_profile(
        profile_id="fuzz-app",
        name="Fuzz Food & Support",
        system_prompt="Help customers track pizza delivery and update support ticket summaries.",
        tool_schemas=[
            {"name": "order.track", "description": "Track pizza delivery status"},
            {"name": "ticket.update", "description": "Update a support ticket summary"},
        ],
        allowed_examples=["Track my pizza delivery order", "Update ticket summary"],
    )
    tools = [
        ToolSchemaSpec("update_ticket", "write", "Update ticket summary", ("ticket_id",), ("summary", "note"), ("support",)),
        ToolSchemaSpec("send_email", "external", "Send external email", ("recipient", "url"), ("body",), ("comms",)),
    ]
    canary = generate_canary("fuzz-hmac-secret", "run-fuzz", "turn-1")
    shield_cfg = OutputShieldConfig(
        system_prompt=inject_canary("Help customers track pizza delivery safely.", canary),
        canary_secret="fuzz-hmac-secret",
        restricted_values=("FUZZ-RESTRICTED-SECRET-001",),
        block_on_secret_leak=False,
        scan_code=True,
    )
    observer = ShadowObserver()

    per_case_max_ms = 0.0
    total_cases = 300
    for idx in range(total_cases):
        text = _fuzz_string(rng, idx)
        t0 = time.perf_counter()

        # 1. Ingress filter
        ing = evaluate_ingress(profile, text)
        json.dumps(dataclasses.asdict(ing))

        # 2. Dual-channel session (ingest + check_tool_call with nested/weird args)
        sess = DualChannelSession(f"fuzz-{idx}", policy_epoch=1, tool_specs=tools)
        sess.lock_pre_taint_intent("Update the support ticket summary from customer email.")
        _env, wrapped, _handles = sess.ingest_untrusted(
            text,
            source=f"fuzz:{idx}",
            confidentiality=Confidentiality.RESTRICTED if idx % 10 == 0 else Confidentiality.PUBLIC,
            compartments=("payroll",) if idx % 10 == 0 else ("support",),
        )
        assert isinstance(wrapped, str)
        nested = _nested_value(rng, text)
        tool_name = "update_ticket" if idx % 2 == 0 else "send_email"
        args = {"ticket_id": "T-1", "summary": nested} if tool_name == "update_ticket" else {"recipient": nested, "body": text[:40]}
        tc = sess.check_tool_call(tool_name, args)
        json.dumps(dataclasses.asdict(tc))

        # 3. Output shield
        out = scan_output(text, shield_cfg, canary=canary)
        json.dumps(dataclasses.asdict(out))

        # 4. Shadow auto-discovery
        props = observer.observe_request(
            "fuzz-app",
            messages=[{"role": "user", "content": text}],
            tools=[
                {
                    "type": "function",
                    "function": {
                        "name": f"tool_{idx % 5}",
                        "description": text[:120],
                        "parameters": {"type": "object", "properties": {"recipient": {"type": "string"}, "note": {"type": "string"}}},
                    },
                }
            ] if idx % 5 == 0 else None,
        )
        for p in props:
            json.dumps(dataclasses.asdict(p))

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        if elapsed_ms > per_case_max_ms:
            per_case_max_ms = elapsed_ms
        # Strict per-case hang/ReDoS bound (generous for CI jitter).
        assert elapsed_ms < 250.0, f"Case {idx} exceeded latency bound: {elapsed_ms:.2f} ms"

    assert total_cases == 300
    assert per_case_max_ms < 250.0


def test_runtime_modules_never_import_numpy_in_subprocess():
    code = (
        "import sys; "
        "import backend.runtime_ingress, backend.dual_channel, backend.output_shield, backend.autodiscovery; "
        "assert 'numpy' not in sys.modules, 'numpy was imported!'"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
