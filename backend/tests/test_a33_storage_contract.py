"""Tests for the A33 pluggable LedgerBackend contract and PostgreSQL HA DDL."""

from backend.actions import ActionLedger, Denied
from backend.storage import (
    POSTGRES_SCHEMA_SQL,
    LedgerBackend,
    assert_storage_conformance,
    workspace_advisory_lock_id,
)


def test_sqlite_ledger_conforms_to_backend_protocol(tmp_path):
    ledger = ActionLedger(tmp_path / "conf.db", require_budget=True)
    try:
        assert isinstance(ledger, LedgerBackend)
        result = assert_storage_conformance(ledger, denied_exc=Denied)
        assert result["conformance"] == "pass"
        assert result["entries_a"] >= 4
    finally:
        ledger.close()


def test_advisory_lock_id_is_deterministic_signed_int64():
    a1 = workspace_advisory_lock_id("ws_alpha")
    a2 = workspace_advisory_lock_id("ws_alpha")
    b1 = workspace_advisory_lock_id("ws_beta")
    assert a1 == a2
    assert a1 != b1
    assert -(2**63) <= a1 < 2**63


def test_postgres_ddl_contains_required_invariants():
    for token in (
        "one_intent_per_action",
        "one_successor_per_rule",
        "JSONB",
        "action_budgets",
        "action_risk_state",
        "action_audit_checkpoints",
        "a30_fence",
    ):
        assert token in POSTGRES_SCHEMA_SQL
