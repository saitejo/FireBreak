# Review queue experiment

Run locally from `Project`.

```sh
.venv/bin/python -m experiments.review_queue --seed 20261221 --replications 20 --staff 1 2 4
.venv/bin/python -m pytest -q backend/tests/test_review_queue.py
```

## Design

This discrete-event simulation compares A7 blocking with A8 reviews under FIFO and earliest-deadline-first (EDF). Each synthetic request is legitimate and has its own exact external grant. Each run begins public. An external request before any private read is allowed immediately. After a private read, A7 blocks the request and A8 requires a one-use approval for the current run generation. A new private read invalidates an approval. The simulated approval lasts at most 300 seconds and cannot outlive the request deadline. Each request is attempted once. A request whose generation changes while waiting or after approval is abandoned without resubmission.

Both schedulers skip requests whose generation has changed or whose known review duration and dispatch delay cannot fit the deadline or approval lifetime. FIFO selects the oldest queued request. EDF selects the earliest dispatch deadline, calculated as the request deadline minus its dispatch delay. Review is nonpreemptive. This comparison assumes perfect knowledge of review duration and dispatch delay. Real estimates would be uncertain.

Each replication generates 30 minutes of Poisson arrivals at 0.22 requests per second across 20 runs. Private reads are exogenous Poisson processes, with a first-read rate of 0.025 per second and subsequent rate of 0.015 per second per run. Review duration is lognormal with approximately eight seconds mean, capped at 30 seconds. Dispatch delay is uniform from 1 to 5 seconds for 75% of requests and from 40 to 380 seconds otherwise. Request deadlines are uniform from 60 to 480 seconds after arrival. Private reads are generated for another 600 seconds after arrivals stop. The queue drains fully.

The same trace is used for all policies and staffing levels in each replication. Reported intervals use a normal approximation across independent replication means. Policy differences are paired within replication. Latency percentiles are computed over allowed requests in each replication, then averaged across replications.

## Recorded results

Twenty replications, seed 20261221. Allow rates include all requests. Seconds are reviewer work per 30-minute arrival period, including work completed after that period. Wasted seconds are review time spent on requests ultimately blocked. Stale counts include generation changes during review or between approval and dispatch.

| Staff | Policy | Allow rate | Review seconds | Wasted seconds | Stale reviews | Mean run p95 latency |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | A7 | 2.47% | 0 | 0 | 0 | 0 s |
| 1 | FIFO | 45.01% | 1,767 | 481 | 54.25 | 69.65 s |
| 1 | EDF | 42.94% | 1,775 | 555 | 63.00 | 105.21 s |
| 2 | A7 | 2.47% | 0 | 0 | 0 | 0 s |
| 2 | FIFO | 63.26% | 2,554 | 706 | 81.20 | 33.04 s |
| 2 | EDF | 63.27% | 2,560 | 710 | 82.10 | 39.72 s |
| 4 | A7 | 2.47% | 0 | 0 | 0 | 0 s |
| 4 | FIFO | 66.71% | 2,723 | 765 | 88.45 | 24.59 s |
| 4 | EDF | 66.73% | 2,723 | 764 | 88.35 | 24.72 s |

Paired EDF minus FIFO allow-rate differences and approximate 95% intervals are

- 1 reviewer: −2.08 percentage points [−2.72, −1.43].
- 2 reviewers: +0.01 percentage points [−0.30, +0.32].
- 4 reviewers: +0.03 percentage points [−0.05, +0.10].

FIFO minus EDF wasted reviewer seconds are −73 [−102, −45], −3 [−19, 12], and +1 [−1, 2] for one, two and four reviewers respectively. In this workload EDF performs worse with one reviewer and shows little difference at higher staffing. The experiment does not establish a universally preferable scheduler.

## Limitations

These are synthetic estimates. The simulator assumes correct tool classification, exact grant binding, honest reviewers, immediate generation propagation and a fixed review effort independent of risk. It omits adversarial requests, reviewer mistakes, shift changes, correlated bursts, prioritization by risk, resubmissions and partial automation. The workload treats every request as legitimate. Real workload measurements and a calibrated review model are needed for staffing decisions.
