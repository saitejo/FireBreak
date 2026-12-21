import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "offline_triage", Path(__file__).resolve().parents[2] / "experiments" / "triage.py"
)
triage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(triage)


def test_generation_and_temporal_split():
    rows = triage.generate()
    assert rows == triage.generate()
    assert len(rows) == 1920
    assert all(len(x) == len(triage.FEATURES) and y in (0, 1) for _, x, y in rows)
    assert max(d for d, _, _ in rows if d < 16) < min(d for d, _, _ in rows if d >= 16)


def test_fit_and_scores():
    train = [r for r in triage.generate() if r[0] < 16]
    weights = triage.fit(train)
    assert len(weights) == len(triage.FEATURES) + 1
    assert all(0 <= triage.learned(x, weights) <= 1 for _, x, _ in train)
    assert triage.sigmoid(-1000) == 0
    assert triage.sigmoid(1000) == 1


def test_metrics_and_paired_bootstrap():
    rows = [(0, (), 1), (0, (), 0), (1, (), 1), (1, (), 0)]
    scores = [1, 0, 1, 0]
    m = triage.metrics(rows, scores, capacity=.5)
    assert m == {"precision": 1, "recall": 1, "AP": 1, "Brier": 0}
    assert all(v == (0, 0) for v in triage.bootstrap(rows, scores, scores, repeats=20).values())
