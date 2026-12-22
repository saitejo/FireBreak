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

## Wave 6 (`A29`) — In Progress (Not Yet Committed)
- **Implemented & Verified:**
  - `backend/actions.py`, `backend/tool_router.py`, `backend/gateway.py`, `sdk/actions.py`: SHA-256 hash-chained audit log (`GET /v1/audit/verify`, fail-closed reopen on tamper), McKeithan kinetic proofreading stage gate (`proofread_stages` 0..4, atomic reset-to-stage-0), zero-NumPy spectral contagion check (`POST /v1/runs/{run_id}/spectral-risk`), `a29_fence` writer fencing, **AND lazy `bits_used` UPSERT fix** (catches pre-budget bit leakage; lowering `max_bits` below usage freezes positive-bit calls while allowing 0-bit calls).
  - `backend/tests/test_a29_security.py`: 6/6 passed.
  - `backend/tests/test_gateway_fuzz.py`: 6/6 passed (5 seeds × 150 real SQLite ACID ops = 750 ops + restarts + explicit cap-lower test; 0 violations).
  - `experiments/agentdojo_mcp_replay.py` → `docs/agentdojo-mcp-replay.json`: 60/60 adversarial blocked, 20/20 benign allowed, median `2.331 ms`, p95 `3.645 ms`.
  - `docs/a29-{a28,a29,contention,startup,writer-fencing}.json`: 12/12 `a29_fence` blocked; honest regression: 128-child reopen `2.443 → 9.287 ms` (+280.1%) from full SHA-256 chain verification on startup.
  - `frontend/src/OperatorConsole.tsx`: A29 audit verify, proofreading stage confirm, spectral `R0_eff` preset check (`oxlint`: 0 warnings/errors, Vite build: 151ms).
  - `experiments/prod_browser_e2e.py` + `backend/tests/test_prod_browser_e2e.py`: 1 passed (real `uvicorn` + real Headless Google Chrome, `dom_length: 19426`, `root_rendered: true`, `has_firebreak_ui: true`) + `backend.preflight --json --env production` exit 0 (`8 pass, 0 warn, 0 fail`).
  - `paper/generate_figures.py` + `paper/figures/`: `fig1_blasius_pohlhausen.svg`, `fig2_carl_salami_fatigue.svg`.
  - `docs/PEER_REVIEW_REDTEAM.md`: Round 1 `3.0/10` (Weak Reject) → Round 2 `7.5/10` (Accept) → Round 3 **`8.5/10` (Strong Accept)**.
  - Final Wave 6 sweep: **`495 passed in 33.03s` (0 warnings)**, `oxlint`: `0 warnings and 0 errors`, `vite build`: `127ms`.
  - `backend/tests/test_production_e2e.py`: **`7 passed in 6.85s`** (real `uvicorn` Gateway OS subprocess + real `ThreadingHTTPServer` handler OS subprocess + on-disk SQLite WAL, zero `TestClient`, zero mocks; includes live `SIGKILL` crash recovery with `0` extra handler POSTs, 32-way TCP race, policy epoch + MCP rug pull, BL-CBF + Kelly-GRAPA + bit-budget + spectral `base_r0=1.2`, kinetic proofreading reset, auth + malformed HTTP).
  - `experiments/prod_soak_test.py` → `docs/prod-soak.json`: **`200/200` OK** (`0` errors, `0` invariant violations, `20` workers, wall `0.334 s`, throughput **`598.73 req/s`**, `p50=31.500 ms`, `p95=42.971 ms`, `p99=55.728 ms`, `max=60.651 ms`, `audit_verify_ok: true`, `audit_entries: 2` — *honest scope note: 200 concurrent real-TCP read/verify requests, not 200 fresh mutating reserves*).
  - `paper/SEAL_paper.{md,tex}`: updated with `docs/prod-soak.json` + `test_production_e2e.py` results.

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
