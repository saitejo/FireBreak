# Trace-based capacity sizing

This offline calculation sizes a token bucket for a complete chronological trace of fresh reservation attempts. It assumes a full bucket initially, fixed refill D/86,400 cents per second, integer-second timestamps and positive integer-cent amounts. It independently checks gross UTC-day demand and peak unresolved exposure. It provides no permission to raise a risk limit.

## Derivation

Let W be the amount of missing bucket credit in cent-seconds. Just before attempt i, debt is max(0, W_(i-1) − D × (t_i − t_(i-1))). After the attempt, add 86,400 × amount_i. Starting full gives W_0 = 0. A capacity B cents admits all attempts exactly when W_i ≤ 86,400 × B at every step. Thus the smallest integer capacity is ceil(max W_i / 86,400). The debt recurrence is independent of B because idle refill saturates at a full bucket. It takes O(n) time and O(1) additional space on sorted input.

Equivalently, the peak debt is the largest value of 86,400 × sum(amount_i … amount_j) − D × (t_j − t_i) over contiguous intervals. The quadratic oracle enumerates these intervals. The test suite compares 500 seeded random traces against it.

Daily demand is grouped by floor(time_s / 86,400). The exposure calculation adds each reservation until its known resolution time. Earlier reservations resolved at a timestamp release before new attempts at that timestamp. New attempts with equal timestamps follow CSV order, and an immediately resolved attempt contributes to the instantaneous peak before release. Blank resolution means outstanding indefinitely. The release heap costs O(n log n) time and O(n) space in the worst case.

## Run

From Project:

```sh
.venv/bin/python experiments/sizing.py --daily 24000 --unresolved-limit 24000
.venv/bin/python experiments/sizing.py --csv sanitized.csv --daily 24000 --unresolved-limit 24000
.venv/bin/python -m pytest backend/tests/test_sizing.py -q
```

The local CSV must contain exactly the columns `time_s,amount_cents,resolved_s` in that order. Use integer Unix seconds, positive integer cents and an empty resolution field for unresolved attempts. Rows must be in chronological order. Include no names, identifiers or payment details. The program does not upload data.

The default synthetic midnight trace requests 24 × 1,000 cents just before midnight and 24 × 1,000 just after. With D = 24,000, the minimum bucket is 48,000 cents. The largest gross UTC day is 24,000 cents and fits the daily cap. All receipts arrive later, so peak unresolved is 48,000 cents and fails a 24,000-cent unresolved limit. Raising bucket capacity alone cannot admit the trace under that unresolved limit.

## Interpretation

The ledger charges bucket credit for a fresh reservation even if preflight later declines. Idempotent replays do not consume new credit. Supply one row per fresh attempt to model gross demand, excluding replays and attempts rejected before reservation. To evaluate an offered workload, include fresh requests that would otherwise be denied by the caps and supply hypothetical resolution times explicitly. Gross daily demand is conservative relative to ledger daily spend, which releases declined amounts. The script does not model grant eligibility, per-grant limits, retries, provider settlement or actual policy denials. In the ledger, submitted or declined receipts release unresolved exposure, while unknown outcomes remain outstanding.

This is an exact result for the supplied assumptions and trace, with no statistical confidence guarantee for future traffic. Missing or delayed receipts can increase exposure substantially. Compare multiple independent periods and stress scenarios, including delayed receipts and bursts. Choose limits from tolerated financial exposure and operational capacity. A larger bucket increases burst exposure, while a smaller bucket can deny legitimate work. If any independent cap fails, no bucket size alone can admit the entire trace.

The gateway requires B ≤ D. If the minimum computed capacity exceeds D, the offered trace is infeasible under that configuration, even if each individual UTC day fits. The sizing output reports this separately from the gross daily check.
