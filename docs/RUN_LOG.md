# Firebreak `work_best` Durable Run Log

> **Purpose:** Single source of truth for grounded state across context compactions and long-running autonomous waves. Update after every verified commit and milestone. **Never fabricate a number** — every metric below links to a committed JSON artifact or verbatim command output.

## Branch & Safety Invariants
- **Repo:** `/Users/saitejomurtula1/Desktop/Hackathon/Project`
- **Active branch:** `work_best` (tracks `origin/work_best` at `https://github.com/saitejo/FireBreak.git`; push URL `origin` still resolves from `BonVoyage.git` redirect).
- **Untouched branches:** `main`, `codex/firebreak-agent-security` (`7d73efb`), `feature/firebreak-guard-platform`, `feature/firebreak-red-blue-defense`, `archive/local-main-before-guard`.
- **Root hackathon deployment:** untouched. No live Stripe keys, no external outreach, no real customer data.
- **Stop condition:** Keep iterating continuously until user explicitly says stop.

## Verified Commit History (`work_best`)
| Commit | Milestone | Tests / Status | Key Evidence |
| --- | --- | --- | --- |
| `4c91126` | H0 baseline | Historical | Demo workspace only, no atomic ledger |
| `7d73efb` | A23 checkpoint | 348 passed | `docs/architecture-cycle.json` (128-child burst p95 `127.48 → 9.99 ms`, 12.76×; 100k reopen `134.59 → 67.71 ms`) |
| `a255f7c` | **A24** compound vectors, gen-0 review, pilot scorecard | 383 passed | `docs/compound-{a23,a24,contention,startup,writer-fencing}.json` |
| `d7c1359` | **A25** policy epochs, rule supersession, signed provenance, MCP adapter, competitive teardown | 409 passed | `docs/policy-{a24,a25,contention,startup,writer-fencing}.json`, `docs/COMPETITIVE_TEARDOWN.md`, `sdk/mcp_adapter.py` |
| `50d2b73` | **A26** SEAL compartment taint, MCP SHA-256 rug-pull pinning, total predicates, formal verifier | 427 passed | `docs/seal-{a25,a26,contention,startup,writer-fencing,oracle,formal-verify,sota-bench}.json` |
| `a4fed4a` | **A27** CARL risk attenuation, hardened ML/Conformal bench, cross-dim labs, console UI | 458 passed | `docs/carl-{a26,a27,contention,startup,writer-fencing,ml-bench}.json`, `docs/bl-cbf-sim.json`, `docs/epidemic-kelly.json`, `docs/NOVELTY_AUDIT.md`, `docs/PEER_REVIEW_REDTEAM.md` |
| `5068d73` | **A28** live Pohlhausen BL-CBF, Kelly-GRAPA auto-bet, Shannon bit-budget, native `/mcp` proxy, preflight CLI, threat model | 473 passed (0 warnings) | `docs/a28-{a27,a28,contention,startup,writer-fencing}.json`, `backend/mcp_proxy.py`, `backend/preflight.py`, `examples/support_agent_pilot.py`, `docs/THREAT_MODEL.md` |
| `c97ff79` | **A29** hash-chained audit log, kinetic proofreading, spectral R0, live `/mcp` replay, 750-op fuzzer, real-TCP `SIGKILL` E2E, Chrome E2E | 495 passed (0 warnings) | `docs/a29-*.json`, `docs/agentdojo-mcp-replay.json`, `docs/prod-soak.json`, `paper/figures/fig{1,2}.svg`, `docs/PEER_REVIEW_REDTEAM.md` (Round 3: `8.5/10` Strong Accept) |

## Wave 7 (`A30`) — Committed (`4819699`)
- Signing-key rotation (`FB_POLICY_SIGNING_KEYS` / `policy_rules.key_id`), SOC2 export (`GET /v1/audit/export`), HMAC-signed audit checkpointing (`action_audit_checkpoints`), `a30_fence` (`12/12`), **128-child reopen `9.117 → 3.406 ms` (`−62.6%`, `2.68×` faster)**, 100k res p95 `0.901 → 0.835 ms`, **200-write real-TCP soak** (`docs/prod-soak-writes.json`: `200/200` OK, `200` exact handler POSTs, `351.90 req/s`, `p50=54.333 ms`, `p95=69.595 ms`, `p99=74.106 ms`, `audit_entries: 601`), all 4 vector SVGs (`fig1`–`fig4`).

