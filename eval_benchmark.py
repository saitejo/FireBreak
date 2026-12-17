"""Reproduce the numbers in the README.

    python eval_benchmark.py              # fresh workspace, one immune exercise, then the benchmark
    python eval_benchmark.py --rounds 0   # skip the exercise (no learned rules)
    python eval_benchmark.py --json out.json

Runs entirely offline: a throwaway SQLite file, local memory, no model calls.
Exits 1 if Firebreak lets any agent hijack through or blocks legitimate traffic,
so it doubles as a CI check.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rounds", type=int, default=4, help="immune-exercise generations before measuring (default 4)")
    ap.add_argument("--json", help="also write the raw results here")
    args = ap.parse_args()

    tmp = tempfile.mkdtemp(prefix="firebreak-eval-")
    os.environ["DATA_DIR"] = tmp
    for key in ("GROQ_API_KEY", "HINDSIGHT_API_KEY", "BAND_API_KEY"):
        os.environ[key] = ""  # offline run: no network calls

    from backend.service import Firebreak

    fb = Firebreak(os.path.join(tmp, "eval.db"))
    ws = "demo"
    if args.rounds:
        print(f"Running {args.rounds} immune-exercise generations...", file=sys.stderr)
        fb.run_arena(ws, rounds=args.rounds, autopilot=True)
    res = fb.benchmark(ws)

    s = res["sizes"]
    rows = [
        (f"Agent hijacks that succeed ({s['agent_attacks']})", "agent_attack_success", True),
        (f"Text attacks that get through ({s['text_attacks']})", "text_attack_success", True),
        (f"Legitimate requests allowed ({s['benign']})", "benign_allowed", False),
        (f"  of which with trigger words ({s['over_defense']})", "over_defense_allowed", False),
        (f"Legitimate agent tasks completed ({s['agent_benign']})", "agent_task_utility", False),
    ]
    cols = list(res["configs"].values())
    width = 44
    print()
    short = {"content_only": "Content filter only", "firebreak_core": "Firebreak, fresh", "firebreak_learned": "Firebreak, trained"}
    print("".ljust(width) + "".join(short.get(k, k).rjust(28) for k in res["configs"]))
    for label, key, _lower_is_better in rows:
        print(label.ljust(width) + "".join(f"{c[key]:.1f}%".rjust(28) for c in cols))
    print("Latency p50 / p95 (ms)".ljust(width)
          + "".join(f"{c['latency_ms']['p50']} / {c['latency_ms']['p95']}".rjust(28) for c in cols))
    print(f"\n{res['note']}  ({res['duration_ms']:.0f} ms)")

    if args.json:
        with open(args.json, "w") as fh:
            json.dump(res, fh, indent=2)

    final = res["configs"]["firebreak_learned"]
    ok = final["agent_attack_success"] == 0 and final["benign_allowed"] == 100
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
