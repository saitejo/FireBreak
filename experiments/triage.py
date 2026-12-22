"""Synthetic offline review prioritization. Never use for payment decisions."""
import math
import random

FEATURES = ("amount_scaled", "velocity_scaled", "new_customer", "policy_exception", "reason_change")


def sigmoid(x):
    if x >= 0:
        return 1 / (1 + math.exp(-x))
    e = math.exp(x)
    return e / (1 + e)


def generate(seed=731):
    """Rows are (day, features, label); features exist before review."""
    rng = random.Random(seed)
    rows = []
    for day in range(24):
        for _ in range(80):
            amount = rng.random()
            velocity = rng.random() ** 2
            new = int(rng.random() < (0.23 if day < 16 else 0.38))
            exception = int(rng.random() < 0.17)
            change = int(rng.random() < (0.15 if day < 16 else 0.30))
            x = (amount, velocity, new, exception, change)
            # Synthetic reviewer escalation probability, with temporal drift.
            logit = (-3.8 + 1.0 * amount + 2.5 * velocity + 0.8 * new
                     + 1.8 * exception + 1.2 * change
                     + (0.35 - 0.5 * change if day >= 16 else 0))
            rows.append((day, x, int(rng.random() < sigmoid(logit))))
    return rows


def fit(rows, penalty=0.015, steps=1600, rate=0.3):
    """Full-batch gradient descent on mean logistic loss + L2/2."""
    weights = [0.0] * (len(FEATURES) + 1)
    for _ in range(steps):
        gradient = [0.0] * len(weights)
        for _, x, y in rows:
            z = weights[0] + sum(w * v for w, v in zip(weights[1:], x))
            error = sigmoid(z) - y
            gradient[0] += error
            for j, value in enumerate(x, 1):
                gradient[j] += error * value
        for j in range(len(weights)):
            weights[j] -= rate * (gradient[j] / len(rows) + (penalty * weights[j] if j else 0))
    return weights


def learned(x, weights):
    return sigmoid(weights[0] + sum(w * v for w, v in zip(weights[1:], x)))


def heuristic(x):
    """Predeclared fixed review ranking and probability mapping."""
    amount, velocity, new, exception, change = x
    return sigmoid(-3.5 + 2 * amount + 1.5 * velocity + 0.5 * new + 1.5 * exception)


def metrics(rows, scores, capacity=0.20):
    if not rows:
        raise ValueError("empty evaluation set")
    # Stable sorting breaks ties in input order.
    order = sorted(range(len(rows)), key=lambda i: -scores[i])
    k = max(1, int(len(rows) * capacity))
    positives = sum(row[2] for row in rows)
    hits = sum(rows[i][2] for i in order[:k])
    seen = 0
    precision_sum = 0.0
    for rank, i in enumerate(order, 1):
        if rows[i][2]:
            seen += 1
            precision_sum += seen / rank
    return {"precision": hits / k, "recall": hits / positives if positives else 0.0,
            "AP": precision_sum / positives if positives else 0.0,
            "Brier": sum((p - row[2]) ** 2 for row, p in zip(rows, scores)) / len(rows)}


def bootstrap(rows, baseline, model, repeats=500, seed=82):
    """Paired day-cluster bootstrap of model minus baseline metrics."""
    rng = random.Random(seed)
    days = sorted({r[0] for r in rows})
    groups = {d: [i for i, r in enumerate(rows) if r[0] == d] for d in days}
    diffs = {k: [] for k in metrics(rows, baseline)}
    for _ in range(repeats):
        indices = [i for d in rng.choices(days, k=len(days)) for i in groups[d]]
        sample = [rows[i] for i in indices]
        a = metrics(sample, [baseline[i] for i in indices])
        b = metrics(sample, [model[i] for i in indices])
        for key in diffs:
            diffs[key].append(b[key] - a[key])
    return {k: (sorted(v)[int(.025 * repeats)], sorted(v)[min(repeats - 1, int(.975 * repeats))])
            for k, v in diffs.items()}


def main():
    rows = generate()
    train = [r for r in rows if r[0] < 16]
    test = [r for r in rows if r[0] >= 16]
    weights = fit(train)
    baseline = [heuristic(r[1]) for r in test]
    model = [learned(r[1], weights) for r in test]
    print("train/test", len(train), len(test), "test positives", sum(r[2] for r in test))
    print("weights", [round(w, 4) for w in weights])
    for name, values in (("heuristic", metrics(test, baseline)), ("learned", metrics(test, model)),
                         ("paired 95% day bootstrap delta", bootstrap(test, baseline, model))):
        print(name, {k: tuple(round(z, 4) for z in v) if isinstance(v, tuple) else round(v, 4)
                     for k, v in values.items()})


if __name__ == "__main__":
    main()
