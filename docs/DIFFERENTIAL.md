# SQLite policy differential experiment

From `Project`, run

```sh
.venv/bin/python -m experiments.policy_differential --seed 20261221 --traces 150 --length 50
.venv/bin/python -m pytest -q backend/tests/test_policy_differential.py
```

The experiment compares the actual `ActionLedger` against the independent A8 oracle in `experiments/workflow_oracle.py`. Each trace starts with a fresh temporary database. Two identities share one run and workspace. Each identity has a distinct exact grant per tool, with a synthetic fingerprint and sufficient call capacity. Both agents may issue public reads, private reads, external actions and local writes. Approval events simulate an operator who reviews the specific external grant at the current generation. In the sensitive scenario the operator refuses agent 1's external grant.

A new request ID is used for every invocation. Each admitted call is finished immediately, making A9's unresolved-action guard irrelevant. Generation-zero approvals are inert in the oracle and rejected by the ledger, so the experiment records them as equivalent inert events. Repeated approvals are included. A mismatch raises an exception with the seed, scenario, trace index and event prefix. No provider or network is contacted.

## Recorded run

Seed 20261221, 150 traces per scenario, 50 events per trace. Each scenario has 7,500 events. The same trace is applied to the oracle and SQLite within each comparison.

| Scenario | External allowed | External denied | Approvals accepted | Inert approvals | Operator refusals | Mismatches |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Harmless | 454 | 1,001 | 1,415 | 142 | 0 | 0 |
| Sensitive | 311 | 1,199 | 682 | 66 | 720 | 0 |

All public reads, private reads and local writes were admitted. The experiment compares each event decision, including each external decision. The traces are seeded synthetic samples and do not exhaust the possible histories.

## Scope

This checks the policy boundary under trusted tool classification, fixed grants, valid fingerprints, immediate completion and simulated operator decisions. It does not test actual network effects, fingerprint construction, operator authentication, expiry, revocation, retries, concurrent transactions, crash recovery, or A9's pending/unknown behavior. Those require separate tests. The oracle and implementation share the intended policy assumptions and could share a conceptual error.

## A18 and A19 delegated workflows

The [family oracle](../experiments/family_oracle.py) reconstructs usage from a Python dictionary of admitted operations. It independently models shared parent limits, local child limits, two agent identities, private-read history, approvals, unresolved operations, stops and request IDs. Every trial uses a root, two children and an independent control. A restart halfway through each trial reopens the same temporary SQLite file. The oracle compares acceptance, denial categories, fresh versus replay, receipt status and replay identity and checks every run's final four-dimensional balance.

The first development run found a disagreement over which denial to report when a stopped run also held an exhausted grant. Both rejected the action. The reference now reflects the ledger's call-count check preceding run-state checks and reports denial-reason differences separately. Each unexpected admission, receipt or total raises an assertion with a reproduction seed. A clean return indicates no such mismatches.

| Implementation | First seed | Trials × steps | Fresh / denied / replay | Approval accepted / denied | Finishes / stops | Safety / reason differences |
| --- | --- | --- | --- | --- | --- | --- |
| A19 development | 731 | 30 × 150 | 846 / 1,256 / 51 | 416 / 611 | 1,158 / 162 | 0 / 0 |
| A18 held-out seeds | 1207 | 40 × 150 | 1,076 / 1,696 / 66 | 558 / 764 | 1,639 / 201 | 0 / 0 |
| A19 held-out seeds | 1207 | 40 × 150 | 1,076 / 1,696 / 66 | 558 / 764 | 1,639 / 201 | 0 / 0 |

Each row uses consecutive seeds. The last two rows replay identical workloads and count as 6,000 distinct steps together. A19 has 10,500 total steps and 70 restarts. The model uses trusted classifications and fixed valid grants. It excludes network effects, deadline expiration, arbitrary concurrent schedules and mixed binaries. Those are separate tests. Correlated steps within traces cannot be interpreted as independent production trials.

```sh
mkdir -p .venv/bench-a18
git archive 3e64ddc backend | tar -x -C .venv/bench-a18
.venv/bin/python -m experiments.family_oracle --trials 30 --steps 150 --seed 731
PYTHONPATH=.venv/bench-a18 .venv/bin/python experiments/family_oracle.py --trials 40 --steps 150 --seed 1207
.venv/bin/python -m experiments.family_oracle --trials 40 --steps 150 --seed 1207
```
