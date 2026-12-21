import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.actions import ActionLedger
from backend.gateway import create_app
from backend.ledger import Denied
from experiments.general_tools import AGENT, ISSUER, OPERATOR, settings, auth, grant, call
from experiments.action_recovery import LostResponse
from experiments.run_stop import exercise


def test_shared_stop_survives_restart():
    assert exercise() == {"stop": 200, "new_grant": 403, "approval": 403, "after_stop": 0, "control": 1}


def test_stop_before_first_grant_and_reconcile_after_stop(tmp_path):
    handler = LostResponse()
    with TestClient(create_app(settings(tmp_path), transport=httpx.MockTransport(handler))) as c:
        path = "/v1/action-runs/future"
        for token in (ISSUER, AGENT):
            assert c.delete(path, headers=auth(token)).status_code == 401
        result = c.delete(path, headers=auth(OPERATOR)).raise_for_status().json()
        assert result == c.delete(path, headers=auth(OPERATOR)).json()
        g = grant("tickets.update", "g")
        assert c.post("/v1/action-grants", headers=auth(ISSUER), json=g | {"run_id": "future"}).status_code == 403
        c.post("/v1/action-grants", headers=auth(ISSUER), json=g).raise_for_status()
        op = c.post("/v1/actions", headers=auth(AGENT), json=call(g, "r")).json()["operation_id"]
        c.delete("/v1/action-runs/run1", headers=auth(OPERATOR)).raise_for_status()
        path = f"/v1/action-operations/{op}/reconcile"
        body = {"tool": g["tool"], "arguments": g["arguments"]}
        assert c.post(path, headers=auth(OPERATOR), json=body).json()["status"] == "completed"
        assert len(handler.calls) == len(handler.lookups) == 1
        overview = c.get("/v1/overview", headers=auth(OPERATOR)).json()["actions"]
        assert overview["grants"][0]["stopped_at"] and not overview["unresolved"]
        assert sorted(e["run_id"] for e in overview["events"] if e["event"] == "run_stopped") == ["future", "run1"]


def test_stop_linearizes_with_reservations(tmp_path):
    ledger = ActionLedger(tmp_path / "race.db")
    for workspace in ("one", "two"):
        ledger.issue(workspace, "g", "a", "run", "read", "a"*64, int(time.time())+300, 100)

    def invoke(workspace, i):
        return ledger.reserve(workspace, "a", "run", "g", str(i), "read", "a"*64, effect="read")

    pending = invoke("one", 0)
    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(invoke, "one", i) for i in range(1, 10)]
        stop = pool.submit(ledger.stop, "one", "run")
        futures.extend(pool.submit(invoke, "one", i) for i in range(10, 25))
        stop.result()
        for f in futures:
            try:
                f.result()
            except Denied as exc:
                assert exc.reason == "run_stopped"
    with pytest.raises(Denied, match="run_stopped"):
        invoke("one", 26)
    assert invoke("two", 26)["fresh"]
    assert ledger.finish("one", pending["operation_id"], "completed")["status"] == "completed"
    events = ledger.overview("one")["events"]
    marker = next(e["seq"] for e in events if e["event"] == "run_stopped")
    assert all(e["seq"] < marker for e in events if e["event"] == "reserved")
