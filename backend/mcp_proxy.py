"""Native Streamable-HTTP MCP JSON-RPC 2.0 Proxy Gateway for Firebreak.

Exposes a single ``POST /mcp`` FastAPI ``APIRouter`` supporting:
- ``initialize``: returns MCP server capabilities and protocol version.
- ``tools/list``: returns registered tools with canonical SHA-256 ``schema_hash``,
  ``effect``, ``compartments``, and ``effect_fields`` metadata.
- ``tools/call``: validates ``_meta`` (``grant_id``, ``request_id``, optional
  ``schema_hash``), rejects agent-supplied forbidden overrides, routes strictly
  through Firebreak's ACID ``ActionLedger.reserve`` -> ``handler.send`` ->
  ``finish`` path (zero bypass), and returns JSON-RPC 2.0 results or structured
  error codes:

  - ``-32001``: ``approval_required`` (``private_run``)
  - ``-32002``: ``schema_hash_mismatch`` (MCP tool rug pull)
  - ``-32003``: ``policy_epoch_stale`` / ``rule_*``
  - ``-32004``: budget / risk / CBF / bit-budget / grant / arg constraint denial
  - ``-32005``: uncertain outcome (``pending`` / ``unknown`` — never auto-retry)
  - ``-32600`` / ``-32601`` / ``-32602``: standard JSON-RPC errors
"""
from __future__ import annotations

from typing import Any, Callable, Mapping

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from backend.ledger import Denied
from backend.tool_router import Invocation
from sdk.mcp_adapter import FORBIDDEN_AGENT_FIELDS, compute_tool_schema_hash

MCP_PROTOCOL_VERSION = "2025-03-26"


def _jsonrpc_ok(req_id: Any, result: dict[str, Any]) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": result})


def _jsonrpc_error(req_id: Any, code: int, message: str, data: dict[str, Any] | None = None) -> JSONResponse:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return JSONResponse({"jsonrpc": "2.0", "id": req_id, "error": err})


def _error_code_for_reason(reason: str) -> int:
    lower = reason.lower()
    if lower in ("private_run", "approval_required") or "approval" in lower:
        return -32001
    if lower == "schema_hash_mismatch":
        return -32002
    if lower == "policy_epoch_stale" or lower.startswith("rule_"):
        return -32003
    if lower in ("pending", "unknown", "uncertain"):
        return -32005
    return -32004


