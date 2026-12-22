# Firebreak Limitations & Closure Matrix (`A0` → `A34`)

> **Scientific honesty rule:** No real-world distributed system can have literally *zero* limitations. Fundamental impossibility theorems (FLP / Two Generals) and root-trust boundaries apply to **every** system. Below we distinguish what is **closed in code**, what requires **external infrastructure/human review**, and what is **mathematically irreducible**.

## 1. Closed in Code (`A0` → `A34`)
| Former Gap | Status | Verified By |
| --- | --- | --- |
| Atomic spend / multi-effect conservation across concurrent bursts | **Closed** | `A0–A24`, `10,508`-state & `6,000`-step oracles, `test_production_e2e.py` |
| Midnight rollover burst spike | **Closed** | `A3` continuous token bucket (`$480 → $60` trace) |
| Duplicate side effects on retries / lost receipts / worker reassignment | **Closed (at-most-once admission)** | `A9–A10`, `A20` `intent_id` (`16 → 1`), live `SIGKILL` recovery |
| Unreviewed external sends after private reads (incl. gen-0 compound tools) | **Closed** | `A7–A8`, `A18`, `A24` |
| Coarse global-taint paralysis | **Closed** | `A26` SEAL compartments (`0` leaks, `100%` benign recovery) |
| Superseded-but-active rules & poisoned derived summaries | **Closed** | `A25` `policy_epoch`, `supersedes`, transitive `derived_from`, signed provenance |
| MCP tool-schema rug pulls & unsafe `eval`/regex predicates | **Closed** | `A26` `schema_hash` pinning + linear-time total `arg_constraints` + `/mcp` proxy |
| In-policy Salami slow-drip & HITL reviewer-fatigue collapse | **Closed (monotone attenuation)** | `A27–A28` CARL + Pohlhausen BL-CBF + Kelly-GRAPA (`-80%` rubber stamps) |
| Covert-channel steganography via high-cardinality tool arguments | **Closed (declared bit-budget)** | `A28` Shannon bit-budget + `A29` lazy pre-budget `bits_used` UPSERT |
| Silent audit-log tampering & slow 128-child reopen | **Closed** | `A29–A30` SHA-256 chain + HMAC checkpoints (`−62.6%` reopen) + key rotation |
| Split-brain two-process SQLite writes | **Closed** | `A31` POSIX `flock` (`FB_EXCLUSIVE_LOCK=yes`) + `A19–A30` trigger fences |
| Multi-tenant cross-workspace leakage & production probes | **Closed** | `A32` `/healthz`, `/readyz`, `/metrics`, `test_a32_prod_ops.py` |
| Storage lock-in to SQLite | **Contract closed** | `A33–A34` `LedgerBackend` protocol, `POSTGRES_SCHEMA_SQL`, `open_ledger()` |
| Pre-LLM off-topic token waste & obfuscated direct injection | **Closed (CPU ML + pluggable neural hook)** | `runtime_ingress.py`, `external_scorer.py`, `docs/runtime-e2e-bench.json` (`42/42` obfuscated injections, `p95=0.25 ms`) |
| Indirect prompt injection over-blocking normal support/email workflows | **Closed (field-level control vs data taint + pre-taint intent lock)** | `dual_channel.py`, `docs/runtime-e2e-bench.json` (`8/8` benign email-to-ticket allowed, `14/14` control/intent/egress attacks blocked) |
| Plain-text system-prompt extraction, secret leaks & insecure generated code | **Closed (canary + shingles + in-place redaction + SSE buffering + code scan)** | `output_shield.py`, `llm_proxy.py`, `docs/runtime-e2e-bench.json` (`18/18` leak/secret/code cases caught) |
| Manual rule-authoring burden & unsafe online retraining | **Closed (shadow auto-discovery proposals + regression-gated Red-Team self-play)** | `autodiscovery.py`, `redteam_trainer.py`, `test_llm_proxy_e2e.py` (poisoned batches rejected, zero silent merges) |

## 2. Requires External Infrastructure or Human Validation (Actionable Next Steps)
1. **Multi-host Postgres HA runtime:** Schema, advisory-lock hash, RFC, and conformance suite are done (`A33–A34`); remaining work is provisioning a live PostgreSQL instance + `psycopg[binary]` and running `assert_storage_conformance` against it.
2. **Live external LLM & real-money Stripe test-mode pilot:** Current E2E tests drive real `uvicorn` + real handler OS subprocesses over real TCP; remaining step is a live design-partner pilot with real third-party APIs.
3. **Independent external penetration test:** Automated fuzzing (`750` ops), adversarial suites, and Round 3 internal PC review (`8.5/10`) cannot replace a third-party human security audit.

## 3. Mathematically Irreducible (Impossible for Any System on Earth)
1. **Two Generals / FLP Uncertainty Trade-off (Theorem 0):** Over an asynchronous lossy channel with a non-idempotent external handler, *no* purely local protocol can simultaneously guarantee zero duplicates and automatic retry without an independent receipt oracle. Firebreak chooses optimal safety (`0` duplicates).
2. **Trusted Issuer & Handler Honesty:** If the trusted issuer lies about `compartments`, `effect_fields`, or `intent_id`, or if the handler ignores idempotency keys / mutates unlisted resources, no external gateway can detect it without downstream attestation.
3. **Host / Root / Clock Compromise:** A malicious administrator with root access to the SQLite volume, signing keys, and system clock can rewrite history coherently; mitigating this requires hardware attestation / external immutable log anchoring (e.g., Rekor / append-only WORM storage).
4. **Intra-LLM Variable Dataflow:** Within a single model reasoning turn, semantic mixing of prompt variables must be defended inside the model/interpreter layer (e.g., CaMeL / FIDES), which composes cleanly with Firebreak at the execution boundary.
5. **Unmediated Out-of-Band Egress:** If deployment allows agents to call Stripe/email/APIs directly without routing through Firebreak, enforcement is bypassed.
