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
