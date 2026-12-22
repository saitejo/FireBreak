# Firebreak Threat Model (A0–A28 + Native `/mcp` Proxy)

**Scope:** Self-hosted Firebreak authorization gateway (`backend/actions.py`, `backend/tool_router.py`, `backend/gateway.py`, `backend/mcp_proxy.py`, `sdk/actions.py`, `sdk/mcp_adapter.py`) on branch `work_best` (A28).  
**Methodology:** Repository-grounded trust-boundary, asset, attacker-capability, abuse-path, and mitigation enumeration.

---

## 1. System Overview & Trust Boundaries

| Boundary | Untrusted Side | Trusted Side | Enforcement Mechanism |
| --- | --- | --- | --- |
| **TB-1: Agent → Gateway** | LLM agent, MCP client, indirect prompt-injected tool outputs | Firebreak FastAPI gateway (`/v1/actions`, `/mcp`) | Bearer token auth, anti-override checks (`effect_units`, `units_per_call`, `handler_url`, `policy_epoch`, `rule_ids`, `schema_hash`), exact-arg canonical digest |
| **TB-2: Operator/Issuer → Control Plane** | Agent bearer tokens (MUST NOT access) | Trusted backend issuer & security operator | Separate operator/issuer auth credentials on `/v1/action-grants`, `/v1/policy/*`, `/v1/runs/{run_id}/risk-*`, `/v1/runs/{run_id}/bit-budget`, `/v1/runs/{run_id}/fatigue` |
| **TB-3: Gateway → Upstream Handler / MCP Server** | Compromised or silently mutated upstream MCP servers | Isolated per-handler HTTPS credentials & pinned manifests | Canonical SHA-256 `schema_hash` verification, credential isolation, timeout → `uncertain` hold (zero auto-retry) |
| **TB-4: Gateway Writer → SQLite WAL Ledger** | Archived/stale gateway versions (A24–A27) | Current A28 gateway process | SQLite `BEGIN IMMEDIATE` serialization + `policy_fence`, `seal_fence`, `carl_fence`, `a28_fence` `BEFORE INSERT/UPDATE` abort triggers |

---

## 2. High-Value Assets

1. **External side-effect authority** (refunds, messages, ticket edits, file shares bounded by `max_calls` / `max_units`).
2. **Confidential compartment data** (private records tagged by `compartments`, e.g., `hr`, `support`, or untagged global `*`).
3. **Isolated upstream handler credentials** (HTTPS API keys/tokens never exposed to the agent).
4. **Policy & provenance integrity** (`policy_epochs`, HMAC-signed `policy_rules`, immutable `policy_incident_claims`, `action_policy_keys`).
5. **Action & risk ledger integrity** (`action_operations`, `action_events`, `action_compartment_taint`, `action_risk_state`).

---

## 3. Attacker Capabilities & Abuse Paths

| ID | Threat / Abuse Path | Control & Code Locus | Status / Residual Risk |
| --- | --- | --- | --- |
| **T-01** | **Indirect Prompt Injection → Unauthorized Tool Call** | Exact-arg expiring grant binding + `arg_constraints` (total linear-time operators, no `eval`/regex) | **Mitigated** (cannot exceed issued grant); trusted issuer decision quality is out of scope |
| **T-02** | **Concurrent Race / Double-Spend** | SQLite WAL `BEGIN IMMEDIATE` atomic `reserve → execute → commit` | **Mitigated** (Theorem 1; single-file write serialization) |
| **T-03** | **Lost-Receipt Retry / Duplicate Mutation** | Idempotency key `(workspace, grant_id, request_id)` + `uncertain` hold with zero auto-retry | **Mitigated** (requires operator reconciliation for unknown outcomes) |
| **T-04** | **Compound Private-Read → External Exfiltration** | Compartment-indexed taint lattice `action_compartment_taint` + global `*` fail-closed fallback + gen-0 compound review | **Mitigated** (Theorem 2; relies on accurate handler compartment labeling) |
| **T-05** | **Stale Policy / Superseded or Quarantined Rule Execution** | `policy_epoch` equality check + HMAC-SHA256 rule verification + multi-hop `derived_from_rule_id` lineage check | **Mitigated** (Theorem 3) |
| **T-06** | **MCP Tool-Schema / Description Rug Pull** | Canonical SHA-256 `schema_hash` folded into grant digest and verified on `/v1/actions` & `/mcp` | **Mitigated** (Theorem 4; returns `schema_hash_mismatch` / JSON-RPC `-32002`) |
| **T-07** | **Salami / Smurfing Slow-Drip Inside `B_hard`** | CARL wealth-to-headroom attenuation $A(M_t,F_t)$ + Kelly-GRAPA predictable `auto_bet` | **Mitigated** (bounds leakage inside `B_hard`) |
| **T-08** | **Smash-and-Grab Spike Near Attenuation Edge** | Pohlhausen quartic DT-CBF (`mode='pohlhausen_bl_cbf'`) + Schmitt-trigger hysteresis (`re_low`, `re_high`) | **Mitigated** (denies `cbf_step_barrier` 403) |
| **T-09** | **Covert-Channel Exfiltration via Tool Arguments** | Runtime Shannon bit-budget (`POST /v1/runs/{run_id}/bit-budget`, `bits_used <= max_bits`) | **Mitigated** (denies `bit_budget_exceeded` 403; explicit `bits_per_call` recommended for free-text fields) |
| **T-10** | **White-Box ML Evasion ($s_t \equiv 0$)** | Attenuation clamped strictly to `[0.0, 1.0]` (`eff_cap <= hard_cap`) | **Mitigated** (Proposition 6; hard cap always holds) |
| **T-11** | **Reviewer Fatigue / Rubber-Stamp Collapse** | Endogenous fatigue parameter `fatigue in [0, 0.99]` contracts `effective_caps` fail-closed | **Mitigated** |
| **T-12** | **Obsolete Mixed-Version Writer Bypass** | `policy_fence`, `seal_fence`, `carl_fence`, `a28_fence` SQLite triggers raising `obsolete_writer` | **Mitigated** (Theorem 5) |
| **T-13** | **Agent Parameter Override on `/mcp` or SDK** | Rejects `effect_units`, `units_per_call`, `handler_url`, `intent_id`, `policy_epoch`, `rule_ids`, `compartments`, `arg_constraints` | **Mitigated** |
| **T-14** | **Gateway Network Bypass** | Out of process: deployment must block direct agent egress to upstream HTTPS handlers | **Residual Operational Dependency** |

---

## 4. Explicit Non-Goals & Deployment Requirements

1. **Compromised Host OS / Key Material:** Firebreak assumes the host OS, SQLite volume, and `FB_POLICY_SIGNING_KEY` are not compromised.
2. **Issuer Soundness:** Firebreak enforces the authority issued by the trusted backend; it cannot determine whether an approved business decision was semantically unwise.
3. **Egress Isolation:** Production deployments MUST place upstream HTTPS handlers on a private network reachable only by Firebreak.
