"""Pluggable storage-backend protocol and HA PostgreSQL DDL contract (A33).

Matches the exact public surface of ``backend.actions.ActionLedger`` and the
multi-host architecture specified in ``docs/HA_POSTGRES_RFC.md``.
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class LedgerBackend(Protocol):
    """Runtime-checkable contract required of any Firebreak ACID ledger backend."""

    def close(self) -> None: ...

    # Runs, budgets, delegation, stops
    def create_run(self, workspace: str, run_id: str, limits: dict[str, int], *, parent_run_id: str | None = None) -> dict[str, Any]: ...
    def run_state(self, workspace: str, run_id: str) -> dict[str, Any]: ...
    def stop(self, workspace: str, run_id: str) -> dict[str, Any]: ...

    # Grants, approvals, reservations, reconciliation
    def issue(self, workspace: str, grant_id: str, agent: str, run_id: str, tool: str, binding: str, expires_at: int, max_calls: int, units_per_call: int = 1, **kwargs: Any) -> dict[str, Any]: ...
    def approve(self, workspace: str, grant_id: str, agent: str, run_id: str, tool: str, binding: str, generation: int, used_calls: int) -> dict[str, Any]: ...
    def reserve(self, workspace: str, agent: str, run_id: str, grant_id: str, request_id: str, tool: str, binding: str, **kwargs: Any) -> dict[str, Any]: ...
    def check_receipt_scope(self, workspace: str, operation_id: str, tool: str, binding: str) -> dict[str, Any]: ...
    def finish(self, workspace: str, operation_id: str, status: str) -> dict[str, Any]: ...
    def revoke(self, workspace: str, grant_id: str) -> dict[str, Any]: ...
    def overview(self, workspace: str) -> dict[str, Any]: ...

    # Policy epochs & signed provenance (A25 / A30)
    def create_policy_rule(self, workspace: str, rule_id: str, incident_id: str, source_doc: str, approver: str, session_id: str, payload: dict[str, Any], *, supersedes_rule_id: str | None = None, derived_from_rule_id: str | None = None) -> dict[str, Any]: ...
    def list_policy_rules(self, workspace: str) -> dict[str, Any]: ...
    def quarantine_policy_rule(self, workspace: str, rule_id: str) -> dict[str, Any]: ...
    def revoke_policy_rule(self, workspace: str, rule_id: str) -> dict[str, Any]: ...
    def bump_policy_epoch(self, workspace: str) -> dict[str, Any]: ...

    # CARL, BL-CBF, Shannon bit-budget, spectral R0, kinetic proofreading (A27-A29)
    def set_risk_policy(self, workspace: str, run_id: str, *, tau0: float, gamma: float, mode: str = "power_law", re_low: float = 4.0, re_high: float = 12.0) -> dict[str, Any]: ...
    def record_risk_signal(self, workspace: str, run_id: str, *, score: float, mu0: float, bet: float = 0.0, auto_bet: bool = False) -> dict[str, Any]: ...
    def set_bit_budget(self, workspace: str, run_id: str, *, max_bits: float) -> dict[str, Any]: ...
    def set_fatigue(self, workspace: str, run_id: str, *, fatigue: float) -> dict[str, Any]: ...
    def get_risk_state(self, workspace: str, run_id: str) -> dict[str, Any]: ...
    def proofread_step(self, workspace: str, grant_id: str, *, reviewer: str) -> dict[str, Any]: ...
    def check_spectral_risk(self, workspace: str, run_id: str, *, matrix: list[list[float]]) -> dict[str, Any]: ...

    # Audit chain & observability (A29-A32)
    def verify_audit_chain(self, workspace: str) -> dict[str, Any]: ...
    def export_audit(self, workspace: str) -> dict[str, Any]: ...
    def metrics_snapshot(self, workspace: str) -> dict[str, Any]: ...


def workspace_advisory_lock_id(workspace: str) -> int:
    """Deterministic signed 64-bit integer key for PostgreSQL ``pg_advisory_xact_lock``."""
    digest = hashlib.sha256(f"firebreak:{workspace}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=True)


# Canonical PostgreSQL DDL matching docs/HA_POSTGRES_RFC.md (A33 reference schema).
POSTGRES_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS action_budgets (
  workspace TEXT NOT NULL,
  run_id TEXT NOT NULL,
  read BIGINT NOT NULL,
  private_read BIGINT NOT NULL,
  write BIGINT NOT NULL,
  external BIGINT NOT NULL,
  parent_run_id TEXT,
  PRIMARY KEY (workspace, run_id)
);

CREATE TABLE IF NOT EXISTS action_grants (
  workspace TEXT NOT NULL,
  grant_id TEXT NOT NULL,
  agent TEXT NOT NULL,
  run_id TEXT NOT NULL,
  tool TEXT NOT NULL,
  binding TEXT NOT NULL,
  expires_at BIGINT NOT NULL,
  max_calls BIGINT NOT NULL,
  used_calls BIGINT NOT NULL DEFAULT 0,
  units_per_call BIGINT NOT NULL DEFAULT 1,
  revoked INTEGER NOT NULL DEFAULT 0,
  intent_id TEXT,
  intent_effect TEXT,
  effect_units JSONB,
  compartments JSONB,
  schema_hash TEXT,
  arg_constraints JSONB,
  policy_epoch BIGINT NOT NULL DEFAULT 1,
  rule_ids JSONB,
  bits_per_call DOUBLE PRECISION,
  proofread_stages INTEGER NOT NULL DEFAULT 0,
  proofread_progress INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (workspace, grant_id)
);

CREATE TABLE IF NOT EXISTS action_operations (
  operation_id TEXT PRIMARY KEY,
  workspace TEXT NOT NULL,
  agent TEXT NOT NULL,
  run_id TEXT NOT NULL,
  grant_id TEXT NOT NULL,
  request_id TEXT NOT NULL,
  status TEXT NOT NULL,
  created_at BIGINT NOT NULL,
  effect TEXT NOT NULL,
  units BIGINT NOT NULL DEFAULT 1,
  intent_id TEXT,
  effect_units JSONB,
  writer_epoch INTEGER NOT NULL DEFAULT 1,
  effect_epoch INTEGER NOT NULL DEFAULT 1,
  policy_fence INTEGER NOT NULL DEFAULT 1,
  seal_fence INTEGER NOT NULL DEFAULT 1,
  carl_fence INTEGER NOT NULL DEFAULT 1,
  a28_fence INTEGER NOT NULL DEFAULT 1,
  a29_fence INTEGER NOT NULL DEFAULT 1,
  a30_fence INTEGER NOT NULL DEFAULT 1,
  UNIQUE (workspace, agent, request_id)
);

CREATE UNIQUE INDEX IF NOT EXISTS one_intent_per_action
  ON action_operations (workspace, intent_id)
  WHERE intent_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS policy_rules (
  workspace TEXT NOT NULL,
  rule_id TEXT NOT NULL,
  status TEXT NOT NULL,
  policy_epoch BIGINT NOT NULL,
  supersedes_rule_id TEXT,
  derived_from_rule_id TEXT,
  incident_id TEXT NOT NULL,
  source_doc TEXT NOT NULL,
  approver TEXT NOT NULL,
  session_id TEXT NOT NULL,
  payload_json JSONB NOT NULL,
  signature TEXT NOT NULL,
  key_id TEXT,
  created_at BIGINT NOT NULL,
  PRIMARY KEY (workspace, rule_id)
);

CREATE UNIQUE INDEX IF NOT EXISTS one_successor_per_rule
  ON policy_rules (workspace, supersedes_rule_id)
  WHERE supersedes_rule_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS action_risk_state (
  workspace TEXT NOT NULL,
  run_id TEXT NOT NULL,
  wealth DOUBLE PRECISION NOT NULL DEFAULT 1.0,
  tau0 DOUBLE PRECISION NOT NULL DEFAULT 20.0,
  gamma DOUBLE PRECISION NOT NULL DEFAULT 1.0,
  fatigue DOUBLE PRECISION NOT NULL DEFAULT 0.0,
  mode TEXT NOT NULL DEFAULT 'power_law',
  re_low DOUBLE PRECISION NOT NULL DEFAULT 4.0,
  re_high DOUBLE PRECISION NOT NULL DEFAULT 12.0,
  in_boundary INTEGER NOT NULL DEFAULT 0,
  step_count BIGINT NOT NULL DEFAULT 0,
  score_sum DOUBLE PRECISION NOT NULL DEFAULT 0.0,
  score_sq_sum DOUBLE PRECISION NOT NULL DEFAULT 0.0,
  max_bits DOUBLE PRECISION,
  bits_used DOUBLE PRECISION NOT NULL DEFAULT 0.0,
  updated_at BIGINT NOT NULL,
  PRIMARY KEY (workspace, run_id)
);

CREATE TABLE IF NOT EXISTS action_events (
  seq BIGSERIAL PRIMARY KEY,
  workspace TEXT NOT NULL,
  event TEXT NOT NULL,
  reason TEXT,
  grant_id TEXT,
  operation_id TEXT,
  timestamp BIGINT NOT NULL,
  policy_epoch BIGINT,
  rule_ids JSONB,
  gate_decision TEXT,
  prev_hash TEXT,
  entry_hash TEXT,
  writer_epoch INTEGER NOT NULL DEFAULT 1,
  effect_epoch INTEGER NOT NULL DEFAULT 1,
  policy_fence INTEGER NOT NULL DEFAULT 1,
  seal_fence INTEGER NOT NULL DEFAULT 1,
  carl_fence INTEGER NOT NULL DEFAULT 1,
  a28_fence INTEGER NOT NULL DEFAULT 1,
  a29_fence INTEGER NOT NULL DEFAULT 1,
  a30_fence INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS action_audit_checkpoints (
  workspace TEXT PRIMARY KEY,
  seq BIGINT NOT NULL,
  entry_hash TEXT NOT NULL,
  checkpoint_mac TEXT NOT NULL
);
"""


