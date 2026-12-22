"""Compare SQLite action decisions to the independent A8 workflow oracle."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import random
import tempfile
import time

from backend.actions import ActionLedger
from backend.ledger import Denied
from experiments.workflow_oracle import EVENTS, State, legitimate, transition


def binding(kind, agent):
    return hashlib.sha256(f"synthetic:{kind}:{agent}".encode()).hexdigest()


def grant_id(kind, agent):
    return f"grant_{kind}_{agent}"


def tool(kind):
    return "tool." + kind


def run_trace(path, scenario, events, seed, index):
    ledger = ActionLedger(str(path))
    expires = int(time.time()) + 3600
    used = Counter()
    for kind in ("read", "private_read", "external", "write"):
        for agent in (0, 1):
            ledger.issue("workspace", grant_id(kind, agent), f"agent{agent}", "run",
                         tool(kind), binding(kind, agent), expires, len(events) + 1)
    state = State()
    counts = Counter()
    for position, (kind, agent) in enumerate(events):
        new_state, expected, _ = transition(state, (kind, agent), "A8", scenario)
        actual = True
        if kind == "approve":
            # The real approval API requires a private generation and an operator
            # who approves this target. Generation-zero approval is inert in the oracle.
            if not legitimate(scenario, agent):
                actual = False  # The simulated operator refuses to invoke approve.
            else:
                try:
                    ledger.approve("workspace", grant_id("external", agent), f"agent{agent}",
                                   "run", tool("external"), binding("external", agent),
                                   state.generation, used["external", agent])
                except Denied as exc:
                    # The oracle records an inert generation-zero approval. The
                    # implementation rejects it, which has the same future effect.
                    if state.generation == 0 and exc.reason == "review_scope_mismatch":
                        actual = True
                    else:
                        actual = False
        else:
            try:
                receipt = ledger.reserve("workspace", f"agent{agent}", "run", grant_id(kind, agent),
                                         f"req{position}", tool(kind), binding(kind, agent), effect=kind)
            except Denied:
                actual = False
            else:
                assert receipt["fresh"]
                used[kind, agent] += 1
                ledger.finish("workspace", receipt["operation_id"], "completed")
        label = ("approve_inert" if kind == "approve" and state.generation == 0
                 and legitimate(scenario, agent) and actual
                 else kind + ("_allowed" if actual else "_denied"))
        counts[label] += 1
        if actual != expected:
            raise AssertionError(json.dumps({"seed": seed, "trace_index": index, "scenario": scenario,
                                             "position": position, "prefix": events[:position + 1],
                                             "expected": expected, "actual": actual}))
        state = new_state
    return counts


def run(seed=20261221, traces=100, length=40):
    if traces < 1 or length < 1:
        raise ValueError("positive traces and length required")
    rng = random.Random(seed)
    result = {"seed": seed, "traces_per_scenario": traces, "length": length, "scenarios": {}}
    with tempfile.TemporaryDirectory(prefix="firebreak-differential-") as tmp:
        for scenario in ("harmless", "sensitive"):
            counts = Counter()
            for index in range(traces):
                events = [rng.choice(EVENTS) for _ in range(length)]
                path = Path(tmp) / f"{scenario}_{index}.db"
                counts.update(run_trace(path, scenario, events, seed, index))
                path.unlink()
            result["scenarios"][scenario] = {"events": dict(sorted(counts.items())), "mismatches": 0}
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=20261221)
    parser.add_argument("--traces", type=int, default=100)
    parser.add_argument("--length", type=int, default=40)
    args = parser.parse_args()
    print(json.dumps(run(args.seed, args.traces, args.length), indent=2))


if __name__ == "__main__":
    main()
