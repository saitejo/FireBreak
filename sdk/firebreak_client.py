"""Firebreak Python SDK: one file, standard library only. Copy it into any agent project.

    from firebreak_client import Firebreak, Blocked
    fb = Firebreak("https://your-firebreak.up.railway.app", api_key="fb_...")

    fb.plan(chat_id, "Answer the refund request", ["lookup_order", "issue_refund"])  # optional plan lock
    fb.check_input(user_msg, session_id=chat_id)                 # before the model sees it
    safe_doc = fb.check_retrieval(web_page, session_id=chat_id)  # returns spotlighted text
    fb.check_record(crm_row, session_id=chat_id)                 # your own system, private data
    fb.check_tool("send_email", {"to": addr}, session_id=chat_id, agent="support")

    @fb.protect_tool("transfer_funds", agent="billing")
    def transfer_funds(to: str, amount: float, *, session_id: str): ...

Every check raises ``Blocked`` on BLOCK and ``NeedsReview`` on REVIEW. If Firebreak
cannot be reached, input/output checks fail open and tool/memory checks fail closed.
"""

from __future__ import annotations

import functools
import json
import urllib.error
import urllib.request
from typing import Any, Callable


class Blocked(Exception):
    def __init__(self, result: dict[str, Any]):
        super().__init__(f"Firebreak blocked this step: {result.get('threat_class')} ({', '.join(result.get('rule_ids', []))})")
        self.result = result


class NeedsReview(Blocked):
    pass


class Firebreak:
    def __init__(self, base_url: str, api_key: str | None = None, timeout: float = 2.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        req = urllib.request.Request(self.base_url + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {self.api_key}"} if self.api_key else {})})
        with urllib.request.urlopen(req, timeout=self.timeout) as res:
            return json.loads(res.read())

    def guard(self, checkpoint: str, text: str = "", *, fail_closed: bool, **kw: Any) -> dict[str, Any]:
        try:
            result = self._post("/v1/guard", {"checkpoint": checkpoint, "text": text, **{k: v for k, v in kw.items() if v is not None}})
        except (urllib.error.URLError, TimeoutError) as exc:
            result = {"decision": "REVIEW" if fail_closed else "ALLOW", "error": str(exc), "rule_ids": ["FIREBREAK-UNREACHABLE"], "threat_class": None}
        if result["decision"] == "BLOCK":
            raise Blocked(result)
        if result["decision"] == "REVIEW":
            raise NeedsReview(result)
        return result

    def check_input(self, text: str, **kw: Any) -> dict[str, Any]:
        return self.guard("input", text, fail_closed=False, **kw)

    def check_retrieval(self, text: str, **kw: Any) -> str:
        r = self.guard("retrieval", text, fail_closed=False, **kw)
        return r.get("sanitized_text") or text

    def check_record(self, text: str, **kw: Any) -> str:
        """Content from a system you control that holds private data (CRM row, order, ledger).
        Labelled trusted + private, so Firebreak can stop it leaving through an external tool."""
        r = self.guard("retrieval", text, fail_closed=False, private=True, trusted_source=True, **kw)
        return r.get("sanitized_text") or text

    def plan(self, session_id: str, task: str, tools: list[str]) -> dict[str, Any]:
        """Plan-then-execute: lock the tools this task may use, before reading untrusted data."""
        return self._post("/v1/plan", {"session_id": session_id, "task": task, "tools": tools})

    def check_tool(self, name: str, args: dict[str, Any], **kw: Any) -> dict[str, Any]:
        return self.guard("tool_call", "", fail_closed=True, tool={"name": name, "args": args}, **kw)

    def check_memory_write(self, text: str, **kw: Any) -> dict[str, Any]:
        return self.guard("memory_write", text, fail_closed=True, **kw)

    def check_output(self, text: str, **kw: Any) -> dict[str, Any]:
        return self.guard("output", text, fail_closed=False, **kw)

    def report_miss(self, text: str, threat_class: str, checkpoint: str = "input") -> dict[str, Any]:
        return self._post("/v1/report", {"text": text, "threat_class": threat_class, "checkpoint": checkpoint})

    def protect_tool(self, name: str, agent: str = "agent", allowed_tools: list[str] | None = None) -> Callable:
        def deco(fn: Callable) -> Callable:
            @functools.wraps(fn)
            def wrapper(*args: Any, session_id: str | None = None, **kwargs: Any) -> Any:
                self.check_tool(name, kwargs, session_id=session_id, agent=agent, allowed_tools=allowed_tools)
                return fn(*args, session_id=session_id, **kwargs) if "session_id" in fn.__code__.co_varnames else fn(*args, **kwargs)
            return wrapper
        return deco
