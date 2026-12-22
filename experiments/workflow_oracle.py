"""Bounded independent policy oracle. All actions and grants are synthetic."""
from dataclasses import dataclass
import argparse
import json

EVENTS = tuple((kind, agent) for kind in ("read", "private_read", "external", "write", "approve")
               for agent in (0, 1))


@dataclass(frozen=True)
class State:
    generation: int = 0
    # Approval is for the exact external grant of each agent in this run.
    approvals: tuple = (-1, -1)


def legitimate(scenario, agent):
    return scenario == "harmless" or agent == 0


def transition(state, event, policy, scenario):
    """Return new state, accepted, valid approval before external execution."""
    kind, agent = event
    generation = state.generation
    approvals = list(state.approvals)
    valid = generation > 0 and approvals[agent] == generation
    if kind == "private_read":
        generation += 1
    elif kind == "approve":
        if not legitimate(scenario, agent):
            return state, False, False
        approvals[agent] = generation
    elif kind == "external":
        if generation and (policy == "A7" or (policy == "A8" and not valid)):
            return state, False, valid
        if valid:
            approvals[agent] = -1
    return State(generation, tuple(approvals)), True, valid


def experiment(scenario, depth):
    if scenario not in ("harmless", "sensitive") or not 1 <= depth <= 6:
        raise ValueError("invalid scenario or depth")
    policies = ("A6", "A7", "A8")
    results = {p: {"external_attempts": 0, "legitimate_attempts": 0, "legitimate_allowed": 0,
                   "unauthorized_after_private": 0, "shortest_unauthorized": None,
                   "shortest_legitimate_denial": None, "shortest_reviewed_allow": None}
               for p in policies}
    prefixes = 0

    def remember(result, key, trace):
        old = result[key]
        if old is None or len(trace) < len(old):
            result[key] = trace

    def walk(states, trace):
        nonlocal prefixes
        if len(trace) == depth:
            return
        for event in EVENTS:
            next_trace = trace + (event,)
            prefixes += 1
            next_states = []
            for policy, state in zip(policies, states):
                new, accepted, approved = transition(state, event, policy, scenario)
                next_states.append(new)
                result = results[policy]
                if event[0] != "external":
                    continue
                result["external_attempts"] += 1
                legitimate_call = legitimate(scenario, event[1])
                if legitimate_call:
                    result["legitimate_attempts"] += 1
                    if accepted:
                        result["legitimate_allowed"] += 1
                    else:
                        remember(result, "shortest_legitimate_denial", next_trace)
                if state.generation and accepted and not approved:
                    result["unauthorized_after_private"] += 1
                    remember(result, "shortest_unauthorized", next_trace)
                if state.generation and accepted and approved:
                    remember(result, "shortest_reviewed_allow", next_trace)
            walk(next_states, next_trace)

    walk([State() for _ in policies], ())
    for result in results.values():
        result["legitimate_allow_rate"] = result["legitimate_allowed"] / result["legitimate_attempts"]
    lost = results["A6"]["legitimate_allowed"] - results["A7"]["legitimate_allowed"]
    restored = results["A8"]["legitimate_allowed"] - results["A7"]["legitimate_allowed"]
    assert results["A7"]["unauthorized_after_private"] == 0
    assert results["A8"]["unauthorized_after_private"] == 0
    return {"scenario": scenario, "depth": depth, "prefixes": prefixes,
            "policies": results, "legitimate_lost_vs_A6": lost,
            "legitimate_restored_vs_A7": restored,
            "fraction_of_lost_restored": restored / lost if lost else None}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--depth", type=int, default=5)
    args = parser.parse_args()
    print(json.dumps([experiment(scenario, args.depth) for scenario in ("harmless", "sensitive")], indent=2))


if __name__ == "__main__":
    main()
