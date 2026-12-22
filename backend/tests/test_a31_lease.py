"""A31 exclusive POSIX file-lock lease tests."""
import sqlite3

import pytest

from backend.actions import ActionLedger


def test_exclusive_lock_blocks_second_instance(tmp_path):
    path = tmp_path / "actions.db"
    first = ActionLedger(path, lock=True)
    try:
        with pytest.raises(sqlite3.OperationalError, match="ledger_already_locked"):
            ActionLedger(path, lock=True)
    finally:
        first.close()


def test_exclusive_lock_released_on_close(tmp_path):
    path = tmp_path / "actions.db"
    first = ActionLedger(path, lock=True)
    first.close()
    second = ActionLedger(path, lock=True)
    second.close()


def test_close_is_idempotent(tmp_path):
    path = tmp_path / "actions.db"
    ledger = ActionLedger(path, lock=True)
    ledger.close()
    ledger.close()
