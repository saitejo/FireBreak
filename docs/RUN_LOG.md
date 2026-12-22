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

## Active Swarm Workers (all `gemini-helium-low`, coordinator `gemini-helium-medium`)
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
