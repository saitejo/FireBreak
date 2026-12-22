# Engineering checkpoint · 22 December 2026

**Authorized scope.** Local `codex/firebreak-agent-security` only. Original baseline `4c91126`. The submitted deployment and its root Dockerfile and railway.json are unchanged. No remote publication, live payments or external outreach. Continue on the next available scheduled local run after an interruption or usage reset, until explicitly stopped. Do not overlap an active iteration.

**Priority.** Continue the general security architecture. Defer website changes. The local 30-minute heartbeat resumes on the first available run when Codex, this machine and account quota are available. Never purchase capacity or bypass limits. The 1,000× threshold applies separately to each measured metric. No system-wide multiplier has been established.

## Current architecture

- A6 `798d99e` introduced exact tool grants. A7 `3cbdf2e` and A8 `ca9f751` bind external sends to the private-read history of cooperating agents. A9 `e1ceada` holds uncertain mutations. A10 `fe5001d` verifies handler receipts. A11 `f95a2ed` stops future work across a run. A12 `672b38e` separates payment and tool identities. A13 `61fa736` preserves verified completion across late timeouts.
- A14 `2240ee3` introduced immutable shared budgets. A15 `1c9ceb1` accounts for batch units. A16 `8d8582a` adds transactionally maintained totals checked on startup. A17 `dbd3312` independently counts explicit batch members on configured tools. [Architecture and proofs](ARCHITECTURE.md) · [comparison rules and results](../ARCHITECTURE_COMPARISONS.md) · [workflow SDK](RUN_SDK.md).
- Use `FB_REQUIRE_RUN_BUDGET=yes` for mandatory budgets. The issuer owns context identity, argument scope, unit definitions and tool classification with the operator. The handler must enforce the real effect. A grant for one list cannot constrain unknown downstream expansion. Changing contexts between unrelated run IDs defeats history-based controls. Stops cannot recall admitted work.
- The optional refund adapter retains A1–A5 conservation and recovery rules. Its ledger is separate and independent of general tool stops. Never grant a single untrusted context both sets of credentials.

## Evidence and business

- A17 passed 289 Python tests and Python lint. A16 passed the existing two-service Chrome release checks and a fresh [15,000-event comparison](DIFFERENTIAL.md) against the independent policy model. Build and frontend lint passed before the architecture-only direction. A pytest-asyncio fixture-scope deprecation warning remains.
- [Benchmarks](budget-scaling.json) measured a 13.51× median reservation improvement at 100,000 operations with higher restart cost. [Independent model](EXPOSURE_ORACLE.md) found no cap violations under its shared policy on 1,296 traces. [Review queue study](REVIEW_QUEUE.md) rejected earliest-deadline-first as a general improvement. [Reproduction](SETUP_NOTES.md).
- [Research register](research-index.json) contains 73 discovery records, with seven passage reviews and one abstract-only review documented separately. Ranking and text models remain offline. [Investor brief](INVESTOR.md) and [pilot assessment](PILOT.md) describe hypotheses. The proposed price still needs evidence of buyer value against internal engineering. There is no outside security validation, real provider test, customer revenue or valuation evidence.
- The public site, sales inbox and setup tools remain separate. Docker was unavailable on this host. No remote CI, deployment, outreach or payment was performed.

## Next architecture iteration

Prioritize delegated workflows that legitimately require multiple run IDs. Compare against A17 with same-run and separate-run controls. Start with a trusted issuer assigning a stable shared parent budget and privacy history before any child grants. A child must never expand parent authority, clear prior private history, revive a stopped parent, or reuse an approval across different grants. Measure false denials from unrelated sibling actions, startup and contention costs. Register the precise contract before measuring. Preserve unlinked runs for independent contexts and explicitly document that the gateway cannot discover unreported context transfers. Continue to use independent workers for the oracle, adversarially timed defensive regression tests and comparison review when available.
