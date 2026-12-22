import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.actions import ActionLedger
from backend.gateway import create_app
from backend.ledger import Denied
from experiments.general_tools import AGENT, ISSUER, OPERATOR, Handlers, auth, call, grant, settings
from experiments.run_budget import LIMITS


def test_issuer_operator_strict_modes_and_replay(tmp_path):
    cfg = settings(tmp_path)
    h = Handlers()
    old = grant("records.read", "pre", "legacy", max_calls=3)
    with TestClient(create_app(cfg, transport=httpx.MockTransport(h))) as c:
        c.post("/v1/action-grants", headers=auth(ISSUER), json=old).raise_for_status()
        done = c.post("/v1/actions", headers=auth(AGENT), json=call(old, "first")).raise_for_status().json()
        retro = c.post("/v1/action-runs", headers=auth(ISSUER), json={"run_id": "legacy", "limits": LIMITS})
        assert retro.status_code == 403 and retro.json()["detail"] == "run_already_started"
    with pytest.raises(RuntimeError):
        create_app(cfg | {"FB_REQUIRE_RUN_BUDGET": "true"})
    cfg["FB_REQUIRE_RUN_BUDGET"] = "yes"
    with TestClient(create_app(cfg, transport=httpx.MockTransport(h))) as c:
        assert c.post("/v1/actions", headers=auth(AGENT), json=call(old, "first")).json()["operation_id"] == done["operation_id"]
        assert c.post("/v1/actions", headers=auth(AGENT), json=call(old, "next")).json()["detail"] == "budget_required"
        g = grant("tickets.update", "new")
        assert c.post("/v1/action-grants", headers=auth(ISSUER), json=g).status_code == 403
        path = "/v1/action-runs"
        data = {"run_id": "run1", "limits": LIMITS | {"write": 0}}
        for token in (AGENT, OPERATOR):
            assert c.post(path, headers=auth(token), json=data).status_code == 401
        for token in (AGENT, ISSUER):
            assert c.get(path+"/run1", headers=auth(token)).status_code == 401
        for bad in [True, -1, "0", 1000001, 1.5]:
            assert c.post(path, headers=auth(ISSUER), json=data | {"limits": LIMITS | {"write": bad}}).status_code == 422
        assert c.post(path, headers=auth(ISSUER), json=data).raise_for_status().json() == data
        c.post("/v1/action-grants", headers=auth(ISSUER), json=g).raise_for_status()
        assert c.post(path, headers=auth(ISSUER), json=data).json() == data
        assert c.post(path, headers=auth(ISSUER), json=data | {"limits": LIMITS}).status_code == 409
        assert c.post("/v1/actions", headers=auth(AGENT), json=call(g, "zero")).json()["detail"] == "run_limit"
        assert len(h.calls) == 1
        c.delete(path+"/run1", headers=auth(OPERATOR)).raise_for_status()
        state = c.get(path+"/run1", headers=auth(OPERATOR)).raise_for_status().json()
        assert state["limits"] == data["limits"] and not any(state["used"].values()) and state["stopped_at"]
        assert c.post(path, headers=auth(ISSUER), json=data).status_code == 403


def test_concurrent_grants_share_capacity_after_restart(tmp_path):
    path = tmp_path / "budget.db"
    ledger = ActionLedger(path, require_budget=True)
    for ws in ("ws", "control"):
        ledger.create_run(ws, "run", LIMITS)
        for i in range(24):
            ledger.issue(ws, str(i), str(i % 2), "run", "edit", "b"*64, int(time.time())+600, 2)

    def reserve(i, ws="ws"):
        try:
            return ledger.reserve(ws, str(i % 2), "run", str(i), str(i), "edit", "b"*64, effect="write")
        except Denied as exc:
            assert exc.reason == "run_limit"
            return None

    with ThreadPoolExecutor(max_workers=12) as pool:
        admitted = list(filter(None, pool.map(reserve, range(24))))
    assert len(admitted) == 2
    ledger.finish("ws", admitted[0]["operation_id"], "unknown")
    ledger = ActionLedger(path, require_budget=True)
    assert ledger.run_state("ws", "run")["used"]["write"] == 2
    for op in admitted:
        ledger.finish("ws", op["operation_id"], "completed")
    assert ledger.run_state("ws", "run")["used"]["write"] == 2
    assert reserve(0, "control")["fresh"]
    with sqlite3.connect(path) as db:
        db.execute("UPDATE action_budgets SET write=1 WHERE workspace='ws'")
    with pytest.raises(sqlite3.DatabaseError):
        ActionLedger(path)
