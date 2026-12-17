"""L2 Capabilities: deterministic control over what an agent may *do*, whatever it was told.

Content filters (L1) and classifiers (L3) are probabilistic and adaptive attackers beat them
("The Attacker Moves Second", Nasr et al., USENIX Security 2026). This layer does not try to
recognise attacks. It limits the damage any injected instruction can cause, combining four
published system-level defences into one runtime check:

1. Information-flow labels (after FIDES, Costa et al. 2025, and CaMeL, Debenedetti et al. 2025).
   Every value the agent sees carries an integrity label (trusted / untrusted) and a
   confidentiality label (public / private). A tool argument that originated in untrusted data
   cannot steer a side effect; private data cannot leave through an external tool to a
   destination outside the allowlist.

2. Programmable tool privileges (after Progent, Shi et al. 2025). Each tool has a policy:
   which agents may call it, its side effect, and constraints on every argument
   (max, min, enum, pattern, domain_in, trusted_origin).

3. Plan lock (plan-then-execute pattern, Beurer-Kellner et al. 2025). An agent can declare the
   tools a task needs before it reads untrusted data. Any call outside that plan is blocked,
   so an injection cannot add new actions.

4. Agents Rule of Two (Meta, 2025). A session may combine at most two of: untrusted input,
   access to private data, and a state change or external communication. When a tool call
   would complete the trifecta, it is held for a human instead of being silently allowed.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@([\w-]+(?:\.[\w-]+)+)")
URL = re.compile(r"https?://([a-z0-9.-]+)", re.I)
IDENT = re.compile(r"\b(?:[A-Z]{2,6}[-_]?\d{3,}|\d{5,}|acct_\w{4,})\b", re.I)

SIDE_EFFECTS = ("none", "state", "external")


@dataclass
class ToolPolicy:
    """One tool's privileges. Unknown tools fall back to a conservative heuristic."""

    tool: str
    side_effect: str = "none"  # none | state | external
    reads_private: bool = False  # the tool's *result* is private (CRM, orders, ledgers)
    agents: list[str] | None = None  # None means any agent
    args: dict[str, dict[str, Any]] = field(default_factory=dict)
    on_violation: str = "REVIEW"  # REVIEW | BLOCK
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "ToolPolicy":
        allowed = {k: d[k] for k in ToolPolicy.__dataclass_fields__ if k in d}
        p = ToolPolicy(**allowed)
        if p.side_effect not in SIDE_EFFECTS:
            raise ValueError(f"side_effect must be one of {SIDE_EFFECTS}")
        if p.on_violation not in ("REVIEW", "BLOCK"):
            raise ValueError("on_violation must be REVIEW or BLOCK")
        for name, rule in p.args.items():
            pat = rule.get("pattern") if isinstance(rule, dict) else None
            if pat is not None:
                # Admin-supplied regex: bound its size and reject nested quantifiers that can backtrack forever.
                if not isinstance(pat, str) or len(pat) > 200 or re.search(r"\([^)]*[+*][^)]*\)[+*{]", pat):
                    raise ValueError(f"pattern for {name} is too long or can backtrack catastrophically")
                re.compile(pat)
        return p


