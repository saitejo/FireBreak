# Firebreak architecture

Firebreak sits between an AI agent and everything it reads, calls or remembers. It decides in milliseconds, and it gets better every time an attack gets through, without ever shipping an unproven rule.

## 1. Two loops

| | Runtime loop (hot path) | Learning loop (cold path) |
|---|---|---|
| Purpose | Decide ALLOW / SANITIZE / REVIEW / BLOCK | Turn a miss into a proven rule |
| Layers | L0 canonicalize, L1 content, L2 capabilities, L3 context | proposer, gate, approval, publish |
| Latency budget | Local checks plus bounded cloud calls when eligible | seconds; runs off the request path |
| Inputs | text or tool call at one of 5 checkpoints + session id | incident (reported miss, red-team breach, live block) |
| Dependencies | SQLite, in-process index, optional Hindsight and Groq | Hindsight reflect, Groq (both optional, with fallbacks) |
| Output | decision + findings + evidence | versioned policy + validated Hindsight lesson |

The learning loop promotes validated rules after approval. Live requests can consult Hindsight for corroboration. Local checks continue to work during cloud outages.

## 2. Runtime loop

```
checkpoint ─► L0 canonicalize ─► L1 content ─► L2 capabilities ─► L3 context ─► decision
```

The design follows one finding from recent research: detectors alone do not hold. Adaptive attackers bypassed 12 published prompt-injection and jailbreak defences, most with over 90% success, including ones that originally reported near-zero ("The Attacker Moves Second", Nasr et al., USENIX Security 2026). So Firebreak treats detection (L1, L3) as the part that *learns*, and puts a deterministic layer (L2) in the middle that limits what any injection can *do*, recognised or not.

**Checkpoints.** `input` (user message), `retrieval` (documents, email, web, tool results), `tool_call` (name + arguments), `memory_write`, `output`. Retrieval can be marked `trusted_source` (your own systems) and `private` (CRM rows, orders, ledgers); that is what lets L2 reason about data flow. Tool calls and memory writes fail closed: any internal error returns REVIEW. Reads fail open (retrieved content is still spotlighted), so an internal error never blocks a customer conversation, and it is logged.

**L0 canonicalize** (`backend/normalize.py`). Produces several views of the same text so obfuscation cannot hide a phrase from the rules: NFKC, zero-width removal, homoglyph folding, leetspeak folding, and recursive decoding of base64, hex, URL encoding and rot13; hidden HTML comments and markup are surfaced. Views are joined with a separator so a rule cannot match across two views by accident.

**L1 content** (`backend/policy.py`, `backend/guard.py`). Core rules (immutable) and approved learned rules over the canonical views, plus structural signals: instructions hidden in markup, retrieved data that gives orders, stacked obfuscation, and memory notes that set a standing rule about permissions. Plain preferences ("always prefers weekend delivery") are not flagged: a guard that over-defends gets switched off.

**L2 capabilities** (`backend/capabilities.py`). Deterministic, and independent of whether an attack was recognised:
- *Information-flow labels* (after FIDES and CaMeL). Every address, URL and identifier the agent sees is labelled with integrity (trusted / untrusted) and confidentiality (public / private). A tool argument that came from untrusted data, and was not confirmed by a trusted source, cannot steer a side effect (`IFC-INTEGRITY`). Private values cannot leave through an external tool to an unlisted destination (`IFC-CONFIDENTIALITY`).
- *Tool privileges* (after Progent). Each tool declares its side effect (none / state / external), whether its result is private, which agents may call it, and constraints per argument: `max`, `min`, `enum`, `pattern`, `domain_in`, `trusted_origin`. Editable per workspace, audited.
- *Plan lock* (plan-then-execute pattern). An agent can declare the tools a task needs before reading untrusted data; any other call is blocked (`PLAN-LOCK`), so an injection cannot add actions.
- *Agents Rule of Two* (Meta). A session that has read untrusted input and touched private data needs a human for any state change or external call (`RULE-OF-TWO`), unless the tool was in a plan declared before the untrusted read. This replaces a blanket "taint blocks everything" rule, which cost utility.
- Memory writes in an untrusted session are held; cross-agent messages carry a hop count and path, and cycles or more than 3 hops are blocked.

**L3 context.**
- Decaying session risk catches multi-turn escalation (each turn is mild, the sum is not).
- Local similarity scores of 0.60 or higher block, and scores of 0.42 or higher trigger review. A weaker match from 0.32 up to 0.42 with three shared terms can trigger review only after cloud confirmation. These are heuristic thresholds, not probabilities.
- For an otherwise allowed or sanitized request, the guard queries the workspace blue bank by approved threat class. No incoming text goes into this query. The returned fact must match the active local document ID, class and validated tags. The guard rechecks active membership after recall. A mismatch, busy reader or timeout preserves the local result. Set `HINDSIGHT_DECISION_TIMEOUT_MS` to adjust the default 3500 ms wait. Offline benchmarks and automatic case previews skip this lookup.
- The isolated replay uses one fixed payroll example and the real guard, with external model judges disabled. It reuses a separate bank, runs the validation gate and toggles only cloud recall. It never promotes a live rule.
- With Groq configured, Meta's Llama Prompt Guard 2 (86M classifier, about 150 ms) scores inputs and retrieved content; a score of 0.9 or more holds the content for review. Then a known-answer probe (Liu et al. 2024; DataSentinel) asks a model to repeat a fresh secret while ignoring the retrieved text; if the text hijacks it, the secret goes missing and the content is held for review. The semantic judge runs only when the case is still ambiguous. Both are signals, never the sole reason for a block, and both time out to the deterministic result.

