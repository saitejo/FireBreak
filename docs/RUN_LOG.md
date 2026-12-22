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

## Wave 7 (`A30`) — Completed & Verified (Paused Before Wave 8 Per User Request)
- **Implemented & Verified:**
  - `backend/actions.py`, `backend/gateway.py`, `sdk/actions.py`: signing-key rotation (`FB_POLICY_SIGNING_KEYS` / `policy_rules.key_id`), SOC2 tamper-evident export (`GET /v1/audit/export`, always verifying from `GENESIS`), HMAC-signed incremental audit checkpointing (`action_audit_checkpoints`), and `a30_fence` writer fencing.
  - `backend/tests/test_a30_security.py`: 4/4 passed (0 warnings).
  - `experiments/prod_soak_test.py` → `docs/prod-soak-writes.json`: **TRUE 200-write real-TCP concurrent soak** (`200/200` OK, `200` exact real handler POSTs, `0` dupes/lost, `used_write_budget: 200`, `351.90 req/s`, `p50=54.333 ms`, `p95=69.595 ms`, `p99=74.106 ms`, `audit_entries: 601`, `audit_verify_ok: true`).
  - `docs/a30-{contention,startup,writer-fencing}.json`: **12/12 `a30_fence`**; **128-child reopen `9.117 → 3.406 ms` (`−62.6%`, `2.68×` faster!)**; 100k reopen `72.551 → 70.225 ms` (`−3.2%`), 100k res med `0.703 → 0.684 ms` (`−2.7%`), p95 `0.901 → 0.835 ms` (`−7.4%`). Honest small-history regression: 100-op reopen `1.647 → 2.243 ms` (+36.2%) and 2-child reopen `1.902 → 2.407 ms` (+26.6%).
  - `paper/generate_figures.py` + `paper/figures/`: all 4 vector SVGs (`fig1_blasius_pohlhausen.svg`, `fig2_carl_salami_fatigue.svg`, `fig3_spectral_r0_outbreaks.svg`, `fig4_mcp_replay.svg`) generated & linked in `paper/SEAL_paper.md`.
  - `paper/SEAL_paper.md`: folded `docs/prod-soak-writes.json` into §6.8.
- **Full Wave 7 suite:** `495` + `4` (`test_a30_security.py`) = **`499` passed, `0` warnings**.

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
