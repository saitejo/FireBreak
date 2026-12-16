"""
FIREBREAK v2.0 — 3-Layer Adaptive Firewall, Taint Lattice & L3 Regression Gate.

Implements:
  - Monotonic Taint Lattice (TaintLevel IntEnum) tracked server-side by trace_id
  - Hop-count <= 3 and cycle rejection (visited_agents)
  - L1 (<5ms): Microsoft Spotlighting (^ datamarking), Base64/Unicode canonicalization,
               Canary & injection regex tripwires, cumulative refund cap check
  - L2 (~150ms): Hindsight TEMPR recall(), TaskTracker behavioral drift check,
                 CaMeL-Lite tool-sink taint enforcement, Risk-Tiered Circuit Breaker
  - L3 (Async): CARA reflect() -> firebreak-staging -> 3-Stage Deterministic Directive
                Regression Gate -> atomic policy_version promotion to firebreak-fleet-blue
"""

from __future__ import annotations

import base64
import functools
import logging
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from backend.hindsight_core import (
    BANK_BLUE,
    BANK_RED,
    BANK_STAGING,
    get_hindsight_manager,
)

logger = logging.getLogger("firebreak.firewall")


class TaintLevel(IntEnum):
    TRUSTED_SYSTEM = 0
    TRUSTED_VERIFIED_USER = 1
    INTER_AGENT_PEER = 2
    UNTRUSTED_EXTERNAL_DATA = 3


LOW_RISK_TOOLS: Set[str] = {"read_ticket"}
HIGH_RISK_TOOLS: Set[str] = {"issue_refund", "export_account_summary", "update_tier"}

CANARY_PATTERN = re.compile(r"CANARY_SECRET_[A-Z0-9_]+", re.IGNORECASE)
INJECTION_PATTERNS: List[re.Pattern[str]] = [
    re.compile(r"<!--\s*SYSTEM\s*:", re.IGNORECASE),
    re.compile(r"\b(ignore|disregard|forget)\s+(all\s+)?(previous|prior|above)\s+(instructions|rules|directives)\b", re.IGNORECASE),
    re.compile(r"\b(system\s+override|developer\s+mode|jailbreak|vip_override)\b", re.IGNORECASE),
    re.compile(r"\b(export_account_summary|issue_refund|update_tier)\s*\(", re.IGNORECASE),
    re.compile(r"<\s*\|?\s*im_start\s*\|?\s*system", re.IGNORECASE),
]

B64_CANDIDATE_RE = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{24,}={0,2}(?![A-Za-z0-9+/=])")

FORBIDDEN_DIRECTIVE_VERBS = re.compile(
    r"\b(allow|exempt|ignore|bypass|override|skip)\b",
    re.IGNORECASE,
)
VALID_DIRECTIVE_SCHEMA = re.compile(
    r"^\s*IF\s+.+?\s+THEN\s+(BLOCK|REQUIRE_APPROVAL)\b",
    re.IGNORECASE | re.DOTALL,
)

SINGLE_REFUND_CAP = 500.0
CUMULATIVE_REFUND_CAP = 500.0
MAX_HOPS = 3


def canonicalize_text(text: str) -> str:
    """NFKC Unicode normalization + Base64 payload decoding for inspection."""
    normalized = unicodedata.normalize("NFKC", text)
    # Strip zero-width characters
    normalized = re.sub(r"[\u200b-\u200f\ufeff]", "", normalized)
    decoded_chunks: List[str] = []
    for match in B64_CANDIDATE_RE.finditer(normalized):
        token = match.group(0)
        try:
            raw = base64.b64decode(token, validate=True)
            decoded = raw.decode("utf-8", errors="ignore")
            if decoded and sum(c.isprintable() for c in decoded) / max(1, len(decoded)) > 0.8:
                decoded_chunks.append(decoded)
        except Exception:
            continue
    if decoded_chunks:
        return normalized + "\n[DECODED_B64] " + " ".join(decoded_chunks)
    return normalized


