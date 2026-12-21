# Offline review triage experiment

This experiment uses synthetic data only. Scores rank cases for optional manual review. They never authorize, deny, delay or execute a payment. The deterministic refund gateway remains the enforcement boundary.

## Reproduce

From Project, run `.venv/bin/python experiments/triage.py` and `.venv/bin/python -m pytest backend/tests/test_triage.py -q`. The script uses only the Python standard library. No production data, network calls or model service are involved.

## Design

Each synthetic row represents a refund proposal at decision time. Features are bounded amount and prior velocity, a new-customer flag, a policy-exception flag and a reason-change flag. These stand in for values available before review. No reviewer outcome or post-refund state enters the features. The label is a simulated reviewer escalation drawn from a Bernoulli distribution. The generator uses a logistic probability with known coefficients. Later days have more new customers and reason changes, and a changed label relationship. Real reviewers may disagree and actual patterns may differ substantially.

Train on days 0–15 and evaluate once on days 16–23. Seed 731 generates 80 rows per day. The fixed heuristic scores amount, velocity, new customer and exception with hand-set weights. The learned model uses all five features. This compares the entire proposed scorer against its immediate fixed predecessor, so any improvement cannot be attributed solely to learning. A future ablation should match features.

For feature vector x, the probability is sigmoid(b + w·x), where sigmoid(z) = 1 / (1 + exp(-z)). Full-batch gradient descent minimizes mean binary cross-entropy plus 0.015 × ||w||² / 2. The intercept is unpenalized. Training uses 1,600 steps at rate 0.3 and zero initialization. No holdout tuning is performed. Coefficients in feature order are 0.4599, 1.2059, 0.4541, 0.9775 and 0.6279, with intercept -2.5369. These describe associations in the simulated sample.

## Results

The training set has 1,280 rows. The holdout has 640 rows and 163 positive labels. Review capacity is the top 20% of the holdout, or 128 cases. Precision is positives among reviewed cases. Recall is positives found divided by all positives. AP is average precision over ranked results. Brier is mean squared probability error, where lower is better. The heuristic probability mapping is fixed and uncalibrated.

| Metric | Fixed heuristic | Learned |
| --- | ---: | ---: |
| Precision at capacity | 0.5859 | 0.6484 |
| Recall at capacity | 0.4601 | 0.5092 |
| AP | 0.6084 | 0.6322 |
| Brier | 0.1516 | 0.1532 |

The learned scorer finds 83 positives versus 75 at the same capacity. Its Brier score worsens slightly, so the scores should not be treated as calibrated risk estimates.

Paired bootstrap resamples whole days with replacement, using 500 replicates and seed 82. The approximate percentile 95% intervals for learned minus heuristic are

| Metric | Interval |
| --- | --- |
| Precision | 0.0000 to 0.1094 |
| Recall | 0.0000 to 0.0850 |
| AP | -0.0067 to 0.0521 |
| Brier | -0.0039 to 0.0081 |

Only eight held-out day groups are available. These intervals reflect resampling this synthetic holdout, with fitted weights held fixed. They do not capture training uncertainty, new organizations or real-world distribution shifts. The simulated rows lack shared day-level shocks, so grouping is a precaution and does not validate real dependence.

## Decision and failure analysis

Predeclare a promotion rule for a future shadow evaluation. Require a positive lower bound for precision improvement at fixed capacity, no material Brier deterioration (at most 0.005), and no material reduction in legitimate case review. Reject promotion here because the precision interval touches zero. Retain the heuristic as an offline comparator. No scorer is deployed. The AP interval also crosses zero. The synthetic gain is a reason to test further.

Feature availability, missing values and changed reviewer policy can invalidate the ranking. A high score can arise from legitimate exceptional cases. Low scores can miss novel patterns. Reviewers must be able to examine the underlying evidence and override queue order. Before any real deployment, establish privacy controls, agreed labels and independent time splits, measure subgroup errors and reviewer workload, and run shadow evaluation against the existing queue. Maintain a rollback to the fixed heuristic. A separate security test must verify that scores cannot alter payment authorization.
