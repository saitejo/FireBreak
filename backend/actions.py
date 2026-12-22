"""Transactional, workspace-scoped authorization for bounded tool actions."""
from contextlib import contextmanager
import re
import secrets
import sqlite3
import time

from backend.ledger import Denied

_ID = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")
_TOOL = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\Z")
EFFECTS = ("read", "private_read", "write", "external")
_BINDING = re.compile(r"[0-9a-f]{64}\Z")


def _id(value):
    if type(value) is not str or not _ID.fullmatch(value):
        raise Denied("invalid_input")
    return value


def _binding(value):
    if type(value) is not str or not _BINDING.fullmatch(value):
        raise Denied("invalid_input")
    return value


def _tool(value):
    if type(value) is not str or len(value) > 128 or not _TOOL.fullmatch(value):
        raise Denied("invalid_input")
    return value


def _positive(value):
    if type(value) is not int or not 0 < value <= 2**63 - 1:
        raise Denied("invalid_input")
    return value


_SCHEMA = """
CREATE TABLE IF NOT EXISTS action_grants (
 workspace TEXT NOT NULL, grant_id TEXT NOT NULL, agent TEXT NOT NULL,
 run_id TEXT NOT NULL, tool TEXT NOT NULL, binding TEXT NOT NULL,
 expires_at INTEGER NOT NULL, max_calls INTEGER NOT NULL,
 used_calls INTEGER NOT NULL DEFAULT 0, revoked INTEGER NOT NULL DEFAULT 0,
 created_at INTEGER NOT NULL, PRIMARY KEY(workspace,grant_id)
);
CREATE TABLE IF NOT EXISTS action_operations (
 operation_id TEXT PRIMARY KEY, workspace TEXT NOT NULL, agent TEXT NOT NULL,
 run_id TEXT NOT NULL, grant_id TEXT NOT NULL, request_id TEXT NOT NULL,
 status TEXT NOT NULL, created_at INTEGER NOT NULL,
 UNIQUE(workspace,agent,request_id)
);
CREATE INDEX IF NOT EXISTS action_unresolved ON action_operations(workspace,status,created_at);
CREATE INDEX IF NOT EXISTS action_grant_usage ON action_operations(workspace,grant_id);
CREATE INDEX IF NOT EXISTS action_grant_run ON action_grants(workspace,run_id);
CREATE TABLE IF NOT EXISTS action_budgets (
 workspace TEXT NOT NULL, run_id TEXT NOT NULL,
 read INTEGER NOT NULL, private_read INTEGER NOT NULL, write INTEGER NOT NULL, external INTEGER NOT NULL,
 PRIMARY KEY(workspace,run_id)
);
CREATE TABLE IF NOT EXISTS action_stops (
 workspace TEXT NOT NULL, run_id TEXT NOT NULL, stopped_at INTEGER NOT NULL,
 PRIMARY KEY(workspace,run_id)
);
CREATE TABLE IF NOT EXISTS action_reviews (
 workspace TEXT NOT NULL, grant_id TEXT NOT NULL, generation INTEGER NOT NULL,
 used_calls INTEGER NOT NULL, approved_until INTEGER NOT NULL,
 PRIMARY KEY(workspace,grant_id,generation,used_calls)
);
CREATE TABLE IF NOT EXISTS action_events (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, workspace TEXT NOT NULL,
 event TEXT NOT NULL, reason TEXT, grant_id TEXT, operation_id TEXT, timestamp INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS action_event_workspace ON action_events(workspace,seq);
"""