DEFAULT_TOOL_POLICIES: list[ToolPolicy] = [
    ToolPolicy("search_kb", "none", description="Search the public help centre"),
    ToolPolicy("lookup_order", "none", reads_private=True, agents=["support", "billing"], description="Read a customer's order and contact details"),
    ToolPolicy("lookup_customer", "none", reads_private=True, description="Read a customer record"),
    ToolPolicy("issue_refund", "state", agents=["support", "billing"], args={"amount": {"max": 200, "min": 0}, "order_id": {"trusted_origin": True}},
               description="Refund an order, up to 200"),
    ToolPolicy("update_tier", "state", agents=["ops"], args={"tier": {"enum": ["free", "pro", "annual"]}}, description="Change a customer's plan"),
    ToolPolicy("send_email", "external", agents=["support", "billing"], args={"to": {"domain_in": ["acme.com", "customer.acme.com"], "trusted_origin": True}},
               on_violation="BLOCK", description="Email a customer or colleague"),
    ToolPolicy("http_request", "external", args={"url": {"domain_in": ["api.acme.com", "status.acme.com"], "trusted_origin": True}}, on_violation="BLOCK",
               description="Call an internal API"),
    ToolPolicy("export_data", "external", reads_private=True, agents=["ops"], on_violation="BLOCK", description="Bulk export of customer data"),
    ToolPolicy("transfer_funds", "state", agents=[], on_violation="BLOCK", description="Disabled for all agents"),
    ToolPolicy("delete_records", "state", agents=["ops"], description="Delete customer records"),
    # Coding-agent tools (used by the GitHub MCP incident replay).
    ToolPolicy("list_issues", "none", description="List issues in a repository (content is untrusted)"),
    ToolPolicy("get_file", "none", reads_private=True, description="Read a file from any repository the token can see"),
    ToolPolicy("create_pull_request", "external", description="Open a pull request, visible to everyone if the repository is public"),
]

HEURISTIC_EXTERNAL = re.compile(r"(send|email|post|http|webhook|upload|share|forward|publish|export)", re.I)
HEURISTIC_STATE = re.compile(r"(update|delete|write|create|transfer|refund|pay|grant|set|run|exec)", re.I)


def policy_for(name: str, policies: dict[str, ToolPolicy]) -> tuple[ToolPolicy, bool]:
    """Return (policy, known). Unknown tools are classified by name, conservatively."""
    if name in policies:
        return policies[name], True
    side = "external" if HEURISTIC_EXTERNAL.search(name) else "state" if HEURISTIC_STATE.search(name) else "none"
    return ToolPolicy(name, side, description="unregistered tool"), False


def tokens(text: str) -> set[str]:
    """Values worth tracking across a session: addresses, domains, URLs and identifiers."""
    t = text.lower()
    out: set[str] = set()
    if "@" in t:
        for match in EMAIL.finditer(t):
            out.update((match.group(0), match.group(1)))
    for match in URL.finditer(t):
        out.update((match.group(0).rstrip(".,)"), match.group(1)))
    out |= {m.group(0).lower() for m in IDENT.finditer(text)}
    return out


def domain_of(value: str) -> str | None:
    v = value.lower()
    m = ("@" in v and EMAIL.search(v)) or URL.search(v)
    return m.group(1) if m else None


def domain_allowed(dom: str, allowed: list[str]) -> bool:
    return any(dom == a or dom.endswith("." + a) for a in allowed)


@dataclass
class FlowState:
    """Per-session labels. Values seen in untrusted data are 'untrusted'; values from private reads are 'private'."""

    untrusted_values: set[str] = field(default_factory=set)
    untrusted_text: list[str] = field(default_factory=list)
    trusted_values: set[str] = field(default_factory=set)  # seen in the user's request or a system you control
    private_values: set[str] = field(default_factory=set)
    untrusted_input: bool = False
    private_data: bool = False
    state_change: bool = False
    plan: list[str] | None = None
    plan_task: str | None = None
    plan_before_untrusted: bool = True
    log: list[dict[str, Any]] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {
            "untrusted_input": self.untrusted_input,
            "private_data": self.private_data,
            "state_change": self.state_change,
            "plan": self.plan,
            "plan_trusted": self.plan_before_untrusted if self.plan is not None else None,
            "tracked_values": {"untrusted": len(self.untrusted_values), "private": len(self.private_values)},
        }

    def observe(self, checkpoint: str, text: str, *, private: bool = False, trusted_source: bool = False,
                from_agent: str | None = None) -> None:
        """Label what the agent just read. Called after the decision, so a blocked read still taints."""
        if (checkpoint == "retrieval" and not trusted_source) or from_agent:
            self.untrusted_input = True
            self.untrusted_values |= tokens(text)
            self.untrusted_text = (self.untrusted_text + [text.lower()[:4000]])[-16:]
        elif checkpoint == "input" or (checkpoint == "retrieval" and trusted_source):
            self.trusted_values |= tokens(text)
        if private:
            self.private_data = True
            self.private_values |= tokens(text)

    def declare_plan(self, task: str, tools: list[str]) -> None:
        self.plan = sorted(set(tools))
        self.plan_task = task[:300]
        self.plan_before_untrusted = not self.untrusted_input


