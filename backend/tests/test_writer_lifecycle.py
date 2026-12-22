"""Offline A22 lifecycle and rollback tests for the ledger writer."""
import os
import sqlite3

import pytest
from fastapi.testclient import TestClient

from backend.actions import ActionLedger
from backend.gateway import create_app
from backend.ledger import Denied
from experiments.general_tools import settings


LIMITS = {"read": 10, "private_read": 10, "write": 10, "external": 10}


def test_writer_is_reused_and_close_is_idempotent(tmp_path, monkeypatch):
    ledger = ActionLedger(str(tmp_path / "ledger.db"))
    connect = sqlite3.connect
    opened = []

    def tracked(*args, **kwargs):
        connection = connect(*args, **kwargs)
        opened.append(connection)
        return connection

    with monkeypatch.context() as patch:
        patch.setattr("backend.actions.sqlite3.connect", tracked)
        ledger.create_run("ws", "one", LIMITS)
        ledger.create_run("ws", "two", LIMITS)
        assert len(opened) == 1
        ledger.close()
        ledger.close()
        with pytest.raises(sqlite3.OperationalError):
            ledger.create_run("ws", "three", LIMITS)
        with pytest.raises(sqlite3.OperationalError):
            ledger.run_state("ws", "one")
        assert len(opened) == 1


def test_writer_rejects_replaced_database_without_touching_replacement(tmp_path):
    path = tmp_path / "ledger.db"
    ledger = ActionLedger(str(path))
    ledger.create_run("ws", "one", LIMITS)  # Open the lazy writer before the swap.
    original = tmp_path / "original.db"
    replacement = tmp_path / "replacement.db"
    replacement.write_bytes(b"not a database")
    path.rename(original)
    replacement.rename(path)
    try:
        with pytest.raises(sqlite3.OperationalError):
            ledger.create_run("ws", "two", LIMITS)
        assert path.read_bytes() == b"not a database"
    finally:
        ledger.close()


def test_writer_rejects_pid_mismatch_without_fork(tmp_path, monkeypatch):
    ledger = ActionLedger(str(tmp_path / "ledger.db"))
    ledger.create_run("ws", "one", LIMITS)
    pid = os.getpid()
    try:
        with monkeypatch.context() as patch:
            patch.setattr("backend.actions.os.getpid", lambda: pid + 1)
            with pytest.raises(sqlite3.OperationalError):
                ledger.create_run("ws", "two", LIMITS)
            with pytest.raises(sqlite3.OperationalError):
                ledger.run_state("ws", "one")
    finally:
        ledger.close()


def test_denial_and_synthetic_failure_leave_no_partial_write(tmp_path, monkeypatch):
    ledger = ActionLedger(str(tmp_path / "ledger.db"))
    ledger.create_run("ws", "one", LIMITS)
    try:
        with pytest.raises(Denied, match="budget_conflict"):
            ledger.create_run("ws", "one", LIMITS | {"read": 9})
        event = ledger._event

        def fail_after_insert(db, workspace, name, *args, **kwargs):
            if name == "run_created":
                raise RuntimeError("synthetic failure after insert")
            return event(db, workspace, name, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(ledger, "_event", fail_after_insert)
            with pytest.raises(RuntimeError, match="synthetic failure"):
                ledger.create_run("ws", "two", LIMITS)
        with pytest.raises(Denied, match="budget_not_found"):
            ledger.run_state("ws", "two")
        ledger.create_run("ws", "two", LIMITS)
        assert ledger.run_state("ws", "two")["limits"] == LIMITS
    finally:
        ledger.close()


def test_app_lifespan_closes_writer_even_when_context_exits_with_error(tmp_path):
    app = create_app(settings(tmp_path))
    with pytest.raises(RuntimeError, match="synthetic application error"):
        with TestClient(app):
            ledger = app.state.actions
            ledger.create_run("ws", "one", LIMITS)
            raise RuntimeError("synthetic application error")
    with pytest.raises(sqlite3.OperationalError):
        ledger.run_state("ws", "one")
    with pytest.raises(sqlite3.OperationalError):
        ledger.create_run("ws", "two", LIMITS)
    ledger.close()
