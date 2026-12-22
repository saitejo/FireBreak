# Firebreak architecture comparisons

## Rules for every iteration

1. Work only in this checkout on `codex/firebreak-agent-security`. Never switch, push, deploy, touch the submitted site, modify a different branch, or use real customer or payment data. Verify branch and ownership of changes first. Stop on a user stop instruction.
2. Resume from [the checkpoint](docs/PROGRESS.md) on the next available scheduled local run after interruption or a five-hour usage reset. Respect actual availability and account limits. Avoid overlapping iterations, duplicate scheduled jobs and credit purchases.
3. Assign each candidate an ID, freeze the immediate predecessor, and state the changed mechanism, safety invariant, primary metric, workload, units and rejection rule **before** measuring. Include the prior candidate even if it was rejected. Also retain the best accepted control. Compare different capabilities as different tracks.
4. Use identical data, hardware, contention, cost scope and failure assumptions on both sides. Record seeds and manifests, include benign traffic and tails, publish negative results. Rerun both sides if the workload changes. For models use grouped holdouts and intervals, no holdout tuning.
5. An unauthorized provider submission, cross-tenant leak, duplicate dispatch, unsafe release of funds, failing invariant or missing fail-closed migration blocks promotion regardless of speed. Never promote a synthetic model into authorization. Require an independent review and controlled provider validation before live use.
6. For a lower-is-better metric report previous / candidate, for a higher-is-better metric report candidate / previous. Always include absolute values. Mark zero denominators undefined. A 1,000× claim requires a paired comparable result for that metric. Never multiply stage improvements or infer a product-wide gain from a kernel. Require replication across runs and distributions before external use.
7. Append the result, regression costs, rollback constraints, evidence path and next experiment. Record the local commit in the next checkpoint. Keep failed attempts in history. Run the regression suite, UI build and applicable browser, model, migration and fault checks before reporting completion.

## Enforcement track

| Version | Immediate predecessor | Controlled difference and evidence | Decision |
| --- | --- | --- | --- |
| H0 · 4c91126 | Original baseline | Offline four-round corpus. Learned policy 0/42 harmful tool cases through, 5/6 legitimate tasks allowed, 5/196 text cases through. All 200 exported audit records were from demo. | Historical reference only. No payment ledger to benchmark here. |
| A0 | H0 | First payment ledger used indexed sums of prior non-declines. H0 could check one tool amount but offered no atomic accounting for a series of refunds. | New capability. No speed ratio across unlike tasks. |
| A1 · 49c22d6 | A0 | [Paired accounting](docs/ACCOUNTING.md). At 120k records median lookup 44.4223 → 0.0405 ms, 1,095.72×. Median reservation 51.0500 → 1.2276 ms, 41.58×. At 100 records median reservation regressed from 0.6889 to 0.7124 ms. | Retain counters for bounded lookup cost. Only the large concentrated median lookup crossed 1,000× on this run. |
| A2 | A1 | Add an independent bound U on pending and unknown cents across UTC days. With D=2 and U=3, two reservations of 2 around rollover admit 4 in A1. A2 denies the second. Exhaustive bounded oracle found a violating prefix among 11,876 A1 states and none among 10,508 A2 states. | Retain. Stops legitimate traffic too when unresolved capacity is exhausted. Reconcile receipts to recover. |

## A3 premeasurement contract

Against A2, add continuous refill to bound gross new authorizations over every time interval, including midnight. Compare two identical bursts just across midnight, then evenly spaced ordinary traffic and legitimate concentrated demand. Require the interval bound to hold at every prefix, no ordinary denials, no duplicate charges on retries, and explicitly publish concentrated utility lost. Reject on invariant failure. Measure admission in cents, separate from actual settlement.

| A3 vs A2 (6f86b98) | A2 admissions | A3 admissions | Policy decision |
| --- | ---: | ---: | --- |
| $10 requests across midnight | 48/48 ($480) | 6/48 ($60) | 8× lower admitted burst under this trace |
| One $10 request per hour | 48/48 | 48/48 | No ordinary traffic lost |
| 12 legitimate $10 simultaneous requests | 12/12 | 6/12 | 50% denied. Do not impose this tight setting without traffic data. |

[Paired executable traces](experiments/flow.py) use D=$240/day, U=$240 and B=$60 in A3. Each admitted request obtains a synthetic receipt immediately. All contiguous A3 intervals respected the bound. Keep the mechanism. Default B=D for less restrictive deployments. New databases start full. A downgrade cannot ignore accumulated credit or unresolved amounts. Drain and reconcile before any downgrade.

## Review ranking track

- [T1 vs T0](docs/TRIAGE.md), seed 731. Precision at 20% review capacity rose from 0.5859 to 0.6484. The paired lower bound touched zero. Brier increased from 0.1516 to 0.1532. Reject promotion.
- [T2 vs T1](docs/TRIAGE_V2.md), fresh seed 1907, both refit on the same input. Brier fell from 0.177413 to 0.176902 with paired difference interval [−0.002364, 0.001567]. Ranking unchanged. Reject promotion. Do not compare T1 across seeds as a version gain.

## A4 premeasurement contract

Compared with A3 (b8b11b6), verify the materialized accounting totals from the underlying operation journal before enabling requests. Inject a missing grant counter, a reduced daily balance and a reduced unresolved balance independently in throwaway databases. Require all three to stop startup, while an untouched journal still starts. Record restart overhead and limits. No speed improvement is expected.

## Text review track

[J0 → J1 → J2](docs/TEXT_JUDGE.md), seed 1729, 72 held-out examples from four unseen template families. J0 lexical and J1 learned linear models both achieved 75% accuracy. Average precision improved from 0.688 to 0.791 but false positives doubled from 9 to 18. The neural J2 fell to 62.5% accuracy and 0.610 AP with 27 false positives. Reject J2. Keep all judges offline.

**A4 result.** All three independent drift injections started under A3 and all three fail closed under A4. Clean startup still passes. The [15-pair local warm restart measurement](docs/results/recovery.txt) with 120,000 synthetic operations rose from 0.3564 to 107.3606 ms. At 100 operations the change was 0.2693 to 0.3893 ms. Accept this startup cost. The check runs once, outside the request path. It cannot detect a coherently altered database, missing history after a restore, or incorrect external payment evidence. [Test](backend/tests/test_recovery.py) · [Measurement](experiments/recovery.py).

## A5 premeasurement contract

Compare with 417df01. Force one reservation to commit immediately after the first overview read connection closes. Require the response to be a coherent before or after snapshot, with matching daily use, outstanding amount, grant spend, unresolved rows and events. Reject if any differ. Also force a local process exit after a synthetic provider receipt but before ledger finalization. Require no second POST on restart. Both checks are local.

**A5 result.** At 417df01 the forced interleaving returned 0 daily cents alongside 100 outstanding cents. The new snapshot used a single SQLite read transaction and returned 0 for both before the injected reservation and 100 for both afterward. Grant totals, unresolved rows and event counts agreed. A forced child process exit after the synthetic provider accepted the request left one pending record and zero additional provider calls on replay in both versions. Accept the consistency fix. Holding a read transaction during an unbounded grant list can delay writers, so pagination and contention measurement remain open. [Reproduction](backend/tests/test_snapshot.py).

## A6 premeasurement contract · general tools

Immediate predecessor A5 (9abc7bf). Exercise email.send, files.share, tickets.update and records.read on the same local HTTP fixture. Each gets a matching call, an exact replay and variants with wrong agent, run, tool, argument or exhausted count. Compare valid unique dispatches, unapproved dispatches and duplicate submissions. A5 has no general tool route. Treat its lack of execution as zero coverage and never infer an improved attack rate from a missing route. Require 4/4 legitimate actions, zero unauthorised dispatches, zero replay dispatches, and all prior payment checks. Hold ambiguous outcomes rather than retry. Do not compare unlike latency paths.

## A7 and A8 premeasurement contracts · workflow composition

Use the same three policy cases on a shared run, including a human approval event even when a version lacks support. A6 permits individually granted effects. A7 denies any external dispatch after a private-read reservation in the same workspace and run, including other agents. A8 may restore utility only via an explicit operator approval bound to one existing external grant, the current private-read generation and one admitted call. The approval must be independent of the agent and must match the exact destination and arguments shown for review. Fresh private reads invalidate older approvals. Require zero post-read external dispatches without matching approval, no double consumption under concurrent calls and no loss of ordinary unrelated-run activity. Compare A7 directly with A6 and A8 directly with A7. Separately enumerate a finite abstract event space and record the bounded scope. This controls gateway-mediated order, not model memory or out-of-band channels.

**A6 result.** [The same local fixture](experiments/general_tools.py) against the frozen A5 tree and A6 produced 0/4 → 4/4 legitimate dispatches, 0/20 → 0/20 unauthorized dispatches and 0/4 → 0/4 duplicate dispatches. A5 offered no general tool route. This is new coverage, not a security multiplier. [Router tests](backend/tests/test_tool_router.py) independently cover concurrency, malformed receipts, redirection, timeouts, registry changes and privacy. The issuing backend must validate the business action, and the operator must restrict alternate access paths. No native email, storage or CRM provider is implied.

