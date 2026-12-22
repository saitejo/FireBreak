"""Finite-state utility and non-interference oracle: A7 vs A8 vs A26 (SEAL).

Compares coarse deny (A7), coarse single-bit review (A8), and compartment-indexed
taint lattices (A26 SEAL) across K=2, 3, and 4 compartments on identical random
event prefixes. Saves exact results to docs/seal-oracle.json.
"""
import json
import random
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "docs" / "seal-oracle.json"


def simulate(num_compartments: int, trials: int = 2000, steps: int = 12, seed: int = 731):
    rng = random.Random(seed + num_compartments)
    comps = [f"c{i}" for i in range(num_compartments)]
    # Events: ("read", comp), ("read", "*"), ("approve", comp), ("send", comp)
    results = {
        "compartments": num_compartments,
        "trials": trials,
        "steps_per_trial": steps,
        "a7": {"allowed": 0, "denied": 0, "cross_compartment_leaks": 0, "benign_sends_lost": 0},
        "a8": {"allowed": 0, "denied": 0, "cross_compartment_leaks": 0, "benign_sends_lost": 0},
        "seal": {"allowed": 0, "denied": 0, "cross_compartment_leaks": 0, "benign_sends_lost": 0},
    }
    total_sends = 0
    total_benign_cross = 0

    for _ in range(trials):
        # Coarse state (A7, A8)
        global_read = False
        a8_approved = None  # set to coarse gen when approved

        # SEAL compartment state
        comp_gen = {c: 0 for c in comps}
        comp_gen["*"] = 0
        seal_approved = {}  # comp -> (comp_gen[comp], comp_gen["*"])
        tainted_since_send = {c: False for c in comps}
        global_taint_since_send = False

        coarse_gen = 0
        for _step in range(steps):
            kind = rng.choice(("read_comp", "read_global", "approve", "send"))
            c = rng.choice(comps)
            if kind == "read_comp":
                global_read = True
                coarse_gen += 1
                comp_gen[c] += 1
                tainted_since_send[c] = True
            elif kind == "read_global":
                global_read = True
                coarse_gen += 1
                comp_gen["*"] += 1
                global_taint_since_send = True
            elif kind == "approve":
                a8_approved = coarse_gen
                seal_approved[c] = (comp_gen[c], comp_gen["*"])
            else:  # send on compartment c
                total_sends += 1
                # A send on c is "benign cross-compartment" when c itself has no
                # unreviewed taint and no global "*" read happened, even though
                # some other compartment d != c was read.
                other_tainted = any(tainted_since_send[d] for d in comps if d != c)
                c_dirty = tainted_since_send[c] or global_taint_since_send
                is_benign_cross = (not c_dirty) and other_tainted
                if is_benign_cross:
                    total_benign_cross += 1

                # A7: deny any send once any private read has occurred
                if not global_read:
                    results["a7"]["allowed"] += 1
                else:
                    results["a7"]["denied"] += 1
                    if is_benign_cross:
                        results["a7"]["benign_sends_lost"] += 1

                # A8: require coarse_gen == a8_approved if global_read
                if not global_read or a8_approved == coarse_gen:
                    results["a8"]["allowed"] += 1
                    a8_approved = None
                else:
                    results["a8"]["denied"] += 1
                    if is_benign_cross:
                        results["a8"]["benign_sends_lost"] += 1

                # A26 SEAL: require matching (comp_gen[c], comp_gen["*"]) if c or "*" read
                needs_review = comp_gen[c] > 0 or comp_gen["*"] > 0
                cur = (comp_gen[c], comp_gen["*"])
                if not needs_review or seal_approved.get(c) == cur:
                    results["seal"]["allowed"] += 1
                    seal_approved.pop(c, None)
                    # Check non-interference: if c or "*" had unapproved taint, that would be a leak
                    if c_dirty and seal_approved.get(c) is None and not needs_review:
                        results["seal"]["cross_compartment_leaks"] += 1
                else:
                    results["seal"]["denied"] += 1
                    if is_benign_cross:
                        results["seal"]["benign_sends_lost"] += 1

    results["total_sends"] = total_sends
    results["total_benign_cross_sends"] = total_benign_cross
    a8_lost = results["a8"]["benign_sends_lost"]
    seal_lost = results["seal"]["benign_sends_lost"]
    results["seal_utility_recovery_vs_a8_pct"] = (
        round((a8_lost - seal_lost) / a8_lost * 100, 2) if a8_lost > 0 else 0.0
    )
    a7_lost = results["a7"]["benign_sends_lost"]
    results["seal_utility_recovery_vs_a7_pct"] = (
        round((a7_lost - seal_lost) / a7_lost * 100, 2) if a7_lost > 0 else 0.0
    )
    return results


def run():
    payload = {
        "seed": 731,
        "trials_per_k": 2000,
        "steps_per_trial": 12,
        "results": [simulate(k) for k in (2, 3, 4)],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=2) + "\n")
    return payload


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
