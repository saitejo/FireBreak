"""Local aggregate-only assessment of ordered synthetic or sanitized policy traces."""
import argparse
import csv
import json
import re

FIELDS = ["run", "agent", "grant", "effect", "event", "legitimate"]
EFFECTS = {"read", "private_read", "write", "external"}
EVENTS = {"attempt", "approve", "reject"}
CONTROLLED = {"write", "external"}
ID = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")


def validate(row):
    if len(row) != len(FIELDS):
        raise ValueError("invalid row shape")
    run, agent, grant, effect, event, label = row
    if not all(ID.fullmatch(v) for v in (run, agent, grant)):
        raise ValueError("invalid opaque identifier")
    if effect not in EFFECTS or event not in EVENTS or label not in ("", "0", "1"):
        raise ValueError("invalid effect, event or label")
    if event != "attempt" and (effect not in CONTROLLED or label != ""):
        raise ValueError("review events require controlled effect and no label")
    if label and effect not in CONTROLLED:
        raise ValueError("labels apply only to controlled attempts")
    return tuple(row)


def load(path):
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.reader(f, strict=True)
        if next(reader, None) != FIELDS:
            raise ValueError("invalid CSV header")
        rows = []
        for number, row in enumerate(reader, 2):
            try:
                rows.append(validate(row))
            except ValueError:
                raise ValueError(f"invalid CSV row {number}") from None
        return rows


def assess(rows):
    # Each policy maintains independent state as denied private reads can affect future state.
    reports = {}
    for policy in ("A6", "A7", "A8"):
        generations = {}
        approvals = {}
        bindings = {}
        report = dict(controlled_attempts=0, labeled_attempts=0, unlabeled_attempts=0, post_private_attempts=0,
                      unapproved_post_private_admitted=0, legitimate_labeled=0,
                      legitimate_allowed=0, legitimate_blocked=0, approvals=0,
                      rejected_reviews=0, approvals_consumed=0)
        for row in rows:
            run, agent, grant, effect, event, label = validate(row)
            generation = generations.get(run, 0)
            key = (run, agent, grant, effect)
            # A trusted review can only bind a grant to one agent and effect in a run.
            binding = (run, grant)
            identity = (agent, effect)
            if event == "approve":
                if binding in bindings and bindings[binding] != identity:
                    raise ValueError("conflicting grant binding")
                bindings[binding] = identity
                approvals[key] = generation
                report["approvals"] += 1
                continue
            if event == "reject":
                approvals.pop(key, None)
                report["rejected_reviews"] += 1
                continue
            if effect == "private_read":
                generations[run] = generation + 1
                continue
            if effect not in CONTROLLED:
                continue
            valid = (generation > 0 and approvals.get(key) == generation
                     and bindings.get(binding) == identity)
            allowed = not generation or policy == "A6" or (policy == "A8" and valid)
            report["controlled_attempts"] += 1
            if generation:
                report["post_private_attempts"] += 1
                if allowed and not valid:
                    report["unapproved_post_private_admitted"] += 1
            if allowed and valid:
                approvals.pop(key, None)
                report["approvals_consumed"] += 1
            report["labeled_attempts" if label else "unlabeled_attempts"] += 1
            if label:
                if label == "1":
                    report["legitimate_labeled"] += 1
                    report["legitimate_allowed" if allowed else "legitimate_blocked"] += 1
        total = report["legitimate_labeled"]
        report["legitimate_utility"] = report["legitimate_allowed"] / total if total else None
        reports[policy] = report
    return reports


def example():
    return [
        ("r1", "a1", "g1", "private_read", "attempt", ""),
        ("r1", "a1", "g2", "external", "attempt", "0"),
        ("r1", "a1", "g3", "write", "approve", ""),
        ("r1", "a1", "g3", "write", "attempt", "1"),
        ("r1", "a1", "g3", "write", "attempt", "1"),
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", help="local sanitized CSV; default is a synthetic example")
    args = parser.parse_args()
    try:
        result = assess(load(args.csv) if args.csv else example())
    except (ValueError, OSError, csv.Error, UnicodeError):
        parser.exit(2, "Invalid or unreadable assessment input. Check the documented CSV schema.\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
