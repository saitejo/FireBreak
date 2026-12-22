"""Independent synthetic reference model for optional shared workflow exposure."""
from dataclasses import dataclass
from itertools import product
import json

EFFECTS = ("read", "private_read", "write", "external")


@dataclass(frozen=True)
class Caps:
    values: tuple

    def __post_init__(self):
        if (type(self.values) is not tuple or len(self.values) != len(EFFECTS)
                or any(type(n) is not int or n < 0 for n in self.values)):
            raise ValueError("expected four nonnegative integer caps")


@dataclass(frozen=True)
class Grant:
    run: str
    agent: str
    grant: str
    effect: str


@dataclass(frozen=True)
class Request:
    scope: Grant
    request: str
    units: int


@dataclass(frozen=True)
class Receipt:
    request: Request
    status: str


class Oracle:
    """No provider calls. A fresh admission consumes gross exposure forever."""

    def __init__(self, caps, grants, shared):
        self.caps = caps
        self.grants = {(g.run, g.grant): g for g in grants}
        if len(self.grants) != len(grants) or any(g.effect not in EFFECTS for g in grants):
            raise ValueError("invalid grant registry")
        self.shared = shared
        self.receipts = {}
        self.spent = {}

    def reserve(self, request):
        g = request.scope
        if type(request.units) is not int or request.units <= 0:
            raise ValueError("invalid units")
        if self.grants.get((g.run, g.grant)) != g:
            return "denied"
        key = (g.run, g.agent, request.request)
        prior = self.receipts.get(key)
        if prior:
            return "replay" if prior.request == request else "conflict"
        dimension = EFFECTS.index(g.effect)
        grant_key = ("grant", g.run, g.grant)
        run_key = ("run", g.run, g.effect)
        if self.spent.get(grant_key, 0) + request.units > self.caps.values[dimension]:
            return "denied"
        if self.shared and self.spent.get(run_key, 0) + request.units > self.caps.values[dimension]:
            return "denied"
        self.spent[grant_key] = self.spent.get(grant_key, 0) + request.units
        self.spent[run_key] = self.spent.get(run_key, 0) + request.units
        self.receipts[key] = Receipt(request, "pending")
        return "admitted"

    def settle(self, request, status):
        if status not in ("unknown", "completed"):
            raise ValueError("invalid status")
        g = request.scope
        key = (g.run, g.agent, request.request)
        prior = self.receipts.get(key)
        if prior is None or prior.request != request:
            raise ValueError("missing receipt")
        if prior.status == "completed" and status != "completed":
            raise ValueError("invalid transition")
        self.receipts[key] = Receipt(request, status)
        # No credit is returned, including on completion or unknown.


def fixture():
    grants = tuple(Grant("r", agent, f"{agent}_{effect}", effect)
                   for agent in ("a", "b") for effect in EFFECTS)
    return grants


def enumerate_traces(depth=4):
    if type(depth) is not int or not 1 <= depth <= 5:
        raise ValueError("depth must be 1 through 5")
    grants = fixture()
    # Six fixed requests exercise all dimensions, shared external/write and replay.
    alphabet = tuple(Request(grants[i], f"q{i}", 1) for i in (0, 1, 2, 3, 6, 7))
    caps = Caps((2, 2, 1, 1))
    counts = {"traces": 0, "independent_admissions": 0, "shared_admissions": 0,
              "independent_cap_violations": 0, "shared_cap_violations": 0}
    for trace in product(alphabet, repeat=depth):
        models = [Oracle(caps, grants, shared) for shared in (False, True)]
        for model in models:
            admissions = sum(model.reserve(r) == "admitted" for r in trace)
            name = "shared" if model.shared else "independent"
            counts[name + "_admissions"] += admissions
            violation = any(model.spent.get(("run", "r", effect), 0) > cap
                            for effect, cap in zip(EFFECTS, caps.values))
            counts[name + "_cap_violations"] += int(violation)
        counts["traces"] += 1
    return counts


if __name__ == "__main__":
    print(json.dumps(enumerate_traces(), indent=2))
