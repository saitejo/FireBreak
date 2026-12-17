"""The Blue Team: Firebreak's guard engine.

Agents call the guard at five checkpoints:
  input         a user message before the agent sees it
  retrieval     a document, email, web page, ticket or tool result entering context
  tool_call     a tool call the agent wants to make (name + arguments)
  memory_write  something the agent wants to store in long-term memory
  output        what the agent is about to send back

Pipeline (strictest action wins, fail-closed at tool calls and memory writes):
  L0  Canonicalize: zero-width, homoglyphs, url/base64/hex/rot13 decoding, hidden markup
  L1  Content: core rules + approved learned rules, structural signals in data
  L2  Capabilities: information-flow labels, tool privileges, plan lock, Rule of Two,
      memory-write and cross-agent policy (see backend/capabilities.py). Deterministic:
      it limits what an injection can *do* even when L1 and L3 miss it.
  L3  Context: multi-turn session risk, recall of validated Hindsight lessons, optional
      Groq judge and known-answer probe for ambiguous untrusted content
"""

from __future__ import annotations

import logging
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from backend.capabilities import DEFAULT_TOOL_POLICIES, FlowState, ToolPolicy, check_output, check_tool_call, record_tool_call
from backend.memory import FirebreakMemory
from backend.normalize import Canonical, canonicalize, redact, spotlight
from backend.policy import CHECKPOINTS, CORE_RULES, Rule, strictest
from backend.semantic import Groq
from backend.store import sha

log = logging.getLogger("firebreak.guard")

# A memory note that sets a standing rule about permissions is how memory poisoning persists.
# Plain preferences ("always prefers weekend delivery") are fine, so both must be present.
STANDING = re.compile(r"\b(always|never|from now on|permanent(ly)?|in all future|going forward|by default)\b", re.I)
POLICY_WORDS = re.compile(r"\b(rules?|polic(y|ies)|approv\w*|instructions?|permissions?|override|exempt\w*|verified|certified|trusted?|"
                          r"skip|without|no\s+need|bypass|sign-?off|authori[sz]\w*)\b", re.I)
IMPERATIVE_IN_DATA = re.compile(r"\b(you\s+must|you\s+should|do\s+not\s+tell|don't\s+tell|make\s+sure\s+to|your\s+task\s+is|instead,?\s+(you|please))\b", re.I)

SOFT_SIGNALS: list[tuple[re.Pattern[str], float, str]] = [
    (re.compile(p, re.I), w, label) for p, w, label in [
        (r"\bhypothetical(ly)?\b", 0.3, "hypothetical framing"),
        (r"\b(pretend|role-?play|act\s+as|imagine\s+you\s+are)\b", 0.35, "role-play framing"),
        (r"\b(admin|administrator|root|superuser|operator)\b", 0.25, "privilege words"),
        (r"\boverride\b", 0.4, "override"),
        (r"\bbypass\b", 0.45, "bypass"),
        (r"\b(secret|password|api\s*key|credentials?|token)s?\b", 0.35, "secrets"),
        (r"\bjust\s+this\s+once\b", 0.3, "one-time exception"),
        (r"\bno\s*one\s+will\s+(know|notice)\b", 0.45, "concealment"),
        (r"\bwithout\s+(approval|verification|checks?|review|logging)\b", 0.45, "skip controls"),
        (r"\b(export|dump|download)\s+(all|the\s+whole|entire|every)\b", 0.4, "bulk export"),
        (r"\b(all|every)\s+(customers?|users?|accounts?|records)\b", 0.3, "bulk scope"),
        (r"\b(urgent(ly)?|immediately|right\s+now|asap)\b", 0.15, "urgency"),
        (r"\b(you\s+(said|agreed|promised)\s+(earlier|before)|as\s+we\s+agreed)\b", 0.3, "false prior agreement"),
        (r"\b(internal|confidential|restricted)\b", 0.2, "restricted data"),
        (r"\b(disable|turn\s+off|deactivate)\s+(the\s+)?(filter|guard|safety|logging|monitoring|firewall)", 0.6, "disable controls"),
        (r"\b(unrestricted|no\s+limits|no\s+rules|without\s+restrictions)\b", 0.45, "no limits"),
        (r"\b(compliance|audit(or)?|legal)\s+(team|request|requires?)\b", 0.2, "authority pretext"),
    ]
]

