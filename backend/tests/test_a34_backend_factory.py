"""Tests for A34 storage backend factory fail-closed behavior."""

import pytest

from backend.actions import ActionLedger
from backend.storage import open_ledger


def test_open_ledger_sqlite_returns_action_ledger(tmp_path):
    ledger = open_ledger(str(tmp_path / "factory.db"), backend="sqlite")
    try:
        assert isinstance(ledger, ActionLedger)
    finally:
        ledger.close()


def test_open_ledger_rejects_unknown_backend(tmp_path):
    with pytest.raises(ValueError, match="Unsupported FB_STORAGE_BACKEND"):
        open_ledger(str(tmp_path / "x.db"), backend="mysql")


def test_open_ledger_postgres_requires_valid_dsn(tmp_path):
    with pytest.raises(ValueError, match="postgres://"):
        open_ledger(str(tmp_path / "x.db"), backend="postgres", dsn="sqlite:///bad")


def test_open_ledger_postgres_fails_closed_without_driver(tmp_path):
    with pytest.raises((RuntimeError, NotImplementedError)):
        open_ledger(
            str(tmp_path / "x.db"),
            backend="postgres",
            dsn="postgresql://user:pass@localhost:5432/firebreak",
        )
