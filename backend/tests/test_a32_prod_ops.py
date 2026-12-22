"""A32 production observability & exhaustive multi-tenant workspace isolation tests."""
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.actions import ActionLedger
from backend.gateway import create_app
from backend.ledger import Denied
from experiments.general_tools import AGENT, ISSUER, OPERATOR, auth, settings

BINDING = "b" * 64
CAPS = {"read": 10, "private_read": 10, "write": 10, "external": 10}


def test_healthz_readyz_and_metrics(tmp_path):
    def handler(request):
        return httpx.Response(200, json={"operation_id": "op", "result": {"ok": True}})

    with TestClient(create_app(settings(tmp_path), transport=httpx.MockTransport(handler))) as c:
        assert c.get("/healthz").json() == {"status": "ok"}
        assert c.get("/readyz").json() == {"status": "ready"}
        assert c.get("/metrics").status_code == 401
        assert c.get("/metrics", headers=auth(AGENT)).status_code == 401
        res = c.get("/metrics", headers=auth(OPERATOR))
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("text/plain")
        text = res.text
        assert "firebreak_reservations_total" in text
        assert "firebreak_policy_epoch" in text


def test_multi_tenant_workspace_isolation(tmp_path):
    ledger = ActionLedger(tmp_path / "tenant.db", require_budget=True)
    now = int(time.time())
    try:
        for ws in ("ws_a", "ws_b"):
            ledger.create_run(ws, "shared_run", CAPS)
            ledger.create_policy_rule(
                ws, "shared_rule", "inc1", "doc://1", "alice", "s1", {"allow": True},
            )
            ledger.issue(
                ws, "shared_grant", "worker", "shared_run", "tool.write", BINDING,
                now + 300, 1, 1, intent_id="shared_intent", effect="write", rule_ids=["shared_rule"],
            )

        # Workspace A actions must never affect workspace B even with identical IDs.
        ledger.bump_policy_epoch("ws_a")
        ledger.quarantine_policy_rule("ws_a", "shared_rule")
        ledger.stop("ws_a", "shared_run")
        ledger.set_fatigue("ws_a", "shared_run", fatigue=0.9)

        # Workspace A is stopped/quarantined/stale.
        with pytest.raises(Denied):
            ledger.reserve("ws_a", "worker", "shared_run", "shared_grant", "req1", "tool.write", BINDING, effect="write")

        # Workspace B remains completely unaffected.
        rs_b = ledger.get_risk_state("ws_b", "shared_run")
        assert rs_b["fatigue"] == 0.0
        rec_b = ledger.reserve("ws_b", "worker", "shared_run", "shared_grant", "req1", "tool.write", BINDING, effect="write")
        assert rec_b["fresh"] is True
        ledger.finish("ws_b", rec_b["operation_id"], "completed")

        # Separate audit chains and exports.
        va = ledger.verify_audit_chain("ws_a")
        vb = ledger.verify_audit_chain("ws_b")
        assert va["ok"] is True and vb["ok"] is True
        assert va["head_hash"] != vb["head_hash"]
        exp_a = ledger.export_audit("ws_a")
        exp_b = ledger.export_audit("ws_b")
        assert all(e["workspace"] == "ws_a" for e in exp_a["events"])
        assert all(e["workspace"] == "ws_b" for e in exp_b["events"])
    finally:
        ledger.close()
