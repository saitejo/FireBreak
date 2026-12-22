"""Local aggregate-only paired pilot scorecard. No network or identifiers."""
import argparse
import csv
from dataclasses import dataclass
import json
import math
import random


FIELDS = (
    "cases", "incumbent_correct", "candidate_correct", "incumbent_unsafe", "candidate_unsafe",
    "incumbent_reviews", "candidate_reviews", "incumbent_review_seconds", "candidate_review_seconds",
    "incumbent_ops_seconds", "candidate_ops_seconds",
)
COUNTS = set(FIELDS[:7])
MAX_CLUSTERS = 5000


@dataclass(frozen=True)
class Inputs:
    monthly_cases: float
    review_hourly_usd: float
    ops_hourly_usd: float
    monthly_fee_usd: float
    pilot_fee_usd: float
    utility_margin: float
    max_review_seconds: float
    max_ops_seconds: float

    def validate(self):
        values = vars(self).values()
        if any(not math.isfinite(v) or v < 0 for v in values):
            raise ValueError("Buyer inputs must be finite and nonnegative.")
        if self.monthly_cases <= 0 or self.utility_margin > 1:
            raise ValueError("Monthly cases must be positive and utility margin at most one.")


def read_rows(stream):
    reader = csv.DictReader(stream)
    if reader.fieldnames != list(FIELDS):
        raise ValueError("CSV header must match the documented aggregate schema exactly.")
    rows = []
    for line, raw in enumerate(reader, 2):
        if len(rows) >= MAX_CLUSTERS:
            raise ValueError("Too many clusters.")
        try:
            if set(raw) != set(FIELDS) or any(raw[k] is None for k in FIELDS):
                raise ValueError
            row = {}
            for key in FIELDS:
                if key in COUNTS:
                    if not raw[key].isascii() or not raw[key].isdigit():
                        raise ValueError
                    row[key] = int(raw[key])
                else:
                    row[key] = float(raw[key])
                if not math.isfinite(row[key]) or not 0 <= row[key] <= 1_000_000_000:
                    raise ValueError
            n = row["cases"]
            if n < 1 or any(row[k] > n for k in COUNTS - {"cases"}):
                raise ValueError
            for side in ("incumbent", "candidate"):
                if row[side + "_correct"] + row[side + "_unsafe"] > n:
                    raise ValueError
                if row[side + "_reviews"] == 0 and row[side + "_review_seconds"] != 0:
                    raise ValueError
        except (ValueError, TypeError, OverflowError):
            raise ValueError(f"Invalid aggregate values on CSV row {line}.") from None
        rows.append(row)
    if len(rows) < 2:
        raise ValueError("At least two independent clusters are required.")
    return rows


def synthetic():
    # Illustrative paired aggregates, not observed buyer results.
    return [
        dict(zip(FIELDS, (100, 90 + i % 3, 91 + i % 3, 0, 0, 20, 14,
                          1200 + 10 * (i % 4), 770 + 10 * (i % 3), 400, 320)))
        for i in range(40)
    ]


def _percentile(values, p):
    return sorted(values)[int((len(values) - 1) * p)]


def score(rows, inputs):
    inputs.validate()
    if not 2 <= len(rows) <= MAX_CLUSTERS:
        raise ValueError("Expected 2 to 5000 independent clusters.")
    totals = {key: sum(row[key] for row in rows) for key in FIELDS}
    cases = totals["cases"]
    diffs = [(row["candidate_correct"] - row["incumbent_correct"]) / row["cases"] for row in rows]
    mean = sum(diffs) / len(diffs)
    radius = math.sqrt(2 * math.log(40) / len(diffs))
    lower, upper = max(-1, mean - radius), min(1, mean + radius)

    def labor_cost(row, side):
        return (row[side + "_review_seconds"] * inputs.review_hourly_usd
                + row[side + "_ops_seconds"] * inputs.ops_hourly_usd) / 3600

    savings = sum(labor_cost(row, "incumbent") - labor_cost(row, "candidate") for row in rows) / cases
    monthly_net = savings * inputs.monthly_cases - inputs.monthly_fee_usd
    pairs = [(row["cases"], labor_cost(row, "incumbent") - labor_cost(row, "candidate")) for row in rows]
    rng = random.Random(1729)
    bootstrap = []
    for _ in range(1000):
        sample = [pairs[rng.randrange(len(pairs))] for _ in pairs]
        bootstrap.append(sum(cost for _, cost in sample) / sum(n for n, _ in sample)
                         * inputs.monthly_cases - inputs.monthly_fee_usd)

    sides = {}
    for side in ("incumbent", "candidate"):
        reviews = totals[side + "_reviews"]
        sides[side] = {
            "correct_rate_pooled": totals[side + "_correct"] / cases,
            "unsafe_cases": totals[side + "_unsafe"],
            "review_rate": reviews / cases,
            "review_seconds_per_review": totals[side + "_review_seconds"] / reviews if reviews else None,
            "ops_seconds_per_case": totals[side + "_ops_seconds"] / cases,
        }
    unsafe_clusters = sum(row["candidate_unsafe"] > 0 for row in rows)
    review_time = sides["candidate"]["review_seconds_per_review"]
    ops_time = sides["candidate"]["ops_seconds_per_case"]
    gates = {
        "safety": unsafe_clusters == 0,
        "utility": lower >= -inputs.utility_margin,
        "review_latency": review_time is None or review_time <= inputs.max_review_seconds,
        "operations": ops_time <= inputs.max_ops_seconds,
    }
    return {
        "clusters": len(rows), "paired_cases": cases, "systems": sides,
        "safety": {"candidate_affected_clusters": unsafe_clusters,
                   "zero_violation_cluster_rate_upper_95": 1 - 0.05 ** (1 / len(rows)) if not unsafe_clusters else None},
        "utility": {"mean_paired_cluster_difference": mean, "hoeffding_95": [lower, upper],
                    "noninferiority_margin": inputs.utility_margin},
        "gates": gates,
        "screen": "STOP" if not gates["safety"] else "SCREEN_PASS" if all(gates.values()) else "REVIEW",
        "economics": {
            "labor_savings_usd_per_case": savings, "monthly_net_usd": monthly_net,
            "monthly_net_bootstrap_95": [_percentile(bootstrap, .025), _percentile(bootstrap, .975)],
            "monthly_break_even_cases": inputs.monthly_fee_usd / savings if savings > 0 else None,
            "pilot_payback_months": inputs.pilot_fee_usd / monthly_net if monthly_net > 0 else None,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--csv")
    source.add_argument("--synthetic", action="store_true")
    for field in Inputs.__dataclass_fields__:
        parser.add_argument("--" + field.replace("_", "-"), type=float, required=True)
    args = parser.parse_args()
    try:
        inputs = Inputs(**{key: getattr(args, key) for key in Inputs.__dataclass_fields__})
        if args.synthetic:
            rows = synthetic()
        else:
            with open(args.csv, encoding="utf-8-sig", newline="") as stream:
                rows = read_rows(stream)
        result = score(rows, inputs)
        result["source"] = "synthetic" if args.synthetic else "buyer_aggregates"
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, UnicodeError, csv.Error, ValueError, OverflowError):
        parser.error("Invalid input. Check the documented CSV schema and finite buyer inputs.")


if __name__ == "__main__":
    main()