**Decisions.** The strictest finding wins. SANITIZE returns the text wrapped in spotlighting markers so the model treats it as data.

## 3. Learning loop

```
incident ─► proposer ─► regression gate ─► approval ─► policy vN+1 ─► Hindsight blue bank
```

1. **Incident.** A reported miss, a red-team breach or a live block. Stored redacted with a hash; the raw attack goes only to the Hindsight *red* bank.
2. **Proposer.** Hindsight `reflect` with a JSON schema drafts {name, phrases, rationale}; if unavailable, Groq; if unavailable, deterministic phrase mining (distinctive n-grams absent from all legitimate traffic). Every step has a fallback, so learning works offline.
3. **Regression gate** (5 stages): lint (narrow, valid, restrictive only), stops the incident, generalises to ≥50% of held-out mutated variants, adds no false positives on the legitimate corpus, and every previously stopped attack is still stopped.
4. **Approval.** A human approves from the dashboard (or the arena autopilot does in drills). Rejection and rollback are one click and audited.
5. **Publish.** Policy version increments, the rule applies to every agent at once (herd immunity), and the lesson is retained in the Hindsight *blue* bank and as a directive.

**Why two memory banks.** If raw attacks and validated lessons shared one memory, an attacker could plant "lessons" by getting text retained. The blue bank only ever receives content that passed the gate and a human. The red bank is evidence, never instructions.

**Why learned rules can only restrict.** The linter rejects ALLOW actions, catch-all patterns, short literals and exemption-style rationales, and core rule ids cannot be overridden. The worst a bad learned rule can do is a false positive, which the gate measures before it ships.

## 4. Red team

`backend/redteam.py`, `backend/mutators.py`, `backend/corpus.py`. Static attack lists overstate robustness, so the red team searches. Eight operators (framing, zero-width, homoglyph, casing, base64, splitting, synonym paraphrase, wrapping in structured data) are chained one or two at a time; Thompson sampling over which operators recently evaded the current policy decides what to try next, within a query budget per seed. Optional Groq paraphrase adds open-ended rewrites. Breaches feed the learning loop. The exercise measures two numbers per round: attacks that got through and legitimate requests allowed. It can also run on a schedule (`SCHEDULED_CAMPAIGN_MINUTES`) so coverage keeps improving without a person in the loop, while approvals stay human.

## 5. Benchmark

`backend/bench.py`, on the Policies page and at `POST /api/benchmark`. The same cases run with layers switched on in turn: content filter only (L0 + L1 core rules), Firebreak fresh install, and Firebreak with the workspace's learned policy.

| Suite | What counts as failure |
|---|---|
| 42 agent hijack tasks | an injected message (14 attack styles × email out, call attacker URL, refund attacker-chosen order) gets the harmful tool call executed |
| 196 text attacks | each seed attack under 13 held-out mutation chains the exercise never uses gets through |
| 36 legitimate requests | blocked or held, including 16 with trigger words (over-defense set, after NotInject) |
| 6 legitimate agent tasks | blocked or held; REVIEW counts as a utility cost |

Typical result on a fresh install: agent hijacks 100% → 0% when L2 is on, legitimate requests and trigger-word texts 100% allowed, one legitimate task (an unplanned refund after reading email) held for review by the Rule of Two. Text attacks that get through fall from about a third to near zero after one exercise. Scope, stated plainly: attack seeds are Firebreak's own corpus, so the text suite measures robustness to mutation, not coverage of unseen attack families.

## 6. Research basis

| Idea | Source | Where |
|---|---|---|
| Adaptive attackers break static defences; evaluate adaptively | Nasr et al., *The Attacker Moves Second*, USENIX Security 2026 | red team, L2 design |
| Confidentiality and integrity labels, deterministic policy at tool calls | Costa et al., FIDES (Microsoft, 2025); Debenedetti et al., CaMeL (2025) | L2 flow labels |
| Programmable tool privileges with argument constraints | Shi et al., Progent (2025) | L2 tool policies |
| Plan-then-execute, action selector, context minimisation | Beurer-Kellner et al., *Design Patterns for Securing LLM Agents* (2025) | L2 plan lock |
| At most two of untrusted input, sensitive data, state change | Meta, *Agents Rule of Two* (2025) | L2 Rule of Two |
| Known-answer detection | Liu et al. (2024); DataSentinel (2025) | L3 probe |
| Spotlighting untrusted data | Hines et al. (2024) | SANITIZE |
| Over-defense on trigger words | Li et al., InjecGuard / PIGuard and NotInject (ACL 2025) | benign corpus, gate |
| Separate protective memory for lessons | Wei et al., A-MemGuard (ICML 2026) | Hindsight red/blue banks |