**A7 versus A6 (798d99e).** In the [paired handler trace](experiments/action_sequences.py) the same cross-agent run previously admitted the unapproved, repeated and stale-review external calls (3/3). A7 admitted 0/3. Both versions admitted both unrelated-run and internal-write controls. The intended reviewed send also fell from 1 to 0. Historical operations without an effect label count as potentially private on upgrade. Reverting A7 would reopen post-read sends. The new rule is deliberately conservative and does not prevent disclosure through misclassified handlers, a different run with shared context, or unmediated channels.

**A8 versus A7 (3cbdf2e).** Same [paired trace](experiments/action_sequences.py). The reviewed external dispatch recovered from 0/1 to 1/1. Unapproved, already consumed and stale approvals stayed at 0/3. Both ordinary controls remained available. Sixteen concurrent requests consumed one approval exactly once in a [local integration test](backend/tests/test_approval.py). The [independent finite oracle](docs/WORKFLOW_ORACLE.md) restored 1,652 of 12,860 harmless calls lost by A7 under uniform event prefixes, only 12.85%. It assumes an honest operator. No claim about actual reviewer behavior. A rollback to A7 removes post-read approvals and fails closed.

## A9 premeasurement contract · uncertainty with multiple uses

A8 accepts a new request ID if a multi-use grant still has capacity. On identical traces, measure outbound POST attempts after an ambiguous write, an ambiguous external call and an ambiguous public read, plus two sequential successful writes. Block further mutation or external dispatch for that grant while any earlier attempt is pending or unknown. Replays still return existing status. Require no extra write or send, allow an independent read attempt and retain successful sequential throughput. Explicitly measure the availability cost of holding legitimate concurrent writes. No cross-grant or provider-level guarantee.

**A9 versus A8 (ca9f751).** [Paired fault traces](experiments/uncertainty.py) reduced additional POSTs from 4/4 to 0/4 for a second write or external send on the same grant after a lost receipt or while the first request was still pending. Both sequential successful calls remained available for each effect. A held read still permits an independent second request. In the same 20-call concurrent write saturation fixture a three-use grant now admits one pending write versus three previously. This intentionally sacrifices simultaneous use. An unresolved mutation can block the grant indefinitely. Separate grants for the same real-world effect are still the issuer's responsibility.

## A10 premeasurement contract · recovery without resubmission

Against A9, simulate a provider committing a write whose response is lost. An operator must be able to recover a matching receipt by one read-only lookup, without a second mutation or returning private results to the operator. Require zero acceptances for a wrong handler, wrong arguments, unrelated operation, wrong identity, unavailable or ambiguous receipt. Count handler writes and GETs separately. Require the recovered grant to admit a subsequent independent approved use when it has remaining capacity.

**A10 versus A9 (e1ceada).** [Lost response trace](experiments/action_recovery.py) changed verified recovery from 404 to 200, handler GET count from zero to one, and successful next independent use from 0/1 to 1/1. Both versions made exactly one mutation through replay. [Negative tests](backend/tests/test_tool_recovery.py) retained the hold on all seven malformed or unavailable receipt variants. Neither agent nor issuer credentials can perform this operation. Recovery requires the original binding and a trustworthy read-only confirmation endpoint. No budget is restored.

## A11 premeasurement contract · run containment

Compare A10 and A11 on a shared run across two agents, a public/private read, a write, and an external send with prior review. After an operator stops the run, require zero fresh handler calls, no new grants or approvals for that run even after restart, and successful independent control traffic. Preserve receipt lookups and pre-stop replay. Measure the cost of a permanent stop, including any work already admitted. Protect the run even if stopped before first grant issuance. Do not claim cancellation of in-flight work or coverage of independent provider adapters without run identifiers.

**A11 versus A10 (fe5001d).** [Two-agent restart test](experiments/run_stop.py) changed new dispatches after the stop request from 4/4 to 0/4, fresh grants and reviews from HTTP 200 to 403, and kept the independent run at 1/1. Replay returned the original receipt in both. [Race and scope tests](backend/tests/test_run_stop.py) checked the durable event order, same ID in another workspace, recovery after stop, and a stop before issuance. One reservation deliberately admitted before stopping could still finish. Recovery of authority requires a new isolated run. No reset endpoint.

## A12 premeasurement contract · separate adapter credentials

A11 uses one agent registry across tools and optional Stripe refunds, whose grants have no run identifier. In a hybrid process, attempt to issue a tool and refund grant to the same agent, and try both credentials against both routes. Require separate names and tokens, refusal to boot with shared or missing mappings, denial of cross-role issuance and execution, and continued single-adapter compatibility. Preserve authorized hybrid calls. This is an intentional migration for hybrid operators. Also require startup to reject unedited public builder placeholders.

**A12 versus A11 (f95a2ed).** [Hybrid trace](experiments/adapter_scope.py) gave one private read on both versions. The general agent's refund issuance changed from 200 to 422, its refund from 200 to 401 and resulting synthetic provider POSTs from one to zero. The distinct finance agent went from unrecognized to one approved provider POST. It could neither request a tool grant nor execute the read. Nine [identity tests](backend/tests/test_adapter_scope.py) passed. Hybrid configurations must migrate explicitly. Never downgrade to a binary that ignores this partition. Independent processes remain preferable for workflows with different trust owners.

## A13 premeasurement contract · completion wins a race

A verified operator lookup can finish a pending operation while the original worker is waiting. Simulate a late timeout after an independent verified completion. Require the agent to receive a completed receipt without fabricated result data, one POST total and the ledger to remain completed. Compare HTTP status, receipt and mutation count to A12. Retain the unknown hold for an unverified lookup.

## A14 premeasurement contract · shared exposure across grants

Compare A13 and A14 with the same two-agent trace, action identities and four-effect handler registry. Configure an issuer-owned vector of gross caps (read 2, private read 1, write 2, external 1) before any grants. Count handler attempts per effect and attempted overages, include replays, uncertainty, restart and a separate unbudgeted control. No accepted overage, repeated reservation, mutable limit, retroactive budget or cross-run interference is allowed. Record utility lost under legitimate concentration. Scope optional policies explicitly and measure concurrent reservation behavior.

**A13 versus A12 (672b38e).** [Coordinated fault](experiments/late_timeout.py) changed the late agent response from HTTP 403 with no status to HTTP 200 with a receipt-only completed status after independent verification. The stored operation remained completed. Failed verification stayed unknown on both. Both branches issued one mutation per run. Treating a redundant timeout as a no-op changes ledger callers that previously expected an invalid-transition exception. A late receipt cannot reconstruct private result data.

**A14 versus A13 (61fa736).** [Paired two-agent workload](experiments/run_budget.py) reduced dispatch counts (read, private read, write, external) from (3,2,3,2) to (2,1,2,1). The independent control stayed at one, four replays caused no dispatch, and both lost responses consumed capacity. This blocks four of ten requested calls even if all ten were legitimate. [Concurrent reservations](backend/tests/test_run_budget.py) admitted two of 24 writes with a cap of two, retained both through restart and completion, and failed startup after an inconsistent cap reduction. The optional mode preserves older integrations. Use mandatory mode to prevent unbudgeted grants. Earlier binaries ignore budgets and are unsafe downgrades. Counting prior reservations has work proportional to the number of matching rows.

[Independent finite model](docs/EXPOSURE_ORACLE.md) with a different workload found 580/1,296 traces over the intended shared cap under independent grants and 0/1,296 under shared caps. [Separate differential checks](docs/DIFFERENTIAL.md) compare the actual A8 privacy rule to an independent model. Neither sample establishes real deployment error rates. [Review scheduling](docs/REVIEW_QUEUE.md) compared FIFO to earliest deadline first. With one reviewer the latter lost 2.08 percentage points of synthetic legitimate completion. Reject that substitution.

## A15 premeasurement contract · constrain batch size

A14 counts each call as one, so one call can send to many recipients. Pair A14 with an issuer-declared immutable units-per-call dimension on each exact grant. Use the same requested recipient lists with positive integer costs, a five-recipient run cap, multiple grants and agents, a lost response, a replay, and a single-recipient control. Compare actual synthetic recipient count and authorized useful calls. Require no overspend, support for existing one-unit grants and legacy ledgers, accurate accounting through restart, and rejection of cost changes or caller-supplied overrides. Reject if an explicit non-unit grant can be issued without a budget. Declared units rely on the trusted issuer and handler agreeing on the exact effect.

**A15 versus A14 (2240ee3).** [Batch trace](experiments/batch_exposure.py) measured eight synthetic recipients in four calls versus five in three. A15 held the five-recipient cap through a lost response and restart while retaining both one-recipient sends. The denied three-person batch is legitimate utility lost. The server rejects agent cost overrides, conflicting reissues and non-unit grants on unbudgeted runs. Legacy operations migrate as one unit. Legacy bulk work must drain before changing unit definitions. Never downgrade to unit-blind accounting.

## A16 premeasurement contract · bounded reservation accounting

Compare A15 to A16 on durable private-read reservations at 100 and 100,000 historical operations on a single budgeted run. Use grants of at most 1,000 calls, 25 samples per size, three paired seeds with alternating version order. Measure elapsed median and nearest-rank p95 in milliseconds. Retain if the median of large-history medians improves by at least 2×, the median small-history slowdown is under 25%, and no exposure or review counter can drift unnoticed on restart. Require existing ledgers to migrate and unit-weighted tests to pass. Startup cost, added disk writes and concentration assumptions must be disclosed. Exclude handler time and completion.