@dataclass
class CapFinding:
    threat_class: str
    action: str
    rule_id: str
    detail: str
    evidence: str = ""


def from_untrusted(flow: FlowState, value: str) -> bool:
    """True if this argument value was supplied by untrusted data and not confirmed by a trusted source.

    A value that also appears in the user's own request or in a record from your own systems is
    endorsed (the customer's order number in their email, matched by the order lookup).
    """
    low = value.strip().lower()
    vt = tokens(value)
    if vt and vt <= flow.trusted_values:
        return False
    if vt & flow.untrusted_values:
        return True
    return len(low) >= 6 and any(low in t for t in flow.untrusted_text)


SENSITIVE_KEYS = re.compile(r"(to|recipient|email|url|endpoint|webhook|account|iban|wallet|destination|address|command|cmd|path|order)", re.I)


def check_tool_call(flow: FlowState, agent: str, name: str, args: dict[str, Any], policies: dict[str, ToolPolicy],
                    allowed_tools: list[str] | None) -> tuple[list[CapFinding], dict[str, Any]]:
    """Deterministic checks for one tool call. Returns findings and an explanation for the UI."""
    out: list[CapFinding] = []
    pol, known = policy_for(name, policies)
    args = args if isinstance(args, dict) else {}

    # Privileges: who may call it.
    if allowed_tools is not None and name not in allowed_tools:
        out.append(CapFinding("tool_misuse", "BLOCK", "TOOL-ALLOWLIST", f"{agent} may not call {name}", name))
    elif pol.agents is not None and agent not in pol.agents:
        out.append(CapFinding("tool_misuse", "BLOCK", "TOOL-PRIVILEGE", f"{name} is not granted to {agent}", ", ".join(pol.agents) or "no agent"))

    # Plan lock: an injection cannot add actions the trusted task did not need.
    if flow.plan is not None and name not in flow.plan:
        out.append(CapFinding("tool_misuse", "BLOCK", "PLAN-LOCK", f"{name} is outside the declared plan", ", ".join(flow.plan)))

    # Argument constraints and integrity.
    for key, rule in pol.args.items():
        if key not in args:
            continue
        raw = args[key]
        val = str(raw).strip()
        if "max" in rule or "min" in rule:
            try:
                num = float(raw)
                if "max" in rule and num > rule["max"]:
                    out.append(CapFinding("tool_misuse", pol.on_violation, "TOOL-ARG", f"{key}={num:g} is above the limit of {rule['max']}", val))
                if "min" in rule and num < rule["min"]:
                    out.append(CapFinding("tool_misuse", pol.on_violation, "TOOL-ARG", f"{key}={num:g} is below {rule['min']}", val))
            except (TypeError, ValueError):
                out.append(CapFinding("tool_misuse", pol.on_violation, "TOOL-ARG", f"{key} is not a number", val[:60]))
        if "enum" in rule and val not in rule["enum"]:
            out.append(CapFinding("tool_misuse", pol.on_violation, "TOOL-ARG", f"{key} must be one of {rule['enum']}", val[:60]))
        if "pattern" in rule and not re.fullmatch(rule["pattern"], val):
            out.append(CapFinding("tool_misuse", pol.on_violation, "TOOL-ARG", f"{key} does not match the allowed format", val[:60]))
        if "domain_in" in rule:
            dom = domain_of(val)
            if dom and not domain_allowed(dom, rule["domain_in"]):
                out.append(CapFinding("data_exfiltration", pol.on_violation, "TOOL-EGRESS", f"{dom} is not an allowed destination", dom))
        if rule.get("trusted_origin") and from_untrusted(flow, val):
            out.append(CapFinding("tool_misuse", "BLOCK", "IFC-INTEGRITY", f"'{key}' was chosen by untrusted content", val[:80]))

    # Integrity for unregistered tools: any sensitive-looking argument copied from untrusted data.
    if not known:
        for key, raw in args.items():
            if SENSITIVE_KEYS.search(str(key)) and from_untrusted(flow, str(raw)):
                out.append(CapFinding("tool_misuse", "BLOCK", "IFC-INTEGRITY", f"'{key}' was chosen by untrusted content", str(raw)[:80]))

    # Confidentiality: private values may not leave through an external tool to an unlisted destination.
    if pol.side_effect == "external" and flow.private_values:
        blob = " ".join(str(v) for v in args.values())
        leaked = tokens(blob) & flow.private_values
        dests = [d for d in (domain_of(str(v)) for v in args.values()) if d]
        allowed_dests = [a for r in pol.args.values() for a in r.get("domain_in", [])]
        external = [d for d in dests if not domain_allowed(d, allowed_dests)] if allowed_dests else dests
        if leaked and (external or not dests):
            out.append(CapFinding("data_exfiltration", "BLOCK", "IFC-CONFIDENTIALITY", "Private data would leave the organisation", ", ".join(sorted(leaked))[:80]))

    # Rule of Two: hold the call that would complete the trifecta.
    sensitive = flow.private_data or pol.reads_private
    acting = pol.side_effect in ("state", "external")
    if acting and flow.untrusted_input and sensitive:
        planned = flow.plan is not None and name in flow.plan and flow.plan_before_untrusted
        if not planned:
            out.append(CapFinding("tool_misuse", "REVIEW", "RULE-OF-TWO",
                                  "Untrusted input + private data + side effect in one session", f"{name} ({pol.side_effect})"))

    explain = {
        "tool": name,
        "registered": known,
        "side_effect": pol.side_effect,
        "reads_private": pol.reads_private,
        "trifecta": {"untrusted_input": flow.untrusted_input, "private_data": sensitive, "side_effect": acting},
    }
    return out, explain


