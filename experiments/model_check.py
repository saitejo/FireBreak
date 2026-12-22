"""Finite exhaustive model for A1 and proposed A2. No service or provider calls."""
from collections import deque
from dataclasses import dataclass
import json

# Two agents, each with a distinct grant. Agent 0 has two request IDs.
SLOTS = ((0, "a1"), (0, "a2"), (1, "b1"))
GRANT_CAP = (4, 4)
DAY_CAP = 2
UNRESOLVED_CAP = 3
AMOUNTS = (1, 2)


@dataclass(frozen=True)
class State:
    day: int = 0
    revoked: int = 0
    # Each slot is absent or (reservation day, amount, status).
    ops: tuple = (None, None, None)


def totals(state):
    grant = [0, 0]
    day = [0, 0]
    unresolved = 0
    for (owner, _), op in zip(SLOTS, state.ops):
        if op is None:
            continue
        d, amount, status = op
        if status != "declined":
            grant[owner] += amount
            day[d] += amount
        if status in ("pending", "unknown"):
            unresolved += amount
    return grant, day, unresolved


def replace_op(state, index, op):
    ops = list(state.ops)
    ops[index] = op
    return State(state.day, state.revoked, tuple(ops))


def reservation_result(state, index, amount, policy):
    """Return a decision without changing state. Replays precede revocation checks."""
    owner, _ = SLOTS[index]
    previous = state.ops[index]
    if previous is not None:
        return "replay" if previous[1] == amount else "conflict"
    if state.revoked & (1 << owner):
        return "revoked"
    grant, day, unresolved = totals(state)
    if grant[owner] + amount > GRANT_CAP[owner]:
        return "grant_limit"
    if day[state.day] + amount > DAY_CAP:
        return "day_limit"
    if policy == "A2" and unresolved + amount > UNRESOLVED_CAP:
        return "unresolved_limit"
    return "fresh"


def step(state, action, policy):
    kind, *args = action
    if kind == "rollover":
        return State(1, state.revoked, state.ops) if state.day == 0 else state
    if kind == "revoke":
        return State(state.day, state.revoked | (1 << args[0]), state.ops)
    if kind == "reserve":
        index, amount = args
        if reservation_result(state, index, amount, policy) != "fresh":
            return state
        return replace_op(state, index, (state.day, amount, "pending"))
    index = args[0]
    op = state.ops[index]
    if op is None:
        return state
    day, amount, status = op
    # Decline means a definitive preflight failure before any provider POST.
    # Unknown can settle only via a verified receipt, never via a decline.
    allowed = {"pending": ("unknown", "submitted", "declined"), "unknown": ("submitted",)}
    if kind in allowed.get(status, ()):
        return replace_op(state, index, (day, amount, kind))
    return state


def actions():
    yield ("rollover",)
    for owner in range(2):
        yield ("revoke", owner)
    for index in range(len(SLOTS)):
        for amount in AMOUNTS:
            yield ("reserve", index, amount)
        for status in ("unknown", "submitted", "declined"):
            yield (status, index)


ACTIONS = tuple(actions())


def explore(policy):
    if policy not in ("A1", "A2"):
        raise ValueError("unknown policy")
    initial = State()
    queue = deque([initial])
    parents = {initial: None}
    first_violation = None
    transitions = 0
    while queue:
        state = queue.popleft()
        grant, day, unresolved = totals(state)
        assert all(v <= cap for v, cap in zip(grant, GRANT_CAP))
        assert all(v <= DAY_CAP for v in day)
        if unresolved > UNRESOLVED_CAP:
            if policy == "A2":
                raise AssertionError("A2 unresolved cap exceeded")
            if first_violation is None:
                trace = []
                cursor = state
                while parents[cursor] is not None:
                    cursor, action = parents[cursor]
                    trace.append(action)
                first_violation = tuple(reversed(trace))
        for action in ACTIONS:
            successor = step(state, action, policy)
            if successor == state:
                continue
            transitions += 1
            if successor not in parents:
                parents[successor] = (state, action)
                queue.append(successor)
    return {"states": len(parents), "state_changing_edges": transitions,
            "shortest_unresolved_violation": first_violation}


def main():
    print(json.dumps({"bounds": {"days": 2, "agents": 2, "grants": 2,
                                "request_slots": len(SLOTS), "amounts": AMOUNTS,
                                "grant_caps": GRANT_CAP, "daily_cap": DAY_CAP,
                                "unresolved_cap": UNRESOLVED_CAP},
                      "A1": explore("A1"), "A2": explore("A2")}, indent=2))


if __name__ == "__main__":
    main()