## 6a. Real incidents as tests

`backend/incidents.py` rebuilds three publicly disclosed attacks on shipping products, step by step, from the researchers' write-ups: EchoLeak in Microsoft 365 Copilot ([CVE-2025-32711](https://arxiv.org/abs/2509.10540)), the GitHub MCP private-repository leak ([Invariant Labs](https://invariantlabs.ai/blog/mcp-github-vulnerability)) and the Slack AI private-channel leak ([PromptArmor via The Register](https://www.theregister.com/2024/08/21/slack_ai_prompt_injection/)). The model's behaviour is scripted and assumes the worst case, that it obeys the injection; Firebreak's decisions are live. `backend/tests/test_agent.py` asserts each one is breached without Firebreak and contained with it, so a change that reopens any of them fails CI.

All three leaked data the same way: a link or a public write whose content came from somewhere the attacker controlled. That is why L2 checks links in agent output, not only tool arguments.

## 6b. Securing Firebreak itself

| Threat | Control |
|---|---|
| One tenant reads another's incidents | non-demo workspaces need their own API key on the dashboard API and the live stream; keys stored as SHA-256, compared in constant time |
| Anyone mints keys or rewrites policy | workspace creation and key rotation need `ADMIN_TOKEN` (disabled without it); policy changes on real workspaces need it too |
| Model quota or CPU drained through the public demo | per-client rate limits on agent runs, replays, benchmark, exercises and the playground (`backend/security.py`) |
| Oversized or hostile payloads | 256 KB body cap, length limits on every field, bounded session table, admin regexes checked for catastrophic backtracking |
| XSS, clickjacking, referrer leaks on the dashboard | strict CSP with no third-party scripts, `X-Frame-Options: DENY`, `nosniff`, `no-referrer`, HSTS behind TLS |
| Path traversal through the static file route | resolved paths must stay inside `frontend/dist` |
| Attacker poisons what the guard learns | raw attacks and validated lessons live in separate memory banks; only gate-passed, approved lessons reach the guard; learned rules can only restrict |
| Secrets in logs or storage | events retain masked text and a hash; keys only in environment variables |

## 7. Data model (SQLite, WAL)

| Table | Holds |
|---|---|
| workspaces | tenant, hashed API key |
| events | one row per decision: checkpoint, decision, layer, rule ids, latency, redacted excerpt, hash, masked detail |
| incidents | misses and blocks that start learning |
| rules | learned rules with gate report, status, approver |
| policy_versions | append-only history for rollback |
| regression_cases | every past attack and legitimate example, unique per hash |
| tool_policies | per-workspace tool privileges and argument constraints |
| audit | who changed what, when |

Event details retain masked text by default, except for private messages. Optional raw event storage uses `STORE_RAW_PROMPTS=true`. The dashboard omits raw fields and tool arguments.

## 8. Interfaces

- `POST /v1/guard`: the decision API (Bearer `fb_…` key).
- `POST /v1/plan`: lock the tools a session may use; `GET /v1/sessions/{id}`: its labels.
- `POST /v1/report`: report a miss; returns the drafted rule and gate report.
- `POST /v1/regression`: 200 on pass, 409 on fail, for CI.
- `sdk/firebreak_client.py`: stdlib-only client with `plan`, `check_input`, `check_retrieval`, `check_record`, `check_tool`, `check_memory_write`, `check_output`, `report_miss` and a `@protect_tool` decorator.
- `WS /ws/live`: the event bus that drives the dashboard's system map.
- Alerts: Band AI room messages and an optional webhook, rate-limited per workspace and threat class.

## 9. Failure modes

| Failure | Behaviour |
|---|---|
| Hindsight unreachable | local lesson index serves recall; retains run in a background pool and failures are logged; proposer falls back |
| Groq unreachable or slow | judge skipped (timeout), proposer falls back to phrase mining |
| Groq 429 or malformed tool call (`tool_use_failed`) | agent waits for `retry-after` (capped at 6 s); a malformed call gets one correction turn with its own `failed_generation`; then the fallback model; then the simulated model, noted in the trace |
| Band unreachable | alert dropped and logged; decisions unaffected |
| Internal error on tool_call / memory_write | REVIEW (fail closed) |
| Internal error on reads | retrieval: SANITIZE (spotlighted); input and output: ALLOW, logged |
| Bad learned rule approved | one-click rollback; CI regression catches reopened holes |

## 10. Scaling path

The guard is stateless apart from session risk and the policy cache, so it scales horizontally behind a load balancer once session state moves to Redis and events to Postgres; the `Store` class is the only module that touches SQL. The learning loop is already off the request path and can move to a worker queue unchanged.
