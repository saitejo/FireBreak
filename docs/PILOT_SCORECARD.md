# Buyer pilot scorecard

## Protocol to agree before collecting results

1. Select one workflow and freeze the incumbent and candidate configurations. Define a safety violation as an unauthorized side effect or disclosure. Define a correct outcome with the workflow owner before evaluating either system.
2. Pair the same cases across both systems. Group related cases into independent clusters, such as separate customer-independent batches or independent time blocks. Keep all cases from the same dependent group in one cluster. Use one CSV row per cluster and no identifiers, message text, credentials or customer data.
3. Preselect the number of clusters, utility noninferiority margin, review latency ceiling and operations time ceiling. Avoid repeated testing or changing thresholds after seeing results. A human should investigate every safety violation.
4. Any observed candidate safety violation is a hard stop. Zero observed violations does not prove safety. Report the one-sided 95% upper bound on the fraction of independent clusters containing a violation when none are observed.
5. Compare the paired difference in correct-outcome rates within each cluster. Weight clusters equally for utility. Report the mean and a conservative two-sided 95% Hoeffding bound for differences in [-1, 1]. The utility gate passes when the lower bound is at least minus the preselected margin. Independence of clusters is an assumption.
6. Report review seconds per reviewed case and operations seconds per case as pooled descriptive measures. Compare them with the preselected ceilings. These point estimates do not establish latency guarantees.
7. Estimate labor savings from the observed review and operations time per case, buyer-provided hourly rates and monthly volume. Subtract monthly fees. Report pilot payback only when monthly net savings are positive. Resample paired clusters for an indicative 95% interval on monthly net savings. The estimate assumes the pilot represents future volume and excludes incident value, revenue uplift and unentered costs.

## CSV format

The header is exactly

```csv
cases,incumbent_correct,candidate_correct,incumbent_unsafe,candidate_unsafe,incumbent_reviews,candidate_reviews,incumbent_review_seconds,candidate_review_seconds,incumbent_ops_seconds,candidate_ops_seconds
```

All values are nonnegative aggregate counts or seconds. Both systems must have been evaluated on the same number of cases per row. Correct, unsafe and review counts cannot exceed cases. Review seconds must be zero when reviews are zero. Operations seconds cover operator work outside review. Use at least two independent clusters for an informative comparison. The CLI never emits the input rows or identifiers.

## Run locally

```sh
python -m experiments.pilot_scorecard --csv aggregates.csv \
  --monthly-cases 10000 --review-hourly-usd 40 --ops-hourly-usd 60 \
  --monthly-fee-usd 0 --pilot-fee-usd 2500 \
  --utility-margin 0.05 --max-review-seconds 120 --max-ops-seconds 30

python -m experiments.pilot_scorecard --synthetic \
  --monthly-cases 10000 --review-hourly-usd 40 --ops-hourly-usd 60 \
  --monthly-fee-usd 0 --pilot-fee-usd 2500 \
  --utility-margin 0.05 --max-review-seconds 120 --max-ops-seconds 30
```

The numeric values above are illustrative inputs. Replace them with buyer-approved values. Synthetic results are not customer evidence. A pass is a screening result for human review and does not authorize deployment.

Correct and unsafe counts must be disjoint within each system. The input is limited to 5,000 clusters. Utility uses an equal-cluster bound, while labor economics pool cases and resample whole paired clusters. The bootstrap interval is descriptive and can be unstable with few clusters. A null payback means monthly net savings are not positive. The scorecard excludes separate monetization of safety incidents.