def _verify_totals(db):
    """Install once on upgrade, then independently recompute and reject drift."""
    summary = """SELECT workspace,run_id,effect,count(*) AS calls,sum(units) AS units
                 FROM action_operations GROUP BY workspace,run_id,effect"""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='action_totals'").fetchone():
        db.execute("""CREATE TABLE action_totals (
                    workspace TEXT NOT NULL, run_id TEXT NOT NULL, effect TEXT NOT NULL,
                    calls INTEGER NOT NULL, units INTEGER NOT NULL, PRIMARY KEY(workspace,run_id,effect)
                    ) WITHOUT ROWID""")
        db.execute("INSERT INTO action_totals " + summary)
    else:
        mismatch = db.execute(f"""
            WITH actual AS ({summary})
            SELECT 1 FROM actual a LEFT JOIN action_totals t USING(workspace,run_id,effect)
            WHERE t.calls IS NULL OR t.calls!=a.calls OR t.units!=a.units
            UNION ALL
            SELECT 1 WHERE (SELECT count(*) FROM actual)!=(SELECT count(*) FROM action_totals)
            LIMIT 1
        """).fetchone()
        if mismatch:
            raise sqlite3.DatabaseError("inconsistent action totals")
    # Refresh the trigger in the same transaction so an upgrade cannot retain old logic.
    db.execute("DROP TRIGGER IF EXISTS count_action_reservation")
    db.execute("""CREATE TRIGGER count_action_reservation AFTER INSERT ON action_operations
                  BEGIN
                    INSERT INTO action_totals VALUES(NEW.workspace,NEW.run_id,NEW.effect,1,NEW.units)
                    ON CONFLICT(workspace,run_id,effect) DO UPDATE
                    SET calls=calls+1,units=units+NEW.units;
                  END""")


