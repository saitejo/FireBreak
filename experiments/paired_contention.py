"""Run the A21 paired contention profile without changing either implementation."""
import argparse
import json
import math
import os
import statistics
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
SEEDS = (42, 43, 44)
SIZES = (2, 128)
REPETITIONS = 3


def stats(values):
    ordered = sorted(values)
    return {"samples": len(values), "median": statistics.median(values),
            "p95": ordered[math.ceil(.95 * len(ordered)) - 1]}


def run_profile(version_root, seed):
    # A script path keeps the archived backend ahead of the current project.
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join((str(version_root), str(PROJECT)))
    command = [sys.executable, str(PROJECT / "experiments" / "delegation_scaling.py"),
               "--sizes", *(str(n) for n in SIZES), "--repetitions", str(REPETITIONS),
               "--seed", str(seed)]
    completed = subprocess.run(command, cwd=PROJECT, env=env, text=True,
                               capture_output=True, check=True)
    return json.loads(completed.stdout)


def summarize(profiles, seeds=SEEDS):
    output = {}
    for size in SIZES:
        rows = [rep for profile in profiles for rep in profile["results"][str(size)]["repetitions"]]
        if len(rows) != len(seeds) * REPETITIONS:
            raise ValueError("unexpected repetition count")
        output[str(size)] = {
            "sequential_median_ms": stats([r["sequential"]["median_ms"] for r in rows]),
            "sequential_p95_ms": stats([r["sequential"]["p95_ms"] for r in rows]),
            "burst_median_ms": stats([r["burst"]["median_ms"] for r in rows]),
            "burst_p95_ms": stats([r["burst"]["p95_ms"] for r in rows]),
            "reopen_ms": stats([r["reopen_ms"] for r in rows]),
        }
    return output


def compare(baseline, candidate):
    result = {}
    for size in SIZES:
        b, c = baseline[str(size)], candidate[str(size)]
        b_burst = b["burst_p95_ms"]["median"]
        c_burst = c["burst_p95_ms"]["median"]
        b_seq = b["sequential_median_ms"]["median"]
        c_seq = c["sequential_median_ms"]["median"]
        result[str(size)] = {"burst_p95_speedup": b_burst / c_burst,
                             "sequential_median_regression_fraction": c_seq / b_seq - 1}
    return result


def run(baseline_root, candidate_root, seeds=SEEDS):
    roots = {"baseline": Path(baseline_root).resolve(), "candidate": Path(candidate_root).resolve()}
    for root in roots.values():
        if not (root / "backend" / "actions.py").is_file():
            raise ValueError(f"Missing backend/actions.py in {root}")
    profiles = {name: [] for name in roots}
    raw = []
    for index, seed in enumerate(seeds):
        order = ("baseline", "candidate") if index % 2 == 0 else ("candidate", "baseline")
        for name in order:
            profile = run_profile(roots[name], seed)
            profiles[name].append(profile)
            raw.append({"seed": seed, "version": name, "profile": profile})
    summaries = {name: summarize(rows, seeds) for name, rows in profiles.items()}
    return {"seeds": seeds, "sizes": SIZES, "repetitions_per_seed": REPETITIONS,
            "summary": summaries, "ratios": compare(summaries["baseline"], summaries["candidate"]),
            "profiles": raw}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path, default=PROJECT / ".venv/firebreak-eval/a20")
    parser.add_argument("--candidate", type=Path, default=PROJECT)
    parser.add_argument("--first-seed", type=int, default=SEEDS[0])
    args = parser.parse_args()
    try:
        result = run(args.baseline, args.candidate, tuple(range(args.first_seed, args.first_seed + 3)))
    except subprocess.CalledProcessError as exc:
        parser.exit(1, f"Profile failed with exit code {exc.returncode}: {exc.stderr}\n")
    except (ValueError, OSError, KeyError, ZeroDivisionError) as exc:
        parser.exit(1, f"Invalid profile or configuration: {exc}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
