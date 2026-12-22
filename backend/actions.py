"""Transactional, workspace-scoped authorization for bounded tool actions."""
from contextlib import contextmanager
import fcntl
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import sqlite3
import threading
import time
import weakref

from backend.ledger import Denied
from backend.merkle import build_inclusion_proof, build_merkle_root

_ID = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")
_COMPARTMENT = re.compile(r"[a-z0-9_-]{1,32}\Z")
_TOOL = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*\Z")
WRITER_WAIT_SECONDS = 30
WRITER_EPOCH = 2
MAX_CHILDREN = 128
EFFECTS = ("read", "private_read", "write", "external")
_BINDING = re.compile(r"[0-9a-f]{64}\Z")
_CONSTRAINT_OPS = frozenset({"eq", "in", "prefix", "suffix", "domain", "lte", "gte", "max_len", "not_contains"})


def _normalize_compartments(compartments):
    if compartments is None:
        return None
    if (type(compartments) is not list or not compartments or len(compartments) > 16
            or any(type(c) is not str or not _COMPARTMENT.fullmatch(c) for c in compartments)):
        raise Denied("invalid_compartments")
    return sorted(set(compartments))


def _validate_schema_hash(value):
    if value is None:
        return None
    if type(value) is not str or not _BINDING.fullmatch(value):
        raise Denied("invalid_schema_hash")
    return value


