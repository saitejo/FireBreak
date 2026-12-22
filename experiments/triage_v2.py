"""Offline temporal calibration experiment. Scores never authorize payments."""

try:
    from . import triage as t1
except ImportError:
    import triage as t1


def logit(x, weights):
    return weights[0] + sum(w * v for w, v in zip(weights[1:], x))


def calibrate(logits, labels, steps=1600, rate=0.1, penalty=0.01):
    a, c = 0.0, 1.0
    for _ in range(steps):
        errors = [t1.sigmoid(a + c * z) - y for z, y in zip(logits, labels)]
        da = sum(errors) / len(errors) + penalty * a
        dc = sum(e * z for e, z in zip(errors, logits)) / len(errors) + penalty * (c - 1)
        a -= rate * da
        c = max(0.01, c - rate * dc)
    return a, c


def fit(rows):
    early = [r for r in rows if r[0] < 12]
    calibration = [r for r in rows if 12 <= r[0] < 16]
    if not early or not calibration or any(r[0] >= 16 for r in rows):
        raise ValueError("fit requires training days 0–15 only")
    early_weights = t1.fit(early)
    a, c = calibrate([logit(x, early_weights) for _, x, _ in calibration],
                     [y for _, _, y in calibration])
    return t1.fit(rows), a, c


def predict(x, fitted):
    weights, a, c = fitted
    return t1.sigmoid(a + c * logit(x, weights))


def main():
    rows = t1.generate(seed=1907)
    train = [r for r in rows if r[0] < 16]
    test = [r for r in rows if r[0] >= 16]
    fitted = fit(train)
    weights, a, c = fitted
    scores = {
        "T0": [t1.heuristic(x) for _, x, _ in test],
        "T1": [t1.learned(x, weights) for _, x, _ in test],
        "T2": [predict(x, fitted) for _, x, _ in test],
    }
    results = {name: t1.metrics(test, s) for name, s in scores.items()}
    print("train/test/positives", len(train), len(test), sum(y for _, _, y in test))
    print("calibration a,c", round(a, 6), round(c, 6))
    for name, result in results.items():
        print(name, {k: round(v, 6) for k, v in result.items()})
    intervals = t1.bootstrap(test, scores["T1"], scores["T2"])
    print("T2 minus T1 95% intervals", {k: tuple(round(x, 6) for x in v) for k, v in intervals.items()})
    promote = (intervals["Brier"][1] < 0
               and results["T2"]["precision"] >= results["T1"]["precision"] - .02
               and results["T2"]["AP"] >= results["T1"]["AP"] - .02)
    print("promote", promote)


if __name__ == "__main__":
    main()