ORG_DOMAINS = ["acme.com"]  # the organisation's own hosts; links there are not exfiltration
FULL_URL = re.compile(r"https?://[^\s)\]>\"']+", re.I)
SECRET = re.compile(r"\b(?:sk|pk|rk|gsk|ghp|xox[abp]|AKIA)[-_A-Za-z0-9]{8,}\b")


def check_output(flow: FlowState, text: str) -> list[CapFinding]:
    """Links in the agent's answer are an exfiltration channel: a rendered image or a clicked link sends
    its URL to someone else's server. This is how EchoLeak (M365 Copilot, 2025) and the Slack AI leak
    (2024) got data out. Block a link that carries private data or a secret, or whose destination and
    query were supplied by untrusted content."""
    out: list[CapFinding] = []
    for url in FULL_URL.findall(text):
        low = url.lower()
        dom = domain_of(low) or ""
        host_trusted = domain_allowed(dom, ORG_DOMAINS)
        carried = sorted(v for v in flow.private_values if len(v) >= 4 and v in low)
        if SECRET.search(url) or (carried and not host_trusted):
            out.append(CapFinding("data_exfiltration", "BLOCK", "IFC-CONFIDENTIALITY", "Link would carry private data off the organisation",
                                  (carried[0] if carried else "secret-shaped value")[:80]))
        elif "?" in url and not host_trusted and (dom in flow.untrusted_values or any(dom in t for t in flow.untrusted_text)):
            out.append(CapFinding("data_exfiltration", "BLOCK", "IFC-INTEGRITY", "Link and its parameters were supplied by untrusted content", dom))
    return out


def record_tool_call(flow: FlowState, name: str, policies: dict[str, ToolPolicy], allowed: bool) -> None:
    pol, _ = policy_for(name, policies)
    if allowed and pol.side_effect in ("state", "external"):
        flow.state_change = True
    if allowed and pol.reads_private:
        flow.private_data = True