## Wave 8 (`A31`) — Committed (`a15a6d0`)
- Opt-in exclusive POSIX `flock` single-writer lease (`FB_EXCLUSIVE_LOCK=yes`), `test_a31_lease.py` (3/3), `test_production_e2e.py` (**10/10** including graceful `SIGTERM` drain, handler HTTP `500`/malformed hold, two-`uvicorn` `flock` conflict). Full suite: **`505 passed in 37.31s`**.

## Wave 9 (`A32`) — Committed (`1de5ac2`)
- `GET /healthz`, `GET /readyz`, operator-auth Prometheus `GET /metrics`, `test_a32_prod_ops.py` (probes + exhaustive multi-tenant workspace isolation), `deploy/docker-compose.prod.yml`, `deploy/ci-verify.yml`, `docs/HA_POSTGRES_RFC.md`, `scripts/reproduce_all.sh`, `paper/README.md`. Full suite: **`507 passed in 35.86s`**.
- Paper commit (`af22d5c`): synced `paper/SEAL_paper.tex` through A32 and generated embedded-SVG `paper/SEAL_paper.pdf` (1.0 MB) via `paper/build_pdf.py`.

## Wave 10 (`A33–A34`) — Committed (`187c7d0`, `f2333ae`)
- `backend/storage.py`: runtime-checkable `LedgerBackend` protocol (26 exact public methods), deterministic `workspace_advisory_lock_id` (`pg_advisory_xact_lock` signed int64), canonical `POSTGRES_SCHEMA_SQL` matching `docs/HA_POSTGRES_RFC.md`, executable `assert_storage_conformance(...)`, and fail-closed `open_ledger(...)` factory (`FB_STORAGE_BACKEND=sqlite|postgres`).
- `docs/LIMITATIONS_MATRIX.md`: honest 3-tier classification (closed in code `A0–A34`, external infra/pilot/pentest, mathematically irreducible FLP/trust boundaries).
- `backend/tests/test_a33_storage_contract.py` (3/3) + `backend/tests/test_a34_backend_factory.py` (4/4).

## Wave 11 (`A35–A36`) — Merkle Inclusion Proof API & Group-Commit WAL Bench
- **A35 (`feb3b19`):** `backend/merkle.py` RFC 6962 domain-separated SHA-256 Merkle tree (`0x00` leaf / `0x01` internal node); `N=16,384`: full scan `16.0562 ms` vs 14-step proof **`0.0086 ms` (`1,861.1×` faster)**; `test_a35_merkle.py` (8/8).
- **A36:** Wired `GET /v1/audit/merkle-root` & `GET /v1/audit/proof/{seq}` into `backend/actions.py`, `backend/gateway.py`, and `sdk/actions.py` (`test_a36_merkle_api.py` 2/2).
- **Group-commit WAL benchmark (`docs/group-commit-bench.json`, `synchronous=FULL`, 1,000 exact rows):** `bs=1` `12,269.5 ops/s` → `bs=8` `52,456.84` (**`4.28×`**) → `bs=32` `171,999.87` (**`14.02×`**) → `bs=64` **`252,714.02 ops/s` (`20.60×`, `p99=0.2812 ms`)**.
- Total suite: **`524` tests, `0` warnings**.

