"""Paired durable private-read reservation benchmark using temporary SQLite files."""
import argparse
import json
import math
from pathlib import Path
import random
import sqlite3
import statistics
import tempfile
import time

from backend import actions
from backend.actions import ActionLedger


def seed(path, count, samples):
    ledger = ActionLedger(str(path), require_budget=True)
    cap = count + samples + 10
    if cap > 1_000_000:
        raise ValueError("history and samples exceed supported run budget")
    limits = {"read": 0, "private_read": cap, "write": 0, "external": 0}
    ledger.create_run("ws", "run", limits)
    now = int(time.time())
    binding = "a" * 64
    groups = (count + 999) // 1000
    for group in range(groups):
        ledger.issue("ws", f"history{group}", "agent", "run", "tool.private", binding,
                     now + 86400, min(1000, count - group * 1000))
    ledger.issue("ws", "active", "agent", "run", "tool.private", binding,
                 now + 86400, samples + 1)
    # Bulk load a committed history. Omit units and units_per_call so schema
    # defaults are exercised. Historical operations are completed.
    with sqlite3.connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        epoch = any(row[1] == "writer_epoch" for row in db.execute("PRAGMA table_info(action_operations)"))
        column, value = (",writer_epoch", f",{getattr(actions, 'WRITER_EPOCH', 1)}") if epoch else ("", "")
        if any(row[1] == "effect_epoch" for row in db.execute("PRAGMA table_info(action_operations)")):
            column += ",effect_epoch"
            value += ",1"
        if any(row[1] == "policy_fence" for row in db.execute("PRAGMA table_info(action_operations)")):
            column += ",policy_fence"
            value += ",1"
        if any(row[1] == "seal_fence" for row in db.execute("PRAGMA table_info(action_operations)")):
            column += ",seal_fence"
            value += ",1"
        if any(row[1] == "carl_fence" for row in db.execute("PRAGMA table_info(action_operations)")):
            column += ",carl_fence"
            value += ",1"
        if any(row[1] == "a28_fence" for row in db.execute("PRAGMA table_info(action_operations)")):
            column += ",a28_fence"
            value += ",1"
        if any(row[1] == "a29_fence" for row in db.execute("PRAGMA table_info(action_operations)")):
            column += ",a29_fence"
            value += ",1"
        if any(row[1] == "a30_fence" for row in db.execute("PRAGMA table_info(action_operations)")):
            column += ",a30_fence"
            value += ",1"
        db.executemany(
            f"""INSERT INTO action_operations
               (operation_id,workspace,agent,run_id,grant_id,request_id,status,created_at,effect{column})
               VALUES(?,?,?,?,?,?,?,?,?{value})""",
            ((f"oldop{i}", "ws", "agent", "run", f"history{i // 1000}", f"oldreq{i}", "completed", now,
              "private_read") for i in range(count)),
        )
        db.executemany("UPDATE action_grants SET used_calls=? WHERE workspace=? AND grant_id=?",
                       ((min(1000, count - group * 1000), "ws", f"history{group}")
                        for group in range(groups)))
    # Reopen to check the seeded balances against the version's startup checks.
    start = time.perf_counter_ns()
    verified = ActionLedger(str(path), require_budget=True)
    return verified, (time.perf_counter_ns()-start)/1e6


def summarize(times):
    ordered = sorted(times)
    return {"samples": len(times), "median_ms": statistics.median(times) / 1e6,
            "p95_ms": ordered[math.ceil(.95 * len(times)) - 1] / 1e6,
            "reservations_per_second": len(times) * 1e9 / sum(times)}


def run(sizes=(100, 100000), samples=25, seed_value=42):
    if samples < 2 or any(n < 1 for n in sizes) or len(set(sizes)) != len(sizes):
        raise ValueError("distinct positive sizes and at least two samples required")
    with tempfile.TemporaryDirectory(prefix="firebreak-budget-") as tmp:
        ledgers = {n: seed(Path(tmp) / f"history_{n}.db", n, samples) for n in sizes}
        times = {n: [] for n in sizes}
        rng = random.Random(seed_value)

        def reserve(n, request):
            receipt = ledgers[n][0].reserve("ws", "agent", "run", "active", request,
                                         "tool.private", "a" * 64, effect="private_read")
            assert receipt["fresh"] and receipt["status"] == "pending"

        for n in sizes:
            reserve(n, "warmup")
        for i in range(samples):
            order = list(sizes)
            rng.shuffle(order)
            for n in order:
                start = time.perf_counter_ns()
                reserve(n, f"bench{i}")
                times[n].append(time.perf_counter_ns() - start)
        return {str(n): summarize(times[n]) | {"reopen_ms": ledgers[n][1]} for n in sizes}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", type=int, nargs="+", default=[100, 100000])
    parser.add_argument("--samples", type=int, default=25)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    print(json.dumps({"seed": args.seed, "results": run(args.sizes, args.samples, args.seed)}, indent=2))


if __name__ == "__main__":
    main()
