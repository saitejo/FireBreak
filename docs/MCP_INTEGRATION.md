# MCP & Agent Tool-Loop Integration

`sdk/mcp_adapter.py` gives pilot teams a fail-closed, zero-extra-dependency wrapper around Firebreak's `ActionAgentClient` (and optional trusted `ActionIssuerClient`) for standard MCP `tools/call` loops.

## Quickstart (<20 lines)

```python
import os
from sdk.actions import ActionAgentClient
from sdk.mcp_adapter import ActionUncertain, ApprovalRequired, FirebreakMCPAdapter, PolicyStaleOrDenied

agent = ActionAgentClient(os.environ["FIREBREAK_URL"], os.environ["FIREBREAK_AGENT_TOKEN"])
adapter = FirebreakMCPAdapter(agent)

def run_mcp_tool(mcp_request, *, run_id, grant_id):
    try:
        return adapter.handle_tool_call(mcp_request, run_id=run_id, grant_id=grant_id)
    except ApprovalRequired as pause:
        return {"status": "approval_required", "grant_id": pause.grant_id,
                "generation": pause.generation, "call_index": pause.call_index, "digest": pause.digest}
    except PolicyStaleOrDenied as denied:
        return {"status": "denied", "reason": denied.reason}
    except ActionUncertain as hold:
        return {"status": "reconcile_required", "request_id": hold.request_id}
```

## Trusted issuer helper

Keep `ActionIssuerClient` in your trusted backend process only. Register `MCPToolSpec` definitions with `effect_fields` or `unit_field` so the issuer computes exact unit counts automatically from validated arguments:

```python
from sdk.actions import ActionIssuerClient
from sdk.mcp_adapter import FirebreakMCPAdapter, MCPToolSpec

tools = {
    "email.send": MCPToolSpec(
        name="email.send",
        effect="external",
        effect_fields={"external": "recipients", "private_read": "records", "write": "tickets"},
        requires_intent=True,
    )
}
issuer = ActionIssuerClient(os.environ["FIREBREAK_URL"], os.environ["FIREBREAK_ISSUER_TOKEN"])
adapter = FirebreakMCPAdapter(agent, issuer_client=issuer, tools=tools)
grant = adapter.issue_grant(
    grant_id="g_001", agent="support", run_id="run_001", tool="email.send",
    arguments=approved_args, expires_at=expires_at, max_calls=1, business_key="case-42",
)
```

## Structured failure modes

- `SchemaRugPullError`: Tool `schema_hash` changed since it was pinned from `tools/list` (caught locally before dispatch or returned as `schema_hash_mismatch` by the gateway).
- `ApprovalRequired`: Human-in-the-loop pause carrying `grant_id`, `generation`, `call_index`, and canonical `digest`. Resume with the same deterministic `request_id` after operator approval.
- `PolicyStaleOrDenied`: Gateway rejected the action (`policy_epoch_stale`, `rule_superseded`, `rule_quarantined`, `rule_revoked`, `rule_tampered`, `arg_constraint_failed`, `run_stopped`, `budget_exceeded`, etc.).
- `ActionUncertain`: Transport error, timeout, or `pending`/`unknown` outcome. **Never auto-retry mutations.** Reconcile with the preserved `request_id` via operator receipt verification.

## A26 SEAL schema pinning & anti-override

Pin MCP tool metadata from `tools/list` with `compute_tool_schema_hash(name, description, input_schema)` and pass `schema_hash`, optional `compartments`, and optional `arg_constraints` when creating `MCPToolSpec` or calling `issue_grant(...)`.

## Honest threat boundary

- **Anti-override:** `handle_tool_call` rejects agent-supplied `effect_units`, `units_per_call`, `handler_url`, `intent_id`, `policy_epoch`, `rule_ids`, `schema_hash`, `compartments`, and `arg_constraints` before contacting the gateway.
- **Deterministic IDs:** `deterministic_request_id` and `deterministic_intent_id` derive stable SHA-256 keys from canonical JSON; never generate random IDs on retry.
- **No network isolation:** This adapter cannot prevent a compromised agent runtime from calling a provider directly if it holds provider credentials or unrestricted egress. Keep issuer/operator/provider tokens strictly out of agent processes.
