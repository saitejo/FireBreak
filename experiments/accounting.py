"""Offline SQLite accounting benchmark. Run from Project with .venv/bin/python."""
import argparse
import json
import math
import platform
import random
import secrets
import sqlite3
import tempfile
import time
from pathlib import Path

from backend.ledger import Ledger, Denied


# The two indexed aggregate queries from the previous reserve implementation.
def sum_usage(db, workspace, grant_id, day):
    grant = db.execute(
        "SELECT COALESCE(SUM(amount_cents),0) FROM refund_operations WHERE workspace=? AND grant_id=? AND status!='declined'",
        (workspace, grant_id),
    ).fetchone()[0]
    daily = db.execute(
        "SELECT COALESCE(SUM(amount_cents),0) FROM refund_operations WHERE workspace=? AND day=? AND status!='declined'",
        (workspace, day),
    ).fetchone()[0]
    return grant, daily


def counter_usage(db, workspace, grant_id, day):
    grant = db.execute(
        "SELECT cents FROM refund_grant_spend WHERE workspace=? AND grant_id=?",
        (workspace, grant_id),
    ).fetchone()
    daily = db.execute(
        "SELECT cents FROM refund_day_spend WHERE workspace=? AND day=?",
        (workspace, day),
    ).fetchone()
    return grant[0] if grant else 0, daily[0] if daily else 0


class SumLedger(Ledger):
    """Fresh-reservation path of the previous design, with the same transaction and audit."""

    def reserve_fresh(self, request, day, limit):
        with self._transaction("ws", "reserve") as db:
            grant = db.execute(
                "SELECT * FROM refund_grants WHERE workspace=? AND grant_id=?", ("ws", "grant")
            ).fetchone()
            assert grant and grant["agent"] == "agent" and not grant["revoked"]
            now = int(time.time())
            assert now < grant["expires_at"] and now // 86400 == day
            previous = db.execute(
                "SELECT * FROM refund_operations WHERE workspace=? AND agent=? AND request_id=?",
                ("ws", "agent", request),
            ).fetchone()
            assert previous is None
            used_grant, used_day = sum_usage(db, "ws", "grant", day)
            if 1 > grant["limit_cents"] - used_grant:
                raise Denied("grant_limit")
            if 1 > limit - used_day:
                raise Denied("daily_limit")
            operation_id = secrets.token_hex(24)
            db.execute(
                "INSERT INTO refund_operations(operation_id,workspace,agent,grant_id,request_id,charge,amount_cents,day,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (operation_id, "ws", "agent", "grant", request, grant["charge"], 1, day, "pending", now),
            )
            self._event(db, "ws", "reserved", operation_id=operation_id)
            return self._reservation({"status": "pending", "charge": grant["charge"],
                                      "amount_cents": 1, "operation_id": operation_id,
                                      "provider_id": None}, True)


def seed(path, count, now):
    ledger = Ledger(str(path))
    ledger.issue("ws", "grant", "agent", "ch_123", 10**12, now + 86400)
    day = now // 86400
    with ledger._connection() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            # Identical history in both databases, including declined and unknown entries.
            db.executemany(
                "INSERT INTO refund_operations(operation_id,workspace,agent,grant_id,request_id,charge,amount_cents,day,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                ((f"op{i}", "ws", "agent", "grant", f"old{i}", "ch_123", 1, day,
                  ("submitted", "declined", "unknown")[i % 3], now) for i in range(count)),
            )
            db.executemany(
                "INSERT INTO refund_events(workspace,event,operation_id,timestamp) VALUES(?,?,?,?)",
                (("ws", "reserved", f"op{i}", now) for i in range(count)),
            )
            used = sum(i % 3 != 1 for i in range(count))
            db.execute("INSERT INTO refund_grant_spend VALUES(?,?,?)", ("ws", "grant", used))
            db.execute("INSERT INTO refund_day_spend VALUES(?,?,?)", ("ws", day, used))
            # A2 and later migrations also track unresolved amounts.
            db.execute("INSERT INTO refund_outstanding VALUES(?,?)", ("ws", count // 3))
            db.commit()
        except BaseException:
            db.rollback()
            raise
    return day


def copy_database(source, target):
    with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
        src.backup(dst)


def measure(first, second, repeats, seed_value):
    # Warm both paths once, then alternate the order to reduce ordering bias.
    first(-1)
    second(-1)
    timings = [[], []]
    rng = random.Random(seed_value)
    for i in range(repeats):
        order = [0, 1]
        rng.shuffle(order)
        for index in order:
            start = time.perf_counter_ns()
            (first, second)[index](i)
            timings[index].append(time.perf_counter_ns() - start)
    return timings


def summary(values):
    values = sorted(values)
    n = len(values)
    p50 = (values[(n - 1) // 2] + values[n // 2]) / 2
    return {"p50_ms": p50 / 1e6, "p95_ms": values[math.ceil(n * .95) - 1] / 1e6}


def report(timings):
    old, new = map(summary, timings)
    return {"sum": old, "counter": new,
            "speedup_p50": old["p50_ms"] / new["p50_ms"],
            "speedup_p95": old["p95_ms"] / new["p95_ms"]}


def run(count, repeats, directory):
    original = directory / "seed.db"
    old_path = directory / "sum.db"
    new_path = directory / "counter.db"
    now = int(time.time())
    day = seed(original, count, now)
    copy_database(original, old_path)
    copy_database(original, new_path)
    old = SumLedger(str(old_path))
    new = Ledger(str(new_path))
    with new._connection() as db:
        assert sum_usage(db, "ws", "grant", day) == counter_usage(db, "ws", "grant", day)

        def sum_lookup(_):
            return sum_usage(db, "ws", "grant", day)

        def counter_lookup(_):
            return counter_usage(db, "ws", "grant", day)

        lookup = measure(sum_lookup, counter_lookup, repeats, count)

    # Separate fresh writes, including connection, transaction, indexes, audit and commit.
    # Warm-up uses a distinct request ID and is included in both histories.
    limit = 10**12

    def old_write(i):
        return old.reserve_fresh("bench" + str(i), day, limit)

    def new_write(i):
        return new.reserve("ws", "agent", "grant", "bench" + str(i), 1, limit)

    full = measure(old_write, new_write, repeats, count + 1)
    with old._connection() as a, new._connection() as b:
        assert sum_usage(a, "ws", "grant", day) == counter_usage(b, "ws", "grant", day)
    return {"history": count, "lookup": report(lookup), "full_reserve": report(full)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", type=int, nargs="+", default=[100, 10000, 100000, 120000])
    parser.add_argument("--repeats", type=int, default=40)
    args = parser.parse_args()
    if args.repeats < 2 or any(n < 1 for n in args.sizes):
        parser.error("sizes must be positive and repeats must be at least 2")
    print(json.dumps({"python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
                      "platform": platform.platform(), "repeats": args.repeats}, indent=2))
    for count in args.sizes:
        with tempfile.TemporaryDirectory(prefix="firebreak-accounting-") as path:
            print(json.dumps(run(count, args.repeats, Path(path)), indent=2), flush=True)


if __name__ == "__main__":
    main()
