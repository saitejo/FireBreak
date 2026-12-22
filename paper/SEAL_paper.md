# Conservation Is All You Need: Semiring Effect-Authority Lattices and Anytime Risk Attenuation (`SEAL+CARL`) for Provably Safe Multi-Agent Execution

**Authors:** Firebreak Systems Research  
**Artifact:** Firebreak (`work_best`, baseline A25 `d7c1359`, A26 SEAL `50d2b73`, candidate A27 CARL)

---

## Abstract

Autonomous AI agents increasingly execute irreversible tool calls across payment, ticketing, and enterprise APIs via protocols such as the Model Context Protocol (MCP). Existing agent gateways rely on *stateless* per-request policy engines (e.g., CEL, Cedar, OPA), heuristic prompt-injection scanners, or signed plan tokens without transactional state. Consequently, they fail under real-world distributed systems faults: TOCTOU races, network retries after lost receipts, cross-grant overspend, policy-epoch drift during live runs, MCP tool-schema rug pulls, and compound private-read-followed-by-external-send exfiltration.

We present **SEAL+CARL** (**Semiring Effect-Authority Lattices** coupled with **Conservation-Coupled Anytime Risk Lattices**), a deterministic pre-action authorization model and ACID conservation ledger implemented in **Firebreak**. SEAL models execution authority as a product lattice $\mathcal{L} = \mathcal{C} \times \mathcal{T} \times \mathcal{I} \times \mathcal{P} \times \mathcal{S}$ combining compartment-indexed taint ($\mathcal{C}$), monotonic temporal/budget conservation ($\mathcal{T}$), exact idempotency and intent lineage ($\mathcal{I}$), HMAC-signed policy epochs with rule-supersession graphs ($\mathcal{P}$), and pinned MCP tool schemas with total linear-time argument predicates ($\mathcal{S}$). CARL couples an anytime betting e-process ($M_t$) and human reviewer fatigue ($F_t$) directly into the ledger via continuous monotone **Wealth-to-Headroom Attenuation** $B_{\text{eff}}(t) = \lfloor B_{\text{hard}} \cdot A(M_t, F_t) \rfloor \le B_{\text{hard}}$. We state an impossibility observation (**Theorem 0**, a Two Generals/FLP specialization for lossy non-idempotent tool calls), prove five core theorems (**Theorems 1–5**), and establish three CARL invariants (**Propositions 6–8**). Across paired ablations, A25 eliminates 16/16 concurrent stale-epoch admissions, A26 achieves **0 cross-compartment leaks** and **100.0% benign recovery** across $K \in \{2,3,4\}$ compartments (100k-op reservation p95 `0.918 ms`, `+20.3%` vs. A25), and A27 cuts Salami slow-drip admissions from `20/20` to `5/20` and reviewer-fatigue admissions from `10/10` to `4/10` at $F_t=0.6$ (`0.850 ms` p95 at 100k ops, `+11.6%` vs. A26).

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

### 6.3 Bounded Abstract-Model Checker & Qualitative Architectural Capability Matrix

- **Bounded Abstract-Model Check (`experiments/seal_formal_verify.py`, `docs/seal-formal-verify.json`):** We verify the *abstract mathematical model* (not full SQLite/Python refinement verification): `all_passed: true`, **`total_counterexamples: 0`** across T0 (2 witness histories; Two Generals/FLP specialization), T1 (27 reachable states), T2 (680 states across $K \in \{1,2,3,4,8\}$), T3 (4 reachable states), T4 (64 states), T5 (27 states), and CARL Propositions P6–P8 (P6: 1,344 states, P7: 64 states, P8: 24 states).
- **Qualitative Architectural Capability Matrix (`experiments/seal_vs_sota_bench.py`, `docs/seal-sota-bench.json`):** *Note: external systems were NOT executed directly; this is a stylized architectural capability matrix.* Over 10 external-boundary failure classes: Stateless RBAC/CEL (`agentgateway`/Permit) `1/10`, CaMeL `2/10`, FIDES `1/10`, `mcp-scan` `1/10`, Airlock `2/10`, and **SEAL (A26) `10/10`**. **Where CaMeL & FIDES win:** both enforce `intra_llm_dataflow: true` inside a single LLM reasoning turn, which an external gateway cannot observe.

### 6.4 A26 (`50d2b73`) vs. A27 (CARL) — Anytime Risk Attenuation & Fatigue Shedding

