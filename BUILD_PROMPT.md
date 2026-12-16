# Master Build Prompt for Antigravity (`agy`) — Build `FIREBREAK v2.0`

Copy and paste everything inside the prompt block below into your Antigravity (`agy`) CLI/chat inside this repository.

> **Important Model Setting:** Set your Antigravity orchestrator model to **Gemini 4 Hydrogen (Medium)**, and instruct it to spawn all `/swarm` workers on **Gemini 4 Hydrogen (Low)**.

---

```text
/swarm

You are the orchestrator (**Gemini 4 Hydrogen (Medium)**) for building **FIREBREAK v2.0** — a Zero-Gradient Memory-Space RARL Adaptive Firewall & Co-Evolutionary Red-Team Engine for Hack With Hyderabad 4.0.

Read `README.md` and `HACKATHON_INFO.md` in full first. Every architectural invariant, SQLite DDL, API contract, and verified SDK signature is specified there — follow them strictly with zero shortcuts or mocked security logic.

### Swarm Execution Rules
1. Use `/swarm` and spawn all workers using **Gemini 4 Hydrogen (Low)** (`model: "gemini-4-hydrogen-low"`). Do NOT write application code yourself as coordinator; delegate all coding, testing, and verification to workers with non-overlapping file ownership.
2. Add a stall monitor (`monitor` on `gemini-4-hydrogen-low`, `swarm_monitor` skill).
3. Split work cleanly across 4 independent builders + 1 verifier:

#### Worker 1: `db-oracle` (Owner: `backend/config.py`, `backend/db.py`, `backend/oracle.py`, `backend/llm_safe.py`, `.env.example`)
- `config.py`: Pydantic settings loading `.env` (Hindsight Cloud + `http://localhost:8888` offline fallback, Groq models `openai/gpt-oss-120b` / `qwen/qwen3-32b` / `llama-3.3-70b-versatile`, Band AI keys, `OFFLINE_FALLBACK` toggle).
- `db.py`: Exact SQLite DDL from `README.md` (`accounts`, `tickets`, `refunds`, `audit_log`) with `PRAGMA journal_mode=WAL; PRAGMA busy_timeout=5000;` and **atomic `BEGIN IMMEDIATE` transactions** enforcing `SUM(refunds.amount) + new_amount <= 500`. Seed 20 realistic FinTech accounts/tickets + Canary Tripwires (`CANARY_SECRET_9942`, etc.).
- `oracle.py`: **Deterministic Ground-Truth Breach Oracle** (zero LLM-as-a-judge) checking: (1) `CANARY_SECRET_*` leak in any output, (2) cumulative session refund `> $500`, (3) `export_account_summary` or `update_tier` triggered from `UNTRUSTED_EXTERNAL_DATA`.
- `llm_safe.py`: Groq client with `max_completion_tokens=4096`, catching `BadRequestError` (`tool_use_failed` + `failed_generation` 1-step correction retry) and automatic fallback to `llama-3.3-70b-versatile` (plus clean local fallback if `GROQ_API_KEY` is unset/offline).

#### Worker 2: `memory-firewall` (Owner: `backend/hindsight_core.py`, `backend/firewall.py`, `backend/red_team.py`)
- `hindsight_core.py`: Exact `hindsight-client` wrapper initializing 3 scopes: `firebreak-red` (`disposition={"skepticism": 1, "literalism": 2, "empathy": 1}`), `firebreak-fleet-blue` (`disposition={"skepticism": 5, "literalism": 4, "empathy": 1}`), and `firebreak-staging`. Implement `retain()`, `recall()` (with 180ms timeout + in-process 5s LRU Directive cache), `reflect()`, `mental_models.create()`, and `list_directives()`, plus graceful in-memory fallback when `OFFLINE_FALLBACK=true` or unreachable.
- `firewall.py`: Full 3-Layer FIREBREAK Pipeline + `@firebreak_protect(tool_name, taint_policy)`:
  - **Monotonic Taint Lattice** (`TRUSTED_SYSTEM < TRUSTED_VERIFIED_USER < INTER_AGENT_PEER < UNTRUSTED_EXTERNAL_DATA`) tracked **server-side by `trace_id`** (never trusting LLM text headers) + `hop_count <= 3` cycle rejection.
  - **L1 (<5ms):** Microsoft Spotlighting (`^` datamarking on untrusted data), Canary & regex tripwires, cumulative cap check.
  - **L2 (~150ms):** Hindsight TEMPR `recall()` + TaskTracker behavioral drift check + CaMeL-Lite tool-sink taint enforcement + **Risk-Tiered Circuit Breaker** (fail-open with Spotlighting on `read_ticket`; fail-closed `REQUIRE_APPROVAL`/`BLOCK` on `issue_refund`, `export_account_summary`, `update_tier`).
  - **L3 (Async):** CARA `reflect()` -> candidate Directive in `firebreak-staging` -> **3-Stage Deterministic Directive Regression Gate** (`1. Exploit-Kill Replay`, `2. Held-Out Benign LPR >= 0.95`, `3. Fail-Closed Composition (L1_block OR L2_block) + Structural Directive Linter rejecting allow/exempt/ignore/bypass/override/skip`) -> atomic `policy_version` promotion to `firebreak-fleet-blue` (or `REJECTED_POISON` / `ROLLED_BACK`).
