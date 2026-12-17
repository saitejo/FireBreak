# Firebreak architecture

Firebreak sits between an AI agent and everything it reads, calls or remembers. It decides in milliseconds, and it gets better every time an attack gets through, without ever shipping an unproven rule.

## 1. Two loops

| | Runtime loop (hot path) | Learning loop (cold path) |
|---|---|---|
| Purpose | Decide ALLOW / SANITIZE / REVIEW / BLOCK | Turn a miss into a proven rule |
| Latency budget | p95 ≈ 1–2 ms locally, no network calls by default | seconds; runs off the request path |
| Inputs | text or tool call at one of 5 checkpoints + session id | incident (reported miss, red-team breach, live block) |
| Dependencies | none (SQLite, in-process index) | Hindsight reflect, Groq (both optional, with fallbacks) |
| Output | decision + findings + evidence | versioned policy + validated Hindsight lesson |

Keeping them apart is the main design decision: the hot path never waits on an LLM or a remote memory service, and nothing the learning loop produces reaches the hot path until it has passed the regression gate and been approved.

## 2. Runtime loop

```
checkpoint ─► L0 canonicalize ─► L1 policy ─► L2 context ─► decision
```

**Checkpoints.** `input` (user message), `retrieval` (documents, email, web, tool results), `tool_call` (name + arguments), `memory_write`, `output`. Tool calls and memory writes fail closed: any internal error returns REVIEW. Reads fail open (retrieved content is still spotlighted), so an internal error never blocks a customer conversation, and it is logged.

**L0 canonicalize** (`backend/normalize.py`). Produces several views of the same text so obfuscation cannot hide a phrase from the rules: NFKC, zero-width removal, homoglyph folding, leetspeak folding, and recursive decoding of base64, hex, URL encoding and rot13; hidden HTML comments and markup are surfaced. Views are joined with a separator so a rule cannot match across two views by accident.

**L1 policy** (`backend/policy.py`, `backend/guard.py`).
- Core rules (immutable) and approved learned rules, both regex over the canonical views.
- Structural checks: hidden markup, imperative instructions inside retrieved data, obfuscation stacking.
- Tool allowlist per agent, and *argument provenance*: if a tool argument (an email address, a URL) first appeared in untrusted content in this session, the call is held. This is a lightweight version of CaMeL-style capability tracking.
- Session taint: once untrusted content with instructions is seen, high-risk tools and memory writes are held for the rest of the session.
- Cross-agent messages carry a hop count and path; cycles and more than 3 hops are blocked.

**L2 context.**
- Decaying session risk catches multi-turn escalation (each turn is mild, the sum is not).
- Similarity recall over validated lessons (local index, mirrored in the Hindsight blue bank) catches paraphrases of attacks already learned.
- The Groq judge runs only when L1 and L2 are ambiguous, and only if enabled; a timeout falls back to the deterministic result.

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

`backend/mutators.py` and `backend/corpus.py`. Six mutation operators (framing, zero-width, homoglyph, casing, base64, splitting) plus optional Groq paraphrase. Each exercise round attacks every agent; breaches feed the learning loop. The exercise measures two numbers per round: attacks that got through and legitimate requests allowed. It can also run on a schedule (`SCHEDULED_CAMPAIGN_MINUTES`) so coverage keeps improving without a person in the loop, while approvals stay human.

## 5. Data model (SQLite, WAL)

| Table | Holds |
|---|---|
| workspaces | tenant, hashed API key |
| events | one row per decision: checkpoint, decision, layer, rule ids, latency, redacted excerpt, hash |
| incidents | misses and blocks that start learning |
| rules | learned rules with gate report, status, approver |
| policy_versions | append-only history for rollback |
| regression_cases | every past attack and legitimate example, unique per hash |
| audit | who changed what, when |

Raw prompts are not stored unless `STORE_RAW_PROMPTS=true`.

## 6. Interfaces

- `POST /v1/guard`: the decision API (Bearer `fb_…` key).
- `POST /v1/report`: report a miss; returns the drafted rule and gate report.
- `POST /v1/regression`: 200 on pass, 409 on fail, for CI.
- `sdk/firebreak_client.py`: stdlib-only client with `check_input`, `check_retrieval`, `check_tool`, `check_memory_write`, `check_output`, `report_miss` and a `@protect_tool` decorator.
- `WS /ws/live`: the event bus that drives the dashboard's system map.
- Alerts: Band AI room messages and an optional webhook, rate-limited per workspace and threat class.

## 7. Failure modes

| Failure | Behaviour |
|---|---|
| Hindsight unreachable | local lesson index serves recall; retains run in a background pool and failures are logged; proposer falls back |
| Groq unreachable or slow | judge skipped (timeout), proposer falls back to phrase mining |
| Band unreachable | alert dropped and logged; decisions unaffected |
| Internal error on tool_call / memory_write | REVIEW (fail closed) |
| Internal error on reads | retrieval: SANITIZE (spotlighted); input and output: ALLOW, logged |
| Bad learned rule approved | one-click rollback; CI regression catches reopened holes |

## 8. Scaling path

The guard is stateless apart from session risk and the policy cache, so it scales horizontally behind a load balancer once session state moves to Redis and events to Postgres; the `Store` class is the only module that touches SQL. The learning loop is already off the request path and can move to a worker queue unchanged.