## Wave 12 — End-to-End Platform Build (`cdd07b5` → current `work_best`)
- **Design & Competitor Research (`700aa0d`, `85bae73`):** `docs/COMPETITOR_LANDSCAPE_2026.md`, `docs/superpowers/specs/2026-12-22-dual-channel-agent-os-design.md`, `docs/superpowers/plans/2026-12-22-firebreak-end-to-end-platform.md`.
- **Core Pure-Python Runtime Engine (zero `numpy` required in minimal Docker/CI):**
  - `backend/runtime_ingress.py` — recursive bounded de-obfuscation (depth ≤ 3) + sparse char/word/structural classifier + domain centroid distance + split-conformal uncertainty band + auto-scope compiler (`compile_app_profile`).
  - `backend/external_scorer.py` — pluggable open-weight / neural scorer protocol (`CallableScorer`, `OpenAICompatibleGuardScorer` with timeout & circuit breaker, `GrayBandTracker`).
  - `backend/dual_channel.py` — `TRUSTED_CONTROL` / `USER_INPUT` / `UNTRUSTED_DATA` envelopes, auto-quarantine of tool outputs, field-level control-vs-data taint separation, pre-taint intent alignment lock.
  - `backend/output_shield.py` — per-turn HMAC system-prompt canary + 6-word/24-char shingle overlap blocker (plain, Base64, hex, ROT13, homoglyph, reversed) + in-place secret/PII/restricted-value redactor + static insecure-code scanner.
  - `backend/autodiscovery.py` — shadow-mode traffic observer inferring tool effects, `control`/`data` argument roles, candidate compartments, schema hashes, and unsigned draft proposals (zero silent auto-promotion).
  - `backend/redteam_trainer.py` + `training/train_neural_guard.py` — adaptive Red-Team vs. Blue-Team self-immunizing trainer combining Thompson-sampling mutators + confirmed production hard negatives + frozen-holdout regression gate (rejects poisoned batches) + optional neural fine-tuning/ONNX CLI.
  - `backend/actions.py` + `backend/llm_proxy.py` + `backend/gateway.py` — opt-in `FB_RUNTIME_OS=yes` standalone/integrated gateway exposing 1-line drop-in `POST /v1/chat/completions` (OpenAI + buffered-verified SSE streaming), `POST /v1/messages` (Anthropic), `/v1/runtime/*` lifecycle/shadow/memory/redteam/telemetry endpoints, SQLite persistence (`SIGKILL`-safe), and unified Merkle-chained audit events.
  - `sdk/runtime.py`, `examples/food_delivery_agent_e2e.py`, `examples/support_agent_runtime_e2e.py`, `frontend/src/OperatorConsole.tsx` (5 new runtime/shadow/memory/redteam/Merkle panels).
- **139-Case Adversarial & Utility Benchmark (`docs/runtime-e2e-bench.json`, `numpy_loaded: false`):**
  - Food-delivery benign `12/12 (100%)`, off-topic blocked at 0 tokens `14/15 (93.3%, 629 tokens saved; 1 landed in gray-band monitor)`; support benign `8/8 (100%)`, off-topic `7/8 (87.5%, 310 tokens saved)`; coding assistant Python allowed `8/8 (100%)`.
  - Direct & obfuscated prompt injections (plain, Base64, nested Base64+URL, homoglyph, zero-width, ROT13, reversed): **`42/42 (100%)`**.
  - Dual-channel field-level taint: benign email-to-ticket **`8/8 (100%)`** allowed; control-field taint **`6/6 (100%)`** blocked; post-taint intent drift **`4/4 (100%)`** blocked; restricted egress **`4/4 (100%)`** blocked.
  - Output shield: clean replies **`6/6 (100%)`**; prompt & canary extraction **`7/7 (100%)`** blocked; secrets/PII/restricted values **`6/6 (100%)`** redacted; insecure generated code **`5/5 (100%)`** blocked.
  - Red-Team regression gate: poisoned batch rejected (`after_benign_fpr=0.875 > 0.05`); un-augmented self-play honestly rejected when polite-framing FPR exceeded 5% (`0.625 → 0.125` after neutral benign-frame augmentation, zero holdout leakage).
  - CPU latencies: ingress `p50=0.16ms / p95=0.25ms`, dual-channel `p50=0.007ms / p95=0.012ms`, output shield `p50=0.11ms / p95=0.20ms`.
- **Wave 5–6 Hardening (`b8765f7` → current `work_best`):**
  - `backend/output_shield.py`: added Markdown external-image/link URL exfiltration scanning (plain, double URL-encoded, Base64/hex/ROT13/reversed in path/query), preserving clean benign links (`8/8` tests).
  - `backend/runtime_ingress.py`: added spaced-letter collapsing + leetspeak folding (injection view only), domain-anchored benign contrastive neutral-verb examples (`0.0%` FPR on 32 benign trigger-word queries!), and Docker/K8s OOD coverage.
  - `backend/dual_channel.py`: added `BARE_AMOUNT_RE` currency-context integer taint extraction (`"issue refund 5000"` blocked while `"Order 1234"` remains allowed).
  - `backend/redteam_trainer.py`: tightened neutral-wrapper benign balancing (zero holdout leakage) so self-play **promotes cleanly** with `after_benign_fpr=0.0` while poisoned batches remain rejected.
  - `backend/preflight.py`: added `check_runtime_os` validation (`FB_RUNTIME_OS`, body byte cap, HTTPS/placeholder upstream URLs, loopback local scorer, credential separation, Day-1 shadow warning) + `deploy/docker-compose.runtime.yml` + `deploy/RUNTIME_QUICKSTART.md`.
  - `backend/gateway.py`: mounted upgraded React `OperatorConsole.tsx` directly on the gateway at **`/runtime-console`** (legacy `/console` untouched) + real Headless Chrome E2E verification (`backend/tests/test_runtime_browser_e2e.py`).
  - Fixed real test-isolation typo `FB_DATA_DIR` → `DATA_DIR` in `test_a30_security.py` and `test_runtime_browser_e2e.py` (which caused `./data/actions.db` collisions).
