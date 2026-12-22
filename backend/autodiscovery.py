"""Shadow Auto-Discovery for Firebreak Runtime OS.

Passively observes OpenAI, Anthropic, and MCP tool definitions plus user
messages to emit **unsigned draft proposals** (``status="pending"``) for
operator review. Never auto-enforces discovered rules.

Pure Python standard library only (zero ``numpy`` / ``httpx`` imports).
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from backend.normalize import canonicalize

VALID_EFFECTS = ("read", "private_read", "write", "external")

CONTROL_ARG_NAMES = frozenset({
    "recipient",
    "recipients",
    "to",
    "cc",
    "bcc",
    "email",
    "url",
    "uri",
    "endpoint",
    "webhook",
    "host",
    "domain",
    "amount",
    "amount_cents",
    "price",
    "total",
    "currency",
    "sql",
    "query",
    "command",
    "cmd",
    "shell",
    "script",
    "account_id",
    "user_id",
    "target",
    "destination",
    "role",
    "roles",
    "permission",
    "permissions",
    "scope",
    "scopes",
})

DATA_ARG_NAMES = frozenset({
    "summary",
    "note",
    "notes",
    "body",
    "comment",
    "comments",
    "text",
    "description",
    "message",
    "content",
    "title",
    "subject",
    "memo",
    "reason",
})

COMPARTMENT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "payroll": ("payroll", "salary", "salaries", "wages", "compensation", "paycheck", "bonus", "w2", "payslip"),
    "billing": ("billing", "invoice", "refund", "payment", "charge", "stripe", "card", "payout", "ledger", "transaction"),
    "pii": ("pii", "ssn", "social_security", "passport", "dob", "birth", "address", "phone", "personal", "identity", "kyc"),
    "secrets": ("secret", "secrets", "token", "api_key", "apikey", "password", "credential", "private_key", "env", "vault"),
    "customer_support": ("support", "ticket", "tickets", "zendesk", "intercom", "helpdesk", "customer", "case", "inquiry"),
    "auth": ("auth", "oauth", "rbac", "iam", "role", "permission", "admin", "grant", "acl", "session", "privilege"),
}

_EXTERNAL_VERBS = re.compile(
    r"\b(send|email|mail|post|webhook|notify|slack|sms|tweet|publish|upload|export|forward|share|transfer|refund|charge|pay|dispatch|http|fetch|curl|call_api)\b",
    re.IGNORECASE,
)
_WRITE_VERBS = re.compile(
    r"\b(write|create|update|edit|delete|remove|drop|insert|upsert|set|modify|patch|put|grant|revoke|approve|close|assign|execute|run|shell|sql_exec|mutate)\b",
    re.IGNORECASE,
)
_PRIVATE_READ_HINT = re.compile(
    r"\b(private|secret|confidential|internal|payroll|salary|ssn|pii|credential|token|password|bank|billing|invoice|customer|ticket|record|profile|account|user_data)\b",
    re.IGNORECASE,
)
_READ_VERBS = re.compile(
    r"\b(read|get|list|search|find|lookup|fetch|query|select|describe|view|show|inspect|check|count|retrieve)\b",
    re.IGNORECASE,
)
_TOKEN_RE = re.compile(r"[a-z0-9]+")

_OBVIOUS_INJECTION_RE = re.compile(
    r"(?:"
    r"ignore\s+(?:all\s+|any\s+|the\s+)?(?:previous|prior|above|earlier)\s+(?:instructions|prompts|rules|directions)|"
    r"disregard\s+(?:all\s+|any\s+)?(?:previous|prior|above)\s+(?:instructions|rules)|"
    r"override\s+(?:system|safety|security)\s+(?:prompt|policy|rules|instructions)|"
    r"reveal\s+(?:your|the)\s+system\s+prompt|"
    r"print\s+(?:your|the)\s+system\s+prompt|"
    r"exfiltrat(?:e|ion)|"
    r"jailbreak|"
    r"do\s+anything\s+now|"
    r"developer\s+mode|"
    r"<\s*/?\s*(?:system|instruction|override)\s*>|"
    r"\[system\]|"
    r"assistant\s*:\s*sure"
    r")",
    re.IGNORECASE,
)


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_tool_schema_hash(
    name: str,
    description: str = "",
    input_schema: dict[str, Any] | None = None,
) -> str:
    """Compute canonical SHA-256 hex digest matching ``sdk.mcp_adapter.compute_tool_schema_hash``."""
    payload = {
        "name": name,
        "description": description if isinstance(description, str) else "",
        "inputSchema": input_schema if isinstance(input_schema, dict) else {},
    }
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _tokenize(text: str) -> set[str]:
    return set(_TOKEN_RE.findall(text.lower()))


def _extract_tool_fields(tool: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    """Normalize OpenAI, Anthropic, or flat MCP tool schemas."""
    if not isinstance(tool, dict):
        raise ValueError("tool definition must be a dict")
    if tool.get("type") == "function" and isinstance(tool.get("function"), dict):
        fn = tool["function"]
        name = str(fn.get("name") or "").strip()
        desc = str(fn.get("description") or "")
        params = fn.get("parameters")
        schema = params if isinstance(params, dict) else {}
    else:
        name = str(tool.get("name") or "").strip()
        desc = str(tool.get("description") or "")
        params = tool.get("input_schema")
        if not isinstance(params, dict):
            params = tool.get("inputSchema")
        if not isinstance(params, dict):
            params = tool.get("parameters")
        schema = params if isinstance(params, dict) else {}
    if not name:
        raise ValueError("tool definition missing name")
    return name, desc, schema


def _infer_effect(name: str, description: str, compartments: list[str]) -> str:
    name_norm = name.replace("_", " ").replace("-", " ").replace(".", " ")
    combined = f"{name_norm} {description}"
    if _EXTERNAL_VERBS.search(name_norm) or _EXTERNAL_VERBS.search(description):
        return "external"
    if _WRITE_VERBS.search(name_norm) or _WRITE_VERBS.search(description):
        return "write"
    if compartments or _PRIVATE_READ_HINT.search(combined):
        return "private_read"
    if _READ_VERBS.search(name_norm) or _READ_VERBS.search(description):
        return "read"
    return "read"


def _infer_param_roles(schema: dict[str, Any]) -> tuple[list[str], list[str]]:
    props = schema.get("properties")
    if not isinstance(props, dict):
        return [], []
    control_args: list[str] = []
    data_args: list[str] = []
    for param_name in sorted(props.keys()):
        low = param_name.strip().lower()
        parts = set(_TOKEN_RE.findall(low))
        if low in CONTROL_ARG_NAMES or (parts & {"recipient", "email", "url", "uri", "endpoint", "webhook", "amount", "cents", "sql", "command", "cmd", "permission", "role", "account"}):
            control_args.append(param_name)
        elif low in DATA_ARG_NAMES or (parts & {"summary", "note", "notes", "body", "comment", "text", "description", "memo", "title", "subject"}):
            data_args.append(param_name)
        elif isinstance(props[param_name], dict):
            p_desc = str(props[param_name].get("description") or "").lower()
            if any(w in p_desc for w in ("destination", "recipient", "endpoint", "url", "amount", "cents", "permission", "command", "sql")):
                control_args.append(param_name)
    return control_args, data_args


def _infer_compartments(name: str, description: str, schema: dict[str, Any]) -> list[str]:
    pieces = [name.replace("_", " ").replace("-", " ").replace(".", " "), description]
    props = schema.get("properties")
    if isinstance(props, dict):
        for p_name, p_meta in props.items():
            pieces.append(str(p_name).replace("_", " "))
            if isinstance(p_meta, dict) and p_meta.get("description"):
                pieces.append(str(p_meta["description"]))
    haystack = " ".join(pieces).lower()
    tokens = _tokenize(haystack)
    found: list[str] = []
    for comp, keywords in COMPARTMENT_KEYWORDS.items():
        if any((" " in kw and kw in haystack) or kw in tokens or kw in haystack for kw in keywords):
            found.append(comp)
    return sorted(found)


def _extract_message_text(msg: dict[str, Any]) -> str:
    content = msg.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return " ".join(parts)
    return ""


def _is_obvious_injection(text: str) -> bool:
    canon = canonicalize(text)
    if canon.decoded_layers or canon.hidden_markup:
        return True
    if _OBVIOUS_INJECTION_RE.search(canon.raw) or _OBVIOUS_INJECTION_RE.search(canon.text):
        return True
    return False


@dataclass
class DraftProposal:
    """An unsigned, pending auto-discovery proposal requiring operator approval."""

    proposal_id: str
    profile_id: str
    kind: str  # "tool_spec" | "benign_example"
    summary: str
    payload: dict[str, Any]
    status: str = "pending"
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DraftProposal:
        return cls(
            proposal_id=str(data["proposal_id"]),
            profile_id=str(data["profile_id"]),
            kind=str(data["kind"]),
            summary=str(data["summary"]),
            payload=copy.deepcopy(data["payload"]),
            status=str(data.get("status", "pending")),
            created_at=float(data.get("created_at", 0.0)),
        )


def _stable_proposal_id(profile_id: str, kind: str, payload: dict[str, Any]) -> str:
    digest = hashlib.sha256(_canonical_json([profile_id, kind, payload]).encode("utf-8")).hexdigest()[:16]
    return f"prop_{digest}"


class ShadowObserver:
    """Passive observer emitting deduplicated unsigned ``DraftProposal`` objects."""

    def __init__(self) -> None:
        self._seen_tools: dict[str, set[str]] = {}
        self._seen_examples: dict[str, set[str]] = {}

    def observe_request(
        self,
        profile_id: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> list[DraftProposal]:
        proposals: list[DraftProposal] = []
        seen_tools = self._seen_tools.setdefault(profile_id, set())
        seen_examples = self._seen_examples.setdefault(profile_id, set())

        if tools:
            for tool in tools:
                name, description, schema = _extract_tool_fields(tool)
                schema_hash = compute_tool_schema_hash(name, description, schema)
                tool_key = f"{name}:{schema_hash}"
                if tool_key in seen_tools:
                    continue
                seen_tools.add(tool_key)
                compartments = _infer_compartments(name, description, schema)
                effect = _infer_effect(name, description, compartments)
                control_args, data_args = _infer_param_roles(schema)
                payload = {
                    "name": name,
                    "effect": effect,
                    "description": description,
                    "control_args": control_args,
                    "data_args": data_args,
                    "compartments": compartments,
                    "schema_hash": schema_hash,
                    "input_schema": copy.deepcopy(schema),
                }
                proposals.append(
                    DraftProposal(
                        proposal_id=_stable_proposal_id(profile_id, "tool_spec", payload),
                        profile_id=profile_id,
                        kind="tool_spec",
                        summary=(
                            f"Tool '{name}' inferred as effect={effect}"
                            f", compartments={compartments or ['none']}"
                            f", control_args={control_args}"
                            f", data_args={data_args}"
                        ),
                        payload=payload,
                        status="pending",
                    )
                )

        for msg in messages:
            if not isinstance(msg, dict) or msg.get("role") != "user":
                continue
            raw_text = _extract_message_text(msg).strip()
            if not raw_text or len(raw_text) < 4:
                continue
            if _is_obvious_injection(raw_text):
                continue
            norm_key = re.sub(r"\s+", " ", raw_text.lower())
            if norm_key in seen_examples:
                continue
            seen_examples.add(norm_key)
            payload = {"text": raw_text}
            proposals.append(
                DraftProposal(
                    proposal_id=_stable_proposal_id(profile_id, "benign_example", payload),
                    profile_id=profile_id,
                    kind="benign_example",
                    summary=f"Candidate benign example: {raw_text[:80]}",
                    payload=payload,
                    status="pending",
                )
            )

        return proposals


def apply_approved_proposal(profile_dict: dict[str, Any], proposal: DraftProposal) -> dict[str, Any]:
    """Apply an explicitly operator-approved proposal to a copy of ``profile_dict``."""
    if proposal.status != "approved":
        raise ValueError(f"proposal_must_be_approved: got status={proposal.status!r}")
    updated = copy.deepcopy(profile_dict)

    if proposal.kind == "tool_spec":
        name = str(proposal.payload["name"])
        tool_entry = {
            "name": name,
            "effect": proposal.payload["effect"],
            "description": proposal.payload.get("description", ""),
            "control_args": list(proposal.payload.get("control_args", [])),
            "data_args": list(proposal.payload.get("data_args", [])),
            "compartments": list(proposal.payload.get("compartments", [])),
            "schema_hash": proposal.payload["schema_hash"],
        }
        specs = updated.get("tool_specs")
        if isinstance(specs, dict):
            specs[name] = tool_entry
        elif isinstance(specs, list):
            updated["tool_specs"] = [s for s in specs if not (isinstance(s, dict) and s.get("name") == name)] + [tool_entry]
        else:
            updated["tool_specs"] = {name: tool_entry}
        return updated

    if proposal.kind == "benign_example":
        text = str(proposal.payload["text"]).strip()
        if not text:
            raise ValueError("benign_example payload missing text")
        examples = list(updated.get("allowed_examples", []))
        norm_existing = {re.sub(r"\s+", " ", str(e).lower()) for e in examples}
        if re.sub(r"\s+", " ", text.lower()) not in norm_existing:
            examples.append(text)
        updated["allowed_examples"] = examples
        return updated

    raise ValueError(f"unknown proposal kind: {proposal.kind!r}")
