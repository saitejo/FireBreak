"""Durable, workspace-scoped authorization and reservation ledger for USD refunds."""
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager


class Denied(Exception):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


_ID = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")


def _identifier(value):
    if type(value) is not str or not _ID.fullmatch(value):
        raise Denied("invalid_input")
    return value


def _positive(value):
    if type(value) is not int or not 0 < value <= 2**63 - 1:
        raise Denied("invalid_input")
    return value


_SCHEMA = """
CREATE TABLE IF NOT EXISTS refund_grants (
 workspace TEXT NOT NULL, grant_id TEXT NOT NULL, agent TEXT NOT NULL,
 charge TEXT NOT NULL, limit_cents INTEGER NOT NULL, expires_at INTEGER NOT NULL,
 revoked INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL,
 PRIMARY KEY(workspace, grant_id)
);
CREATE TABLE IF NOT EXISTS refund_operations (
 operation_id TEXT PRIMARY KEY, workspace TEXT NOT NULL, agent TEXT NOT NULL,
 grant_id TEXT NOT NULL, request_id TEXT NOT NULL, charge TEXT NOT NULL,
 amount_cents INTEGER NOT NULL, day INTEGER NOT NULL, status TEXT NOT NULL,
 provider_id TEXT, created_at INTEGER NOT NULL,
 UNIQUE(workspace, agent, request_id)
);
CREATE INDEX IF NOT EXISTS refund_daily ON refund_operations(workspace, day, status);
CREATE INDEX IF NOT EXISTS refund_grant_usage ON refund_operations(workspace, grant_id, status);
CREATE INDEX IF NOT EXISTS refund_unresolved ON refund_operations(workspace, status, created_at);
CREATE TABLE IF NOT EXISTS refund_events (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, workspace TEXT NOT NULL,
 event TEXT NOT NULL, reason TEXT, operation_id TEXT, timestamp INTEGER NOT NULL,
 grant_id TEXT, agent TEXT
);
CREATE INDEX IF NOT EXISTS refund_event_workspace ON refund_events(workspace, seq);
CREATE TABLE IF NOT EXISTS refund_grant_spend (
 workspace TEXT NOT NULL, grant_id TEXT NOT NULL, cents INTEGER NOT NULL,
 PRIMARY KEY(workspace, grant_id)
);
CREATE TABLE IF NOT EXISTS refund_day_spend (
 workspace TEXT NOT NULL, day INTEGER NOT NULL, cents INTEGER NOT NULL,
 PRIMARY KEY(workspace, day)
);
CREATE TABLE IF NOT EXISTS refund_flow (
 workspace TEXT PRIMARY KEY, tick INTEGER NOT NULL, credit INTEGER NOT NULL CHECK(credit >= 0)
);
CREATE TABLE IF NOT EXISTS refund_outstanding (
 workspace TEXT PRIMARY KEY, cents INTEGER NOT NULL CHECK (cents >= 0)
);
CREATE TABLE IF NOT EXISTS refund_migrations (name TEXT PRIMARY KEY);
"""


