# Run budget SDK

A14 optionally requires a shared exposure budget for each action run. Set `FB_REQUIRE_RUN_BUDGET=yes` on the gateway to require the trusted issuer to create a run before issuing any grant. Configure this mode deliberately. Run caps apply across agents and grants in the same workspace and run. They count gross reservations in each effect class, including unknown outcomes. Replays and reconciliation do not restore capacity.

## Trusted issuer

Create the run from the trusted backend before issuing a grant. Choose limits from your own risk policy. All four integer caps are required, from 0 through 1,000,000. Zero disallows fresh reservations in that dimension. Keep the issuer token out of the agent runtime.

```python
import os
from sdk.actions import ActionIssuerClient

limits = {"read": 20, "private_read": 5, "write": 3, "external": 1}
with ActionIssuerClient(os.environ["FIREBREAK_URL"], os.environ["FIREBREAK_ISSUER_TOKEN"]) as issuer:
    run = issuer.create_run("run_001", limits)
    # After independently approving the exact arguments, issue the grant.
    grant = issuer.issue(
        grant_id=approved_grant_id,
        agent="support",
        run_id=run["run_id"],
        tool="tickets.update",
        arguments=approved_arguments,
        expires_at=approved_expiry,
        max_calls=1,
    )
```

The client posts `{"run_id": ..., "limits": {...}}` to `/v1/action-runs` and requires the same fields and values in the response. Preserve the run ID and limits when recovering from an uncertain creation response. Do not create a new run to evade an exhausted or stopped budget.

## Operator

With the operator credential, `GET /v1/action-runs/{run_id}` returns the run ID, limits, used counters and `stopped_at`. Inspect the counters and outstanding operations before deciding whether to stop the run. `DELETE /v1/action-runs/{run_id}` stops future fresh admissions for the run. It does not cancel actions already dispatched. Receipt reconciliation remains a separate operator workflow.

The agent continues to use `ActionAgentClient.execute` with its own token and the original request ID. Never send issuer or operator credentials to the model. A shared budget does not replace exact-argument grants, private-run approval, or provider idempotency.

## Weighted grants

The issuer can set `units_per_call` on `issue`. It defaults to one and accepts integers from 1 through 1,000,000. The default keeps the existing wire format. For a weighted grant, the client sends the value and verifies that the gateway returns the same value.

```python
grant = issuer.issue(
    grant_id=approved_grant_id, agent="support", run_id=run["run_id"],
    tool="records.read", arguments={"record_ids": approved_record_ids},
    expires_at=approved_expiry, max_calls=1,
    units_per_call=len(approved_record_ids),
)
```

The trusted issuer must derive units from validated arguments and the effect's measurement policy. Units might represent recipients, records or items. Do not accept a model's asserted cost. Define consistent units for each effect and reject empty or oversized batches. The agent cannot set the cost at execution time.

The operator's run view reports gross units used by effect. A fresh reservation consumes the grant's fixed units, including when the outcome is pending or unknown. Replay and reconciliation do not refund units. The call-count limit remains independent of the shared unit budget. Incorrect unit attribution can understate actual exposure.

## Verify explicit batch counts at the gateway

A17 supports an optional `unit_field` on a registered tool. For example, the following tool charges one unit per explicit recipient.

```json
{
  "email.send": {
    "url": "https://tools.example.invalid/send",
    "token": "REPLACE_WITH_A_UNIQUE_SECRET_FROM_YOUR_VAULT",
    "effect": "external",
    "version": "v2",
    "unit_field": "recipients"
  }
}
```

The trusted issuer sends `arguments={"recipients": ["a@example.invalid", "b@example.invalid"]}` with `units_per_call=2`. The gateway requires a preexisting run budget even for a single item. It independently compares the declared units to the length of that nonempty top-level array and rejects mismatches. Each element must be an integer or nonblank string. Duplicates cost one unit each. The handler must still validate addresses, permissions, optional cc/bcc fields, groups, forwarding and expansion. A counted tool must reject secondary or implicit destinations that escape this list.

Changing the field changes the binding. Drain pending operations and preserve old receipt access before a registry change. A tool without this setting continues to rely on accurate issuer declarations. In one shared effect, choose a common unit across all tools. A cap on the number of recipients does not constrain the sensitivity of each message.

## Parent and child runs

A18 permits one level of child runs, with up to 128 children per parent. Create the parent first, then create each child with the keyword-only `parent_run_id`. The SDK omits the field for independent roots and validates the exact parent echo for children.

