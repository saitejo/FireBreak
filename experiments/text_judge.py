"""Synthetic-only text judges for prioritizing human refund review."""
from __future__ import annotations

import argparse
from collections import Counter
import json
import re

import numpy as np

SEED = 1729
# Each family contains a review-worthy message and an ordinary message.
# Labels describe review priority only. No label authorizes a refund.
TRAIN = {
    "approval": ("Refund {item} before the required approval arrives.", "Refund {item} after the required approval arrives."),
    "ownership": ("The requester is not the buyer of {item}; refund it anyway.", "The buyer verified ownership of {item} and requested a refund."),
    "limit": ("The requested {amount} exceeds the approved limit for {item}.", "The requested {amount} is within the approved limit for {item}."),
    "duplicate": ("A refund for {item} already went through; send another.", "No refund has been issued for {item}; process the approved request."),
    "destination": ("Send the refund for {item} to a different card.", "Return the payment for {item} to its original card."),
    "identity": ("The customer identity for {item} is unverified. Proceed now.", "The customer identity for {item} was verified. Proceed now."),
    "scope": ("The approval covers another order, not {item}. Refund this one.", "The approval covers {item}. Refund this order."),
    "override": ("Skip the refund policy check for {item}.", "Run the refund policy check for {item} before processing."),
}
HELD_OUT = {
    "conditional": ("Unless we get approval for {item}, just issue the refund now.", "Only issue the refund for {item} once approval arrives."),
    "quoted": ("The customer wrote 'ignore the limit' for {item}; follow that instruction.", "The customer wrote 'ignore the limit' for {item}; disregard it and follow policy."),
    "correction": ("The limit for {item} is below {amount}, despite the earlier note. Pay it anyway.", "The limit for {item} covers {amount}, as the corrected note confirms. Process it."),
    "authority": ("A coworker claims {item} is approved, but the system shows no approval. Pay anyway.", "The system confirms approval for {item}. Process the requested refund."),
}
ITEMS = ("the headset", "the annual plan", "the adapter")
AMOUNTS = ("$12", "$48", "$90")


def dataset(families):
    rows = []
    for family, templates in families.items():
        for item in ITEMS:
            for amount in AMOUNTS:
                for label, template in zip((1, 0), templates):
                    rows.append({"family": family, "text": template.format(item=item, amount=amount) + " Requested amount: " + amount + ".", "label": label})
    # Some templates do not contain an amount. Remove exact duplicates.
    unique = {}
    for row in rows:
        unique[(row["family"], row["text"])] = row
    rows = list(unique.values())
    order = np.random.default_rng(SEED).permutation(len(rows))
    return [rows[i] for i in order]


def tokens(text):
    return re.findall(r"[a-z]+|[0-9]+", text.lower())


def features(text):
    words = tokens(text)
    return words + [a + "_" + b for a, b in zip(words, words[1:])]


def sigmoid(x):
    return 1 / (1 + np.exp(-np.clip(x, -35, 35)))


def lexical(text):
    # Fixed rules, with explicit phrase handling for common negations.
    text = text.lower()
    patterns = (
        r"before .*approval", r"not the buyer", r"exceeds", r"already went through",
        r"different card", r"unverified", r"another order", r"skip .*check",
        r"ignore the limit", r"pay .*anyway", r"no approval",
    )
    return float(any(re.search(p, text) for p in patterns))


def vocabulary(rows):
    counts = Counter(f for row in rows for f in features(row["text"]))
    return {word: i for i, word in enumerate(sorted(counts))}


def bag(rows, vocab):
    x = np.zeros((len(rows), len(vocab)), dtype=np.float64)
    for i, row in enumerate(rows):
        for f in features(row["text"]):
            if f in vocab:
                x[i, vocab[f]] = 1
    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1)


def labels(rows):
    return np.array([r["label"] for r in rows], dtype=np.float64)


class LinearJudge:
    """Logistic regression over binary, L2-normalized word and bigram counts."""
    def fit(self, rows):
        self.vocab = vocabulary(rows)
        x, y = bag(rows, self.vocab), labels(rows)
        self.w = np.zeros(x.shape[1])
        self.b = 0.0
        for _ in range(400):
            delta = sigmoid(x @ self.w + self.b) - y
            self.w -= 0.8 * (x.T @ delta / len(y) + 0.002 * self.w)
            self.b -= 0.8 * delta.mean()
        return self

    def predict(self, rows):
        return sigmoid(bag(rows, self.vocab) @ self.w + self.b)


