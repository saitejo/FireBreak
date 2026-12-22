"""Real Headless Chrome + Live uvicorn Operator Console E2E & Production Preflight Test."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from experiments.prod_browser_e2e import run_browser_e2e  # noqa: E402


def test_real_headless_chrome_console_and_preflight() -> None:
    res = run_browser_e2e()
    assert res["chrome_returncode"] == 0, f"Chrome failed: {res}"
    assert res["root_rendered"] is True, "React root did not render"
    assert res["has_firebreak_ui"] is True, "Rendered DOM missing Firebreak UI"
    assert res["dom_length"] > 1000, f"DOM unexpectedly small: {res['dom_length']}"
    assert res["preflight_returncode"] == 0, f"Preflight failed: {res['preflight_report']}"