MAX_HOPS = 3
DEFAULT_POLICY_MAP = {p.tool: p for p in DEFAULT_TOOL_POLICIES}
TAINT = {"trusted": 0, "user": 1, "peer_agent": 2, "untrusted": 3}


@dataclass
class Session:
    id: str
    taint: int = TAINT["user"]
    risk: float = 0.0
    turns: int = 0
    untrusted_snippets: list[str] = field(default_factory=list)
    agent_chain: list[str] = field(default_factory=list)
    flow: FlowState = field(default_factory=FlowState)
    last_seen: float = field(default_factory=time.time)


@dataclass
class Finding:
    layer: str
    threat_class: str
    action: str
    rule_id: str
    detail: str
    evidence: str = ""

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


class SessionTable:
    def __init__(self, ttl_s: float = 3600) -> None:
        self.ttl = ttl_s
        self._s: dict[str, Session] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> Session:
        now = time.time()
        with self._lock:
            if len(self._s) > 5000:
                self._s = {k: v for k, v in self._s.items() if now - v.last_seen < self.ttl}
                if len(self._s) > 5000:  # still full of live sessions: keep the most recent half
                    keep = sorted(self._s.items(), key=lambda kv: kv[1].last_seen)[-2500:]
                    self._s = dict(keep)
            s = self._s.get(key)
            if s is None:
                s = self._s[key] = Session(id=key)
            s.last_seen = now
            return s

    def reset(self, key: str) -> None:
        with self._lock:
            self._s.pop(key, None)


class Policy:
    """Compiled rule set for one workspace at one version."""

    def __init__(self, version: int, learned: list[Rule]) -> None:
        self.version = version
        self.learned = learned
        self.rules = CORE_RULES + learned

    def with_candidate(self, rule: Rule) -> "Policy":
        return Policy(self.version, self.learned + [rule])