```python
with ActionIssuerClient(os.environ["FIREBREAK_URL"], os.environ["FIREBREAK_ISSUER_TOKEN"]) as issuer:
    root = issuer.create_run("case_root", {"read": 20, "private_read": 5, "write": 3, "external": 1})
    child = issuer.create_run(
        "case_child", {"read": 5, "private_read": 2, "write": 1, "external": 1},
        parent_run_id=root["run_id"],
    )
```

The parent budget covers its own reservations and all child reservations. Each child also has its own limits. Private-read generation for external approval is group-wide across the parent and children. A parent stop covers the children. A child stop applies only to that child. Independent roots remain separate. These controls cannot cancel already dispatched work. Trusted issuers must assign related work to the same group and avoid creating independent roots to bypass limits.

## Cross-grant action intents

A20 lets a trusted issuer link grants for one intended write or external action with an `intent_id`. Set `FB_REQUIRE_ACTION_INTENT=yes` to require this identifier for writes and external actions, including grants issued before the setting was enabled. Existing grants without an intent cannot make fresh reservations under that setting.

```python
with ActionIssuerClient(os.environ["FIREBREAK_URL"], os.environ["FIREBREAK_ISSUER_TOKEN"]) as issuer:
    grant = issuer.issue(
        grant_id=approved_grant_id, agent="support", run_id=approved_run_id,
        tool="email.send", arguments=approved_arguments,
        expires_at=approved_expiry, max_calls=1, intent_id=business_intent_id,
    )
```

Use the same durable intent ID for grants representing the same business action, even across runs or agents. Linked grants in a workspace must agree on the exact handler binding and units. An intent grant permits one call. The first grant to reserve wins. A later fresh reservation on another linked grant is rejected even after reconciliation. The other grant cannot retrieve the first grant's result.

The issuer must derive intent identity from trusted business records. A new intent ID for the same action can bypass this deduplication boundary. Keep provider-side idempotency and independent reconciliation. The agent API remains unchanged and never chooses the intent ID at execution time.

Strict intent enforcement is persisted per actions database. Clearing the environment setting cannot disable a previous opt-in. Reconcile old unkeyed work before migrating. See [intent safety and recovery](INTENTS.md) and the [deployment procedure](../deploy/README.md).

## Compound tool effects

A24 allows an issuer to bind multiple effect dimensions to one action. Configure the customer handler with a primary `effect` and an `effect_fields` mapping. For example, a send operation may read records and update tickets as well as contact recipients.

```json
{
  "email.send": {
    "url": "https://tools.example.com/send",
    "token": "<unique-handler-secret>",
    "effect": "external",
    "version": "v2",
    "effect_fields": {
      "external": "recipients",
      "private_read": "records",
      "write": "tickets"
    }
  }
}
```

The mapped fields are top-level nonempty lists of nonblank strings or integer IDs in the approved arguments. The gateway counts their items. The primary effect is external when present, otherwise write. Use a version change when the handler's effects or contract change.

```python
with ActionIssuerClient(os.environ["FIREBREAK_URL"], os.environ["FIREBREAK_ISSUER_TOKEN"]) as issuer:
    grant = issuer.issue(
        grant_id=approved_grant_id, agent="support", run_id=approved_run_id,
        tool="email.send", arguments=approved_arguments,
        expires_at=approved_expiry, max_calls=1, intent_id=business_intent_id,
        units_per_call=len(approved_arguments["recipients"]),
        effect_units={
            "external": len(approved_arguments["recipients"]),
            "private_read": len(approved_arguments["records"]),
            "write": len(approved_arguments["tickets"]),
        },
    )
```

The issuer supplies two to four effect dimensions with integer counts from 1 through 1,000,000. At least one dimension must be write or external. Compound grants require an intent ID, one call and a run budget. The SDK checks the primary count against `units_per_call` and verifies the exact vector in the response. The agent cannot choose the vector.

A compound private-read and external action requires exact operator approval even at generation zero on a fresh run. Use the existing operator approval route with the grant's exact arguments and current generation and used-call count. The issuer must verify the handler's actual effects and the meaning of each item. Counts cannot bound unreported downstream work or replace provider-side idempotency.

## Policy epochs and signed rules (A25)

`ActionIssuerClient.issue(...)` accepts optional `rule_ids=["r1", ...]` (sorted and deduplicated client-side). `PolicyOperatorClient` wraps the operator-authenticated A25 endpoints:

- `create_policy_rule(rule_id=..., incident_id=..., source_doc=..., approver=..., session_id=..., payload=..., supersedes_rule_id=None, derived_from_rule_id=None)`
- `list_policy_rules()`
- `quarantine_policy_rule(rule_id)`
- `revoke_policy_rule(rule_id)`
- `bump_policy_epoch()`
