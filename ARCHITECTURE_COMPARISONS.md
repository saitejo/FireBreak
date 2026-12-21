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
