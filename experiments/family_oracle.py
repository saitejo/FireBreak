"""Seeded differential test of family admission. No HTTP or provider calls."""
import argparse
from collections import Counter
from dataclasses import dataclass
import json
from pathlib import Path
import random
import tempfile
import time

from backend.actions import ActionLedger
from backend.ledger import Denied

EFFECTS = ("read", "private_read", "write", "external")
RUNS = ("root", "child1", "child2", "control")
PARENT = {"root": None, "child1": "root", "child2": "root", "control": None}
LIMITS = {
    "root": dict(zip(EFFECTS, (14, 12, 10, 9))),
    "child1": dict(zip(EFFECTS, (8, 7, 6, 6))),
    "child2": dict(zip(EFFECTS, (9, 8, 7, 7))),
    "control": dict(zip(EFFECTS, (14, 12, 10, 9))),
}
BINDING = "a" * 64


@dataclass(frozen=True)
class Grant:
    run: str
    effect: str
    agent: str
    units: int
    calls: int = 5

    @property
    def id(self):
        return self.run + "_" + self.effect

    @property
    def tool(self):
        return "tool." + self.effect


class Rejected(Exception):
    pass


class Reference:
    def __init__(self):
        self.stops = set()
        self.ops = {}
        self.reviews = set()

    def family(self, run):
        return PARENT[run] or run

    def entries(self, run, family=False):
        return [o for o in self.ops.values()
                if (self.family(o["grant"].run) == self.family(run) if family else o["grant"].run == run)]

    def generation(self, run):
        return sum(o["grant"].effect == "private_read" for o in self.entries(run, True))

    def used_calls(self, grant):
        return sum(o["grant"] == grant for o in self.ops.values())

    def running(self, run):
        if run in self.stops or PARENT[run] in self.stops:
            raise Rejected("run_stopped")

    def approve(self, grant, generation, used):
        self.running(grant.run)
        if (generation < 1 or generation != self.generation(grant.run)
                or used != self.used_calls(grant) or used >= grant.calls):
            raise Rejected("review_scope_mismatch")
        self.reviews.add((grant.id, generation, used))

    def reserve(self, grant, request):
        key = (grant.agent, request)
        old = self.ops.get(key)
        if old:
            if old["grant"] != grant:
                raise Rejected("request_conflict")
            return "replay", key
        used = self.used_calls(grant)
        if used >= grant.calls:
            raise Rejected("call_limit")
        self.running(grant.run)
        e = grant.effect
        if PARENT[grant.run]:
            local = sum(o["grant"].units for o in self.entries(grant.run) if o["grant"].effect == e)
            if local + grant.units > LIMITS[grant.run][e]:
                raise Rejected("run_limit")
        root = self.family(grant.run)
        gross = sum(o["grant"].units for o in self.entries(grant.run, True) if o["grant"].effect == e)
        if gross + grant.units > LIMITS[root][e]:
            raise Rejected("run_limit")
        if e in ("write", "external") and any(
                o["grant"] == grant and o["status"] in ("pending", "unknown") for o in self.ops.values()):
            raise Rejected("unresolved_action")
        gen = self.generation(grant.run)
        if e == "external" and gen and (grant.id, gen, used) not in self.reviews:
            raise Rejected("private_run")
        self.ops[key] = {"grant": grant, "status": "pending"}
        return "admitted", key

    def finish(self, key, status):
        if self.ops[key]["status"] != "completed":
            self.ops[key]["status"] = status


def outcome(fn, *args, **kwargs):
    try:
        return "ok", fn(*args, **kwargs)
    except (Denied, Rejected) as exc:
        return "denied", exc.reason if isinstance(exc, Denied) else str(exc)


