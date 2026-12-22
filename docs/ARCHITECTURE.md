# Firebreak · Authorization for multi-agent workflows

A workflow can have several agents, several grants and several tools. The gateway decides whether each proposed action may consume **one more piece of shared authority**. A trusted issuer defines the workflow, acceptable arguments and unit costs. The gateway records the decision before any handler receives a request. An operator can stop the run, authorize a reviewed external action or recover a verified receipt.

Consider a researcher reading three records and a writer sending a summary. The backend assigns both agents the same run, budgets three private records and five external recipients, and grants an exact list of recipients. Once the read is reserved, sending requires a separate human review. A confirmed three-person send leaves room for two recipients across all remaining grants. An ambiguous three-person send costs the same and also holds its grant. A second grant for a three-person batch cannot fit. This relies on trustworthy counts, shared context boundaries and honest handler classification.

```mermaid
flowchart LR
    I[Trusted workflow service] -->|run budget and exact grants| G
    A[Agent A] -->|scoped invocation| G[Gateway]
    B[Agent B] -->|scoped invocation| G
    O[Operator] -->|review or stop| G
    G -->|atomic reservation| L[(SQLite ledger)]
    L -->|fresh only| H[Fixed customer HTTPS handler]
    H -->|matching result or unknown| L
    O -->|verify receipt through gateway| R[Read-only lookup]
    R --> H
```

## What the gateway can establish

1. An issuer authenticates the business request independently. It chooses one stable run ID per shared context. Require budgets with `FB_REQUIRE_RUN_BUDGET=yes`. Create the run before any grant. Without this setting, legacy runs may still use one-unit grants without a run cap.
2. Each immutable grant binds a workspace, agent, run, expiry, call count and unit cost. Its digest covers the registered tool, version, effect, fixed destination and canonical JSON arguments. Expiry is within 24 hours. Agents cannot supply a handler URL or unit charge at execution time. The registry and trusted handler determine actual behavior.
3. The gateway serializes fresh reservations through SQLite `BEGIN IMMEDIATE`. It checks identity and binding before replay. A matching replay returns only the operation identifier and status. A fresh action must satisfy all admission rules, including revocation, permanent run stop, call count, exposure, outstanding mutations and privacy review. Reservation, audit event, grant increment and usage totals commit together.
4. The gateway then sends one request with the operation ID as its idempotency key. A completed result can be returned to the initial caller. Result bodies are not persisted. Timeout, crash or malformed reply consumes capacity and can leave a pending or unknown operation. A trusted receipt lookup can advance it to completed. A late timeout cannot undo that state.
5. An operator stop is permanent for that run. New admissions and approvals cease after the stop commits. A reservation already committed can still be dispatched. Freeze downstream credentials separately when incident response requires it.

## Two different quantities must be conserved

For a grant g, let n(g) denote its number of admitted operations and m(g) its maximum calls. Let c(g) be its issuer-defined positive integer cost and e(g) one of the four effects. For a budgeted run r, define its gross unit vector U and cap vector B, ordered by public reads, private reads, internal writes and external actions.

```text
U[r,e] = Σ c(g) n(g)   over grants in r whose bound effect is e
0 ≤ n(g) ≤ m(g)                  0 ≤ U[r,e] ≤ B[r,e]
admit(g) requires n(g) + 1 ≤ m(g) and U[r,e(g)] + c(g) ≤ B[r,e(g)]
```

The empty ledger satisfies both inequalities. Induct on committed reservations in writer order. A fresh reservation increases one n by one and one U by c, after both checks. No other coordinate changes. A rollback changes neither. Replay, denial, receipt lookup and completion add no capacity. Therefore every committed prefix obeys both bounds. This is a deterministic admission bound for declared units. A bound on actual recipients additionally requires the handler to enforce the exact recipient expansion and the issuer to use a conservative charge. A mailing list with mutable membership needs independent validation or explicit expansion before approval.

With A17 the registry can require `unit_field`, a nonempty top-level array of explicit identifiers. The gateway independently checks the cost at issuance. Binding the arguments and field makes that check apply to the exact subsequent invocation. Counting list entries cannot measure indirect effects such as forwarding or resolving a group. The customer handler must enforce that contract. See the [miscount experiment](../experiments/cost_validation.py).

