# Firebreak · A4 authorization architecture

A support agent can request a refund. Its only inputs are a grant ID, a stable request ID and an integer number of US cents. The trusted order service authenticates the customer, verifies ownership, checks refund eligibility and fixes the charge, agent, expiry and aggregate amount. Only the gateway has a Stripe key.

```mermaid
flowchart LR
    O[Trusted order service] -->|issuer token| G[Immutable grant]
    A[Agent tool wrapper] -->|agent token| R[Atomic reservation]
    G --> R
    R -->|fresh only| P[Charge preflight]
    P -->|validated USD charge| S[Stripe refund]
    S -->|receipt or uncertainty| L[(Local ledger)]
    R --> L
    L --> C[Operator console]
    C -->|verify receipt or revoke| R2[Operator API]
    R2 --> L
    R2 -->|read only| S
```

Use one customer, one provider account, one clock, one local durable volume and one gateway worker per installation. The marketing site runs in a different process, with a different data volume, credential and route set. The site cannot issue grants. Neither service imports the previous model, memory or attack-generation stack. A customer that leaves a second route to Stripe accessible to the agent has bypassed this design.

## What a credential buys

| Principal | Allowed | Excluded |
| --- | --- | --- |
| Order service | Issue a charge-specific grant valid at most 24 hours | Submit refunds, read operations |
| Agent | Request refunds for grants assigned to this identity | Specify customer, charge, destination, workspace or an increased budget |
| Operator | Read events and operations, revoke grants and verify unresolved receipts | Issue grants, send a refund or release uncertain funds unilaterally |
| Sales | Read and delete applications on the separate website | All payment routes |

Agent identity comes from the bearer credential. An agent can use any remaining authority assigned to it if it knows the grant ID. Bind the grant and request IDs in trusted workflow code. Give distinct principals distinct credentials. Grants for the same charge add authority, so the issuer must deduplicate business approvals and protect against reissuing the same entitlement. A model score, a memory match or an operator narrative cannot increase authority.

## The transaction boundary

1. Reject ambiguous JSON and malformed amounts. Authenticate the caller and verify the grant's agent. The idempotency key is the tuple of workspace, agent and request ID. If that tuple exists, the same grant and amount return the existing record even after revocation. Changed parameters conflict.
2. A fresh call acquires the SQLite writer lock before reading policy state. Check expiration, revocation, grant, day, outstanding and flow limits. Insert the pending operation, update balances and append an event in the same commit.
3. Only the reserving invocation may call the provider. Read the fixed charge and check its ID, currency, test/live mode, paid status and capture. A failure here is a decline with no refund POST. After the POST boundary, any ambiguity remains charged. One local operation supplies one provider idempotency key and one metadata reference.
4. The service verifies the returned refund ID, amount, currency, charge and metadata. A matching refund object means submitted. It does not establish settlement. A crash can leave a pending reservation even if no POST was sent. Duplicate callers can read that status but cannot send again.
5. Reconciliation retrieves a specific refund from Stripe using the gateway's credential. A matching object moves pending or unknown to submitted. An absent receipt leaves the hold intact. Never presume failure after elapsed time. The cost is that missing evidence can stall a workspace indefinitely. The current service has no automated way to release a stranded unposted reservation.

The authorization instant is the reservation commit. Revocation cannot recall already admitted work. A forceful process stop, inconsistent backups or out-of-band provider activity require manual reconciliation. Stripe's [idempotency documentation](https://docs.stripe.com/api/idempotent_requests) describes finite key retention. The gateway retains request IDs locally and never automatically resends an uncertain POST.

## Admission as a conservation law

For operation i let xᵢ be positive cents, gᵢ its grant, dᵢ its UTC reservation day, sᵢ its status and tᵢ its integer reservation second. Define

- G(g) = Σ xᵢ over non-declined operations for grant g.
- D(d) = Σ xᵢ over non-declined operations on reservation day d.
- U = Σ xᵢ over all pending and unknown operations, including earlier days.

For grant cap Lg, daily cap Ld, unresolved cap Lu, and available gross attempt credit c in cents, the maximum admissible next amount before scope checks is

```text
m = max(0, min(Lg − G(g), Ld − D(today), Lu − U, floor(c))).
```

This is exact for the scalar budget checks. Each constraint is necessary. If x ≤ m, adding x preserves all four at once. The writer lock linearizes reservations. Initially the balances are zero. Replays and denials add nothing. Submission removes x only from U. A decline before dispatch removes x from G, the original day and U. Unknown removes nothing. Induction proves the bounds under fixed limits, a durable consistent ledger, an honest clock and a single enforcement path. Lowering a limit below an existing balance freezes new reservations in that dimension until the balance falls. An already committed obligation cannot be retroactively reduced.

### Money in flight

Count-based queue length misses the difference between a pending $1 and a pending $1,000 refund. For observation horizon T and each request's unresolved interval Iᵢ, integrate the step function of outstanding cents.

```text
∫[0,T] U(t) dt = Σ xᵢ · length(Iᵢ ∩ [0,T])
```

Every active interval contributes a rectangle of height xᵢ. This identity handles unresolved observations at both boundaries. In a stable long-run regime with finite means and negligible boundary effects, mean outstanding cents equal arrival rate times E[amount × unresolved duration]. This is a value-weighted application of [Little's law](https://doi.org/10.1287/opre.9.3.383). Multiplying separate averages drops the covariance. With 50% of jobs at $1 for 1 second and 50% at $99 for 99 seconds, one arrival per second gives a $4,901 mean outstanding amount. The product of means gives only $2,500. Neither mean is a tail guarantee. Lu bounds exposure even when those assumptions fail.

### Gross flow across midnight

A calendar limit can admit twice its value within seconds. Inspired by the [token bucket in RFC 3290, Appendix A](https://www.rfc-editor.org/rfc/rfc3290.html#appendix-A), use a second constraint with capacity B and refill Ld / 86,400 cents per second. Store credit in integer cent-seconds. For a fresh admission with elapsed seconds Δ, compute

```text
q' = min(86,400 B, q + Δ Ld) − 86,400 x.
```

Reject negative credit or a backward tick. Declines do not refund this credit. Summing the recurrence over any contiguous admitted interval and dropping saturation losses bounds gross admissions by B + Ld × duration / 86,400. The consequence is a bound on requests admitted, not the settlement times of a payment processor. A jump forward can refill the bucket. Monitor clock synchronization. Changing configuration, restoring older state or deleting flow history breaks continuity of this claim.

The inverse problem is useful during onboarding. Given a sanitized chronological trace, compute the smallest B that preserves every request. [The exact linear scan](SIZING.md) is checked against a quadratic oracle on 500 seeded traces. A minimum larger than the accepted daily ceiling is an explicit infeasibility result. Revisit the workflow instead of silently relaxing a risk limit.

## Validation and failure boundaries

[Finite state exploration](../experiments/model_check.py) exhausts the specified two-day abstraction. It does not validate SQLite, TLS, provider semantics or arbitrary interleavings of network callbacks. [Gateway tests](../backend/tests/test_gateway.py) use a synthetic HTTP transport. [Recovery checks](../backend/tests/test_recovery.py) verify consistency of three accounting balances against recorded operations at startup. They provide no protection against a malicious database administrator, a rolled-back but internally consistent snapshot, or changes to the flow bucket itself.

No compliance certification, general prompt-injection immunity, guaranteed provider delivery, agent intent verification or autonomous settlement is claimed. Protect the host, restrict ingress and egress, isolate backups, rotate credentials, stage upgrades with payments disabled and obtain independent security and payments review before live use.
