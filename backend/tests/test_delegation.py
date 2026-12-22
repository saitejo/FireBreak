import sqlite3
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.actions import ActionLedger
from backend.gateway import create_app
from backend.ledger import Denied
from experiments.delegation import exercise
from experiments.general_tools import AGENT, ISSUER, OPERATOR, Handlers, settings, auth, call, grant
from experiments.run_budget import LIMITS


def test_paired_family():
    assert exercise() == {
        "after_root_stop": 0, "child_stopped": 0, "cross_grant": 0, "independent": 1,
        "independent_after_stop": 1, "prior_receipt": 0, "replay": 0, "reviewed": 1,
        "sibling_available": 1, "stale": 0, "unreviewed_same_run": 0, "unreviewed_sibling": 0,
        "write_units": 5,
    }


def test_parent_scope_is_immutable_and_stop_visible(tmp_path):
    h = Handlers()
    with TestClient(create_app(settings(tmp_path), transport=httpx.MockTransport(h))) as c:
        path = "/v1/action-runs"

        def create(run, token=ISSUER, **kwargs):
            return c.post(path, headers=auth(token), json={"run_id": run, "limits": LIMITS, **kwargs})

        assert create("root", parent_run_id=None).status_code == 422
        assert create("child", parent_run_id="root").status_code == 403
        assert create("root").raise_for_status().json() == {"run_id": "root", "limits": LIMITS}
        assert create("root", parent_run_id="root").status_code == 403
        assert create("other").is_success
        for token in (AGENT, OPERATOR):
            assert create("child", token, parent_run_id="root").status_code == 401
        # A child created after a private read still inherits all prior history.
        r = grant("records.read", "r", "root")
        c.post("/v1/action-grants", headers=auth(ISSUER), json=r).raise_for_status()
        c.post("/v1/actions", headers=auth(AGENT), json=call(r, "first")).raise_for_status()
        for _ in range(2):
            assert create("child", parent_run_id="root").json()["parent_run_id"] == "root"
        assert create("child").status_code == 409
        assert create("child", parent_run_id="other").status_code == 409
        assert create("other", parent_run_id="root").status_code == 409
        s = grant("email.send", "s", "child")
        c.post("/v1/action-grants", headers=auth(ISSUER), json=s).raise_for_status()
        assert c.post("/v1/actions", headers=auth(AGENT), json=call(s, "s1")).json()["detail"] == "private_run"
        approve = {k: s[k] for k in ("agent", "tool", "arguments", "run_id")} | {"generation": 1, "used_calls": 0}
        c.post("/v1/action-grants/s/approve", headers=auth(OPERATOR), json=approve).raise_for_status()
        stopped = c.delete(path + "/root", headers=auth(OPERATOR)).raise_for_status().json()
        assert create("later", parent_run_id="root").status_code == 403
        assert c.post("/v1/action-grants/s/approve", headers=auth(OPERATOR), json=approve).status_code == 403
        assert c.post("/v1/actions", headers=auth(AGENT), json=call(s, "s2")).json()["detail"] == "run_stopped"
        assert c.post("/v1/action-grants", headers=auth(ISSUER), json=s | {"grant_id": "t"}).status_code == 403
        child = c.get(path + "/child", headers=auth(OPERATOR)).json()
        overview = c.get("/v1/overview", headers=auth(OPERATOR)).json()["actions"]
        view = next(g for g in overview["grants"] if g["grant_id"] == "s")
        assert view["generation"] == 1 and view["approved_until"] is None
        assert view["parent_run_id"] == child["parent_run_id"] == "root"
        assert view["stopped_at"] == child["stopped_at"] == stopped["stopped_at"]
        assert len(h.calls) == 1


def test_no_late_links_cross_workspace_or_excess_children(tmp_path):
    ledger = ActionLedger(tmp_path / "bounds.db")
    ledger.create_run("ws", "root", LIMITS)
    with pytest.raises(Denied, match="invalid_parent"):
        ledger.create_run("other", "child", LIMITS, parent_run_id="root")
    ledger.issue("ws", "g", "a", "prior", "view", "a"*64, int(time.time())+600, 1)
    with pytest.raises(Denied, match="run_already_started"):
        ledger.create_run("ws", "prior", LIMITS, parent_run_id="root")
    for i in range(128):
        ledger.create_run("ws", f"c{i}", LIMITS, parent_run_id="root")
    ledger.create_run("ws", "c0", LIMITS, parent_run_id="root")
    with pytest.raises(Denied, match="child_limit"):
        ledger.create_run("ws", "overflow", LIMITS, parent_run_id="root")


@pytest.mark.parametrize("mutation", [
    "UPDATE action_budgets SET parent_run_id=NULL WHERE run_id='left'",
    "DELETE FROM action_budgets WHERE run_id='root'",
    "DELETE FROM action_events WHERE event='run_created' AND run_id='left'",
    "UPDATE action_budgets SET write=1 WHERE run_id='root'",
])
def test_reopen_refuses_inconsistent_family(tmp_path, mutation):
    path = tmp_path / "restart.db"
    ledger = ActionLedger(path)
    ledger.create_run("ws", "root", LIMITS)
    for name in ("left", "right"):
        ledger.create_run("ws", name, LIMITS | {"write": 1}, parent_run_id="root")
        ledger.issue("ws", name, "a", name, "edit", "b"*64, int(time.time())+300, 2)
        ledger.reserve("ws", "a", name, name, name, "edit", "b"*64, effect="write")
    with sqlite3.connect(path) as db:
        db.execute(mutation)
    with pytest.raises(sqlite3.DatabaseError, match="inconsistent delegated budget"):
        ActionLedger(path)