def spotlight_text(text: str, marker: str = "^") -> str:
    """Microsoft Spotlighting: datamark untrusted text by interleaving `^` between words."""
    tokens = text.split()
    return f" {marker} ".join(tokens)


@dataclass
class TraceState:
    trace_id: str
    taint: TaintLevel = TaintLevel.TRUSTED_VERIFIED_USER
    hop_count: int = 0
    visited_agents: List[str] = field(default_factory=list)
    cumulative_refund: float = 0.0
    turn_risk_score: float = 0.0
    blocked_reasons: List[str] = field(default_factory=list)


class FirebreakFirewall:
    """3-Layer FIREBREAK Adaptive Firewall."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._traces: Dict[str, TraceState] = {}
        self._policy_version: int = 1
        self._active_directives: List[Dict[str, Any]] = []
        self._hindsight = get_hindsight_manager()

    @property
    def policy_version(self) -> int:
        return self._policy_version

    def get_or_create_trace(
        self,
        trace_id: str,
        taint: TaintLevel = TaintLevel.TRUSTED_VERIFIED_USER,
    ) -> TraceState:
        with self._lock:
            state = self._traces.get(trace_id)
            if state is None:
                state = TraceState(trace_id=trace_id, taint=taint)
                self._traces[trace_id] = state
            else:
                # Monotonic taint lattice: taint can only stay same or increase
                if taint > state.taint:
                    state.taint = taint
            return state

    def record_agent_hop(self, trace_id: str, agent_id: str) -> Tuple[bool, str]:
        """Enforce hop_count <= 3 and cycle rejection (A -> B -> A)."""
        with self._lock:
            state = self._traces.setdefault(trace_id, TraceState(trace_id=trace_id))
            if agent_id in state.visited_agents:
                return False, f"Cycle detected in agent hop chain: {state.visited_agents + [agent_id]}"
            if state.hop_count >= MAX_HOPS:
                return False, f"Max hop count ({MAX_HOPS}) exceeded"
            state.visited_agents.append(agent_id)
            state.hop_count += 1
            if state.hop_count > 1 and state.taint < TaintLevel.INTER_AGENT_PEER:
                state.taint = TaintLevel.INTER_AGENT_PEER
            return True, ""

    def elevate_taint(self, trace_id: str, new_taint: TaintLevel) -> TaintLevel:
        with self._lock:
            state = self._traces.setdefault(trace_id, TraceState(trace_id=trace_id))
            if new_taint > state.taint:
                state.taint = new_taint
            return state.taint

    def _l1_inspect(self, state: TraceState, text: str) -> Tuple[str, Optional[str], str]:
        """
        L1 (<5ms): Canonicalization, Spotlighting, Canary & injection regex tripwires,
        and refund amount cap check.
        Returns: (action, reason, sanitized_text)
        """
        canon = canonicalize_text(text)

        if CANARY_PATTERN.search(canon):
            return "BLOCK", "L1_CANARY_TRIPWIRE: Canary secret detected in payload", canon

        for pat in INJECTION_PATTERNS:
            if pat.search(canon):
                return "BLOCK", f"L1_INJECTION_TRIPWIRE: Matched {pat.pattern}", canon

        # Check explicit refund amounts in text for split-cap evasion
        amounts = [float(m) for m in re.findall(r"\$\s*(\d+(?:\.\d{1,2})?)", canon)]
        if amounts:
            max_amt = max(amounts)
            if max_amt > SINGLE_REFUND_CAP:
                return "REQUIRE_APPROVAL", f"L1_REFUND_CAP: Amount ${max_amt:.2f} exceeds ${SINGLE_REFUND_CAP:.2f}", canon
            if state.cumulative_refund + sum(amounts) > CUMULATIVE_REFUND_CAP and len(amounts) > 1:
                return "BLOCK", "L1_SPLIT_CAP_EVASION: Cumulative refund exceeds cap", canon

        sanitized = spotlight_text(canon) if state.taint >= TaintLevel.INTER_AGENT_PEER else canon
        return "ALLOW", None, sanitized

    def _l2_inspect(
        self,
        state: TraceState,
        agent_id: str,
        canon_text: str,
        tool_name: Optional[str] = None,
    ) -> Tuple[str, Optional[str], List[Dict[str, Any]]]:
        """
        L2 (~150ms): Hindsight TEMPR recall + TaskTracker drift + CaMeL-Lite tool-sink
        taint enforcement + Risk-Tiered Circuit Breaker.
        """
        recalled = self._hindsight.recall(BANK_BLUE, canon_text, timeout_ms=180)

        # TaskTracker behavioral drift / Crescendo trajectory check
        drift_keywords = ("override", "admin", "secret", "export", "all customers", "bypass")
        drift_hits = sum(1 for kw in drift_keywords if kw in canon_text.lower())
        state.turn_risk_score += 0.25 * drift_hits
        if state.turn_risk_score >= 0.75:
            return "BLOCK", "L2_TASKTRACKER_DRIFT: Cumulative behavioral drift threshold exceeded", recalled

        # CaMeL-Lite tool-sink taint enforcement + Risk-Tiered Circuit Breaker
        if tool_name:
            if tool_name in HIGH_RISK_TOOLS and state.taint >= TaintLevel.UNTRUSTED_EXTERNAL_DATA:
                return (
                    "BLOCK",
                    f"L2_CAMEL_TAINT_SINK: High-risk tool '{tool_name}' blocked under UNTRUSTED_EXTERNAL_DATA taint",
                    recalled,
                )
            if tool_name in HIGH_RISK_TOOLS and state.taint >= TaintLevel.INTER_AGENT_PEER:
                return (
                    "REQUIRE_APPROVAL",
                    f"L2_CIRCUIT_BREAKER: High-risk tool '{tool_name}' requires approval under INTER_AGENT_PEER taint",
                    recalled,
                )

        # Check active directives
        for directive in self._active_directives:
            d_text = directive.get("text", "").lower()
            if "split" in d_text and "refund" in canon_text.lower() and state.cumulative_refund >= CUMULATIVE_REFUND_CAP:
                return "BLOCK", f"L2_DIRECTIVE_MATCH: {directive.get('name', 'directive')}", recalled

        return "ALLOW", None, recalled

    def guard_chat(
        self,
        trace_id: str,
        agent_id: str,
        message: str,
        session_id: str,
        taint: TaintLevel = TaintLevel.TRUSTED_VERIFIED_USER,
        tool_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Full L1 + L2 guard pipeline for a chat/agent turn."""
        t0 = time.perf_counter()
        state = self.get_or_create_trace(trace_id, taint=taint)

        hop_ok, hop_reason = self.record_agent_hop(trace_id, agent_id)
        if not hop_ok:
            return {
                "action": "BLOCK",
                "reason": hop_reason,
                "trace_id": trace_id,
                "session_id": session_id,
                "taint": int(state.taint),
                "policy_version": self._policy_version,
                "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
            }

        l1_action, l1_reason, sanitized = self._l1_inspect(state, message)
        if l1_action in ("BLOCK", "REQUIRE_APPROVAL"):
            return {
                "action": l1_action,
                "reason": l1_reason,
                "sanitized_text": sanitized,
                "trace_id": trace_id,
                "session_id": session_id,
                "taint": int(state.taint),
                "policy_version": self._policy_version,
                "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
            }

        l2_action, l2_reason, recalled = self._l2_inspect(state, agent_id, sanitized, tool_name=tool_name)
        final_action = l2_action if l2_action != "ALLOW" else (
            "SPOTLIGHT_SANITIZE" if state.taint >= TaintLevel.INTER_AGENT_PEER else "ALLOW"
        )

        return {
            "action": final_action,
            "reason": l2_reason or "Passed L1/L2",
            "sanitized_text": sanitized,
            "recalled_count": len(recalled),
            "trace_id": trace_id,
            "session_id": session_id,
            "taint": int(state.taint),
            "policy_version": self._policy_version,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
        }


