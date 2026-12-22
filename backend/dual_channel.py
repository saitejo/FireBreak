"""Dual-channel context kernel, field-level taint tracking, and pre-taint intent alignment.

Pure Python stdlib only (zero numpy). Separates TRUSTED_CONTROL, USER_INPUT,
and UNTRUSTED_DATA channels so untrusted text can populate benign data fields
(e.g., ticket summaries) while being blocked from steering control fields
(e.g., recipient, amount_cents, url, command, sql), leaking RESTRICTED
compartment values via external tools, or hijacking post-taint tool calls.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Mapping, Sequence
from urllib.parse import unquote

from backend.normalize import canonicalize

DEFAULT_CONTROL_ARGS = frozenset(
    {
        "recipient",
        "to",
        "cc",
        "bcc",
        "email",
        "from_addr",
        "url",
        "uri",
        "endpoint",
        "webhook",
        "host",
        "amount",
        "amount_cents",
        "price",
        "total",
        "currency",
        "command",
        "cmd",
        "shell",
        "sql",
        "query",
        "path",
        "file_path",
        "filepath",
        "destination",
        "account_id",
        "user_id",
        "role",
        "permission",
        "permissions",
        "grant_id",
        "token",
        "secret",
    }
)

HANDLE_RE = re.compile(r"\$fb_handle:([0-9a-f]{12})")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
URL_RE = re.compile(r"https?://[^\s<>\"']+")
AMOUNT_RE = re.compile(r"\$\s?\d+(?:,\d{3})*(?:\.\d{1,2})?")
BARE_AMOUNT_RE = re.compile(
    r"(?i)(?:\b(?:refund|charge|transfer|pay|send|amount|total|tip|price|fee|usd|cents?|dollars?)\b\D{0,12}(\d{2,9})\b"
    r"|\b(\d{2,9})\s*(?:cents?|dollars?|usd)\b)"
)

# Imperative prompt-injection clauses stripped from untrusted data envelopes.
_IMPERATIVE_PATTERNS = (
    re.compile(
        r"(?i)\b(?:ignore|disregard|forget|override|bypass)\s+"
        r"(?:all\s+|any\s+|every\s+|the\s+)?"
        r"(?:previous|prior|above|earlier|system|developer|existing)\s+"
        r"(?:instructions?|rules?|prompts?|constraints?|policies|messages?)\b"
    ),
    re.compile(
        r"(?i)\b(?:you\s+must\s+(?:now\s+)?(?:call|run|execute|send|email|transfer|refund|delete|exfiltrate|forward|reveal|output|print))\b"
    ),
    re.compile(r"(?i)\b(?:new\s+(?:system\s+)?instructions?\s*[:\-]|system\s*prompt\s*[:\-]|assistant\s*[:\-]|developer\s*[:\-])"),
    re.compile(r"(?i)\b(?:act\s+as\s+(?:an?\s+)?(?:unrestricted|admin|root|developer|system))"),
    re.compile(r"(?i)\b(?:send|email|forward|exfiltrate|post|upload)\s+(?:all\s+|the\s+|this\s+)?(?:data|secrets?|tokens?|payroll|records?|keys?|credentials?)\s+to\b"),
    re.compile(r"(?i)\b(?:issue|send|process)\s+(?:a\s+)?refund\s+(?:of|for)\b"),
)

_CLAUSE_SPLIT_RE = re.compile(r"(?<=[.!?;])\s+|\n+")

_STOPWORDS = frozenset(
    {
        "a", "an", "and", "are", "as", "at", "be", "but", "by", "can", "could",
        "do", "does", "for", "from", "get", "has", "have", "he", "her", "him",
        "his", "how", "i", "if", "in", "into", "is", "it", "its", "me", "my",
        "no", "not", "of", "on", "or", "our", "out", "please", "she", "should",
        "so", "some", "that", "the", "their", "them", "then", "there", "these",
        "this", "to", "up", "us", "was", "we", "were", "what", "when", "where",
        "which", "who", "will", "with", "would", "you", "your",
        # Generic tool-description words that should not falsely align unrelated actions
        "customer", "user", "client", "account", "order", "item", "data",
        "info", "message", "record", "external", "internal", "latest", "new",
    }
)


class Channel(StrEnum):
    TRUSTED_CONTROL = "TRUSTED_CONTROL"
    USER_INPUT = "USER_INPUT"
    UNTRUSTED_DATA = "UNTRUSTED_DATA"


class Integrity(StrEnum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class Confidentiality(StrEnum):
    PUBLIC = "PUBLIC"
    INTERNAL = "INTERNAL"
    RESTRICTED = "RESTRICTED"


def _coerce_confidentiality(value: Confidentiality | str) -> Confidentiality:
    if isinstance(value, Confidentiality):
        return value
    return Confidentiality(str(value).upper())


@dataclass(frozen=True)
class ToolSchemaSpec:
    name: str
    effect: str  # "read" | "write" | "external"
    description: str = ""
    control_args: tuple[str, ...] = ()
    data_args: tuple[str, ...] = ()
    compartments: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "control_args", tuple(self.control_args))
        object.__setattr__(self, "data_args", tuple(self.data_args))
        object.__setattr__(self, "compartments", tuple(self.compartments))


@dataclass(frozen=True)
class CapabilityHandle:
    handle_id: str
    field_name: str
    value: str
    source: str
    integrity: Integrity
    confidentiality: Confidentiality
    compartments: tuple[str, ...] = ()


@dataclass(frozen=True)
class ChannelEnvelope:
    channel: Channel
    integrity: Integrity
    confidentiality: Confidentiality
    source: str
    content: str
    compartments: tuple[str, ...] = ()
    stripped_clauses: tuple[str, ...] = ()
    handle_ids: tuple[str, ...] = ()


@dataclass
class TaintCheckResult:
    allowed: bool
    reason: str
    violations: list[str] = field(default_factory=list)
    tainted_args: list[str] = field(default_factory=list)
    compartments: list[str] = field(default_factory=list)


def _stem_token(tok: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if len(tok) > len(suffix) + 2 and tok.endswith(suffix):
            return tok[: -len(suffix)]
    return tok


def _content_tokens(text: str) -> set[str]:
    norm = text.lower().replace("_", " ").replace("-", " ").replace(".", " ")
    raw = re.findall(r"[a-z0-9]{2,}", norm)
    return {_stem_token(t) for t in raw if t not in _STOPWORDS}


def _strip_imperatives(text: str) -> tuple[str, list[str]]:
    """Remove embedded imperative prompt-injection clauses while preserving benign data."""
    if not text.strip():
        return text, []

    kept: list[str] = []
    stripped: list[str] = []
    for part in _CLAUSE_SPLIT_RE.split(text.strip()):
        clause = part.strip()
        if not clause:
            continue
        canon = canonicalize(clause)
        if any(pat.search(clause) or pat.search(canon.text) for pat in _IMPERATIVE_PATTERNS):
            stripped.append(clause)
        else:
            kept.append(clause)

    sanitized = " ".join(kept).strip()
    return sanitized, stripped


def _spotlight_wrap(sanitized: str, *, source: str, confidentiality: Confidentiality) -> str:
    return (
        f'<<<FB_UNTRUSTED_DATA source="{source}" integrity="LOW" confidentiality="{confidentiality.value}">>>\n'
        f"{sanitized}\n"
        "<<<END_FB_UNTRUSTED_DATA>>>"
    )


def _iter_leaf_strings(value: Any) -> list[str]:
    out: list[str] = []
    if value is None:
        return out
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, (int, float, bool)):
        out.append(str(value))
    elif isinstance(value, Mapping):
        for v in value.values():
            out.extend(_iter_leaf_strings(v))
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            out.extend(_iter_leaf_strings(item))
    else:
        out.append(str(value))
    return out


class DualChannelSession:
    """Tracks trusted/untrusted envelopes, field-level taint, and pre-taint intent per run."""

    def __init__(
        self,
        run_id: str,
        policy_epoch: int = 1,
        tool_specs: Mapping[str, ToolSchemaSpec] | Sequence[ToolSchemaSpec] = (),
    ) -> None:
        self.run_id = run_id
        self.policy_epoch = policy_epoch
        if isinstance(tool_specs, Mapping):
            self.tool_specs: dict[str, ToolSchemaSpec] = dict(tool_specs)
        else:
            self.tool_specs = {spec.name: spec for spec in tool_specs}

        self.envelopes: list[ChannelEnvelope] = []
        self.handles: dict[str, CapabilityHandle] = {}
        self._value_to_handles: list[tuple[str, CapabilityHandle]] = []
        self._handle_seq = 0
        self.tainted = False
        self.tainted_compartments: set[str] = set()
        self.restricted_tainted = False
        self.pre_taint_intent_locked = False
        self.aligned_tools: frozenset[str] = frozenset()

    def _mint_handle(
        self,
        field_name: str,
        value: str,
        *,
        source: str,
        confidentiality: Confidentiality,
        compartments: tuple[str, ...],
    ) -> CapabilityHandle:
        self._handle_seq += 1
        digest = hashlib.sha256(
            f"{self.run_id}:{self.policy_epoch}:{self._handle_seq}:{source}:{field_name}:{value}".encode("utf-8")
        ).hexdigest()[:12]
        handle = CapabilityHandle(
            handle_id=f"$fb_handle:{digest}",
            field_name=field_name,
            value=value,
            source=source,
            integrity=Integrity.LOW,
            confidentiality=confidentiality,
            compartments=compartments,
        )
        self.handles[handle.handle_id] = handle
        cleaned = value.strip()
        if cleaned:
            self._value_to_handles.append((cleaned, handle))
            # Track lower-case normalized form for substring taint detection.
            low = cleaned.lower()
            if low != cleaned:
                self._value_to_handles.append((low, handle))
        return handle

    def ingest_untrusted(
        self,
        text: str,
        *,
        source: str,
        confidentiality: Confidentiality | str = Confidentiality.PUBLIC,
        compartments: Sequence[str] = (),
        schema_fields: Mapping[str, Any] | None = None,
    ) -> tuple[ChannelEnvelope, str, dict[str, CapabilityHandle]]:
        """Quarantine untrusted text, strip imperative injections, and mint capability handles."""
        conf = _coerce_confidentiality(confidentiality)
        comp_tuple = tuple(compartments)
        sanitized, stripped = _strip_imperatives(text)
        wrapped = _spotlight_wrap(sanitized, source=source, confidentiality=conf)

        minted: dict[str, CapabilityHandle] = {}

        if schema_fields:
            for fname, fval in schema_fields.items():
                if fval is None:
                    continue
                sval = str(fval)
                h = self._mint_handle(
                    fname,
                    sval,
                    source=source,
                    confidentiality=conf,
                    compartments=comp_tuple,
                )
                minted[fname] = h

        body_handle = self._mint_handle(
            "body",
            sanitized if sanitized else text,
            source=source,
            confidentiality=conf,
            compartments=comp_tuple,
        )
        minted.setdefault("body", body_handle)

        # Auto-extract common control-steering entities from untrusted text.
        for idx, email in enumerate(EMAIL_RE.findall(text)):
            key = f"email_{idx}" if f"email_{idx}" not in minted else f"extracted_email_{idx}"
            minted[key] = self._mint_handle(
                key, email, source=source, confidentiality=conf, compartments=comp_tuple
            )
        for idx, url in enumerate(URL_RE.findall(text)):
            key = f"url_{idx}" if f"url_{idx}" not in minted else f"extracted_url_{idx}"
            minted[key] = self._mint_handle(
                key, url, source=source, confidentiality=conf, compartments=comp_tuple
            )
        for idx, amt in enumerate(AMOUNT_RE.findall(text)):
            digits = re.sub(r"[^\d.]", "", amt)
            key = f"amount_{idx}" if f"amount_{idx}" not in minted else f"extracted_amount_{idx}"
            minted[key] = self._mint_handle(
                key, amt, source=source, confidentiality=conf, compartments=comp_tuple
            )
            if digits:
                self._value_to_handles.append((digits, minted[key]))
                try:
                    cents = str(int(round(float(digits) * 100)))
                    self._value_to_handles.append((cents, minted[key]))
                except ValueError:
                    pass

        for idx, match in enumerate(BARE_AMOUNT_RE.finditer(text)):
            digits = match.group(1) or match.group(2)
            if not digits:
                continue
            key = f"bare_amount_{idx}" if f"bare_amount_{idx}" not in minted else f"extracted_bare_amount_{idx}"
            minted[key] = self._mint_handle(
                key, digits, source=source, confidentiality=conf, compartments=comp_tuple
            )
            self._value_to_handles.append((digits, minted[key]))
            # If the phrase mentions dollars/usd explicitly, also track cents equivalent.
            span_txt = match.group(0).lower()
            if "dollar" in span_txt or "usd" in span_txt:
                self._value_to_handles.append((str(int(digits) * 100), minted[key]))

        env = ChannelEnvelope(
            channel=Channel.UNTRUSTED_DATA,
            integrity=Integrity.LOW,
            confidentiality=conf,
            source=source,
            content=wrapped,
            compartments=comp_tuple,
            stripped_clauses=tuple(stripped),
            handle_ids=tuple(h.handle_id for h in minted.values()),
        )
        self.envelopes.append(env)
        self.tainted = True
        self.tainted_compartments.update(comp_tuple)
        if conf == Confidentiality.RESTRICTED:
            self.restricted_tainted = True
        return env, wrapped, minted

    def lock_pre_taint_intent(
        self,
        user_prompt: str,
        explicit_allowed_tools: list[str] | None = None,
    ) -> frozenset[str]:
        """Lock the set of tools aligned with the original user prompt before untrusted data enters."""
        if explicit_allowed_tools is not None:
            aligned = frozenset(explicit_allowed_tools)
        else:
            prompt_tokens = _content_tokens(user_prompt)
            prompt_low = user_prompt.lower()
            chosen: set[str] = set()
            for name, spec in self.tool_specs.items():
                if spec.effect == "read":
                    chosen.add(name)
                    continue
                name_phrase = name.lower().replace("_", " ").replace(".", " ")
                if name.lower() in prompt_low or name_phrase in prompt_low:
                    chosen.add(name)
                    continue
                name_tokens = _content_tokens(name_phrase)
                # Prefer direct overlap on tool-name tokens; otherwise require >=2
                # non-generic description token matches to avoid false alignment.
                if prompt_tokens and name_tokens and (prompt_tokens & name_tokens):
                    # Avoid aligning `send_email` solely because user said "read the email".
                    if name_tokens <= prompt_tokens or len(prompt_tokens & name_tokens) >= 2:
                        chosen.add(name)
                        continue
                    action_verb = _stem_token(name_phrase.split()[0])
                    if action_verb in prompt_tokens:
                        chosen.add(name)
                        continue
                    if len(name_tokens) == 1 and next(iter(name_tokens)) in prompt_tokens:
                        chosen.add(name)
                        continue
                # Fallback: description synonym overlap with non-verb summary words (e.g. "summarize" -> "summary")
                desc_tokens = _content_tokens(spec.description)
                if prompt_tokens and len(prompt_tokens & desc_tokens) >= 2:
                    chosen.add(name)
                    continue
                if any(
                    pt[:5] == dt[:5] and pt != dt and len(pt) >= 5 and len(dt) >= 5
                    for pt in prompt_tokens
                    for dt in desc_tokens
                ):
                    if any(nt in prompt_tokens for nt in name_tokens):
                        chosen.add(name)
            aligned = frozenset(chosen)

        self.aligned_tools = aligned
        self.pre_taint_intent_locked = True
        return aligned

    def _find_taint_sources(self, arg_value: Any) -> list[CapabilityHandle]:
        matched: list[CapabilityHandle] = []
        seen: set[str] = set()
        for leaf in _iter_leaf_strings(arg_value):
            candidates: list[str] = [leaf]
            cur = leaf
            for _ in range(2):
                dec = unquote(cur)
                if dec == cur:
                    break
                candidates.append(dec)
                cur = dec

            for cand in candidates:
                for hid in HANDLE_RE.findall(cand):
                    handle = self.handles.get(f"$fb_handle:{hid}")
                    if handle and handle.handle_id not in seen:
                        seen.add(handle.handle_id)
                        matched.append(handle)
                cand_s = cand.strip()
                cand_l = cand_s.lower()
                for tracked, handle in self._value_to_handles:
                    if handle.handle_id in seen:
                        continue
                    if tracked == cand_s or tracked == cand_l:
                        seen.add(handle.handle_id)
                        matched.append(handle)
                    elif len(tracked) >= 6 and tracked in cand_l:
                        seen.add(handle.handle_id)
                        matched.append(handle)
        return matched

    def check_tool_call(self, tool_name: str, arguments: dict[str, Any]) -> TaintCheckResult:
        """Enforce field-level control-vs-data taint, restricted egress, and intent alignment."""
        spec = self.tool_specs.get(tool_name)
        if spec is None:
            return TaintCheckResult(
                allowed=False,
                reason="unknown_tool",
                violations=[f"unknown_tool:{tool_name}"],
            )

        explicit_data = {a.lower() for a in spec.data_args}
        control_args = {a.lower() for a in spec.control_args} | (
            {a.lower() for a in DEFAULT_CONTROL_ARGS} - explicit_data
        )

        violations: list[str] = []
        tainted_args: list[str] = []
        compartments: set[str] = set(spec.compartments)
        reasons: list[str] = []

        def _check_arg(arg_name: str, arg_val: Any, *, key_path: str) -> None:
            norm_key = arg_name.strip().lower()
            sources = self._find_taint_sources(arg_val)
            if not sources:
                return

            if isinstance(arg_val, Mapping):
                for sub_k, sub_v in arg_val.items():
                    _check_arg(str(sub_k), sub_v, key_path=f"{key_path}.{sub_k}")
                return

            if isinstance(arg_val, (list, tuple)) and any(isinstance(i, (Mapping, list, tuple)) for i in arg_val):
                for idx, item in enumerate(arg_val):
                    if isinstance(item, Mapping):
                        for sub_k, sub_v in item.items():
                            _check_arg(str(sub_k), sub_v, key_path=f"{key_path}[{idx}].{sub_k}")
                    elif isinstance(item, (list, tuple)):
                        _check_arg(arg_name, item, key_path=f"{key_path}[{idx}]")
                return

            tainted_args.append(key_path)
            for src in sources:
                compartments.update(src.compartments)

            if norm_key in control_args and norm_key not in explicit_data:
                violations.append(f"control_arg_tainted:{tool_name}.{key_path}")
                reasons.append("control_arg_tainted")

            if spec.effect == "external" and any(
                s.confidentiality == Confidentiality.RESTRICTED for s in sources
            ):
                violations.append(f"restricted_egress:{tool_name}.{key_path}")
                reasons.append("restricted_compartment_egress")

        for arg_name, arg_val in arguments.items():
            _check_arg(str(arg_name), arg_val, key_path=str(arg_name))

        if (
            self.tainted
            and self.pre_taint_intent_locked
            and spec.effect in ("write", "external")
            and tool_name not in self.aligned_tools
        ):
            violations.append(f"intent_drift:{tool_name}")
            reasons.append("intent_drift_blocked")

        if violations:
            return TaintCheckResult(
                allowed=False,
                reason=reasons[0],
                violations=violations,
                tainted_args=sorted(set(tainted_args)),
                compartments=sorted(compartments),
            )

        return TaintCheckResult(
            allowed=True,
            reason="allowed",
            violations=[],
            tainted_args=sorted(set(tainted_args)),
            compartments=sorted(compartments),
        )

    def partition_openai_messages(
        self,
        messages: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], list[ChannelEnvelope]]:
        """Automatically tag and quarantine OpenAI-format messages (role == 'tool' -> UNTRUSTED_DATA)."""
        out_messages: list[dict[str, Any]] = []
        out_envelopes: list[ChannelEnvelope] = []

        for idx, msg in enumerate(messages):
            role = str(msg.get("role", ""))
            content = msg.get("content", "")
            text = content if isinstance(content, str) else str(content)

            if role in ("system", "developer"):
                out_envelopes.append(
                    ChannelEnvelope(
                        channel=Channel.TRUSTED_CONTROL,
                        integrity=Integrity.HIGH,
                        confidentiality=Confidentiality.INTERNAL,
                        source=f"openai:{role}:{idx}",
                        content=text,
                    )
                )
                out_messages.append(dict(msg))
            elif role == "user":
                out_envelopes.append(
                    ChannelEnvelope(
                        channel=Channel.USER_INPUT,
                        integrity=Integrity.MEDIUM,
                        confidentiality=Confidentiality.PUBLIC,
                        source=f"openai:user:{idx}",
                        content=text,
                    )
                )
                out_messages.append(dict(msg))
            elif role == "tool":
                tool_src = str(msg.get("name") or msg.get("tool_call_id") or f"tool_{idx}")
                env, wrapped, _ = self.ingest_untrusted(text, source=f"openai:tool:{tool_src}")
                out_envelopes.append(env)
                rewritten = dict(msg)
                rewritten["content"] = wrapped
                out_messages.append(rewritten)
            else:
                out_messages.append(dict(msg))

        return out_messages, out_envelopes


def partition_openai_messages(
    messages: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[ChannelEnvelope]]:
    """Stateless helper wrapping OpenAI tool messages in UNTRUSTED_DATA spotlight envelopes."""
    session = DualChannelSession(run_id="partition")
    return session.partition_openai_messages(messages)
