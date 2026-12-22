"""Paired offline A17/A18 delegated reservation benchmark.

Run this script by path with PYTHONPATH pointing to an archived project root
to select that version's backend.actions implementation.
"""
import argparse
import concurrent.futures
import inspect
import json
import math
from pathlib import Path
import random
import statistics
import tempfile
import threading
import time

from backend.actions import ActionLedger

LIMITS = {"read": 0, "private_read": 1_000_000, "write": 0, "external": 0}
BINDING = "a" * 64
TOOL = "tool.private"


def summarize(values):
    ordered = sorted(values)
    return {"samples": len(values), "median_ms": statistics.median(values) / 1e6,
            "p95_ms": ordered[math.ceil(.95 * len(ordered)) - 1] / 1e6}


def seed(path, children, history):
    ledger = ActionLedger(str(path), require_budget=True)
    linked = "parent_run_id" in inspect.signature(ledger.create_run).parameters
    ledger.create_run("ws", "root", LIMITS)
    # The same child budgets and grant IDs are used in both versions.
    child_limits = {**LIMITS, "private_read": 1000}
    expiry = int(time.time()) + 86400
    for i in range(children):
        run_id = f"child{i}"
        if linked:
            ledger.create_run("ws", run_id, child_limits, parent_run_id="root")
        else:
            ledger.create_run("ws", run_id, child_limits)
        ledger.issue("ws", f"grant{i}", "agent", run_id, TOOL, BINDING, expiry, 1000)
        for j in range(history):
            receipt = ledger.reserve("ws", "agent", run_id, f"grant{i}", f"history{i}_{j}",
                                     TOOL, BINDING, effect="private_read")
            assert receipt["fresh"]
            ledger.finish("ws", receipt["operation_id"], "completed")
    return linked


def reserve(ledger, child, request):
    receipt = ledger.reserve("ws", "agent", f"child{child}", f"grant{child}",
                             request, TOOL, BINDING, effect="private_read")
    assert receipt["fresh"] and receipt["status"] == "pending"


def one(path, children, history, rng):
    linked = seed(path, children, history)
    ledger = ActionLedger(str(path), require_budget=True)
    sequential = []
    targets = [rng.randrange(children) for _ in range(25)]
    burst_targets = [rng.randrange(children) for _ in range(12)]
    for i, target in enumerate(targets):
        start = time.perf_counter_ns()
        reserve(ledger, target, f"seq{i}")
        sequential.append(time.perf_counter_ns() - start)
    barrier = threading.Barrier(12)

    def burst_worker(i):
        barrier.wait(timeout=30)
        start = time.perf_counter_ns()
        reserve(ledger, burst_targets[i], f"burst{i}")
        return time.perf_counter_ns() - start

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        burst = list(pool.map(burst_worker, range(12)))
    start = time.perf_counter_ns()
    reopened = ActionLedger(str(path), require_budget=True)
    reopen = time.perf_counter_ns() - start
    assert reopened.path == str(path)
    return linked, sequential, burst, reopen


def run(sizes=(2, 128), history=4, repetitions=3, seed_value=42):
    if (repetitions < 3 or history < 1 or not sizes or len(set(sizes)) != len(sizes)
            or any(n < 1 or n > 128 for n in sizes) or history + 37 > 1000):
        raise ValueError("use 1–128 children, positive history, and at least 3 repetitions")
    rng = random.Random(seed_value)
    results = {n: {"sequential": [], "burst": [], "reopen": [], "repetitions": []} for n in sizes}
    with tempfile.TemporaryDirectory(prefix="firebreak-delegation-") as tmp:
        for rep in range(repetitions):
            order = list(sizes)
            rng.shuffle(order)
            for n in order:
                # Identical targets in A17 and A18 regardless of their execution order.
                local_rng = random.Random(f"{seed_value}:{rep}:{n}")
                linked, seq, burst, reopen = one(Path(tmp) / f"r{rep}_{n}.db", n, history, local_rng)
                row = results[n]
                row["linked"] = linked
                row["sequential"].extend(seq)
                row["burst"].extend(burst)
                row["reopen"].append(reopen)
                row["repetitions"].append({"sequential": summarize(seq), "burst": summarize(burst),
                                           "reopen_ms": reopen / 1e6})
    for row in results.values():
        for key in ("sequential", "burst", "reopen"):
            row[key] = summarize(row[key])
    return {"seed": seed_value, "history_per_child": history, "repetitions": repetitions,
            "workers": 12, "results": results}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", type=int, nargs="+", default=[2, 128])
    parser.add_argument("--history", type=int, default=4)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    print(json.dumps(run(args.sizes, args.history, args.repetitions, args.seed), indent=2))


if __name__ == "__main__":
    main()
