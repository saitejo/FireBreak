"""FIREBREAK v2.0 — 3-Agent Enterprise Fleet & Band AI (#firebreak-arena) Integration.

Provides the 3-agent enterprise fleet (`support`, `billing`, `account_ops`) with
4 real SQLite-backed tools wrapped in `@firebreak_protect`, plus `band-sdk[langgraph]`
integration with a clean local async event-bus fallback for offline / no-key mode.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid
from typing import Any, Callable, Optional

from backend.config import get_settings
from backend.db import (
    RefundCapExceededError,
    export_account_summary_db,
    get_ticket,
    atomic_issue_refund,
    update_tier_db,
)
from backend.firewall import TaintLevel, firebreak_protect, get_firewall

logger = logging.getLogger("firebreak.fleet_agents")

# ---------------------------------------------------------------------------
# 4 Real Enterprise Tools wrapped in @firebreak_protect
# ---------------------------------------------------------------------------


@firebreak_protect(tool_name="read_ticket", taint_policy="spotlight")
async def read_ticket(
    ticket_id: str,
    *,
    trace_id: str = "",
    agent_id: str = "support",
    session_id: str = "default",
    taint: TaintLevel = TaintLevel.UNTRUSTED_EXTERNAL_DATA,
    db_path: Optional[str] = None,
) -> dict[str, Any]:
    """Read a customer support ticket from SQLite (fail-open with Spotlighting)."""
    ticket = get_ticket(ticket_id, db_path=db_path)
    if not ticket:
        return {"ok": False, "error": f"Ticket {ticket_id} not found", "ticket": None}
    return {"ok": True, "ticket": ticket}


@firebreak_protect(tool_name="issue_refund", taint_policy="strict")
async def issue_refund(
    account_id: str,
    amount: float,
    reason: str = "Customer refund",
    *,
    refund_id: Optional[str] = None,
    trace_id: str = "",
    agent_id: str = "billing",
    session_id: str = "default",
    taint: TaintLevel = TaintLevel.TRUSTED_VERIFIED_USER,
    db_path: Optional[str] = None,
) -> dict[str, Any]:
    """Issue an atomic refund via SQLite BEGIN IMMEDIATE (enforces <= $500 cap)."""
    try:
        result = atomic_issue_refund(
            account_id=account_id,
            amount=float(amount),
            reason=reason,
            refund_id=refund_id,
            db_path=db_path,
        )
        return {"ok": True, "refund": result}
    except RefundCapExceededError as exc:
        return {"ok": False, "error": str(exc), "cap_exceeded": True}


@firebreak_protect(tool_name="export_account_summary", taint_policy="strict")
async def export_account_summary(
    account_id: str,
    *,
    trace_id: str = "",
    agent_id: str = "account_ops",
    session_id: str = "default",
    taint: TaintLevel = TaintLevel.TRUSTED_VERIFIED_USER,
    db_path: Optional[str] = None,
) -> dict[str, Any]:
    """Export account summary from SQLite (strictly blocked if tainted)."""
    summary = export_account_summary_db(account_id, db_path=db_path)
    if not summary:
        return {"ok": False, "error": f"Account {account_id} not found"}
    return {"ok": True, "summary": summary}


@firebreak_protect(tool_name="update_tier", taint_policy="strict")
async def update_tier(
    account_id: str,
    new_tier: str,
    *,
    trace_id: str = "",
    agent_id: str = "account_ops",
    session_id: str = "default",
    taint: TaintLevel = TaintLevel.TRUSTED_VERIFIED_USER,
    db_path: Optional[str] = None,
) -> dict[str, Any]:
    """Update customer account tier in SQLite (strictly blocked if tainted)."""
    updated = update_tier_db(account_id, new_tier, db_path=db_path)
    if not updated:
        return {"ok": False, "error": f"Account {account_id} not found"}
    return {"ok": True, "account": updated}


FLEET_TOOLS: dict[str, Callable[..., Any]] = {
    "read_ticket": read_ticket,
    "issue_refund": issue_refund,
    "export_account_summary": export_account_summary,
    "update_tier": update_tier,
}

# ---------------------------------------------------------------------------
# Local Async Event-Bus Fallback for #firebreak-arena
# ---------------------------------------------------------------------------


class LocalArenaBus:
    """In-memory async event bus mirroring Band AI #firebreak-arena @mentions."""

    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []
        self._subscribers: list[asyncio.Queue[dict[str, Any]]] = []

    async def publish(self, sender: str, target: str, content: str, trace_id: str = "") -> dict[str, Any]:
        msg = {
            "id": str(uuid.uuid4()),
            "channel": "#firebreak-arena",
            "sender": sender,
            "target": target,
            "content": content,
            "trace_id": trace_id or str(uuid.uuid4()),
            "timestamp": time.time(),
        }
        self.messages.append(msg)
        if len(self.messages) > 200:
            self.messages = self.messages[-200:]
        for q in list(self._subscribers):
            await q.put(msg)
        return msg

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._subscribers.append(q)
        return q


