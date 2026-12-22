"""Independent adversarial security tests for A30 (Key Rotation, SOC2 Export, Checkpoints)."""
import json
import sqlite3

from fastapi.testclient import TestClient
import pytest

from backend.actions import ActionLedger
from backend.gateway import create_app

CAPS = dict(read=20, private_read=20, write=20, external=20)
ISSUER_TOK = "i" * 32
AGENT_TOK = "a" * 32
OP_TOK = "o" * 32


def test_key_rotation_verifies_old_and_fails_on_missing_key(tmp_path, monkeypatch):
    path = tmp_path / "rot.db"
    monkeypatch.setenv("FB_POLICY_SIGNING_KEYS", json.dumps({"active": "k1", "keys": {"k1": "secret-one-123456"}}))
    ledger = ActionLedger(path, require_budget=True)
    r1 = ledger.create_policy_rule(
        "w1", "rule_1", incident_id="inc1", source_doc="doc1",
        approver="op1", session_id="s1", payload={"v": 1},
    )
    assert r1["key_id"] == "k1"
    ledger.close()

    # Rotate active key to k2 while keeping k1 in key ring.
    monkeypatch.setenv(
        "FB_POLICY_SIGNING_KEYS",
        json.dumps({"active": "k2", "keys": {"k1": "secret-one-123456", "k2": "secret-two-654321"}}),
    )
    ledger2 = ActionLedger(path, require_budget=True)
    r2 = ledger2.create_policy_rule(
        "w1", "rule_2", incident_id="inc2", source_doc="doc2",
        approver="op1", session_id="s2", payload={"v": 2},
    )
    assert r2["key_id"] == "k2"
    listed = ledger2.list_policy_rules("w1")
    assert {r["rule_id"]: r["key_id"] for r in listed["rules"]} == {"rule_1": "k1", "rule_2": "k2"}
    ledger2.close()

    # Removing k1 from the key ring must fail closed on startup.
    monkeypatch.setenv("FB_POLICY_SIGNING_KEYS", json.dumps({"active": "k2", "keys": {"k2": "secret-two-654321"}}))
    with pytest.raises(sqlite3.DatabaseError):
        ActionLedger(path, require_budget=True)


def test_tampered_audit_checkpoint_fails_closed_on_reopen(tmp_path):
    path = tmp_path / "ckpt.db"
    ledger = ActionLedger(path, require_budget=True)
    ledger.create_run("w1", "r1", CAPS)
    ledger.close()

    # Reopen once so checkpoint row is guaranteed to exist.
    ledger2 = ActionLedger(path, require_budget=True)
    ledger2.close()

    with sqlite3.connect(path) as db:
        row = db.execute("SELECT workspace FROM action_audit_checkpoints LIMIT 1").fetchone()
        assert row is not None
        db.execute("UPDATE action_audit_checkpoints SET entry_hash='deadbeef' WHERE workspace=?", (row[0],))
        db.commit()

    with pytest.raises(sqlite3.DatabaseError, match="audit_chain_tampered"):
        ActionLedger(path, require_budget=True)


def test_audit_export_auth_and_chain(tmp_path):
    env = {
        "FB_MODE": "gateway",
        "FB_DATA_DIR": str(tmp_path),
        "FB_WORKSPACE": "w1",
        "FB_REQUIRE_RUN_BUDGET": "yes",
        "FB_ISSUER_TOKEN": ISSUER_TOK,
        "FB_OPERATOR_TOKEN": OP_TOK,
        "FB_AGENTS": json.dumps({"bot": AGENT_TOK}),
        "FB_TOOLS": json.dumps({
            "tickets.update": {
                "url": "https://tools.example.invalid/tickets",
                "token": "t" * 32,
                "effect": "write",
                "version": "v1",
            }
        }),
    }
    app = create_app(env)
    with TestClient(app) as client:
        assert client.get("/v1/audit/export").status_code == 401
        assert client.get("/v1/audit/export", headers={"Authorization": f"Bearer {AGENT_TOK}"}).status_code in (401, 403)
        assert client.get("/v1/audit/export", headers={"Authorization": f"Bearer {ISSUER_TOK}"}).status_code in (401, 403)

        r = client.get("/v1/audit/export", headers={"Authorization": f"Bearer {OP_TOK}"})
        assert r.status_code == 200
        body = r.json()
        assert body["workspace"] == "w1"
        assert body["audit_verify"]["ok"] is True
        assert isinstance(body["events"], list)
        assert "rules_count" in body and "claims_count" in body


def test_a30_fence_blocks_a29_insert_without_a30_fence(tmp_path):
    path = tmp_path / "fence30.db"
    ledger = ActionLedger(path, require_budget=True)
    ledger.create_run("w1", "r1", CAPS)
    ledger.close()

    with sqlite3.connect(path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="obsolete_writer"):
            db.execute(
                """INSERT INTO action_operations(
                       operation_id,workspace,agent,run_id,grant_id,request_id,
                       status,created_at,effect,units,writer_epoch,intent_id,
                       effect_units,effect_epoch,policy_fence,seal_fence,carl_fence,
                       a28_fence,a29_fence
                   ) VALUES('op1','w1','a1','r1','g1','q1','pending',1,'write',1,2,'i1',NULL,1,1,1,1,1,1)"""
            )