def create_mcp_router(
    *,
    workspace: str,
    tools: Mapping[str, Any],
    worker: Callable[..., str],
    transport: Any = None,
) -> APIRouter:
    """Create a Firebreak-guarded MCP JSON-RPC 2.0 ``APIRouter`` at ``POST /mcp``."""
    router = APIRouter()

    @router.post("/mcp")
    async def mcp_endpoint(request: Request, agent: str = Depends(worker)):
        try:
            payload = await request.json()
        except Exception:
            return _jsonrpc_error(None, -32700, "Parse error")

        if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0":
            return _jsonrpc_error(payload.get("id") if isinstance(payload, dict) else None, -32600, "Invalid Request")

        req_id = payload.get("id")
        method = payload.get("method")
        params = payload.get("params") or {}
        if not isinstance(method, str) or not isinstance(params, dict):
            return _jsonrpc_error(req_id, -32600, "Invalid Request")

        if method == "initialize":
            return _jsonrpc_ok(
                req_id,
                {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "firebreak-mcp-proxy", "version": "1.0.0"},
                },
            )

        if method == "tools/list":
            tool_items = []
            for name, handler in sorted(tools.items()):
                schema_hash = getattr(handler, "schema_hash", None) or compute_tool_schema_hash(
                    name, f"Firebreak-guarded tool {name}", {"type": "object"}
                )
                item: dict[str, Any] = {
                    "name": name,
                    "description": f"Firebreak-guarded tool ({getattr(handler, 'effect', 'write')})",
                    "inputSchema": {"type": "object"},
                    "schema_hash": schema_hash,
                    "effect": getattr(handler, "effect", None),
                }
                compartments = getattr(handler, "compartments", None)
                if compartments is not None:
                    item["compartments"] = list(compartments)
                effect_fields = getattr(handler, "effect_fields", None)
                if effect_fields is not None:
                    item["effect_fields"] = dict(effect_fields)
                tool_items.append(item)
            return _jsonrpc_ok(req_id, {"tools": tool_items})

        if method == "tools/call":
            tool_name = params.get("name")
            arguments = params.get("arguments")
            meta = params.get("_meta")
            if not isinstance(tool_name, str) or not isinstance(arguments, dict) or not isinstance(meta, dict):
                return _jsonrpc_error(req_id, -32602, "Invalid params: name, arguments, and _meta are required")

            forbidden = sorted(FORBIDDEN_AGENT_FIELDS.intersection(arguments.keys()))
            if forbidden:
                return _jsonrpc_error(
                    req_id,
                    -32602,
                    f"Agent cannot supply or override protected fields: {', '.join(forbidden)}",
                    {"reason": "forbidden_override", "fields": forbidden},
                )

            handler = tools.get(tool_name)
            if handler is None:
                return _jsonrpc_error(req_id, -32004, "unregistered_tool", {"reason": "unregistered_tool"})

            grant_id = meta.get("grant_id")
            run_id = meta.get("run_id")
            request_id = meta.get("request_id")
            schema_hash = meta.get("schema_hash")
            if not all(isinstance(v, str) and v for v in (grant_id, run_id, request_id)):
                return _jsonrpc_error(
                    req_id, -32602, "Invalid _meta: grant_id, run_id, and request_id are required"
                )

            expected_hash = getattr(handler, "schema_hash", None)
            if expected_hash is not None and schema_hash != expected_hash:
                return _jsonrpc_error(
                    req_id,
                    -32002,
                    "schema_hash_mismatch",
                    {"reason": "schema_hash_mismatch", "tool": tool_name},
                )

            ledger = request.app.state.actions
            try:
                inv = Invocation(
                    run_id=run_id,
                    grant_id=grant_id,
                    request_id=request_id,
                    tool=tool_name,
                    arguments=arguments,
                    schema_hash=schema_hash,
                )
            except Exception as exc:
                return _jsonrpc_error(req_id, -32602, f"Invalid invocation: {exc}")

            try:
                receipt = ledger.reserve(
                    workspace,
                    agent,
                    binding=handler.binding(inv.arguments),
                    effect=handler.effect,
                    schema_hash=inv.schema_hash,
                    arguments=inv.arguments,
                    **inv.model_dump(exclude={"arguments", "schema_hash"}),
                )
            except Denied as exc:
                reason = str(exc)
                return _jsonrpc_error(
                    req_id,
                    _error_code_for_reason(reason),
                    reason,
                    {"reason": reason, "tool": tool_name, "grant_id": grant_id},
                )

            if not receipt["fresh"]:
                status = receipt.get("status")
                if status in ("pending", "unknown"):
                    return _jsonrpc_error(
                        req_id,
                        -32005,
                        "uncertain_outcome",
                        {"reason": status, "operation_id": receipt.get("operation_id"), "request_id": request_id},
                    )
                return _jsonrpc_ok(
                    req_id,
                    {
                        "content": [{"type": "text", "text": "completed (replayed)"}],
                        "structuredContent": receipt,
                        "isError": False,
                    },
                )

            op = receipt["operation_id"]
            result = handler.send(op, agent, inv, transport)
            status = "unknown" if result is None else "completed"
            final = ledger.finish(workspace, op, status)
            if status == "unknown" and final.get("status") != "completed":
                return _jsonrpc_error(
                    req_id,
                    -32005,
                    "uncertain_outcome",
                    {"reason": "unknown", "operation_id": op, "request_id": request_id},
                )

            out = final if result is None and final.get("status") == "completed" else {
                "operation_id": op,
                "fresh": True,
                "status": status,
                **({"result": result} if result is not None else {}),
            }
            return _jsonrpc_ok(
                req_id,
                {
                    "content": [{"type": "text", "text": "completed"}],
                    "structuredContent": out,
                    "isError": False,
                },
            )

        return _jsonrpc_error(req_id, -32601, f"Method not found: {method}")

    return router
