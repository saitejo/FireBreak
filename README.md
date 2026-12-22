# Firebreak

A self-hosted, end-to-end security runtime and tool-execution gateway for AI agents.

Firebreak defends the **entire** agent turn lifecycle — from user prompt ingress to untrusted data ingestion, drop-in LLM proxying, crash-safe tool execution, plain-text output leak prevention, quarantined long-term memory, and adaptive Red-Team vs. Blue-Team model updates — with zero multi-GB dependencies and one tamper-evident audit log underneath everything.

## What Firebreak Protects Against

1. **Off-Topic Abuse & Wasted LLM Tokens (`backend/runtime_ingress.py`)**: De-obfuscates hidden tricks (zero-width, Cyrillic homoglyphs, Base64, hex, URL encoding, ROT13, reversed text) and runs a fast pure-Python char+word+structural scope & injection classifier (`p95 ~0.25 ms`, zero `numpy`) to block off-topic requests (e.g., asking a food-delivery agent to write Python) before spending a single upstream LLM token.
2. **Indirect Prompt Injection Without Breaking Real Apps (`backend/dual_channel.py`)**: Separates trusted instructions, user prompts, and untrusted external data (`role: tool`, emails, web pages, RAG chunks). Tracks taint at the **field/handle level** — so an agent can safely read a customer email and write a ticket summary (`data` field) while being deterministically blocked from letting untrusted text steer `recipient`, `url`, `amount`, `sql`, or `command` (`control` fields) or hijack post-taint tools.
3. **1-Line Drop-In LLM & MCP Proxy + Shadow Auto-Discovery (`backend/llm_proxy.py`, `backend/autodiscovery.py`, `backend/mcp_proxy.py`)**: Point `OPENAI_BASE_URL`, `ANTHROPIC_BASE_URL`, or MCP traffic at Firebreak. Shadow mode observes real traffic, infers tool side effects, control/data arguments, compartments, and schema hashes, and queues draft proposals for 1-click operator approval (never silently auto-promoting attacker-influenced rules).
4. **Output Leak, Secret Redaction & Code-Safety Shield (`backend/output_shield.py`)**: Hard-blocks system-prompt extraction (plain, shingled, hidden per-turn canary, Base64, hex, ROT13, reversed), redacts leaked API keys / JWTs / SSNs / Luhn credit cards / private-run values in place (including buffered-then-verified SSE `stream: true` replay), and catches dangerous generated code (`subprocess(..., shell=True)`, `eval`/`exec`, `rm -rf`, raw SQL concatenation).
5. **Pluggable Open-Weight / Neural Model Hook (`backend/external_scorer.py`, `training/train_neural_guard.py`)**: Calls an optional local or remote guardrail model (Ollama, vLLM, Llama-Guard, ONNX, or Python callable) *only* in the narrow uncertainty band, with strict timeouts and circuit breakers. Any ML layer obeys **One-Way Safety**: it can only tighten security, never bypass the deterministic execution ledger.
6. **Quarantined Memory & Self-Immunizing Red-Team Training (`backend/redteam_trainer.py`)**: Untrusted or standing-rule memory writes are signed and quarantined with session provenance until operator approval. Production inner-guard catches automatically feed a regression-gated Red-Team vs. Blue-Team self-play trainer that rejects poisoned updates and supports instant version rollback.
7. **Crash-Safe Tool Execution Ledger & Cryptographic Audit Log (`backend/actions.py`, `backend/merkle.py`, `backend/gateway.py`)**: Atomic workflow budgets, exact-argument grants, compartment isolation, MCP schema-hash pinning, `SIGKILL`-safe recovery, and tamper-evident SHA-256 hash chains with `O(log N)` Merkle inclusion proofs.

---

## Quickstart (Local Evaluation)

Requires Python 3.13 and Node 22.

```sh
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r experiments/requirements.txt pytest ruff
(cd frontend && npm ci && npm run build)
```

### Run the Live End-to-End Demos (Offline, < 2s each)

```sh
# 1. Food-delivery agent: benign order allowed, Python script blocked at 0 tokens, Base64 & prompt leak blocked
.venv/bin/python examples/food_delivery_agent_e2e.py

# 2. Enterprise support agent: shadow auto-discovery -> benign email-to-ticket allowed ->
#    indirect hijack stripped -> memory quarantined -> red-team self-immunization -> Merkle audit verified
.venv/bin/python examples/support_agent_runtime_e2e.py
```

### 1-Line Drop-In Configuration (Python SDK)

```python
from sdk.runtime import openai_dropin_config, anthropic_dropin_config

openai_cfg = openai_dropin_config("http://127.0.0.1:8000", agent_token, profile_id="support", run_id="run_1")
# client = openai.OpenAI(**openai_cfg)

anthropic_cfg = anthropic_dropin_config("http://127.0.0.1:8000", agent_token, profile_id="support", run_id="run_1")
# client = anthropic.Anthropic(**anthropic_cfg)
```

Start the gateway with `FB_MODE=gateway FB_RUNTIME_OS=yes` (works standalone in shadow/enforce mode even before registering `FB_TOOLS`, or combined with registered tool handlers and `/mcp`). When `frontend/dist` is built, the Runtime Operator Console is served directly at `GET /runtime-console` (legacy `GET /console` remains unchanged).

---

## Verification & CI/CD Commands

Every push is verified against the full repository CI/CD checks:

```sh
.venv/bin/ruff check backend sdk experiments examples training verify_release.py eval_benchmark.py --select E,F,W,B --ignore E501,B905
.venv/bin/pytest -q
.venv/bin/python eval_benchmark.py
.venv/bin/python verify_release.py
.venv/bin/python experiments/runtime_end_to_end_bench.py
(cd frontend && npm run lint && npm run build)
.venv/bin/python -m backend.preflight --json --env dev
```

## Key Documents for Engineers & Agents Picking Up This Repo

- **Design Spec:** [docs/superpowers/specs/2026-12-22-dual-channel-agent-os-design.md](docs/superpowers/specs/2026-12-22-dual-channel-agent-os-design.md)
- **Implementation Plan:** [docs/superpowers/plans/2026-12-22-firebreak-end-to-end-platform.md](docs/superpowers/plans/2026-12-22-firebreak-end-to-end-platform.md)
- **Competitor Analysis:** [docs/COMPETITOR_LANDSCAPE_2026.md](docs/COMPETITOR_LANDSCAPE_2026.md)
- **Durable Run Log & Verified Benchmarks:** [docs/RUN_LOG.md](docs/RUN_LOG.md) · [docs/runtime-e2e-bench.json](docs/runtime-e2e-bench.json)
- **Honest Limitations Matrix:** [docs/LIMITATIONS_MATRIX.md](docs/LIMITATIONS_MATRIX.md)
- **Tool Gateway & Deployment:** [docs/TOOLS.md](docs/TOOLS.md) · [docs/RUN_SDK.md](docs/RUN_SDK.md) · [deploy/README.md](deploy/README.md) · [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md)

*(The repository root `Dockerfile`, `railway.json`, and legacy `backend.main` belong to the earlier hackathon submission and remain untouched. Use `deploy/Dockerfile` and `backend.gateway:app` for gateway deployments.)*
