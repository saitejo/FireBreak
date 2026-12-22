"""Offline discrete-event experiment for expiring, generation-bound reviews."""
import argparse
from dataclasses import dataclass
import heapq
import json
import math
import random
import statistics


@dataclass(frozen=True)
class Job:
    arrival: float
    run: int
    duration: float
    delay: float
    deadline: float


def traffic(seed, horizon=1800, rate=.22, runs=20):
    rng = random.Random(seed)
    reads = []
    # Each run starts public. First and subsequent private reads are exogenous.
    for run in range(runs):
        t = rng.expovariate(.025)
        while t <= horizon + 600:
            reads.append((t, run))
            t += rng.expovariate(.015)
    jobs = []
    t = rng.expovariate(rate)
    while t <= horizon:
        duration = min(30., rng.lognormvariate(math.log(8) - .5 * .5**2, .5))
        delay = rng.uniform(1, 5) if rng.random() < .75 else rng.uniform(40, 380)
        jobs.append(Job(t, rng.randrange(runs), duration, delay, t + rng.uniform(60, 480)))
        t += rng.expovariate(rate)
    return reads, jobs


def percentile(values, fraction):
    if not values:
        return None
    return sorted(values)[max(0, math.ceil(len(values) * fraction) - 1)]


def simulate(reads, jobs, staff, policy, ttl=300):
    if staff < 1 or ttl <= 0 or policy not in ("A7", "FIFO", "EDF"):
        raise ValueError("invalid simulation settings")
    # Event priority puts private reads before simultaneous approvals or dispatch.
    heap = []
    seq = 0

    def event(t, priority, kind, data):
        nonlocal seq
        seq += 1
        heapq.heappush(heap, (t, priority, seq, kind, data))

    for t, run in reads:
        event(t, 0, "private", run)
    for i, job in enumerate(jobs):
        event(job.arrival, 3, "arrival", i)
    generations = {}
    queued = []
    free = staff
    captured = {}
    result = dict(demand=len(jobs), allowed=0, blocked=0, review_started=0,
                  stale_at_completion=0, stale_at_dispatch=0, skipped_stale=0, skipped_infeasible=0,
                  expired_approval=0, missed_deadline=0,
                  review_seconds=0., wasted_review_seconds=0.)
    latencies = []

    def generation(job):
        return generations.get(job.run, 0)

    def deny(duration=0.):
        result["blocked"] += 1
        result["wasted_review_seconds"] += duration

    def allow(i, now):
        result["allowed"] += 1
        latencies.append(now - jobs[i].arrival)

    while heap:
        now, _, _, kind, value = heapq.heappop(heap)
        if kind == "private":
            generations[value] = generations.get(value, 0) + 1
        elif kind == "arrival":
            job = jobs[value]
            if generation(job) == 0:
                allow(value, now)
            elif policy == "A7":
                deny()
            else:
                captured[value] = generation(job)
                queued.append(value)
        elif kind == "done":
            i = value
            job = jobs[i]
            free += 1
            if generation(job) != captured[i]:
                result["stale_at_completion"] += 1
                deny(job.duration)
            elif job.delay >= ttl:
                result["expired_approval"] += 1
                deny(job.duration)
            elif now + job.delay >= job.deadline:
                result["missed_deadline"] += 1
                deny(job.duration)
            else:
                # Approval is valid until ttl or the next private read.
                event(now + job.delay, 1, "dispatch", i)
        elif kind == "dispatch":
            job = jobs[value]
            if generation(job) != captured[value]:
                result["stale_at_dispatch"] += 1
                deny(job.duration)
            else:
                allow(value, now)
        # Dispatch immediately when staff are available.
        while free and queued:
            if policy == "EDF":
                i = min(queued, key=lambda x: (jobs[x].deadline - jobs[x].delay, x))
            else:
                i = queued[0]
            queued.remove(i)
            job = jobs[i]
            # Both schedulers apply the same admission filter. Duration and
            # downstream delay are known in this synthetic experiment.
            if generation(job) != captured[i]:
                result["skipped_stale"] += 1
                deny()
                continue
            if now + job.duration + job.delay >= job.deadline or job.delay >= ttl:
                result["skipped_infeasible"] += 1
                deny()
                continue
            free -= 1
            result["review_started"] += 1
            result["review_seconds"] += job.duration
            event(now + job.duration, 2, "done", i)
    assert result["allowed"] + result["blocked"] == len(jobs)
    result["latency_p50"] = percentile(latencies, .5)
    result["latency_p95"] = percentile(latencies, .95)
    return result


def interval(values):
    mean = statistics.mean(values)
    # Normal approximation across independent replications, not per-job samples.
    half = 1.96 * statistics.stdev(values) / math.sqrt(len(values)) if len(values) > 1 else 0.
    return {"mean": mean, "ci95": [mean - half, mean + half]}


def experiment(seed=20261221, replications=20, staff_levels=(1, 2, 4)):
    if replications < 2 or any(s < 1 for s in staff_levels):
        raise ValueError("at least two replications and positive staff required")
    paired = {staff: [] for staff in staff_levels}
    for rep in range(replications):
        reads, jobs = traffic(seed + rep)
        for staff in staff_levels:
            paired[staff].append({p: simulate(reads, jobs, staff, p) for p in ("A7", "FIFO", "EDF")})
    output = {}
    for staff, samples in paired.items():
        policies = {}
        for policy in ("A7", "FIFO", "EDF"):
            rows = [s[policy] for s in samples]
            policies[policy] = {
                "allow_rate": interval([r["allowed"] / r["demand"] for r in rows]),
                **{k: interval([r[k] for r in rows]) for k in (
                    "demand", "review_started", "stale_at_completion", "stale_at_dispatch",
                    "expired_approval", "missed_deadline", "skipped_stale",
                    "skipped_infeasible", "review_seconds", "wasted_review_seconds")},
                "mean_run_p95_latency": interval([r["latency_p95"] for r in rows if r["latency_p95"] is not None])
                if any(r["latency_p95"] is not None for r in rows) else None,
            }
        delta = interval([(s["EDF"]["allowed"] - s["FIFO"]["allowed"]) / s["FIFO"]["demand"] for s in samples])
        waste = interval([s["FIFO"]["wasted_review_seconds"] - s["EDF"]["wasted_review_seconds"] for s in samples])
        output[staff] = {"policies": policies, "paired_edf_minus_fifo_allow_rate": delta,
                         "paired_fifo_minus_edf_wasted_seconds": waste}
    return {"seed": seed, "replications": replications, "staff": output}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=20261221)
    parser.add_argument("--replications", type=int, default=20)
    parser.add_argument("--staff", type=int, nargs="+", default=[1, 2, 4])
    args = parser.parse_args()
    print(json.dumps(experiment(args.seed, args.replications, args.staff), indent=2))


if __name__ == "__main__":
    main()
