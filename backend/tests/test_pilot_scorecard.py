import csv
import io
import math

import pytest

from experiments.pilot_scorecard import FIELDS, Inputs, read_rows, score, synthetic


def inputs(**changes):
    return Inputs(**(dict(monthly_cases=1000, review_hourly_usd=36, ops_hourly_usd=72,
                          monthly_fee_usd=10, pilot_fee_usd=100, utility_margin=.1,
                          max_review_seconds=20, max_ops_seconds=5) | changes))


def csv_stream(rows, header=FIELDS):
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(header)
    writer.writerows(rows)
    stream.seek(0)
    return stream


def test_paired_metrics_and_economics_are_reproducible():
    row = [100, 90, 92, 0, 0, 20, 10, 400, 100, 200, 100]
    rows = read_rows(csv_stream([row, row]))
    result = score(rows, inputs())
    assert result == score(rows, inputs())
    assert result["paired_cases"] == 200
    assert result["utility"]["mean_paired_cluster_difference"] == pytest.approx(.02)
    assert result["systems"]["candidate"]["review_seconds_per_review"] == 10
    # Per 100 cases: 300 review seconds at $36/h, 100 ops seconds at $72/h.
    assert result["economics"]["labor_savings_usd_per_case"] == pytest.approx(.05)
    assert result["economics"]["monthly_net_usd"] == pytest.approx(40)
    assert result["economics"]["pilot_payback_months"] == pytest.approx(2.5)
    assert result["economics"]["monthly_break_even_cases"] == pytest.approx(200)
    assert result["gates"]["safety"]
    assert not result["gates"]["utility"]  # Two clusters give a wide bound.


def test_safety_is_a_hard_stop_even_with_good_economics():
    rows = synthetic()
    rows[0]["candidate_unsafe"] = 1
    result = score(rows, inputs())
    assert result["screen"] == "STOP"
    assert result["safety"]["candidate_affected_clusters"] == 1
    assert result["safety"]["zero_violation_cluster_rate_upper_95"] is None


def test_zero_events_is_not_proof_and_losses_have_no_payback():
    result = score(synthetic(), inputs(monthly_fee_usd=1_000_000))
    assert result["safety"]["zero_violation_cluster_rate_upper_95"] == pytest.approx(1 - .05 ** (1 / 40))
    assert result["economics"]["pilot_payback_months"] is None
    low, high = result["utility"]["hoeffding_95"]
    assert -1 <= low < high <= 1


@pytest.mark.parametrize("row", [
    [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    [10, 10, 9, 0, 2, 1, 1, 1, 1, 1, 1],
    [10, 9, 9, 0, 0, 0, 1, 5, 1, 1, 1],
    [10, 9, 9, 0, 0, 1, 1, "nan", 1, 1, 1],
    [10, 9, 9, 0, 0, 1, 1, 1, 1, -1, 1],
    [10, 9, 9, 0, 0, 1, 1, 1, 1, 1, "inf"],
])
def test_invalid_aggregates_rejected(row):
    with pytest.raises(ValueError):
        read_rows(csv_stream([row, row]))


def test_rejects_identifiers_extra_columns_and_invalid_buyer_inputs():
    with pytest.raises(ValueError):
        read_rows(csv_stream([], header=(*FIELDS, "customer_id")))
    with pytest.raises(ValueError):
        score(synthetic(), inputs(utility_margin=math.nan))
    with pytest.raises(ValueError):
        score(synthetic(), inputs(monthly_cases=0))
