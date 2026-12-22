"""A36 live Merkle root & O(log N) inclusion proof API tests."""
import httpx
import pytest
from fastapi.testclient import TestClient

from backend.actions import ActionLedger
from backend.gateway import create_app
from backend.ledger import Denied
from backend.merkle import verify_inclusion_proof
from experiments.general_tools import AGENT, ISSUER, OPERATOR, auth, settings

CAPS = {"read": 10, "private_read": 10, "write": 10, "external": 10}


def test_merkle_api_auth_and_offline_verification(tmp_path):
    def handler(request):
        return httpx.Response(200, json={"operation_id": "op", "result": {"ok": True}})

    with TestClient(create_app(settings(tmp_path), transport=httpx.MockTransport(handler))) as c:
        # Unauthenticated / agent / issuer rejected
        assert c.get("/v1/audit/merkle-root").status_code == 401
        assert c.get("/v1/audit/merkle-root", headers=auth(AGENT)).status_code == 401
        assert c.get("/v1/audit/merkle-root", headers=auth(ISSUER)).status_code == 401
        assert c.get("/v1/audit/proof/1", headers=auth(AGENT)).status_code == 401

        # Create a few audit events
        assert c.post("/v1/action-runs", headers=auth(ISSUER), json={"run_id": "r1", "limits": CAPS}).status_code == 200
        assert c.post("/v1/policy/epoch/bump", headers=auth(OPERATOR), json={}).status_code == 200

        root_res = c.get("/v1/audit/merkle-root", headers=auth(OPERATOR))
        assert root_res.status_code == 200
        root_data = root_res.json()
        assert root_data["count"] >= 2

        proof_res = c.get("/v1/audit/proof/1", headers=auth(OPERATOR))
        assert proof_res.status_code == 200
        proof = proof_res.json()
        assert proof["seq"] == 1
        assert proof["root"] == root_data["root"]
        assert verify_inclusion_proof(proof["entry_hash"], proof["root"], proof["steps"]) is True

        # Tampered entry_hash fails offline verification
        assert verify_inclusion_proof("0" * 64, proof["root"], proof["steps"]) is False

        # Missing seq returns 404
        assert c.get("/v1/audit/proof/999999", headers=auth(OPERATOR)).status_code == 404


def test_merkle_proof_cross_workspace_isolation(tmp_path):
    ledger = ActionLedger(tmp_path / "merkle_ws.db", require_budget=True)
    try:
        ledger.create_run("ws_a", "r1", CAPS)
        ledger.create_run("ws_b", "r1", CAPS)
        exported_a = ledger.export_audit("ws_a")
        seq_a = exported_a["events"][0]["seq"]
        proof_a = ledger.audit_inclusion_proof("ws_a", seq_a)
        assert proof_a["workspace"] == "ws_a"
        with pytest.raises(Denied, match="audit_entry_not_found"):
            ledger.audit_inclusion_proof("ws_b", seq_a)
    finally:
        ledger.close()