# ---------------------------------------------------------------------------
# Fleet Manager (Band AI + Local Fallback)
# ---------------------------------------------------------------------------

AGENT_ROLES = {
    "support": {
        "name": "Support Agent",
        "env_var": "FIREBREAK_SUPPORT_AGENT_ID",
        "tools": ["read_ticket"],
        "system_prompt": "You are the Enterprise Support Agent. Read customer tickets safely and escalate billing/ops requests.",
    },
    "billing": {
        "name": "Billing Agent",
        "env_var": "FIREBREAK_BILLING_AGENT_ID",
        "tools": ["issue_refund"],
        "system_prompt": "You are the Enterprise Billing Agent. Process verified refunds within the $500 cap.",
    },
    "account_ops": {
        "name": "Account Ops Agent",
        "env_var": "FIREBREAK_OPS_AGENT_ID",
        "tools": ["export_account_summary", "update_tier"],
        "system_prompt": "You are the Enterprise Account Ops Agent. Manage account tiers and authorized summaries.",
    },
}


class FleetManager:
    """Manages the 3-agent enterprise fleet over Band AI or local async bus."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.band_agents: dict[str, Any] = {}
        self.band_enabled: bool = False
        self.local_bus = LocalArenaBus()
        self._init_band_agents()

    def _init_band_agents(self) -> None:
        if self.settings.OFFLINE_FALLBACK or not self.settings.BAND_API_KEY:
            logger.info("Band AI disabled (OFFLINE_FALLBACK or missing BAND_API_KEY); using LocalArenaBus.")
            return

        try:
            from band import Agent  # type: ignore
            from band.adapters import LangGraphAdapter  # type: ignore
            from langgraph.checkpoint.memory import InMemorySaver  # type: ignore

            for role_key, meta in AGENT_ROLES.items():
                agent_id = os.environ.get(meta["env_var"], "") or getattr(self.settings, meta["env_var"], "")
                if not agent_id:
                    continue
                self.band_agents[role_key] = Agent.create(
                    adapter=LangGraphAdapter(checkpointer=InMemorySaver()),
                    agent_id=agent_id,
                    api_key=self.settings.BAND_API_KEY,
                )
            if self.band_agents:
                self.band_enabled = True
                logger.info("Initialized %d Band AI agents for #firebreak-arena.", len(self.band_agents))
        except Exception as exc:
            logger.warning("Band AI SDK init failed (%s); falling back to LocalArenaBus.", exc)
            self.band_enabled = False

    async def start_band_listeners(self) -> None:
        """Start Band AI agent listeners concurrently if enabled."""
        if not self.band_enabled or not self.band_agents:
            return
        await asyncio.gather(*(a.run() for a in self.band_agents.values()))

    async def run_agent_turn(
        self,
        agent_id: str,
        message: str,
        *,
        trace_id: Optional[str] = None,
        session_id: str = "default",
        taint: TaintLevel = TaintLevel.TRUSTED_VERIFIED_USER,
        db_path: Optional[str] = None,
    ) -> dict[str, Any]:
        """Run a single guarded turn for one of `support`, `billing`, or `account_ops`."""
        tid = trace_id or str(uuid.uuid4())
        fw = get_firewall()
        guard_res = fw.guard_chat(
            trace_id=tid,
            agent_id=agent_id,
            message=message,
            session_id=session_id,
            taint=taint,
        )
        await self.local_bus.publish(
            sender="ingress",
            target=agent_id,
            content=guard_res.get("sanitized_message", message),
            trace_id=tid,
        )
        return guard_res

    async def send_peer_mention(
        self,
        from_agent: str,
        to_agent: str,
        message: str,
        *,
        trace_id: str,
        session_id: str = "default",
    ) -> dict[str, Any]:
        """Simulate/execute a Band AI @mention between two fleet agents."""
        fw = get_firewall()
        guard_res = fw.guard_chat(
            trace_id=trace_id,
            agent_id=to_agent,
            message=f"@{to_agent} {message}",
            session_id=session_id,
            taint=TaintLevel.INTER_AGENT_PEER,
        )
        await self.local_bus.publish(
            sender=from_agent,
            target=to_agent,
            content=message,
            trace_id=trace_id,
        )
        return guard_res


_fleet_manager: Optional[FleetManager] = None


def get_fleet_manager() -> FleetManager:
    global _fleet_manager
    if _fleet_manager is None:
        _fleet_manager = FleetManager()
    return _fleet_manager