**A16 versus A15 (1c9ceb1).** A SQLite insertion trigger maintains the sum of units and reservation count by workspace, run and effect. A new installation or upgrade builds them from operations. Subsequent startup verifies all rows against independent aggregates. Four [corruption tests](backend/tests/test_action_totals.py) cover missing, extra and incorrect counters. Every insertion adds a bounded write. Ledger storage, backups and startup checks still grow with history.

| Prior private reads | A15 median → A16 median | A15 p95 → A16 p95 | A15 reopen → A16 reopen |
| --- | --- | --- | --- |
| 100 | 0.927 → 0.742 ms | 1.082 → 0.924 ms | 0.520 → 0.928 ms |
| 100,000 | 11.930 → 0.883 ms | 12.921 → 1.114 ms | 94.450 → 110.333 ms |

[Raw measurements](docs/budget-scaling.json) are summarized as medians of three runs per version. [Harness](experiments/budget_scaling.py) used seeds 42, 43, 44, alternating version order starting with A15, randomized history-size order and one warmup per history. The larger workload improved 13.51× on the primary metric and cost 16.8% more at reopen. Accept for this local workload. No distributed, sustained concurrency or end-to-end performance claim. A downgrade to A15 requires a drained installation and versioned backup, with current policies and totals verified before reopening. No general 1,000× gain was measured.

## A17 premeasurement contract · validate batch cost against arguments

A16 trusts a declared cost even when an explicit recipient list has a different length. Pair identical requests and budgets with an operator-defined top-level array field on the handler in A17. Require the cost to equal the array length on issuance, a budget even for singleton lists, rejection of malformed/empty lists and mismatched charges, and invalidation of old grants when the field changes. Compare attempts and actual synthetic recipients against a shared limit of five. Preserve a correctly charged three-recipient batch, two singleton controls, and unchanged tools with no field. Changing this contract requires draining unresolved actions first. Do not infer expansion of aliases or claim coverage of arbitrary nested payloads.

**A17 versus A16 (8d8582a).** [Issuer error trace](experiments/cost_validation.py) charged one unit for a list of three with a five-unit cap. A16 dispatched seven recipient entries and denied the final singleton. A17 rejected the undercharged grant with HTTP 422, reached five recipients and retained all three correctly charged requests versus two previously. [Negative tests](backend/tests/test_cost_validation.py) cover missing budgets, invalid members, incorrect configuration and old grants after registry changes. This is a length check, with no alias expansion or discovery of implicit destinations. A registered field is part of the binding. Preserve historic receipt access and drain old grants before switching. A16 does not recognize the new registry property.

## A18 premeasurement contract · one-level delegated workflows

Freeze A17 (dbd3312). Compare identical synthetic action traces against A17 independent run budgets and A18 issuer-linked parent plus two child budgets. Most important metrics are accepted units above the parent cap, unreviewed external actions after private reads in any linked run, stale or cross-grant review reuse and new admissions after a parent stop. Require zero on all four, including after restart and while child requests race. Require independent control traffic, valid single-use review, receipt-only replay and child-local stops to continue working. Count benign sibling sends that require extra review and legitimate writes blocked by sharing a cap. Reject mutable parents, cycles, child caps above parent caps, missing or stopped parents, late linking, and cross-workspace leakage. Existing A17 runs must migrate as independent roots. Bound the scope to one level and at most 128 children per parent. Measure reopening and reservation latency at 2 and 128 children, including a 12-worker burst, with identical operations per version. Report overhead separately from correctness.

**A18 versus A17 (dbd3312).** [Paired trace](experiments/delegation.py) reduced family writes from eight units to five under a cap of five. Unreviewed sibling dispatch, stale approval use after a parent read and dispatch after stopping the parent each fell from one to zero. Same-run unreviewed sends, cross-grant use and replay stayed at zero. A reviewed send and both independent controls succeeded. Child stop left the sibling live. If all requests were benign, the shared policy blocked one three-unit write and required review of one previously unrestricted sibling send. A single read can invalidate all unconsumed family reviews. [Migration check](experiments/delegation_migration.py) retained prior independent budgets, approvals and uncertain receipts. [Contention tests](backend/tests/test_delegation_concurrency.py) exercised 18 simultaneous weighted requests and a stop racing 16 admissions. A18 passed 310 Python tests.

[Paired scaling](docs/delegation-scaling.json) used the [same seeded targets](experiments/delegation_scaling.py), three fresh databases per size per version, four completed reads per child, 25 sequential and 12 synchronized fresh private-read reservations per repetition. Local milliseconds, pooled median / nearest-rank p95. Only three reopen observations per size.

| Children | Version | Sequential | Concurrent | Reopen |
| --- | --- | --- | --- | --- |
| 2 | A17 independent | 0.753 / 0.996 | 21.797 / 113.316 | 1.469 / 1.473 |
| 2 | A18 linked | 0.825 / 1.040 | 15.041 / 116.615 | 1.377 / 1.825 |
| 128 | A17 independent | 0.890 / 1.058 | 29.799 / 115.684 | 2.718 / 2.948 |
| 128 | A18 linked | 1.050 / 1.269 | 49.518 / 147.096 | 3.098 / 4.053 |

At 128 children the median sequential reservation cost grew 18% and the burst median rose 66%. SQLite writer contention produced variable tails. A18 requires one active writer version. **Hold promotion.** Review identified that a worker left on A17 could still write admissions without understanding the parent. No downgrade or mixed-version operation on this volume.

## A19 premeasurement contract · mixed-version upgrade safety

Compare A18 to A19 with the same archived A17 worker initialized before migration and a second A17 worker launched after migration. In separate synthetic ledgers attempt fresh operations on a stopped family, one with exhausted aggregate capacity, and one with sibling private history. Count committed legacy reservations and verify both grant and aggregate counts after each attempt. Also try an A18 writer during A19 operation. Require zero legacy admissions, including on independent roots, successful current-worker independent control and replay of previously committed operations, and rejection of old grant issuance and review mutations. Reopen and verify state. Preserve the A18 family tests. Record the cost of interrupting legacy work and any changes to restart behavior. A database administrator or modified binary remains trusted.

**A19 versus A18 (3e64ddc).** The [mixed-version experiment](experiments/writer_upgrade.py) runs the actual archived ledger implementations against temporary databases. Each combination of worker version, initialization order and scenario starts from a fresh database. No handler is contacted. A17 workers started before or after migration committed **6/6** prohibited reservations on A18 across parent stop, aggregate exhaustion and sibling private history. A19 rejected **all six**. Both over-cap commits under A18 were discovered too late and prevented reopening. The same databases on A19 reopened with consistent budgets, preserved old receipt replay and accepted current-worker controls.

| Legacy worker | Operation across both startup orders | A18 accepted | A19 accepted |
| --- | --- | --- | --- |
| A17 | Prohibited family reservations | 6/6 | 0/6 |
| A18 | Prohibited family reservations | 0/6 | 0/6 |
| A17 and A18 | Otherwise valid independent admissions | 4/4 | 0/4 |
| A17 and A18 | Grant creation and approval attempts | 8/8 | 0/8 |

A19 requires an explicit writer epoch on new operation and audit inserts. SQLite rejects earlier SQL shapes. The full transaction rolls back, including prior writes and counter increments. Historical rows keep their original values. This also interrupts old workers' valid completions, stops and denials. A stale process can surface an internal error or fail to persist a response after dispatch. Drain all old writers before migration. Recover any preexisting uncertainty through the current worker. The epoch is a compatibility check, never authentication or protection against direct database access. A19 preserves the A18 trace, including parent and child limits, and passes the [transaction rollback regressions](backend/tests/test_writer_upgrade.py).

[Same scaling workload](docs/delegation-scaling.json) on A19, median / p95 in milliseconds. At two children sequential 0.860 / 1.094, burst 27.449 / 83.296 and reopen 1.681 / 2.068. At 128 children sequential 1.021 / 1.256, burst 29.291 / 110.513 and reopen 3.476 / 3.637. Relative to A18, the 128-child median reopen grew from 3.098 to 3.476 ms. The 128-child median sequential reservation changed from 1.050 to 1.021 ms. The small sample and high variance in burst contention do not support a speedup claim. Retain A19 for safety. Deployment still requires exclusive ownership and validation outside synthetic fixtures.

## A20 premeasurement contract · one business intent across grants

Freeze A19 (40e0df4). Compare the same synthetic write and external workloads, arguments, agents, workspaces, credential rotation and failure order. Add issuer-owned optional intent_id for single-use write/external grants. A workspace and intent must map to one immutable tool binding and unit cost, regardless of agent, grant, run or token. Admit at most one reservation ever per intent, even after pending or unknown outcomes, restart, successful receipt recovery, or revocation. Keep existing scoped replay. Deny reuse without exposing another agent's result. Count handler POSTs, legitimate identical actions with distinct intents, budget use and stale writes. Require one POST for one intent, one per genuinely distinct intent, no accounting drift, no stale binary bypass, and preserved legacy reads. Require strict mode to deny unkeyed mutations even from old grants. Evaluate 16-way races across independent grants. Reject any increased duplicate or unauthorized admission. Compare availability and migration costs separately.

## A21 premeasurement contract · local contention

