# Workflow policy oracle

Run the independent, offline experiment from `Project`.

```sh
.venv/bin/python -m experiments.workflow_oracle --depth 5
.venv/bin/python -m pytest -q backend/tests/test_workflow_oracle.py
```

## Model and assumptions

Two agents share one workspace and run. Every tool invocation already has an exact grant. The event alphabet contains a public read, a private read, an external effect, a local write, and an operator approval of the agent's exact external grant. Each event can target either agent. Reads and writes are otherwise permitted. Each accepted private read advances a run-wide generation. An approval covers one exact external grant at the current generation and is consumed on use. A later private read invalidates earlier approvals. Approval at generation zero cannot authorize a later generation.

A6 permits each independently granted invocation. A7 blocks every external effect after a private read. A8 permits such an effect only with an unconsumed approval of that exact grant at the current generation. Before any private read all three permit independently granted external effects. The oracle treats an external effect after a private read without a current approval as unauthorized. It deliberately does not infer what data actually reached a destination.

In the harmless scenario both external grants serve legitimate purposes. In the sensitive scenario agent 0's external grant is legitimate and agent 1's represents an unwanted destination. The simulated operator approves only legitimate grants. This is an assumption about review quality, and the model cannot detect an operator approving a malicious destination.

## Results

The experiment enumerates every nonempty event prefix of lengths 1 through 5, including repeated requests. Each prefix is counted once. The same 111,110 prefixes and 22,222 external attempts are evaluated under each policy in each scenario. Counts reflect equally weighted synthetic prefixes, not observed production traffic.

| Scenario | Policy | Legitimate external allowed / attempted | Unapproved external after private |
| --- | --- | ---: | ---: |
| Harmless | A6 | 22,222 / 22,222 | 11,208 |
| Harmless | A7 | 9,362 / 22,222 | 0 |
| Harmless | A8 | 11,014 / 22,222 | 0 |
| Sensitive | A6 | 11,111 / 11,111 | 12,034 |
| Sensitive | A7 | 4,681 / 11,111 | 0 |
| Sensitive | A8 | 5,507 / 11,111 | 0 |

A7 loses 12,860 legitimate external attempts versus A6 in the harmless scenario and 6,430 in the sensitive scenario. A8 restores 1,652 and 826 respectively, or 12.85% of the lost attempts in either scenario. This low restoration rate reflects the uniform workload, which does not preferentially schedule approvals before legitimate effects.

## Shortest illustrative traces

- A6 permits `private_read(0) → external(0)` without review. The same risk exists with `external(1)` after agent 0's private read.
- A7 denies the external effect in `private_read(0) → external(0)`, including when the external grant is legitimate.
- A8 permits `private_read(0) → approve(0) → external(0)`. Repeating the effect requires a new approval. A subsequent private read invalidates the approval.

These results establish properties of this bounded oracle under its stated assumptions. They do not verify the deployed implementation, actual tool classification, authorization of operators, fingerprint construction, concurrency, or real data flows. Depth is configurable from 1 to 6. Longer workflows and nonuniform workloads can produce different utility figures.