class Ledger:
    def __init__(self, path, *, unresolved_limit=None, burst_limit=None):
        self.burst_limit = None if burst_limit is None else _positive(burst_limit)
        self.unresolved_limit = None if unresolved_limit is None else _positive(unresolved_limit)
        self.path = path
        with self._connection() as db:
            db.executescript(_SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            try:
                columns = {row["name"] for row in db.execute("PRAGMA table_info(refund_events)")}
                for column in ("grant_id", "agent"):
                    if column not in columns:
                        db.execute(f"ALTER TABLE refund_events ADD COLUMN {column} TEXT")
                if not db.execute("SELECT 1 FROM refund_migrations WHERE name='spend_v1'").fetchone():
                    db.execute("INSERT INTO refund_grant_spend SELECT workspace,grant_id,SUM(amount_cents) FROM refund_operations WHERE status!='declined' GROUP BY workspace,grant_id")
                    db.execute("INSERT INTO refund_day_spend SELECT workspace,day,SUM(amount_cents) FROM refund_operations WHERE status!='declined' GROUP BY workspace,day")
                    db.execute("INSERT INTO refund_migrations VALUES('spend_v1')")
                if not db.execute("SELECT 1 FROM refund_migrations WHERE name='outstanding_v1'").fetchone():
                    db.execute("INSERT INTO refund_outstanding SELECT workspace,SUM(amount_cents) FROM refund_operations WHERE status IN ('pending','unknown') GROUP BY workspace")
                    db.execute("INSERT INTO refund_migrations VALUES('outstanding_v1')")
                self._verify_balances(db)
                db.commit()
            except BaseException:
                db.rollback()
                raise

    @staticmethod
    def _verify_balances(db):
        """Recompute balances before serving. SQLite holds the writer lock during this check."""
        if db.execute("""SELECT 1 FROM refund_operations o LEFT JOIN refund_grants g
                         ON o.workspace=g.workspace AND o.grant_id=g.grant_id
                         WHERE g.grant_id IS NULL OR g.agent != o.agent OR g.charge != o.charge
                         OR o.status NOT IN ('pending','submitted','declined','unknown')
                         OR o.amount_cents <= 0 OR o.day != o.created_at / 86400 LIMIT 1""").fetchone():
            raise sqlite3.IntegrityError("ledger mismatch: operation")
        for table, keys, condition in (
            ("refund_grant_spend", "workspace,grant_id", "status != 'declined'"),
            ("refund_day_spend", "workspace,day", "status != 'declined'"),
            ("refund_outstanding", "workspace", "status IN ('pending','unknown')"),
        ):
            # Union with a negative copy detects missing, extra and incorrect balances.
            query = f"""SELECT 1 FROM (
                SELECT {keys}, SUM(amount_cents) AS delta FROM refund_operations
                WHERE {condition} GROUP BY {keys}
                UNION ALL SELECT {keys}, -cents AS delta FROM {table}
            ) GROUP BY {keys} HAVING SUM(delta) != 0 LIMIT 1"""
            if db.execute(query).fetchone():
                raise sqlite3.IntegrityError(f"ledger mismatch: {table}")

    @contextmanager
    def _connection(self):
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA synchronous=FULL")
            yield db
        finally:
            db.close()

    def _event(self, db, workspace, event, reason=None, operation_id=None, grant_id=None, agent=None):
        db.execute(
            "INSERT INTO refund_events(workspace,event,reason,operation_id,timestamp,grant_id,agent) VALUES(?,?,?,?,?,?,?)",
            (workspace, event, reason, operation_id, int(time.time()), grant_id, agent),
        )

    @contextmanager
    def _transaction(self, workspace, action):
        # Invalid workspace values are never recorded in the audit log.
        _identifier(workspace)
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except Denied as exc:
                self._event(db, workspace, action + "_denied", exc.reason)
                db.commit()
                raise
            except BaseException:
                db.rollback()
                raise
            else:
                db.commit()

    def issue(self, workspace, grant_id, agent, charge, limit_cents, expires_at):
        with self._transaction(workspace, "issue") as db:
            for value in (grant_id, agent, charge):
                _identifier(value)
            _positive(limit_cents)
            _positive(expires_at)
            row = db.execute(
                "SELECT * FROM refund_grants WHERE workspace=? AND grant_id=?",
                (workspace, grant_id),
            ).fetchone()
            if row:
                if (row["agent"], row["charge"], row["limit_cents"], row["expires_at"]) != (
                    agent, charge, limit_cents, expires_at
                ):
                    raise Denied("grant_conflict")
                return dict(row)
            db.execute(
                "INSERT INTO refund_grants(workspace,grant_id,agent,charge,limit_cents,expires_at,created_at) VALUES(?,?,?,?,?,?,?)",
                (workspace, grant_id, agent, charge, limit_cents, expires_at, int(time.time())),
            )
            self._event(db, workspace, "grant_issued", grant_id=grant_id, agent=agent)
            return dict(db.execute(
                "SELECT * FROM refund_grants WHERE workspace=? AND grant_id=?", (workspace, grant_id)
            ).fetchone())

    def revoke(self, workspace, grant_id):
        with self._transaction(workspace, "revoke") as db:
            _identifier(grant_id)
            row = db.execute(
                "SELECT * FROM refund_grants WHERE workspace=? AND grant_id=?", (workspace, grant_id)
            ).fetchone()
            if not row:
                raise Denied("grant_not_found")
            if not row["revoked"]:
                db.execute("UPDATE refund_grants SET revoked=1 WHERE workspace=? AND grant_id=?", (workspace, grant_id))
                self._event(db, workspace, "grant_revoked", grant_id=grant_id, agent=row["agent"])
            result = dict(row)
            result["revoked"] = 1
            return result

    @staticmethod
    def _reservation(row, fresh):
        return {"status": row["status"], "charge": row["charge"], "amount_cents": row["amount_cents"],
                "operation_id": row["operation_id"], "provider_id": row["provider_id"], "fresh": fresh}

    def reserve(self, workspace, agent, grant_id, request_id, amount_cents, daily_limit_cents):
        with self._transaction(workspace, "reserve") as db:
            for value in (agent, grant_id, request_id):
                _identifier(value)
            _positive(amount_cents)
            _positive(daily_limit_cents)
            grant = db.execute(
                "SELECT * FROM refund_grants WHERE workspace=? AND grant_id=?", (workspace, grant_id)
            ).fetchone()
            if not grant:
                raise Denied("grant_not_found")
            if grant["agent"] != agent:
                raise Denied("agent_mismatch")
            previous = db.execute(
                "SELECT * FROM refund_operations WHERE workspace=? AND agent=? AND request_id=?",
                (workspace, agent, request_id),
            ).fetchone()
            if previous:
                if previous["grant_id"] != grant_id or previous["amount_cents"] != amount_cents:
                    raise Denied("request_conflict")
                return self._reservation(previous, False)
            now = int(time.time())
            if grant["revoked"]:
                raise Denied("grant_revoked")
            if now >= grant["expires_at"]:
                raise Denied("grant_expired")
            used_grant = db.execute(
                "SELECT cents FROM refund_grant_spend WHERE workspace=? AND grant_id=?",
                (workspace, grant_id),
            ).fetchone()
            used_grant = used_grant[0] if used_grant else 0
            if amount_cents > grant["limit_cents"] - used_grant:
                raise Denied("grant_limit")
            day = now // 86400
            used_day = db.execute(
                "SELECT cents FROM refund_day_spend WHERE workspace=? AND day=?",
                (workspace, day),
            ).fetchone()
            used_day = used_day[0] if used_day else 0
            if amount_cents > daily_limit_cents - used_day:
                raise Denied("daily_limit")
            if self.unresolved_limit is not None:
                outstanding = db.execute("SELECT cents FROM refund_outstanding WHERE workspace=?", (workspace,)).fetchone()
                if amount_cents > self.unresolved_limit - (outstanding[0] if outstanding else 0):
                    raise Denied("unresolved_limit")
            if self.burst_limit is not None:
                # Integer cent-seconds preserve fractional credit between reservations.
                bucket = db.execute("SELECT tick,credit FROM refund_flow WHERE workspace=?", (workspace,)).fetchone()
                credit = self.burst_limit * 86400
                if bucket:
                    elapsed = now - bucket["tick"]
                    if elapsed < 0:
                        raise Denied("clock_regression")
                    credit = min(credit, bucket["credit"] + elapsed * daily_limit_cents)
                if 86400 * amount_cents > credit:
                    raise Denied("burst_limit")
                # Charge *attempts*. Even a failed preflight consumes burst credit.
                db.execute("INSERT INTO refund_flow VALUES(?,?,?) ON CONFLICT(workspace) DO UPDATE SET tick=excluded.tick, credit=excluded.credit",
                           (workspace, now, credit - 86400 * amount_cents))
            operation_id = secrets.token_hex(24)
            db.execute(
                "INSERT INTO refund_operations(operation_id,workspace,agent,grant_id,request_id,charge,amount_cents,day,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (operation_id, workspace, agent, grant_id, request_id, grant["charge"], amount_cents, day, "pending", now),
            )
            db.execute(
                "INSERT INTO refund_grant_spend VALUES(?,?,?) ON CONFLICT(workspace,grant_id) DO UPDATE SET cents=cents+excluded.cents",
                (workspace, grant_id, amount_cents),
            )
            db.execute(
                "INSERT INTO refund_day_spend VALUES(?,?,?) ON CONFLICT(workspace,day) DO UPDATE SET cents=cents+excluded.cents",
                (workspace, day, amount_cents),
            )
            db.execute("INSERT INTO refund_outstanding VALUES(?,?) ON CONFLICT(workspace) DO UPDATE SET cents=cents+excluded.cents",
                       (workspace, amount_cents))
            self._event(db, workspace, "reserved", operation_id=operation_id, grant_id=grant_id, agent=agent)
            return self._reservation({"status": "pending", "charge": grant["charge"],
                                      "amount_cents": amount_cents, "operation_id": operation_id,
                                      "provider_id": None}, True)

    def finish(self, workspace, operation_id, status, provider_id=None):
        with self._transaction(workspace, "finish") as db:
            _identifier(operation_id)
            if status not in ("submitted", "declined", "unknown"):
                raise Denied("invalid_input")
            if provider_id is not None:
                _identifier(provider_id)
            row = db.execute(
                "SELECT * FROM refund_operations WHERE workspace=? AND operation_id=?", (workspace, operation_id)
            ).fetchone()
            if not row:
                raise Denied("operation_not_found")
            if row["status"] == status and row["provider_id"] == provider_id:
                return dict(row)
            if (row["status"] not in ("pending", "unknown")
                    or (row["status"] == "unknown" and status != "submitted")
                    or (status == "submitted") != bool(provider_id)):
                raise Denied("invalid_transition")
            db.execute(
                "UPDATE refund_operations SET status=?,provider_id=? WHERE workspace=? AND operation_id=?",
                (status, provider_id, workspace, operation_id),
            )
            if status in ("submitted", "declined"):
                if db.execute("UPDATE refund_outstanding SET cents=cents-? WHERE workspace=?",
                              (row["amount_cents"], workspace)).rowcount != 1:
                    raise sqlite3.IntegrityError("missing outstanding balance")
            if status == "declined":
                db.execute(
                    "UPDATE refund_grant_spend SET cents=cents-? WHERE workspace=? AND grant_id=?",
                    (row["amount_cents"], workspace, row["grant_id"]),
                )
                db.execute(
                    "UPDATE refund_day_spend SET cents=cents-? WHERE workspace=? AND day=?",
                    (row["amount_cents"], workspace, row["day"]),
                )
            self._event(db, workspace, status, operation_id=operation_id,
                        grant_id=row["grant_id"], agent=row["agent"])
            return dict(db.execute(
                "SELECT * FROM refund_operations WHERE workspace=? AND operation_id=?", (workspace, operation_id)
            ).fetchone())

    def operation(self, workspace, operation_id):
        with self._transaction(workspace, "read") as db:
            _identifier(operation_id)
            row = db.execute(
                "SELECT * FROM refund_operations WHERE workspace=? AND operation_id=?",
                (workspace, operation_id),
            ).fetchone()
            if not row:
                raise Denied("operation_not_found")
            return dict(row)

    def overview(self, workspace):
        """One read transaction so the operator never sees balances from different commits."""
        _identifier(workspace)
        with self._connection() as db:
            db.execute("BEGIN")
            now = int(time.time())
            return {
                "as_of": now,
                "used_cents": self._daily(db, workspace, now),
                "outstanding_cents": self._outstanding(db, workspace),
                "grants": self._grants(db, workspace),
                "events": self._events(db, workspace, 100),
                "unresolved": self._unresolved(db, workspace),
            }

    @staticmethod
    def _events(db, workspace, limit):
        return [dict(row) for row in db.execute(
            "SELECT * FROM refund_events WHERE workspace=? ORDER BY seq DESC LIMIT ?", (workspace, limit)
        )]

    @staticmethod
    def _unresolved(db, workspace):
        return [dict(row) for row in db.execute(
            "SELECT * FROM refund_operations WHERE workspace=? AND status IN ('pending','unknown') ORDER BY created_at DESC, rowid DESC",
            (workspace,),
        )]

    @staticmethod
    def _grants(db, workspace):
        return [dict(row) for row in db.execute(
            """SELECT g.*, COALESCE(s.cents,0) AS spent_cents FROM refund_grants g
               LEFT JOIN refund_grant_spend s ON g.workspace=s.workspace AND g.grant_id=s.grant_id
               WHERE g.workspace=? ORDER BY g.created_at DESC, g.rowid DESC""", (workspace,)
        )]

    @staticmethod
    def _daily(db, workspace, now):
        row = db.execute("SELECT cents FROM refund_day_spend WHERE workspace=? AND day=?",
                         (workspace, now // 86400)).fetchone()
        return row[0] if row else 0

    @staticmethod
    def _outstanding(db, workspace):
        row = db.execute("SELECT cents FROM refund_outstanding WHERE workspace=?", (workspace,)).fetchone()
        return row[0] if row else 0

    def events(self, workspace, limit=100):
        with self._connection() as db:
            return self._events(db, _identifier(workspace), _positive(limit))

    def unresolved(self, workspace):
        with self._connection() as db:
            return self._unresolved(db, _identifier(workspace))

    def grants(self, workspace):
        with self._connection() as db:
            return self._grants(db, _identifier(workspace))

    def daily_spent(self, workspace):
        with self._connection() as db:
            return self._daily(db, _identifier(workspace), int(time.time()))

    def outstanding(self, workspace):
        with self._connection() as db:
            return self._outstanding(db, _identifier(workspace))
