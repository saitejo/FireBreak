# Shared workflow exposure reference model

This is a separate, synthetic architecture experiment. It does not change the gateway or assert that production enforces a shared budget.

## Model

Let the ordered dimensions be read, private read, write and external. Fix an immutable vector B of four nonnegative integer limits. Each grant is bound to one run, agent and effect. A request costs a positive integer number of units in its effect dimension. Units are abstract and need a trusted definition before deployment. Different dimensions cannot borrow from each other.

For run r and effect e, let S(r,e) be the sum of units of all fresh admitted reservations. A pending, unknown or completed operation contributes equally. A replay of the same scoped request contributes zero. Reusing its key with a different grant or cost is a conflict. A receipt transition changes status only. No reconciliation returns credit.

The independent policy checks each grant's own gross spend against B[e]. The shared policy also requires S(r,e) + cost ≤ B[e] before a fresh reservation. All agents and grants in the run share this bound. Different runs have independent balances. The model assumes valid trusted grant issuance and fixed effect classification.

## Safety argument

Initially S(r,e) = 0 ≤ B[e]. For a fresh admission, the shared check permits an increase only when the resulting value is at most B[e]. Other dimensions and runs are unchanged. Denials, replays and receipt transitions leave all balances unchanged. By induction, each component stays within its cap for every finite event sequence. The proof assumes serialized atomic check-and-reserve and durable state. It does not establish those properties in a real database or distributed system.

An independent per-grant limit cannot imply the run limit. Two agents with separate external grants of capacity one can each spend one unit. Their total is two. A shared cap of one admits only the first. If both calls are legitimate, the second is a false denial relative to that workload. A cap of two permits both, with a correspondingly larger exposure bound. A failed or unknown call also consumes capacity, so recovery and future work can be constrained.

## Reproduce

From Project:

```sh
.venv/bin/python experiments/exposure_oracle.py
.venv/bin/python -m pytest backend/tests/test_exposure_oracle.py -q
```

The default enumerates 1,296 length-four request traces from six fixed requests, with two agents and all four effects. Caps are (2, 2, 1, 1). Repeated requests are replays. The independent policy admits 4,026 requests across traces and violates the run cap in 580 traces. The shared policy admits 3,422 and violates the cap in zero traces. These are exhaustive counts for this small alphabet and depth, not estimated production rates. Randomized tests additionally exercise variable costs and receipt transitions.

## Limits

The comparison holds the offered trace fixed. Agents may adapt to denials, and the model has no time windows, refunds, grant expiry, authorization policy, handler side effects or concurrency. The vector does not bound actual financial loss or information disclosure unless unit definitions correspond to those risks. Separate runs can accumulate unlimited aggregate exposure. A compromised issuer, dishonest cost attribution or mislabeled effect can defeat the intended business limit. Production would require transactional reservation, durable replay keys, restart and race testing, run identity governance and a documented migration strategy.
