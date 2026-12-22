"""Run the A23 restart comparison against archived and candidate ledgers."""
import argparse
import json
import math
import os
import statistics
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
SEEDS = (42, 43, 44, 45, 46)
SIZES = (100, 100000)
SAMPLES = 25


def run_profile(root, seed):
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join((str(root), str(PROJECT)))
    command = [sys.executable, str(PROJECT / "experiments" / "budget_scaling.py"),
               "--sizes", *(str(n) for n in SIZES), "--samples", str(SAMPLES), "--seed", str(seed)]
    completed = subprocess.run(command, cwd=PROJECT, env=env, text=True,
                               capture_output=True, check=True)
    profile = json.loads(completed.stdout)
    if profile["seed"] != seed:
        raise ValueError("unexpected profile seed")
    for size in SIZES:
        if profile["results"][str(size)]["samples"] != SAMPLES:
            raise ValueError("unexpected reservation sample count")
    return profile


def stats(values):
    ordered = sorted(values)
    return {"samples": len(values), "median": statistics.median(values),
            "p95": ordered[math.ceil(.95 * len(values)) - 1]}


def summarize(profiles):
    result = {}
    for size in SIZES:
        rows = [profile["results"][str(size)] for profile in profiles]
        result[str(size)] = {
            "reopen_ms": stats([r["reopen_ms"] for r in rows]),
            "reservation_median_ms": stats([r["median_ms"] for r in rows]),
            "reservation_p95_ms": stats([r["p95_ms"] for r in rows]),
            "reservations_per_second": stats([r["reservations_per_second"] for r in rows]),
        }
    return result


def compare(baseline, candidate):
    result = {}
    for size in SIZES:
        b, c = baseline[str(size)], candidate[str(size)]
        reopen_b, reopen_c = b["reopen_ms"]["median"], c["reopen_ms"]["median"]
        reserve_b = b["reservation_median_ms"]["median"]
        reserve_c = c["reservation_median_ms"]["median"]
        result[str(size)] = {
            "reopen_speedup": reopen_b / reopen_c,
            "reopen_reduction_fraction": 1 - reopen_c / reopen_b,
            "reservation_median_regression_fraction": reserve_c / reserve_b - 1,
            "lower_median_reopen": reopen_c < reopen_b,
            "reservation_within_10_percent": reserve_c <= 1.10 * reserve_b,
        }
    return result


def run(baseline_root, candidate_root):
    roots = {"baseline": Path(baseline_root).resolve(), "candidate": Path(candidate_root).resolve()}
    for root in roots.values():
        if not (root / "backend" / "actions.py").is_file():
            raise ValueError(f"Missing backend/actions.py in {root}")
    profiles = {name: [] for name in roots}
    raw = []
    for i, seed in enumerate(SEEDS):
        order = ("baseline", "candidate") if i % 2 == 0 else ("candidate", "baseline")
        for name in order:
            profile = run_profile(roots[name], seed)
            profiles[name].append(profile)
            raw.append({"seed": seed, "version": name, "profile": profile})
    summaries = {name: summarize(rows) for name, rows in profiles.items()}
    ratios = compare(summaries["baseline"], summaries["candidate"])
    return {"seeds": SEEDS, "sizes": SIZES, "samples_per_size": SAMPLES,
            "summary": summaries, "ratios": ratios,
            "large_reopen_reduction_at_least_20_percent": ratios["100000"]["reopen_reduction_fraction"] >= .20,
            "profiles": raw}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path, default=PROJECT / ".venv/firebreak-eval/a22")
    parser.add_argument("--candidate", type=Path, default=PROJECT)
    args = parser.parse_args()
    try:
        result = run(args.baseline, args.candidate)
    except subprocess.CalledProcessError as exc:
        parser.exit(1, f"Profile failed with exit code {exc.returncode}: {exc.stderr}\n")
    except (ValueError, OSError, KeyError, ZeroDivisionError) as exc:
        parser.exit(1, f"Invalid profile or configuration: {exc}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
