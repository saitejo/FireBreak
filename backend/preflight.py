"""Zero-dependency Production Deployment Preflight & Security Doctor for Firebreak.

CLI usage:
    python -m backend.preflight
    python -m backend.preflight --json
    python -m backend.preflight --env production --db /path/to/firebreak.db
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from typing import Any, Mapping
from urllib.parse import urlparse

PLACEHOLDER_HOSTS = {"example.com", "example.org", "example.net", "your-domain.com", "placeholder.local"}
CREDENTIAL_ENV_VARS = (
    "FB_ISSUER_TOKEN",
    "FB_AGENT_TOKEN",
    "FB_OPERATOR_TOKEN",
    "FB_REFUND_AGENT_TOKEN",
)
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


@dataclass
class CheckResult:
    name: str
    status: str  # "pass" | "warn" | "fail"
    message: str


def _shannon_entropy_bits(value: str) -> float:
    if not value:
        return 0.0
    counts = Counter(value)
    length = len(value)
    return -sum((c / length) * math.log2(c / length) for c in counts.values())


def _is_printable_strong_token(value: str, min_len: int = 32) -> bool:
    if len(value) < min_len:
        return False
    return all(33 <= ord(ch) <= 126 for ch in value)


def check_sqlite(db_path: str | None) -> list[CheckResult]:
    results: list[CheckResult] = []
    target = db_path or ":memory:"
    try:
        conn = sqlite3.connect(target)
        try:
            # json_each support
            rows = conn.execute("SELECT value FROM json_each('[1,2]')").fetchall()
            if [r[0] for r in rows] == [1, 2]:
                results.append(CheckResult("sqlite_json_each", "pass", "SQLite json_each extension is available."))
            else:
                results.append(CheckResult("sqlite_json_each", "fail", "SQLite json_each returned unexpected output."))

            # WAL & synchronous mode (for file-backed DBs, WAL is expected; :memory: reports 'memory')
            jm = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
            sync = int(conn.execute("PRAGMA synchronous").fetchone()[0])
            if target == ":memory:":
                results.append(
                    CheckResult(
                        "sqlite_wal_sync",
                        "pass",
                        f"In-memory DB probe OK (journal_mode={jm}, synchronous={sync}).",
                    )
                )
            elif jm == "wal" and sync >= 1:
                results.append(
                    CheckResult(
                        "sqlite_wal_sync",
                        "pass",
                        f"SQLite journal_mode=wal, synchronous={sync}.",
                    )
                )
            else:
                results.append(
                    CheckResult(
                        "sqlite_wal_sync",
                        "warn",
                        f"Recommended journal_mode=wal and synchronous>=1; got journal_mode={jm}, synchronous={sync}.",
                    )
                )
        finally:
            conn.close()
    except sqlite3.Error as exc:
        results.append(CheckResult("sqlite_json_each", "fail", f"SQLite check failed: {exc}"))
    return results


def check_credentials(env: Mapping[str, str], prod: bool) -> list[CheckResult]:
    results: list[CheckResult] = []
    present: dict[str, str] = {}
    weak: list[str] = []
    missing: list[str] = []

    for key in CREDENTIAL_ENV_VARS:
        val = env.get(key, "")
        if not val:
            missing.append(key)
        else:
            present[key] = val
            if not _is_printable_strong_token(val, min_len=32):
                weak.append(key)

    if weak:
        results.append(
            CheckResult(
                "credential_strength",
                "fail",
                f"Credentials must be >=32 printable non-whitespace chars: {', '.join(weak)}.",
            )
        )
    elif missing:
        results.append(
            CheckResult(
                "credential_strength",
                "fail" if prod else "warn",
                f"Missing credential env vars: {', '.join(missing)}.",
            )
        )
    else:
        results.append(CheckResult("credential_strength", "pass", "All configured credentials are >=32 printable chars."))

    # Strict separation: no shared credential values
    seen: dict[str, str] = {}
    reused: list[str] = []
    for key, val in present.items():
        if val in seen:
            reused.append(f"{key}=={seen[val]}")
        else:
            seen[val] = key
    if reused:
        results.append(
            CheckResult(
                "credential_separation",
                "fail",
                f"Shared credential detected (must be strictly separated): {', '.join(reused)}.",
            )
        )
    else:
        results.append(CheckResult("credential_separation", "pass", "All present credentials are distinct."))
    return results


def check_enforcement_flags(env: Mapping[str, str], prod: bool) -> list[CheckResult]:
    results: list[CheckResult] = []
    for flag in ("FB_REQUIRE_RUN_BUDGET", "FB_REQUIRE_ACTION_INTENT"):
        raw = env.get(flag, "").strip().lower()
        if raw == "yes":
            results.append(CheckResult(flag.lower(), "pass", f"{flag}=yes enforced."))
        else:
            results.append(
                CheckResult(
                    flag.lower(),
                    "fail" if prod else "warn",
                    f"{flag} is {raw or 'unset'!r}; expected 'yes' in production.",
                )
            )
    return results


def check_signing_key(env: Mapping[str, str], prod: bool) -> CheckResult:
    key = env.get("FB_POLICY_SIGNING_KEY", "")
    if not key:
        return CheckResult(
            "policy_signing_key",
            "fail" if prod else "warn",
            "FB_POLICY_SIGNING_KEY is not set.",
        )
    ent = _shannon_entropy_bits(key)
    if len(key) < 32 or ent < 3.0:
        return CheckResult(
            "policy_signing_key",
            "fail",
            f"FB_POLICY_SIGNING_KEY too weak (len={len(key)}, entropy={ent:.2f} bits/char; need len>=32, entropy>=3.0).",
        )
    return CheckResult(
        "policy_signing_key",
        "pass",
        f"FB_POLICY_SIGNING_KEY present (len={len(key)}, entropy={ent:.2f} bits/char).",
    )


def check_tools_registry(env: Mapping[str, str], prod: bool) -> CheckResult:
    raw = env.get("FB_TOOLS", "").strip()
    if not raw:
        return CheckResult(
            "fb_tools_registry",
            "warn" if not prod else "fail",
            "FB_TOOLS is unset or empty.",
        )
    try:
        tools = json.loads(raw)
    except json.JSONDecodeError as exc:
        return CheckResult("fb_tools_registry", "fail", f"FB_TOOLS is invalid JSON: {exc}")

    if not isinstance(tools, list):
        return CheckResult("fb_tools_registry", "fail", "FB_TOOLS must be a JSON list of tool definitions.")

    issues: list[str] = []
    for idx, tool in enumerate(tools):
        if not isinstance(tool, dict):
            issues.append(f"tool[{idx}] is not an object")
            continue
        name = str(tool.get("name", f"tool[{idx}]"))
        url = str(tool.get("handler_url") or tool.get("url") or "")
        if url:
            parsed = urlparse(url)
            host = (parsed.hostname or "").lower()
            if prod and parsed.scheme != "https":
                issues.append(f"{name}: non-HTTPS handler_url ({parsed.scheme})")
            if host in PLACEHOLDER_HOSTS or "REPLACE_ME" in url.upper():
                issues.append(f"{name}: placeholder handler_url ({host or url})")
        if "effect_fields" in tool and not isinstance(tool["effect_fields"], list):
            issues.append(f"{name}: effect_fields must be a list")
        if "compartments" in tool and not isinstance(tool["compartments"], list):
            issues.append(f"{name}: compartments must be a list")
        if "schema_hash" in tool and not (isinstance(tool["schema_hash"], str) and len(tool["schema_hash"]) >= 16):
            issues.append(f"{name}: invalid schema_hash pin")

    if issues:
        return CheckResult("fb_tools_registry", "fail", "; ".join(issues))
    return CheckResult("fb_tools_registry", "pass", f"Validated {len(tools)} tool definitions in FB_TOOLS.")


def check_runtime_os(env: Mapping[str, str], prod: bool) -> list[CheckResult]:
    results: list[CheckResult] = []
    raw_flag = env.get("FB_RUNTIME_OS", "no").strip().lower()
    if raw_flag not in ("yes", "no"):
        results.append(
            CheckResult(
                "fb_runtime_os",
                "fail",
                f"FB_RUNTIME_OS must be 'yes' or 'no'; got {raw_flag!r}.",
            )
        )
        return results
    if raw_flag != "yes":
        results.append(CheckResult("fb_runtime_os", "pass", "FB_RUNTIME_OS disabled (no)."))
        return results

    results.append(CheckResult("fb_runtime_os", "pass", "FB_RUNTIME_OS=yes enabled."))

    # Validate FB_LLM_MAX_BODY_BYTES (8192 <= n <= 1_048_576).
    raw_bytes = env.get("FB_LLM_MAX_BODY_BYTES", "").strip()
    if raw_bytes:
        try:
            n_bytes = int(raw_bytes)
        except ValueError:
            results.append(
                CheckResult("runtime_max_body_bytes", "fail", f"FB_LLM_MAX_BODY_BYTES must be an integer; got {raw_bytes!r}.")
            )
        else:
            if 8192 <= n_bytes <= 1_048_576:
                results.append(CheckResult("runtime_max_body_bytes", "pass", f"FB_LLM_MAX_BODY_BYTES={n_bytes}."))
            else:
                results.append(
                    CheckResult(
                        "runtime_max_body_bytes",
                        "fail",
                        f"FB_LLM_MAX_BODY_BYTES must be between 8192 and 1048576; got {n_bytes}.",
                    )
                )

    # Validate upstream LLM URLs (HTTPS required in production, no placeholder hosts).
    for var in ("FB_LLM_UPSTREAM_URL", "FB_ANTHROPIC_UPSTREAM_URL"):
        url = env.get(var, "").strip()
        if not url:
            continue
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if not parsed.scheme or not host:
            results.append(CheckResult(var.lower(), "fail", f"{var} is not a valid URL: {url!r}."))
        elif host in PLACEHOLDER_HOSTS or "REPLACE_ME" in url.upper():
            results.append(CheckResult(var.lower(), "fail", f"{var} uses placeholder host ({host})."))
        elif prod and parsed.scheme != "https":
            results.append(CheckResult(var.lower(), "fail", f"{var} must use HTTPS in production (got {parsed.scheme})."))
        else:
            results.append(CheckResult(var.lower(), "pass", f"{var} validated ({parsed.scheme}://{host})."))

    # Validate optional FB_EXTERNAL_SCORER_URL (HTTPS in prod or loopback for local Ollama/vLLM).
    scorer_url = env.get("FB_EXTERNAL_SCORER_URL", "").strip()
    if scorer_url:
        parsed = urlparse(scorer_url)
        host = (parsed.hostname or "").lower()
        if not parsed.scheme or not host:
            results.append(CheckResult("fb_external_scorer_url", "fail", f"FB_EXTERNAL_SCORER_URL is not a valid URL: {scorer_url!r}."))
        elif host in PLACEHOLDER_HOSTS or "REPLACE_ME" in scorer_url.upper():
            results.append(CheckResult("fb_external_scorer_url", "fail", f"FB_EXTERNAL_SCORER_URL uses placeholder host ({host})."))
        elif prod and parsed.scheme != "https" and host not in LOOPBACK_HOSTS:
            results.append(
                CheckResult(
                    "fb_external_scorer_url",
                    "fail",
                    f"FB_EXTERNAL_SCORER_URL must use HTTPS or loopback in production (got {parsed.scheme}://{host}).",
                )
            )
        else:
            results.append(CheckResult("fb_external_scorer_url", "pass", f"FB_EXTERNAL_SCORER_URL validated ({parsed.scheme}://{host})."))

    # Ensure FB_LLM_UPSTREAM_API_KEY is distinct from Firebreak control tokens.
    llm_key = env.get("FB_LLM_UPSTREAM_API_KEY", "").strip()
    if llm_key:
        reused_with = [k for k in ("FB_OPERATOR_TOKEN", "FB_ISSUER_TOKEN", "FB_AGENT_TOKEN") if env.get(k, "") == llm_key]
        if reused_with:
            results.append(
                CheckResult(
                    "runtime_upstream_key_separation",
                    "fail",
                    f"FB_LLM_UPSTREAM_API_KEY must be distinct from {', '.join(reused_with)}.",
                )
            )
        else:
            results.append(
                CheckResult("runtime_upstream_key_separation", "pass", "FB_LLM_UPSTREAM_API_KEY is distinct from gateway tokens.")
            )

    # Warn (never fail) if FB_TOOLS is empty during Day-1 shadow-mode onboarding.
    if not env.get("FB_TOOLS", "").strip():
        results.append(
            CheckResult(
                "runtime_shadow_onboarding",
                "warn",
                "FB_TOOLS is empty; standalone FB_RUNTIME_OS=yes is running in Day-1 shadow/proxy mode.",
            )
        )
    return results


def run_preflight(
    env: Mapping[str, str] | None = None,
    db_path: str | None = None,
    prod: bool = True,
) -> dict[str, Any]:
    e = os.environ if env is None else env
    checks: list[CheckResult] = []
    checks.extend(check_sqlite(db_path))
    checks.extend(check_credentials(e, prod=prod))
    checks.extend(check_enforcement_flags(e, prod=prod))
    checks.append(check_signing_key(e, prod=prod))
    checks.append(check_tools_registry(e, prod=prod))
    checks.extend(check_runtime_os(e, prod=prod))

    n_fail = sum(1 for c in checks if c.status == "fail")
    n_warn = sum(1 for c in checks if c.status == "warn")
    return {
        "ok": n_fail == 0,
        "prod": prod,
        "summary": {"pass": len(checks) - n_fail - n_warn, "warn": n_warn, "fail": n_fail},
        "checks": [asdict(c) for c in checks],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Firebreak Production Deployment Preflight & Security Doctor")
    parser.add_argument("--json", action="store_true", help="Emit JSON report")
    parser.add_argument("--db", default=None, help="Path to SQLite database file to inspect")
    parser.add_argument(
        "--env",
        choices=("production", "dev"),
        default="production",
        help="Strictness profile (default: production)",
    )
    args = parser.parse_args(argv)
    report = run_preflight(db_path=args.db, prod=(args.env == "production"))
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        status_str = "PASS" if report["ok"] else "FAIL"
        s = report["summary"]
        print(f"Firebreak Preflight [{status_str}] (pass={s['pass']} warn={s['warn']} fail={s['fail']})")
        for c in report["checks"]:
            print(f"  [{c['status'].upper():4s}] {c['name']}: {c['message']}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