A16 maintains U and call counts using a [SQLite row trigger](https://www.sqlite.org/lang_createtrigger.html) and [UPSERT](https://www.sqlite.org/lang_upsert.html). It reconstructs a missing totals table on migration. Startup compares persisted totals with grouped operations and rejects mismatches. This adds an indexed write per reservation and linear verification work at startup. See [measurements](../ARCHITECTURE_COMPARISONS.md) and [independent exposure model](EXPOSURE_ORACLE.md).

## Review is a single-use state transition

Let E(r) be the **number** of private-read reservations in r, including uncertain and pre-classification legacy operations. It counts events, independently of the unit cost of each read. A grant g with external effect in a run with E(r) greater than zero needs operator approval of the exact scope at the current pair (E(r), n(g)). The approval lasts at most 300 seconds and never outlasts the grant.

A new private reservation increments E and invalidates all earlier reviews in that run. Using the reviewed grant increments n and consumes that exact approval, even on timeout. No two serialized reservations can consume the same pair. An expired approval cannot be renewed by replaying the same cursor. Use a newly reviewed grant only after checking for unresolved effects. The issuer must prevent duplicate real-world intent across distinct grants.

This orders admissions. It cannot establish a semantic information-flow proof over an agent's memory. A write to an externally visible ticket must be classified as external. An agent able to transfer private context to a new, unrelated run is outside the guarantee. See the [independent policy comparison](DIFFERENTIAL.md), [review capacity simulation](REVIEW_QUEUE.md) and [pilot assessment](PILOT.md).

## Delegated runs and shared authority

A trusted issuer can partition a workflow into a root and up to 128 child runs. The issuer declares `parent_run_id` when it creates each child budget. A child cannot be attached later, move to a different root, add descendants or claim a larger cap than its parent. Both the budget and its creation event retain the declared parent. Independent roots keep their own context. The gateway has no way to recognize a hidden transfer to an unlinked agent.

For a root p let F(p) consist of p and every child, including stopped children. Let L be the local usage of a run as defined by U above, and let E count local private reservations. With one grant g targeting a member r, the additional rules are

```text
family_usage[p,e] = Σ L[r,e] for r ∈ F(p)
family_generation[p] = Σ E(r) for r ∈ F(p)
family_usage[p,e(g)] + c(g) ≤ B[p,e(g)]
if r ≠ p, L[r,e(g)] + c(g) ≤ B[r,e(g)]
```

A child's cap is an upper bound, with no guaranteed allocation. Suppose two children each have a cap of three and the parent has five. If the first uses three, at most two remain for the second and the parent together. A sibling can consume the available headroom first. The root's operator view reports inclusive usage. The child's view reports local usage. A child can show remaining local units even when its family has no capacity left.

In one serialized transaction, only one L changes. The two checks preserve both the changed local bound and the one affected family bound. Linking an empty child contributes zero. Stops leave usage and history in place. Therefore the family bound follows by the same induction as the local bound. No upper bound on the number of distinct roots follows. Selecting correct roots is part of the issuer's policy.

The approval cursor uses the family generation and the exact grant's consumed call count. A private read in any sibling invalidates every earlier unconsumed family approval. New children inherit history immediately. An unrelated sibling send may consequently need unnecessary review. A parent stop blocks child grants, reviews, fresh admissions and new links. A child stop leaves the rest of the family live. Receipt lookup and exact replay remain available.

The operation log remains the accounting source. Summing indexed per-run counters requires at most 129 run lookups per family check, even after a long run. Startup independently compares local aggregates and checks family caps and links. A19 also rejects operation or audit inserts missing the current writer epoch. This prevents the tested legacy writers from silently bypassing a rule they do not understand. The mechanism relies on atomic transactions, controlled binary versions and a trusted database. Follow the [offline upgrade procedure](../deploy/README.md). [Paired experiments](../ARCHITECTURE_COMPARISONS.md) record the costs and negative results.

## Reassignment without duplicate authority

One business action can have many valid grants after reassignment. Exact arguments alone cannot tell a retry from two legitimate purchases or recurring messages. With a stable issuer-owned intent ID, a partial unique index on workspace and intent allows only one committed reservation across those grants. Missing evidence leaves the ID consumed. The separate [intent proof and failure model](INTENTS.md) cover the limits of this guarantee. Set `FB_REQUIRE_ACTION_INTENT=yes` to persist mandatory IDs for writes and sends on the volume. Historical unkeyed operations need independent reconciliation.

## Multi-effect compound actions (A24)

A registered handler can declare `effect_fields` (2–4 dimensions, with `write` or `external` as primary) mapping each effect to a top-level identifier list in the arguments. An issuer supplies an immutable `effect_units` vector on a single-use (`max_calls=1`) intent grant with `units_per_call == effect_units[primary]`. On admission, the gateway atomically checks and charges every declared dimension in both the child and parent budgets, rolling back completely if any coordinate exceeds capacity. When a compound action combines `external` and `private_read`, prior operator review is required even at private-read generation 0, and admitting the action increments the family private-read generation so sibling approvals become stale.

A SQLite trigger (`count_secondary_effects`) maintains secondary dimensions in `action_totals`, and startup independently recomputes them via `json_each(o.effect_units)`. A separate `effect_epoch` column and `effects_{table}_v1` trigger fence archived A23 writers so they cannot admit operations that ignore `effect_units`. [Paired measurements](../ARCHITECTURE_COMPARISONS.md) record both the safety outcomes and the modest reopen/sequential latency overhead. Declared vectors bound registered list lengths only and cannot infer semantic sensitivity.

## Policy epochs, rule supersession, and signed provenance (A25)

Each workspace carries a monotonic `policy_epoch` (starting at 1), incremented whenever an operator bumps the epoch or supersedes, quarantines, or revokes a rule in `policy_rules`. Rules are signed with HMAC-SHA256 (`FB_POLICY_SIGNING_KEY` or a persisted workspace key in `action_policy_keys`) and verified fail-closed on read, issuance, reservation, and startup. Immutable `supersedes_rule_id` and `derived_from_rule_id` links reject cycles, duplicate successors, and cross-workspace references. Recording a rule always appends a distinct row to `policy_incident_claims` so duplicate `incident_id` claims never silently merge.

Grants and approvals record the `policy_epoch` at creation, and grants may bind optional `rule_ids`. Inside `BEGIN IMMEDIATE`, `reserve(...)` checks that the grant and any approval match the current workspace `policy_epoch` and that every bound rule and `derived_from_rule_id` ancestor is active, unsuperseded, and untampered. `action_events` logs `policy_epoch`, `rule_ids`, and `gate_decision`. A `policy_fence` column and `policy_fence_{table}_v1` trigger prevent archived A24 writers from mutating an upgraded volume.

## SEAL: compartment taint, schema pinning, and total predicates (A26)

A26 extends the gateway with three fail-closed controls:
1. **Compartment-indexed taint lattice (`compartments`):** Canonical sorted lowercase tokens (`^[a-z0-9_-]{1,32}$`, max 16) tracked per `(workspace, run_id, compartment)` in `action_compartment_taint`. Untagged `private_read` taints `"*"` (global) and invalidates all external grants; tagged `private_read` increments both its compartment and the global legacy count (keeping untagged external grants fail-closed); tagged external grants check only `"*"` plus their own `compartments`.
2. **MCP schema rug-pull pinning (`schema_hash`):** 64-char lowercase SHA-256 folded into the immutable grant binding and checked on `POST /v1/actions` (`schema_hash_mismatch` on mismatch).
3. **Total deterministic argument predicates (`arg_constraints`):** Linear-time operators (`eq`, `in`, `prefix`, `suffix`, `domain`, `lte`, `gte` rejecting `bool`, `max_len`, `not_contains`) with no regex or eval, validated at issuance (`invalid_arg_constraints`) and evaluated inside `BEGIN IMMEDIATE` (`arg_constraint_failed`).

A `seal_fence` column and `seal_fence_{table}_v1` trigger block archived A25 writers (12/12 fenced).

## CARL: conservation-coupled anytime risk lattices (A27)

A27 adds an opt-in per-root-run `action_risk_state(workspace, run_id, wealth, tau0, gamma, fatigue, updated_at)` table (missing row defaults to multiplier `1.0`). Inside `BEGIN IMMEDIATE`, `reserve(...)` computes the strictly clamped attenuation multiplier:
```text
att = max(0.0, min(1.0, min(1.0, (tau0 / max(wealth, tau0)) ** gamma) * (1.0 - fatigue)))
eff_cap = floor(hard_cap * att) <= hard_cap
```
Children inherit their root family's risk state. When `used + units <= hard_cap` and `used + units > eff_cap`, reservation fails closed with `risk_attenuated_cap` (403) and logs `(wealth, fatigue, att)` on `action_events`. Operator-authenticated routes (`/v1/runs/{run_id}/risk-policy`, `/risk-signal`, `/fatigue`, `/risk-state`) reject agent tokens and validate all floats strictly finite. A `carl_fence` column and `carl_fence_{table}_v1` trigger fence archived A26 writers (12/12 fenced).

## Pohlhausen BL-CBF, Kelly-GRAPA auto-betting, and Shannon bit-budget (A28)

A28 extends `action_risk_state` with migration-safe columns (`mode`, `re_low`, `re_high`, `in_boundary`, `step_count`, `score_sum`, `score_sq_sum`, `max_bits`, `bits_used`) and `action_grants.bits_per_call`. In `pohlhausen_bl_cbf` mode, `reserve(...)` applies a Schmitt-Trigger hysteresis barrier (`Re >= re_low` latches `in_boundary=1`, clears at `Re < 0.6 * re_low`) and enforces `units <= floor(psi * (hard_cap - used))` with Pohlhausen quartic $\Psi(\eta)=(1-\eta)^3(1+\eta)$, denying `cbf_step_barrier` (403). `auto_bet=True` computes a strictly predictable Kelly-GRAPA bet from prior `(step_count, score_sum, score_sq_sum)`. `POST /v1/runs/{run_id}/bit-budget` enforces an additive Shannon bit-budget (`bit_budget_exceeded` 403). An `a28_fence` column and trigger block archived A27 writers (12/12 fenced).

## Audit hash chain, kinetic proofreading, and spectral $R_0^{\text{eff}}$ (A29)

A29 adds `prev_hash`/`entry_hash` SHA-256 chaining on `action_events` verified fail-closed on reopen (`sqlite3.DatabaseError("audit_chain_tampered")`) and via `GET /v1/audit/verify`. Grants support optional `proofread_stages` (`0..4`) advanced by `POST /v1/action-grants/{grant_id}/proofread-step` and reset to `0` on epoch bumps, rule quarantine/revoke, compartment taint, or risk anomalies (`score > mu0`). `POST /v1/runs/{run_id}/spectral-risk` runs zero-NumPy 128-iteration power iteration to evaluate `eff_r0 = base_r0 * attenuation`. An `a29_fence` column and trigger block archived A28 writers (12/12 fenced).

## Signing-key rotation, SOC2 export, and audit checkpointing (A30)

A30 adds `policy_rules.key_id` with `FB_POLICY_SIGNING_KEYS` JSON key-ring rotation (signing new rules with the active key, verifying old rules by stored `key_id`, failing closed on missing/mismatched keys), operator-authenticated `GET /v1/audit/export` (full `GENESIS` chain verification + rules/claims counts for offline SOC2 verification), and HMAC-signed `action_audit_checkpoints` for fast tail-only startup verification (2.68× faster 128-child reopen vs A29). An `a30_fence` column and trigger block archived A29 writers (12/12 fenced).

## Writer contention and restart

The gateway admits SQLite writers through one process-local lock per ledger. It acquires that lock before attempting the database writer lock. A transaction still needs `BEGIN IMMEDIATE`. Another instance cannot bypass the database constraint. A separate snapshot connection serves reads. Each admission commits before its network call. No request holds the writer while waiting for a remote handler.

For a synchronized burst, let sᵢ be each critical section's actual service time in acquisition order and hᵢ the idle interval before that section. From the start of the burst to the last completed section, elapsed time is the sum of the sᵢ and hᵢ. A single serialized writer cannot complete the burst in less than the sum of those service times. A21 targets wasted waiting between owners. A22 reduces repeated connection setup within each section. The experiment measures elapsed time and does not attribute a precise fraction of improvement to each internal term. The local lock offers no ordering or starvation guarantee. Connection acquisition and the SQLite busy timeout use a shared remaining wait allowance. This does not impose an absolute transaction or network deadline.

One lazy writer is bound to the creating process and database file identity. Read handles are independent. The connection is discarded after unexpected failures, including an incomplete transaction. Shutdown closes the writer. Do not fork a process holding a connection, rename a live database or swap it under load. The PID and device/inode checks detect some mistakes. They cannot make arbitrary filesystem changes safe. See [Python's SQLite threading rules](https://docs.python.org/3.13/library/sqlite3.html#sqlite3.connect) and [SQLite's file and process guidance](https://www.sqlite.org/howtocorrupt.html).

At startup A23 verifies operations against grants and intent links, checks stored totals against independent per-effect aggregation, and only then validates the local and family budgets from those verified totals. In the same writer transaction it compares trigger definitions to the expected SQL and repairs missing or changed definitions. Healthy restarts leave the schema unchanged. Startup still scans history. [Measured outcomes](../ARCHITECTURE_COMPARISONS.md) cover both improvement and regressions.

## Deployment boundary

Use one workspace on one durable volume and one worker. Keep issuer, operator, agent and handler credentials separate. Deny agent egress to alternate routes. Persist the issuer's canonical arguments privately for review and reconciliation. The ledger contains business identifiers and digests that can disclose low-entropy inputs to a reader. Isolate and encrypt storage and backups. Preserve versioned receipt endpoints until outstanding operations drain.

The implementation assumes trusted storage and clocks, an honest issuer and accurate tool effects. Ledger rollback, administrator compromise, an alternative execution path, duplicate grants, wrong identity linkage, incorrectly charged batches or false handler receipts can invalidate these assumptions. The gateway neither trains on production requests nor delegates authorization to a model. [Integration](TOOLS.md) · [Run SDK](RUN_SDK.md) · [Deployment](../deploy/README.md).

## Optional USD refund adapter

Hybrid deployments require a disjoint set of agent credentials. A Stripe grant has its own limits and no general workflow ID. General tool stops, reviews and budgets cannot protect the separate refund route. Isolate the agent contexts as well as the credentials. The two operator snapshots are taken separately.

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

### Refund credentials

| Principal | Allowed | Excluded |
| --- | --- | --- |
| Order service | Issue a charge-specific grant valid at most 24 hours | Submit refunds, read operations |
| Agent | Request refunds for grants assigned to this identity | Specify customer, charge, destination, workspace or an increased budget |
| Operator | Read events and operations, revoke grants and verify unresolved receipts | Issue grants, send a refund or release uncertain funds unilaterally |
| Sales | Read and delete applications on the separate website | All payment routes |

Agent identity comes from the bearer credential. An agent can use any remaining authority assigned to it if it knows the grant ID. Bind the grant and request IDs in trusted workflow code. Give distinct principals distinct credentials. Grants for the same charge add authority, so the issuer must deduplicate business approvals and protect against reissuing the same entitlement. A model score, a memory match or an operator narrative cannot increase authority.

### Refund transaction boundary

1. Reject ambiguous JSON and malformed amounts. Authenticate the caller and verify the grant's agent. The idempotency key is the tuple of workspace, agent and request ID. If that tuple exists, the same grant and amount return the existing record even after revocation. Changed parameters conflict.
2. A fresh call acquires the SQLite writer lock before reading policy state. Check expiration, revocation, grant, day, outstanding and flow limits. Insert the pending operation, update balances and append an event in the same commit.
3. Only the reserving invocation may call the provider. Read the fixed charge and check its ID, currency, test/live mode, paid status and capture. A failure here is a decline with no refund POST. After the POST boundary, any ambiguity remains charged. One local operation supplies one provider idempotency key and one metadata reference.
4. The service verifies the returned refund ID, amount, currency, charge and metadata. A matching refund object means submitted. It does not establish settlement. A crash can leave a pending reservation even if no POST was sent. Duplicate callers can read that status but cannot send again.
5. Reconciliation retrieves a specific refund from Stripe using the gateway's credential. A matching object moves pending or unknown to submitted. An absent receipt leaves the hold intact. Never presume failure after elapsed time. The cost is that missing evidence can stall a workspace indefinitely. The current service has no automated way to release a stranded unposted reservation.

The authorization instant is the reservation commit. Revocation cannot recall already admitted work. A forceful process stop, inconsistent backups or out-of-band provider activity require manual reconciliation. Stripe's [idempotency documentation](https://docs.stripe.com/api/idempotent_requests) describes finite key retention. The gateway retains request IDs locally and never automatically resends an uncertain POST.

### Refund admission as a conservation law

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

### Refund validation and failure boundaries

[Finite state exploration](../experiments/model_check.py) exhausts the specified two-day abstraction. It does not validate SQLite, TLS, provider semantics or arbitrary interleavings of network callbacks. [Gateway tests](../backend/tests/test_gateway.py) use a synthetic HTTP transport. [Recovery checks](../backend/tests/test_recovery.py) verify consistency of three accounting balances against recorded operations at startup. They provide no protection against a malicious database administrator, a rolled-back but internally consistent snapshot, or changes to the flow bucket itself.

No compliance certification, general prompt-injection immunity, guaranteed provider delivery, agent intent verification or autonomous settlement is claimed. Protect the host, restrict ingress and egress, isolate backups, rotate credentials, stage upgrades with payments disabled and obtain independent security and payments review before live use.
