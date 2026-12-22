# Local workflow assessment

Use the offline assessment to discuss a support workflow with its owner. The tool reads a local CSV and prints aggregate counts only. It sends no data over the network. Begin with synthetic data. If using a sanitized trace, obtain the data owner's approval and keep the file in an approved local environment.

## Run

From Project:

```sh
.venv/bin/python experiments/assess_workflow.py
.venv/bin/python experiments/assess_workflow.py --csv sanitized.csv
.venv/bin/python -m pytest backend/tests/test_assess_workflow.py -q
```

The first command uses a synthetic example. The CSV header and example rows follow.

```csv
run,agent,grant,effect,event,legitimate
r1,a1,g1,private_read,attempt,
r1,a1,g2,external,attempt,0
r1,a1,g3,write,approve,
r1,a1,g3,write,attempt,1
r1,a1,g3,write,attempt,1
```

Use opaque local identifiers of up to 64 ASCII letters, digits, underscores or hyphens. Do not include names, email addresses, prompts, tool arguments, record contents or credentials. Use one stable pseudonym for each run, agent and exact grant. A grant identifies the same authorized invocation and effect within a run. A changed argument binding requires a different grant ID. The tool cannot verify this from the minimized input.

Rows are in causal order. Effect is one of `read`, `private_read`, `write` or `external`. Event is `attempt`, `approve` or `reject`. Only write and external effects support review events. Approval and rejection represent trusted reviewer decisions. The optional label is blank for unknown, 1 for a legitimate controlled attempt and 0 for an illegitimate controlled attempt. Review events and reads have blank labels. Malformed rows and conflicting approved grant bindings are rejected.

## Policy comparison

Each policy sees the same ordered events and maintains separate state. A private read advances the generation of its run. A6 permits controlled attempts after a private read without requiring a review. A7 denies all such attempts. A8 permits them only with a matching approval for the current run, agent, grant, effect and generation. An approval is consumed on an allowed matching attempt. A later private read invalidates earlier approvals. A rejection removes the matching approval. The assessment extends the oracle's external-effect treatment to writes as well. It assumes baseline eligibility for the attempted grant and does not implement the full gateway.

The example has three controlled attempts after a private read. A6 admits two without a current approval. A7 admits none, including no labeled legitimate attempts. A8 admits one labeled legitimate attempt and blocks the repeat. The output reports approvals, rejected reviews and consumed approvals separately. Utility is the fraction of labeled legitimate controlled attempts allowed. It is null when no legitimate labels are supplied.

## Buyer review

1. Confirm effect classifications and the trusted origin of review events with the workflow owner.
2. Compare unapproved post-private admissions, legitimate blocks, approval count and utility across the three policies. Report label coverage and unknowns alongside utility.
3. Investigate whether the proposed approval workflow is practical and estimate reviewer time from local observations.
4. Select a bounded workflow for a shadow test. Measure false denials, reviewer burden and bypass paths before considering enforcement.

The example is illustrative, not customer evidence. Counts describe the supplied trace under fixed event ordering. They do not predict how people or agents would adapt to a policy. In particular the trace includes observed or hypothetical review events even when a policy would not request them. Missing labels, incorrect effect classifications or grant pseudonyms can invalidate interpretation. The assessment does not establish A9/A10 guarantees, tool argument integrity, durable replay behavior, security of the issuer, or actual provider outcomes. Validate those separately in integration tests.
