"""Offline sizing of gross reservation demand. No gateway or network access."""
import argparse
import csv
import heapq
import json
from collections import defaultdict

DAY = 86400


def validate(rows, daily):
    if type(daily) is not int or daily <= 0:
        raise ValueError("daily must be a positive integer")
    previous = -1
    for t, amount, resolved in rows:
        if type(t) is not int or t < previous or t < 0 or type(amount) is not int or amount <= 0:
            raise ValueError("expected chronological nonnegative seconds and positive cents")
        if resolved is not None and (type(resolved) is not int or resolved < t):
            raise ValueError("resolution must be at or after submission")
        previous = t


def bucket_capacity(rows, daily):
    """Minimum integer-cent capacity, starting full. Inputs must be validated."""
    debt = peak = 0
    previous = None
    for t, amount, _ in rows:
        if previous is not None:
            debt = max(0, debt - daily * (t - previous))
        debt += amount * DAY
        peak = max(peak, debt)
        previous = t
    return (peak + DAY - 1) // DAY


def quadratic_capacity(rows, daily):
    """Independent contiguous-interval oracle in integer cent-seconds."""
    peak = 0
    for i, (start, _, _) in enumerate(rows):
        total = 0
        for t, amount, _ in rows[i:]:
            total += amount
            peak = max(peak, total * DAY - daily * (t - start))
    return (peak + DAY - 1) // DAY


def exposure(rows):
    """Gross daily attempts and peak outstanding, with known release times."""
    days = defaultdict(int)
    releases = []
    outstanding = peak = 0
    for t, amount, resolved in rows:
        # Earlier submissions resolved at t release before new submissions at t.
        while releases and releases[0][0] <= t:
            _, released = heapq.heappop(releases)
            outstanding -= released
        days[t // DAY] += amount
        outstanding += amount
        peak = max(peak, outstanding)
        if resolved == t:
            outstanding -= amount
        elif resolved is not None:
            heapq.heappush(releases, (resolved, amount))
    return max(days.values(), default=0), peak


def size(rows, daily, unresolved_limit=None):
    validate(rows, daily)
    if unresolved_limit is not None and (type(unresolved_limit) is not int or unresolved_limit <= 0):
        raise ValueError("unresolved limit must be positive")
    day_peak, outstanding_peak = exposure(rows)
    required = bucket_capacity(rows, daily)
    return {"attempts": len(rows), "daily_limit_cents": daily,
            "min_bucket_cents": required, "bucket_fits_daily_ceiling": required <= daily,
            "max_gross_utc_day_cents": day_peak, "daily_fits": day_peak <= daily,
            "peak_unresolved_cents": outstanding_peak,
            "unresolved_fits": None if unresolved_limit is None else outstanding_peak <= unresolved_limit}


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != ["time_s", "amount_cents", "resolved_s"]:
            raise ValueError("CSV header must be time_s,amount_cents,resolved_s")
        rows = []
        for row in reader:
            if None in row or any(v is None for v in row.values()):
                raise ValueError("invalid CSV row")
            rows.append((int(row["time_s"]), int(row["amount_cents"]),
                         int(row["resolved_s"]) if row["resolved_s"] else None))
        return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", help="local sanitized chronological trace")
    parser.add_argument("--daily", type=int, default=24000, help="daily cap and refill cents per day")
    parser.add_argument("--unresolved-limit", type=int)
    args = parser.parse_args()
    rows = read_csv(args.csv) if args.csv else (
        [(DAY-1, 1000, DAY+10)] * 24 + [(DAY+1, 1000, DAY+20)] * 24
    )
    print(json.dumps(size(rows, args.daily, args.unresolved_limit), indent=2))


if __name__ == "__main__":
    main()
