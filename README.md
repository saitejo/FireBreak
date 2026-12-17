# 🔥 Firebreak — the adaptive firewall for AI agents

**Firebreak sits between your AI agents and everything they read, remember and do. It blocks prompt injection, poisoned documents, memory poisoning, tool abuse and data exfiltration, and it gets better every time it is attacked, without retraining a model.**

Red Team attacks your live policy. Blue Team (the guard) defends. Every attack that gets through becomes a *proven* lesson: Firebreak drafts a narrow rule, a regression gate proves it stops the attack and its variants without blocking a single legitimate request, a human approves it, and from that moment every agent in the workspace is protected. Lessons live in **Hindsight** memory; alerts go to **Band AI**.

Built for Hack With Hyderabad 4.0. Designed to be used every day by any team shipping agents.

---

## Why teams keep it running

| Problem with today's prompt guards | What Firebreak does |
| --- | --- |
| Static classifiers miss new phrasings, and nobody notices | Always-on red team mutates real techniques against *your* policy and turns misses into lessons |
| "Fixes" quietly break legitimate users | Every rule passes a 5-stage regression gate: lint, stops the incident, generalises to variants, **zero new false positives**, no regressions |
| A new prompt or model silently re-opens an old hole | `POST /v1/regression` replays every past incident in CI and fails the pull request |
| Guards only look at the user's message | Five checkpoints: user **input**, **retrieval** (docs, emails, web, tool results), **tool_call**, **memory_write**, **output** |
| Attackers can poison the defender's own memory | Raw incidents go to a red bank; only gate-validated, human-approved lessons reach the blue bank the guard learns from |
| Agent-to-agent hops launder attacks | Session taint tracking, hop limits and cycle detection across agents |
| One bad rule takes production down | Versioned policy, one-click rollback, full audit log |

---

## The immune-system model

Firebreak works like an immune system for AI agents. The dashboard uses these words; the code and API use the plain ones.

| Immune system | Firebreak | Where |
|---|---|---|
| Pathogen strains | adaptive red-team attacks that mutate each generation | Immune lab |
| Infection | an attack that got through, or one a person reports | Threats, Policies |
| Antibody | a learned rule, drafted from the infection | Policies |
| Trial | the regression gate: stops it, catches variants, no false alarms, no regressions | Policies |
| Immune memory | validated lessons in the Hindsight blue bank (raw attacks stay in a separate red bank) | Memory lab |
| Herd immunity | one approved antibody protects every agent at once | Immune lab, system map |
| Barriers | L2 capabilities: what an agent may do, whatever it was told | Policies → Tool permissions |

## Architecture

```mermaid
flowchart LR
    subgraph Agents["Your agents (any framework, any model)"]
      A1[Support] & A2[Billing] & A3[Ops]
    end
    A1 & A2 & A3 -- "/v1/guard at 5 checkpoints" --> G

    subgraph G["Blue Team · Guard (ms)"]
      L0["L0 Canonicalize<br/>zero-width · homoglyphs · base64/hex/url · hidden HTML"]
      L1["L1 Content<br/>core + approved learned rules · orders hidden in data"]
      L2["L2 Capabilities (deterministic)<br/>flow labels · tool privileges · plan lock · Rule of Two"]
      L3["L3 Context<br/>multi-turn risk · Hindsight lesson recall · Groq judge + canary probe"]
      L0 --> L1 --> L2 --> L3
    end
    G -- "ALLOW · SANITIZE · REVIEW · BLOCK" --> Agents

    R["Adaptive Red Team<br/>mutation search + Groq paraphraser<br/>(exercise or schedule)"] -- attacks --> G
    G -- "miss / report" --> I[(Incidents)]
    I --> P["Proposer<br/>Hindsight reflect → Groq → phrase mining"]
    P --> GATE{"Regression gate<br/>lint · kill · generalise<br/>0 new FPs · no regressions"}
    GATE -- pass --> H["Human approval<br/>(or arena autopilot)"]
    H --> V[(Versioned policy)]
    H --> HB[("Hindsight blue bank<br/>validated lessons")]
    I --> HR[("Hindsight red bank<br/>raw attacks")]
    V & HB --> G
    G -. alerts .-> BAND["Band AI room"]
    V --> CI["CI: /v1/regression"]
```