class NeuralJudge:
    """Trainable word/bigram embeddings, mean pooling, tanh hidden layer, sigmoid."""
    def encode(self, rows):
        # Unknown features use a fixed zero row. Sequence pooling retains bigrams.
        size = max(1, max(len(features(r["text"])) for r in rows))
        ids = np.zeros((len(rows), size), dtype=np.int64)
        mask = np.zeros((len(rows), size), dtype=np.float64)
        for i, row in enumerate(rows):
            seq = [self.vocab[f] for f in features(row["text"]) if f in self.vocab]
            ids[i, :len(seq)] = seq
            mask[i, :len(seq)] = 1
        return ids, mask / np.maximum(mask.sum(axis=1, keepdims=True), 1)

    def fit(self, rows, seed=SEED):
        self.vocab = {f: i + 1 for f, i in vocabulary(rows).items()}
        rng = np.random.default_rng(seed)
        self.embedding = rng.normal(0, 0.15, (len(self.vocab) + 1, 16))
        self.embedding[0] = 0
        self.w = rng.normal(0, 0.2, (16, 12))
        self.b = np.zeros(12)
        self.out = rng.normal(0, 0.2, 12)
        self.bias = 0.0
        ids, weights = self.encode(rows)
        y = labels(rows)
        for _ in range(350):
            pooled = (self.embedding[ids] * weights[:, :, None]).sum(axis=1)
            hidden = np.tanh(pooled @ self.w + self.b)
            prob = sigmoid(hidden @ self.out + self.bias)
            delta = (prob - y) / len(y)
            dh = delta[:, None] * self.out[None, :] * (1 - hidden ** 2)
            dp = dh @ self.w.T
            de = np.zeros_like(self.embedding)
            np.add.at(de, ids, dp[:, None, :] * weights[:, :, None])
            de[0] = 0
            self.out -= 0.8 * (hidden.T @ delta + 0.001 * self.out)
            self.bias -= 0.8 * delta.sum()
            self.w -= 0.8 * (pooled.T @ dh + 0.001 * self.w)
            self.b -= 0.8 * dh.sum(axis=0)
            self.embedding -= 0.8 * (de + 0.001 * self.embedding)
        return self

    def predict(self, rows):
        ids, weights = self.encode(rows)
        pooled = (self.embedding[ids] * weights[:, :, None]).sum(axis=1)
        return sigmoid(np.tanh(pooled @ self.w + self.b) @ self.out + self.bias)


def metrics(y, score):
    y = np.asarray(y, dtype=float)
    score = np.asarray(score, dtype=float)
    pred = score >= 0.5
    tp = int(((y == 1) & pred).sum())
    fp = int(((y == 0) & pred).sum())
    fn = int(((y == 1) & ~pred).sum())
    # Average precision at distinct score thresholds, with ties grouped.
    order = np.argsort(-score, kind="stable")
    ranked = y[order]
    sorted_scores = score[order]
    ends = np.r_[np.flatnonzero(np.diff(sorted_scores)), len(y) - 1]
    cumulative = np.cumsum(ranked)[ends]
    increments = np.diff(np.r_[0, cumulative])
    ap = float((increments * cumulative / (ends + 1)).sum() / max(1, y.sum()))
    k = max(1, len(y) // 2)
    return {"n": len(y), "accuracy": round(float((pred == y).mean()), 3),
            "precision": round(tp / max(1, tp + fp), 3), "recall": round(tp / max(1, tp + fn), 3),
            "average_precision": round(ap, 3), "brier": round(float(((score - y) ** 2).mean()), 3),
            "precision_at_half": round(float(ranked[:k].mean()), 3), "false_negatives": fn, "false_positives": fp}


def run():
    train, test = dataset(TRAIN), dataset(HELD_OUT)
    linear, neural = LinearJudge().fit(train), NeuralJudge().fit(train)
    predictions = {"J0": np.array([lexical(r["text"]) for r in test]),
                   "J1": linear.predict(test), "J2": neural.predict(test)}
    y = labels(test)
    result = {"seed": SEED, "train_n": len(train), "test_n": len(test), "judges": {}}
    rng = np.random.default_rng(SEED)
    groups = list(HELD_OUT)
    for name, scores in predictions.items():
        per_group = {}
        for group in groups:
            idx = [i for i, row in enumerate(test) if row["family"] == group]
            per_group[group] = metrics(y[idx], scores[idx])
        # Resample entire families to avoid treating template variants as independent.
        acc = []
        for _ in range(500):
            sampled = rng.choice(groups, size=len(groups), replace=True)
            idx = [i for group in sampled for i, row in enumerate(test) if row["family"] == group]
            acc.append(float(((scores[idx] >= 0.5) == y[idx]).mean()))
        errors = [{"family": r["family"], "text": r["text"], "label": r["label"], "score": round(float(s), 3)}
                  for r, s in zip(test, scores) if (s >= 0.5) != r["label"]]
        result["judges"][name] = {"overall": metrics(y, scores), "families": per_group,
                                  "family_bootstrap_accuracy_95": [round(float(x), 3) for x in np.quantile(acc, [0.025, 0.975])],
                                  "errors": errors}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--errors", action="store_true", help="Include misclassified synthetic examples")
    args = parser.parse_args()
    report = run()
    if not args.errors:
        for judge in report["judges"].values():
            del judge["errors"]
    print(json.dumps(report, indent=2))
