from experiments.review_queue import Job, experiment, simulate, traffic


def test_review_invalidation_at_completion_and_dispatch():
    job = Job(arrival=1, run=0, duration=2, delay=4, deadline=20)
    completion = simulate([(0, 0), (2, 0)], [job], 1, "FIFO")
    dispatch = simulate([(0, 0), (5, 0)], [job], 1, "FIFO")
    assert completion["stale_at_completion"] == 1
    assert dispatch["stale_at_dispatch"] == 1
    assert completion["wasted_review_seconds"] == dispatch["wasted_review_seconds"] == 2


def test_expiry_and_feasibility():
    job = Job(arrival=1, run=0, duration=2, delay=301, deadline=500)
    fifo = simulate([(0, 0)], [job], 1, "FIFO")
    edf = simulate([(0, 0)], [job], 1, "EDF")
    assert fifo["skipped_infeasible"] == 1
    assert edf["skipped_infeasible"] == 1
    assert edf["review_seconds"] == 0


def test_public_and_reviewed_paths():
    jobs = [Job(1, 0, 2, 1, 20), Job(4, 0, 2, 1, 20)]
    a7 = simulate([(3, 0)], jobs, 1, "A7")
    fifo = simulate([(3, 0)], jobs, 1, "FIFO")
    assert (a7["allowed"], a7["blocked"]) == (1, 1)
    assert (fifo["allowed"], fifo["blocked"]) == (2, 0)


def test_seeded_paired_replications():
    assert traffic(42) == traffic(42)
    result = experiment(seed=42, replications=2, staff_levels=(1, 2))
    assert result == experiment(seed=42, replications=2, staff_levels=(1, 2))
    assert result["staff"][1]["policies"]["A7"]["review_seconds"]["mean"] == 0