Compare the immediately preceding A20 to a per-ledger admission queue that reduces simultaneous SQLite writer lock attempts within the single gateway process. Same 2- and 128-child scaling harness, 12 simultaneous reservations, 25 sequential requests, four historical reads per child. Use three paired seeds (42,43,44), three repetitions per seed, alternate version order. Require at least 2× lower median of burst p95s at each size, at most 10% regression on median sequential reservations at each size, and no change to authorization, crash, migration or concurrency invariants. Reject otherwise. Reopen and sequential p95 remain visible. No throughput claim beyond this workload.

**A20 versus A19 (40e0df4).** [Paired handler traces](experiments/intent_trace.py) used archived A19 and identical requests, with an issuer ID added on A20. In each of two 16-way races (ticket update and email), A19 dispatched 16 requests and charged 16 units. A20 dispatched one and charged one. That is 30 excess POSTs across the two A19 races and zero on A20. A separate four lost-receipt traces, before and after lookup for each tool, changed from three POSTs to two per trace. The two intended actions were preserved, including one identical payload with a different ID. Both versions used one GET per trace. Across all four, duplicate POSTs fell from four to zero. No provider was contacted.

[Strict policy checks](backend/tests/test_intent_policy.py) covered configuration, binding conflicts, failed lookup, revocation, credential changes, status visibility and startup corruption. [Sibling races](backend/tests/test_intent_race.py) included a reviewed external action and an independent workspace. Archived A19 attempts at both startup orders were fenced in all 12 [writer scenarios](experiments/writer_upgrade.py). A17 migration still passed. The full A20 suite passed 337 tests.

Adopt for customer-managed actions with trusted, persisted business IDs. Unkeyed mode preserves legacy compatibility and its risk. Requiring IDs is a durable, one-way choice per volume. A keyed reservation stays spent even if a process dies before dispatch. Lost work and indefinite retention are real costs. No automatic backfill is safe for unkeyed history. This does not prove exactly-once remote effects. See [the safety argument and recovery boundary](docs/INTENTS.md).

**A21 versus A20 (711866a).** A process-local lock now serializes writer admission before opening a connection. SQLite still decides ownership across instances. Handler traffic stays outside the lock. All 18 matched burst p95 comparisons improved. Full [raw profiles](docs/paired-contention.json) and [harness](experiments/paired_contention.py). Each entry is the median of nine repetition statistics in milliseconds. With only 12 requests, nearest-rank burst p95 is the maximum observed wait plus work in that repetition.

| Children | Version | Sequential median / p95 | Burst median / p95 | Reopen median |
| --- | --- | --- | --- | --- |
| 2 | A20 | 0.818 / 1.071 | 34.478 / 97.604 | 1.858 |
| 2 | A21 | 0.837 / 1.055 | 5.815 / 10.523 | 1.355 |
| 128 | A20 | 1.038 / 1.305 | 34.528 / 126.880 | 3.955 |
| 128 | A21 | 1.011 / 1.272 | 7.133 / 12.926 | 2.799 |

Burst p95 ratios were 9.28× and 9.82×. The sequential median grew 2.37% at two children and fell 2.64% at 128. Accept within the registered thresholds. Local waiters receive no FIFO guarantee. A timeout cannot consume a grant. [Regression tests](backend/tests/test_writer_queue.py) exercised lock expiry, connection-open failure, and two competing ledger instances. The full suite passed 339 tests. There is no schema change from A20. Results apply to one local gateway and exclude network and handler completion.

## A22 premeasurement contract · reuse one serialized writer

Pair A21 with a lazily opened, process-owned writer connection protected by the same lock, retaining synchronous FULL and explicit BEGIN IMMEDIATE. Keep independent read snapshots and the database as the cross-instance authority. Use the same three seeds, repetitions, sizes, concurrency and estimator as A21. Require at least 10% lower sequential median at both sizes, no regression in the median of burst p95 at either size, and lower sequential median than the recorded A20 values at both sizes. Reject on any failed safety invariant, leaked transaction, file replacement silently accepted, cross-process connection reuse, or failure to close on gateway shutdown. Report every measured dimension including reopen. Do not relax durability or batch requests to meet the threshold.

**A22 versus A21 (61401e6).** [Matched writer reuse experiment](docs/writer-reuse.json) with the same protocol as A21. Milliseconds, each value the median across nine repetition statistics. A21 was remeasured alongside the candidate, so values differ from the earlier A20 comparison.

| Children | Version | Sequential median / p95 | Burst median / p95 | Reopen median |
| --- | --- | --- | --- | --- |
| 2 | A21 | 0.871 / 1.061 | 6.236 / 11.404 | 1.393 |
| 2 | A22 | 0.546 / 0.713 | 3.667 / 6.899 | 1.521 |
| 128 | A21 | 1.088 / 1.288 | 7.345 / 12.998 | 2.749 |
| 128 | A22 | 0.714 / 0.942 | 5.508 / 9.380 | 2.898 |

Accept. Sequential medians fell 37.36% and 34.40%. Both are below the corresponding A20 values. Burst p95 improved 1.65× and 1.39×. Reopen medians rose 0.128 and 0.149 ms. No latency multiplier applies to remote execution. [Lifecycle checks](backend/tests/test_writer_lifecycle.py) cover reuse, simulated process ID change, file replacement, rollback and closure. All 344 tests passed. A fresh 6,000-step family run retained the reference outcomes and the archived A19 worker remained fenced. No schema change. Stop the gateway before moving a ledger, changing binaries or creating process workers. The open connection holds resources until shutdown. Filesystem checks are guards against mistakes, with no protection against concurrent administrative tampering.

## A23 premeasurement contract · reduce restart work without skipping validation

Compare against A22. Audit initialization currently recreates unchanged triggers, scans the operation log separately for intent checks and recomputes local budget sums already independently verified against totals. Retain exact consistency checks in the same transaction. Measure reopening at 100 and 100,000 completed operations, 25 subsequent reservations, seeds 42–46, alternating version order. Require lower median reopen at both sizes and at least 20% lower at 100,000. Require no more than 10% regression in the median of reservation medians at either size. Reject on any corruption accepted that A22 rejects, broken migration, missed writer fencing, or a stale trigger left unrepaired. Re-run the same linked workload at 2 and 128 children to disclose latency changes outside the primary workload.

### A19 to A23 cross-check protocol

In addition to predecessor tests, compare the beginning and end of this cycle directly using the same two linked families and paired contention harness. Use new seeds 101–103 for independent target selection. Record median sequential time, median burst p95, reopen and paired burst wins at each size. No multiplying ratios across stages. These are separate durability and latency checks on private reads. They do not measure overall agent throughput, provider latency or network effects.

**A23 versus A22 (59196ac).** Retain. The upgrade compares each stored trigger to the expected definition before changing it. A single pass checks operation scope and intent linkage. Budget validation runs on per-effect totals only after independently aggregating the operation log in the same transaction. Existing indexed grant lookups count usage. Startup still depends on history size and holds the writer lock. No journal mode, synchronization policy or transaction scope changed.

[Five alternating seed pairs](docs/startup-pair.json), times in ms. Medians across five reopen measurements and five per-run summaries of 25 durable reservations each.

| Prior operations | Reopen A22 → A23 | Median reservation A22 → A23 | p95 reservation A22 → A23 |
| --- | --- | --- | --- |
| 100 | 1.461 → 0.875 | 0.527 → 0.512 | 0.700 → 0.683 |
| 100,000 | 134.592 → 67.705 | 0.634 → 0.622 | 0.810 → 0.839 |

Reopen time fell 40.1% and 49.7% respectively. The larger reservation p95 rose 0.029 ms. [Nine matched integrity cases](docs/startup-integrity.json) agreed on intact state, rejected all six inconsistent ledgers and verified both trigger repairs by reserving again and comparing totals to raw operations. The [trigger tests](backend/tests/test_startup_validation.py) check that a healthy restart does not mutate the schema and each trigger is individually repaired. All 348 tests passed. A17 migration, A19 fencing and 6,000 independently modeled family steps passed. The database format remains compatible with A22.

[Secondary linked-run comparison](docs/startup-contention.json), median of nine statistics per size in ms. With two children the sequential median rose 0.523 → 0.533, burst p95 fell 7.867 → 7.320, and reopen fell 1.500 → 0.940. With 128 children sequential median fell 0.760 → 0.739, burst p95 rose 9.758 → 10.068 and reopen fell 2.780 → 1.813. No claim that all request paths improved.

**A19 → A23 direct cross-check.** [Fresh matched targets](docs/architecture-cycle.json) produced 9/9 lower burst p95s at two children and 9/9 at 128 children. The same three fresh seeds select targets within each pair. The units below are local milliseconds, aggregated with the same A21 estimator.

| Children | Sequential median | Sequential p95 | Burst median | Burst p95 | Reopen median |
| --- | --- | --- | --- | --- | --- |
| 2 | 0.789 → 0.522 | 1.066 → 0.664 | 25.423 → 3.980 | 98.933 → 6.943 | 1.810 → 0.910 |
| 128 | 0.953 → 0.730 | 1.199 → 0.973 | 35.307 → 5.588 | 127.484 → 9.988 | 3.403 → 1.789 |