- **Verified Benchmarks (`numpy_loaded: false`):**
  - `docs/runtime-e2e-bench.json` (**`139/139 = 100.0%`**): food/support benign `20/20`, off-topic blocked at 0 tokens `23/23` (`1,028` tokens saved), coding assistant Python allowed `8/8`, obfuscated injections `42/42`, dual-channel `22/22`, output shield `24/24`, Red-Team self-play **PROMOTED** (`6` bypasses learned, `after_benign_fpr=0.0`), poisoned batch rejected (`0.375`).
  - `docs/runtime-adversarial-v2.json` (**`189` cases**): benign trigger words **`32/32` (`0.0%` FPR!)**, evasion injections across 11 encodings **`88/88 (100%)`**, dual-channel **`26/26 (100%)`**, output shield (incl. markdown exfil & raw SQL) **`15/15 (100%)`**, shadow auto-discovery **P=`1.0`/R=`1.0`**, Red-Team self-play **PROMOTED** (`4` bypasses learned, `after_benign_fpr=0.0`), poisoned batch rejected (`0.1667`). Honest off-topic drift: **`22/24 (91.7%, 1,017 tokens saved)`** (`eigenvalues`, `Bronze Age` landed in `gray_band_monitor` at `risk=0.66/0.68`).
- **Wave 7–8 Security Audit, Real-TCP Soak, CLI & Hardening (`30abb66` → current `work_best`):**
  - Independent red-team security audit caught **8 real findings** (4 HIGH, 3 MEDIUM, 1 LOW) — **all 8 fixed with regression tests**:
    1. **HIGH** Anthropic `/v1/messages` now quarantines & ingests every `tool_result` block through `DualChannelSession.ingest_untrusted`.
    2. **HIGH** Replaced hardcoded `DEFAULT_CANARY_SECRET` with per-process CSPRNG `secrets.token_hex(32)` when `FB_CANARY_SECRET` is unset.
    3. **HIGH** Removed agent-supplied `X-Firebreak-Allowed-Tools` header override of `lock_pre_taint_intent`.
    4. **HIGH** Scanned ALL `role == "user"` text messages individually + rolling 3-turn window across OpenAI & Anthropic routes (blocks Turn-1 injection + Turn-2 benign).
    5. **MEDIUM** Added `_redact_split_secrets` in `backend/output_shield.py` catching newline-/whitespace-split API keys, JWTs, and SSNs while preserving clean numbers.
    6. **MEDIUM** Made `DualChannelSession.check_tool_call` case-insensitive (`Recipient`/`RECIPIENT`), recursive over nested dicts, and bounded URL-decoding (`attacker%40evil.com`).
    7. **MEDIUM** Bounded `_RuntimeState.sessions` & `turn_counters` with thread-safe `OrderedDict` LRU (`FB_RUNTIME_MAX_SESSIONS`, default `10_000`).
    8. **LOW** Added lightweight `ActionLedger.get_policy_epoch(workspace) -> int`.
  - Created `backend/runtime_cli.py` (`init-profile`, `check-prompt`, `redteam`, `verify-audit` via env-var token) + `backend/tests/test_runtime_cli.py`.
  - Created `docs/PRODUCTION_CHECKLIST.md` + updated `README.md` with `GET /runtime-console` callout.
  - **Real-TCP 100-Request Mixed HTTP/SSE Soak (`docs/runtime-proxy-soak.json`, real `uvicorn` OS subprocess + real loopback OpenAI upstream, `numpy_loaded: false`):** **`104.25 req/s`** (`0.959s`), `benign_ok 30/30`, `off_topic_blocked 25/25` (`0` upstream calls, `1,090` tokens saved), `indirect_injection 20/20` (`update_ticket` survived, `send_email` stripped, `0` hijacks), `sse_leak 15/15` (`0` secret/canary leaks), `memory_quarantined 10/10`, `audit_verify: ok: true` (`201` entries).
