import concurrent.futures
import os
import tempfile
import time
import unittest
from unittest.mock import patch

from backend.ledger import Denied, Ledger


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "ledger.sqlite")
        self.ledger = Ledger(self.path)
        self.now = int(time.time())
        self.ledger.issue("ws", "grant", "agent", "ch_123", 1000, self.now + 3600)

    def denied(self, reason, fn, *args):
        with self.assertRaises(Denied) as caught:
            fn(*args)
        self.assertEqual(caught.exception.reason, reason)

    def reserve(self, request="req", amount=100, cap=1000):
        return self.ledger.reserve("ws", "agent", "grant", request, amount, cap)

    def test_idempotency_and_durable_audit(self):
        first = self.reserve()
        second = Ledger(self.path).reserve("ws", "agent", "grant", "req", 100, 1000)
        self.assertTrue(first["fresh"])
        self.assertFalse(second["fresh"])
        self.assertEqual(first["operation_id"], second["operation_id"])
        self.denied("request_conflict", self.reserve, "req", 101)
        self.assertEqual(self.ledger.events("ws")[0]["reason"], "request_conflict")
        self.assertEqual(len(self.ledger.unresolved("ws")), 1)
        grant = self.ledger.issue("ws", "grant", "agent", "ch_123", 1000,
                                  self.ledger.grants("ws")[0]["expires_at"])
        self.assertEqual(grant["grant_id"], "grant")
        self.denied("grant_conflict", self.ledger.issue, "ws", "grant", "agent", "ch_456", 1000, self.now + 3600)

    def test_unknown_holds_and_decline_releases(self):
        op = self.reserve("one", 700)["operation_id"]
        self.ledger.finish("ws", op, "unknown")
        self.denied("grant_limit", self.reserve, "two", 301)
        self.denied("invalid_transition", self.ledger.finish, "ws", op, "declined")
        self.ledger.finish("ws", op, "submitted", "re_receipt")
        self.reserve("two", 300)
        self.denied("invalid_transition", self.ledger.finish, "ws", op, "submitted", "re_123")

    def test_submitted_is_terminal_and_provider_id_persists(self):
        op = self.reserve()["operation_id"]
        self.ledger.finish("ws", op, "submitted", "re_123")
        self.ledger.finish("ws", op, "submitted", "re_123")
        self.assertEqual(self.reserve()["provider_id"], "re_123")
        self.assertEqual(self.ledger.operation("ws", op)["status"], "submitted")
        self.assertEqual(self.ledger.unresolved("ws"), [])
        self.denied("invalid_transition", self.ledger.finish, "ws", op, "declined")

    def test_tenant_agent_and_grant_isolation(self):
        op = self.reserve()["operation_id"]
        self.denied("grant_not_found", self.ledger.reserve, "other", "agent", "grant", "req", 100, 1000)
        self.denied("agent_mismatch", self.ledger.reserve, "ws", "other", "grant", "req", 100, 1000)
        self.denied("operation_not_found", self.ledger.operation, "other", op)
        self.denied("operation_not_found", self.ledger.finish, "other", op, "declined")
        self.assertEqual(self.ledger.grants("other"), [])
        self.assertEqual(self.ledger.unresolved("other"), [])
        self.ledger.issue("ws", "grant2", "agent", "ch_456", 1000, self.now + 3600)
        self.denied("request_conflict", self.ledger.reserve, "ws", "agent", "grant2", "req", 100, 1000)
        self.ledger.issue("ws", "grant3", "other", "ch_789", 1000, self.now + 3600)
        other = self.ledger.reserve("ws", "other", "grant3", "req", 100, 1000)
        self.assertNotEqual(op, other["operation_id"])

    def test_expiry_revocation_and_strict_inputs(self):
        with patch("backend.ledger.time.time", return_value=self.now + 3600):
            self.denied("grant_expired", self.reserve)
        self.ledger.revoke("ws", "grant")
        self.ledger.revoke("ws", "grant")
        self.denied("grant_revoked", self.reserve)
        self.ledger.issue("ws", "fresh", "agent", "ch_123", 1000, self.now + 3600)
        for value in (True, 0, -1, 1.5, "2", 2**63):
            self.denied("invalid_input", self.ledger.reserve, "ws", "agent", "fresh", "req", value, 1000)
        self.denied("invalid_input", self.ledger.reserve, "ws", "agent", "fresh", "secret with spaces", 1, 1000)
        self.assertNotIn("secret with spaces", repr(self.ledger.events("ws")))

    def test_daily_cap_across_agents_and_utc_days(self):
        self.ledger.issue("ws", "second", "other", "ch_456", 1000, self.now + 200000)
        day_start = self.now // 86400 * 86400
        with patch("backend.ledger.time.time", return_value=day_start + 1):
            self.reserve("one", 600, 700)
            self.denied("daily_limit", self.ledger.reserve, "ws", "other", "second", "two", 101, 700)
        with patch("backend.ledger.time.time", return_value=day_start + 86400):
            self.ledger.reserve("ws", "other", "second", "two", 700, 700)

    def test_concurrent_instances_cannot_overreserve(self):
        instances = [Ledger(self.path) for _ in range(12)]

        def attempt(pair):
            index, ledger = pair
            try:
                return ledger.reserve("ws", "agent", "grant", "req" + str(index), 100, 500)
            except Denied as exc:
                return exc.reason

        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(attempt, enumerate(instances)))
        self.assertEqual(sum(isinstance(x, dict) for x in results), 5)
        self.assertEqual(results.count("daily_limit"), 7)

    def test_concurrent_retries_create_one_operation(self):
        def attempt(_):
            return Ledger(self.path).reserve("ws", "agent", "grant", "same", 100, 1000)

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(attempt, range(16)))
        self.assertEqual(sum(x["fresh"] for x in results), 1)
        self.assertEqual(len({x["operation_id"] for x in results}), 1)

    def test_replay_after_expiry_or_revocation_is_read_only(self):
        first = self.reserve()
        with patch("backend.ledger.time.time", return_value=self.now + 3600):
            replay = self.reserve()
            self.assertFalse(replay["fresh"])
            self.assertEqual(replay["operation_id"], first["operation_id"])
            self.denied("grant_expired", self.reserve, "new")
        self.ledger.revoke("ws", "grant")
        self.assertFalse(self.reserve()["fresh"])
        self.denied("grant_revoked", self.reserve, "new")
        self.assertEqual(self.ledger.daily_spent("ws"), 100)

    def test_counters_and_migration(self):
        first = self.reserve("one", 300)["operation_id"]
        second = self.reserve("two", 200)["operation_id"]
        self.assertEqual(self.ledger.daily_spent("ws"), 500)
        self.ledger.finish("ws", first, "declined")
        self.ledger.finish("ws", first, "declined")
        self.ledger.finish("ws", second, "submitted", "re_123")
        self.assertEqual(self.ledger.daily_spent("ws"), 200)
        self.assertEqual(self.ledger.grants("ws")[0]["spent_cents"], 200)
        import sqlite3
        with sqlite3.connect(self.path) as db:
            db.execute("DELETE FROM refund_grant_spend")
            db.execute("DELETE FROM refund_day_spend")
            db.execute("DELETE FROM refund_outstanding")
            db.execute("DELETE FROM refund_migrations")
        migrated = Ledger(self.path)
        self.assertEqual(migrated.daily_spent("ws"), 200)
        self.assertEqual(migrated.grants("ws")[0]["spent_cents"], 200)
        self.assertEqual(Ledger(self.path).daily_spent("ws"), 200)
        event = next(e for e in migrated.events("ws") if e["event"] == "grant_issued")
        self.assertEqual((event["grant_id"], event["agent"]), ("grant", "agent"))
        migrated.revoke("ws", "grant")
        event = migrated.events("ws")[0]
        self.assertEqual((event["grant_id"], event["agent"]), ("grant", "agent"))