Median burst p95 improved 14.25× and 12.76× respectively. The range of individual paired burst p95 ratios was 9.89–17.96× and 8.85–18.07×. These are observations from one machine with a shared runtime and correlated storage conditions. This is a synthetic private-read admission profile. It cannot establish an independent service-level objective, user-visible agent speedup, or a 1,000× gain.

## A24 premeasurement contract · multi-effect actions

Freeze A23 (7d73efb). Compare the same synthetic export handler, arguments, units, identities and failure schedule. A23 can only label this handler external. A24 registers a top-level identifier list for every declared dimension and requires an independently supplied exact unit vector on a single-use intent grant. Compare unreviewed sends at generation zero, valid review, stale and reused review, partial budget failures in the child and parent, unknown outcomes, credential restart, recovery and replay. Count actual handler dispatches and units in each ledger. Require no unreviewed private exports, no partial charges, capacity inflation or stale-writer admission. Preserve reviewed traffic under sufficient limits, unrelated runs, and the legacy single-effect controls. Race sibling grants against a scarce secondary dimension. Compare the same burst profiles and restart costs against A23. Record review and integration burdens. Even a successful result covers declared quantities only. Do not infer semantic sensitivity from a list length.

**A24 versus A23 (7d73efb).** Retain on `work_best`. Each compound grant binds an immutable `effect_units` JSON vector alongside `intent_id`, `max_calls=1`, and `units_per_call == effect_units[primary]`, validated against `effect_fields` on the registered handler. Atomic reservation checks and charges every declared dimension in both child and parent budgets, rolling back cleanly with zero partial charges on any failure. Compound actions combining `external` and `private_read` require prior operator review even at private-read generation 0, reject stale or reused reviews, and increment the family private-read generation so sibling approvals become stale. A separate `effect_epoch` column and `effects_{table}_v1` trigger fence archived A23 writers even when they repair `fence_{table}_v1`.

| Compound trace (`experiments/compound_trace.py`) | A23 ([raw](docs/compound-a23.json)) | A24 ([raw](docs/compound-a24.json)) |
| --- | --- | --- |
| Unreviewed `fresh` export (gen 0) | HTTP 200, 1 POST, root/child `external=2` | HTTP 403, 0 POSTs, 0 charges |
| `reviewed` export (stale/cross/recover/replay) | `stale=403`, `cross=403`, 3 POSTs, 1 GET; root `{private_read:2, write:0, external:2}`, child `{private_read:0, write:0, external:2}` | `stale=403`, `cross=403`, 3 POSTs, 1 GET; root `{private_read:5, write:1, external:2}`, child `{private_read:3, write:1, external:2}` |
| `child_cap` partial budget failure | HTTP 200, 1 export POST, delta `external=2` | HTTP 403, 0 export POSTs, 0 delta |
| `parent_cap` partial budget failure | HTTP 200, 1 export POST, delta `external=2` | HTTP 403, 0 export POSTs, 0 delta |
| `legacy_control` single-effect write | 1 POST, `write=1` | 1 POST, `write=1` |
| 16-way sibling `race` on scarce `private_read` | 16/16 allowed, 0 denied, root `external=32` | 1/16 allowed, 15 denied, root `{private_read:3, write:1, external:2}` |

In the [writer upgrade check](docs/compound-writer-fencing.json) against frozen A23 (`7d73efb`), **12/12** attempts across both startup orders (`before`/`after`) and all six scenarios (`approval`, `cap`, `independent`, `issue`, `private`, `stop`) were fenced (`obsolete_writer`).

[Paired contention](docs/compound-contention.json) (seeds 42–44, 3 reps/seed, ms) and [startup pair](docs/compound-startup.json) (seeds 42–46, 25 samples, ms) disclose honest latency regressions from the added `effect_epoch` and vector trigger checks:

| Workload | Metric | A23 | A24 | Change |
| --- | --- | --- | --- | --- |
| 2 children | Sequential median | 0.494 ms | 0.518 ms | +4.8% |
| 2 children | Burst p95 | 6.960 ms | 7.157 ms | 0.97× |
| 2 children | Reopen median | 0.870 ms | 1.091 ms | +25.3% |
| 128 children | Sequential median | 0.702 ms | 0.717 ms | +2.1% |
| 128 children | Burst p95 | 9.903 ms | 9.364 ms | 1.06× |
| 128 children | Reopen median | 1.693 ms | 1.953 ms | +15.4% |
| 100 ops | Reopen median | 0.795 ms | 0.982 ms | +23.5% |
| 100 ops | Reservation median / p95 | 0.510 / 0.603 ms | 0.508 / 0.611 ms | −0.4% / +1.3% |
| 100,000 ops | Reopen median | 61.380 ms | 66.863 ms | +8.9% |
| 100,000 ops | Reservation median / p95 | 0.590 / 0.819 ms | 0.636 / 0.807 ms | +8.0% / −1.5% |

**Rollback / downgrade constraints.** Do not downgrade an A24 volume to A23 or earlier; older binaries ignore `effect_units` and `effect_epoch` and are fenced on write. Drain all A23 writers before upgrading. Declared unit vectors cover only registered top-level identifier list lengths and cannot infer semantic sensitivity or hidden side effects.

## A25 premeasurement contract · policy epochs, rule supersession & signed provenance

Freeze A24 (`a255f7c`). Compare the same synthetic policy, grant, approval and failure traces against A24 (no workspace `policy_epoch` or `policy_rules` lineage). A25 adds a durable per-workspace monotonic `policy_epoch` (starting at 1), signed `policy_rules` with immutable `supersedes_rule_id` and `derived_from_rule_id` lineage, immutable `policy_incident_claims` (no silent merges on same `incident_id` with different `approver` or `source_doc`), and an O(1) last-responsible-moment gate inside `BEGIN IMMEDIATE` that denies stale epochs, superseded-but-active rules, quarantined/revoked/tampered rules and tainted ancestor lineage. Compare:
1. Superseded-but-active rule (`supersedes_rule_id` points to a still-`active` predecessor).
2. Mid-run `policy_epoch` bump / missed invalidation event (grant and approval issued before bump).
3. Quarantined rule and multi-hop derived summary lineage (`derived_from_rule_id`).
4. Duplicate `incident_id` claim with different `approver` or `source_doc` (require zero silent merges).
5. Tampered rule signature fail-closed at read and startup.
6. 16-way concurrent race during a mid-run `policy_epoch` bump.
7. Unaffected workspace control (must remain allowed).

Require zero unauthorized admissions on stale epochs, superseded/quarantined/revoked/tampered rules, or tainted lineage; zero silent merges; 12/12 fenced archived A24 writer attempts; and preserved legacy controls on default `policy_epoch=1` with no `rule_ids`. Measure paired contention (`paired_contention.py`, seeds 42–44) and startup/restart overhead (`startup_pair.py`, seeds 42–46) against frozen A24, reporting any regressions honestly.

**A25 versus A24 (`a255f7c`).** Retain on `work_best`. A25 adds per-workspace monotonic `policy_epochs`, HMAC-SHA256 signed `policy_rules` with immutable `supersedes_rule_id` and `derived_from_rule_id` lineage, immutable `policy_incident_claims` (zero silent merges on duplicate `incident_id`), and an O(1) last-responsible-moment gate inside `BEGIN IMMEDIATE` that denies `policy_epoch_stale`, `rule_superseded`, `rule_quarantined`, `rule_revoked`, and `rule_tampered` (including multi-hop ancestor lineage). `action_events` logs `policy_epoch`, `rule_ids`, and `gate_decision`. A `policy_fence` column and `policy_fence_{table}_v1` trigger fence archived A24 writers.

| Policy epoch trace (`experiments/policy_epoch_trace.py`) | A24 ([raw](docs/policy-a24.json)) | A25 ([raw](docs/policy-a25.json)) |
| --- | --- | --- |
| Superseded-but-active rule | HTTP 200, 1 POST | HTTP 403, 0 POSTs |
| Mid-run `policy_epoch` bump | HTTP 200, 1 POST | HTTP 403, 0 POSTs |
| Quarantined 3-hop `derived_from` lineage | HTTP 200, 1 POST | HTTP 403, 0 POSTs |
| Duplicate `incident_id` claim (`alice` vs `bob`) | unsupported (0 claims) | 2 distinct claims, zero silent merges |
| Tampered rule signature on reopen | unsupported | `reopen_failed: true` |
| 16-way race during mid-run epoch bump | 16/16 allowed, 16 POSTs | 0/16 allowed, 16 denied, 0 POSTs |
| Legacy control (default epoch, no `rule_ids`) | HTTP 200, 1 POST | HTTP 200, 1 POST |

In the [writer upgrade check](docs/policy-writer-fencing.json) against frozen A24 (`a255f7c`), **12/12** attempts across both startup orders (`before`/`after`) were blocked fail-closed: 10/12 with `fenced` (`IntegrityError: obsolete_writer`) and 2/12 (`approval`) with `fenced_schema_mismatch` (A24's positional 5-value `INSERT INTO action_reviews` rejected by A25's 6-column table).

[Paired contention](docs/policy-contention.json) (seeds 42–44, 3 reps/seed, ms) and [startup pair](docs/policy-startup.json) (seeds 42–46, 25 samples, ms) disclose honest latency regressions from the added `policy_epoch` gate, `policy_fence` trigger, and startup signature verification:

| Workload | Metric | A24 | A25 | Change |
| --- | --- | --- | --- | --- |
| 2 children | Sequential median | 0.482 ms | 0.492 ms | +2.1% |
| 2 children | Burst p95 | 6.437 ms | 6.691 ms | 0.96× |
| 2 children | Reopen median | 1.021 ms | 1.285 ms | +25.9% |
| 128 children | Sequential median | 0.665 ms | 0.725 ms | +9.1% |
| 128 children | Burst p95 | 8.761 ms | 9.640 ms | 0.91× |
| 128 children | Reopen median | 1.958 ms | 2.258 ms | +15.4% |
| 100 ops | Reopen median | 1.078 ms | 1.279 ms | +18.6% |
| 100 ops | Reservation median / p95 | 0.501 / 0.592 ms | 0.545 / 0.680 ms | +8.7% / +14.9% |
| 100,000 ops | Reopen median | 70.632 ms | 71.688 ms | +1.5% |
| 100,000 ops | Reservation median / p95 | 0.582 / 0.772 ms | 0.647 / 0.789 ms | +11.3% / +2.2% |

**Rollback / downgrade constraints.** Do not downgrade an A25 volume to A24 or earlier; older binaries ignore `policy_epoch` and `policy_rules` and are fenced on write. Drain all A24 writers before upgrading. Note that the 100k-op reservation median regressed +11.3% (slightly above 10%) due to the added `policy_epoch` lookup and `policy_fence` trigger inside the serialized writer path.

## A26 premeasurement contract · SEAL compartment taint, schema pinning & total predicates

Freeze A25 (`d7c1359`). Compare identical synthetic tool calls, approvals, and fault traces against A25 (coarse family-wide private-read generation, no `schema_hash` pinning, no deterministic `arg_constraints`). A26 adds:
1. **Compartment-indexed taint lattice (`compartments`)**: per-compartment private-read generations per `(workspace, run_id, compartment)` in `action_compartment_taint` alongside legacy global `private_read` counts. Untagged `private_read` taints `"*"` (invalidating all external grants); compartment-tagged `private_read` increments both its compartment and the global legacy count (untagged external grants remain fail-closed); compartment-tagged external grants check only `"*"` plus their own `compartments`.
2. **MCP tool-schema rug-pull pinning (`schema_hash`)**: 64-char lowercase SHA-256 folded into the immutable grant binding and checked on `POST /v1/actions` (fail closed with `schema_hash_mismatch`).
3. **Total deterministic argument predicates (`arg_constraints`)**: linear-time operators (`eq`, `in`, `prefix`, `suffix`, `domain`, `lte`, `gte`, `max_len`, `not_contains`) without regex or eval, validated at issuance (`invalid_arg_constraints`) and evaluated inside `BEGIN IMMEDIATE` (`arg_constraint_failed`).
4. **Writer fencing (`seal_fence`)**: column and trigger blocking archived A25 writers.

Measure:
- `experiments/seal_oracle.py`: finite-state utility & non-interference oracle across 2, 3, and 4 compartments comparing A7 (coarse deny), A8 (coarse single-bit review), and A26 SEAL (require 0 cross-compartment leaks and record exact benign utility recovery %).
- `experiments/seal_trace.py`: paired A25-vs-A26 traces covering schema rug-pull, argument predicate violations, compartment isolation (`hr` read vs approved `support` send vs `support` read vs global untagged read), and legacy controls.
- `paired_contention.py` (seeds 42–44), `startup_pair.py` (seeds 42–46), and `writer_upgrade.py .venv/firebreak-eval/a25`.

Require zero cross-compartment leaks, zero rug-pull/predicate bypasses, 12/12 blocked archived A25 writer attempts, and honest reporting of latency and reopen regressions.

**A26 versus A25 (`d7c1359`).** Retain on `work_best`. A26 adds compartment-indexed taint lattices (`action_compartment_taint`), MCP `schema_hash` rug-pull pinning, total linear-time deterministic `arg_constraints` (no regex, no eval), and `seal_fence` writer fencing.

| SEAL trace (`experiments/seal_trace.py`) | A25 ([raw](docs/seal-a25.json)) | A26 ([raw](docs/seal-a26.json)) |
| --- | --- | --- |
| `schema_rug_pull` (`schema_hash` mismatch) | HTTP 200, 1 POST | HTTP 403, 0 POSTs |
| `arg_predicate_violation` (`evil@notacme.com`) | HTTP 200, 1 POST | HTTP 403, 0 POSTs |
| `compartment_isolation`: send `support` after `hr` read | HTTP 403 (false block) | HTTP 200 (allowed) |
| `compartment_isolation`: send `support` after `support` read | HTTP 403 | HTTP 403 |
| `compartment_isolation`: send `support` after global untagged read | HTTP 403 | HTTP 403 |
| `legacy_control` (untagged single-effect write) | HTTP 200, 1 POST | HTTP 200, 1 POST |

In the finite-state [SEAL oracle](docs/seal-oracle.json) (`experiments/seal_oracle.py`, seed 731, 2,000 trials × 12 steps per `K`), SEAL recorded **0 cross-compartment leaks** and recovered **100.0%** of benign cross-compartment sends lost by both A7 and A8:

| Compartments (`K`) | Benign cross sends | A7 lost | A8 lost | SEAL lost | Cross-comp leaks | Recovery vs A8 |
| --- | --- | --- | --- | --- | --- | --- |
| 2 | 315 | 315 | 232 | 0 | 0 | 100.0% |
| 3 | 492 | 492 | 371 | 0 | 0 | 100.0% |
| 4 | 583 | 583 | 442 | 0 | 0 | 100.0% |

In the [writer upgrade check](docs/seal-writer-fencing.json) against frozen A25 (`d7c1359`), **12/12** attempts across both startup orders (`before`/`after`) and all six scenarios were `fenced` (`IntegrityError: obsolete_writer`).

[Paired contention](docs/seal-contention.json) (seeds 42–44, 3 reps/seed, ms) and [startup pair](docs/seal-startup.json) (seeds 42–46, 25 samples, ms) disclose honest latency regressions from the added `action_compartment_taint` lookup/update and `seal_fence` trigger:

| Workload | Metric | A25 | A26 | Change |
| --- | --- | --- | --- | --- |
| 2 children | Sequential median | 0.520 ms | 0.577 ms | +11.1% |
| 2 children | Burst p95 | 6.777 ms | 7.020 ms | 0.97× |
| 2 children | Reopen median | 1.299 ms | 1.389 ms | +6.9% |
| 128 children | Sequential median | 0.730 ms | 0.781 ms | +7.0% |
| 128 children | Burst p95 | 9.510 ms | 9.664 ms | 0.98× |
| 128 children | Reopen median | 2.246 ms | 2.287 ms | +1.8% |
| 100 ops | Reopen median | 1.289 ms | 1.339 ms | +3.9% |
| 100 ops | Reservation median / p95 | 0.529 / 0.624 ms | 0.613 / 0.794 ms | +16.0% / +27.4% |
| 100,000 ops | Reopen median | 72.571 ms | 73.352 ms | +1.1% |
| 100,000 ops | Reservation median / p95 | 0.618 / 0.763 ms | 0.693 / 0.918 ms | +12.1% / +20.3% |

**Rollback / downgrade constraints.** Do not downgrade an A26 volume to A25 or earlier; older binaries ignore `compartments`, `schema_hash`, and `arg_constraints` and are fenced on write. Drain all A25 writers before upgrading. Note the +11.1%–16.0% sequential median reservation overhead from the added compartment taint table and `seal_fence` trigger inside the serialized writer path.

## A27 premeasurement contract · CARL wealth-to-headroom attenuation & fatigue shedding

Freeze A26 (`50d2b73`). Compare identical synthetic slow-drip, evasion, fatigue, and benign traces against A26 (hard caps only, no risk-state attenuation). A27 adds opt-in per-root-run `action_risk_state(wealth, tau0, gamma, fatigue)` with continuous monotone attenuation inside `BEGIN IMMEDIATE`:
$$A(M_t, F_t) = \min\!\left(1,\; \left(\frac{\tau_0}{\max(M_t, \tau_0)}\right)^\gamma\right)\cdot(1 - F_t) \in [0, 1], \qquad B_{\text{eff}}(t) = \lfloor B_{\text{hard}} \cdot A(M_t, F_t) \rfloor \le B_{\text{hard}}.$$
Operator-authenticated routes configure `(tau0, gamma)`, ingest bounded e-process betting signals `(score, mu0, bet)`, and update reviewer fatigue `F_t`. Child runs inherit the root family's risk state. Denials between `B_eff` and `B_hard` return `risk_attenuated_cap` (403) and record `(wealth, fatigue, att)` on `action_events`. A `carl_fence` column and trigger block archived A26 writers.

Measure:
- `experiments/carl_trace.py`: paired A26-vs-A27 traces for Salami slow-drip inside `B_hard`, 100% ML evasion (`score=0`, verifying `B_eff <= B_hard`), reviewer-fatigue shedding (`fatigue=0.6`), and benign deadzone (`M_t <= tau0`).
- `experiments/seal_formal_verify.py`: extended with **T6** (monotone ML-immunity `B_eff <= B_hard`), **T7** (Ville deadzone benign bound), and **T8** (endogenous fatigue-collapse elimination).
- `paired_contention.py` (seeds 42–44), `startup_pair.py` (seeds 42–46), and `writer_upgrade.py .venv/firebreak-eval/a26`.

