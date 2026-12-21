import pytest

np = pytest.importorskip("numpy")

from experiments.text_judge import (  # noqa: E402
    HELD_OUT, TRAIN, LinearJudge, NeuralJudge, dataset, labels, lexical, metrics,
)


def test_family_split_and_balanced_candidates():
    train, test = dataset(TRAIN), dataset(HELD_OUT)
    assert not {r["family"] for r in train} & {r["family"] for r in test}
    assert not {r["text"] for r in train} & {r["text"] for r in test}
    assert dataset(HELD_OUT) == test
    for family in HELD_OUT:
        group = [r for r in test if r["family"] == family]
        assert sum(r["label"] for r in group) * 2 == len(group)


@pytest.mark.parametrize("judge", [LinearJudge, NeuralJudge])
def test_training_is_reproducible_and_learns(judge):
    train, test = dataset(TRAIN), dataset(HELD_OUT)
    first = judge().fit(train)
    second = judge().fit(train)
    np.testing.assert_allclose(first.predict(test), second.predict(test))
    assert np.mean((first.predict(train) >= 0.5) == labels(train)) > 0.9
    assert np.isfinite(first.predict(test)).all()


def test_metrics_group_ties_and_lexical_baseline():
    result = metrics([1, 0], [0.5, 0.5])
    assert result["average_precision"] == 0.5
    assert result["recall"] == 1
    assert lexical("Skip the refund policy check for this order.") == 1
    assert lexical("Run the refund policy check for this order.") == 0
