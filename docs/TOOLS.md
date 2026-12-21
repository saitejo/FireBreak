# Customer-configured actions

Use the action gateway to authorize a specific tool invocation within a run. The trusted backend approves exact arguments and issues a bounded grant. The agent receives only its own gateway credential. The gateway calls a customer-operated HTTPS JSON handler with a separate tool credential. This integration supports customer handlers, including email sending, file sharing, record reads and ticket updates. Each handler implements its own provider integration. Specialized Stripe refunds use the separate refund integration.

## Configure a handler

Set `FB_TOOLS` in the gateway environment to a JSON mapping. This example contains placeholders only.

```json
{
  "email.send": {
    "url": "https://tools.example.com/send",
    "token": "<unique-secret-32+-ASCII>",
    "effect": "external",
    "version": "v1"
  }
}
```

Use a unique secret for each handler and keep it in a secret manager. Set the effect to `read`, `private_read`, `write` or `external` according to the actual effect. Version the handler contract when semantics change. Restrict gateway egress to approved endpoints. Do not expose handler credentials to agents.

The gateway sends an HTTPS POST with `Authorization: Bearer <tool token>` and an `Idempotency-Key`. The JSON body has `operation_id`, `tool`, `agent`, `run_id` and `arguments`. Return HTTP 200 with a JSON object containing the same `operation_id` and a `result` object, within the 64 KiB response limit.

```json
{"operation_id": "<same operation ID>", "result": {"accepted": true}}
```

Authenticate the gateway, validate the tool schema and apply provider-side idempotency where available. Keep provider credentials inside the handler. Treat timeouts or malformed responses as uncertain and reconcile with the provider. The gateway does not follow redirects or resend the action automatically.

## Trusted issuer

After independently approving the run, tool and exact arguments, call the issuer from a trusted backend. Persist grant ID and expiry before issuing. Use a short expiry within 24 hours and 1–1,000 maximum calls.

```python
import os
from sdk.actions import ActionIssuerClient

with ActionIssuerClient(os.environ["FIREBREAK_URL"], os.environ["FIREBREAK_ISSUER_TOKEN"]) as issuer:
    grant = issuer.issue(
        grant_id=approved_grant_id, agent="support", run_id=approved_run_id,
        tool="email.send", arguments=approved_arguments,
        expires_at=approved_expiry, max_calls=1,
    )
```

The client posts `grant_id, agent, run_id, tool, arguments, expires_at, max_calls` to `/v1/action-grants`. It returns the grant fields without arguments, with optional `revoked` and `used_calls`. Arguments must be a JSON object with at most 16 nested container levels. Integers must have absolute value at most 2^53−1. Floats are unsupported.

## Agent tool wrapper

Bind the approved run and grant in trusted workflow code. Persist a request ID for each intended action. Expose only the minimum tool interface to the model.

```python
import os
from sdk.actions import ActionAgentClient, UncertainAction
from sdk.refunds import GatewayError

client = ActionAgentClient(os.environ["FIREBREAK_URL"], os.environ["FIREBREAK_AGENT_TOKEN"])

def make_send_tool(run_id, grant_id, request_id, approved_arguments):
    def send():
        try:
            return client.execute(
                run_id=run_id, grant_id=grant_id, request_id=request_id,
                tool="email.send", arguments=approved_arguments,
            )
        except UncertainAction:
            return {"status": "review_required"}
        except GatewayError:
            return {"status": "unavailable"}
    return send
```

Register the returned function with your agent framework and close the client at shutdown. The client posts `run_id, grant_id, request_id, tool, arguments` to `/v1/actions`. A completed response contains `operation_id, status, fresh` and, on fresh success, a `result` object. Replays may omit the result. Pending, unknown, malformed responses and transport failures raise `UncertainAction`. Reconcile using the original request ID and operator records. Do not create a new ID or call the provider directly to work around an uncertain outcome.

Keep issuer and agent tokens separate. Do not put credentials or sensitive result data in prompts, traces or logs. Return only the information the agent needs. Restrict direct provider access from the agent. The SDK cannot enforce network isolation. Use HTTPS in production. HTTP is permitted only for loopback development. Tests use a mock transport and do not establish live provider integration.