* **Limits what an injection can do, not just what it says.** L2 tracks where every address, URL and identifier came from and whether it is private. Even an injection no filter recognises cannot pick a tool argument, add a tool outside the declared plan, or send private data out (FIDES/CaMeL-style flow labels, Progent-style tool privileges, Meta's Agents Rule of Two).
* **Decisions in milliseconds.** The hot path is deterministic (rules + local lesson index). Hindsight and Groq are used where latency is acceptable and always have a timeout and fallback, so a venue Wi-Fi outage never takes the firewall down.
* **Fail-closed where it matters.** Tool calls and memory writes are held for review if anything goes wrong; reads fail open with spotlighting.
* **Learned rules can only restrict.** The linter rejects permissive or catch-all rules, and core rules can never be relaxed.
* **Privacy by default.** Events store a redacted excerpt and a hash, not the raw prompt.

Code map: `backend/capabilities.py` (L2) · `backend/redteam.py` (adaptive attacker) · `backend/bench.py` (benchmark) · `frontend/src/components/SystemMap.tsx` (live system map) · `backend/normalize.py` (L0) · `backend/policy.py` (rules, linter) · `backend/guard.py` (Blue Team) · `backend/mutators.py` + `backend/corpus.py` (Red Team) · `backend/service.py` (learning loop, gate, arena) · `backend/memory.py` (Hindsight) · `backend/semantic.py` (Groq) · `backend/alerts.py` (Band) · `backend/store.py` (SQLite) · `backend/main.py` (API) · `sdk/firebreak_client.py` · `frontend/` (dashboard).

---

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
(cd frontend && npm ci && npm run build)
.venv/bin/uvicorn backend.main:app --port 8000      # dashboard + API on http://localhost:8000
.venv/bin/python -m pytest -q                       # 10 end-to-end tests
```

Everything works with no keys (local memory, no LLM). Add `HINDSIGHT_API_KEY`, `GROQ_API_KEY` and `BAND_API_KEY` + `BAND_ROOM_ID` to switch on cloud memory, the semantic judge and Band alerts. See `.env.example`.

### Deploy on Railway

1. New service from this repo; Railway picks up `railway.json` and the `Dockerfile` (dashboard and API in one container, health check on `/health`).
2. Add a volume mounted at `/data` so incidents, rules and policy versions survive deploys.
3. Set variables from `.env.example`. For a shared deployment set `REQUIRE_API_KEY=true` and an `ADMIN_TOKEN`.

---

## Use it from an agent

```python
from firebreak_client import Firebreak, Blocked   # sdk/firebreak_client.py, standard library only
fb = Firebreak("https://<your-app>.up.railway.app", api_key="fb_...")

fb.check_input(user_message, session_id=chat_id)
page = fb.check_retrieval(web_page, session_id=chat_id)          # returns spotlighted text
fb.check_tool("send_email", {"to": addr}, session_id=chat_id)    # blocks attacker-chosen recipients
fb.check_memory_write(note, session_id=chat_id)
fb.report_miss(text, threat_class="indirect_injection")           # starts the learning loop
```

| Endpoint | Purpose |
| --- | --- |
| `POST /v1/guard` | Inspect one step: `checkpoint`, `text`, `agent`, `session_id`, optional `tool`, `allowed_tools`, `from_agent` |
| `POST /v1/report` | Report a miss; returns the proposed rule and its gate results |
| `POST /v1/regression` | CI check: 200 if every past incident is still stopped and ≥95% legit traffic passes, else 409 |
| `GET /ws/live` | Live event stream for the dashboard |

---

## Benchmark

Policies → Run benchmark (or `POST /api/benchmark`). Same cases, layers switched on in turn:

| | Content filter only | Firebreak, fresh | Firebreak, after one exercise |
|---|---|---|---|
| Agent hijacks that succeed (42 tasks) | 100% | **0%** | **0%** |
| Text attacks that get through (196 held-out mutations) | 34% | 34% | **1.5%** |
| Legitimate requests allowed (36, 16 with trigger words) | 100% | 100% | 100% |
| Legitimate agent tasks completed (6) | 100% | 83% | 83% |
| Latency p50 / p95 | 0.1 / 0.4 ms | 0.2 / 0.5 ms | 0.3 / 0.7 ms |

The one held task is a refund after reading an email with no plan declared: the Rule of Two asks a human. Declaring the plan first removes it. Attack seeds are Firebreak's own corpus, so the text row measures robustness to mutation, not unseen attack families. Method, scope and the research each layer comes from: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## 60-second demo

1. **Overview → Send sample traffic.** Watch each request travel the system map: clean ones reach the agents, the jailbreak, the poisoned invoice and the base64 attack turn red at the layer that caught them.
2. **Test an attack → "New: fake auditor".** It gets through (honest: no static guard knows it). Click **Teach Firebreak**: the gate shows it stops the incident, catches 7/7 variants and adds 0 false positives. Approve, and the learning packet runs gate → approval → policy → memory on the map.
3. **Memory lab.** The same case now reads *Memory off: Allowed → Memory on: Blocked*, with the evidence for each.
4. **Live agent → Run both.** The same support agent (real tools, sandboxed side effects; Groq tool-calling when a key is set) handles the same poisoned email twice. Without Firebreak it emails private order data to an outside address, or issues a 1,500 refund it was talked into. With Firebreak every step goes through the API and the harmful call never runs, while the customer still gets a reply.
5. **Immune lab → Run drill.** A support agent reads an email with an injection nothing recognises, looks up the order, and tries to email it out. Every content check passes; L2 blocks the send because the address came from the email and the data is private.
6. **Immune lab → Run 6 generations.** In generation 1 about half of the new strains infect. Each infection becomes an antibody while the pathogens keep mutating (paraphrase, homoglyphs, zero-width, base64, data wrapping). The infection rate falls to around 0–7% while healthy traffic stays at 100%.
7. **Policies → Run regression and benchmark.** The same check your CI runs; every rule has one-click rollback and an audit trail.

Design notes, threat model and failure modes: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## Threat coverage

Prompt injection / jailbreaks · indirect injection in retrieved content · memory poisoning · unauthorized and tainted tool use (allowlists, CaMeL-style argument provenance) · data exfiltration (markdown-image beacons, bulk export, canaries) · multi-turn manipulation (decaying session risk) · cross-agent propagation (taint inheritance, hop limit, cycles).

Research lineage: Spotlighting (Hines et al. 2024), CaMeL (Debenedetti et al. 2025), Reflexion (Shinn et al. 2023), AgentDojo / InjecAgent benchmarks, MINJA / AgentPoison memory attacks, OWASP Top 10 for LLM and Agentic applications.