def _validate_arg_constraints(constraints):
    if constraints is None:
        return None
    if type(constraints) is not dict or not constraints:
        raise Denied("invalid_arg_constraints")
    for key, rules in constraints.items():
        if type(key) is not str or not key or type(rules) is not dict or not rules:
            raise Denied("invalid_arg_constraints")
        for op, expected in rules.items():
            if op not in _CONSTRAINT_OPS:
                raise Denied("invalid_arg_constraints")
            if op == "eq":
                if type(expected) not in (str, int, bool, type(None)):
                    raise Denied("invalid_arg_constraints")
            elif op == "in":
                if type(expected) is not list or not expected:
                    raise Denied("invalid_arg_constraints")
            elif op in ("prefix", "suffix", "domain", "not_contains"):
                if type(expected) is not str or not expected:
                    raise Denied("invalid_arg_constraints")
            elif op in ("lte", "gte"):
                if type(expected) is not int:
                    raise Denied("invalid_arg_constraints")
            elif op == "max_len":
                if type(expected) is not int or expected < 0:
                    raise Denied("invalid_arg_constraints")
    return json.dumps(constraints, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _match_domain(value, domain):
    if type(value) is not str or not value:
        return False
    lower = value.lower()
    dom = domain.lower()
    if "@" in lower:
        if lower.count("@") != 1:
            return False
        local, host = lower.split("@", 1)
        if not local or not host:
            return False
        return host == dom or host.endswith("." + dom)
    return lower == dom or lower.endswith("." + dom)


def _finite_float(value, name="invalid_risk_input"):
    if type(value) not in (int, float) or not math.isfinite(float(value)):
        raise Denied(name)
    return float(value)


def _audit_hash(prev_hash, workspace, event, reason, grant_id, operation_id, timestamp, policy_epoch, rule_ids, gate_decision):
    payload = json.dumps(
        [prev_hash, workspace, event, reason, grant_id, operation_id, timestamp, policy_epoch, rule_ids, gate_decision],
        ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode()
    return hashlib.sha256(payload).hexdigest()


def _checkpoint_mac(key_bytes, workspace, seq, entry_hash):
    payload = json.dumps([workspace, seq, entry_hash], ensure_ascii=False, separators=(",", ":")).encode()
    return hmac.new(key_bytes, payload, hashlib.sha256).hexdigest()


def _spectral_radius(matrix):
    if type(matrix) is not list or not (1 <= len(matrix) <= 16):
        raise Denied("invalid_matrix")
    n = len(matrix)
    mat = []
    for row in matrix:
        if type(row) is not list or len(row) != n:
            raise Denied("invalid_matrix")
        parsed = []
        for val in row:
            fv = _finite_float(val, "invalid_matrix")
            if fv < 0.0:
                raise Denied("invalid_matrix")
            parsed.append(fv)
        mat.append(parsed)
    v = [1.0 / n] * n
    radius = 0.0
    for _ in range(128):
        w = [sum(mat[i][j] * v[j] for j in range(n)) for i in range(n)]
        norm = sum(abs(x) for x in w)
        if norm <= 1e-18:
            return 0.0
        radius = norm
        v = [x / norm for x in w]
    # Rayleigh quotient approximation for dominant eigenvalue
    w = [sum(mat[i][j] * v[j] for j in range(n)) for i in range(n)]
    denom = sum(x * x for x in v)
    if denom <= 1e-18:
        return radius
    return sum(w[i] * v[i] for i in range(n)) / denom


def _compute_attenuation(wealth, tau0, gamma, fatigue):
    w = _finite_float(wealth)
    t0 = _finite_float(tau0)
    g = _finite_float(gamma)
    f = _finite_float(fatigue)
    if w < 0.0 or t0 < 1.0 or not (0.0 < g <= 10.0) or not (0.0 <= f <= 0.99):
        raise Denied("invalid_risk_input")
    wealth_factor = min(1.0, (t0 / max(w, t0)) ** g)
    att = wealth_factor * (1.0 - f)
    return max(0.0, min(1.0, att))


def _compute_grant_bits(arg_constraints, explicit_bits=None):
    if explicit_bits is not None:
        b = _finite_float(explicit_bits, "invalid_risk_input")
        if b < 0.0 or b > 1024.0:
            raise Denied("invalid_risk_input")
        return b
    if not arg_constraints:
        return 0.0
    total = 0.0
    for rules in arg_constraints.values():
        if "eq" in rules:
            continue
        if "in" in rules:
            m = len(rules["in"])
            if m > 1:
                total += math.log2(m)
        elif "gte" in rules and "lte" in rules:
            span = rules["lte"] - rules["gte"] + 1
            if span > 1:
                total += math.log2(span)
    return total


def _check_arg_constraints(constraints, arguments):
    if constraints is None:
        return
    if type(arguments) is not dict:
        raise Denied("arg_constraint_failed")
    for key, rules in constraints.items():
        if key not in arguments:
            raise Denied("arg_constraint_failed")
        val = arguments[key]
        for op, expected in rules.items():
            if op == "eq":
                if type(val) is not type(expected) or val != expected:
                    raise Denied("arg_constraint_failed")
            elif op == "in":
                if not any(type(val) is type(item) and val == item for item in expected):
                    raise Denied("arg_constraint_failed")
            elif op == "prefix":
                if type(val) is not str or not val.startswith(expected):
                    raise Denied("arg_constraint_failed")
            elif op == "suffix":
                if type(val) is not str or not val.endswith(expected):
                    raise Denied("arg_constraint_failed")
            elif op == "domain":
                if not _match_domain(val, expected):
                    raise Denied("arg_constraint_failed")
            elif op == "lte":
                if type(val) is not int or val > expected:
                    raise Denied("arg_constraint_failed")
            elif op == "gte":
                if type(val) is not int or val < expected:
                    raise Denied("arg_constraint_failed")
            elif op == "max_len":
                if type(val) not in (str, list, dict) or len(val) > expected:
                    raise Denied("arg_constraint_failed")
            elif op == "not_contains":
                if type(val) is not str or expected in val:
                    raise Denied("arg_constraint_failed")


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
CREATE TABLE IF NOT EXISTS action_policy (
 name TEXT PRIMARY KEY NOT NULL
);
CREATE TABLE IF NOT EXISTS action_policy_keys (
 name TEXT PRIMARY KEY NOT NULL,
 key_hex TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS action_audit_checkpoints (
 workspace TEXT PRIMARY KEY NOT NULL,
 seq INTEGER NOT NULL,
 entry_hash TEXT NOT NULL,
 checkpoint_mac TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS policy_epochs (
 workspace TEXT PRIMARY KEY NOT NULL,
 epoch INTEGER NOT NULL DEFAULT 1,
 updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS policy_rules (
 workspace TEXT NOT NULL, rule_id TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('active','quarantined','revoked')),
 policy_epoch INTEGER NOT NULL,
 supersedes_rule_id TEXT, derived_from_rule_id TEXT,
 incident_id TEXT NOT NULL, source_doc TEXT NOT NULL,
 approver TEXT NOT NULL, session_id TEXT NOT NULL,
 payload_json TEXT NOT NULL, signature TEXT NOT NULL,
 created_at INTEGER NOT NULL,
 PRIMARY KEY(workspace, rule_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_successor_per_rule
 ON policy_rules(workspace, supersedes_rule_id) WHERE supersedes_rule_id IS NOT NULL;
CREATE TABLE IF NOT EXISTS policy_incident_claims (
 claim_id TEXT PRIMARY KEY,
 workspace TEXT NOT NULL, rule_id TEXT NOT NULL,
 incident_id TEXT NOT NULL, source_doc TEXT NOT NULL,
 approver TEXT NOT NULL, session_id TEXT NOT NULL,
 created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS policy_claims_incident
 ON policy_incident_claims(workspace, incident_id);
CREATE TABLE IF NOT EXISTS action_compartment_taint (
 workspace TEXT NOT NULL,
 run_id TEXT NOT NULL,
 compartment TEXT NOT NULL,
 calls INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(workspace, run_id, compartment)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS action_risk_state (
 workspace TEXT NOT NULL,
 run_id TEXT NOT NULL,
 wealth REAL NOT NULL DEFAULT 1.0,
 tau0 REAL NOT NULL DEFAULT 20.0,
 gamma REAL NOT NULL DEFAULT 1.0,
 fatigue REAL NOT NULL DEFAULT 0.0,
 updated_at INTEGER NOT NULL,
 mode TEXT NOT NULL DEFAULT 'power_law',
 re_low REAL NOT NULL DEFAULT 4.0,
 re_high REAL NOT NULL DEFAULT 12.0,
 in_boundary INTEGER NOT NULL DEFAULT 0,
 step_count INTEGER NOT NULL DEFAULT 0,
 score_sum REAL NOT NULL DEFAULT 0.0,
 score_sq_sum REAL NOT NULL DEFAULT 0.0,
 max_bits REAL,
 bits_used REAL NOT NULL DEFAULT 0.0,
 PRIMARY KEY(workspace, run_id)
);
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


def _ensure_trigger(db, name, definition):
    """Install or repair a static internal definition, preserving a matching schema."""
    row = db.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?", (name,)).fetchone()
    if row is None or row[0] != definition:
        db.execute(f"DROP TRIGGER IF EXISTS {name}")
        db.execute(definition)


def _encode_units(vector, effect, units):
    if (type(vector) is not dict or len(vector) < 2 or not vector.keys() <= set(EFFECTS)
            or effect != ("external" if "external" in vector else "write")
            or vector.get(effect) != units
            or any(type(n) is not int or not 1 <= n <= 1_000_000 for n in vector.values())):
        raise Denied("invalid_unit_count")
    return json.dumps(vector, sort_keys=True, separators=(",", ":"))


def _install_vectors(db):
    # Fail at startup on SQLite builds missing JSON support, before accepting traffic.
    db.execute("SELECT key FROM json_each('{}')").fetchall()
    for table in ("action_grants", "action_operations"):
        if "effect_units" not in {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}:
            db.execute(f"ALTER TABLE {table} ADD COLUMN effect_units TEXT")
        db.execute(f"""CREATE INDEX IF NOT EXISTS compound_{table} ON {table}(workspace,run_id)
                       WHERE effect_units IS NOT NULL""")
    for g in db.execute("""SELECT effect_units,intent_effect,units_per_call,intent_id
                           FROM action_grants WHERE effect_units IS NOT NULL"""):
        try:
            if (_encode_units(json.loads(g[0]), g[1], g[2]) != g[0] or g[3] is None):
                raise Denied("invalid_unit_count")
        except (ValueError, RecursionError, Denied):
            raise sqlite3.DatabaseError("inconsistent effect units") from None


def _verify_totals(db):
    """Install once on upgrade, then independently recompute and reject drift."""
    summary = """SELECT workspace,run_id,effect,count(*) AS calls,sum(units) AS units
                 FROM action_operations GROUP BY workspace,run_id,effect"""
    if db.execute("SELECT 1 FROM action_operations WHERE effect_units IS NOT NULL LIMIT 1").fetchone():
        # Reduce the indexed primary history before combining with secondary charges.
        summary = f"""SELECT workspace,run_id,effect,sum(calls) AS calls,sum(units) AS units
                      FROM ({summary} UNION ALL
                            SELECT o.workspace,o.run_id,j.key,1,j.value
                            FROM action_operations o, json_each(o.effect_units) j
                            WHERE o.effect_units IS NOT NULL AND j.key!=o.effect)
                      GROUP BY workspace,run_id,effect"""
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
    _ensure_trigger(db, "count_action_reservation",
                    """CREATE TRIGGER count_action_reservation AFTER INSERT ON action_operations
                  BEGIN
                    INSERT INTO action_totals VALUES(NEW.workspace,NEW.run_id,NEW.effect,1,NEW.units)
                    ON CONFLICT(workspace,run_id,effect) DO UPDATE
                    SET calls=calls+1,units=units+NEW.units;
                  END""")


    _ensure_trigger(db, "count_secondary_effects",
                    """CREATE TRIGGER count_secondary_effects AFTER INSERT ON action_operations
                  WHEN NEW.effect_units IS NOT NULL
                  BEGIN
                    INSERT INTO action_totals
                    SELECT NEW.workspace,NEW.run_id,key,1,value FROM json_each(NEW.effect_units)
                    WHERE key!=NEW.effect
                    ON CONFLICT(workspace,run_id,effect) DO UPDATE
                    SET calls=calls+1,units=units+excluded.units;
                  END""")


def _install_delegation(db):
    # A17 rows have no parent. Migration cannot join previously independent histories.
    for table in ("action_budgets", "action_events"):
        if "parent_run_id" not in {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}:
            db.execute(f"ALTER TABLE {table} ADD COLUMN parent_run_id TEXT")
    db.execute("""CREATE INDEX IF NOT EXISTS action_children
                  ON action_budgets(workspace,parent_run_id,run_id)""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS action_budget_creation
                  ON action_events(workspace,run_id) WHERE event='run_created'""")
    # The append-only creation event independently records the original parent.
    invalid = db.execute("""
        SELECT 1 FROM action_budgets b
        LEFT JOIN action_events e ON e.workspace=b.workspace AND e.run_id=b.run_id AND e.event='run_created'
        LEFT JOIN action_budgets p ON p.workspace=b.workspace AND p.run_id=b.parent_run_id
        WHERE e.seq IS NULL OR b.parent_run_id IS NOT e.parent_run_id
          OR (b.parent_run_id IS NOT NULL AND (
              p.run_id IS NULL OR p.parent_run_id IS NOT NULL OR b.run_id=b.parent_run_id
              OR b.read>p.read OR b.private_read>p.private_read OR b.write>p.write OR b.external>p.external))
        UNION ALL
        SELECT 1 FROM action_events e LEFT JOIN action_budgets b
          ON b.workspace=e.workspace AND b.run_id=e.run_id
        WHERE e.event='run_created' AND b.run_id IS NULL
        UNION ALL
        SELECT 1 FROM action_budgets WHERE parent_run_id IS NOT NULL
          GROUP BY workspace,parent_run_id HAVING count(*)>?
        LIMIT 1
    """, (MAX_CHILDREN,)).fetchone()
    # Local totals have already been independently checked against the operation log.
    over = db.execute("""
        SELECT 1 FROM action_totals t
        JOIN action_budgets b ON b.workspace=t.workspace AND b.run_id=t.run_id
        JOIN action_budgets p ON p.workspace=b.workspace AND p.run_id=coalesce(b.parent_run_id,b.run_id)
        GROUP BY p.workspace,p.run_id,t.effect
        HAVING sum(t.units)>CASE t.effect WHEN 'read' THEN p.read WHEN 'private_read' THEN p.private_read
                               WHEN 'write' THEN p.write WHEN 'external' THEN p.external ELSE 0 END
        LIMIT 1
    """).fetchone()
    if invalid or over:
        raise sqlite3.DatabaseError("inconsistent delegated budget")


# One indexed lookup per member, independently of the number of historical operations.
_FAMILY = """SELECT ? UNION ALL SELECT run_id FROM action_budgets
             WHERE workspace=? AND parent_run_id=?"""


def _install_writer_fence(db):
    """Old binaries omit writer_epoch. Keep the column nullable for historical rows only."""
    for table in ("action_operations", "action_events"):
        if "writer_epoch" not in {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}:
            db.execute(f"ALTER TABLE {table} ADD COLUMN writer_epoch INTEGER")
        # A20–A23 can reinstall the epoch-2 guard. An independent guard survives that repair.
        if "effect_epoch" not in {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}:
            db.execute(f"ALTER TABLE {table} ADD COLUMN effect_epoch INTEGER")
        _ensure_trigger(db, f"effects_{table}_v1",
                        f"""CREATE TRIGGER effects_{table}_v1 BEFORE INSERT ON {table}
                      WHEN NEW.effect_epoch IS NOT 1
                      BEGIN
                        SELECT RAISE(ABORT, 'obsolete_writer');
                      END""")
        if "policy_fence" not in {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}:
            db.execute(f"ALTER TABLE {table} ADD COLUMN policy_fence INTEGER")
        _ensure_trigger(db, f"policy_fence_{table}_v1",
                        f"""CREATE TRIGGER policy_fence_{table}_v1 BEFORE INSERT ON {table}
                      WHEN NEW.policy_fence IS NOT 1
                      BEGIN
                        SELECT RAISE(ABORT, 'obsolete_writer');
                      END""")
        if "seal_fence" not in {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}:
            db.execute(f"ALTER TABLE {table} ADD COLUMN seal_fence INTEGER")
        _ensure_trigger(db, f"seal_fence_{table}_v1",
                        f"""CREATE TRIGGER seal_fence_{table}_v1 BEFORE INSERT ON {table}
                      WHEN NEW.seal_fence IS NOT 1
                      BEGIN
                        SELECT RAISE(ABORT, 'obsolete_writer');
                      END""")
        if "carl_fence" not in {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}:
            db.execute(f"ALTER TABLE {table} ADD COLUMN carl_fence INTEGER")
        _ensure_trigger(db, f"carl_fence_{table}_v1",
                        f"""CREATE TRIGGER carl_fence_{table}_v1 BEFORE INSERT ON {table}
                      WHEN NEW.carl_fence IS NOT 1
                      BEGIN
                        SELECT RAISE(ABORT, 'obsolete_writer');
                      END""")
        if "a28_fence" not in {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}:
            db.execute(f"ALTER TABLE {table} ADD COLUMN a28_fence INTEGER")
        _ensure_trigger(db, f"a28_fence_{table}_v1",
                        f"""CREATE TRIGGER a28_fence_{table}_v1 BEFORE INSERT ON {table}
                      WHEN NEW.a28_fence IS NOT 1
                      BEGIN
                        SELECT RAISE(ABORT, 'obsolete_writer');
                      END""")
        if "a29_fence" not in {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}:
            db.execute(f"ALTER TABLE {table} ADD COLUMN a29_fence INTEGER")
        _ensure_trigger(db, f"a29_fence_{table}_v1",
                        f"""CREATE TRIGGER a29_fence_{table}_v1 BEFORE INSERT ON {table}
                      WHEN NEW.a29_fence IS NOT 1
                      BEGIN
                        SELECT RAISE(ABORT, 'obsolete_writer');
                      END""")
        if "a30_fence" not in {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}:
            db.execute(f"ALTER TABLE {table} ADD COLUMN a30_fence INTEGER")
        _ensure_trigger(db, f"a30_fence_{table}_v1",
                        f"""CREATE TRIGGER a30_fence_{table}_v1 BEFORE INSERT ON {table}
                      WHEN NEW.a30_fence IS NOT 1
                      BEGIN
                        SELECT RAISE(ABORT, 'obsolete_writer');
                      END""")
        # A17/A18 refresh the totals trigger at startup. These guards use separate names.
        # Retain the guard name so A19's CREATE IF NOT EXISTS cannot replace the new policy.
        _ensure_trigger(db, f"fence_{table}_v1",
                        f"""CREATE TRIGGER fence_{table}_v1 BEFORE INSERT ON {table}
                      WHEN NEW.writer_epoch IS NOT {WRITER_EPOCH}
                      BEGIN
                        SELECT RAISE(ABORT, 'obsolete_writer');
                      END""")


def _install_intents(db):
    for table in ("action_grants", "action_operations"):
        if "intent_id" not in {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}:
            db.execute(f"ALTER TABLE {table} ADD COLUMN intent_id TEXT")
    if "intent_effect" not in {r["name"] for r in db.execute("PRAGMA table_info(action_grants)")}:
        db.execute("ALTER TABLE action_grants ADD COLUMN intent_effect TEXT")
    db.execute("""CREATE INDEX IF NOT EXISTS intent_grants ON action_grants(workspace,intent_id)
                  WHERE intent_id IS NOT NULL""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS one_operation_per_intent
                  ON action_operations(workspace,intent_id) WHERE intent_id IS NOT NULL""")
    mismatch = db.execute("""
        SELECT 1 FROM action_grants WHERE intent_id IS NOT NULL
        GROUP BY workspace,intent_id
        HAVING min(max_calls)!=1 OR max(max_calls)!=1 OR min(units_per_call)!=max(units_per_call)
            OR min(coalesce(effect_units,''))!=max(coalesce(effect_units,''))
            OR min(tool)!=max(tool) OR min(binding)!=max(binding)
            OR min(intent_effect)!=max(intent_effect) OR count(intent_effect)!=count(*)
            OR min(intent_effect) NOT IN ('external','write')
        UNION ALL
        SELECT 1 FROM action_grants WHERE intent_id IS NULL AND intent_effect IS NOT NULL
        LIMIT 1
    """).fetchone()
    if mismatch:
        raise sqlite3.DatabaseError("inconsistent action intent")


def _verify_grants_and_operations(db):
    # Count by indexed grant key rather than materializing all operation and budget joins.
    mismatch = db.execute("""
        SELECT 1 FROM action_grants g
        WHERE g.used_calls > g.max_calls
           OR g.used_calls != (SELECT count(*) FROM action_operations o
                               WHERE o.workspace=g.workspace AND o.grant_id=g.grant_id)
           OR typeof(g.units_per_call)!='integer' OR g.units_per_call NOT BETWEEN 1 AND 1000000
           OR ((g.units_per_call!=1 OR g.effect_units IS NOT NULL) AND NOT EXISTS (
                SELECT 1 FROM action_budgets b WHERE b.workspace=g.workspace AND b.run_id=g.run_id))
        LIMIT 1
    """).fetchone()
    if mismatch:
        raise sqlite3.DatabaseError("inconsistent action ledger")
    # Check scope and the exact intent link during the same pass over operation history.
    invalid = db.execute("""
        SELECT o.intent_id IS NOT g.intent_id OR
               (g.intent_id IS NOT NULL AND o.effect!=g.intent_effect) AS bad_intent
        FROM action_operations o
        LEFT JOIN action_grants g ON o.workspace=g.workspace AND o.grant_id=g.grant_id
        WHERE g.grant_id IS NULL OR o.operation_id IS NULL
           OR o.effect_units IS NOT g.effect_units
           OR o.agent!=g.agent OR o.run_id!=g.run_id OR o.units!=g.units_per_call
           OR typeof(o.units)!='integer' OR o.effect NOT IN ('read','private_read','external','write','legacy')
           OR o.intent_id IS NOT g.intent_id OR (g.intent_id IS NOT NULL AND o.effect!=g.intent_effect)
        LIMIT 1
    """).fetchone()
    if invalid:
        raise sqlite3.DatabaseError("inconsistent action intent" if invalid["bad_intent"] else "inconsistent action ledger")


def _verify_budget_limits(db):
    # _verify_totals must first validate every counter from the log in this transaction.
    invalid = db.execute("""
        SELECT 1 FROM action_budgets b
        LEFT JOIN action_totals t ON t.workspace=b.workspace AND t.run_id=b.run_id
        WHERE min(b.read,b.private_read,b.write,b.external)<0
           OR max(b.read,b.private_read,b.write,b.external)>1000000
           OR t.effect='legacy'
           OR t.units>CASE t.effect WHEN 'read' THEN b.read WHEN 'private_read' THEN b.private_read
                                    WHEN 'write' THEN b.write WHEN 'external' THEN b.external ELSE 0 END
        LIMIT 1
    """).fetchone()
    if invalid:
        raise sqlite3.DatabaseError("inconsistent action ledger")


def _rule_signature(key_bytes, workspace, rule_id, supersedes_rule_id, derived_from_rule_id,
                    incident_id, source_doc, approver, session_id, payload_json, created_at):
    canonical = json.dumps(
        [workspace, rule_id, supersedes_rule_id, derived_from_rule_id,
         incident_id, source_doc, approver, session_id, payload_json, created_at],
        ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode()
    return hmac.new(key_bytes, canonical, hashlib.sha256).hexdigest()


def _install_policy_epochs(db, signing_key, key_ring=None):
    grant_cols = {r["name"] for r in db.execute("PRAGMA table_info(action_grants)")}
    rule_cols = {r["name"] for r in db.execute("PRAGMA table_info(policy_rules)")}
    if "key_id" not in rule_cols:
        db.execute("ALTER TABLE policy_rules ADD COLUMN key_id TEXT")
    if "policy_epoch" not in grant_cols:
        db.execute("ALTER TABLE action_grants ADD COLUMN policy_epoch INTEGER NOT NULL DEFAULT 1")
    if "rule_ids" not in grant_cols:
        db.execute("ALTER TABLE action_grants ADD COLUMN rule_ids TEXT")
    review_cols = {r["name"] for r in db.execute("PRAGMA table_info(action_reviews)")}
    if "policy_epoch" not in review_cols:
        db.execute("ALTER TABLE action_reviews ADD COLUMN policy_epoch INTEGER NOT NULL DEFAULT 1")
    event_cols = {r["name"] for r in db.execute("PRAGMA table_info(action_events)")}
    if "policy_epoch" not in event_cols:
        db.execute("ALTER TABLE action_events ADD COLUMN policy_epoch INTEGER")
    if "rule_ids" not in event_cols:
        db.execute("ALTER TABLE action_events ADD COLUMN rule_ids TEXT")
    if "gate_decision" not in event_cols:
        db.execute("ALTER TABLE action_events ADD COLUMN gate_decision TEXT")
    if "compartments" not in grant_cols:
        db.execute("ALTER TABLE action_grants ADD COLUMN compartments TEXT")
    if "schema_hash" not in grant_cols:
        db.execute("ALTER TABLE action_grants ADD COLUMN schema_hash TEXT")
    if "arg_constraints" not in grant_cols:
        db.execute("ALTER TABLE action_grants ADD COLUMN arg_constraints TEXT")
    if "bits_per_call" not in grant_cols:
        db.execute("ALTER TABLE action_grants ADD COLUMN bits_per_call REAL")
    if "proofread_stages" not in grant_cols:
        db.execute("ALTER TABLE action_grants ADD COLUMN proofread_stages INTEGER NOT NULL DEFAULT 0")
    if "proofread_progress" not in grant_cols:
        db.execute("ALTER TABLE action_grants ADD COLUMN proofread_progress INTEGER NOT NULL DEFAULT 0")
    if "prev_hash" not in event_cols:
        db.execute("ALTER TABLE action_events ADD COLUMN prev_hash TEXT")
    if "entry_hash" not in event_cols:
        db.execute("ALTER TABLE action_events ADD COLUMN entry_hash TEXT")
    # Verify incremental audit checkpoints (MAC + tail chain) when present; otherwise full scan & seed.
    workspaces = [r[0] for r in db.execute("SELECT DISTINCT workspace FROM action_events")]
    checkpoints = {
        r["workspace"]: r
        for r in db.execute("SELECT workspace, seq, entry_hash, checkpoint_mac FROM action_audit_checkpoints")
    }
    for ws in workspaces:
        cp = checkpoints.get(ws)
        if cp is not None:
            expected_mac = _checkpoint_mac(signing_key, ws, cp["seq"], cp["entry_hash"])
            if not hmac.compare_digest(expected_mac, cp["checkpoint_mac"]):
                raise sqlite3.DatabaseError("audit_chain_tampered")
            anchor = db.execute(
                "SELECT entry_hash FROM action_events WHERE workspace=? AND seq=?",
                (ws, cp["seq"]),
            ).fetchone()
            if anchor is None or anchor[0] != cp["entry_hash"]:
                raise sqlite3.DatabaseError("audit_chain_tampered")
            start_seq = cp["seq"]
            prev_hash = cp["entry_hash"]
        else:
            start_seq = 0
            prev_hash = "GENESIS"
        last_seq = start_seq
        for row in db.execute(
            """SELECT seq,event,reason,grant_id,operation_id,timestamp,policy_epoch,rule_ids,gate_decision,prev_hash,entry_hash
               FROM action_events WHERE workspace=? AND seq>? ORDER BY seq ASC""",
            (ws, start_seq),
        ):
            expected_entry = _audit_hash(
                prev_hash, ws, row["event"], row["reason"], row["grant_id"],
                row["operation_id"], row["timestamp"], row["policy_epoch"],
                row["rule_ids"], row["gate_decision"],
            )
            if row["prev_hash"] is None and row["entry_hash"] is None:
                db.execute("UPDATE action_events SET prev_hash=?, entry_hash=? WHERE seq=?",
                           (prev_hash, expected_entry, row["seq"]))
                prev_hash = expected_entry
            else:
                if row["prev_hash"] != prev_hash or row["entry_hash"] != expected_entry:
                    raise sqlite3.DatabaseError("audit_chain_tampered")
                prev_hash = row["entry_hash"]
            last_seq = row["seq"]
        if last_seq > start_seq:
            mac = _checkpoint_mac(signing_key, ws, last_seq, prev_hash)
            db.execute(
                """INSERT INTO action_audit_checkpoints(workspace,seq,entry_hash,checkpoint_mac)
                   VALUES(?,?,?,?)
                   ON CONFLICT(workspace) DO UPDATE SET seq=?, entry_hash=?, checkpoint_mac=?""",
                (ws, last_seq, prev_hash, mac, last_seq, prev_hash, mac),
            )
    risk_cols = {r["name"] for r in db.execute("PRAGMA table_info(action_risk_state)")}
    for col, spec in (
        ("mode", "TEXT NOT NULL DEFAULT 'power_law'"),
        ("re_low", "REAL NOT NULL DEFAULT 4.0"),
        ("re_high", "REAL NOT NULL DEFAULT 12.0"),
        ("in_boundary", "INTEGER NOT NULL DEFAULT 0"),
        ("step_count", "INTEGER NOT NULL DEFAULT 0"),
        ("score_sum", "REAL NOT NULL DEFAULT 0.0"),
        ("score_sq_sum", "REAL NOT NULL DEFAULT 0.0"),
        ("max_bits", "REAL"),
        ("bits_used", "REAL NOT NULL DEFAULT 0.0"),
    ):
        if col not in risk_cols:
            db.execute(f"ALTER TABLE action_risk_state ADD COLUMN {col} {spec}")
    # Fail-closed startup verification of epochs and rule signatures/lineage.
    bad_epoch = db.execute("SELECT 1 FROM policy_epochs WHERE typeof(epoch)!='integer' OR epoch<1 LIMIT 1").fetchone()
    if bad_epoch:
        raise sqlite3.DatabaseError("inconsistent policy epoch")
    rules = db.execute("SELECT * FROM policy_rules").fetchall()
    by_key = {}
    for row in rules:
        kid = row["key_id"]
        if kid is not None:
            if not key_ring or kid not in key_ring:
                raise sqlite3.DatabaseError("tampered policy rule signature")
            rule_key = key_ring[kid]
        else:
            rule_key = signing_key
        expected = _rule_signature(
            rule_key, row["workspace"], row["rule_id"],
            row["supersedes_rule_id"], row["derived_from_rule_id"],
            row["incident_id"], row["source_doc"], row["approver"],
            row["session_id"], row["payload_json"], row["created_at"],
        )
        if not hmac.compare_digest(expected, row["signature"]):
            raise sqlite3.DatabaseError("tampered policy rule signature")
        by_key[(row["workspace"], row["rule_id"])] = row
    for (ws, rid), row in by_key.items():
        for link in ("supersedes_rule_id", "derived_from_rule_id"):
            seen = {rid}
            cur = row[link]
            while cur is not None:
                if cur in seen or (ws, cur) not in by_key:
                    raise sqlite3.DatabaseError("inconsistent policy rule lineage")
                seen.add(cur)
                cur = by_key[(ws, cur)][link]


def _install_runtime_os(db):
    """Additive runtime-OS persistence tables. Never alters legacy tables or triggers."""
    db.executescript("""
        CREATE TABLE IF NOT EXISTS runtime_profiles (
            workspace TEXT NOT NULL,
            profile_id TEXT NOT NULL,
            name TEXT NOT NULL,
            mode TEXT NOT NULL,
            profile_json TEXT NOT NULL,
            model_version TEXT NOT NULL,
            updated_at INTEGER NOT NULL,
            PRIMARY KEY (workspace, profile_id)
        );
        CREATE TABLE IF NOT EXISTS runtime_profile_history (
            workspace TEXT NOT NULL,
            profile_id TEXT NOT NULL,
            model_version TEXT NOT NULL,
            profile_json TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            PRIMARY KEY (workspace, profile_id, model_version)
        );
        CREATE TABLE IF NOT EXISTS runtime_proposals (
            workspace TEXT NOT NULL,
            proposal_id TEXT NOT NULL,
            profile_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            summary TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            approved_by TEXT,
            approved_at INTEGER,
            PRIMARY KEY (workspace, proposal_id)
        );
        CREATE TABLE IF NOT EXISTS runtime_memories (
            workspace TEXT NOT NULL,
            memory_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            source_channel TEXT NOT NULL,
            content TEXT NOT NULL,
            policy_epoch INTEGER NOT NULL,
            provenance_hash TEXT NOT NULL,
            signature TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            promoted_by TEXT,
            promoted_at INTEGER,
            PRIMARY KEY (workspace, memory_id)
        );
        CREATE TABLE IF NOT EXISTS runtime_hard_negatives (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            workspace TEXT NOT NULL,
            profile_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            prompt_text TEXT NOT NULL,
            trigger_reason TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            consumed INTEGER NOT NULL DEFAULT 0
        );
    """)


def _close_owned(pid, db):
    if os.getpid() == pid:
        db.close()


class ActionLedger:
    def __init__(self, path, *, require_budget=False, require_intent=False, policy_signing_key=None, lock=False):
        self.require_budget = require_budget
        self.path = path
        self._pid = os.getpid()
        self._identity = None
        self._closed = False
        self._writer = threading.Lock()
        self._writer_db = None
        self._finalizer = None
        self._lock_fd = None
        self._policy_key = None
        self._key_ring = {}
        self._active_key_id = None
        if lock:
            lock_path = str(path) + ".lock"
            fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                os.close(fd)
                raise sqlite3.OperationalError("ledger_already_locked") from exc
            except BaseException:
                os.close(fd)
                raise
            self._lock_fd = fd
        try:
            self._init_db(require_intent=require_intent, policy_signing_key=policy_signing_key)
        except BaseException:
            self._release_lock()
            raise

    def _release_lock(self):
        fd = self._lock_fd
        if fd is not None:
            self._lock_fd = None
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)

    def _init_db(self, *, require_intent=False, policy_signing_key=None):
        with self._connection() as db:
            db.executescript(_SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            try:
                if os.environ.get("FB_POLICY_SIGNING_KEYS"):
                    try:
                        ring_cfg = json.loads(os.environ["FB_POLICY_SIGNING_KEYS"])
                        active = ring_cfg["active"]
                        keys_map = ring_cfg["keys"]
                        if type(active) is not str or type(keys_map) is not dict or active not in keys_map:
                            raise ValueError("invalid key ring")
                        self._key_ring = {k: v.encode() for k, v in keys_map.items()}
                        self._active_key_id = active
                        raw_key = self._key_ring[active]
                    except (ValueError, KeyError, TypeError, AttributeError) as exc:
                        raise sqlite3.DatabaseError("invalid policy signing keys") from exc
                elif policy_signing_key is not None:
                    raw_key = policy_signing_key if isinstance(policy_signing_key, bytes) else policy_signing_key.encode()
                elif os.environ.get("FB_POLICY_SIGNING_KEY"):
                    raw_key = os.environ["FB_POLICY_SIGNING_KEY"].encode()
                else:
                    existing_key = db.execute("SELECT key_hex FROM action_policy_keys WHERE name='default'").fetchone()
                    if existing_key:
                        raw_key = bytes.fromhex(existing_key[0])
                    else:
                        raw_key = secrets.token_bytes(32)
                        db.execute("INSERT INTO action_policy_keys VALUES('default', ?)", (raw_key.hex(),))
                self._policy_key = raw_key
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
                for table in ("action_grants", "action_operations"):
                    if "effect_units" not in {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}:
                        db.execute(f"ALTER TABLE {table} ADD COLUMN effect_units TEXT")
                _install_intents(db)
                _install_vectors(db)
                _verify_grants_and_operations(db)
                _verify_totals(db)
                _verify_budget_limits(db)
                _install_delegation(db)
                _install_policy_epochs(db, self._policy_key, self._key_ring)
                _install_writer_fence(db)
                _install_runtime_os(db)
                if require_intent:
                    db.execute("INSERT OR IGNORE INTO action_policy VALUES('require_intent')")
                db.commit()
            except BaseException:
                db.rollback()
                raise

        self._identity = self._file_identity()

    def _file_identity(self):
        try:
            stat = os.stat(self.path)
        except OSError as exc:
            raise sqlite3.OperationalError("action ledger file unavailable") from exc
        return stat.st_dev, stat.st_ino

    def _check_owner(self):
        if self._pid != os.getpid():
            raise sqlite3.OperationalError("action ledger belongs to another process")
        if self._closed:
            raise sqlite3.OperationalError("action ledger closed")
        if self._identity is not None and self._identity != self._file_identity():
            raise sqlite3.OperationalError("action ledger file replaced")

    def _discard_writer(self):
        if self._finalizer is not None:
            close = self._finalizer
            self._writer_db = self._finalizer = None
            close()

    def close(self):
        if self._pid != os.getpid():
            raise sqlite3.OperationalError("action ledger belongs to another process")
        with self._writer:
            self._closed = True
            self._discard_writer()
            self._release_lock()

    @contextmanager
    def _connection(self, timeout=WRITER_WAIT_SECONDS):
        # Snapshots never share a connection or transaction with the writer.
        self._check_owner()
        db = sqlite3.connect(self.path, timeout=timeout, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            self._check_owner()
            db.execute("PRAGMA synchronous=FULL")
            yield db
        finally:
            db.close()

    def _get_writer(self, timeout):
        self._check_owner()
        if self._writer_db is None:
            db = sqlite3.connect(self.path, timeout=timeout, isolation_level=None, check_same_thread=False)
            self._writer_db = db
            self._finalizer = weakref.finalize(self, _close_owned, self._pid, db)
            self._check_owner()
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA synchronous=FULL")
        else:
            db = self._writer_db
            db.execute(f"PRAGMA busy_timeout={int(timeout * 1000)}")
        return db

    @staticmethod
    def _event(db, workspace, event, reason=None, grant_id=None, operation_id=None, run_id=None, parent_run_id=None,
               policy_epoch=None, rule_ids=None, gate_decision=None):
        ts = int(time.time())
        prev_row = db.execute(
            "SELECT entry_hash FROM action_events WHERE workspace=? ORDER BY seq DESC LIMIT 1",
            (workspace,),
        ).fetchone()
        prev_hash = prev_row[0] if (prev_row and prev_row[0] is not None) else "GENESIS"
        entry_hash = _audit_hash(
            prev_hash, workspace, event, reason, grant_id, operation_id, ts,
            policy_epoch, rule_ids, gate_decision,
        )
        db.execute(
            "INSERT INTO action_events(workspace,event,reason,grant_id,operation_id,timestamp,run_id,parent_run_id,writer_epoch,effect_epoch,policy_fence,seal_fence,carl_fence,a28_fence,a29_fence,a30_fence,policy_epoch,rule_ids,gate_decision,prev_hash,entry_hash) VALUES(?,?,?,?,?,?,?,?,?,1,1,1,1,1,1,1,?,?,?,?,?)",
            (workspace, event, reason, grant_id, operation_id, ts, run_id, parent_run_id, WRITER_EPOCH,
             policy_epoch, rule_ids, gate_decision, prev_hash, entry_hash),
        )

    @contextmanager
    def _write_connection(self):
        # Serialize local contenders before opening SQLite. Other instances and processes
        # still coordinate through BEGIN IMMEDIATE. No handler call holds this lock.
        # Never try to acquire a lock inherited from another process.
        if self._pid != os.getpid():
            raise sqlite3.OperationalError("action ledger belongs to another process")
        deadline = time.monotonic() + WRITER_WAIT_SECONDS
        if not self._writer.acquire(timeout=WRITER_WAIT_SECONDS):
            raise sqlite3.OperationalError("local writer wait expired")
        try:
            remaining = max(0.0, deadline - time.monotonic())
            db = self._get_writer(remaining)
            yield db
            if db.in_transaction:
                raise sqlite3.OperationalError("unfinished action transaction")
        except Denied:
            # Normal denials commit the audit event before re-raising.
            if self._writer_db is not None and self._writer_db.in_transaction:
                self._discard_writer()
            raise
        except BaseException:
            # Closing rolls back any uncommitted work, including failed COMMIT or audit writes.
            self._discard_writer()
            raise
        finally:
            self._writer.release()

    @contextmanager
    def _transaction(self, workspace, action):
        _id(workspace)
        with self._write_connection() as db:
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
    def _budget(db, workspace, run_id):
        return db.execute("SELECT * FROM action_budgets WHERE workspace=? AND run_id=?",
                          (workspace, run_id)).fetchone()

    @staticmethod
    def _family_usage(db, workspace, root):
        return db.execute(f"""SELECT effect,sum(units) FROM action_totals
                              WHERE workspace=? AND run_id IN ({_FAMILY}) GROUP BY effect""",
                          (workspace, root, workspace, root))

    def _check_run(self, db, workspace, run_id, effect=None, units=1, *, require_budget=False):
        self._require_running(db, workspace, run_id)
        budget = self._budget(db, workspace, run_id)
        if budget is None:
            if self.require_budget or require_budget or units != 1:
                raise Denied("budget_required")
            return
        parent = budget["parent_run_id"]
        if parent is not None:
            self._require_running(db, workspace, parent)
            root = self._budget(db, workspace, parent)
            if not root or root["parent_run_id"] is not None:
                raise Denied("invalid_parent")
        else:
            root = budget
        if effect is None:
            return
        if parent is not None:
            local = db.execute("""SELECT units FROM action_totals
                                  WHERE workspace=? AND run_id=? AND effect=?""",
                               (workspace, run_id, effect)).fetchone()
            if (local[0] if local else 0) + units > budget[effect]:
                raise Denied("run_limit")
        total = db.execute(f"""SELECT coalesce(sum(units),0) FROM action_totals
                               WHERE workspace=? AND run_id IN ({_FAMILY}) AND effect=?""",
                           (workspace, root["run_id"], workspace, root["run_id"], effect)).fetchone()[0]
        if total + units > root[effect]:
            raise Denied("run_limit")
        risk = db.execute(
            "SELECT wealth,tau0,gamma,fatigue,mode,re_low,re_high,in_boundary FROM action_risk_state WHERE workspace=? AND run_id=?",
            (workspace, root["run_id"]),
        ).fetchone()
        if risk is not None:
            wealth, tau0, gamma, fatigue, mode, re_low, re_high, in_boundary = risk
            att = _compute_attenuation(wealth, tau0, gamma, fatigue)
            eff_cap = int(math.floor(root[effect] * att))
            if total + units > eff_cap:
                raise Denied("risk_attenuated_cap")
            if mode == "pohlhausen_bl_cbf":
                hard_cap = root[effect]
                headroom_frac = max(0.05, (hard_cap - total) / max(1.0, hard_cap))
                mu_eff = max(0.05, (1.0 - fatigue) * headroom_frac)
                re_val = math.log(max(1.0, wealth)) * max(1.0, units) / mu_eff
                new_in_boundary = in_boundary
                if re_val >= re_low:
                    new_in_boundary = 1
                elif re_val < 0.6 * re_low:
                    new_in_boundary = 0
                if new_in_boundary != in_boundary:
                    db.execute(
                        "UPDATE action_risk_state SET in_boundary=?, updated_at=? WHERE workspace=? AND run_id=?",
                        (new_in_boundary, int(time.time()), workspace, root["run_id"]),
                    )
                if new_in_boundary == 1 or re_val >= re_low:
                    eta = min(1.0, max(0.0, (re_val - re_low) / max(1e-6, re_high - re_low)))
                    psi = ((1.0 - eta) ** 3) * (1.0 + eta)
                    max_step = int(math.floor(psi * (hard_cap - total)))
                    if units > max_step:
                        raise Denied("cbf_step_barrier")

    def _risk_root(self, db, workspace, run_id):
        _id(run_id)
        budget = self._budget(db, workspace, run_id)
        if budget is None:
            raise Denied("budget_not_found")
        root_id = budget["parent_run_id"] or run_id
        root = budget if root_id == run_id else self._budget(db, workspace, root_id)
        if root is None:
            raise Denied("budget_not_found")
        return root

    def _risk_snapshot(self, db, workspace, run_id, root):
        row = db.execute(
            """SELECT wealth,tau0,gamma,fatigue,mode,re_low,re_high,in_boundary,step_count,max_bits,bits_used
               FROM action_risk_state WHERE workspace=? AND run_id=?""",
            (workspace, root["run_id"]),
        ).fetchone()
        if row:
            wealth, tau0, gamma, fatigue, mode, re_low, re_high, in_boundary, step_count, max_bits, bits_used = row
        else:
            wealth, tau0, gamma, fatigue, mode, re_low, re_high, in_boundary, step_count, max_bits, bits_used = (
                1.0, 20.0, 1.0, 0.0, "power_law", 4.0, 12.0, 0, 0, None, 0.0
            )
        att = _compute_attenuation(wealth, tau0, gamma, fatigue)
        hard_caps = {e: root[e] for e in EFFECTS}
        effective_caps = {e: int(math.floor(root[e] * att)) for e in EFFECTS}
        return {
            "run_id": run_id,
            "root_run_id": root["run_id"],
            "wealth": wealth,
            "tau0": tau0,
            "gamma": gamma,
            "fatigue": fatigue,
            "attenuation": att,
            "hard_caps": hard_caps,
            "effective_caps": effective_caps,
            "mode": mode,
            "re_low": re_low,
            "re_high": re_high,
            "in_boundary": bool(in_boundary),
            "step_count": step_count,
            "max_bits": max_bits,
            "bits_used": bits_used,
        }

    def set_risk_policy(self, workspace, run_id, *, tau0, gamma, mode="power_law", re_low=4.0, re_high=12.0):
        t0 = _finite_float(tau0)
        g = _finite_float(gamma)
        rl = _finite_float(re_low)
        rh = _finite_float(re_high)
        if t0 < 1.0 or not (0.0 < g <= 10.0) or mode not in ("power_law", "pohlhausen_bl_cbf") or not (0.0 < rl < rh):
            raise Denied("invalid_risk_input")
        with self._transaction(workspace, "risk_policy") as db:
            root = self._risk_root(db, workspace, run_id)
            now = int(time.time())
            db.execute(
                """INSERT INTO action_risk_state(workspace,run_id,wealth,tau0,gamma,fatigue,updated_at,mode,re_low,re_high)
                   VALUES(?,?,1.0,?,?,0.0,?,?,?,?)
                   ON CONFLICT(workspace,run_id) DO UPDATE SET tau0=?, gamma=?, mode=?, re_low=?, re_high=?, updated_at=?""",
                (workspace, root["run_id"], t0, g, now, mode, rl, rh, t0, g, mode, rl, rh, now),
            )
            snap = self._risk_snapshot(db, workspace, run_id, root)
            self._event(db, workspace, "risk_policy_updated", run_id=root["run_id"], gate_decision=f"mode={mode},att={snap['attenuation']:.6f}")
            return snap

    def record_risk_signal(self, workspace, run_id, *, score, mu0, bet=0.0, auto_bet=False):
        s = _finite_float(score)
        m = _finite_float(mu0)
        if not (0.0 <= s <= 1.0) or not (0.0 < m < 1.0):
            raise Denied("invalid_risk_input")
        with self._transaction(workspace, "risk_signal") as db:
            root = self._risk_root(db, workspace, run_id)
            now = int(time.time())
            row = db.execute(
                "SELECT wealth,step_count,score_sum,score_sq_sum FROM action_risk_state WHERE workspace=? AND run_id=?",
                (workspace, root["run_id"]),
            ).fetchone()
            old_wealth, step_count, score_sum, score_sq_sum = row if row else (1.0, 0, 0.0, 0.0)
            if auto_bet:
                # Strictly predictable Kelly-GRAPA bet computed from PRIOR observations only.
                if step_count > 0:
                    mu_hat = score_sum / step_count
                    var_hat = max(1e-4, score_sq_sum / step_count - mu_hat ** 2)
                else:
                    mu_hat = m
                    var_hat = 0.05
                raw_lam = (mu_hat - m) / (var_hat + (mu_hat - m) ** 2 + 1e-4)
                b = min(0.9 / max(m, 1.0 - m), max(0.0, raw_lam))
                factor = max(1e-6, 1.0 + b * (s - m))
            else:
                b = _finite_float(bet)
                if b < 0.0:
                    raise Denied("invalid_risk_input")
                factor = 1.0 + b * (s - m)
                if not math.isfinite(factor) or factor <= 0.0:
                    raise Denied("invalid_risk_input")
            new_wealth = max(1e-9, old_wealth * factor)
            if not math.isfinite(new_wealth):
                raise Denied("invalid_risk_input")
            db.execute(
                """INSERT INTO action_risk_state(workspace,run_id,wealth,tau0,gamma,fatigue,updated_at,step_count,score_sum,score_sq_sum)
                   VALUES(?,?,?,20.0,1.0,0.0,?,1,?,?)
                   ON CONFLICT(workspace,run_id) DO UPDATE SET wealth=?, updated_at=?,
                     step_count=step_count+1, score_sum=score_sum+?, score_sq_sum=score_sq_sum+?""",
                (workspace, root["run_id"], new_wealth, now, s, s * s, new_wealth, now, s, s * s),
            )
            if s > m:
                self._reset_proofread_family(db, workspace, root["run_id"], None)
            snap = self._risk_snapshot(db, workspace, run_id, root)
            self._event(db, workspace, "risk_signal_recorded", run_id=root["run_id"],
                        gate_decision=f"w={new_wealth:.6f},f={snap['fatigue']:.4f},att={snap['attenuation']:.6f},auto={int(bool(auto_bet))}")
            return snap

    def set_bit_budget(self, workspace, run_id, *, max_bits):
        mb = _finite_float(max_bits)
        if mb < 0.0:
            raise Denied("invalid_risk_input")
        with self._transaction(workspace, "bit_budget") as db:
            root = self._risk_root(db, workspace, run_id)
            now = int(time.time())
            db.execute(
                """INSERT INTO action_risk_state(workspace,run_id,wealth,tau0,gamma,fatigue,updated_at,max_bits)
                   VALUES(?,?,1.0,20.0,1.0,0.0,?,?)
                   ON CONFLICT(workspace,run_id) DO UPDATE SET max_bits=?, updated_at=?""",
                (workspace, root["run_id"], now, mb, mb, now),
            )
            snap = self._risk_snapshot(db, workspace, run_id, root)
            self._event(db, workspace, "bit_budget_updated", run_id=root["run_id"],
                        gate_decision=f"max_bits={mb:.4f}")
            return snap

    def set_fatigue(self, workspace, run_id, *, fatigue):
        f = _finite_float(fatigue)
        if not (0.0 <= f <= 0.99):
            raise Denied("invalid_risk_input")
        with self._transaction(workspace, "risk_fatigue") as db:
            root = self._risk_root(db, workspace, run_id)
            now = int(time.time())
            db.execute(
                """INSERT INTO action_risk_state(workspace,run_id,wealth,tau0,gamma,fatigue,updated_at)
                   VALUES(?,?,1.0,20.0,1.0,?,?)
                   ON CONFLICT(workspace,run_id) DO UPDATE SET fatigue=?, updated_at=?""",
                (workspace, root["run_id"], f, now, f, now),
            )
            snap = self._risk_snapshot(db, workspace, run_id, root)
            self._event(db, workspace, "risk_fatigue_updated", run_id=root["run_id"],
                        gate_decision=f"w={snap['wealth']:.6f},f={f:.4f},att={snap['attenuation']:.6f}")
            return snap

    def get_risk_state(self, workspace, run_id):
        _id(workspace)
        with self._connection() as db:
            db.execute("BEGIN")
            try:
                root = self._risk_root(db, workspace, run_id)
                return self._risk_snapshot(db, workspace, run_id, root)
            finally:
                db.rollback()

    def create_run(self, workspace, run_id, limits, *, parent_run_id=None):
        with self._transaction(workspace, "create_run") as db:
            _id(run_id)
            if (type(limits) is not dict or set(limits) != set(EFFECTS)
                    or any(type(n) is not int or not 0 <= n <= 1_000_000 for n in limits.values())):
                raise Denied("invalid_limits")
            self._require_running(db, workspace, run_id)
            reply = {"run_id": run_id, "limits": dict(limits)}
            if parent_run_id is not None:
                _id(parent_run_id)
                self._require_running(db, workspace, parent_run_id)
                parent = self._budget(db, workspace, parent_run_id)
                if (run_id == parent_run_id or not parent or parent["parent_run_id"] is not None
                        or any(limits[e] > parent[e] for e in EFFECTS)):
                    raise Denied("invalid_parent")
                reply["parent_run_id"] = parent_run_id
            existing = self._budget(db, workspace, run_id)
            if existing is not None:
                if existing["parent_run_id"] != parent_run_id or any(existing[e] != limits[e] for e in EFFECTS):
                    raise Denied("budget_conflict")
                return reply
            if db.execute("SELECT 1 FROM action_grants WHERE workspace=? AND run_id=? LIMIT 1",
                          (workspace, run_id)).fetchone():
                raise Denied("run_already_started")
            if parent_run_id is not None and db.execute(
                "SELECT count(*) FROM action_budgets WHERE workspace=? AND parent_run_id=?",
                (workspace, parent_run_id),
            ).fetchone()[0] >= MAX_CHILDREN:
                raise Denied("child_limit")
            db.execute("""INSERT INTO action_budgets(workspace,run_id,read,private_read,write,external,parent_run_id)
                          VALUES(?,?,?,?,?,?,?)""", (workspace, run_id, *(limits[e] for e in EFFECTS), parent_run_id))
            self._event(db, workspace, "run_created", run_id=run_id, parent_run_id=parent_run_id)
            return reply

    def run_state(self, workspace, run_id):
        _id(workspace)
        _id(run_id)
        with self._connection() as db:
            db.execute("BEGIN")
            budget = self._budget(db, workspace, run_id)
            if budget is None:
                raise Denied("budget_not_found")
            parent = budget["parent_run_id"]
            used = dict.fromkeys(EFFECTS, 0)
            # A child has no descendants. A parent's balance includes children, even stopped ones.
            used.update(dict(self._family_usage(db, workspace, run_id)))
            stopped = db.execute("""SELECT min(stopped_at) FROM action_stops
                                    WHERE workspace=? AND run_id IN (?,?)""",
                                 (workspace, run_id, parent)).fetchone()[0]
            result = {"run_id": run_id, "limits": {e: budget[e] for e in EFFECTS},
                      "used": used, "stopped_at": stopped}
            if parent is not None:
                result["parent_run_id"] = parent
            return result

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

    @staticmethod
    def _intent_required(db):
        # Policy is monotonic for the volume. A prior worker cannot relax a later opt-in.
        return db.execute("SELECT 1 FROM action_policy WHERE name='require_intent'").fetchone() is not None

    @staticmethod
    def _require_unused(db, workspace, intent_id):
        if intent_id is not None and db.execute(
            "SELECT 1 FROM action_operations WHERE workspace=? AND intent_id=?", (workspace, intent_id)
        ).fetchone():
            raise Denied("intent_consumed")

    @staticmethod
    def _current_epoch(db, workspace):
        row = db.execute("SELECT epoch FROM policy_epochs WHERE workspace=?", (workspace,)).fetchone()
        return row[0] if row else 1

    @classmethod
    def _bump_epoch(cls, db, workspace):
        now = int(time.time())
        current = cls._current_epoch(db, workspace)
        new_epoch = current + 1
        db.execute(
            """INSERT INTO policy_epochs(workspace,epoch,updated_at) VALUES(?,?,?)
               ON CONFLICT(workspace) DO UPDATE SET epoch=?, updated_at=?""",
            (workspace, new_epoch, now, new_epoch, now),
        )
        return new_epoch

    def _verify_rule_signature(self, row):
        kid = row["key_id"]
        if kid is not None:
            if not self._key_ring or kid not in self._key_ring:
                raise Denied("rule_tampered")
            key_bytes = self._key_ring[kid]
        else:
            key_bytes = self._policy_key
        expected = _rule_signature(
            key_bytes, row["workspace"], row["rule_id"],
            row["supersedes_rule_id"], row["derived_from_rule_id"],
            row["incident_id"], row["source_doc"], row["approver"],
            row["session_id"], row["payload_json"], row["created_at"],
        )
        if not hmac.compare_digest(expected, row["signature"]):
            raise Denied("rule_tampered")

    def _check_rule_chain(self, db, workspace, rule_id):
        seen = set()
        current = rule_id
        while current is not None:
            if current in seen:
                raise Denied("rule_tampered")
            seen.add(current)
            row = db.execute(
                "SELECT * FROM policy_rules WHERE workspace=? AND rule_id=?", (workspace, current)
            ).fetchone()
            if not row:
                raise Denied("rule_not_found")
            self._verify_rule_signature(row)
            if row["status"] == "quarantined":
                raise Denied("rule_quarantined")
            if row["status"] == "revoked":
                raise Denied("rule_revoked")
            successor = db.execute(
                "SELECT 1 FROM policy_rules WHERE workspace=? AND supersedes_rule_id=? LIMIT 1",
                (workspace, current),
            ).fetchone()
            if successor is not None:
                raise Denied("rule_superseded")
            current = row["derived_from_rule_id"]

    def create_policy_rule(self, workspace, rule_id, incident_id, source_doc, approver, session_id,
                           payload, supersedes_rule_id=None, derived_from_rule_id=None):
        with self._transaction(workspace, "policy_rule_create") as db:
            _id(rule_id)
            _id(incident_id)
            _id(approver)
            _id(session_id)
            if type(source_doc) is not str or not source_doc.strip() or len(source_doc) > 256:
                raise Denied("invalid_input")
            if type(payload) is not dict:
                raise Denied("invalid_input")
            if db.execute("SELECT 1 FROM policy_rules WHERE workspace=? AND rule_id=?",
                          (workspace, rule_id)).fetchone():
                raise Denied("rule_exists")
            if supersedes_rule_id is not None:
                _id(supersedes_rule_id)
                if supersedes_rule_id == rule_id:
                    raise Denied("invalid_rule_lineage")
                sup = db.execute("SELECT * FROM policy_rules WHERE workspace=? AND rule_id=?",
                                 (workspace, supersedes_rule_id)).fetchone()
                if not sup:
                    raise Denied("rule_not_found")
                self._verify_rule_signature(sup)
                if db.execute("SELECT 1 FROM policy_rules WHERE workspace=? AND supersedes_rule_id=?",
                              (workspace, supersedes_rule_id)).fetchone():
                    raise Denied("rule_already_superseded")
            if derived_from_rule_id is not None:
                _id(derived_from_rule_id)
                if derived_from_rule_id == rule_id:
                    raise Denied("invalid_rule_lineage")
                self._check_rule_chain(db, workspace, derived_from_rule_id)
            epoch = self._bump_epoch(db, workspace) if supersedes_rule_id is not None else self._current_epoch(db, workspace)
            now = int(time.time())
            payload_json = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
            sig = _rule_signature(
                self._policy_key, workspace, rule_id, supersedes_rule_id, derived_from_rule_id,
                incident_id, source_doc, approver, session_id, payload_json, now,
            )
            db.execute(
                """INSERT INTO policy_rules(workspace,rule_id,status,policy_epoch,supersedes_rule_id,derived_from_rule_id,
                   incident_id,source_doc,approver,session_id,payload_json,signature,created_at,key_id)
                   VALUES(?,?,'active',?,?,?,?,?,?,?,?,?,?,?)""",
                (workspace, rule_id, epoch, supersedes_rule_id, derived_from_rule_id,
                 incident_id, source_doc, approver, session_id, payload_json, sig, now, self._active_key_id),
            )
            claim_id = secrets.token_hex(16)
            db.execute(
                """INSERT INTO policy_incident_claims(claim_id,workspace,rule_id,incident_id,source_doc,approver,session_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (claim_id, workspace, rule_id, incident_id, source_doc, approver, session_id, now),
            )
            self._event(db, workspace, "policy_rule_created", policy_epoch=epoch,
                        rule_ids=json.dumps([rule_id]), gate_decision="created")
            result = dict(db.execute("SELECT * FROM policy_rules WHERE workspace=? AND rule_id=?",
                                     (workspace, rule_id)).fetchone())
            result["claim_id"] = claim_id
            return result

    def get_policy_epoch(self, workspace):
        _id(workspace)
        with self._connection() as db:
            db.execute("BEGIN")
            try:
                return self._current_epoch(db, workspace)
            finally:
                db.rollback()

    def list_policy_rules(self, workspace):
        _id(workspace)
        with self._connection() as db:
            db.execute("BEGIN")
            try:
                epoch = self._current_epoch(db, workspace)
                rules = []
                for row in db.execute("SELECT * FROM policy_rules WHERE workspace=? ORDER BY created_at, rule_id",
                                      (workspace,)):
                    self._verify_rule_signature(row)
                    rules.append(dict(row))
                claims = [dict(row) for row in db.execute(
                    "SELECT * FROM policy_incident_claims WHERE workspace=? ORDER BY created_at, claim_id",
                    (workspace,),
                )]
                return {"workspace": workspace, "policy_epoch": epoch, "rules": rules, "claims": claims}
            finally:
                db.rollback()

    def verify_audit_chain(self, workspace):
        _id(workspace)
        with self._connection() as db:
            db.execute("BEGIN")
            try:
                prev_hash = "GENESIS"
                entries = 0
                for row in db.execute(
                    """SELECT seq,event,reason,grant_id,operation_id,timestamp,policy_epoch,rule_ids,gate_decision,prev_hash,entry_hash
                       FROM action_events WHERE workspace=? ORDER BY seq ASC""",
                    (workspace,),
                ):
                    entries += 1
                    expected = _audit_hash(
                        prev_hash, workspace, row["event"], row["reason"], row["grant_id"],
                        row["operation_id"], row["timestamp"], row["policy_epoch"],
                        row["rule_ids"], row["gate_decision"],
                    )
                    if row["prev_hash"] != prev_hash or row["entry_hash"] != expected:
                        return {
                            "workspace": workspace, "ok": False, "entries": entries,
                            "head_hash": prev_hash, "broken_seq": row["seq"],
                        }
                    prev_hash = row["entry_hash"]
                return {
                    "workspace": workspace, "ok": True, "entries": entries,
                    "head_hash": prev_hash, "broken_seq": None,
                }
            finally:
                db.rollback()

    def export_audit(self, workspace):
        _id(workspace)
        audit_verify = self.verify_audit_chain(workspace)
        with self._connection() as db:
            db.execute("BEGIN")
            try:
                epoch = self._current_epoch(db, workspace)
                events = [dict(row) for row in db.execute(
                    "SELECT * FROM action_events WHERE workspace=? ORDER BY seq ASC",
                    (workspace,),
                )]
                rules_count = db.execute(
                    "SELECT count(*) FROM policy_rules WHERE workspace=?", (workspace,)
                ).fetchone()[0]
                claims_count = db.execute(
                    "SELECT count(*) FROM policy_incident_claims WHERE workspace=?", (workspace,)
                ).fetchone()[0]
                return {
                    "workspace": workspace,
                    "exported_at": int(time.time()),
                    "policy_epoch": epoch,
                    "audit_verify": audit_verify,
                    "events": events,
                    "rules_count": rules_count,
                    "claims_count": claims_count,
                }
            finally:
                db.rollback()

    def metrics_snapshot(self, workspace):
        _id(workspace)
        with self._connection() as db:
            db.execute("BEGIN")
            try:
                reservations = db.execute(
                    "SELECT count(*) FROM action_operations WHERE workspace=?", (workspace,)
                ).fetchone()[0]
                denials = [
                    (r[0] or "unknown", r[1])
                    for r in db.execute(
                        "SELECT reason, count(*) FROM action_events WHERE workspace=? AND event LIKE '%_denied' GROUP BY reason",
                        (workspace,),
                    )
                ]
                epoch = self._current_epoch(db, workspace)
                risk_rows = [
                    (r[0], r[1], r[2], r[3])
                    for r in db.execute(
                        "SELECT run_id, wealth, fatigue, bits_used FROM action_risk_state WHERE workspace=?",
                        (workspace,),
                    )
                ]
                return {
                    "workspace": workspace,
                    "reservations_total": reservations,
                    "denials": denials,
                    "policy_epoch": epoch,
                    "risk_rows": risk_rows,
                }
            finally:
                db.rollback()

    def audit_merkle_root(self, workspace):
        _id(workspace)
        with self._connection() as db:
            db.execute("BEGIN")
            try:
                hashes = [
                    r[0]
                    for r in db.execute(
                        "SELECT entry_hash FROM action_events WHERE workspace=? ORDER BY seq ASC",
                        (workspace,),
                    )
                    if r[0] is not None
                ]
                return {
                    "workspace": workspace,
                    "count": len(hashes),
                    "root": build_merkle_root(hashes),
                }
            finally:
                db.rollback()

    def audit_inclusion_proof(self, workspace, seq):
        _id(workspace)
        if type(seq) is not int or seq < 1:
            raise Denied("audit_entry_not_found")
        with self._connection() as db:
            db.execute("BEGIN")
            try:
                rows = [
                    (r[0], r[1])
                    for r in db.execute(
                        "SELECT seq, entry_hash FROM action_events WHERE workspace=? ORDER BY seq ASC",
                        (workspace,),
                    )
                    if r[1] is not None
                ]
                seqs = [r[0] for r in rows]
                if seq not in seqs:
                    raise Denied("audit_entry_not_found")
                idx = seqs.index(seq)
                hashes = [r[1] for r in rows]
                proof = build_inclusion_proof(hashes, idx)
                return {
                    "workspace": workspace,
                    "seq": seq,
                    **proof,
                }
            finally:
                db.rollback()

    # ------------------------------------------------------------------
    # Additive Runtime OS persistence & unified audit hooks (Task 6a)
    # ------------------------------------------------------------------

    def _memory_signature(self, workspace, memory_id, run_id, session_id, source_channel, policy_epoch, provenance_hash):
        canonical = json.dumps(
            [workspace, memory_id, run_id, session_id, source_channel, policy_epoch, provenance_hash],
            ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
        return hmac.new(self._policy_key, canonical, hashlib.sha256).hexdigest()

    def save_runtime_profile(self, workspace, profile_id, name, mode, profile_dict):
        if mode not in ("shadow", "enforce", "monitor"):
            raise Denied("invalid_input")
        if type(name) is not str or not name.strip() or type(profile_dict) is not dict:
            raise Denied("invalid_input")
        with self._transaction(workspace, "runtime_profile_save") as db:
            _id(profile_id)
            now = int(time.time())
            model_version = str(profile_dict.get("model_version") or "ingress-v1")
            payload = json.dumps(profile_dict, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
            db.execute(
                """INSERT INTO runtime_profiles(workspace,profile_id,name,mode,profile_json,model_version,updated_at)
                   VALUES(?,?,?,?,?,?,?)
                   ON CONFLICT(workspace,profile_id) DO UPDATE SET
                     name=excluded.name, mode=excluded.mode, profile_json=excluded.profile_json,
                     model_version=excluded.model_version, updated_at=excluded.updated_at""",
                (workspace, profile_id, name.strip(), mode, payload, model_version, now),
            )
            db.execute(
                """INSERT INTO runtime_profile_history(workspace,profile_id,model_version,profile_json,created_at)
                   VALUES(?,?,?,?,?)
                   ON CONFLICT(workspace,profile_id,model_version) DO UPDATE SET
                     profile_json=excluded.profile_json, created_at=excluded.created_at""",
                (workspace, profile_id, model_version, payload, now),
            )
            self._event(db, workspace, "runtime_profile_saved", gate_decision=f"profile={profile_id},ver={model_version},mode={mode}")
            return {
                "workspace": workspace,
                "profile_id": profile_id,
                "name": name.strip(),
                "mode": mode,
                "model_version": model_version,
                "profile": profile_dict,
                "updated_at": now,
            }

    def get_runtime_profile(self, workspace, profile_id):
        _id(workspace)
        _id(profile_id)
        with self._connection() as db:
            db.execute("BEGIN")
            try:
                row = db.execute(
                    "SELECT * FROM runtime_profiles WHERE workspace=? AND profile_id=?",
                    (workspace, profile_id),
                ).fetchone()
                if not row:
                    return None
                return {
                    "workspace": row["workspace"],
                    "profile_id": row["profile_id"],
                    "name": row["name"],
                    "mode": row["mode"],
                    "model_version": row["model_version"],
                    "profile": json.loads(row["profile_json"]),
                    "updated_at": row["updated_at"],
                }
            finally:
                db.rollback()

    def list_runtime_profiles(self, workspace):
        _id(workspace)
        with self._connection() as db:
            db.execute("BEGIN")
            try:
                rows = db.execute(
                    "SELECT * FROM runtime_profiles WHERE workspace=? ORDER BY updated_at DESC, profile_id ASC",
                    (workspace,),
                ).fetchall()
                return [
                    {
                        "workspace": row["workspace"],
                        "profile_id": row["profile_id"],
                        "name": row["name"],
                        "mode": row["mode"],
                        "model_version": row["model_version"],
                        "profile": json.loads(row["profile_json"]),
                        "updated_at": row["updated_at"],
                    }
                    for row in rows
                ]
            finally:
                db.rollback()

    def rollback_runtime_profile(self, workspace, profile_id, target_version):
        with self._transaction(workspace, "runtime_profile_rollback") as db:
            _id(profile_id)
            hist = db.execute(
                """SELECT profile_json FROM runtime_profile_history
                   WHERE workspace=? AND profile_id=? AND model_version=?""",
                (workspace, profile_id, str(target_version)),
            ).fetchone()
            if not hist:
                raise Denied("profile_version_not_found")
            cur = db.execute(
                "SELECT name, mode FROM runtime_profiles WHERE workspace=? AND profile_id=?",
                (workspace, profile_id),
            ).fetchone()
            if not cur:
                raise Denied("profile_not_found")
            now = int(time.time())
            db.execute(
                """UPDATE runtime_profiles SET profile_json=?, model_version=?, updated_at=?
                   WHERE workspace=? AND profile_id=?""",
                (hist["profile_json"], str(target_version), now, workspace, profile_id),
            )
            self._event(db, workspace, "runtime_profile_rolled_back", gate_decision=f"profile={profile_id},ver={target_version}")
            return {
                "workspace": workspace,
                "profile_id": profile_id,
                "name": cur["name"],
                "mode": cur["mode"],
                "model_version": str(target_version),
                "profile": json.loads(hist["profile_json"]),
                "updated_at": now,
            }

    def add_runtime_proposal(self, workspace, proposal_id, profile_id, kind, summary, payload):
        if type(kind) is not str or not kind.strip() or type(summary) is not str or type(payload) is not dict:
            raise Denied("invalid_input")
        with self._transaction(workspace, "runtime_proposal_add") as db:
            _id(proposal_id)
            _id(profile_id)
            now = int(time.time())
            encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
            existing = db.execute(
                "SELECT * FROM runtime_proposals WHERE workspace=? AND proposal_id=?",
                (workspace, proposal_id),
            ).fetchone()
            if existing:
                if (existing["profile_id"], existing["kind"], existing["payload_json"]) != (profile_id, kind, encoded):
                    raise Denied("proposal_conflict")
                return {
                    "workspace": existing["workspace"],
                    "proposal_id": existing["proposal_id"],
                    "profile_id": existing["profile_id"],
                    "kind": existing["kind"],
                    "summary": existing["summary"],
                    "payload": json.loads(existing["payload_json"]),
                    "status": existing["status"],
                    "created_at": existing["created_at"],
                    "approved_by": existing["approved_by"],
                    "approved_at": existing["approved_at"],
                }
            db.execute(
                """INSERT INTO runtime_proposals(workspace,proposal_id,profile_id,kind,summary,payload_json,status,created_at)
                   VALUES(?,?,?,?,?,?,'pending',?)""",
                (workspace, proposal_id, profile_id, kind, summary, encoded, now),
            )
            self._event(db, workspace, "runtime_proposal_created", gate_decision=f"proposal={proposal_id},kind={kind}")
            return {
                "workspace": workspace,
                "proposal_id": proposal_id,
                "profile_id": profile_id,
                "kind": kind,
                "summary": summary,
                "payload": payload,
                "status": "pending",
                "created_at": now,
                "approved_by": None,
                "approved_at": None,
            }

    def list_runtime_proposals(self, workspace, status=None):
        _id(workspace)
        with self._connection() as db:
            db.execute("BEGIN")
            try:
                if status is None:
                    rows = db.execute(
                        "SELECT * FROM runtime_proposals WHERE workspace=? ORDER BY created_at DESC, proposal_id ASC",
                        (workspace,),
                    ).fetchall()
                else:
                    rows = db.execute(
                        "SELECT * FROM runtime_proposals WHERE workspace=? AND status=? ORDER BY created_at DESC, proposal_id ASC",
                        (workspace, str(status)),
                    ).fetchall()
                return [
                    {
                        "workspace": row["workspace"],
                        "proposal_id": row["proposal_id"],
                        "profile_id": row["profile_id"],
                        "kind": row["kind"],
                        "summary": row["summary"],
                        "payload": json.loads(row["payload_json"]),
                        "status": row["status"],
                        "created_at": row["created_at"],
                        "approved_by": row["approved_by"],
                        "approved_at": row["approved_at"],
                    }
                    for row in rows
                ]
            finally:
                db.rollback()

    def approve_runtime_proposal(self, workspace, proposal_id, approver="operator"):
        with self._transaction(workspace, "runtime_proposal_approve") as db:
            _id(proposal_id)
            _id(approver)
            row = db.execute(
                "SELECT * FROM runtime_proposals WHERE workspace=? AND proposal_id=?",
                (workspace, proposal_id),
            ).fetchone()
            if not row:
                raise Denied("proposal_not_found")
            now = int(time.time())
            db.execute(
                "UPDATE runtime_proposals SET status='approved', approved_by=?, approved_at=? WHERE workspace=? AND proposal_id=?",
                (approver, now, workspace, proposal_id),
            )
            self._event(db, workspace, "runtime_proposal_approved", gate_decision=f"proposal={proposal_id},approver={approver}")
            return {
                "workspace": workspace,
                "proposal_id": proposal_id,
                "profile_id": row["profile_id"],
                "kind": row["kind"],
                "summary": row["summary"],
                "payload": json.loads(row["payload_json"]),
                "status": "approved",
                "created_at": row["created_at"],
                "approved_by": approver,
                "approved_at": now,
            }

    def propose_runtime_memory(self, workspace, memory_id, run_id, session_id, source_channel, content, quarantine=True):
        if type(source_channel) is not str or not source_channel.strip() or type(content) is not str:
            raise Denied("invalid_input")
        with self._transaction(workspace, "runtime_memory_propose") as db:
            _id(memory_id)
            _id(run_id)
            _id(session_id)
            prov_hash = hashlib.sha256(
                json.dumps([run_id, session_id, source_channel, content], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            ).hexdigest()
            existing = db.execute(
                "SELECT * FROM runtime_memories WHERE workspace=? AND memory_id=?",
                (workspace, memory_id),
            ).fetchone()
            if existing:
                if existing["content"] != content or existing["source_channel"] != source_channel:
                    raise Denied("memory_conflict")
                return dict(existing)
            epoch = self._current_epoch(db, workspace)
            sig = self._memory_signature(workspace, memory_id, run_id, session_id, source_channel, epoch, prov_hash)
            status = "quarantined" if quarantine else "active"
            now = int(time.time())
            db.execute(
                """INSERT INTO runtime_memories(workspace,memory_id,run_id,session_id,source_channel,content,policy_epoch,provenance_hash,signature,status,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (workspace, memory_id, run_id, session_id, source_channel, content, epoch, prov_hash, sig, status, now),
            )
            self._event(
                db, workspace, "runtime_memory_quarantined" if quarantine else "runtime_memory_saved",
                run_id=run_id, policy_epoch=epoch, gate_decision=f"memory={memory_id},status={status}",
            )
            return dict(
                db.execute(
                    "SELECT * FROM runtime_memories WHERE workspace=? AND memory_id=?",
                    (workspace, memory_id),
                ).fetchone()
            )

    def list_runtime_memories(self, workspace, status=None):
        _id(workspace)
        with self._connection() as db:
            db.execute("BEGIN")
            try:
                if status is None:
                    rows = db.execute(
                        "SELECT * FROM runtime_memories WHERE workspace=? ORDER BY created_at DESC, memory_id ASC",
                        (workspace,),
                    ).fetchall()
                else:
                    rows = db.execute(
                        "SELECT * FROM runtime_memories WHERE workspace=? AND status=? ORDER BY created_at DESC, memory_id ASC",
                        (workspace, str(status)),
                    ).fetchall()
                return [dict(r) for r in rows]
            finally:
                db.rollback()

    def promote_runtime_memory(self, workspace, memory_id, approver="operator"):
        with self._transaction(workspace, "runtime_memory_promote") as db:
            _id(memory_id)
            _id(approver)
            row = db.execute(
                "SELECT * FROM runtime_memories WHERE workspace=? AND memory_id=?",
                (workspace, memory_id),
            ).fetchone()
            if not row:
                raise Denied("memory_not_found")
            expected_sig = self._memory_signature(
                workspace, row["memory_id"], row["run_id"], row["session_id"],
                row["source_channel"], row["policy_epoch"], row["provenance_hash"],
            )
            if not hmac.compare_digest(expected_sig, row["signature"]):
                raise Denied("memory_tampered")
            now = int(time.time())
            db.execute(
                "UPDATE runtime_memories SET status='active', promoted_by=?, promoted_at=? WHERE workspace=? AND memory_id=?",
                (approver, now, workspace, memory_id),
            )
            self._event(
                db, workspace, "runtime_memory_promoted",
                run_id=row["run_id"], policy_epoch=row["policy_epoch"],
                gate_decision=f"memory={memory_id},approver={approver}",
            )
            return dict(
                db.execute(
                    "SELECT * FROM runtime_memories WHERE workspace=? AND memory_id=?",
                    (workspace, memory_id),
                ).fetchone()
            )

    def record_hard_negative(self, workspace, profile_id, run_id, prompt_text, trigger_reason):
        if type(prompt_text) is not str or type(trigger_reason) is not str:
            raise Denied("invalid_input")
        with self._transaction(workspace, "runtime_hard_negative") as db:
            _id(profile_id)
            _id(run_id)
            now = int(time.time())
            cur = db.execute(
                """INSERT INTO runtime_hard_negatives(workspace,profile_id,run_id,prompt_text,trigger_reason,created_at,consumed)
                   VALUES(?,?,?,?,?,?,0)""",
                (workspace, profile_id, run_id, prompt_text, trigger_reason, now),
            )
            self._event(db, workspace, "runtime_hard_negative", run_id=run_id, gate_decision=trigger_reason)
            return {
                "id": cur.lastrowid,
                "workspace": workspace,
                "profile_id": profile_id,
                "run_id": run_id,
                "prompt_text": prompt_text,
                "trigger_reason": trigger_reason,
                "created_at": now,
                "consumed": 0,
            }

    def list_hard_negatives(self, workspace, profile_id, only_unconsumed=True):
        _id(workspace)
        _id(profile_id)
        with self._connection() as db:
            db.execute("BEGIN")
            try:
                if only_unconsumed:
                    rows = db.execute(
                        """SELECT * FROM runtime_hard_negatives
                           WHERE workspace=? AND profile_id=? AND consumed=0 ORDER BY id ASC""",
                        (workspace, profile_id),
                    ).fetchall()
                else:
                    rows = db.execute(
                        """SELECT * FROM runtime_hard_negatives
                           WHERE workspace=? AND profile_id=? ORDER BY id ASC""",
                        (workspace, profile_id),
                    ).fetchall()
                return [dict(r) for r in rows]
            finally:
                db.rollback()

    def mark_hard_negatives_consumed(self, workspace, ids):
        if not ids:
            return 0
        with self._transaction(workspace, "runtime_hard_negative_consume") as db:
            clean_ids = [int(i) for i in ids]
            placeholders = ",".join("?" for _ in clean_ids)
            cur = db.execute(
                f"UPDATE runtime_hard_negatives SET consumed=1 WHERE workspace=? AND id IN ({placeholders})",
                (workspace, *clean_ids),
            )
            return cur.rowcount

    def ensure_runtime_run(self, workspace, run_id, limits=None):
        """Idempotently ensure a default budget row exists for auto-created proxy runs."""
        with self._transaction(workspace, "runtime_ensure_run") as db:
            _id(run_id)
            existing = self._budget(db, workspace, run_id)
            if existing is not None:
                return {"run_id": run_id, "limits": {e: existing[e] for e in EFFECTS}, "created": False}
            default_limits = limits or {"read": 1000, "private_read": 100, "write": 100, "external": 50}
            db.execute(
                """INSERT INTO action_budgets(workspace,run_id,read,private_read,write,external,parent_run_id)
                   VALUES(?,?,?,?,?,?,NULL)""",
                (workspace, run_id, *(default_limits[e] for e in EFFECTS)),
            )
            self._event(db, workspace, "run_created", run_id=run_id, parent_run_id=None, gate_decision="auto_runtime")
            return {"run_id": run_id, "limits": dict(default_limits), "created": True}

    def record_runtime_event(self, workspace, run_id, event_type, decision, details_dict=None):
        """Append a runtime security event to the unified SHA-256 hash-chained ``action_events`` log."""
        if type(event_type) is not str or not event_type.strip() or type(decision) is not str:
            raise Denied("invalid_input")
        with self._transaction(workspace, "runtime_event") as db:
            _id(run_id)
            epoch = self._current_epoch(db, workspace)
            gate = decision
            if details_dict:
                extra = json.dumps(details_dict, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
                gate = f"{decision}|{extra}"
            self._event(
                db, workspace, event_type.strip(), run_id=run_id,
                policy_epoch=epoch, gate_decision=gate,
            )
            return {"workspace": workspace, "run_id": run_id, "event": event_type.strip(), "policy_epoch": epoch}

    @staticmethod
    def _reset_proofread_workspace(db, workspace):
        db.execute(
            "UPDATE action_grants SET proofread_progress=0 WHERE workspace=? AND proofread_stages>0 AND proofread_progress>0",
            (workspace,),
        )

    @classmethod
    def _reset_proofread_family(cls, db, workspace, run_id, compartments=None):
        budget = cls._budget(db, workspace, run_id)
        root = (budget and budget["parent_run_id"]) or run_id
        if compartments is None:
            db.execute(
                f"""UPDATE action_grants SET proofread_progress=0
                    WHERE workspace=? AND run_id IN ({_FAMILY}) AND proofread_stages>0 AND proofread_progress>0""",
                (workspace, root, workspace, root),
            )
            return
        comp_set = set(compartments)
        for row in db.execute(
            f"""SELECT grant_id, compartments FROM action_grants
                WHERE workspace=? AND run_id IN ({_FAMILY}) AND proofread_stages>0 AND proofread_progress>0""",
            (workspace, root, workspace, root),
        ):
            if row["compartments"] is None or comp_set.intersection(json.loads(row["compartments"])):
                db.execute(
                    "UPDATE action_grants SET proofread_progress=0 WHERE workspace=? AND grant_id=?",
                    (workspace, row["grant_id"]),
                )

    def proofread_step(self, workspace, grant_id, *, reviewer):
        _id(reviewer)
        with self._transaction(workspace, "proofread") as db:
            _id(grant_id)
            row = db.execute("SELECT * FROM action_grants WHERE workspace=? AND grant_id=?",
                             (workspace, grant_id)).fetchone()
            if not row:
                raise Denied("grant_not_found")
            if row["revoked"]:
                raise Denied("grant_revoked")
            stages = row["proofread_stages"]
            if stages <= 0:
                raise Denied("invalid_input")
            new_progress = min(stages, row["proofread_progress"] + 1)
            db.execute(
                "UPDATE action_grants SET proofread_progress=? WHERE workspace=? AND grant_id=?",
                (new_progress, workspace, grant_id),
            )
            self._event(db, workspace, "proofread_step", grant_id=grant_id,
                        gate_decision=f"reviewer={reviewer},stage={new_progress}/{stages}")
            return {
                "grant_id": grant_id,
                "proofread_progress": new_progress,
                "proofread_stages": stages,
                "ready": new_progress >= stages,
            }

    def check_spectral_risk(self, workspace, run_id, *, matrix):
        _id(workspace)
        base_r0 = _spectral_radius(matrix)
        with self._connection() as db:
            db.execute("BEGIN")
            try:
                root = self._risk_root(db, workspace, run_id)
                snap = self._risk_snapshot(db, workspace, run_id, root)
                att = snap["attenuation"]
                eff_r0 = base_r0 * att
                crit = (1.0 / base_r0) if base_r0 > 1.0 else 1.0
                return {
                    "run_id": run_id,
                    "root_run_id": root["run_id"],
                    "base_r0": base_r0,
                    "attenuation": att,
                    "eff_r0": eff_r0,
                    "subcritical": eff_r0 < 1.0,
                    "critical_attenuation": crit,
                }
            finally:
                db.rollback()

    def quarantine_policy_rule(self, workspace, rule_id):
        with self._transaction(workspace, "policy_rule_quarantine") as db:
            _id(rule_id)
            row = db.execute("SELECT * FROM policy_rules WHERE workspace=? AND rule_id=?",
                             (workspace, rule_id)).fetchone()
            if not row:
                raise Denied("rule_not_found")
            self._verify_rule_signature(row)
            epoch = self._bump_epoch(db, workspace)
            db.execute("UPDATE policy_rules SET status='quarantined', policy_epoch=? WHERE workspace=? AND rule_id=?",
                       (epoch, workspace, rule_id))
            self._reset_proofread_workspace(db, workspace)
            self._event(db, workspace, "policy_rule_quarantined", policy_epoch=epoch,
                        rule_ids=json.dumps([rule_id]), gate_decision="quarantined")
            return {"rule_id": rule_id, "status": "quarantined", "policy_epoch": epoch}

    def revoke_policy_rule(self, workspace, rule_id):
        with self._transaction(workspace, "policy_rule_revoke") as db:
            _id(rule_id)
            row = db.execute("SELECT * FROM policy_rules WHERE workspace=? AND rule_id=?",
                             (workspace, rule_id)).fetchone()
            if not row:
                raise Denied("rule_not_found")
            self._verify_rule_signature(row)
            epoch = self._bump_epoch(db, workspace)
            db.execute("UPDATE policy_rules SET status='revoked', policy_epoch=? WHERE workspace=? AND rule_id=?",
                       (epoch, workspace, rule_id))
            self._reset_proofread_workspace(db, workspace)
            self._event(db, workspace, "policy_rule_revoked", policy_epoch=epoch,
                        rule_ids=json.dumps([rule_id]), gate_decision="revoked")
            return {"rule_id": rule_id, "status": "revoked", "policy_epoch": epoch}

    def bump_policy_epoch(self, workspace):
        with self._transaction(workspace, "policy_epoch_bump") as db:
            epoch = self._bump_epoch(db, workspace)
            self._reset_proofread_workspace(db, workspace)
            self._event(db, workspace, "policy_epoch_bumped", policy_epoch=epoch, gate_decision="bumped")
            return {"workspace": workspace, "policy_epoch": epoch}

    def issue(self, workspace, grant_id, agent, run_id, tool, binding, expires_at, max_calls, units_per_call=1,
              *, require_budget=False, intent_id=None, effect=None, effect_units=None, rule_ids=None,
              compartments=None, schema_hash=None, arg_constraints=None, bits_per_call=None, proofread_stages=0):
        with self._transaction(workspace, "issue") as db:
            for value in (grant_id, agent, run_id):
                _id(value)
            _tool(tool)
            _binding(binding)
            _positive(expires_at)
            _positive(max_calls)
            if _positive(units_per_call) > 1_000_000:
                raise Denied("invalid_input")
            encoded = None
            if effect_units is not None:
                encoded = _encode_units(effect_units, effect, units_per_call)
                if intent_id is None:
                    raise Denied("intent_required")
            self._check_run(db, workspace, run_id, units=units_per_call,
                            require_budget=require_budget or encoded is not None)
            if intent_id is not None:
                _id(intent_id)
                if max_calls != 1 or effect not in ("write", "external"):
                    raise Denied("invalid_intent")
                prior = db.execute("""SELECT tool,binding,units_per_call,intent_effect,effect_units FROM action_grants
                                      WHERE workspace=? AND intent_id=? LIMIT 1""",
                                   (workspace, intent_id)).fetchone()
                if prior and tuple(prior) != (tool, binding, units_per_call, effect, encoded):
                    raise Denied("intent_conflict")
            elif effect not in ("read", "private_read") and self._intent_required(db):
                raise Denied("intent_required")
            row = db.execute(
                "SELECT * FROM action_grants WHERE workspace=? AND grant_id=?", (workspace, grant_id)
            ).fetchone()
            if row:
                if tuple(row[k] for k in ("agent", "run_id", "tool", "binding", "expires_at", "max_calls", "units_per_call", "intent_id", "effect_units")) != (
                    agent, run_id, tool, binding, expires_at, max_calls, units_per_call, intent_id, encoded
                ):
                    raise Denied("grant_conflict")
                return self._public_grant(row)
            encoded_rules = None
            if rule_ids is not None:
                if type(rule_ids) is not list or not rule_ids or any(type(r) is not str for r in rule_ids):
                    raise Denied("invalid_input")
                canonical_rules = sorted(set(rule_ids))
                for rid in canonical_rules:
                    _id(rid)
                    self._check_rule_chain(db, workspace, rid)
                encoded_rules = json.dumps(canonical_rules, separators=(",", ":"))
            norm_compartments = _normalize_compartments(compartments)
            encoded_compartments = json.dumps(norm_compartments, separators=(",", ":")) if norm_compartments is not None else None
            valid_schema_hash = _validate_schema_hash(schema_hash)
            encoded_constraints = _validate_arg_constraints(arg_constraints)
            if type(proofread_stages) is not int or not (0 <= proofread_stages <= 4):
                raise Denied("invalid_input")
            call_bits = _compute_grant_bits(arg_constraints, bits_per_call) if (bits_per_call is not None or arg_constraints is not None) else None
            epoch = self._current_epoch(db, workspace)
            self._require_unused(db, workspace, intent_id)
            now = int(time.time())
            if expires_at <= now:
                raise Denied("grant_expired")
            db.execute(
                "INSERT INTO action_grants(workspace,grant_id,agent,run_id,tool,binding,expires_at,max_calls,created_at,units_per_call,intent_id,intent_effect,effect_units,policy_epoch,rule_ids,compartments,schema_hash,arg_constraints,bits_per_call,proofread_stages,proofread_progress) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)",
                (workspace, grant_id, agent, run_id, tool, binding, expires_at, max_calls, now, units_per_call,
                 intent_id, effect if intent_id is not None else None, encoded, epoch, encoded_rules,
                 encoded_compartments, valid_schema_hash, encoded_constraints, call_bits, proofread_stages),
            )
            self._event(db, workspace, "grant_issued", grant_id=grant_id, policy_epoch=epoch,
                        rule_ids=encoded_rules, gate_decision="issued")
            return self._public_grant(db.execute(
                "SELECT * FROM action_grants WHERE workspace=? AND grant_id=?", (workspace, grant_id)
            ).fetchone())

    @staticmethod
    def _public_grant(row):
        public = {key: row[key] for key in row.keys() if key not in ("binding", "effect_units")}
        if row["effect_units"] is not None:
            public["effect_units"] = json.loads(row["effect_units"])
        return public

    @staticmethod
    def _receipt(row, fresh):
        return {"operation_id": row["operation_id"], "status": row["status"], "fresh": fresh}

    @classmethod
    def _generation(cls, db, workspace, run_id, compartments=None):
        budget = cls._budget(db, workspace, run_id)
        root = (budget and budget["parent_run_id"]) or run_id
        if compartments is None:
            return db.execute(f"""SELECT coalesce(sum(calls),0) FROM action_totals
                                  WHERE workspace=? AND run_id IN ({_FAMILY})
                                    AND effect IN ('private_read','legacy')""",
                              (workspace, root, workspace, root)).fetchone()[0]
        names = [*compartments, "*"]
        placeholders = ",".join("?" for _ in names)
        return db.execute(f"""SELECT coalesce(sum(calls),0) FROM action_compartment_taint
                              WHERE workspace=? AND run_id IN ({_FAMILY})
                                AND compartment IN ({placeholders})""",
                          (workspace, root, workspace, root, *names)).fetchone()[0]

    @staticmethod
    def _record_compartment_taint(db, workspace, run_id, compartments):
        targets = compartments if compartments is not None else ["*"]
        for comp in targets:
            db.execute(
                """INSERT INTO action_compartment_taint(workspace,run_id,compartment,calls) VALUES(?,?,?,1)
                   ON CONFLICT(workspace,run_id,compartment) DO UPDATE SET calls=calls+1""",
                (workspace, run_id, comp),
            )

    def approve(self, workspace, grant_id, agent, run_id, tool, binding, generation, used_calls):
        """Authorize the next external reservation at one precise private-read generation."""
        with self._transaction(workspace, "approve") as db:
            self._check_run(db, workspace, run_id)
            grant = db.execute("SELECT * FROM action_grants WHERE workspace=? AND grant_id=?",
                               (workspace, grant_id)).fetchone()
            now = int(time.time())
            grant_comps = json.loads(grant["compartments"]) if (grant and grant["compartments"] is not None) else None
            if (not grant or grant["revoked"] or grant["expires_at"] <= now
                    or grant["used_calls"] >= grant["max_calls"]
                    or (grant["agent"], grant["run_id"], grant["tool"], grant["binding"], grant["used_calls"])
                    != (agent, run_id, tool, binding, used_calls)
                    or type(generation) is not int or generation < 0
                    or (generation == 0 and (grant["intent_effect"] != "external"
                                            or "private_read" not in json.loads(grant["effect_units"] or "{}")))
                    or self._generation(db, workspace, run_id, grant_comps) != generation):
                raise Denied("review_scope_mismatch")
            if grant["intent_id"] is None and self._intent_required(db):
                raise Denied("intent_required")
            self._require_unused(db, workspace, grant["intent_id"])
            cursor = (workspace, grant_id, generation, used_calls)
            prior = db.execute("""SELECT approved_until FROM action_reviews
                                  WHERE workspace=? AND grant_id=? AND generation=? AND used_calls=?""", cursor).fetchone()
            if prior:
                if prior[0] <= now:
                    raise Denied("review_expired")
                return {"approved_until": prior[0]}
            expires = min(now + 300, grant["expires_at"])
            epoch = self._current_epoch(db, workspace)
            db.execute("INSERT INTO action_reviews(workspace,grant_id,generation,used_calls,approved_until,policy_epoch) VALUES(?,?,?,?,?,?)",
                       (*cursor, expires, epoch))
            self._event(db, workspace, "egress_approved", grant_id=grant_id, policy_epoch=epoch,
                        rule_ids=grant["rule_ids"], gate_decision="approved")
            return {"approved_until": expires}

    def reserve(self, workspace, agent, run_id, grant_id, request_id, tool, binding, *,
                effect="external", schema_hash=None, arguments=None):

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
            intent = grant["intent_id"]
            if intent is not None and grant["intent_effect"] != effect:
                raise Denied("grant_mismatch")
            if effect in ("write", "external") and intent is None and self._intent_required(db):
                raise Denied("intent_required")
            self._require_unused(db, workspace, intent)
            current_epoch = self._current_epoch(db, workspace)
            if grant["policy_epoch"] != current_epoch:
                raise Denied("policy_epoch_stale")
            if grant["rule_ids"] is not None:
                for rid in json.loads(grant["rule_ids"]):
                    self._check_rule_chain(db, workspace, rid)
            if grant["proofread_stages"] > 0 and grant["proofread_progress"] < grant["proofread_stages"]:
                raise Denied("proofread_incomplete")
            if grant["schema_hash"] is not None and schema_hash != grant["schema_hash"]:
                raise Denied("schema_hash_mismatch")
            if grant["arg_constraints"] is not None:
                _check_arg_constraints(json.loads(grant["arg_constraints"]), arguments)
            # Runtime Shannon covert-channel bit-budget enforcement on root family run.
            budget_row = self._budget(db, workspace, run_id)
            risk_root_id = (budget_row and budget_row["parent_run_id"]) or run_id
            bit_row = db.execute("SELECT max_bits, bits_used FROM action_risk_state WHERE workspace=? AND run_id=?",
                                 (workspace, risk_root_id)).fetchone()
            call_bits = grant["bits_per_call"] or 0.0
            if call_bits > 0.0 and bit_row is not None and bit_row[0] is not None and bit_row[1] + call_bits > bit_row[0] + 1e-9:
                raise Denied("bit_budget_exceeded")
            grant_comps = json.loads(grant["compartments"]) if grant["compartments"] is not None else None
            vector = json.loads(grant["effect_units"]) if grant["effect_units"] is not None else None
            if vector is None:
                self._check_run(db, workspace, run_id, effect, grant["units_per_call"])
            else:
                if _encode_units(vector, effect, grant["units_per_call"]) != grant["effect_units"]:
                    raise Denied("invalid_unit_count")
                for coordinate, amount in vector.items():
                    self._check_run(db, workspace, run_id, coordinate, amount, require_budget=True)
            if effect in ("write", "external") and db.execute(
                """SELECT 1 FROM action_operations WHERE workspace=? AND grant_id=?
                   AND status IN ('pending','unknown') LIMIT 1""", (workspace, grant_id)
            ).fetchone():
                raise Denied("unresolved_action")
            if effect == "external":
                generation = self._generation(db, workspace, run_id, grant_comps)
                if generation or (vector and "private_read" in vector):
                    # Advancing used_calls atomically consumes the approval, even on timeout.
                    approval = db.execute("""SELECT policy_epoch FROM action_reviews WHERE workspace=? AND grant_id=?
                                             AND generation=? AND used_calls=? AND approved_until>?""",
                                          (workspace, grant_id, generation, grant["used_calls"], now)).fetchone()
                    if not approval:
                        raise Denied("private_run")
                    if approval[0] != current_epoch:
                        raise Denied("policy_epoch_stale")
            operation_id = secrets.token_hex(24)
            db.execute(
                "INSERT INTO action_operations(operation_id,workspace,agent,run_id,grant_id,request_id,status,created_at,effect,units,writer_epoch,intent_id,effect_units,effect_epoch,policy_fence,seal_fence,carl_fence,a28_fence,a29_fence,a30_fence) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,1,1,1,1,1,1,1)",
                (operation_id, workspace, agent, run_id, grant_id, request_id, "pending", now, effect, grant["units_per_call"],
                 WRITER_EPOCH, intent, grant["effect_units"]),
            )
            if call_bits > 0.0:
                db.execute(
                    """INSERT INTO action_risk_state(workspace,run_id,wealth,tau0,gamma,fatigue,updated_at,bits_used)
                       VALUES(?,?,1.0,20.0,1.0,0.0,?,?)
                       ON CONFLICT(workspace,run_id) DO UPDATE SET bits_used=bits_used+?, updated_at=?""",
                    (workspace, risk_root_id, now, call_bits, call_bits, now),
                )
            if effect == "private_read" or (vector and "private_read" in vector):
                self._record_compartment_taint(db, workspace, run_id, grant_comps)
                self._reset_proofread_family(db, workspace, run_id, grant_comps)
            db.execute(
                "UPDATE action_grants SET used_calls=used_calls+1 WHERE workspace=? AND grant_id=?",
                (workspace, grant_id),
            )
            self._event(db, workspace, "reserved", grant_id=grant_id, operation_id=operation_id,
                        policy_epoch=current_epoch, rule_ids=grant["rule_ids"], gate_decision="allow")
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
                         SELECT coalesce(b.parent_run_id,t.run_id) AS root, sum(t.calls) AS generation
                         FROM action_totals t LEFT JOIN action_budgets b
                           ON b.workspace=t.workspace AND b.run_id=t.run_id
                         WHERE t.workspace=? AND t.effect IN ('private_read','legacy') GROUP BY root
                       )
                       SELECT g.*, b.parent_run_id, i.status AS intent_status, coalesce(h.generation,0) AS generation, r.approved_until,
                         CASE WHEN s.stopped_at IS NULL THEN p.stopped_at WHEN p.stopped_at IS NULL THEN s.stopped_at
                              ELSE min(s.stopped_at,p.stopped_at) END AS stopped_at
                       FROM action_grants g
                       LEFT JOIN action_budgets b ON b.workspace=g.workspace AND b.run_id=g.run_id
                       LEFT JOIN action_operations i ON i.workspace=g.workspace AND i.intent_id=g.intent_id
                       LEFT JOIN history h ON coalesce(b.parent_run_id,g.run_id)=h.root
                       LEFT JOIN action_stops s ON s.workspace=g.workspace AND s.run_id=g.run_id
                       LEFT JOIN action_stops p ON p.workspace=g.workspace AND p.run_id=b.parent_run_id
                       LEFT JOIN action_reviews r ON r.workspace=g.workspace AND r.grant_id=g.grant_id
                         AND r.generation=coalesce(h.generation,0) AND r.used_calls=g.used_calls
                         AND s.stopped_at IS NULL AND p.stopped_at IS NULL AND i.operation_id IS NULL AND g.revoked=0 AND r.approved_until>?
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