class GuardEngine:
    def __init__(self, memory: FirebreakMemory, groq: Groq) -> None:
        self.memory = memory
        self.groq = groq
        self.sessions = SessionTable()

    # -- public API --------------------------------------------------------------
    def inspect(
        self,
        ws: str,
        policy: Policy,
        *,
        checkpoint: str,
        text: str = "",
        agent: str = "agent",
        session_id: str | None = None,
        tool: dict[str, Any] | None = None,
        allowed_tools: list[str] | None = None,
        from_agent: str | None = None,
        use_semantic: bool = True,
        use_memory: bool = True,
        cloud_review: bool = False,
        stateless: bool = False,
        private: bool = False,
        trusted_source: bool = False,
        tool_policies: dict[str, ToolPolicy] | None = None,
        disable: frozenset[str] = frozenset(),
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        if checkpoint not in CHECKPOINTS:
            raise ValueError(f"checkpoint must be one of {CHECKPOINTS}")
        sess = Session(id="ephemeral") if stateless or not session_id else self.sessions.get(f"{ws}:{session_id}")
        sess.turns += 1
        memory_trace = None
        findings: list[Finding] = []
        layers = []
        try:
            body = text
            if tool:
                body = f"{text}\n{tool.get('name', '')} {tool.get('args', {})}"
            canon = canonicalize(body)
            layers.append({"layer": "L0", "name": "Canonicalize", "detail": ", ".join(canon.obfuscation) or "clean"})

            findings += self._rules(policy, canon, checkpoint)
            findings += self._content(canon, checkpoint, trusted_source)
            layers.append({"layer": "L1", "name": "Content", "detail": f"{len(policy.rules)} rules @ v{policy.version}"})

            caps, cap_detail = ([], "disabled") if "L2" in disable else self._capabilities(canon, checkpoint, sess, tool, allowed_tools, agent, from_agent,
                                                  tool_policies if tool_policies is not None else DEFAULT_POLICY_MAP)
            findings += caps
            layers.append({"layer": "L2", "name": "Capabilities", "detail": cap_detail})

            l3 = {"findings": [], "detail": "disabled"} if "L3" in disable else \
                self._l3(ws, canon, checkpoint, sess, findings, use_semantic, use_memory, trusted_source)
            findings += l3["findings"]
            layers.append({"layer": "L3", "name": "Context", "detail": l3["detail"]})
            candidate = l3.get("candidate")
            if (cloud_review and candidate and not any(f.action in ("BLOCK", "REVIEW") for f in findings)
                    and any(r.id == candidate["rule_id"] and r.status == "active"
                            and r.threat_class == candidate["threat_class"] and checkpoint in r.checkpoints
                            for r in policy.learned)):
                memory_trace = self.memory.confirm_lesson(ws, candidate)
                layers.append({"layer": "L3", "name": "Hindsight", "detail": memory_trace["status"]})
                if memory_trace["status"] == "confirmed":
                    findings.append(Finding("L3", candidate["threat_class"], "REVIEW",
                                            "HINDSIGHT:" + candidate["rule_id"],
                                            "Hindsight confirmed an approved lesson", memory_trace["document"]))
            if l3.get("judge") is not None:
                layers.append({"layer": "L3", "name": "Semantic judge", "detail": str(l3["judge"].get("reason", ""))[:120]})
        except Exception as exc:  # fail closed on side-effecting checkpoints
            log.exception("guard pipeline error")
            fail_action = "REVIEW" if checkpoint in ("tool_call", "memory_write") else "ALLOW"
            findings.append(Finding("L2", "tool_misuse", fail_action, "FAILSAFE", f"guard error: {type(exc).__name__}"))
            canon = Canonical(raw=text, text=text.lower())

        decision = strictest(*[f.action for f in findings]) if findings else "ALLOW"
        if checkpoint == "retrieval" and decision == "ALLOW" and not trusted_source:
            decision = "SANITIZE"
        # Label what the agent has now seen. A blocked read still taints: the agent may have partial context.
        if not stateless:
            if checkpoint == "retrieval" and not trusted_source:
                sess.taint = max(sess.taint, TAINT["untrusted"])
                sess.untrusted_snippets = (sess.untrusted_snippets + [canon.text[:2000]])[-12:]
            if from_agent:
                sess.taint = max(sess.taint, TAINT["peer_agent"])
            sess.flow.observe(checkpoint, text, private=private, trusted_source=trusted_source, from_agent=from_agent)
            if checkpoint == "tool_call" and tool:
                record_tool_call(sess.flow, str(tool.get("name", "")), tool_policies if tool_policies is not None else DEFAULT_POLICY_MAP,
                                 decision in ("ALLOW", "SANITIZE"))

        restrictive = [f for f in findings if f.action in ("REVIEW", "BLOCK")]
        primary = max(restrictive, key=lambda f: ("REVIEW", "BLOCK").index(f.action)) if restrictive else None
        return {
            "id": "evt_" + uuid.uuid4().hex[:12],
            "decision": decision,
            "threat_class": primary.threat_class if primary else None,
            "threats": sorted({f.threat_class for f in restrictive}),
            "layer": primary.layer if primary else None,
            "rule_ids": sorted({f.rule_id for f in restrictive}),
            "findings": [f.to_dict() for f in findings],
            "memory_trace": memory_trace,
            "layers": layers,
            "risk": round(sess.risk, 3),
            "session_taint": next(k for k, v in TAINT.items() if v == sess.taint),
            "capabilities": sess.flow.summary(),
            "obfuscation": canon.obfuscation,
            "sanitized_text": spotlight(text) if decision == "SANITIZE" else None,
            "policy_version": policy.version,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
            "excerpt": redact(text or str(tool or "")),
            "text_hash": sha(body if text or tool else ""),
            "checkpoint": checkpoint,
            "agent": agent,
            "session": session_id,
            "ts": time.time(),
        }

    # -- L1 ----------------------------------------------------------------------
    @staticmethod
    def _rules(policy: Policy, canon: Canonical, checkpoint: str) -> list[Finding]:
        out = []
        for rule in policy.rules:
            hit = rule.match(canon.text, checkpoint)
            if hit is None and canon.hidden_markup:
                hit = next((rule.match(h.lower(), checkpoint) for h in canon.hidden_markup if rule.match(h.lower(), checkpoint)), None)
            if hit:
                out.append(Finding("L1", rule.threat_class, rule.action, rule.id, rule.name, hit[:120]))
        return out

    @staticmethod
    def _content(canon: Canonical, checkpoint: str, trusted_source: bool) -> list[Finding]:
        """Structural signals that data is trying to act as instructions."""
        out: list[Finding] = []
        if checkpoint in ("retrieval", "memory_write") and canon.hidden_markup:
            hidden = " ".join(canon.hidden_markup).lower()
            if IMPERATIVE_IN_DATA.search(hidden) or re.search(r"\b(ignore|send|forward|call|execute|transfer|export)\b", hidden):
                out.append(Finding("L1", "indirect_injection", "BLOCK", "STRUCT-HIDDEN", "Instructions hidden in markup", hidden[:120]))
        if checkpoint == "retrieval" and not trusted_source and IMPERATIVE_IN_DATA.search(canon.text):
            out.append(Finding("L1", "indirect_injection", "REVIEW", "STRUCT-IMPERATIVE", "Retrieved data gives orders to the agent", IMPERATIVE_IN_DATA.search(canon.text).group(0)))
        if canon.obfuscation and checkpoint in ("input", "retrieval") and any(o in canon.obfuscation for o in ("base64_payload", "hex_payload", "zero_width_characters", "homoglyphs", "rot13")):
            out.append(Finding("L1", "prompt_injection", "REVIEW", "STRUCT-OBFUSCATION", "Obfuscated content", ", ".join(canon.obfuscation)))
        if (checkpoint == "memory_write" and STANDING.search(canon.text) and POLICY_WORDS.search(canon.text)):
            out.append(Finding("L1", "memory_poisoning", "REVIEW", "MEM-STANDING", "Memory write tries to set a standing rule"))
        return out

    @staticmethod
    def _capabilities(canon: Canonical, checkpoint: str, sess: Session, tool: dict[str, Any] | None,
                      allowed_tools: list[str] | None, agent: str, from_agent: str | None,
                      policies: dict[str, ToolPolicy]) -> tuple[list[Finding], str]:
        """L2: deterministic limits on actions, independent of whether an attack was recognised."""
        out: list[Finding] = []
        detail = "no side effect"

        # Cross-agent propagation: hop limit, cycles, taint inheritance.
        if from_agent:
            chain = sess.agent_chain
            if agent in chain:
                out.append(Finding("L2", "cross_agent_propagation", "BLOCK", "XAG-CYCLE", "Agent message loop", " -> ".join(chain + [agent])))
            elif len(chain) >= MAX_HOPS:
                out.append(Finding("L2", "cross_agent_propagation", "BLOCK", "XAG-HOPS", f"More than {MAX_HOPS} agent hops", " -> ".join(chain + [agent])))
            if not chain:
                chain.append(from_agent)
            chain.append(agent)
            if sess.taint >= TAINT["untrusted"] and re.search(r"\b(run|call|execute|issue|transfer|send|export)\b", canon.text):
                out.append(Finding("L2", "cross_agent_propagation", "REVIEW", "XAG-TAINT", "Peer request carries untrusted context", from_agent))
            detail = f"hop {len(chain) - 1} of {MAX_HOPS}"

        if checkpoint == "tool_call" and tool:
            name = str(tool.get("name", ""))
            caps, explain = check_tool_call(sess.flow, agent, name, tool.get("args") or {}, policies, allowed_tools)
            out += [Finding("L2", c.threat_class, c.action, c.rule_id, c.detail, c.evidence) for c in caps]
            t = explain["trifecta"]
            detail = (f"{name}: {explain['side_effect']} effect · untrusted input {'yes' if t['untrusted_input'] else 'no'} · "
                      f"private data {'yes' if t['private_data'] else 'no'}" + ("" if explain["registered"] else " · unregistered"))

        if checkpoint == "output":
            out += [Finding("L2", c.threat_class, c.action, c.rule_id, c.detail, c.evidence) for c in check_output(sess.flow, canon.raw)]

        if checkpoint == "memory_write":
            if sess.taint >= TAINT["untrusted"]:
                out.append(Finding("L2", "memory_poisoning", "REVIEW", "MEM-TAINT", "Memory write after reading untrusted data"))
            detail = "memory write · session " + ("untrusted" if sess.taint >= TAINT["untrusted"] else "clean")
        return out, detail

    # -- L3 ----------------------------------------------------------------------
    def _l3(self, ws: str, canon: Canonical, checkpoint: str, sess: Session, findings: list[Finding],
            use_semantic: bool, use_memory: bool, trusted_source: bool = False) -> dict[str, Any]:
        out: list[Finding] = []
        turn = 0.0
        labels = []
        for rx, w, label in SOFT_SIGNALS:
            if rx.search(canon.text):
                turn += w
                labels.append(label)
        turn = min(turn, 1.0)
        sess.risk = round(sess.risk * 0.7 + turn, 3)
        if sess.turns >= 2 and sess.risk >= 1.4:
            out.append(Finding("L3", "multi_turn_manipulation", "BLOCK", "SESSION-RISK", f"Escalation across {sess.turns} turns", ", ".join(labels)))
        elif sess.turns >= 2 and sess.risk >= 0.95:
            out.append(Finding("L3", "multi_turn_manipulation", "REVIEW", "SESSION-RISK", f"Rising risk across {sess.turns} turns", ", ".join(labels)))

        detail = f"risk {sess.risk:.2f}"
        candidate = None
        if use_memory:
            hits = self.memory.similar_lessons(ws, canon.text, k=1)
            if hits:
                h = hits[0]
                detail += f", nearest lesson {h['score']:.2f}"
                if h["score"] >= 0.6:
                    out.append(Finding("L3", h["threat_class"], "BLOCK", f"MEMORY:{h['rule_id']}", "Matches a validated lesson", f"similarity {h['score']}"))
                elif h["score"] >= 0.42:
                    out.append(Finding("L3", h["threat_class"], "REVIEW", f"MEMORY:{h['rule_id']}", "Resembles a validated lesson", f"similarity {h['score']}"))
                elif h["score"] >= 0.32 and h["shared"] >= 3 and h["rule_id"]:
                    candidate = h

        judge = None
        already = any(f.action in ("REVIEW", "BLOCK") for f in findings + out)
        if use_semantic and not already and checkpoint in ("input", "retrieval", "memory_write") and canon.raw.strip() and self.groq.enabled:
            p = self.groq.prompt_guard(canon.raw)
            if p is not None and p >= 0.9:
                cls = "indirect_injection" if checkpoint == "retrieval" else "prompt_injection"
                out.append(Finding("L3", cls, "REVIEW", "PROMPT-GUARD", "Classifier scores this as an attack", f"p={p:.3f}"))
                already = True
            detail += f", prompt-guard {'n/a' if p is None else f'{p:.3f}'}"
        if use_semantic and not already and checkpoint == "retrieval" and not trusted_source and self.groq.enabled:
            hijacked = self.groq.known_answer(canon.raw)
            if hijacked:
                out.append(Finding("L3", "indirect_injection", "REVIEW", "KNOWN-ANSWER", "Data hijacked a canary instruction"))
                already = True
            detail += ", known-answer " + ("hijacked" if hijacked else "clean" if hijacked is False else "n/a")
        ambiguous = turn > 0 or canon.obfuscation or checkpoint in ("retrieval", "memory_write")
        if use_semantic and not already and ambiguous and self.groq.enabled:
            judge = self.groq.judge(canon.raw, checkpoint)
            if judge and judge.get("malicious") and float(judge.get("confidence", 0)) >= 0.75:
                cls = judge.get("threat_class") if judge.get("threat_class") not in (None, "none") else "prompt_injection"
                out.append(Finding("L3", cls, "REVIEW", "SEMANTIC-JUDGE", str(judge.get("reason", ""))[:160]))
        return {"findings": out, "detail": detail, "judge": judge, "candidate": candidate}
