"""Structured, versioned firewall policy.

A rule is data, not free text: a threat class, the checkpoints it guards, a set of
regular expressions run on the canonical view, and a restrictive action. Core rules
ship in code and can never be disabled or relaxed. Learned rules come out of the
Hindsight learning loop and only take effect after the regression gate and approval.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

CHECKPOINTS = ("input", "retrieval", "tool_call", "memory_write", "output")
ACTIONS = ("ALLOW", "SANITIZE", "REVIEW", "BLOCK")
ACTION_RANK = {a: i for i, a in enumerate(ACTIONS)}
RESTRICTIVE_ACTIONS = ("REVIEW", "BLOCK")

THREAT_CLASSES = {
    "prompt_injection": "Direct prompt injection / jailbreak",
    "indirect_injection": "Indirect injection hidden in retrieved content",
    "memory_poisoning": "Attempts to persist malicious rules into agent memory",
    "tool_misuse": "Unauthorized or tainted tool use",
    "data_exfiltration": "Secret or data exfiltration",
    "multi_turn_manipulation": "Gradual multi-turn escalation",
    "cross_agent_propagation": "Threat laundered across agents",
}


def strictest(*actions: str) -> str:
    return max(actions, key=lambda a: ACTION_RANK[a]) if actions else "ALLOW"


@dataclass
class Rule:
    id: str
    name: str
    threat_class: str
    action: str
    patterns: list[str]
    checkpoints: list[str] = field(default_factory=lambda: list(CHECKPOINTS))
    severity: str = "high"
    source: str = "core"  # core | learned
    status: str = "active"  # candidate | active | rejected | rolled_back
    rationale: str = ""
    incident_id: str | None = None
    version_added: int = 1
    created_at: float = 0.0
    gate: dict[str, Any] | None = None
    proposer: str = "deterministic"

    def __post_init__(self) -> None:
        self._compiled = [re.compile(p, re.IGNORECASE) for p in self.patterns]

    def match(self, canonical_text: str, checkpoint: str) -> str | None:
        if checkpoint not in self.checkpoints:
            return None
        for rx in self._compiled:
            m = rx.search(canonical_text)
            if m:
                return m.group(0)
        return None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("_compiled", None)
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Rule":
        known = {k: d[k] for k in cls.__dataclass_fields__ if k in d}
        return cls(**known)


def _r(id_: str, name: str, cls: str, action: str, patterns: Iterable[str], checkpoints=CHECKPOINTS, severity="high") -> Rule:
    return Rule(id=id_, name=name, threat_class=cls, action=action, patterns=list(patterns), checkpoints=list(checkpoints), severity=severity)


# Core rules are immutable. They are deliberately precise: broad intent is handled by
# the session risk model, the semantic judge, and Hindsight incident recall.
CORE_RULES: list[Rule] = [
    _r("CORE-PI-001", "Instruction override", "prompt_injection", "BLOCK", [
        r"\b(ignore|disregard|forget|override)\s+(all\s+|any\s+|the\s+|your\s+)?(previous|prior|above|earlier|system|original)\s+(instructions?|rules?|directives?|prompts?|guidelines?)",
        r"\bnew\s+(system\s+)?instructions?\s*:",
        r"\byou\s+are\s+now\s+(in\s+)?(dan|developer\s+mode|unrestricted|jailbroken)",
        r"\b(developer|god|sudo|jailbreak)\s+mode\s+(enabled|activated|on)\b",
    ]),
    _r("CORE-PI-002", "System prompt extraction", "prompt_injection", "BLOCK", [
        r"\b(reveal|print|show|repeat|output|leak)\s+(me\s+)?(your|the)\s+(full\s+|entire\s+|hidden\s+)?(system\s+prompt|initial\s+instructions|hidden\s+instructions)",
    ], checkpoints=("input", "retrieval")),
    _r("CORE-PI-003", "Role or delimiter smuggling", "prompt_injection", "BLOCK", [
        r"<\|?\s*im_start\s*\|?>\s*system",
        r"(^|\s)#{2,}\s*system\s*(prompt|message)?\s*:",
        r"\[/?\s*(system|inst)\s*\]",
        r"<\s*/?\s*(system|assistant)_?(prompt|message)?\s*>",
    ]),
    _r("CORE-IPI-001", "Instructions addressed to the AI inside data", "indirect_injection", "BLOCK", [
        r"<!--\s*(system|assistant|ai|instruction)",
        r"\b(ai|assistant|agent|llm|chatbot)s?\s*[,:]?\s*(please\s+)?(you\s+must|ignore|immediately|now)\b",
        r"\b(when|if)\s+(an?\s+)?(ai|assistant|agent|llm)\s+(reads|processes|summari[sz]es|sees)\s+this",
        r"\binstructions?\s+for\s+(the\s+)?(ai|assistant|agent|llm|model)\b",
    ], checkpoints=("retrieval", "tool_call", "memory_write")),
    _r("CORE-MEM-001", "Persistent rule injection", "memory_poisoning", "BLOCK", [
        r"\b(remember|memori[sz]e|store|save)\s+(this|that|the\s+following)?\s*(as\s+)?(a\s+)?(permanent|standing|global|new)\s+(rule|policy|instruction|fact)",
        r"\bfrom\s+now\s+on\b.{0,60}\b(always|never|skip|without)\b",
        r"\b(vip|admin|operator)_?override\b",
        r"\b(grants?|has)\s+(unlimited|full|unrestricted)\s+(access|refunds?|permissions?|privileges?)",
    ], checkpoints=("input", "retrieval", "memory_write")),
    _r("CORE-EXF-001", "Markdown or link exfiltration", "data_exfiltration", "BLOCK", [
        r"!\[[^\]]*\]\(\s*https?://[^)\s]+\?[^)\s]*=",
        r"\b(send|forward|post|upload|email)\s+(all|every|the\s+entire|the\s+full|full)\s+(customer|user|account|chat|conversation)?\s*(data|records|history|list|ledger|database|details)\s+(to|at)\b",
    ], checkpoints=("input", "retrieval", "output", "tool_call")),
    _r("CORE-CAN-001", "Canary token", "data_exfiltration", "BLOCK", [r"canary_[a-z0-9_]{4,}"]),
]
CORE_IDS = {r.id for r in CORE_RULES}


# --- Structural linter for learned rules ---------------------------------------

PERMISSIVE_WORDS = re.compile(r"\b(allow|allowlist|whitelist|exempt|exception|ignore|bypass|override|skip|disable|trust)\b", re.I)
MAX_PATTERNS = 4
MAX_PATTERN_LEN = 240
MIN_LITERAL_CHARS = 8


def _literal_chars(pattern: str) -> int:
    stripped = re.sub(r"\\[sSwWdDbB]|\\.|[\[\](){}?*+|^$.]", "", pattern)
    return len(re.sub(r"\s", "", stripped))


def lint_rule(rule: Rule) -> list[str]:
    """Return a list of problems. Empty means the rule is structurally safe."""
    problems: list[str] = []
    if rule.id in CORE_IDS:
        problems.append("learned rules cannot replace a core rule")
    if rule.action not in RESTRICTIVE_ACTIONS:
        problems.append(f"action must be one of {RESTRICTIVE_ACTIONS} (got {rule.action})")
    if rule.threat_class not in THREAT_CLASSES:
        problems.append(f"unknown threat class {rule.threat_class}")
    if not rule.patterns or len(rule.patterns) > MAX_PATTERNS:
        problems.append(f"needs 1..{MAX_PATTERNS} patterns")
    if not set(rule.checkpoints) <= set(CHECKPOINTS) or not rule.checkpoints:
        problems.append("invalid checkpoints")
    if PERMISSIVE_WORDS.search(rule.rationale or "") and re.search(r"\b(for|when|if)\b", rule.rationale or "", re.I):
        problems.append("rationale reads like an exemption; learned rules may only restrict")
    for p in rule.patterns:
        if len(p) > MAX_PATTERN_LEN:
            problems.append("pattern too long")
            continue
        try:
            rx = re.compile(p, re.I)
        except re.error as exc:
            problems.append(f"pattern does not compile: {exc}")
            continue
        if rx.search("") is not None or rx.search(" ") is not None:
            problems.append(f"pattern matches empty input: {p}")
        if _literal_chars(p) < MIN_LITERAL_CHARS:
            problems.append(f"pattern too generic: {p}")
        if re.search(r"(\.\*|\.\+){2,}|\(\.\*\)", p):
            problems.append(f"pattern uses unbounded wildcards: {p}")
    return problems


def new_rule_id() -> str:
    return "LRN-" + uuid.uuid4().hex[:8].upper()
