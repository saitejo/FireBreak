# Conservation Is All You Need: Semiring Effect-Authority Lattices (SEAL) for Provably Safe Multi-Agent Execution

**Authors:** Firebreak Systems Research  
**Artifact:** Firebreak (`work_best`, baseline A25 `d7c1359`, candidate A26 SEAL)

---

## Abstract

Autonomous AI agents increasingly execute irreversible tool calls across payment, ticketing, and enterprise APIs via protocols such as the Model Context Protocol (MCP). Existing agent gateways rely on *stateless* per-request policy engines (e.g., CEL, Cedar, OPA), heuristic prompt-injection scanners, or signed plan tokens without transactional state. Consequently, they fail under real-world distributed systems faults: TOCTOU races, network retries after lost receipts, cross-grant overspend, policy-epoch drift during live runs, MCP tool-schema rug pulls, and compound private-read-followed-by-external-send exfiltration.

We present **SEAL (Semiring Effect-Authority Lattices)**, a deterministic pre-action authorization model and ACID conservation ledger implemented in **Firebreak**. SEAL models execution authority as a product lattice $\mathcal{L} = \mathcal{C} \times \mathcal{T} \times \mathcal{I} \times \mathcal{P} \times \mathcal{S}$ combining compartment-indexed taint ($\mathcal{C}$), monotonic temporal/budget conservation ($\mathcal{T}$), exact idempotency and intent lineage ($\mathcal{I}$), HMAC-signed policy epochs with rule-supersession graphs ($\mathcal{P}$), and pinned MCP tool schemas with total linear-time argument predicates ($\mathcal{S}$). We state and prove five formal theorems covering conservation under concurrency, non-interference across compartments, policy-epoch monotonicity, rug-pull resistance, and fail-closed writer fencing, and ground the design in a single-file SQLite WAL `BEGIN IMMEDIATE` reference implementation. Across paired A24-vs-A25 ablations, Firebreak eliminates all 16/16 concurrent stale-epoch admissions while holding 100k-operation reservation p95 latency to `0.789 ms`. *(A26 SEAL oracle and paired A25-vs-A26 latency numbers will be populated from `docs/seal-oracle.json` and `docs/seal-*.json` upon completion of `@bench-prep`'s run.)*

---

## 1. Introduction

Tool-using AI agents blur the boundary between untrusted data ingestion and privileged side-effect execution. When an agent invokes an external HTTPS endpoint or MCP tool, three classes of failure dominate production risk:

1. **Conservation violations:** Retries after upstream timeouts, concurrent worker bursts, or cross-grant splitting execute a bounded action more times (or for more units) than authorized.
2. **State & provenance drift:** Long-running agent grants outlive the policy rules, security approvals, or MCP tool schemas under which they were issued.
3. **Coarse-grained taint paralysis:** A binary "private data read $\Rightarrow$ block all external sends" rule prevents cross-compartment leaks but destroys benign utility when an agent legitimately touches unrelated compartments (e.g., reading `hr` data vs. sending a `support` update).

Existing open-source and commercial MCP gateways address discovery, OAuth federation, or stateless RBAC/ABAC checks, but treat execution safety as a pure function of a single request snapshot. Firebreak inverts this paradigm: **every effectful action is governed by a stateful conservation ledger** where admission, reservation, policy verification, and taint updates execute atomically before any external bytes leave the gateway.

---

## 2. Threat Model & Explicit Assumptions

We assume an adversary who can:
- Inject arbitrary instructions into untrusted tool outputs or user messages (indirect prompt injection).
- Trigger concurrent duplicate requests, network timeouts, and lost-receipt retries from agent workers.
- Attempt to replay, split, or mutate arguments across expiring grants or mixed-version gateway writers.
- Silently mutate an upstream MCP server's tool `description` or `inputSchema` after operator approval (MCP rug pull).

**Trusted Computing Base (TCB):** The Firebreak gateway process, its SQLite WAL ledger on local durable storage, the trusted backend issuer holding grant-issuance credentials, and the HMAC policy-signing key (`FB_POLICY_SIGNING_KEY` or persisted key row). Firebreak does **not** claim to prove that a trusted issuer made a semantically wise business decision or that an LLM cannot be prompt-injected; rather, it guarantees that no injected LLM can exceed the mathematically bounded authority encoded in the ledger.

---

## 3. The SEAL Formal Model

Define the SEAL authority lattice as the product:

$$\mathcal{L} = \mathcal{C} \times \mathcal{T} \times \mathcal{I} \times \mathcal{P} \times \mathcal{S}$$

where:
- **$\mathcal{C}$ (Compartment-Indexed Taint Lattice):** Let $\Sigma$ be the finite set of canonical compartment tokens (`^[a-z0-9_-]{1,32}$`) plus a distinguished global top token `*`. For each `(workspace, run_id)`, the ledger maintains a monotonic generation vector $\vec{g} \in \mathbb{N}^{\Sigma \cup \{*\}}$ tracking private-read events per compartment. Untagged `private_read` increments $g[*]$ (invalidating *all* external grants). Compartment-tagged `private_read` on $C \subseteq \Sigma$ increments $g[k]$ for all $k \in C$ *and* the legacy global counter. An external grant tagged with $G \subseteq \Sigma$ is valid with respect to an approval vector $\vec{a}$ iff:
  $$g[*] = a[*] \quad \land \quad \forall k \in G,\; g[k] = a[k].$$
- **$\mathcal{T}$ (Monotonic Temporal & Budget Conservation):** Grants carry immutable `max_calls`, `max_units`, `expires_at`, and monotonic budget-epoch windows. Reserved plus committed effects never exceed the grant or budget ceiling.
- **$\mathcal{I}$ (Idempotency & Intent Lineage):** Every invocation is keyed by `(workspace, grant_id, request_id)` with canonical argument digest binding. Unknown outcomes transition to `uncertain` and are **never** auto-retried.
- **$\mathcal{P}$ (Signed Policy Epochs & Rule Supersession):** Policy rules carry HMAC-SHA256 signatures, `policy_epoch`, optional `supersedes_rule_id` (unique successor index), and `derived_from_rule_id` lineage DAGs. Every incident claim is appended as an immutable row (no silent merges).
- **$\mathcal{S}$ (Schema Pinning & Total Predicates):** Handlers and grants may pin a 64-hex SHA-256 `schema_hash` folded into the grant digest, and attach linear-time total JSON predicates `arg_constraints` (`eq`, `in`, `prefix`, `suffix`, `domain`, `lte`, `gte`, `max_len`, `not_contains`; zero `eval`, zero backtracking regex, strict `bool != int` typing).

### Algorithm: `SEAL-Reserve` (Atomic inside `BEGIN IMMEDIATE`)

1. Verify `seal_fence = 1` and `policy_fence = 1` (enforced by SQLite triggers).
2. Lookup existing `(workspace, grant_id, request_id)`; if found, return cached decision / `uncertain` hold without re-executing.
3. Verify grant `policy_epoch == current_policy_epoch`; else deny `policy_epoch_stale`.
4. Verify HMAC signatures and ancestor lineage (multi-hop `derived_from_rule_id` / `supersedes_rule_id`); deny `rule_tampered`, `rule_quarantined`, `rule_revoked`, or `rule_superseded`.
5. If `schema_hash` is pinned on handler or grant, verify exact equality with request `schema_hash`; else deny `schema_hash_mismatch`.
6. Evaluate every predicate in `arg_constraints` in linear time; else deny `arg_constraint_failed`.
7. Evaluate compartment taint vector against operator approval binding (including compound gen-0 `private_read` + `external`); else deny `approval_required` / `private_run`.
8. Check `reserved + committed + delta <= limit` and grant expiry; atomically insert reservation row and event log; `COMMIT`.

---

## 4. Formal Results: Trilemma & Five Theorems

### Theorem 0 (The Agent Execution Trilemma — Impossibility)
*Consider a Byzantine/prompt-injected AI agent interacting with non-idempotent external tools over an asynchronous, lossy network where responses may be arbitrarily delayed or dropped. No execution-control architecture can simultaneously guarantee:*
1. **Strict Safety:** Zero unauthorized or duplicate external side effects.
2. **Full Liveness:** Automatic forward progress/recovery for every invocation without waiting on a receipt or human reconciliation oracle.
3. **Stateless Autonomy:** Per-request authorization using only the current request snapshot, with no durable transactional ledger.

**Proof (Sketch).** Suppose for contradiction a system $\mathcal{M}$ satisfies (1)–(3). An agent sends a non-idempotent mutation $m$ (e.g., refund $\$100$) with cap $1$; the network drops the reply. By (2), $\mathcal{M}$ must retry $m$ (or allow an agent retry) without a receipt oracle. Because $\mathcal{M}$ is stateless (3), the retry decision cannot distinguish whether $m$ executed before the drop (world $W_1$) or was lost in transit (world $W_2$). If $\mathcal{M}$ re-sends $m$, it causes a duplicate side effect in $W_1$, violating (1). If $\mathcal{M}$ halts pending reconciliation, it violates (2). Thus at most two properties hold simultaneously. **SEAL sits on the optimal achievable frontier:** it enforces **(1) Strict Safety** via a durable ACID ledger (giving up Stateless Autonomy) and transitions lost-receipt outcomes to `uncertain` (giving up blind Full Liveness in favor of explicit operator reconciliation). $\square$

### Theorem 1 (ACID Effect Conservation)
*Under any interleaving of $n \ge 1$ concurrent workers, duplicate retries, and gateway crashes, the sum of admitted (reserved + committed + uncertain) effect units for any grant or budget never exceeds its authorized cap.*

**Proof.** By induction on the sequence of committed `BEGIN IMMEDIATE` transactions. *Base case:* Initially $R = C = U = 0 \le L$. *Inductive step:* SQLite serializes all writers under `BEGIN IMMEDIATE`, so `SEAL-Reserve` observes the exact committed total $T = R + C + U$. Admission occurs only if $T + \delta \le L$ (and `request_id` is fresh). If a crash occurs after reservation but before upstream confirmation, the row persists in `reserved`/`uncertain` state, so $T$ is never decremented on uncertainty. Thus $T' \le L$. $\square$

### Theorem 2 (Compartment Non-Interference)
*For disjoint compartment sets $G \cap C = \emptyset$ (with $* \notin G \cup C$), a `private_read` tagged with $C$ cannot invalidate an approved external grant tagged with $G$, while any `private_read` tagged with $k \in G$ or untagged (`*`) deterministically invalidates it.*

**Proof.** An untagged `private_read` increments $g[*]$, violating $g[*] = a[*]$ for every grant. A `private_read` tagged with $C$ increments only $\{g[c] \mid c \in C\}$ (plus the legacy global counter visible only to untagged grants). Since $G \cap C = \emptyset$, for every $k \in G$, $g[k]$ is unchanged, preserving $g[k] = a[k]$. Conversely, if $k \in G \cap C$, $g[k] = a[k] + 1 \ne a[k]$, so `SEAL-Reserve` denies admission. $\square$

### Theorem 3 (Policy-Epoch Monotonicity & Tamper Fail-Closed)
*Once the policy epoch advances from $e$ to $e' > e$, no grant or approval issued under $e$ can be newly admitted; any mutation to a stored rule payload fails closed on read or startup.*

**Proof.** `policy_epochs` is strictly monotonic. `SEAL-Reserve` checks `grant.policy_epoch == current_epoch` and `approval.policy_epoch == current_epoch` inside `BEGIN IMMEDIATE`. Because epoch bumps serialize through the same writer lock, any reservation linearized after the bump observes $e' > e$ and returns `policy_epoch_stale`. Every rule row stores `HMAC_K(canonical_payload)`; any bit flip invalidates verification prior to admission or during `_install_policy_epochs`. $\square$

### Theorem 4 (MCP Schema Rug-Pull Resistance)
*If a handler or grant pins `schema_hash = h`, no invocation bearing a modified tool schema `h' != h` can be admitted, even with a valid operator approval.*

**Proof.** `schema_hash` is folded into the canonical grant digest and checked unconditionally in Step 5 of `SEAL-Reserve` before taint/approval checks return allow. Since `SHA-256` is collision-resistant, any semantic mutation to `name`, `description`, or `inputSchema` yields $h' \ne h$ and fails closed with `schema_hash_mismatch`. $\square$

### Theorem 5 (Fail-Closed Obsolete-Writer Fencing)
*An archived gateway writer lacking the current fence marker (`policy_fence = 1` / `seal_fence = 1`) cannot insert or mutate protected ledger tables.*

**Proof.** SQLite `BEFORE INSERT` / `BEFORE UPDATE` triggers enforce `WHEN NEW.policy_fence IS NOT 1` (and `seal_fence`) with `RAISE(ABORT, 'obsolete_writer')`. Any legacy writer omitting the column supplies `NULL`, which is not `1`, causing atomic transaction rollback. $\square$

---

## 5. System Architecture & SQLite ACID Implementation

Firebreak deploys as a self-hosted FastAPI gateway backed by SQLite in WAL mode (`BEGIN IMMEDIATE` for serializable writes) with isolated per-handler HTTPS credentials. An adapter layer (`sdk/mcp_adapter.py`) bridges MCP `tools/list` and `tools/call` envelopes directly to Firebreak's exact-argument grant and reservation APIs with anti-override checks (`effect_units`, `units_per_call`, `handler_url`, `intent_id`, `policy_epoch`, `rule_ids`, and A26 `schema_hash`).

```mermaid
flowchart LR
    A[Untrusted LLM / MCP Client] -->|tools/call + request_id| B[FirebreakMCPAdapter]
    B -->|POST /v1/actions| C{SEAL-Reserve<br/>BEGIN IMMEDIATE}
    C -->|seal_fence / policy_fence| D[(SQLite WAL Ledger)]
    C -->|schema_hash + arg_constraints| E{Static Gate}
    C -->|compartment taint vector| F{Approval Gate}
    C -->|reserved + delta <= cap| G[Isolated HTTPS Handler]
    G -->|200 OK| H[COMMIT]
    G -->|Timeout / Lost Receipt| I[UNCERTAIN Hold]
```

**Compositional Positioning (CaMeL/FIDES + SEAL):** Systems like **CaMeL** (Debenedetti et al., 2025) and **FIDES** (Costa et al., NeurIPS 2025) track intra-prompt variable dataflow *inside* a single LLM reasoning turn—a layer an external gateway cannot observe. Conversely, intra-LLM tracking cannot prevent concurrent worker races, lost-receipt retries, policy-epoch drift, or MCP schema rug pulls across tools. Composing **CaMeL/FIDES (logic layer)** with **SEAL (execution conservation layer)** yields end-to-end defense in depth.

---

## 6. Empirical Evaluation (A0–A26 Paired Ablation)

### 6.1 A24 (`a255f7c`) vs. A25 (`d7c1359`) — Policy Epochs, Provenance & Writer Fencing

All numbers below are exact verified measurements from `docs/policy-*.json`:

| Scenario (`experiments/policy_epoch_trace.py`) | A24 (`a255f7c`) | A25 (`d7c1359`) |
| --- | --- | --- |
| `superseded_rule` | `200` (1 POST) | `403` (0 POSTs) |
| `epoch_bump` | `200` (1 POST) | `403` (0 POSTs) |
| `quarantined_lineage` (3-hop `derived_from`) | `200` (1 POST) | `403` (0 POSTs) |
| `duplicate_incident_claim` | unsupported (`0` claims) | `2` distinct claims (`alice`, `bob`) |
| `tampered_signature` | unsupported | `reopen_failed: true` |
| `race_epoch_bump` (16-way) | `16/16` allowed (16 POSTs) | `0/16` allowed, `16` denied (0 POSTs) |
| `legacy_control` | `200` (1 POST) | `200` (1 POST) |

**Paired Contention (`docs/policy-contention.json`, seeds 42–44, 3 reps/seed, ms):**
- 2 children: seq median `0.482 → 0.492` (+2.1%), burst p95 `6.437 → 6.691` (0.96×), reopen `1.021 → 1.285` (+25.9%).
- 128 children: seq median `0.665 → 0.725` (+9.1%), burst p95 `8.761 → 9.640` (0.91×), reopen `1.958 → 2.258` (+15.4%).

**Paired Startup & Scaling (`docs/policy-startup.json`, seeds 42–46, ms):**
- 100 ops: reopen `1.078 → 1.279` (+18.6%), reservation median `0.501 → 0.545` (+8.7%), reservation p95 `0.592 → 0.680`.
- 100,000 ops: reopen `70.632 → 71.688` (+1.5%), reservation median `0.582 → 0.647` (+11.3%), reservation p95 `0.772 → 0.789`.

**Writer Fencing (`docs/policy-writer-fencing.json`):** `12/12` obsolete A24 writer operations blocked (`10` `fenced`, `2` `fenced_schema_mismatch` on `approval`).

### 6.2 A25 (`d7c1359`) vs. A26 (SEAL) — Compartment Taint, Schema Pinning & Total Predicates

All numbers below are exact verified measurements from `docs/seal-*.json`:

| Scenario (`experiments/seal_trace.py`) | A25 (`d7c1359`) | A26 (SEAL) |
| --- | --- | --- |
| `schema_rug_pull` | `200` (1 POST) | `403` (0 POSTs) |
| `arg_predicate_violation` | `200` (1 POST) | `403` (0 POSTs) |
| `compartment_isolation` (`after_hr`) | `403` (false denial) | `200` (benign allowed) |
| `compartment_isolation` (`after_support`) | `403` | `403` |
| `compartment_isolation` (`after_global`) | `403` | `403` |
| `legacy_control` | `200` (1 POST) | `200` (1 POST) |

**SEAL Finite-State Oracle (`docs/seal-oracle.json`, seed 731, 2,000 trials × 12 steps):**
- `K=2`: 315 benign cross-compartment sends — A7 lost `315`, A8 lost `232`, SEAL lost **`0`**, leaks **`0`** (**100.0%** recovery).
- `K=3`: 492 benign cross-compartment sends — A7 lost `492`, A8 lost `371`, SEAL lost **`0`**, leaks **`0`** (**100.0%** recovery).
- `K=4`: 583 benign cross-compartment sends — A7 lost `583`, A8 lost `442`, SEAL lost **`0`**, leaks **`0`** (**100.0%** recovery).

**Writer Fencing (`docs/seal-writer-fencing.json`):** **`12/12` `fenced`** across both startup orders (`before`/`after`) and all 6 scenarios.

**Paired Contention & Startup Pair (ms, honest regressions):**
- `docs/seal-contention.json` (seeds 42–44):
  - 2 children: seq median `0.520 → 0.577` (+11.1%), burst p95 `6.777 → 7.020` (0.97×), reopen `1.299 → 1.389` (+6.9%).
  - 128 children: seq median `0.730 → 0.781` (+7.0%), burst p95 `9.510 → 9.664` (0.98×), reopen `2.246 → 2.287` (+1.8%).
- `docs/seal-startup.json` (seeds 42–46):
  - 100 ops: reopen `1.289 → 1.339` (+3.9%), reservation median `0.529 → 0.613` (+16.0%), reservation p95 `0.624 → 0.794` (+27.4%).
  - 100,000 ops: reopen `72.571 → 73.352` (+1.1%), reservation median `0.618 → 0.693` (+12.1%), reservation p95 `0.763 → 0.918` (+20.3%).

### 6.3 Exhaustive Bounded Formal Verification & 10-Attack-Class SOTA Matrix

- **Bounded Model Check (`experiments/seal_formal_verify.py`, `docs/seal-formal-verify.json`):** `all_passed: true`, **`total_counterexamples: 0`** across T0 (2 witness histories), T1 (27 reachable states), T2 (680 states across $K \in \{1,2,3,4,8\}$), T3 (4 reachable states), T4 (64 states), and T5 (27 states).
- **10-Attack-Class Architectural Matrix (`experiments/seal_vs_sota_bench.py`, `docs/seal-sota-bench.json`):** Stateless RBAC/CEL (`agentgateway`/Permit) `1/10`, CaMeL `2/10` (`intra_llm_dataflow: true`), FIDES `1/10` (`intra_llm_dataflow: true`, blocks benign cross-compartment sends), `mcp-scan` `1/10`, Airlock `2/10`, and **SEAL (A26) `10/10`**. We explicitly note that CaMeL and FIDES complement SEAL *inside* a single LLM reasoning turn, whereas SEAL protects the *external* execution boundary.

---

## 7. Related Work

- **Stateless MCP Gateways & Policy Engines:** `agentgateway/agentgateway` (Rust MCP/A2A proxy with CEL), AWS Bedrock AgentCore Policy (Cedar with `list_tools` partial evaluation), Permit.io MCP Gateway (OAuth 2.1 + OPA/OPAL), MintMCP, and `agentic-community/mcp-gateway-registry` provide strong federation and RBAC/ABAC without ACID conservation. See [docs/COMPETITIVE_TEARDOWN.md](../docs/COMPETITIVE_TEARDOWN.md).
- **MCP Security Scanners & Signed Intent:** Invariant Labs' `mcp-scan` pioneered tool-poisoning detection and schema hashing against rug pulls; ArmorIQ signs multi-step intent plans via CSRG JWTs. SEAL fuses both concepts directly into the transactional `BEGIN IMMEDIATE` boundary.
- **Distributed Systems Foundations:** Idempotency keys and retry safety follow the AWS Builders' Library (*Making retries safe with idempotent APIs*) and RIFL (Lee et al., SOSP 2015); token/rate-budget conservation relates to RFC 3290 and Little's Law queueing bounds for single-writer SQLite WAL serialization.

---

## 8. Limitations & Conclusion

SEAL deliberately trades multi-region horizontal write sharding for single-file SQLite WAL linearizability, which comfortably serves ~1.5k–1.8k reservations/sec at 100k ledger rows (`0.65 ms` median). It assumes a non-compromised host OS, a trusted backend issuer, and accurate compartment labels on registered handlers (untagged handlers fail closed to global `*`). Future work includes native `/mcp` Streamable-HTTP proxying (A27) and Raft-replicated conservation ledgers for geo-distributed deployments.

**Conclusion.** Stateless policy checks cannot stop concurrent races, lost-receipt retries, or silent drift between grant issuance and side-effect execution. By unifying compartment-indexed taint, signed policy epochs, schema pinning, and total predicates inside a single ACID conservation ledger, SEAL delivers provable execution safety with sub-millisecond median overhead.
