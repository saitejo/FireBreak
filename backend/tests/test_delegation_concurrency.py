"""A18 delegated budgets: SQLite serialization, shared privacy and stop fences."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import time

import pytest

from backend.actions import ActionLedger
from backend.ledger import Denied


BINDING = "a" * 64
LIMITS = {"read": 20, "private_read": 10, "write": 24, "external": 10}


@pytest.fixture
def ledger_path(tmp_path):
    return str(tmp_path / "delegation.db")


def issue(ledger, workspace, run, grant, *, units=1, agent="worker", tool="tickets.update"):
    ledger.issue(workspace, grant, agent, run, tool, BINDING, int(time.time()) + 3600, 10, units)


def reserve(ledger, workspace, run, grant, request, *, agent="worker", tool="tickets.update", effect="write"):
    return ledger.reserve(workspace, agent, run, grant, request, tool, BINDING, effect=effect)


def test_weighted_sibling_and_root_race_survives_restart(ledger_path):
    ledger = ActionLedger(ledger_path)
    ledger.create_run("alpha", "root", LIMITS)
    children = ["child_a", "child_b", "child_c"]
    for child in children:
        ledger.create_run("alpha", child, LIMITS | {"write": 18}, parent_run_id="root")
    # Distinct grants avoid the unresolved-action fence on any single grant.
    jobs = []
    for i in range(18):
        run = (["root"] + children)[i % 4]
        units = 2 if i % 2 == 0 else 3
        agent = "worker" if i % 3 else "other"
        grant = f"g{i}"
        issue(ledger, "alpha", run, grant, units=units, agent=agent)
        jobs.append((run, grant, units, agent))
    # A second workspace can reuse the same IDs and has its own budget.
    ledger.create_run("beta", "root", LIMITS)
    issue(ledger, "beta", "root", "g0", units=3)
    barrier = Barrier(len(jobs))

    def attempt(job):
        i, (run, grant, units, agent) = job
        barrier.wait(timeout=15)
        try:
            receipt = reserve(ledger, "alpha", run, grant, f"req{i}", agent=agent)
        except Denied as exc:
            assert exc.reason == "run_limit"
            return None
        # Pending and unknown operations both consume their full weighted cost.
        if i % 2:
            ledger.finish("alpha", receipt["operation_id"], "unknown")
        replay = reserve(ledger, "alpha", run, grant, f"req{i}", agent=agent)
        assert replay["operation_id"] == receipt["operation_id"]
        assert not replay["fresh"]
        return (run, units, receipt["operation_id"])

    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        admitted = [r for r in pool.map(attempt, enumerate(jobs)) if r is not None]
    assert 8 <= len(admitted) <= 12
    total = sum(units for _, units, _ in admitted)
    assert total <= LIMITS["write"]
    # Reopening verifies persisted aggregates independently of in-memory state.
    reopened = ActionLedger(ledger_path)
    assert reopened.run_state("alpha", "root")["used"]["write"] == total
    for child in children:
        used = sum(units for run, units, _ in admitted if run == child)
        assert reopened.run_state("alpha", child)["used"]["write"] == used
        assert used <= 18
    assert reopened.run_state("beta", "root")["used"]["write"] == 0
    assert reserve(reopened, "beta", "root", "g0", "req0")["fresh"]
    assert reopened.run_state("beta", "root")["used"]["write"] == 3
    assert reopened.run_state("alpha", "root")["used"]["write"] == total


def test_root_stop_races_child_reservations_and_workspace_isolation(ledger_path):
    ledger = ActionLedger(ledger_path)
    wide = {effect: 100 for effect in LIMITS}
    ledger.create_run("alpha", "root", wide)
    ledger.create_run("alpha", "child", wide, parent_run_id="root")
    ledger.create_run("beta", "root", wide)
    issue(ledger, "beta", "root", "control")
    for i in range(16):
        issue(ledger, "alpha", "root" if i % 2 else "child", f"g{i}")
    barrier = Barrier(17)

    def attempt(i):
        barrier.wait(timeout=15)
        if i == 16:
            return ledger.stop("alpha", "root")
        try:
            return reserve(ledger, "alpha", "root" if i % 2 else "child", f"g{i}", f"r{i}")
        except Denied as exc:
            assert exc.reason == "run_stopped"
            return None

    with ThreadPoolExecutor(max_workers=17) as pool:
        results = list(pool.map(attempt, range(17)))
    assert results[-1]["stopped_at"]
    reopened = ActionLedger(ledger_path)
    for run, grant in [("root", "g1"), ("child", "g0")]:
        with pytest.raises(Denied, match="run_stopped"):
            reserve(reopened, "alpha", run, grant, "after_" + run)
    # Transactions serialize the stop and every reservation. No reservation event follows it.
    with reopened._connection() as db:
        stop_seq = db.execute("SELECT seq FROM action_events WHERE workspace='alpha' AND event='run_stopped'").fetchone()[0]
        assert not db.execute(
            "SELECT 1 FROM action_events WHERE workspace='alpha' AND event='reserved' AND seq>?", (stop_seq,)
        ).fetchone()
    assert reserve(reopened, "beta", "root", "control", "control_req")["fresh"]


def test_child_stop_and_private_generation_are_shared_correctly(ledger_path):
    ledger = ActionLedger(ledger_path)
    ledger.create_run("alpha", "root", LIMITS)
    for child in ("a", "b"):
        ledger.create_run("alpha", child, LIMITS, parent_run_id="root")
    issue(ledger, "alpha", "a", "private_a", tool="records.read")
    issue(ledger, "alpha", "b", "private_b", tool="records.read")
    issue(ledger, "alpha", "root", "external", tool="email.send")
    reserve(ledger, "alpha", "a", "private_a", "pa", tool="records.read", effect="private_read")
    with pytest.raises(Denied, match="private_run"):
        reserve(ledger, "alpha", "root", "external", "send", tool="email.send", effect="external")
    ledger.approve("alpha", "external", "worker", "root", "email.send", BINDING, 1, 0)
    reserve(ledger, "alpha", "b", "private_b", "pb", tool="records.read", effect="private_read")
    with pytest.raises(Denied, match="private_run"):
        reserve(ledger, "alpha", "root", "external", "send", tool="email.send", effect="external")
    ledger.stop("alpha", "a")
    with pytest.raises(Denied, match="run_stopped"):
        reserve(ledger, "alpha", "a", "private_a", "after_stop", tool="records.read", effect="private_read")
    # A child stop does not stop its sibling or parent.
    ledger.approve("alpha", "external", "worker", "root", "email.send", BINDING, 2, 0)
    assert reserve(ledger, "alpha", "root", "external", "send", tool="email.send", effect="external")["fresh"]
    assert ledger.run_state("alpha", "root")["used"]["private_read"] == 2


def test_delegation_is_one_level_and_cannot_exceed_parent(ledger_path):
    ledger = ActionLedger(ledger_path)
    ledger.create_run("alpha", "root", LIMITS)
    with pytest.raises(Denied):
        ledger.create_run("alpha", "too_big", LIMITS | {"write": 25}, parent_run_id="root")
    ledger.create_run("alpha", "child", LIMITS, parent_run_id="root")
    with pytest.raises(Denied):
        ledger.create_run("alpha", "grandchild", LIMITS, parent_run_id="child")
