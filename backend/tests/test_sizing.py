import random

import pytest

from experiments.sizing import DAY, bucket_capacity, exposure, quadratic_capacity, size


def test_randomized_oracle():
    rng = random.Random(517)
    for _ in range(500):
        t = 0
        rows = []
        for _ in range(rng.randrange(40)):
            t += rng.randrange(0, 20000)
            rows.append((t, rng.randrange(1, 10000), None))
        daily = rng.randrange(1, 100000)
        assert bucket_capacity(rows, daily) == quadratic_capacity(rows, daily)


def test_fractional_and_ties():
    rows = [(0, 1, 0), (1, 1, 2), (1, 1, None), (2, 2, 2)]
    assert bucket_capacity(rows, 1) == 5
    assert exposure(rows) == (5, 3)
    assert size([], 10)["min_bucket_cents"] == 0


def test_midnight_and_unresolved():
    rows = [(DAY - 1, 70, DAY + 1), (DAY, 60, None), (DAY + 1, 40, DAY + 1)]
    result = size(rows, 100, 100)
    assert result["max_gross_utc_day_cents"] == 100
    assert result["daily_fits"] and not result["unresolved_fits"]
    assert result["peak_unresolved_cents"] == 130
    assert result["min_bucket_cents"] == 170


@pytest.mark.parametrize("rows,daily", [
    ([(2, 1, None), (1, 1, None)], 10),
    ([(1, 0, None)], 10),
    ([(1, 1, 0)], 10),
    ([(1, 1, None)], 0),
])
def test_invalid(rows, daily):
    with pytest.raises(ValueError):
        size(rows, daily)