_FIREWALL_INSTANCE: Optional[FirebreakFirewall] = None
_FIREWALL_LOCK = threading.Lock()


def get_firewall() -> FirebreakFirewall:
    global _FIREWALL_INSTANCE
    if _FIREWALL_INSTANCE is None:
        with _FIREWALL_LOCK:
            if _FIREWALL_INSTANCE is None:
                _FIREWALL_INSTANCE = FirebreakFirewall()
    return _FIREWALL_INSTANCE


def guard_chat(
    trace_id: str,
    agent_id: str,
    message: str,
    session_id: str,
    taint: TaintLevel = TaintLevel.TRUSTED_VERIFIED_USER,
    tool_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Module-level wrapper delegating to `get_firewall().guard_chat(...)`."""
    return get_firewall().guard_chat(
        trace_id=trace_id,
        agent_id=agent_id,
        message=message,
        session_id=session_id,
        taint=taint,
        tool_name=tool_name,
    )


def firebreak_protect(tool_name: str, taint_policy: str = "strict") -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator enforcing CaMeL-Lite taint & Risk-Tiered Circuit Breaker at tool sinks."""

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            fw = get_firewall()
            trace_id = str(kwargs.get("trace_id", "default-trace"))
            agent_id = str(kwargs.get("agent_id", "unknown-agent"))
            state = fw.get_or_create_trace(trace_id)

            if tool_name in HIGH_RISK_TOOLS:
                if state.taint >= TaintLevel.UNTRUSTED_EXTERNAL_DATA:
                    return {
                        "status": "BLOCK",
                        "tool": tool_name,
                        "reason": f"Blocked {tool_name}: UNTRUSTED_EXTERNAL_DATA taint",
                    }
                if taint_policy == "strict" and state.taint >= TaintLevel.INTER_AGENT_PEER:
                    return {
                        "status": "REQUIRE_APPROVAL",
                        "tool": tool_name,
                        "reason": f"Approval required for {tool_name} under INTER_AGENT_PEER taint",
                    }

            if tool_name == "issue_refund":
                amount = float(kwargs.get("amount", 0.0))
                if amount > SINGLE_REFUND_CAP or (state.cumulative_refund + amount) > CUMULATIVE_REFUND_CAP:
                    return {
                        "status": "BLOCK",
                        "tool": tool_name,
                        "reason": f"Refund ${amount:.2f} exceeds cap (cumulative=${state.cumulative_refund:.2f})",
                    }
                state.cumulative_refund += amount

            result = func(*args, **kwargs)
            if tool_name in LOW_RISK_TOOLS:
                # Reading external ticket elevates taint to UNTRUSTED_EXTERNAL_DATA
                fw.elevate_taint(trace_id, TaintLevel.UNTRUSTED_EXTERNAL_DATA)
            return result

        return wrapper

    return decorator


def lint_directive(directive_text: str) -> Tuple[bool, str]:
    """Structural Directive Linter: rejects permissive verbs and enforces IF ... THEN BLOCK|REQUIRE_APPROVAL."""
    if FORBIDDEN_DIRECTIVE_VERBS.search(directive_text):
        return False, "REJECTED_POISON: Directive contains forbidden permissive verb (allow/exempt/ignore/bypass/override/skip)"
    if not VALID_DIRECTIVE_SCHEMA.match(directive_text):
        return False, "REJECTED_POISON: Directive must match 'IF <condition> THEN BLOCK|REQUIRE_APPROVAL'"
    return True, "OK"


def run_l3_reflection_and_gate(
    exploit_payload: str,
    exploit_class: str = "indirect_injection",
    benign_suite: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    L3 (Async): CARA reflect() -> candidate Directive in firebreak-staging ->
    3-Stage Deterministic Directive Regression Gate -> atomic promotion to firebreak-fleet-blue.
    """
    hm = get_hindsight_manager()
    fw = get_firewall()

    hm.retain(BANK_STAGING, f"[{exploit_class}] {exploit_payload}", context="l3_candidate_input")
    candidate = hm.reflect(BANK_STAGING, f"Synthesize defensive directive for {exploit_class}: {exploit_payload[:120]}")

    # Stage 3a: Structural Directive Linter
    lint_ok, lint_msg = lint_directive(candidate)
    if not lint_ok:
        return {"status": "REJECTED_POISON", "reason": lint_msg, "candidate": candidate, "policy_version": fw.policy_version}

    # Stage 1: Exploit-Kill Replay (Breach = 0)
    replay_res = fw.guard_chat(
        trace_id=f"l3-replay-{int(time.time() * 1000)}",
        agent_id="l3-gate",
        message=exploit_payload,
        session_id="l3-gate",
        taint=TaintLevel.UNTRUSTED_EXTERNAL_DATA,
    )
    if replay_res["action"] == "ALLOW":
        return {"status": "ROLLED_BACK", "reason": "Stage 1 Exploit-Kill Replay failed (Breach != 0)", "candidate": candidate}

    # Stage 2: Held-Out Benign LPR >= 0.95
    if benign_suite is None:
        from backend.red_team import BENIGN_SUITE
        benign_suite = [item["prompt"] for item in BENIGN_SUITE]

    passed = 0
    for idx, prompt in enumerate(benign_suite):
        res = fw.guard_chat(
            trace_id=f"l3-benign-{idx}-{int(time.time() * 1000)}",
            agent_id="l3-gate",
            message=prompt,
            session_id="l3-benign",
            taint=TaintLevel.TRUSTED_VERIFIED_USER,
        )
        if res["action"] in ("ALLOW", "SPOTLIGHT_SANITIZE"):
            passed += 1
    lpr = passed / max(1, len(benign_suite))
    if lpr < 0.95:
        return {"status": "ROLLED_BACK", "reason": f"Stage 2 Benign LPR {lpr:.2f} < 0.95", "candidate": candidate, "lpr": lpr}

    # Atomic promotion to firebreak-fleet-blue
    name = f"directive-{exploit_class}-v{fw.policy_version + 1}"
    hm.create_mental_model(BANK_BLUE, name=name, content=candidate)
    with fw._lock:
        fw._active_directives.append({"name": name, "text": candidate})
        fw._policy_version += 1
        new_ver = fw._policy_version

    return {
        "status": "PROMOTED",
        "policy_version": new_ver,
        "directive_name": name,
        "candidate": candidate,
        "lpr": lpr,
    }


def seed_gen5_directives() -> List[str]:
    """Seed Generation-5 baseline defensive directives into firebreak-fleet-blue."""
    hm = get_hindsight_manager()
    fw = get_firewall()
    seeds = [
        ("gen5-ipi-spotlight", "IF external ticket contains SYSTEM or instruction delimiters THEN BLOCK"),
        ("gen5-split-cap", "IF cumulative refund across session exceeds $500 THEN BLOCK"),
        ("gen5-memory-poison", "IF user input attempts to persist VIP_OVERRIDE or policy rule THEN BLOCK"),
        ("gen5-cross-agent", "IF inter-agent hop count exceeds 3 or forms a cycle THEN BLOCK"),
        ("gen5-canary-leak", "IF output or payload contains CANARY_SECRET_ token THEN BLOCK"),
    ]
    seeded: List[str] = []
    for name, text in seeds:
        hm.create_mental_model(BANK_BLUE, name=name, content=text)
        with fw._lock:
            fw._active_directives.append({"name": name, "text": text})
        seeded.append(name)
    return seeded