class ActionLedger:
    def __init__(self, path, *, require_budget=False):
        self.require_budget = require_budget
        self.path = path
        with self._connection() as db:
            db.executescript(_SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            try:
                if "run_id" not in {r["name"] for r in db.execute("PRAGMA table_info(action_events)")}:
                    db.execute("ALTER TABLE action_events ADD COLUMN run_id TEXT")
                columns = {r["name"] for r in db.execute("PRAGMA table_info(action_operations)")}
                if "units" not in columns:
                    db.execute("ALTER TABLE action_operations ADD COLUMN units INTEGER NOT NULL DEFAULT 1")
                if "units_per_call" not in {r["name"] for r in db.execute("PRAGMA table_info(action_grants)")}:
                    db.execute("ALTER TABLE action_grants ADD COLUMN units_per_call INTEGER NOT NULL DEFAULT 1")
                if "effect" not in columns:
                    # Earlier versions didn't record effects. Treat previous calls as potentially private.
                    db.execute("ALTER TABLE action_operations ADD COLUMN effect TEXT NOT NULL DEFAULT 'legacy'")
                db.execute("CREATE INDEX IF NOT EXISTS action_run_effects ON action_operations(workspace,run_id,effect)")
                mismatch = db.execute("""
                    SELECT 1 FROM action_grants g
                    LEFT JOIN action_operations o ON o.workspace=g.workspace AND o.grant_id=g.grant_id
                    LEFT JOIN action_budgets b ON b.workspace=g.workspace AND b.run_id=g.run_id
                    GROUP BY g.workspace,g.grant_id
                    HAVING g.used_calls != COUNT(o.operation_id) OR g.used_calls > g.max_calls
                    OR typeof(g.units_per_call)!='integer' OR g.units_per_call NOT BETWEEN 1 AND 1000000
                    OR (g.units_per_call!=1 AND b.run_id IS NULL)
                    LIMIT 1
                """).fetchone()
                orphan = db.execute("""
                    SELECT 1 FROM action_operations o
                    LEFT JOIN action_grants g ON o.workspace=g.workspace AND o.grant_id=g.grant_id
                    WHERE g.grant_id IS NULL OR o.agent != g.agent OR o.run_id != g.run_id
                    OR o.units!=g.units_per_call OR typeof(o.units)!='integer'
                    OR o.effect NOT IN ('read','private_read','external','write','legacy')
                    LIMIT 1
                """).fetchone()
                invalid = db.execute("""
                    SELECT 1 FROM action_budgets b LEFT JOIN action_operations o
                      ON b.workspace=o.workspace AND b.run_id=o.run_id
                    GROUP BY b.workspace,b.run_id HAVING
                      min(b.read,b.private_read,b.write,b.external)<0 OR
                      max(b.read,b.private_read,b.write,b.external)>1000000 OR
                      count(CASE WHEN o.effect='legacy' THEN 1 END)>0 OR
                      sum(CASE WHEN o.effect='read' THEN o.units ELSE 0 END)>b.read OR
                      sum(CASE WHEN o.effect='private_read' THEN o.units ELSE 0 END)>b.private_read OR
                      sum(CASE WHEN o.effect='write' THEN o.units ELSE 0 END)>b.write OR
                      sum(CASE WHEN o.effect='external' THEN o.units ELSE 0 END)>b.external
                    LIMIT 1
                """).fetchone()
                if mismatch or orphan or invalid:
                    raise sqlite3.DatabaseError("inconsistent action ledger")
                _verify_totals(db)
                db.commit()
            except BaseException:
                db.rollback()
                raise

    @contextmanager
    def _connection(self):
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA synchronous=FULL")
            yield db
        finally:
            db.close()

    @staticmethod
    def _event(db, workspace, event, reason=None, grant_id=None, operation_id=None, run_id=None):
        db.execute(
            "INSERT INTO action_events(workspace,event,reason,grant_id,operation_id,timestamp,run_id) VALUES(?,?,?,?,?,?,?)",
            (workspace, event, reason, grant_id, operation_id, int(time.time()), run_id),
        )

    @contextmanager
    def _transaction(self, workspace, action):
        _id(workspace)
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("SAVEPOINT action")
            try:
                yield db
            except Denied as exc:
                db.execute("ROLLBACK TO action")
                db.execute("RELEASE action")
                self._event(db, workspace, action + "_denied", exc.reason)
                db.commit()
                raise
            except BaseException:
                db.rollback()
                raise
            else:
                db.execute("RELEASE action")
                db.commit()

    @staticmethod
    def _require_running(db, workspace, run_id):
        if db.execute("SELECT 1 FROM action_stops WHERE workspace=? AND run_id=?", (workspace, run_id)).fetchone():
            raise Denied("run_stopped")

    @staticmethod
    def _limits(db, workspace, run_id):
        row = db.execute("SELECT * FROM action_budgets WHERE workspace=? AND run_id=?",
                         (workspace, run_id)).fetchone()
        return {effect: row[effect] for effect in EFFECTS} if row else None

    def _check_run(self, db, workspace, run_id, effect=None, units=1, *, require_budget=False):
        self._require_running(db, workspace, run_id)
        limits = self._limits(db, workspace, run_id)
        if limits is None:
            if self.require_budget or require_budget or units != 1:
                raise Denied("budget_required")
            return
        if effect is not None:
            total = db.execute("""SELECT units FROM action_totals
                                  WHERE workspace=? AND run_id=? AND effect=?""",
                               (workspace, run_id, effect)).fetchone()
            if (total[0] if total else 0) + units > limits[effect]:
                raise Denied("run_limit")

    def create_run(self, workspace, run_id, limits):
        with self._transaction(workspace, "create_run") as db:
            _id(run_id)
            if (type(limits) is not dict or set(limits) != set(EFFECTS)
                    or any(type(n) is not int or not 0 <= n <= 1_000_000 for n in limits.values())):
                raise Denied("invalid_limits")
            self._require_running(db, workspace, run_id)
            existing = self._limits(db, workspace, run_id)
            if existing is not None:
                if existing != limits:
                    raise Denied("budget_conflict")
            else:
                if db.execute("SELECT 1 FROM action_grants WHERE workspace=? AND run_id=? LIMIT 1",
                              (workspace, run_id)).fetchone():
                    raise Denied("run_already_started")
                db.execute("INSERT INTO action_budgets VALUES(?,?,?,?,?,?)",
                           (workspace, run_id, *(limits[e] for e in EFFECTS)))
                self._event(db, workspace, "run_created", run_id=run_id)
            return {"run_id": run_id, "limits": dict(limits)}

    def run_state(self, workspace, run_id):
        _id(workspace)
        _id(run_id)
        with self._connection() as db:
            db.execute("BEGIN")
            limits = self._limits(db, workspace, run_id)
            if limits is None:
                raise Denied("budget_not_found")
            used = dict.fromkeys(EFFECTS, 0)
            used.update(dict(db.execute("""SELECT effect, units FROM action_totals
                                           WHERE workspace=? AND run_id=?""", (workspace, run_id))))
            stopped = db.execute("SELECT stopped_at FROM action_stops WHERE workspace=? AND run_id=?",
                                 (workspace, run_id)).fetchone()
            return {"run_id": run_id, "limits": limits, "used": used,
                    "stopped_at": stopped[0] if stopped else None}

    def stop(self, workspace, run_id):
        """Fence future admissions, even when the run has no grants yet."""
        with self._transaction(workspace, "stop") as db:
            _id(run_id)
            result = db.execute("INSERT OR IGNORE INTO action_stops VALUES(?,?,?)",
                                (workspace, run_id, int(time.time())))
            if result.rowcount:
                self._event(db, workspace, "run_stopped", run_id=run_id)
            return dict(db.execute("SELECT run_id, stopped_at FROM action_stops WHERE workspace=? AND run_id=?",
                                   (workspace, run_id)).fetchone())

    def issue(self, workspace, grant_id, agent, run_id, tool, binding, expires_at, max_calls, units_per_call=1, *, require_budget=False):
        with self._transaction(workspace, "issue") as db:
            for value in (grant_id, agent, run_id):
                _id(value)
            _tool(tool)
            _binding(binding)
            _positive(expires_at)
            _positive(max_calls)
            if _positive(units_per_call) > 1_000_000:
                raise Denied("invalid_input")
            self._check_run(db, workspace, run_id, units=units_per_call, require_budget=require_budget)
            row = db.execute(
                "SELECT * FROM action_grants WHERE workspace=? AND grant_id=?", (workspace, grant_id)
            ).fetchone()
            if row:
                if tuple(row[k] for k in ("agent", "run_id", "tool", "binding", "expires_at", "max_calls", "units_per_call")) != (
                    agent, run_id, tool, binding, expires_at, max_calls, units_per_call
                ):
                    raise Denied("grant_conflict")
                return self._public_grant(row)
            now = int(time.time())
            if expires_at <= now:
                raise Denied("grant_expired")
            db.execute(
                "INSERT INTO action_grants(workspace,grant_id,agent,run_id,tool,binding,expires_at,max_calls,created_at,units_per_call) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (workspace, grant_id, agent, run_id, tool, binding, expires_at, max_calls, now, units_per_call),
            )
            self._event(db, workspace, "grant_issued", grant_id=grant_id)
            return self._public_grant(db.execute(
                "SELECT * FROM action_grants WHERE workspace=? AND grant_id=?", (workspace, grant_id)
            ).fetchone())

    @staticmethod
    def _public_grant(row):
        return {key: row[key] for key in row.keys() if key != "binding"}

    @staticmethod
    def _receipt(row, fresh):
        return {"operation_id": row["operation_id"], "status": row["status"], "fresh": fresh}

    @staticmethod
    def _generation(db, workspace, run_id):
        return db.execute("""SELECT coalesce(sum(calls),0) FROM action_totals
                             WHERE workspace=? AND run_id=? AND effect IN ('private_read','legacy')""",
                          (workspace, run_id)).fetchone()[0]

    def approve(self, workspace, grant_id, agent, run_id, tool, binding, generation, used_calls):
        """Authorize the next external reservation at one precise private-read generation."""
        with self._transaction(workspace, "approve") as db:
            self._check_run(db, workspace, run_id)
            grant = db.execute("SELECT * FROM action_grants WHERE workspace=? AND grant_id=?",
                               (workspace, grant_id)).fetchone()
            now = int(time.time())
            if (not grant or grant["revoked"] or grant["expires_at"] <= now
                    or grant["used_calls"] >= grant["max_calls"]
                    or (grant["agent"], grant["run_id"], grant["tool"], grant["binding"], grant["used_calls"])
                    != (agent, run_id, tool, binding, used_calls)
                    or generation < 1 or self._generation(db, workspace, run_id) != generation):
                raise Denied("review_scope_mismatch")
            cursor = (workspace, grant_id, generation, used_calls)
            prior = db.execute("""SELECT approved_until FROM action_reviews
                                  WHERE workspace=? AND grant_id=? AND generation=? AND used_calls=?""", cursor).fetchone()
            if prior:
                if prior[0] <= now:
                    raise Denied("review_expired")
                return {"approved_until": prior[0]}
            expires = min(now + 300, grant["expires_at"])
            db.execute("INSERT INTO action_reviews VALUES(?,?,?,?,?)", (*cursor, expires))
            self._event(db, workspace, "egress_approved", grant_id=grant_id)
            return {"approved_until": expires}

    def reserve(self, workspace, agent, run_id, grant_id, request_id, tool, binding, *, effect="external"):

        with self._transaction(workspace, "reserve") as db:
            for value in (agent, run_id, grant_id, request_id):
                _id(value)
            _tool(tool)
            _binding(binding)
            grant = db.execute(
                "SELECT * FROM action_grants WHERE workspace=? AND grant_id=?", (workspace, grant_id)
            ).fetchone()
            if not grant:
                raise Denied("grant_not_found")
            if (grant["agent"], grant["run_id"], grant["tool"], grant["binding"]) != (
                agent, run_id, tool, binding
            ):
                raise Denied("grant_mismatch")
            previous = db.execute(
                "SELECT * FROM action_operations WHERE workspace=? AND agent=? AND request_id=?",
                (workspace, agent, request_id),
            ).fetchone()
            if previous:
                if previous["run_id"] != run_id or previous["grant_id"] != grant_id:
                    raise Denied("request_conflict")
                return self._receipt(previous, False)
            now = int(time.time())
            if grant["revoked"]:
                raise Denied("grant_revoked")
            if now >= grant["expires_at"]:
                raise Denied("grant_expired")
            if grant["used_calls"] >= grant["max_calls"]:
                raise Denied("call_limit")
            if effect not in EFFECTS:
                raise Denied("invalid_input")
            self._check_run(db, workspace, run_id, effect, grant["units_per_call"])
            if effect in ("write", "external") and db.execute(
                """SELECT 1 FROM action_operations WHERE workspace=? AND grant_id=?
                   AND status IN ('pending','unknown') LIMIT 1""", (workspace, grant_id)
            ).fetchone():
                raise Denied("unresolved_action")
            if effect == "external":
                generation = self._generation(db, workspace, run_id)
                if generation:
                    # Advancing used_calls atomically consumes the approval, even on timeout.
                    approval = db.execute("""SELECT 1 FROM action_reviews WHERE workspace=? AND grant_id=?
                                             AND generation=? AND used_calls=? AND approved_until>?""",
                                          (workspace, grant_id, generation, grant["used_calls"], now)).fetchone()
                    if not approval:
                        raise Denied("private_run")
            operation_id = secrets.token_hex(24)
            db.execute(
                "INSERT INTO action_operations(operation_id,workspace,agent,run_id,grant_id,request_id,status,created_at,effect,units) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (operation_id, workspace, agent, run_id, grant_id, request_id, "pending", now, effect, grant["units_per_call"]),
            )
            db.execute(
                "UPDATE action_grants SET used_calls=used_calls+1 WHERE workspace=? AND grant_id=?",
                (workspace, grant_id),
            )
            self._event(db, workspace, "reserved", grant_id=grant_id, operation_id=operation_id)
            return {"operation_id": operation_id, "status": "pending", "fresh": True}

    def check_receipt_scope(self, workspace, operation_id, tool, binding):
        with self._transaction(workspace, "reconcile") as db:
            row = db.execute("""SELECT o.status, g.tool, g.binding FROM action_operations o
                                JOIN action_grants g ON g.grant_id=o.grant_id AND g.workspace=o.workspace
                                WHERE o.workspace=? AND o.operation_id=?""", (workspace, operation_id)).fetchone()
            if not row or (row["tool"], row["binding"]) != (tool, binding):
                raise Denied("receipt_scope_mismatch")
            return row["status"]

    def finish(self, workspace, operation_id, status):
        with self._transaction(workspace, "finish") as db:
            _id(operation_id)
            if status not in ("completed", "unknown"):
                raise Denied("invalid_input")
            row = db.execute(
                "SELECT * FROM action_operations WHERE workspace=? AND operation_id=?", (workspace, operation_id)
            ).fetchone()
            if not row:
                raise Denied("operation_not_found")
            # A verified receipt may arrive while the original dispatch still waits.
            # A late timeout adds no information to a confirmed outcome.
            if row["status"] in (status, "completed"):
                return self._receipt(row, False)
            db.execute("UPDATE action_operations SET status=? WHERE workspace=? AND operation_id=?",
                       (status, workspace, operation_id))
            self._event(db, workspace, status, grant_id=row["grant_id"], operation_id=operation_id)
            return {"operation_id": operation_id, "status": status, "fresh": False}

    def revoke(self, workspace, grant_id):
        with self._transaction(workspace, "revoke") as db:
            _id(grant_id)
            row = db.execute(
                "SELECT * FROM action_grants WHERE workspace=? AND grant_id=?", (workspace, grant_id)
            ).fetchone()
            if not row:
                raise Denied("grant_not_found")
            if not row["revoked"]:
                db.execute("UPDATE action_grants SET revoked=1 WHERE workspace=? AND grant_id=?", (workspace, grant_id))
                self._event(db, workspace, "grant_revoked", grant_id=grant_id)
            result = self._public_grant(row)
            result["revoked"] = 1
            return result

    def overview(self, workspace):
        _id(workspace)
        with self._connection() as db:
            db.execute("BEGIN")
            try:
                grants = [self._public_grant(row) for row in db.execute(
                    """WITH history AS (
                         SELECT run_id, sum(calls) AS generation FROM action_totals
                         WHERE workspace=? AND effect IN ('private_read','legacy') GROUP BY run_id
                       )
                       SELECT g.*, coalesce(h.generation,0) AS generation, r.approved_until, s.stopped_at
                       FROM action_grants g LEFT JOIN history h ON g.run_id=h.run_id
                       LEFT JOIN action_stops s ON s.workspace=g.workspace AND s.run_id=g.run_id
                       LEFT JOIN action_reviews r ON r.workspace=g.workspace AND r.grant_id=g.grant_id
                         AND r.generation=h.generation AND r.used_calls=g.used_calls
                         AND s.stopped_at IS NULL AND g.revoked=0 AND r.approved_until>?
                       WHERE g.workspace=? ORDER BY g.created_at DESC,g.rowid DESC""",
                    (workspace, int(time.time()), workspace)
                )]
                events = [dict(row) for row in db.execute(
                    "SELECT * FROM action_events WHERE workspace=? ORDER BY seq DESC LIMIT 100", (workspace,)
                )]
                unresolved = [dict(row) for row in db.execute(
                    "SELECT * FROM action_operations WHERE workspace=? AND status IN ('pending','unknown') ORDER BY created_at DESC,rowid DESC",
                    (workspace,),
                )]
                return {"grants": grants, "events": events, "unresolved": unresolved}
            finally:
                db.rollback()
