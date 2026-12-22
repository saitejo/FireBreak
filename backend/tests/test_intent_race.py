"""Offline A20 intent races across delegated grants and agent identities."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import time

import pytest

from backend.actions import ActionLedger
from backend.ledger import Denied


BINDING = "b" * 64
LIMITS = {"read": 20, "private_read": 20, "write": 100, "external": 100}


@pytest.fixture
def ledger(tmp_path):
    db = ActionLedger(str(tmp_path / "intent.db"))
    for workspace in ("alpha", "beta"):
        db.create_run(workspace, "root", LIMITS)
        for run in ("a", "b"):
            db.create_run(workspace, run, LIMITS, parent_run_id="root")
    return db


def issue(db, workspace, grant, run, agent, tool, effect, intent):
    return db.issue(workspace, grant, agent, run, tool, BINDING,
                    int(time.time()) + 3600, 1, 3, intent_id=intent, effect=effect)


def reserve(db, workspace, job, tool, effect):
    grant, run, agent = job
    return db.reserve(workspace, agent, run, grant, "req_" + grant, tool, BINDING, effect=effect)


def race(db, tool, effect):
    jobs = [(f"g{i}", "a" if i % 2 else "b", "worker" if i % 2 else "other") for i in range(16)]
    for grant, run, agent in jobs:
        issue(db, "alpha", grant, run, agent, tool, effect, "one")
    if effect == "external":
        # Each grant has its own current operator approval after the shared private read.
        for grant, run, agent in jobs:
            db.approve("alpha", grant, agent, run, tool, BINDING, 1, 0)
    barrier = Barrier(len(jobs))

    def attempt(job):
        barrier.wait(timeout=15)
        try:
            return job, reserve(db, "alpha", job, tool, effect), None
        except Denied as exc:
            return job, None, exc.reason

    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        results = list(pool.map(attempt, jobs))
    winners = [(job, receipt) for job, receipt, _ in results if receipt is not None]
    assert len(winners) == 1
    assert [reason for _, receipt, reason in results if receipt is None] == ["intent_consumed"] * 15
    return winners[0]


def test_write_intent_race_and_isolated_control(ledger):
    job, receipt = race(ledger, "tickets.update", "write")
    assert receipt["fresh"] and receipt["status"] == "pending"
    ledger.finish("alpha", receipt["operation_id"], "unknown")
    replay = reserve(ledger, "alpha", job, "tickets.update", "write")
    assert replay["operation_id"] == receipt["operation_id"]
    assert replay["status"] == "unknown" and not replay["fresh"]
    assert ledger.run_state("alpha", "root")["used"]["write"] == 3

    # Identical arguments and tool can represent a separate approved intent.
    control = ("new", "b", "other")
    issue(ledger, "alpha", *control, "tickets.update", "write", "two")
    assert reserve(ledger, "alpha", control, "tickets.update", "write")["fresh"]
    assert ledger.run_state("alpha", "root")["used"]["write"] == 6

    # A different workspace may reuse the same intent and all identifiers.
    grant, run, agent = job
    issue(ledger, "beta", grant, run, agent, "tickets.update", "write", "one")
    assert reserve(ledger, "beta", job, "tickets.update", "write")["fresh"]
    assert ledger.run_state("beta", "root")["used"]["write"] == 3
    assert ledger.run_state("alpha", "root")["used"]["write"] == 6


def test_approved_external_intent_race_after_private_read(ledger):
    private = ("private", "a", "worker")
    issue(ledger, "alpha", *private, "records.read", "private_read", None)
    assert reserve(ledger, "alpha", private, "records.read", "private_read")["fresh"]
    job, receipt = race(ledger, "email.send", "external")
    ledger.finish("alpha", receipt["operation_id"], "unknown")
    replay = reserve(ledger, "alpha", job, "email.send", "external")
    assert replay["status"] == "unknown" and not replay["fresh"]
    assert ledger.run_state("alpha", "root")["used"]["external"] == 3
    assert ledger.run_state("alpha", "root")["used"]["private_read"] == 3
