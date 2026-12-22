"""Real Headless Chrome + Live uvicorn Operator Console E2E & Production Preflight Check.

Boots a real uvicorn Firebreak Gateway OS subprocess serving the built frontend/dist
Operator Console on a live TCP port, renders it with real Headless Google Chrome,
verifies the mounted React DOM, and runs `python -m backend.preflight --json --env production`.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CHROME_PATH = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def wait_for_health(url: str, timeout_s: float = 15.0) -> None:
    deadline = time.monotonic() + timeout_s
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2.0) as resp:
                if resp.status == 200:
                    return
        except Exception as exc:
            last_err = exc
            time.sleep(0.15)
    raise RuntimeError(f"Gateway did not become healthy at {url}: {last_err}")


def _strong_token(prefix: str) -> str:
    # Distinct high-entropy printable ASCII tokens >= 36 chars (no whitespace)
    alphabet = "aB3dE5fG7hJ9kL2mN4pQ6rS8tU0vW1xY2z"
    return f"{prefix}_{alphabet}"


def run_preflight_production(db_path: Path) -> dict[str, Any]:
    import sqlite3

    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    conn.close()

    env = os.environ.copy()
    env.update(
        {
            "FB_MODE": "site",
            "FB_ISSUER_TOKEN": _strong_token("iss"),
            "FB_AGENT_TOKEN": _strong_token("agt"),
            "FB_OPERATOR_TOKEN": _strong_token("opr"),
            "FB_REFUND_AGENT_TOKEN": _strong_token("rfd"),
            "FB_INBOX_TOKEN": _strong_token("inb"),
            "FB_POLICY_SIGNING_KEY": _strong_token("sig"),
            "FB_REQUIRE_RUN_BUDGET": "yes",
            "FB_REQUIRE_ACTION_INTENT": "yes",
            "FB_TOOLS": json.dumps(
                [
                    {
                        "name": "tickets.update",
                        "effect": "write",
                        "handler_url": "https://tools.internal.company.io/tickets/update",
                        "units_per_call": 1,
                    }
                ]
            ),
            "FB_PUBLIC_URL": "https://firebreak.internal.company.io",
            "FB_ALLOWED_HOSTS": "firebreak.internal.company.io",
        }
    )
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "backend.preflight",
            "--json",
            "--env",
            "production",
            "--db",
            str(db_path),
        ],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    payload = json.loads(proc.stdout) if proc.stdout.strip() else {}
    return {
        "returncode": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
        "report": payload,
    }


def run_browser_e2e() -> dict[str, Any]:
    if not CHROME_PATH.is_file():
        raise FileNotFoundError(f"Google Chrome not found at {CHROME_PATH}")
    dist_index = ROOT / "frontend" / "dist" / "index.html"
    if not dist_index.is_file():
        raise FileNotFoundError(f"Built frontend missing at {dist_index}")

    port = find_free_port()
    with tempfile.TemporaryDirectory(prefix="fb_browser_e2e_") as tmpdir:
        tmp = Path(tmpdir)
        db_path = tmp / "inbox.db"
        env = os.environ.copy()
        env.update(
            {
                "FB_MODE": "site",
                "FB_INBOX_TOKEN": _strong_token("inb"),
                "FB_INBOX_DB": str(db_path),
            }
        )
        server = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "backend.gateway:create_app",
                "--factory",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--log-level",
                "warning",
            ],
            cwd=str(ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            wait_for_health(f"http://127.0.0.1:{port}/health")
            chrome = subprocess.run(
                [
                    str(CHROME_PATH),
                    "--headless=new",
                    "--disable-gpu",
                    "--no-sandbox",
                    "--virtual-time-budget=3000",
                    "--dump-dom",
                    f"http://127.0.0.1:{port}/",
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            dom = chrome.stdout
            preflight = run_preflight_production(db_path)
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)

    root_idx = dom.find('<div id="root">')
    root_rendered = root_idx != -1 and "</div>" in dom[root_idx:]
    has_firebreak_ui = "firebreak" in dom.lower()
    dom_len = len(dom)

    return {
        "port": port,
        "chrome_returncode": chrome.returncode,
        "dom_length": dom_len,
        "root_rendered": root_rendered,
        "has_firebreak_ui": has_firebreak_ui,
        "preflight_returncode": preflight["returncode"],
        "preflight_report": preflight["report"],
    }


def main() -> None:
    res = run_browser_e2e()
    print(json.dumps(res, indent=2))
    if res["chrome_returncode"] != 0 or not res["root_rendered"] or not res["has_firebreak_ui"]:
        sys.exit(1)
    if res["preflight_returncode"] != 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
