# Firebreak Competitive Architecture Teardown

**Status:** Public primary-source research snapshot (`work_best`)  
**Scope:** AI agent authorization, MCP gateways, tool execution firewalls, and spend/intent control.  
**Discipline:** All claims derive from public primary sources (official docs, public GitHub repos, PyPI metadata, and vendor documentation). No proprietary code or private claims.

---

## Executive Summary & Positioning Matrix

The MCP/agent governance market has converged on a clear separation between **registries** (discovery), **stateless policy gateways** (per-request allow/deny), and **content/trace guardrails** (prompt-injection and schema scanning). Almost nobody enforces **stateful ACID conservation** across retries, partial failures, lost receipts, concurrent races, and cross-grant budget/count limits.

| Dimension | Firebreak (A0–A25) | `agentgateway` | Invariant Labs (`mcp-scan`) | ArmorIQ | AWS AgentCore Policy | Permit.io MCP Gateway | MintMCP / Lasso / Registry / Policy GW |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **Core Mechanism** | Self-hosted ACID conservation ledger + exact-arg expiring grants + isolated handler execution | Rust AI-native proxy (MCP/A2A/LLM) with inline CEL policies | Static/runtime scanner + cryptographic hash pinning + guardrails | Signed Intent Plan JWT (`plan_id`, `plan_hash`, `expires_at`) + Intent Engine | Managed MCP proxy + Cedar policy engine (RBAC/ABAC) | Edge proxy + OAuth 2.1 + OPA/OPAL PDP (RBAC/ABAC/ReBAC) | Virtual MCP bundles, PII masking, OAuth registry, operator CLI approvals |
| **Multi-Backend MCP Federation** | ❌ (HTTP handler contract) | ✅ (stdio/HTTP/SSE/Streamable HTTP, prefixed tools) | ⚠️ (proxy/scan) | ⚠️ (gateway/SDK) | ✅ (Lambda/OpenAPI/Smithy/MCP) | ⚠️ (proxied MCP) | ✅ (`agentic-community/mcp-gateway-registry`, MintMCP) |
| **Tool-Poisoning / Rug-Pull Pinning** | ❌ | ❌ | ✅ (`mcp-scan` schema/description hashing) | ❌ | ❌ | ❌ | ⚠️ (Lasso reputation scanning) |
| **Signed Multi-Step Intent Plans** | ⚠️ (single-action exact-arg grants) | ❌ | ❌ | ✅ (CSRG Intent Tokens) | ❌ | ❌ | ❌ |
| **Declarative Predicate Policies** | ❌ (exact args) | ✅ (CEL) | ⚠️ (trace rules) | ⚠️ (policy engine) | ✅ (Cedar + formal verification) | ✅ (Rego / RBAC / ABAC / ReBAC) | ⚠️ (tool-level RBAC) |
| **ACID Reserve → Execute → Reconcile** | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ |
| **Cross-Grant Replay / Lost-Receipt Safety** | ✅ | ❌ | ❌ | ❌ | ❌ | ❌ | ❌ |
| **Compound Private-Read + External Gate** | ✅ (A20/A25 lineage) | ❌ | ⚠️ (trace heuristics) | ⚠️ (plan check) | ❌ | ❌ | ❌ |

---

## 1. `agentgateway/agentgateway`