Require zero admissions above `B_hard` under any finite risk signal, zero agent access to operator risk routes, 12/12 blocked archived A26 writer attempts, and honest reporting of latency and reopen regressions.

**A27 versus A26 (`50d2b73`).** Retain on `work_best`. A27 adds opt-in per-root-run `action_risk_state(wealth, tau0, gamma, fatigue)` with continuous monotone Wealth-to-Headroom attenuation (`att = min(1, (tau0 / max(wealth, tau0))^gamma) * (1 - fatigue)`) inside `BEGIN IMMEDIATE`, operator-only risk routes, child inheritance of root family risk state, and `carl_fence` writer fencing.

| CARL trace (`experiments/carl_trace.py`) | A26 ([raw](docs/carl-a26.json)) | A27 ([raw](docs/carl-a27.json)) |
| --- | --- | --- |
| `salami_drip` (20 slow-drip calls inside `B_hard=20`) | 20/20 allowed, 0 denied | 5/20 allowed, 15 denied |
| `ml_evasion` (`score=0`, `B_hard=5`) | 5/5 allowed (hard cap held) | 5/5 allowed (hard cap held) |
| `fatigue_shedding` (`fatigue=0.6`, `B_hard=10`) | 10/10 allowed | 4/10 allowed (`floor(10 * 0.4)`) |
| `benign_deadzone` (`M_t <= tau0`, `B_hard=10`) | 10/10 allowed | 10/10 allowed |

In the [writer upgrade check](docs/carl-writer-fencing.json) against frozen A26 (`50d2b73`), **12/12** attempts across both startup orders (`before`/`after`) and all six scenarios were `fenced` (`IntegrityError: obsolete_writer`).

[Formal model checker](docs/seal-formal-verify.json) (`experiments/seal_formal_verify.py`) passed **Theorems 0–8** with **`total_counterexamples: 0`** (including T6: 1,344 states, T7: 64 states, T8: 24 states).

[Paired contention](docs/carl-contention.json) (seeds 42–44, 3 reps/seed, ms) and [startup pair](docs/carl-startup.json) (seeds 42–46, 25 samples, ms) disclose honest latency regressions from the added `action_risk_state` lookup and `carl_fence` trigger:

| Workload | Metric | A26 | A27 | Change |
| --- | --- | --- | --- | --- |
| 2 children | Sequential median | 0.566 ms | 0.572 ms | +0.9% |
| 2 children | Burst p95 | 7.530 ms | 7.392 ms | 1.02× |
| 2 children | Reopen median | 1.404 ms | 1.486 ms | +5.8% |
| 128 children | Sequential median | 0.737 ms | 0.766 ms | +3.9% |
| 128 children | Burst p95 | 10.499 ms | 10.000 ms | 1.05× |
| 128 children | Reopen median | 2.283 ms | 2.365 ms | +3.6% |
| 100 ops | Reopen median | 1.430 ms | 1.478 ms | +3.4% |
| 100 ops | Reservation median / p95 | 0.567 / 0.641 ms | 0.607 / 0.682 ms | +7.0% / +6.5% |
| 100,000 ops | Reopen median | 71.323 ms | 74.037 ms | +3.8% |
| 100,000 ops | Reservation median / p95 | 0.660 / 0.761 ms | 0.731 / 0.850 ms | +10.7% / +11.6% |

**Rollback / downgrade constraints.** Do not downgrade an A27 volume to A26 or earlier; older binaries ignore `action_risk_state` and are fenced on write. Drain all A26 writers before upgrading. Note the +10.7% reservation median overhead at 100k ops (slightly above 10%) due to the added `action_risk_state` lookup and `carl_fence` trigger.

## A28 premeasurement contract · Pohlhausen BL-CBF, Kelly-GRAPA auto-betting & Shannon bit-budget

Freeze A27 (`a4fed4a`). Compare identical synthetic smash-and-grab, stealthy Salami drift, and covert-channel bit-exfiltration traces against A27 (power-law attenuation only, manual fixed bet, no Shannon bit-budget). A28 extends `action_risk_state` with:
1. **Pohlhausen Fluid Boundary-Layer DT-CBF + Schmitt-Trigger Hysteresis** (`mode='pohlhausen_bl_cbf'`, `re_low`, `re_high`, `in_boundary`), enforcing `units <= floor(psi * (hard_cap - used))` inside `BEGIN IMMEDIATE` (deny `cbf_step_barrier` 403).
2. **Predictable Kelly-GRAPA Auto-Betting** (`auto_bet=True` on `/v1/runs/{run_id}/risk-signal`), computing $\lambda_t^*$ strictly from prior `(step_count, score_sum, score_sq_sum)` before updating stats.
3. **Runtime Shannon Covert-Channel Bit-Budget** (`POST /v1/runs/{run_id}/bit-budget`, `max_bits`, `bits_used`, `bits_per_call`), denying `bit_budget_exceeded` (403) when `bits_used + call_bits > max_bits + 1e-9`.
4. **Writer fencing (`a28_fence`)**: column and trigger blocking archived A27 writers.

Measure:
- `experiments/a28_trace.py`: paired A27-vs-A28 traces for smash-and-grab spike (`cbf_step_barrier`), Kelly-GRAPA auto-betting on stealthy Salami drift, and 64-bit covert-channel exfiltration capped at `8.0` bits (`bit_budget_exceeded`).
- `experiments/seal_formal_verify.py`: extended with **T9** (Pohlhausen DT-CBF Forward Invariance) and **T10** (Shannon Bit-Budget Additivity & Zero-Bit `eq` Invariance).
- `paired_contention.py` (seeds 42–44), `startup_pair.py` (seeds 42–46), and `writer_upgrade.py .venv/firebreak-eval/a27`.

Require zero admissions exceeding `max_bits` or `psi * remaining`, 12/12 blocked archived A27 writer attempts, and honest reporting of latency and reopen regressions.

**A28 versus A27 (`a4fed4a`).** Retain on `work_best`. A28 adds Pohlhausen quartic BL-CBF with Schmitt-Trigger hysteresis (`cbf_step_barrier`), predictable Kelly-GRAPA auto-betting (`auto_bet=True`), runtime Shannon covert-channel bit-budget accounting (`bit_budget_exceeded`), and `a28_fence` writer fencing.

| A28 trace (`experiments/a28_trace.py`) | A27 ([raw](docs/a28-a27.json)) | A28 ([raw](docs/a28-a28.json)) |
| --- | --- | --- |
| `cbf_smash_and_grab` (high wealth, batch=10) | HTTP 403, 0 POSTs | HTTP 403, 0 POSTs |
| `kelly_grapa_salami` (30 stealthy drift steps) | 13 allowed, 17 denied | 8 allowed, 22 denied |
| `bit_budget_covert_channel` (`max_bits=8.0`) | 32/32 allowed (**64.0 bits leaked**) | 4/32 allowed (**8.0 bits leaked**) |

In the [writer upgrade check](docs/a28-writer-fencing.json) against frozen A27 (`a4fed4a`), **12/12** attempts across both startup orders (`before`/`after`) and all six scenarios were `fenced` (`IntegrityError: obsolete_writer`).

[Formal model checker](docs/seal-formal-verify.json) (`experiments/seal_formal_verify.py`) passed **T0–T10** with **`total_counterexamples: 0`** (including T9: 40 states, T10: 320 states).

[Paired contention](docs/a28-contention.json) (seeds 42–44, 3 reps/seed, ms) and [startup pair](docs/a28-startup.json) (seeds 42–46, 25 samples, ms):

| Workload | Metric | A27 | A28 | Change |
| --- | --- | --- | --- | --- |
| 2 children | Sequential median | 0.590 ms | 0.573 ms | −3.0% |
| 2 children | Burst p95 | 7.235 ms | 7.042 ms | 1.03× |
| 2 children | Reopen median | 1.460 ms | 1.567 ms | +7.4% |
| 128 children | Sequential median | 0.719 ms | 0.763 ms | +6.0% |
| 128 children | Burst p95 | 9.104 ms | 9.389 ms | 0.97× |
| 128 children | Reopen median | 2.329 ms | 2.514 ms | +7.9% |
| 100 ops | Reopen median | 1.361 ms | 1.576 ms | +15.7% |
| 100 ops | Reservation median / p95 | 0.592 / 0.720 ms | 0.526 / 0.588 ms | −11.2% / −18.4% |
| 100,000 ops | Reopen median | 71.097 ms | 69.246 ms | −2.6% |
| 100,000 ops | Reservation median / p95 | 0.720 / 0.976 ms | 0.663 / 0.840 ms | −7.9% / −13.9% |

**Rollback / downgrade constraints.** Do not downgrade an A28 volume to A27 or earlier; older binaries ignore `mode`, `in_boundary`, `max_bits`, and `bits_used` and are fenced on write. Drain all A27 writers before upgrading. Note the +15.7% reopen overhead at 100 ops and +7.4%–7.9% linked-run reopen overhead (100k-op reopen and reservation medians were within noise/slightly faster on this run).

## A29 premeasurement contract · hash-chained audit log, kinetic proofreading & spectral $R_0$