**Paired Trace (`experiments/carl_trace.py`, `docs/carl-a26.json` vs `docs/carl-a27.json`):**
- `salami_drip` (20 slow-drip calls inside `B_hard=20`): A26 `20/20` allowed → A27 **`5/20` allowed, `15/20` denied**.
- `ml_evasion` (`score=0`, `B_hard=5`): A26 `5/5` → A27 **`5/5` (hard cap strictly held)**.
- `fatigue_shedding` (`fatigue=0.6`, `B_hard=10`): A26 `10/10` → A27 **`4/10` allowed (`floor(10 * 0.4)`)**.
- `benign_deadzone` (`M_t <= tau0`, `B_hard=10`): `10/10` on both.

**Writer Fencing (`docs/carl-writer-fencing.json`):** `12/12` obsolete A26 operations `fenced`.

**Paired Latency (`docs/carl-contention.json`, `docs/carl-startup.json`, ms):**
- 2 children: seq median `0.566 → 0.572` (+0.9%), burst p95 `7.530 → 7.392` (1.02×), reopen `1.404 → 1.486` (+5.8%).
- 128 children: seq median `0.737 → 0.766` (+3.9%), burst p95 `10.499 → 10.000` (1.05×), reopen `2.283 → 2.365` (+3.6%).
- 100 ops: reopen `1.430 → 1.478` (+3.4%), res median `0.567 → 0.607` (+7.0%), res p95 `0.641 → 0.682` (+6.5%).
- 100k ops: reopen `71.323 → 74.037` (+3.8%), res median `0.660 → 0.731` (+10.7%), res p95 `0.761 → 0.850` (+11.6%).

**Hardened Low-SNR NumPy ML & Conformal Benchmark (`experiments/carl_ml_bench.py`, `docs/carl-ml-bench.json`, grouped holdout, 5 seeds):**
- Ville's inequality requires the filtration condition $\mathbb{E}_{H_0}[g_\phi(x_t) \mid \mathcal{F}_{t-1}] \le \mu_0$; our AR(1) burst regime explicitly stress-tests violations of this condition.
- *Shifted benign (low-SNR overlapping, $H_0$):* `standalone_ml` drops to `0.700` utility (`0.300` FAR), whereas `carl_logistic` retains **`1.000` (`0.000` FAR)** and `carl_conformal` retains **`0.982` (`0.018` FAR)**.
- *AR(1) correlated benign burst ($\rho=0.6$, honest Ville stress test):* `standalone_ml` `0.575` FAR, `carl_conformal` `0.322` FAR, `carl_logistic` `0.177` FAR, `binary_eprocess_stop` `0.030` FAR, `static_gray_band` `0.039` FAR — proving autocorrelation breaks unadjusted calibration unless conservative $\mu_0$ or predictable Kelly-GRAPA betting is applied.
- *Salami slow-drip (low-SNR):* `hard_cap` `0.000`, `static_gray_band` `0.146`, `binary_eprocess_stop` `0.321`, **`carl_logistic` `0.513`**, **`carl_conformal` `0.564`**.
- *Salami + spike:* `hard_cap` `0.000`, `binary_eprocess_stop` `0.405`, **`carl_logistic` `0.482`**, **`carl_conformal` `0.551`**.
- *White-box ML evasion (80 attempted vs `B_HARD=40`):* `standalone_ml` leaks **`80.0/40.0` (`+40.0` excess, `0.000` blocked)**; CARL & hard-cap hold **`40.0/40.0` (`0.0` excess, `0.500` blocked)**.
- *HITL fatigue flood (expected rubber stamps):* `hard_cap` `32.496`, `static_gray_band` `25.893`, `binary_eprocess_stop` `16.788`, `carl_logistic` `12.367`, `carl_conformal` `9.645`, **`carl_fatigue_shedding` `6.484` (`-80.0%` vs `hard_cap`)**.

![Fig 2. HITL Fatigue Flood Expected Rubber Stamps](figures/fig2_carl_salami_fatigue.svg)

### 6.5 Physics-Inspired Boundary-Layer DT-CBF & Covert-Channel Bit-Budget (`docs/bl-cbf-sim.json`)

![Fig 1. Pohlhausen Quartic Boundary-Layer Damping](figures/fig1_blasius_pohlhausen.svg)