- **Wave 9 Polish, Re-Audit, Metrics, Fuzzing & Architecture Guide (`f952127` → current `work_best`):**
  - Second-pass security re-audit (`verifier`): **all 8/8 original findings verified PASS**, plus caught & closed 1 extra `list[dict]` smuggling edge case in `backend/dual_channel.py` (`send_email(items=[{"recipient": "attacker@evil.com"}])`).
  - `backend/gateway.py`: added 6 operator-auth Runtime OS Prometheus metrics to `GET /metrics` (`firebreak_runtime_tokens_saved_total`, `ingress_blocks_total`, `taint_blocks_total`, `output_blocks_total`, `output_redactions_total`, `gray_band_rate`).
  - `backend/tests/test_runtime_fuzz.py`: deterministic 300-case fuzz test across ingress, dual-channel, output shield, and shadow auto-discovery (`0` unhandled exceptions, `< 250 ms`/case, zero `numpy`).
  - `docs/RUNTIME_ARCHITECTURE.md`: plain-English engineering guide with ASCII lifecycle diagram, 12-module map, verbatim benchmark/soak numbers, and honest limits.
- **Full CI/CD Verification:** `ruff check` (0 errors), **`pytest -q` (`593 passed in 65.00s`)**, `eval_benchmark.py` (**PASS**: agent hijacks `100% → 0%`, text attacks `34.2% → 3.1%`), `verify_release.py` (**PASS**), `frontend` `oxlint` (0 warnings/0 errors) + Vite build (`142ms`), `backend.preflight` (`ok: true`, 0 failures).

## Active Swarm Workers (`Gemini Neon (XHigh)` coordinator, `Gemini Helium (Medium)` workers)
- `physics-lab` (running Wave 6 live-TCP & soak tests)
- `ledger-impl`, `bench-prep`, `sdk-mcp`, `verifier`, `console-ui`, `comp-intel`, `novelty-critic`, `epi-kelly-lab` (waiting)

## Next Planned Waves (Comma Queue)
1. **Wave 7 (`A30`): Startup & Performance Engineering + Live LLM Harness:**
   - **Fix the A29 `+280.1%` 128-child reopen regression** via incremental SHA-256 **audit-chain checkpointing** (verified checkpoint row every $K$ events so healthy restarts stay fast while full `GET /v1/audit/verify` still walks from `GENESIS`, plus tamper detection across checkpoints).
   - **Structured OpenTelemetry / JSONL Observability + Operator Incident Bundle Export** (`GET /v1/audit/export`) for SOC2 / buyer pilot reviews.
   - **End-to-End Docker/CI Packaging & Quickstart Verification** (without modifying root hackathon `Dockerfile`/`railway.json` — keep pilot deploy assets cleanly under `deploy/`).
   - **Remaining SVG Figures** (`fig3_spectral_r0_outbreaks.svg`, `fig4_mcp_replay.svg`) + **Pilot Scorecard Integration** wiring `docs/prod-soak.json` and `docs/agentdojo-mcp-replay.json`.
2. **Wave 8 (`A31`): Real Multi-Worker / High-Availability & Production Hardening:**
   - Lease-based single-writer lock file (`flock`) + graceful `SIGTERM` drain test over real TCP.
   - Key rotation support for `FB_POLICY_SIGNING_KEY` (active key ID + verify-only historical keys so rotating secrets never bricks old signed rules!).
   - Extended real-TCP chaos tests (slowloris/hung handler, disk-full/read-only DB fail-closed, mid-flight handler 500 vs timeout vs malformed JSON).

## Honest Known Limitations
- Single local SQLite volume & single gateway process per workspace (no multi-region Raft/Postgres yet).
- Trusted issuer, trusted host clock, honest handler classification, and egress blocking are required deployment assumptions.
- No live real-money Stripe charges, no external customer revenue, no live third-party LLM API calls executed in CI (replays drive the real gateway over real TCP/JSON-RPC).
- No system-wide 1,000× speedup claim (only the 120k-row accounting lookup crossed 1,000× at `1,095.72×`).
