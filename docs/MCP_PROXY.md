# Native MCP JSON-RPC 2.0 Proxy Gateway (`POST /mcp`)

`backend/mcp_proxy.py` provides a FastAPI `APIRouter` exposing a Firebreak-guarded Streamable-HTTP MCP JSON-RPC 2.0 endpoint at `POST /mcp`.

## Supported Methods

- `initialize`: Returns MCP protocol version (`2025-03-26`) and server capabilities.
- `tools/list`: Returns registered tools with canonical SHA-256 `schema_hash`, `effect`, `compartments`, and `effect_fields` metadata.
- `tools/call`: Requires `params.name`, `params.arguments`, and `params._meta` (`grant_id`, `run_id`, `request_id`, optional `schema_hash`). Routes strictly through Firebreak's `ActionLedger.reserve` → `handler.send` → `finish` path with zero bypass.

## Structured JSON-RPC Error Codes

| Code | Meaning |
| --- | --- |
| `-32001` | `approval_required` / `private_run` (pause for operator approval) |
| `-32002` | `schema_hash_mismatch` (MCP tool rug pull detected) |
| `-32003` | `policy_epoch_stale` or `rule_*` provenance/quarantine denial |
| `-32004` | Budget, risk, DT-CBF, bit-budget, grant, or argument constraint denial |
| `-32005` | Uncertain outcome (`pending` / `unknown` — never auto-retry) |
| `-32602` | Invalid params or forbidden agent override (`effect_units`, `units_per_call`, `handler_url`, `policy_epoch`, `rule_ids`, `schema_hash`, `compartments`, `arg_constraints`) |

## Mounting

```python
from backend.mcp_proxy import create_mcp_router

app.include_router(
    create_mcp_router(workspace=workspace, tools=tools, worker=worker, transport=transport)
)
```
