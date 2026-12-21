# Python refund integration

The minimal client lives in `sdk/refunds.py` and requires httpx. Copy it into your application or put the project root on the Python import path. It talks to the gateway only. Deploy the issuer in a trusted backend and the agent client in a separate runtime with only its own agent token. Stripe credentials stay in the gateway.

## Trusted backend

After authenticating the customer and independently checking charge ownership, policy and amount, issue a short-lived grant. Generate and persist the grant ID in your backend so retries use the same values. Load credentials from your secret manager.

```python
import os
from sdk.refunds import IssuerClient

with IssuerClient(os.environ["FIREBREAK_URL"], os.environ["FIREBREAK_ISSUER_TOKEN"]) as issuer:
    grant = issuer.issue(
        grant_id=approved_grant_id,
        agent="support",
        charge=approved_charge_id,
        limit_cents=approved_limit_cents,
        expires_at=approved_expires_at,  # persisted Unix time, e.g. approval time + 300
    )
# Pass only grant["grant_id"] to the authorized agent workflow.
```

Persist the expiry along with the grant ID before retrying issuance. The gateway rejects conflicting reuse. The backend must validate authorization independently of model output. Grant IDs are identifiers, and the gateway also checks the agent identity.

## Agent tool

Bind the grant ID and durable request ID in trusted workflow code. Expose a narrow tool schema to the model. Do not include tokens, environment variables or client objects in tool arguments, prompts, traces or logs.

```python
import os
from sdk.refunds import AgentClient, GatewayError, UncertainRefund

agent = AgentClient(os.environ["FIREBREAK_URL"], os.environ["FIREBREAK_AGENT_TOKEN"])

def make_refund_tool(grant_id, request_id):
    def request_refund(amount_cents: int):
        try:
            return agent.refund(grant_id=grant_id, request_id=request_id, amount_cents=amount_cents)
        except UncertainRefund:
            return {"status": "review_required"}
        except GatewayError:
            return {"status": "unavailable"}
    return request_refund
```

Register the returned function with your framework's tool interface. Close the client on application shutdown. Persist a unique request ID for each intended refund and its exact amount before calling. Never generate a new ID to retry an uncertain request. Check the operator ledger and reconcile with the payment provider. A submitted status means the provider accepted creation, and settlement may still be pending. Non-2xx responses and transport failures produce sanitized exceptions. No automatic retries or redirects occur.

Use HTTPS with certificate verification in production. HTTP is allowed only for loopback development. Restrict network access and keep the agent away from Stripe credentials and alternate payment paths. The SDK alone cannot enforce that deployment boundary. Do not place issuer and agent credentials in the same process. The gateway is responsible for grant limits and idempotency.

Run the mock transport tests with `.venv/bin/python -m pytest backend/tests/test_refund_sdk.py -q`. These tests exercise local client behavior and do not establish live Stripe integration.