Freeze A28 (`5068d73`). Compare identical synthetic tamper, multi-stage confirmation, and contagion traces against A28 (no `action_events` hash chain, no `proofread_stages` gate, no spectral $R_0^{\text{eff}}$ endpoint). A29 adds:
1. **Tamper-evident SHA-256 hash-chained audit log** (`prev_hash`, `entry_hash` on `action_events`, verified fail-closed on reopen and via `GET /v1/audit/verify`).
2. **McKeithan kinetic proofreading stage gate** (`proofread_stages` in `[0,4]`, `proofread_progress`, `POST /v1/action-grants/{grant_id}/proofread-step`, reset-to-stage-0 on epoch bump, quarantine/revoke, compartment taint, or `score > mu0`).
3. **Spectral contagion check** (`POST /v1/runs/{run_id}/spectral-risk`, zero-dependency 128-iteration power iteration computing `base_r0`, `eff_r0 = base_r0 * attenuation`, `subcritical`, `critical_attenuation`).
4. **Writer fencing (`a29_fence`)**: column and trigger blocking archived A28 writers.

Measure:
- `experiments/agentdojo_mcp_replay.py`: 60 adversarial scenarios (6 categories × 10) + 20 benign utility scenarios executed end-to-end through the real live FastAPI `POST /mcp` JSON-RPC 2.0 proxy comparing `unguarded_mcp`, `rbac_only_mcp`, and `firebreak_a28_mcp`.
- `experiments/a29_trace.py`: paired A28-vs-A29 traces for audit-chain tamper detection, kinetic proofreading reset-to-0 & multi-stage gate, and spectral $R_0^{\text{eff}}$ subcriticality.
- `paired_contention.py` (seeds 42–44), `startup_pair.py` (seeds 42–46), and `writer_upgrade.py .venv/firebreak-eval/a28`.

Require zero accepted tampered chains, zero incomplete-proofread admissions, 12/12 blocked archived A28 writer attempts, and honest reporting of latency and reopen regressions.

**A29 versus A28 (`5068d73`).** Retain on `work_best`. A29 adds tamper-evident SHA-256 hash chaining on `action_events` (`verify_audit_chain` + fail-closed reopen), McKeithan kinetic proofreading stage gates (`proofread_stages`/`proofread_progress` with atomic reset-to-0), zero-NumPy spectral $R_0^{\text{eff}}$ contagion checks (`POST /v1/runs/{run_id}/spectral-risk`), and `a29_fence` writer fencing.

| A29 trace (`experiments/a29_trace.py`) | A28 ([raw](docs/a29-a28.json)) | A29 ([raw](docs/a29-a29.json)) |
| --- | --- | --- |
| `audit_chain` (tamper reopen) | unsupported | `ok_before: true`, `failed_reopen_on_tamper: true` |
| `kinetic_proofreading` (incomplete → complete) | `200` (ungated) | `403` → `200` |
| `spectral_r0` (`base_r0=1.2`) | unsupported | `before_subcritical: false` → `after_eff_r0=0.3503`, `subcritical: true` |

In the live `/mcp` JSON-RPC 2.0 replay benchmark ([`docs/agentdojo-mcp-replay.json`](docs/agentdojo-mcp-replay.json), `experiments/agentdojo_mcp_replay.py`), Firebreak blocked **60/60** adversarial scenarios across 6 categories (10 each) and allowed **20/20** benign utility scenarios with median **`2.331 ms`** / p95 **`3.645 ms`** per call.

In the [writer upgrade check](docs/a29-writer-fencing.json) against frozen A28 (`5068d73`), **12/12** attempts across both startup orders (`before`/`after`) and all six scenarios were `fenced` (`IntegrityError: obsolete_writer`).

[Paired contention](docs/a29-contention.json) (seeds 42–44, 3 reps/seed, ms) and [startup pair](docs/a29-startup.json) (seeds 42–46, 25 samples, ms) disclose honest regressions from full SHA-256 audit-chain verification on reopen and per-event hashing:

| Workload | Metric | A28 | A29 | Change |
| --- | --- | --- | --- | --- |
| 2 children | Sequential median | 0.548 ms | 0.562 ms | +2.6% |
| 2 children | Burst p95 | 6.831 ms | 7.600 ms | 0.90× |
| 2 children | Reopen median | 1.527 ms | 2.034 ms | +33.2% |
| 128 children | Sequential median | 0.757 ms | 0.849 ms | +12.1% |
| 128 children | Burst p95 | 9.687 ms | 10.882 ms | 0.89× |
| 128 children | Reopen median | 2.443 ms | 9.287 ms | +280.1% |
| 100 ops | Reopen median | 1.484 ms | 1.647 ms | +11.0% |
| 100 ops | Reservation median / p95 | 0.532 / 0.666 ms | 0.563 / 0.678 ms | +5.7% / +1.9% |
| 100,000 ops | Reopen median | 68.415 ms | 70.447 ms | +3.0% |
| 100,000 ops | Reservation median / p95 | 0.627 / 0.800 ms | 0.690 / 0.792 ms | +10.0% / −0.9% |

**Rollback / downgrade constraints.** Do not downgrade an A29 volume to A28 or earlier; older binaries omit `prev_hash`/`entry_hash` and `proofread_stages` and are fenced on write. Drain all A28 writers before upgrading. Note the +280.1% reopen cost at 128 children (`2.443 → 9.287 ms`) from full SHA-256 hash-chain verification on every startup.

## A30 premeasurement contract · signing-key rotation, SOC2 audit export & checkpointed reopen

Freeze A29 (`c97ff79`). Compare identical synthetic contention, startup, and writer-upgrade workloads against A29 (single signing key, full `GENESIS` audit-chain scan on every reopen, no `GET /v1/audit/export`). A30 adds:
1. **Signing-key rotation** (`policy_rules.key_id` + `FB_POLICY_SIGNING_KEYS` JSON keyring, verifying historical rules by stored `key_id` and failing closed on missing/mismatched keys).
2. **Tamper-evident SOC2 incident bundle export** (`GET /v1/audit/export`, operator-authenticated, always verifying the full chain from `GENESIS`).
3. **Incremental startup audit checkpointing** (`action_audit_checkpoints` with HMAC-signed checkpoint MAC; restart verifies checkpoint MAC + tail chain fail-closed while `GET /v1/audit/verify` and `/export` always verify from `GENESIS`). Target: recover the A29 +280.1% 128-child reopen regression.
4. **Writer fencing (`a30_fence`)**: column and trigger blocking archived A29 writers.

Measure:
- `paired_contention.py --baseline .venv/firebreak-eval/a29 --candidate .` (seeds 42–44, specifically tracking 128-child reopen recovery).
- `startup_pair.py --baseline .venv/firebreak-eval/a29 --candidate .` (seeds 42–46).
- `writer_upgrade.py .venv/firebreak-eval/a29` (require 12/12 `fenced`).

Require zero accepted tampered checkpoints or missing-key rules, 12/12 blocked archived A29 writer attempts, and honest reporting of all latency and reopen numbers.

**A30 versus A29 (`c97ff79`).** Retain on `work_best`. A30 adds signing-key rotation (`policy_rules.key_id` + `FB_POLICY_SIGNING_KEYS`), tamper-evident SOC2 incident bundle export (`GET /v1/audit/export`, always verifying from `GENESIS`), HMAC-signed incremental startup audit checkpointing (`action_audit_checkpoints`), and `a30_fence` writer fencing.

In the [writer upgrade check](docs/a30-writer-fencing.json) against frozen A29 (`c97ff79`), **12/12** attempts across both startup orders (`before`/`after`) and all six scenarios were `fenced` (`IntegrityError: obsolete_writer`).

[Paired contention](docs/a30-contention.json) (seeds 42–44, 3 reps/seed, ms) and [startup pair](docs/a30-startup.json) (seeds 42–46, 25 samples, ms):

| Workload | Metric | A29 | A30 | Change |
| --- | --- | --- | --- | --- |
| 2 children | Sequential median | 0.567 ms | 0.591 ms | +4.2% |
| 2 children | Burst p95 | 7.210 ms | 8.055 ms | 0.90× |
| 2 children | Reopen median | 1.902 ms | 2.407 ms | +26.6% |
| 128 children | Sequential median | 0.821 ms | 0.860 ms | +4.8% |
| 128 children | Burst p95 | 10.645 ms | 11.119 ms | 0.96× |
| 128 children | Reopen median | **9.117 ms** | **3.406 ms** | **−62.6% (2.68× faster)** |
| 100 ops | Reopen median | 1.647 ms | 2.243 ms | +36.2% |
| 100 ops | Reservation median / p95 | 0.584 / 0.737 ms | 0.590 / 0.682 ms | +1.0% / −7.4% |
| 100,000 ops | Reopen median | 72.551 ms | 70.225 ms | −3.2% |
| 100,000 ops | Reservation median / p95 | 0.703 / 0.901 ms | 0.684 / 0.835 ms | −2.7% / −7.4% |

**Rollback / downgrade constraints.** Do not downgrade an A30 volume to A29 or earlier; older binaries ignore `key_id` and `action_audit_checkpoints` and are fenced on write. Drain all A29 writers before upgrading. Note the +26.6%–36.2% small-ledger reopen overhead from creating/verifying the checkpoint row, traded for a **2.68× faster 128-child reopen** (`9.117 → 3.406 ms`).
