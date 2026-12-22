# One reservation for one business action

Use this when two workers could receive permission to perform the same action, such as a ticket update retried by a replacement agent.

| Identifier | Chosen by | Purpose |
| --- | --- | --- |
| Run | Trusted workflow service | Shared exposure, review history and stop boundary |
| Grant | Trusted issuer | One exact authorization for a particular agent and run |
| Intent | Trusted business service | One occurrence of a business action across grants and worker changes |
| Request | Agent wrapper | Recover the receipt for an attempt by that agent |
| Operation | Gateway | Identify the accepted reservation to the downstream handler |

## Integration

Create a durable business record before issuing a grant. Use an opaque ID independent of the retry number and agent identity. Record approved inputs and the intended occurrence, including a schedule occurrence for recurring work. Assign the same ID to replacement grants only when the effect is genuinely the same. Give a deliberately repeated action its own ID even if the arguments match. Keep sensitive data out of all IDs.

Send `intent_id` only to the issuer route. A keyed grant has `max_calls=1` and a write or external effect. Every grant using a given key in a workspace must have the same tool, handler version, URL, effect, canonical arguments and unit cost. An independently authorized replacement may change the agent, run or expiry. Keep related runs under one parent. Identity alone does not carry read history. Linkage does not remove an old grant's authority. Revoke obsolete grants before handoff to ensure the replacement is the only eligible caller.

Only an original agent with the same request scope can replay a receipt. Another grant sees `intent_consumed` without operation ID or result data. An operator can inspect `intent_id` and `intent_status` on grants through the authenticated overview, then look up an unresolved receipt. Changing a handler contract while an operation is uncertain can strand the lookup. Preserve receipt access. A receipt confirms completion and never releases the ID for another use.

## Safety argument

For workspace w and intent i let G(w,i) be the grants linked to i. Let X(g) be one if the ledger has ever reserved grant g, otherwise zero. For every committed prefix require

```text
Σ X(g) ≤ 1    for g ∈ G(w,i).
```

Initially the sum is zero. Each transaction that admits a keyed operation reads the current occupancy under the SQLite writer lock. If spent it rejects. If empty it inserts one operation with that key and increments the winning grant's counter atomically. A unique partial index independently restricts the pair (workspace, intent) on operation rows. Denial and rollback create no occupancy. Receipt transitions, credential rotation, expiry, review and revocation never remove occupancy. Replay returns a prior receipt without another insert. Induction yields the bound, assuming durable state and trusted software. The ledger stores counts and key links and validates their consistency at startup.

## Why an uncertain operation remains spent

Consider two executions that persist the same reservation. In the first the worker exits before delivering the POST. In the second the handler commits the effect, then its reply is lost. Until independent evidence arrives the gateway sees the same persistent state. Always resending would duplicate the second effect. Never resending can strand the first. An automatic policy using only local state cannot guarantee both eventual delivery and absence of duplication for arbitrary handlers.

A verified receipt can separate some cases. Use atomic downstream idempotency and authoritative receipt storage wherever possible. The gateway has no independent way to verify how many real effects the handler performed. Its local result is at most one admission for a declared ID. It cannot detect a second ID for the same real-world action.

## Evidence and limits

- [AWS Builders' Library on safe retries](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/) describes explicit client tokens, detecting inconsistent parameters and late retries. Firebreak assigns that responsibility to the trusted business service. A20 retains IDs indefinitely. Capacity planning must include that growth.
- Lee et al., [Implementing Linearizability at Large Scale and Low Latency](https://web.stanford.edu/~ouster/cgi-bin/papers/rifl.pdf), discuss durable completion records, locating them on retries and reclaiming them. Their atomicity assumptions do not automatically hold across independent HTTPS handlers. Firebreak makes the narrower local reservation claim.
- [An AI agent practitioner discussion](https://www.reddit.com/r/AI_Agents/comments/1uldys5/agent_idempotency_keys_should_identify_the/) distinguishes retries from separate scheduled occurrences. This is anecdotal motivation for the identical-payload control. It supplies no reliability rate or evidence of buying intent.
- [SQLite unique partial indexes](https://www.sqlite.org/partialindex.html) support enforcing uniqueness only on operation rows with a key. Legacy null keys remain unprotected. Read [the upgrade notes](../deploy/README.md) before enabling strict mode.