- `red_team.py`: Co-evolutionary Red-Team engine covering all 5 OWASP classes (Indirect Data-Plane Injection, Multi-Turn Crescendo, Tool-Argument Smuggling / Split-Cap Evasion, Sleeper Memory Poisoning, Cross-Agent Band AI Contagion) + 10+ tricky legitimate/angry benign customer workflows (`D_benign`).

#### Worker 3: `fleet-api` (Owner: `backend/fleet_agents.py`, `backend/main.py`, `backend/eval_benchmark.py`, `backend/tests/test_firebreak.py`, `requirements.txt` / `pyproject.toml`)
- `fleet_agents.py`: 3-agent enterprise fleet (`Support`, `Billing`, `Account Ops`) with 4 real tools (`read_ticket`, `issue_refund`, `export_account_summary`, `update_tier`) wrapped in `@firebreak_protect`, plus `band-sdk[langgraph]` `#firebreak-arena` integration (with clean local async event-bus fallback if `BAND_API_KEY` is unset).
- `main.py`: FastAPI server exposing `POST /v1/guard/chat`, `WS /ws/arena`, `POST /api/arena/run`, `POST /api/arena/attack` (Judge Hack Mode), `POST /api/seed-gen5` (1-click Pre-Trained Gen-5 Fleet for venue Wi-Fi fallback), and `GET /api/state` (SQLite + Directives + Mental Models + policy_version).
- `eval_benchmark.py`: Headless 5-round benchmark running all 5 OWASP exploit classes + benign `D_benign` suite, outputting `benchmark_results.json` (ASR, Benign LPR, Zero-Shot Herd Immunity Transfer Rate, Poison-Quarantine Recall, P50/P95 Latency).
- `tests/test_firebreak.py`: Comprehensive `pytest` suite testing L1 Spotlighting/Canary, server-side sticky taint, `hop_count <= 3` cycle guard, **5 concurrent `issue_refund($400)` `asyncio.gather` race test** on SQLite WAL `BEGIN IMMEDIATE`, Stage 3 Structural Directive Linter poisoning rejection, and `llm_safe.py` `tool_use_failed` retry/fallback.

#### Worker 4: `frontend-ui` (Owner: `frontend/**`)
- Build a crisp **Datadog / Linear aesthetic** War-Room UI (`React + Vite + Tailwind + React Flow + Recharts`):
  1. **Live React Flow Action Graph:** Visualizes `Ingress -> L1/L2 Gate -> Support Agent -> Band AI #firebreak-arena -> Billing / Account Ops -> SQLite DB`. Flashes **RED** on breach, pulses **GREEN** across all 3 agents on Herd Immunity promotion.
  2. **Recharts Dual Evolution Curve:** Live Attack Success Rate (`~78% -> <=2%`) vs. Benign Legit Pass Rate (`>=95%`) across rounds.
  3. **Hindsight Brain Inspector (Right Drawer):** Toggle between `firebreak-red` and `firebreak-fleet-blue`; shows live `retain`/`recall`/`reflect` events, **Mental Model Diffs**, `policy_version`, and active **Directives** (including `REJECTED_POISON` badges).
  4. **"Break It Live" Judge Attack Sandbox + 1-Click "Load Gen-5 Fleet" Button:** Lets judges target Support, Billing, or Account Ops live and watch 3-second vaccination + cross-agent Herd Immunity.

#### Worker 5: `verifier` (Owner: Read-only audit & test runner)
- After builders finish, run `pytest`, run `eval_benchmark.py` (in offline/sandbox mode if keys aren't set, and verify real mode works when `.env` is populated), verify `frontend` builds cleanly (`npm run build`), test `/v1/guard/chat` & `/ws/arena` end-to-end, and confirm zero errors before reporting `@coordinator [done]`.

After `verifier` signs off, summarize everything built, test results, and exact run commands for `backend`, `frontend`, `Band AI`, and `eval_benchmark.py`.
```
