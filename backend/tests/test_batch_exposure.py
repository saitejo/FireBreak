import sqlite3
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.actions import ActionLedger
from backend.gateway import create_app
from experiments.batch_exposure import exercise
from experiments.general_tools import AGENT, ISSUER, OPERATOR, settings, auth, call, grant, Handlers
from experiments.run_budget import LIMITS


def test_weighted_recipient_trace():
    assert exercise() == {"batches": [3, 1, 1], "recipients": 5, "ledger_units": 5}


def test_immutable_charge_and_private_generation(tmp_path):
    handlers = Handlers()
    with TestClient(create_app(settings(tmp_path), transport=httpx.MockTransport(handlers))) as c:
        g = grant("records.read", "records", max_calls=3) | {"units_per_call": 3}
        path = "/v1/action-grants"
        assert c.post(path, headers=auth(ISSUER), json=g).json()["detail"] == "budget_required"
        limits = LIMITS | {"private_read": 5}
        c.post("/v1/action-runs", headers=auth(ISSUER), json={"run_id": "run1", "limits": limits}).raise_for_status()
        for cost in [0, True, 1000001, "1", 1.1]:
            assert c.post(path, headers=auth(ISSUER), json=g | {"units_per_call": cost}).status_code == 422
        assert c.post(path, headers=auth(ISSUER), json=g).json()["units_per_call"] == 3
        assert c.post(path, headers=auth(ISSUER), json=g | {"units_per_call": 1}).status_code == 409
        request = call(g, "r")
        assert c.post("/v1/actions", headers=auth(AGENT), json=request | {"units_per_call": 1}).status_code == 422
        c.post("/v1/actions", headers=auth(AGENT), json=request).raise_for_status()
        assert c.post("/v1/actions", headers=auth(AGENT), json=call(g, "r2")).json()["detail"] == "run_limit"
        assert len(handlers.calls) == 1
        info = c.get("/v1/overview", headers=auth(OPERATOR)).json()["actions"]["grants"][0]
        assert info["generation"] == info["used_calls"] == 1
        assert c.get("/v1/action-runs/run1", headers=auth(OPERATOR)).json()["used"]["private_read"] == 3


def test_unit_migration_and_mismatch(tmp_path):
    path = tmp_path / "migrate.db"
    ledger = ActionLedger(path)
    ledger.create_run("ws", "run", LIMITS)
    ledger.issue("ws", "g", "a", "run", "edit", "a"*64, int(time.time())+300, 2)
    ledger.reserve("ws", "a", "run", "g", "r", "edit", "a"*64, effect="write")
    with sqlite3.connect(path) as db:
        db.execute("DROP TRIGGER count_action_reservation")
        db.execute("DROP TRIGGER IF EXISTS count_secondary_effects")
        db.execute("DROP TABLE action_totals")
        db.execute("ALTER TABLE action_operations DROP COLUMN units")
        db.execute("ALTER TABLE action_grants DROP COLUMN units_per_call")
    ledger = ActionLedger(path)
    assert ledger.run_state("ws", "run")["used"]["write"] == 1
    with sqlite3.connect(path) as db:
        db.execute("UPDATE action_operations SET units=2")
    with pytest.raises(sqlite3.DatabaseError):
        ActionLedger(path)
