"""Fail-closed MCP & agent tool-loop adapter over Firebreak's Action SDK.

Provides a minimal (<20-line) wrapper around ``ActionAgentClient`` (and an
optional trusted ``ActionIssuerClient`` helper) using only the Python standard
library plus ``sdk.actions`` / ``sdk.refunds``.

Security properties:
- Validates standard MCP ``tools/call`` envelopes and canonical JSON arguments.
- Rejects agent attempts to supply or override ``effect_units``,
  ``units_per_call``, ``handler_url``, ``intent_id``, ``policy_epoch``, or
  ``rule_ids``.
- Auto-computes exact unit counts from configured ``effect_fields`` /
  ``unit_field`` on the trusted issuer helper side.
- Uses deterministic ``request_id`` and ``intent_id`` derivation (no random
  retry keys).
- Never auto-retries uncertain or failed mutations.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Mapping

import httpx

from .actions import ActionAgentClient, ActionIssuerClient, UncertainAction, _arguments, _tool
from .refunds import GatewayError, _identifier

VALID_EFFECTS = frozenset({"read", "private_read", "write", "external"})

# Fields an agent must NEVER be allowed to supply or override in tools/call.
FORBIDDEN_AGENT_FIELDS = frozenset({
    "effect_units",
    "units_per_call",
    "handler_url",
    "intent_id",
    "policy_epoch",
    "rule_ids",
    "schema_hash",
    "compartments",
    "arg_constraints",
})

POLICY_DENIAL_REASONS = frozenset({
    "policy_epoch_stale",
    "rule_superseded",
    "rule_quarantined",
    "rule_revoked",
    "rule_tampered",
    "run_stopped",
    "budget_exceeded",
    "grant_revoked",
    "grant_expired",
    "grant_exhausted",
    "grant_mismatch",
    "intent_consumed",
    "approval_expired",
    "approval_invalid",
})


class ApprovalRequired(GatewayError):
    """Human-in-the-loop pause required before dispatching the action."""

    def __init__(
        self,
        message: str,
        *,
        grant_id: str,
        generation: int = 0,
        call_index: int = 0,
        digest: str = "",
        tool: str = "",
        reason: str = "approval_required",
    ):
        super().__init__(message)
        self.grant_id = grant_id
        self.generation = generation
        self.call_index = call_index
        self.digest = digest
        self.tool = tool
        self.reason = reason


class PolicyStaleOrDenied(GatewayError):
    """Action denied by policy epoch, rule state, budget, or run stop."""

    def __init__(
        self,
        message: str,
        *,
        reason: str = "policy_denied",
        status_code: int | None = None,
        tool: str = "",
        grant_id: str = "",
    ):
        super().__init__(message)
        self.reason = reason
        self.status_code = status_code
        self.tool = tool
        self.grant_id = grant_id


class SchemaRugPullError(PolicyStaleOrDenied):
    """MCP tool schema or description changed since it was pinned."""

    def __init__(
        self,
        message: str,
        *,
        tool: str = "",
        grant_id: str = "",
        expected_hash: str = "",
        actual_hash: str = "",
        status_code: int | None = 403,
    ):
        super().__init__(
            message,
            reason="schema_hash_mismatch",
            status_code=status_code,
            tool=tool,
            grant_id=grant_id,
        )
        self.expected_hash = expected_hash
        self.actual_hash = actual_hash


class ActionUncertain(UncertainAction):
    """Outcome is pending/unknown or transport failed. Never auto-retry."""

    def __init__(
        self,
        message: str,
        *,
        request_id: str = "",
        grant_id: str = "",
        tool: str = "",
    ):
        super().__init__(message)
        self.request_id = request_id
        self.grant_id = grant_id
        self.tool = tool


def canonical_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    """Validate and return a canonical JSON-safe argument dict."""
    return _arguments(arguments)


def canonical_json(value: Any) -> str:
    """Serialize a validated value into canonical sorted JSON."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def compute_tool_schema_hash(
    name: str,
    description: str = "",
    input_schema: dict[str, Any] | None = None,
) -> str:
    """Compute a deterministic SHA-256 hex digest over MCP tool metadata.

    Bind the returned hash from ``tools/list`` into the Firebreak grant and
    pass it on ``tools/call`` to fail closed against silent tool rug pulls.
    """
    payload = {
        "name": _tool(name),
        "description": description if isinstance(description, str) else "",
        "inputSchema": input_schema if input_schema is not None else {},
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def canonical_digest(
    tool: str,
    arguments: dict[str, Any],
    *,
    run_id: str | None = None,
    grant_id: str | None = None,
    agent: str | None = None,
) -> str:
    """Compute a deterministic SHA-256 hex digest for approval binding."""
    payload: dict[str, Any] = {
        "tool": _tool(tool),
        "arguments": canonical_arguments(arguments),
    }
    if run_id is not None:
        payload["run_id"] = _identifier(run_id)
    if grant_id is not None:
        payload["grant_id"] = _identifier(grant_id)
    if agent is not None:
        payload["agent"] = _identifier(agent)
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def deterministic_request_id(
    run_id: str,
    grant_id: str,
    tool: str,
    arguments: dict[str, Any],
    *,
    call_index: int = 0,
) -> str:
    """Derive a stable, valid request ID for retries without random keys."""
    if type(call_index) is not int or call_index < 0:
        raise ValueError("call_index must be a non-negative integer")
    seed = canonical_json({
        "run_id": _identifier(run_id),
        "grant_id": _identifier(grant_id),
        "tool": _tool(tool),
        "arguments": canonical_arguments(arguments),
        "call_index": call_index,
    })
    return "req_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]


def deterministic_intent_id(
    business_key: str,
    tool: str,
    arguments: dict[str, Any],
) -> str:
    """Derive a stable, valid intent ID from a trusted business key."""
    if not isinstance(business_key, str) or not business_key.strip():
        raise ValueError("business_key must be a non-empty string")
    seed = canonical_json({
        "business_key": business_key,
        "tool": _tool(tool),
        "arguments": canonical_arguments(arguments),
    })
    return "int_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]


def _check_no_forbidden_fields(arguments: dict[str, Any]) -> None:
    present = sorted(FORBIDDEN_AGENT_FIELDS.intersection(arguments.keys()))
    if present:
        raise ValueError(f"Agent cannot supply or override protected fields: {', '.join(present)}")


def _count_list_field(arguments: dict[str, Any], field_name: str) -> int:
    if field_name not in arguments:
        raise ValueError(f"Missing required unit field '{field_name}'")
    items = arguments[field_name]
    if not isinstance(items, list) or not items:
        raise ValueError(f"Field '{field_name}' must be a non-empty list")
    for item in items:
        if type(item) is int:
            continue
        if isinstance(item, str) and item.strip():
            continue
        raise ValueError(f"Items in '{field_name}' must be integers or non-blank strings")
    return len(items)


@dataclass(frozen=True)
class MCPToolSpec:
    """Trusted tool definition used by the issuer helper and agent guard."""

    name: str
    effect: str
    unit_field: str | None = None
    effect_fields: dict[str, str] | None = None
    requires_intent: bool = False
    schema_hash: str | None = None
    compartments: tuple[str, ...] | list[str] | None = None
    arg_constraints: dict[str, dict[str, Any]] | None = None
    description: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _tool(self.name)
        if self.effect not in VALID_EFFECTS:
            raise ValueError(f"Invalid effect: {self.effect}")
        if self.effect_fields is not None:
            if (not isinstance(self.effect_fields, dict)
                    or not 2 <= len(self.effect_fields) <= 4
                    or not set(self.effect_fields) <= VALID_EFFECTS
                    or not ({"write", "external"} & set(self.effect_fields))):
                raise ValueError("Invalid effect_fields mapping")
            if any(not isinstance(k, str) or not isinstance(v, str) or not v
                   for k, v in self.effect_fields.items()):
                raise ValueError("effect_fields keys and values must be non-empty strings")
        if self.unit_field is not None and (not isinstance(self.unit_field, str) or not self.unit_field):
            raise ValueError("Invalid unit_field")

    @property
    def is_compound(self) -> bool:
        return self.effect_fields is not None

    def compute_effect_units(self, arguments: dict[str, Any]) -> dict[str, int] | None:
        """Compute exact compound effect counts from validated arguments."""
        args = canonical_arguments(arguments)
        if self.effect_fields is None:
            return None
        return {dim: _count_list_field(args, key) for dim, key in self.effect_fields.items()}

    def compute_units_per_call(self, arguments: dict[str, Any]) -> int:
        """Compute primary units_per_call from validated arguments."""
        args = canonical_arguments(arguments)
        if self.effect_fields is not None:
            units = self.compute_effect_units(args)
            assert units is not None
            primary = "external" if "external" in units else "write"
            return units[primary]
        if self.unit_field is not None:
            return _count_list_field(args, self.unit_field)
        return 1


def _parse_mcp_call(request: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    """Parse a standard MCP tools/call envelope or {name, arguments} dict."""
    if not isinstance(request, Mapping):
        raise ValueError("MCP request must be a mapping")
    if "params" in request:
        method = request.get("method")
        if method is not None and method != "tools/call":
            raise ValueError(f"Unsupported MCP method: {method}")
        params = request["params"]
        if not isinstance(params, Mapping):
            raise ValueError("MCP params must be a mapping")
    else:
        params = request

    name = params.get("name")
    arguments = params.get("arguments", {})
    if not isinstance(arguments, dict):
        raise ValueError("MCP tool arguments must be a JSON object")
    return _tool(name), arguments


def _extract_detail(response: httpx.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        return ""
    if isinstance(data, dict):
        detail = data.get("detail")
        if isinstance(detail, str):
            return detail
        if isinstance(detail, dict) and isinstance(detail.get("reason"), str):
            return detail["reason"]
        if isinstance(data.get("reason"), str):
            return data["reason"]
    return ""


class FirebreakMCPAdapter:
    """Adapter bridging MCP ``tools/call`` loops to Firebreak's Action gateway.

    Keep ``issuer_client`` strictly in your trusted backend process; never pass
    issuer credentials into an agent runtime.
    """

    def __init__(
        self,
        agent_client: ActionAgentClient,
        *,
        issuer_client: ActionIssuerClient | None = None,
        tools: Mapping[str, MCPToolSpec] | None = None,
    ):
        self._agent = agent_client
        self._issuer = issuer_client
        self._tools: dict[str, MCPToolSpec] = dict(tools) if tools else {}

    def register_tool(self, spec: MCPToolSpec) -> None:
        self._tools[spec.name] = spec

    def issue_grant(
        self,
        *,
        grant_id: str,
        agent: str,
        run_id: str,
        tool: str,
        arguments: dict[str, Any],
        expires_at: int,
        max_calls: int = 1,
        intent_id: str | None = None,
        business_key: str | None = None,
        schema_hash: str | None = None,
        compartments: list[str] | tuple[str, ...] | None = None,
        arg_constraints: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Trusted backend helper: compute exact unit counts and issue a grant."""
        if self._issuer is None:
            raise RuntimeError("issuer_client is required to issue grants")
        tool_name = _tool(tool)
        args = canonical_arguments(arguments)
        spec = self._tools.get(tool_name)

        effect_units: dict[str, int] | None = None
        units_per_call = 1
        if spec is not None:
            effect_units = spec.compute_effect_units(args)
            units_per_call = spec.compute_units_per_call(args)
            if (spec.is_compound or spec.requires_intent) and intent_id is None:
                if business_key is not None:
                    intent_id = deterministic_intent_id(business_key, tool_name, args)
                else:
                    raise ValueError(f"Tool '{tool_name}' requires intent_id or business_key")
            if schema_hash is None:
                schema_hash = spec.schema_hash
            if compartments is None and spec.compartments is not None:
                compartments = list(spec.compartments)
            if arg_constraints is None:
                arg_constraints = spec.arg_constraints
        elif intent_id is None and business_key is not None:
            intent_id = deterministic_intent_id(business_key, tool_name, args)

        extra: dict[str, Any] = {}
        if schema_hash is not None:
            extra["schema_hash"] = schema_hash
        if compartments is not None:
            extra["compartments"] = list(compartments)
        if arg_constraints is not None:
            extra["arg_constraints"] = arg_constraints

        return self._issuer.issue(
            grant_id=grant_id,
            agent=agent,
            run_id=run_id,
            tool=tool_name,
            arguments=args,
            expires_at=expires_at,
            max_calls=max_calls,
            units_per_call=units_per_call,
            intent_id=intent_id,
            effect_units=effect_units,
            **extra,
        )

    def handle_tool_call(
        self,
        request: Mapping[str, Any],
        *,
        run_id: str,
        grant_id: str,
        request_id: str | None = None,
        call_index: int = 0,
        generation: int = 0,
        schema_hash: str | None = None,
    ) -> dict[str, Any]:
        """Execute a standard MCP ``tools/call`` request through Firebreak.

        Raises:
            ValueError: Invalid envelope, unknown tool, or forbidden override field.
            SchemaRugPullError: Tool schema hash changed since pinning.
            ApprovalRequired: Gateway requires operator approval before dispatch.
            PolicyStaleOrDenied: Gateway denied by policy epoch, rule, budget, or stop.
            ActionUncertain: Outcome is pending/unknown or transport failed. Do NOT retry.
        """
        tool_name, raw_args = _parse_mcp_call(request)
        spec = self._tools.get(tool_name)
        if self._tools and spec is None:
            raise ValueError(f"Unknown or unregistered tool: {tool_name}")

        # Reject any agent attempt to override gateway-enforced fields.
        _check_no_forbidden_fields(raw_args)
        args = canonical_arguments(raw_args)

        effective_schema_hash = schema_hash
        if spec is not None and spec.schema_hash is not None:
            if schema_hash is not None and schema_hash != spec.schema_hash:
                raise SchemaRugPullError(
                    f"Tool '{tool_name}' schema hash mismatch against pinned value",
                    tool=tool_name,
                    grant_id=grant_id,
                    expected_hash=spec.schema_hash,
                    actual_hash=schema_hash,
                    status_code=None,
                )
            if effective_schema_hash is None:
                effective_schema_hash = spec.schema_hash

        run_id = _identifier(run_id)
        grant_id = _identifier(grant_id)
        req_id = (
            _identifier(request_id)
            if request_id is not None
            else deterministic_request_id(run_id, grant_id, tool_name, args, call_index=call_index)
        )
        digest = canonical_digest(tool_name, args, run_id=run_id, grant_id=grant_id)

        body: dict[str, Any] = {
            "run_id": run_id,
            "grant_id": grant_id,
            "request_id": req_id,
            "tool": tool_name,
            "arguments": args,
        }
        if effective_schema_hash is not None:
            body["schema_hash"] = effective_schema_hash

        http = getattr(self._agent, "_http", None)
        if http is None:
            try:
                return self._agent.execute(**body)
            except UncertainAction as exc:
                raise ActionUncertain(
                    str(exc), request_id=req_id, grant_id=grant_id, tool=tool_name
                ) from None

        try:
            response = http.post("/v1/actions", json=body)
        except httpx.HTTPError:
            raise ActionUncertain(
                "Gateway request failed; reconcile with original request_id",
                request_id=req_id,
                grant_id=grant_id,
                tool=tool_name,
            ) from None

        if not 200 <= response.status_code < 300:
            detail = _extract_detail(response)
            lower = detail.lower()
            if lower == "schema_hash_mismatch":
                raise SchemaRugPullError(
                    detail or "Tool schema hash mismatch",
                    tool=tool_name,
                    grant_id=grant_id,
                    actual_hash=effective_schema_hash or "",
                    status_code=response.status_code,
                )
            if (
                lower in ("private_run", "approval_required")
                or "approval" in lower
                or (response.status_code == 403 and "review" in lower)
            ):
                raise ApprovalRequired(
                    detail or f"Operator approval required (HTTP {response.status_code})",
                    grant_id=grant_id,
                    generation=generation,
                    call_index=call_index,
                    digest=digest,
                    tool=tool_name,
                    reason=detail or "approval_required",
                )
            if response.status_code in (400, 401, 403, 404, 409, 422, 429):
                reason = detail or f"http_{response.status_code}"
                raise PolicyStaleOrDenied(
                    detail or f"Gateway denied action (HTTP {response.status_code})",
                    reason=reason,
                    status_code=response.status_code,
                    tool=tool_name,
                    grant_id=grant_id,
                )
            raise ActionUncertain(
                f"Gateway returned HTTP {response.status_code}; reconcile with original request_id",
                request_id=req_id,
                grant_id=grant_id,
                tool=tool_name,
            )

        try:
            result = response.json()
        except ValueError:
            raise ActionUncertain(
                "Invalid gateway response",
                request_id=req_id,
                grant_id=grant_id,
                tool=tool_name,
            ) from None

        if not isinstance(result, dict):
            raise ActionUncertain(
                "Invalid gateway response",
                request_id=req_id,
                grant_id=grant_id,
                tool=tool_name,
            )

        try:
            _identifier(result.get("operation_id"))
        except ValueError:
            raise ActionUncertain(
                "Invalid action response",
                request_id=req_id,
                grant_id=grant_id,
                tool=tool_name,
            ) from None

        status = result.get("status")
        if status in ("pending", "unknown"):
            raise ActionUncertain(
                "Action requires operator reconciliation",
                request_id=req_id,
                grant_id=grant_id,
                tool=tool_name,
            )
        if status != "completed" or type(result.get("fresh")) is not bool:
            raise ActionUncertain(
                "Invalid action response",
                request_id=req_id,
                grant_id=grant_id,
                tool=tool_name,
            )
        if (result["fresh"] and "result" not in result
                or "result" in result and not isinstance(result["result"], dict)):
            raise ActionUncertain(
                "Invalid action result",
                request_id=req_id,
                grant_id=grant_id,
                tool=tool_name,
            )
        return {k: result[k] for k in ("operation_id", "status", "fresh", "result") if k in result}
