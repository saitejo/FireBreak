"""Concurrent compound reservations against independent ledger instances."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import sqlite3
from threading import Barrier
import time

import pytest

from backend.actions import ActionLedger
from backend.ledger import Denied

BINDING = "a" * 64
CAPS = dict(read=20, private_read=10, write=20, external=20)
CHILD = dict(read=10, private_read=8, write=10, external=10)


def setup_family(ledger):
    ledger.create_run("w", "root", CAPS)
    for run in ("child1", "child2"):
        ledger.create_run("w", run, CHILD, parent_run_id="root")


def issue(ledger, run, grant, agent, effect, vector):
    return ledger.issue(
        "w", grant, agent, run, "tool." + effect, BINDING, int(time.time()) + 3600,
        1, vector[effect], intent_id="intent_" + grant, effect=effect, effect_units=vector,
    )


def reserve(ledger, run, grant, agent, effect, request):
    try:
        receipt = ledger.reserve("w", agent, run, grant, request, "tool." + effect, BINDING, effect=effect)
        return "admitted", receipt
    except Denied as exc:
        return "denied", exc.reason


def race(jobs):
    barrier = Barrier(len(jobs))

    def start(job):
        barrier.wait(timeout=20)
        return job()

    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        return list(pool.map(start, jobs))


def test_compound_sibling_race_respects_shared_private_budget(tmp_path):
    path = tmp_path / "race.db"
    with ExitStack() as stack:
        owner = ActionLedger(path, require_budget=True)
        stack.callback(owner.close)
        setup_family(owner)
        grants = []
        for i in range(8):
            run = "child1" if i % 2 == 0 else "child2"
            grant = f"g{i}"
            agent = f"a{i}"
            issue(owner, run, grant, agent, "write", {"write": 1, "private_read": 3})
            grants.append((run, grant, agent))
        ledgers = [ActionLedger(path, require_budget=True) for _ in grants]
        for ledger in ledgers:
            stack.callback(ledger.close)
        jobs = [
            lambda ledger=ledger, run=run, grant=grant, agent=agent:
                reserve(ledger, run, grant, agent, "write", "q")
            for ledger, (run, grant, agent) in zip(ledgers, grants)
        ]
        results = race(jobs)
        assert sum(status == "admitted" for status, _ in results) == 3
        assert all(status == "admitted" or reason == "run_limit" for status, reason in results)
        used = owner.run_state("w", "root")["used"]
        assert used["private_read"] == 9 and used["write"] == 3
        assert sum(owner.run_state("w", r)["used"]["private_read"] for r in ("child1", "child2")) == 9
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT count(*),sum(used_calls) FROM action_grants").fetchone() == (8, 3)
            assert db.execute("SELECT count(*) FROM action_operations").fetchone()[0] == 3


class FailingLedger(ActionLedger):
    @staticmethod
    def _event(db, workspace, event, *args, **kwargs):
        if event == "reserved":
            raise sqlite3.OperationalError("injected event failure")
        return ActionLedger._event(db, workspace, event, *args, **kwargs)


def test_compound_reservation_event_failure_rolls_back(tmp_path):
    path = tmp_path / "rollback.db"
    with ExitStack() as stack:
        owner = ActionLedger(path, require_budget=True)
        stack.callback(owner.close)
        setup_family(owner)
        issue(owner, "child1", "g", "a", "write", {"write": 1, "private_read": 3})
        failing = FailingLedger(path, require_budget=True)
        stack.callback(failing.close)
        with pytest.raises(sqlite3.OperationalError, match="injected event failure"):
            failing.reserve("w", "a", "child1", "g", "q", "tool.write", BINDING, effect="write")
        assert owner.run_state("w", "root")["used"] == dict.fromkeys(CAPS, 0)
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT used_calls FROM action_grants WHERE grant_id='g'").fetchone()[0] == 0
            assert db.execute("SELECT count(*) FROM action_operations").fetchone()[0] == 0
        assert reserve(owner, "child1", "g", "a", "write", "q")[0] == "admitted"
        assert owner.run_state("w", "root")["used"]["private_read"] == 3


def test_compound_external_approval_stales_across_siblings(tmp_path):
    path = tmp_path / "review.db"
    with ExitStack() as stack:
        owner = ActionLedger(path, require_budget=True)
        stack.callback(owner.close)
        setup_family(owner)
        grants = [("child1", "g1", "a1"), ("child2", "g2", "a2")]
        for run, grant, agent in grants:
            issue(owner, run, grant, agent, "external", {"external": 1, "private_read": 1})
            owner.approve("w", grant, agent, run, "tool.external", BINDING, 0, 0)
        ledgers = [ActionLedger(path, require_budget=True) for _ in grants]
        for ledger in ledgers:
            stack.callback(ledger.close)
        jobs = [
            lambda ledger=ledger, run=run, grant=grant, agent=agent:
                reserve(ledger, run, grant, agent, "external", "q")
            for ledger, (run, grant, agent) in zip(ledgers, grants)
        ]
        results = race(jobs)
        assert sorted(status for status, _ in results) == ["admitted", "denied"]
        loser = next(i for i, (status, _) in enumerate(results) if status == "denied")
        assert results[loser][1] == "private_run"
        run, grant, agent = grants[loser]
        owner.approve("w", grant, agent, run, "tool.external", BINDING, 1, 0)
        assert reserve(ledgers[loser], run, grant, agent, "external", "q")[0] == "admitted"
        used = owner.run_state("w", "root")["used"]
        assert used["private_read"] == 2 and used["external"] == 2