def trial(seed, steps):
    rng = random.Random(seed)
    grants = [Grant(run, effect, "agent" + str(i % 2), rng.randint(1, 3))
              for i, run in enumerate(RUNS) for effect in EFFECTS]
    ref = Reference()
    ids = {}
    counts = Counter()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "family.db"
        ledger = ActionLedger(path, require_budget=True)
        for run in RUNS:
            ledger.create_run("w", run, LIMITS[run], parent_run_id=PARENT[run])
        for g in grants:
            ledger.issue("w", g.id, g.agent, g.run, g.tool, BINDING,
                         int(time.time()) + 3600, g.calls, g.units)
        for step in range(steps):
            if step == steps // 2:
                ledger = ActionLedger(path, require_budget=True)
                counts["restarts"] += 1
            roll = rng.random()
            g = rng.choice(grants)
            if roll < .12 and step >= steps * .7:
                ledger.stop("w", g.run)
                ref.stops.add(g.run)
                counts["stops"] += 1
                continue
            if roll < .30 and ref.ops:
                key = rng.choice(list(ref.ops))
                status = rng.choice(("unknown", "completed"))
                ledger.finish("w", ids[key], status)
                ref.finish(key, status)
                counts["finishes"] += 1
                continue
            if roll < .52:
                g = rng.choice([x for x in grants if x.effect == "external"])
                gen = max(0, ref.generation(g.run) + rng.choice((-1, 0, 0, 0, 1)))
                used = ref.used_calls(g)
                a = outcome(ref.approve, g, gen, used)
                b = outcome(ledger.approve, "w", g.id, g.agent, g.run, g.tool, BINDING, gen, used)
                # The real approval returns its expiry; compare acceptance and denial reason.
                b = (b[0], None if b[0] == "ok" else b[1])
                if a[0] != b[0]:
                    raise AssertionError((seed, step, "approval safety", a, b))
                if a != b:
                    counts["denial_reason_mismatches"] += 1
                counts["approval_" + a[0]] += 1
                continue
            request = "q" + str(rng.randrange(max(2, steps // 3)))
            a = outcome(ref.reserve, g, request)
            b = outcome(ledger.reserve, "w", g.agent, g.run, g.id, request, g.tool, BINDING,
                        effect=g.effect)
            if a[0] == "denied":
                if b[0] != "denied":
                    raise AssertionError((seed, step, "reservation safety", a, b))
                if b[1] != a[1]:
                    counts["denial_reason_mismatches"] += 1
                counts["reserve_denied"] += 1
            else:
                kind, key = a[1]
                if b[0] != "ok" or b[1]["fresh"] != (kind == "admitted"):
                    raise AssertionError((seed, step, "reserve", a, b))
                if b[1]["status"] != ref.ops[key]["status"]:
                    raise AssertionError((seed, step, "receipt status", a, b))
                if kind == "admitted":
                    ids[key] = b[1]["operation_id"]
                elif ids[key] != b[1]["operation_id"]:
                    raise AssertionError((seed, step, "replay identity"))
                counts["reserve_" + kind] += 1
        for run in RUNS:
            view = ledger.run_state("w", run)
            expected = {e: sum(o["grant"].units for o in ref.entries(run, not PARENT[run])
                               if o["grant"].effect == e) for e in EFFECTS}
            if view["used"] != expected:
                raise AssertionError((seed, "usage", run, view["used"], expected))
    return counts


def run(trials=10, steps=100, seed=731):
    if trials < 1 or steps < 2:
        raise ValueError("positive trials and at least two steps required")
    counts = Counter()
    for i in range(trials):
        counts.update(trial(seed + i, steps))
    return {"trials": trials, "steps_per_trial": steps, "seed": seed,
            "decisions": dict(sorted(counts.items())), "safety_mismatches": 0,
            "denial_reason_mismatches": counts["denial_reason_mismatches"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=10)
    parser.add_argument("--steps", type=int, default=100)
    parser.add_argument("--seed", type=int, default=731)
    args = parser.parse_args()
    print(json.dumps(run(args.trials, args.steps, args.seed), indent=2))


if __name__ == "__main__":
    main()
