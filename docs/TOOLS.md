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

## Private runs and operator review

The gateway counts private-read reservations within a workspace and run, including uncertain reads. After such a reservation, external actions require an operator's approval for the exact grant and its next call. A private read in another run does not change this run. A further private read invalidates the earlier approval. Approvals expire within five minutes or at grant expiry, whichever comes first. Internal writes remain governed by their grants and call limits. Classify external side effects carefully.

Open `/console` with the operator credential. Select an active external grant, obtain its original arguments independently from the trusted issuer, and enter them in the review form. Check the agent, run, generation, used-call count, destination, version and argument preview before approving one call. The gateway verifies the exact binding and current generation. A concurrent change can invalidate the approval. The API is `POST /v1/action-grants/{grant_id}/approve` with operator authentication and JSON containing `agent, run_id, tool, arguments, generation, used_calls`. Read the current counters from `GET /v1/overview`. A grant can be revoked with `DELETE /v1/action-grants/{grant_id}`. Revocation cannot recall an already dispatched action.

## Handler integration and lost receipts

Implement a handler behind your own HTTPS endpoint. For `tickets.update`, register a fixed URL, `effect=write` and an explicit version. Validate the gateway bearer token and the ticket schema. Verify the `Idempotency-Key` equals the body's `operation_id`. Persist the operation ID and its bound request before updating the ticket. Use your ticket provider's idempotency mechanism or an atomic local transaction to avoid duplicate effects. Return HTTP 200 with `{"operation_id":"<original ID>","result":{"updated":true}}` only after the effect is confirmed. Ensure the result contains no unnecessary personal data.

A timeout, process crash or invalid response can leave a pending or unknown operation. Do not resend using a new request ID. The same request ID retrieves the gateway's status without a new dispatch. A fresh successful result is returned once and is not retained for replay.

For receipt lookup, implement an authenticated GET on the same registered URL with `operation_id` as the query parameter. Look up the durable record and return HTTP 200 with exactly `{"operation_id":"<original ID>","tool":"tickets.update","status":"completed"}` only when completion is verified. Otherwise return a non-200 response. The gateway checks the original tool and argument binding before querying the handler. In the console, select **Verify handler receipt**, obtain the original arguments from the trusted issuer and enter them. The API is `POST /v1/action-operations/{operation_id}/reconcile` with operator authentication and `{"tool":"tickets.update","arguments":{...}}`. Verification performs a GET, never a repeat POST, and does not restore the consumed call. An unavailable or unverified receipt leaves the operation unresolved. Investigate provider records manually.

Protect operator access and the local ledger. Grant binding covers the configured URL, effect, version and exact arguments. The gateway stores a hash of the binding, so low-entropy arguments may still be guessable. The operator must trust the handler's receipt and the issuer's authorization decisions. The gateway cannot independently prove downstream effects or prevent bypasses through other credentials and network routes.

## Policy stages

A7 tracks private-read reservations for the whole run across agents and blocks subsequent external invocations. A8 adds a short-lived approval for the next call on the exact grant, bound to the current private-read generation and used-call count. The reservation consumes the approval even if the handler outcome is unknown.

A9 holds further writes or external actions on the same grant while a previous operation is pending or unknown. This limits duplicate effects after a lost response, including when the grant has multiple calls remaining. Independent grants can still refer to the same real-world effect, so the issuer must avoid issuing duplicates.

A10 adds operator-only receipt verification for a held operation. The operator supplies the original tool and arguments, and the gateway verifies the binding before making the read-only GET described above. A verified completion clears the hold for a later independent use if the grant remains valid and has calls left. No call is refunded and the original action is never resent. A handler without a reliable receipt lookup can leave the hold unresolved indefinitely.

A11 adds operator-only `DELETE /v1/action-runs/{run_id}`. This permanently stops all new grants, approvals and reservations in the workspace for that run, even before issuance. Replays and receipt checks still work. Previously admitted actions may finish. Do not carry agent context into a new run to get around a stop.

A12 requires a separate `FB_REFUND_AGENTS` identity map in hybrid deployments. Never share those identities, credentials or execution contexts with general tool agents. See [the upgrade procedure](../deploy/README.md). The two adapters have separate ledgers, separate snapshots and separate policy domains.

A14–A17 add aggregate workflow caps, weighted grants, verified accounting totals and independent checks of explicit batch size. See [workflow budgets](RUN_SDK.md) before configuring `FB_REQUIRE_RUN_BUDGET=yes` and `unit_field`. The flat argument list must reflect the real effect of the handler.

A18–A24 add one-level parent/child runs (`parent_run_id`), cross-grant action intents (`intent_id`, `FB_REQUIRE_ACTION_INTENT=yes`), compound tool effects (`effect_fields` and `effect_units`), and exact operator review even at generation zero for compound `private_read` + `external` actions.

## Compound effects & MCP integration

Configure a tool with a primary `effect` and an optional `effect_fields` mapping (for example `{"external": "recipients", "private_read": "records", "write": "tickets"}`). The mapped fields must be nonempty top-level lists of nonblank strings or integer IDs. Compound grants require `intent_id`, `max_calls=1`, a run budget, and matching primary `units_per_call`. A compound `private_read` + `external` action requires exact operator approval even at generation zero on a fresh run. See [workflow budgets](RUN_SDK.md#compound-tool-effects) and [MCP integration](MCP_INTEGRATION.md) for the `<20`-line `FirebreakMCPAdapter` wrapper.