def assert_storage_conformance(backend: LedgerBackend, *, denied_exc: type[Exception]) -> dict[str, Any]:
    """Executable conformance suite that any LedgerBackend implementation must pass."""
    assert isinstance(backend, LedgerBackend)
    now = int(time.time())
    binding = hashlib.sha256(b"conformance-binding").hexdigest()
    ws_a, ws_b = "conf_a", "conf_b"

    # 1. Shared run budget + intent_id at-most-once uniqueness.
    backend.create_run(ws_a, "r1", {"read": 2, "private_read": 2, "write": 2, "external": 2})
    backend.issue(ws_a, "g1", "a1", "r1", "ticket.update", binding, now + 3600, 1, 1,
                  effect="write", intent_id="int-1", bits_per_call=3.0)
    backend.issue(ws_a, "g2", "a2", "r1", "ticket.update", binding, now + 3600, 1, 1,
                  effect="write", intent_id="int-1")
    op1 = backend.reserve(ws_a, "a1", "r1", "g1", "req-1", "ticket.update", binding, effect="write")
    assert op1["fresh"] is True
    backend.finish(ws_a, op1["operation_id"], "completed")
    try:
        backend.reserve(ws_a, "a2", "r1", "g2", "req-2", "ticket.update", binding, effect="write")
        raise AssertionError("duplicate intent_id must be denied")
    except denied_exc:
        pass

    # 2. Pre-budget bits_used accumulated lazily before set_bit_budget.
    rs_pre = backend.get_risk_state(ws_a, "r1")
    assert abs(rs_pre["bits_used"] - 3.0) < 1e-6
    backend.set_bit_budget(ws_a, "r1", max_bits=2.0)
    backend.issue(ws_a, "g3", "a1", "r1", "ticket.update", binding, now + 3600, 1, 1,
                  effect="write", bits_per_call=1.0)
    try:
        backend.reserve(ws_a, "a1", "r1", "g3", "req-3", "ticket.update", binding, effect="write")
        raise AssertionError("positive-bit call above lowered max_bits must be denied")
    except denied_exc:
        pass

    # 3. Policy epoch isolation across workspaces.
    backend.create_run(ws_b, "r1", {"read": 1, "private_read": 1, "write": 1, "external": 1})
    backend.bump_policy_epoch(ws_a)
    rules_b = backend.list_policy_rules(ws_b)
    assert rules_b["policy_epoch"] == 1

    # 4. Audit chain & export integrity.
    ver = backend.verify_audit_chain(ws_a)
    assert ver["ok"] is True and ver["entries"] >= 4
    exp = backend.export_audit(ws_a)
    assert exp["audit_verify"]["ok"] is True
    assert len(json.dumps(exp)) > 50

    # 5. Metrics snapshot.
    snap = backend.metrics_snapshot(ws_a)
    assert snap["reservations_total"] == 1
    assert snap["policy_epoch"] >= 2

    return {"conformance": "pass", "entries_a": ver["entries"], "epoch_a": snap["policy_epoch"]}


def open_ledger(
    path: str,
    *,
    backend: str = "sqlite",
    dsn: str | None = None,
    **kwargs: Any,
) -> LedgerBackend:
    """Factory selecting the configured storage backend (fail-closed on unknown/missing deps)."""
    choice = (backend or "sqlite").strip().lower()
    if choice == "sqlite":
        from backend.actions import ActionLedger

        return ActionLedger(path, **kwargs)
    if choice == "postgres":
        if not dsn or not dsn.startswith(("postgres://", "postgresql://")):
            raise ValueError("postgres backend requires a postgres:// or postgresql:// DSN")
        try:
            import psycopg  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "postgres backend requires optional dependency 'psycopg[binary]'; "
                "see docs/HA_POSTGRES_RFC.md and backend.storage.POSTGRES_SCHEMA_SQL"
            ) from exc
        raise NotImplementedError(
            f"psycopg {getattr(psycopg, '__version__', '')} detected; wire PostgresLedger "
            "against backend.storage.POSTGRES_SCHEMA_SQL and validate via assert_storage_conformance"
        )
    raise ValueError(f"Unsupported FB_STORAGE_BACKEND: {backend!r} (expected 'sqlite' or 'postgres')")