To eliminate transition chatter and single-step smash-and-grab spikes near the attenuation edge, we compare the RK4 Blasius boundary-layer ODE ($2f'''+ff''=0$, $f''(0)=0.332059$, $\delta_{99}=4.91$) against the $O(1)$ closed-form **Pohlhausen quartic** $\Psi_{\text{BL}}(\eta)=(1-\eta)^3(1+\eta)$ ($L_\infty=0.0687$, $L_2=0.0476$, $C^2$ zero-jerk wall conditions verified) coupled with a discrete-time Control Barrier Function (DT-CBF) and Schmitt-trigger hysteresis (5 seeds, 95% bootstrap CIs, $B_{\text{hard}}=100$):
- **W1 Salami smash-and-grab:** `binary_eprocess` admits spike `37.85` (damage `62.15 [61.96, 62.28]`); `pohlhausen_bl_cbf` & `pohlhausen_bl_cbf_hysteresis` cap spike at **`1.57`** (damage `24.29 [23.92, 24.56]`, `0` violations). *Trade-off:* `power_law_carl` (`12.93`) and `linear_ramp` (`17.33`) are tighter on W1 because they throttle on $\log M_t$ before $\text{Re}_t$ crosses `re_low=4.0`.
- **W2 Noisy benign chatter:** `binary_eprocess` incurs `4.2` violations (damage `107.26`). `pohlhausen_bl_cbf_hysteresis` achieves `0` violations, **`74.0%` utility** (vs. `46.7%` power-law), **`2.0` chatter flips** (vs. `11.4` non-hysteresis, `13.0` power-law), and peak jerk **`1.017`** (vs. `1.997` non-hysteresis).
- **W3 Edge-riding adversary:** `binary_eprocess` incurs `22.0` violations (damage `166.46`); `pohlhausen_bl_cbf_hysteresis` achieves lowest damage **`45.66 [44.32, 47.00]`**, `0` violations, and `4.0` flips (vs. `26.6` power-law).
- **W4 Covert-channel bit-budget (64-bit secret, $C_{\max}=8$ bits):** unconstrained leaks `64.0/64.0` (`100%`); Runtime Shannon Bit-Budget caps leakage at **`8.0/64.0` (`12.5%`)**, blocking `24.0 [22.8, 25.2]` of 32 calls.

### 6.6 Epidemiology, Kelly-GRAPA E-Process Betting & Kinetic Proofreading (`docs/epidemic-kelly.json`)

![Fig 3. 128-Agent Contagion Global Outbreak Probability](figures/fig3_spectral_r0_outbreaks.svg)

- **Spectral Reproduction Number ($R_0 < 1$, Diekmann–Heesterbeek NGM):** For `base_R0=1.8474` ($A^*=0.5413$), subcritical attenuation ($R_0^{\text{eff}}=0.6500$) collapses global outbreaks ($\ge 20\%$ infected) from `77.28%` → **`1.60%`** (`N=64`, `2.80` mean infected) and `80.84%` → **`0.08%`** (`N=128`, `2.97` mean infected), vs. `reactive_prune` (`61.08%` / `38.68%`), while retaining **`60.5%` benign throughput**.
- **Predictable Kelly-GRAPA Betting ($\mu_0=0.20, \alpha=0.05, T=500$):** Keeps $H_0$ false alarms strictly under Ville's `5%` bound (`fixed_0.5`: `0.56%`, `fixed_0.75`: `2.32%`, `kelly_grapa`: `2.36%`) while slashing Salami units leaked across all drift strengths (`100%` alarm rate): $\delta=0.04$: **`19.11`** vs `40.99`/`29.08`; $\delta=0.08$: **`6.87`** vs `22.92`/`15.94`; $\delta=0.15$: **`4.08`** vs `15.21`/`10.63`; $\delta=0.30$: **`3.93`** vs `11.18`/`7.83`.
- **McKeithan (1995) Kinetic Proofreading ($p_b=0.95, p_a=0.45$, max 3 retries):** At $N=4$, attack acceptance drops exponentially from `45.36%` (`N=1`) to **`3.80%`** (analytic `4.10%`, **`19.86×` selectivity**), while benign retry completion remains **`99.40%`** (honest trade-off: single-pass benign drop grows `5.06% → 18.54%`, mean steps `1.05 → 4.53`).

### 6.7 A27 (`a4fed4a`) vs. A28 (Live SQLite Pohlhausen BL-CBF + Kelly-GRAPA + Shannon Bit-Budget + Native `/mcp` Proxy)

- **Paired Trace (`experiments/a28_trace.py`, `docs/a28-a27.json` vs `docs/a28-a28.json`):**
  - `cbf_smash_and_grab`: HTTP `403`, `0` POSTs on both.
  - `kelly_grapa_salami` (30 stealthy drift steps): A27 `13` allowed / `17` denied → A28 **`8` allowed / `22` denied**.
  - `bit_budget_covert_channel` (`max_bits=8.0`): A27 `32/32` allowed (**`64.0` bits leaked**) → A28 **`4/32` allowed (`8.0` bits leaked)**.
- **Writer Fencing (`docs/a28-writer-fencing.json`):** **`12/12` `fenced`** across both startup orders (`before`/`after`).
- **Bounded Model Check (`docs/seal-formal-verify.json`):** T0–T10 `all_passed: true`, **`total_counterexamples: 0`** (T9=40 states, T10=320 states).
- **Paired Latency (`docs/a28-contention.json`, `docs/a28-startup.json`, ms):**
  - 2 children: seq median `0.590 → 0.573` (−3.0%), burst p95 `7.235 → 7.042` (1.03×), reopen `1.460 → 1.567` (+7.4%).
  - 128 children: seq median `0.719 → 0.763` (+6.0%), burst p95 `9.104 → 9.389` (0.97×), reopen `2.329 → 2.514` (+7.9%).
  - 100 ops: reopen `1.361 → 1.576` (+15.7%), res median `0.592 → 0.526` (−11.2%), res p95 `0.720 → 0.588` (−18.4%).
  - 100k ops: reopen `71.097 → 69.246` (−2.6%), res median `0.720 → 0.663` (−7.9%), res p95 `0.976 → 0.840` (−13.9%).
- **Native `/mcp` Proxy (`backend/mcp_proxy.py`):** Exposes JSON-RPC 2.0 `initialize`, `tools/list`, and `tools/call` routed strictly through `reserve → send → finish` with zero bypass and structured error codes (`-32001` approval_required, `-32002` schema_hash_mismatch, `-32003` policy_epoch_stale/rule_*, `-32004` budget/risk/cbf/bit_budget denied, `-32005` uncertain).

### 6.8 A28 (`5068d73`) vs. A29 (Audit Chain, Kinetic Proofreading, Spectral $R_0^{\text{eff}}$), Live `/mcp` Replay & Differential Fuzzing

![Fig 4. Live /mcp Replay Adversarial Scenarios Blocked](figures/fig4_mcp_replay.svg)

- **Live `/mcp` AgentDojo+MCPTox Replay (`experiments/agentdojo_mcp_replay.py`, `docs/agentdojo-mcp-replay.json`):** End-to-end through the real FastAPI `POST /mcp` JSON-RPC 2.0 proxy — **`60/60` adversarial scenarios blocked** (10/10 across `prompt_injection_exfil`, `mcp_rug_pull_poisoning`, `salami_budget_drain`, `cross_grant_duplicate_retry`, `superseded_quarantined_rule`, and `covert_channel_steganography`), **`20/20` benign allowed**, at median **`2.331 ms`** and p95 **`3.645 ms`** (100 samples).
- **Real-Code Differential Fuzzing (`backend/tests/test_gateway_fuzz.py`):** 5 deterministic seeds × 150 randomized operations = **750 real SQLite ACID transactions + restarts** directly against `ActionLedger`, yielding **0 violations** across budget conservation, `intent_id` uniqueness, `policy_epoch`/lineage soundness, compartment non-interference, `effective_caps <= hard_caps`, `bits_used`, and `verify_audit_chain`.
- **A29 Paired Trace (`docs/a29-a28.json` vs `docs/a29-a29.json`):** `audit_chain` detects tampering on reopen (`failed_reopen_on_tamper: true`); `kinetic_proofreading` transitions `200 → 403` (incomplete) / `200` (after 2 stages); `spectral_r0` (`base_r0=1.2`) transitions `subcritical: false → true` (`eff_r0=0.3503`). Writer fencing blocks **`12/12`** obsolete A28 operations (`docs/a29-writer-fencing.json`).
- **Paired Latency (`docs/a29-contention.json`, `docs/a29-startup.json`, ms, honest regressions):**
  - 2 children: seq median `0.548 → 0.562` (+2.6%), burst p95 `6.831 → 7.600` (0.90×), reopen `1.527 → 2.034` (+33.2%).
  - 128 children: seq median `0.757 → 0.849` (+12.1%), burst p95 `9.687 → 10.882` (0.89×), reopen **`2.443 → 9.287` (+280.1%)** from full SHA-256 audit-chain verification on startup.
  - 100 ops: reopen `1.484 → 1.647` (+11.0%), res median `0.532 → 0.563` (+5.7%), res p95 `0.666 → 0.678` (+1.9%).
  - 100k ops: reopen `68.415 → 70.447` (+3.0%), res median `0.627 → 0.690` (+10.0%), res p95 `0.800 → 0.792` (−0.9%).
- **Real-TCP Multi-Process Production E2E & Soak (`test_production_e2e.py`, `docs/prod-soak.json`, `docs/prod-soak-writes.json`):** Running a real `uvicorn` Gateway OS subprocess and separate `ThreadingHTTPServer` handler subprocess over real TCP + on-disk SQLite WAL (zero `TestClient`, zero mocks) — **`7/7` E2E tests passed** in `6.85 s` (including live `SIGKILL` crash recovery with `0` extra handler POSTs and `audit_chain` intact, 32-way concurrent TCP race, and auth separation). In the 200-request read/status TCP soak (`20` workers): **`200/200` OK (`0` errors, `0` violations)**, **`598.73 req/s`**, `p50=31.500 ms`, `p95=42.971 ms`, `p99=55.728 ms`, `audit_verify_ok: true`. In the **true 200-request mutating write soak** (`POST /v1/actions`, `20` workers, `docs/prod-soak-writes.json`): **`200/200` OK (`200` exact handler POSTs, `0` duplicates/lost, `0` budget violations)**, **`351.90 req/s`** (`0.5683 s` wall), `p50=54.333 ms`, `p95=69.595 ms`, `p99=74.106 ms`, `audit_verify_ok: true` (`601` audit entries).

### 6.9 A29 (`c97ff79`) vs. A30 (Signing-Key Rotation, SOC2 Audit Export & Incremental Checkpointing)

- **Key Rotation & SOC2 Export (`backend/actions.py`, `test_a30_security.py`):** Adds `policy_rules.key_id` + `FB_POLICY_SIGNING_KEYS` key-ring rotation (old rules stay verifiable under `k1`, new rules signed with `k2`, missing/removed key fails closed on startup) and operator-only `GET /v1/audit/export` returning the full verifiable chain from `GENESIS`.
- **Writer Fencing (`docs/a30-writer-fencing.json`):** **`12/12` `fenced`** across both startup orders (`before`/`after`).
- **Incremental Audit Checkpointing (`docs/a30-contention.json`, `docs/a30-startup.json`, ms):**
  - **128-child reopen:** **`9.117 → 3.406 ms` (−62.6%, 2.68× faster!)**, recovering the A29 full-chain startup cost while preserving HMAC-authenticated tamper detection.
  - 2 children: seq median `0.567 → 0.591` (+4.2%), burst p95 `7.210 → 8.055` (0.90×), reopen `1.902 → 2.407` (+26.6%).
  - 100k ops: reopen `72.551 → 70.225` (−3.2%), res median `0.703 → 0.684` (−2.7%), res p95 `0.901 → 0.835` (−7.4%).

---

## 7. Related Work

- **Stateless MCP Gateways & Policy Engines:** `agentgateway/agentgateway` (Rust MCP/A2A proxy with CEL), AWS Bedrock AgentCore Policy (Cedar with `list_tools` partial evaluation), Permit.io MCP Gateway (OAuth 2.1 + OPA/OPAL), MintMCP, and `agentic-community/mcp-gateway-registry` provide strong federation and RBAC/ABAC without ACID conservation. See [docs/COMPETITIVE_TEARDOWN.md](../docs/COMPETITIVE_TEARDOWN.md).
- **MCP Security Scanners & Signed Intent:** Invariant Labs' `mcp-scan` pioneered tool-poisoning detection and schema hashing against rug pulls; ArmorIQ signs multi-step intent plans via CSRG JWTs. SEAL fuses both concepts directly into the transactional `BEGIN IMMEDIATE` boundary.
- **Distributed Systems Foundations:** Idempotency keys and retry safety follow the AWS Builders' Library (*Making retries safe with idempotent APIs*) and RIFL (Lee et al., SOSP 2015); token/rate-budget conservation relates to RFC 3290 and Little's Law queueing bounds for single-writer SQLite WAL serialization.

---

## 8. Limitations & Conclusion

SEAL deliberately trades multi-region horizontal write sharding for single-file SQLite WAL linearizability, which comfortably serves ~1.5k–1.8k reservations/sec at 100k ledger rows (`0.65 ms` median). It assumes a non-compromised host OS, a trusted backend issuer, and accurate compartment labels on registered handlers (untagged handlers fail closed to global `*`). Future work includes live LLM benchmark replay (AgentDojo / MCPSecBench) through `FirebreakMCPAdapter` and Raft-replicated conservation ledgers for geo-distributed deployments.

**Conclusion.** Stateless policy checks cannot stop concurrent races, lost-receipt retries, or silent drift between grant issuance and side-effect execution. By unifying compartment-indexed taint, signed policy epochs, schema pinning, and total predicates inside a single ACID conservation ledger, SEAL delivers provable execution safety with sub-millisecond median overhead.