* **Primary sources:** [GitHub: `agentgateway/agentgateway`](https://github.com/agentgateway/agentgateway), [agentgateway.dev](https://agentgateway.dev/), [AAIF announcement](https://aaif.io/), [Solo.io overview](https://www.solo.io/).
* **Enforcement mechanism & architecture:** High-performance Rust data plane (hosted by the Linux Foundation's Agentic AI Foundation) sitting in front of LLM, MCP, and A2A traffic. It federates disparate MCP backends (stdio, HTTP, SSE, Streamable HTTP) behind a single endpoint using backend-prefixed tool names (e.g., `github__issue_read`), injects upstream auth, integrates OAuth2/OIDC/JWT, and evaluates inline **Common Expression Language (CEL)** policies per tool/route with OpenTelemetry metrics and traces.
* **What they do better than Firebreak today:**
  * Native Rust proxy supporting MCP Streamable HTTP, SSE, stdio, and A2A in one binary with Kubernetes Gateway API support.
  * Expressive CEL policy rules over JWT claims, headers, and request payloads.
  * Unified north-south LLM routing (OpenAI-compatible translation, prompt guardrails, token/budget tracking) plus east-west MCP/A2A governance.
* **Where their architecture breaks under real failures:**
  * **Stateless per-request authorization:** CEL policies evaluate a single request snapshot; they do not provide an ACID reservation ledger for `reserve → execute → commit/reconcile`.
  * **Race conditions & cross-grant retries:** Concurrent duplicate calls or retries after upstream timeouts cannot be reconciled against an immutable action ledger with unknown-outcome tracking.
  * **Superseded rules & mixed-version upgrades:** Policy reloads apply immediately per request without pinning a running grant to the rule/budget epoch under which it was issued.

---

## 2. Invariant Labs (`invariantlabs-ai/invariant` & `mcp-scan`)

* **Primary sources:** [Invariant Labs blog on MCP security](https://invariantlabs.ai/), [GitHub: `invariantlabs-ai/invariant`](https://github.com/invariantlabs-ai/invariant), [GitHub: `invariantlabs-ai/mcp-scan`](https://github.com/invariantlabs-ai/mcp-scan), [Snyk acquisition announcement](https://snyk.io/).
* **Enforcement mechanism & architecture:** Targets MCP-specific prompt injection threats: **tool poisoning** (hidden instructions in tool `description` metadata), **MCP rug pulls** (post-approval mutation of tool definitions), and **tool shadowing**. `mcp-scan` performs static config discovery (Claude Desktop, Cursor, Windsurf), live metadata inspection via the Invariant guardrails API, **cryptographic hash pinning** of approved tool schemas/descriptions, and optional proxy monitoring.
* **What they do better than Firebreak today:**
  * Detects hidden prompt injections inside tool descriptions before the LLM consumes them.
  * Pins tool schemas and descriptions cryptographically so a server that silently mutates its tool definition triggers a hard mismatch alert.
  * Zero-friction CLI developer workflow (`uvx mcp-scan@latest`).
* **Where their architecture breaks under real failures:**
  * **Advisory/heuristic inspection, not transactional enforcement:** Flagging suspicious descriptions does not bound call counts, exact arguments, spend, or idempotency once a legitimate tool is invoked.
  * **No reconciliation or concurrency control:** Cannot prevent TOCTOU races, lost receipts, duplicate mutations, or midnight budget-rollover bypasses on approved tools.

---

## 3. ArmorIQ

* **Primary sources:** [armoriq.ai](https://armoriq.ai/), [PyPI: `armoriq-sdk`](https://pypi.org/project/armoriq-sdk/).
* **Enforcement mechanism & architecture:** Shifts runtime governance from static IAM to **signed intent**. Intercepts an agent's planned sequence of tool calls before execution, registers the plan with the control plane, and mints a cryptographically signed **Intent Token** (JWT containing `plan_id`, `plan_hash`, and `expires_at` via CSRG). At execution time, the **Intent Engine / Intent Gateway** verifies each tool call against the signed plan and enterprise policies (targeting <5ms p99), paired with an **Intent Container** sandbox and tamper-evident audit log.
* **What they do better than Firebreak today:**
  * Captures and signs **multi-step plans** up front rather than only single-call grants.
  * Drop-in base-URL **Intent Gateway** proxy plus Python/TypeScript SDKs.
  * OS/kernel-level sandboxing via Intent Container.
* **Where their architecture breaks under real failures:**
  * **Plan-signature check ≠ ACID conservation:** Verifying that a step appears in `plan_hash` does not prevent double-execution under network retries, lost receipts, or concurrent worker threads unless backed by an atomic state machine.
  * **Trust in LLM-generated plan capture:** If the plan itself is captured from an untrusted or already-injected LLM loop without an independent trusted-backend approval boundary, a poisoned plan can still be signed and executed.
  * **Unknown-outcome handling:** No documented deterministic reconciliation workflow for upstream timeouts where side effects may or may not have landed.

---

## 4. AWS Bedrock AgentCore Policy & Permit.io MCP Gateway

### AWS Bedrock AgentCore Policy (Cedar)
* **Primary sources:** [AWS Bedrock AgentCore Policy Docs](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy.html), [Amazon Verified Permissions Pricing](https://aws.amazon.com/verified-permissions/pricing/).
* **Enforcement mechanism & architecture:** Managed MCP reverse-proxy mapping Lambda, OpenAPI, Smithy, and remote MCP targets behind a unified gateway. Uses **Cedar** for RBAC/ABAC evaluation over `principal` (OAuth/JWT or IAM), `action` (`Target___tool`), and `resource` (gateway ARN). Notably uses Cedar **partial evaluation** on `list_tools` to hide unauthorized tools from the LLM context window entirely, and leverages Cedar's formal verification tooling.
* **What they do better than Firebreak today:**
  * Formal verification of policy sets (proving absence of unintended allow gaps or contradictions).
  * Partial evaluation on `list_tools` to shrink the LLM's attack surface automatically.
  * Native AWS IAM/OAuth managed infrastructure with zero self-hosted proxy ops.
* **Where their architecture breaks under real failures:**
  * **Stateless policy engine:** Cedar evaluates pure request attributes (`principal`, `action`, `resource`, `context`). It has no ACID call-count conservation, no idempotency/replay ledger, and no reconciliation for unknown upstream outcomes.
  * **Cloud lock-in:** Tightly coupled to AWS Bedrock AgentCore ARNs and managed control planes.

### Permit.io MCP Gateway
* **Primary sources:** [Permit.io MCP Gateway](https://www.permit.io/mcp-gateway), [Pricing](https://www.permit.io/mcp-gateway/pricing).
* **Enforcement mechanism & architecture:** Edge proxy (NGINX + Redis + consent backend) enforcing **OAuth 2.1** human-to-agent identity binding, interactive trust-level consent screens, and local **OPA/OPAL** Policy Decision Points (PDPs) supporting RBAC, ABAC, and ReBAC trust ceilings, with audit log streaming.
* **What they do better than Firebreak today:**
  * Turnkey OAuth 2.1 + human consent UX for coding agents (Claude Code, Cursor, VS Code).
  * Mature RBAC/ABAC/ReBAC modeling and managed control plane (free community tier, Pro from $25/mo).
* **Where their architecture breaks under real failures:**
  * **Authorization ≠ transactional execution safety:** OPA/OPAL evaluates permissions against cached policy/relationship snapshots. It does not guarantee atomic reservation, exact-argument cryptographic binding, credential isolation across arbitrary HTTPS handlers, or unknown-outcome reconciliation.

---

## 5. MintMCP, Lasso Security, `mcp-gateway-registry`, & `mcp-policy-gateway`

* **Primary sources:**
  * **MintMCP (Mintive):** [mintmcp.com](https://www.mintmcp.com/) — enterprise MCP gateway featuring Virtual MCP Bundles, OAuth brokering, tool-level access control, and Agent Monitor observability.
  * **Lasso Security:** [lasso.security](https://www.lasso.security/) — open-source and enterprise MCP Gateway with prompt-injection guardrails, server reputation scanning, and PII/secret masking (e.g., Presidio integrations).
  * **`agentic-community/mcp-gateway-registry`:** [GitHub](https://github.com/agentic-community/mcp-gateway-registry) — open-source enterprise control plane centralizing MCP servers, skills, and agents with Keycloak/Entra ID OAuth2, dynamic tool discovery, telemetry, and multi-region federation.
  * **`jcorrego/mcp-policy-gateway`:** [GitHub](https://github.com/jcorrego/mcp-policy-gateway) — policy-first MCP server reference enforcing server-side tenant boundaries, append-only audit logs, input/output minimization, and human-in-the-loop approval via operator CLI.
* **What they do better than Firebreak today:**
  * Turnkey registry/catalog UX, Virtual MCP Bundles, and enterprise SSO/IdP federation (MintMCP, `mcp-gateway-registry`).
  * Inline PII/secret masking and prompt-injection detection on tool traffic (Lasso Security).
* **Where their architecture breaks under real failures:**
  * Content scanning and registry federation are orthogonal to **conservation invariants**: they do not prevent duplicate side effects on retry, cross-grant overspend, midnight window rollovers, or compound private-read + external-exfil sequences.

---

## 6. Clean-Room A26 / A27 Synthesis Blueprint

To close every honest gap against the ecosystem while keeping Firebreak's mathematical ACID moat untouched, we propose four incremental, clean-room additions:

### A26a: MCP Tool-Schema & Description Pinning (inspired by `mcp-scan`)
* Store a canonical SHA-256 digest (`tool_manifest_sha256`) of each registered tool's `name`, `description`, and JSON Schema `inputSchema` in Firebreak's control plane.
* Reject `reserve`/`execute` calls (or mark the tool `DRIFTED`) if the upstream MCP server's live manifest hash diverges from the approved pin until an operator explicitly re-pins it.
* **Why clean-room & better:** Binds the schema pin directly inside the ACID grant transaction so a rug pull cannot occur between `list_tools` and `call_tool`.

### A26b: Deterministic Argument-Constraint Templates (inspired by CEL/Cedar — zero unsafe `eval`)
* Add a small, typed JSON predicate format (`arg_constraints`) evaluated by a pure-Python deterministic matcher (no `eval`, no arbitrary regex backtracking):
  * `eq`, `in`, `prefix`, `lte`, `gte`, `max_len`, `not_contains`.
* Allows a trusted backend to issue a bounded grant (e.g., `amount_cents <= 5000`, `recipient_domain in ["acme.com"]`) while preserving exact-argument fallback as the default.

### A26c: Signed Multi-Step Intent Plans fused with A20/A25 (inspired by ArmorIQ)
* Extend grant issuance to accept an optional `intent_plan` (ordered DAG/list of step templates with `plan_id`, `plan_sha256`, `expires_at`, and per-step max invocations).
* Fuse plan verification with Firebreak's existing **A20/A25** compound-action lineage so that a private-read step inside a plan automatically taints downstream external-send steps unless explicitly cleared by a trusted policy rule.

### A27: Native `/mcp` JSON-RPC Streamable-HTTP Proxy Gateway (inspired by `agentgateway` / Permit.io)
* Expose a native `/mcp` endpoint supporting JSON-RPC `tools/list` and `tools/call` over Streamable HTTP.
* On `tools/list`: filter visible tools to those permitted by active grants/constraints (Cedar-style partial visibility).
* On `tools/call`: route directly through Firebreak's existing `reserve → execute → commit/reconcile` ACID ledger with isolated upstream credentials and manifest-hash verification (A26a).

---

## Primary Source Index

1. `agentgateway/agentgateway` — https://github.com/agentgateway/agentgateway
2. `agentgateway.dev` — https://agentgateway.dev/
3. Invariant Labs MCP Security & `mcp-scan` — https://github.com/invariantlabs-ai/mcp-scan, https://invariantlabs.ai/
4. ArmorIQ — https://armoriq.ai/, https://pypi.org/project/armoriq-sdk/
5. AWS Bedrock AgentCore Policy — https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy.html
6. Permit.io MCP Gateway — https://www.permit.io/mcp-gateway
7. MintMCP — https://www.mintmcp.com/
8. Lasso Security — https://www.lasso.security/
9. `agentic-community/mcp-gateway-registry` — https://github.com/agentic-community/mcp-gateway-registry
10. `jcorrego/mcp-policy-gateway` — https://github.com/jcorrego/mcp-policy-gateway
