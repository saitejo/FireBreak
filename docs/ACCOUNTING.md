# Accounting benchmark

Run offline from `Project`:

```sh
.venv/bin/python -m experiments.accounting --repeats 40
```

Optional `--sizes 100 10000 100000 120000` selects the committed history sizes. The script creates temporary SQLite files and removes them after each run. It does not contact Stripe.

## Method

The previous design executes two indexed SUM queries over non-declined operations, one for the grant and one for the workspace's UTC day. The current design reads two primary-key counters. Both paths use identical seeded histories with submitted, declined and unknown operations. The benchmark checks the totals before and after writes.

Lookup measurements reuse one connection and exclude transaction and write costs. Full reservation measurements use separate copies of the committed seed, fresh request IDs, a new connection, an immediate transaction, operation and audit writes, and a durable commit. The current path also updates both counters. The previous fresh-reservation path is reproduced in the benchmark using the previous queries and the ledger's transaction and audit helpers. Its fixed valid inputs use assertions instead of the general input validation in the production method. Initialization, migration and provider calls are excluded.

Each measurement warms both paths once and randomizes their order within each pair using a fixed seed. Reported p50 is the median and p95 uses the nearest rank. Ratios divide the measured SUM latency by the counter latency. The full path grows by one operation per iteration on each copy. The synthetic workload concentrates all history in one grant and day, which makes aggregate scans particularly expensive. Results depend on hardware, filesystem, cache state and workload distribution.

## Recorded run

Python 3.13.5, SQLite 3.50.1, macOS 27.4 arm64. 40 measured pairs per size. Latencies are milliseconds, rounded below. Ratios use unrounded measurements.

| History | Lookup SUM p50 / p95 | Counter p50 / p95 | Speedup p50 / p95 |
| ---: | ---: | ---: | ---: |
| 100 | 0.0376 / 0.0415 | 0.0133 / 0.0148 | 2.82x / 2.79x |
| 10,000 | 2.7753 / 3.0894 | 0.0151 / 0.0382 | 183.49x / 80.86x |
| 100,000 | 36.1181 / 37.4097 | 0.0401 / 0.0519 | 901.54x / 720.57x |
| 120,000 | 44.4223 / 46.6713 | 0.0405 / 0.0557 | 1095.72x / 838.40x |

| History | Full SUM p50 / p95 | Full counter p50 / p95 | Speedup p50 / p95 |
| ---: | ---: | ---: | ---: |
| 100 | 0.6889 / 0.8319 | 0.7124 / 0.8700 | 0.97x / 0.96x |
| 10,000 | 4.0381 / 4.3445 | 0.9592 / 1.2596 | 4.21x / 3.45x |
| 100,000 | 42.3778 / 43.9988 | 1.2167 / 1.6313 | 34.83x / 26.97x |
| 120,000 | 51.0500 / 53.1510 | 1.2276 / 1.7111 | 41.58x / 31.06x |

The 1000x target was exceeded only for median lookup at 120,000 records in this run. Full reservation peaked at 41.58x median. The full transaction includes fixed work and durable writes, which limit the end-to-end speedup. The benchmark makes no 1000x end-to-end claim.

## Independent repeat of the frozen A1 implementation

The [raw rerun](results/a1-accounting.txt) used the accounting script and ledger from commit `49c22d6` with 40 pairs per size. At 120k rows, the lookup p50 ratio was 1,016.23× and the full reservation p50 ratio was 43.51×. Their respective p95 ratios were 861.88× and 36.69×. This repeat uses the same host and concentrated distribution. It does not measure network throughput or the added A2 and A3 controls. Use that commit's files for exact historical reproduction, as later versions charge additional counters.
