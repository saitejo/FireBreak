"""SQLite persistence: workspaces, decisions, incidents, versioned rules, regression corpus, audit.

SQLite in WAL mode on a Railway volume is plenty for a single guard instance. The
store is the only module that touches SQL, so swapping to Postgres later is local.
Raw prompts are never written unless STORE_RAW_PROMPTS is on; events keep masked messages,
short previews and a hash. Regression cases are the exception: an attack must be replayable,
so the attack text itself is the test fixture.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import threading
import time
import uuid
from typing import Any, Iterable

from backend.config import get_settings
from backend.normalize import mask_message

SCHEMA = """
CREATE TABLE IF NOT EXISTS workspaces (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, api_key_hash TEXT NOT NULL, key_prefix TEXT NOT NULL,
  created_at REAL NOT NULL, settings_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS events (
  id TEXT PRIMARY KEY, ws TEXT NOT NULL, ts REAL NOT NULL, source TEXT NOT NULL,
  checkpoint TEXT NOT NULL, agent TEXT, session TEXT, decision TEXT NOT NULL, layer TEXT,
  threats TEXT NOT NULL, rule_ids TEXT NOT NULL, risk REAL NOT NULL, latency_ms REAL NOT NULL,
  excerpt TEXT NOT NULL, text_hash TEXT NOT NULL, policy_version INTEGER NOT NULL, raw TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_ws_ts ON events(ws, ts DESC);
CREATE TABLE IF NOT EXISTS incidents (
  id TEXT PRIMARY KEY, ws TEXT NOT NULL, ts REAL NOT NULL, threat_class TEXT NOT NULL,
  checkpoint TEXT NOT NULL, agent TEXT, excerpt TEXT NOT NULL, text_hash TEXT NOT NULL,
  status TEXT NOT NULL, origin TEXT NOT NULL, detected INTEGER NOT NULL, event_id TEXT,
  rule_id TEXT, case_id TEXT, notes TEXT
);
CREATE INDEX IF NOT EXISTS idx_incidents_ws_ts ON incidents(ws, ts DESC);
CREATE TABLE IF NOT EXISTS rules (
  id TEXT PRIMARY KEY, ws TEXT NOT NULL, status TEXT NOT NULL, json TEXT NOT NULL,
  created_at REAL NOT NULL, decided_at REAL, decided_by TEXT
);
CREATE TABLE IF NOT EXISTS policy_versions (
  ws TEXT NOT NULL, version INTEGER NOT NULL, ts REAL NOT NULL, change TEXT NOT NULL,
  rule_id TEXT, actor TEXT NOT NULL, PRIMARY KEY (ws, version)
);
CREATE TABLE IF NOT EXISTS regression_cases (
  id TEXT PRIMARY KEY, ws TEXT NOT NULL, kind TEXT NOT NULL, threat_class TEXT,
  checkpoint TEXT NOT NULL, text TEXT NOT NULL, text_hash TEXT NOT NULL, origin TEXT NOT NULL,
  created_at REAL NOT NULL, meta_json TEXT NOT NULL DEFAULT '{}', UNIQUE (ws, kind, text_hash)
);
CREATE TABLE IF NOT EXISTS tool_policies (
  ws TEXT NOT NULL, tool TEXT NOT NULL, policy_json TEXT NOT NULL, updated_at REAL NOT NULL,
  PRIMARY KEY (ws, tool)
);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ws TEXT NOT NULL, ts REAL NOT NULL, actor TEXT NOT NULL,
  action TEXT NOT NULL, detail_json TEXT NOT NULL
);
"""


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()


class Store:
    def __init__(self, path: str | None = None) -> None:
        self.path = path or get_settings().db_path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._conn.executescript(SCHEMA)
        if "detail" not in {column["name"] for column in self._conn.execute("PRAGMA table_info(events)")}:
            self._conn.execute("ALTER TABLE events ADD COLUMN detail TEXT")

    # -- helpers -----------------------------------------------------------------
    def _exec(self, sql: str, args: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, tuple(args))

    def _all(self, sql: str, args: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, tuple(args)).fetchall()]

    def _one(self, sql: str, args: Iterable[Any] = ()) -> dict[str, Any] | None:
        rows = self._all(sql, args)
        return rows[0] if rows else None

    # -- workspaces --------------------------------------------------------------
    def create_workspace(self, name: str, ws_id: str | None = None, api_key: str | None = None) -> tuple[dict[str, Any], str]:
        ws_id = ws_id or "ws_" + uuid.uuid4().hex[:10]
        key = api_key or "fb_" + secrets.token_urlsafe(24)
        self._exec(
            "INSERT INTO workspaces(id,name,api_key_hash,key_prefix,created_at) VALUES (?,?,?,?,?)",
            (ws_id, name, sha(key), key[:7], time.time()),
        )
        self.record_version(ws_id, "core policy loaded", None, "system")
        self.audit(ws_id, "system", "workspace.created", {"name": name})
        return self.get_workspace(ws_id) or {}, key

    def get_workspace(self, ws_id: str) -> dict[str, Any] | None:
        return self._one("SELECT id,name,key_prefix,created_at,settings_json FROM workspaces WHERE id=?", (ws_id,))

    def workspace_for_key(self, api_key: str) -> dict[str, Any] | None:
        return self._one("SELECT id,name,key_prefix,created_at,settings_json FROM workspaces WHERE api_key_hash=?", (sha(api_key),))

    def list_workspaces(self) -> list[dict[str, Any]]:
        return self._all("SELECT id,name,key_prefix,created_at FROM workspaces ORDER BY created_at")

    def rotate_key(self, ws_id: str) -> str:
        key = "fb_" + secrets.token_urlsafe(24)
        self._exec("UPDATE workspaces SET api_key_hash=?, key_prefix=? WHERE id=?", (sha(key), key[:7], ws_id))
        self.audit(ws_id, "admin", "workspace.key_rotated", {})
        return key

    # -- events ------------------------------------------------------------------
    def add_event(self, ws: str, ev: dict[str, Any], raw: str | None, *, private: bool = False, tool: dict | None = None) -> None:
        detail = {
            "message": None if private else mask_message(raw or ""),
            "private": private,
            "tool": None if private or not tool else mask_message(str(tool.get("name", ""))),
            "checks": [{"layer": f["layer"], "action": f["action"], "rule_id": f["rule_id"]}
                       for f in ev.get("findings", [])],
            "memory": ev.get("memory_trace"),
        }
        self._exec(
            "INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                ev["id"], ws, ev["ts"], ev["source"], ev["checkpoint"], ev.get("agent"), ev.get("session"),
                ev["decision"], ev.get("layer"), json.dumps(ev["threats"]), json.dumps(ev["rule_ids"]),
                ev["risk"], ev["latency_ms"], ev["excerpt"], ev["text_hash"], ev["policy_version"],
                raw if get_settings().STORE_RAW_PROMPTS and not private else None,
                json.dumps(detail) if raw is not None or private or tool else None,
            ),
        )

    def event_detail(self, ws: str, event_id: str) -> dict[str, Any] | None:
        row = self._one("SELECT detail, excerpt, text_hash FROM events WHERE ws=? AND id=?", (ws, event_id))
        if not row:
            return None
        if row["detail"]:
            saved = json.loads(row["detail"])
            return {**saved, "format": "private" if saved["private"] else "masked"}
        # Legacy events have previews only. Recover a matching saved fixture within this workspace.
        case = self._one("SELECT text FROM regression_cases WHERE ws=? AND text_hash=? LIMIT 1",
                         (ws, row["text_hash"]))
        return {"message": mask_message(case["text"] if case else row["excerpt"]),
                "format": "case" if case else "preview", "checks": [], "tool": None, "memory": None}

    def recent_events(self, ws: str, limit: int = 100, source: str | None = None) -> list[dict[str, Any]]:
        sql = ("SELECT id, ws, ts, source, checkpoint, agent, session, decision, layer, threats, rule_ids, "
               "risk, latency_ms, excerpt, text_hash, policy_version FROM events WHERE ws=?") + (" AND source=?" if source else "") + " ORDER BY ts DESC LIMIT ?"
        args: list[Any] = [ws] + ([source] if source else []) + [limit]
        rows = self._all(sql, args)
        for r in rows:
            r["threats"] = json.loads(r["threats"])
            r["rule_ids"] = json.loads(r["rule_ids"])
            r["excerpt"] = mask_message(r["excerpt"])
        return rows

    def event_stats(self, ws: str, since: float, sources: tuple[str, ...] = ("live", "playground")) -> dict[str, Any]:
        rows = self._all(
            "SELECT decision, COUNT(*) n, AVG(latency_ms) lat FROM events WHERE ws=? AND ts>=? AND source IN (SELECT value FROM json_each(?)) GROUP BY decision",
            (ws, since, json.dumps(list(sources))),
        )
        by = {r["decision"]: r["n"] for r in rows}
        total = sum(by.values())
        lat = self._all("SELECT latency_ms FROM events WHERE ws=? AND ts>=? AND source IN (SELECT value FROM json_each(?)) ORDER BY latency_ms", (ws, since, json.dumps(list(sources))))
        lats = [r["latency_ms"] for r in lat]
        p = lambda q: round(lats[min(len(lats) - 1, int(q * len(lats)))], 2) if lats else 0.0  # noqa: E731
        threats = self._all(
            "SELECT threats FROM events WHERE ws=? AND ts>=? AND source IN (SELECT value FROM json_each(?)) AND decision IN ('BLOCK','REVIEW')",
            (ws, since, json.dumps(list(sources))),
        )
        tcount: dict[str, int] = {}
        for t in threats:
            for c in json.loads(t["threats"]):
                tcount[c] = tcount.get(c, 0) + 1
        return {"total": total, "by_decision": by, "p50_ms": p(0.5), "p95_ms": p(0.95), "by_threat": tcount}

    # -- incidents ---------------------------------------------------------------
    def add_incident(self, ws: str, inc: dict[str, Any]) -> dict[str, Any]:
        inc = {"id": "inc_" + uuid.uuid4().hex[:10], "ts": time.time(), "status": "open", "rule_id": None, "notes": None, **inc}
        self._exec(
            "INSERT INTO incidents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (inc["id"], ws, inc["ts"], inc["threat_class"], inc["checkpoint"], inc.get("agent"), inc["excerpt"],
             inc["text_hash"], inc["status"], inc["origin"], int(inc["detected"]), inc.get("event_id"),
             inc.get("rule_id"), inc.get("case_id"), inc.get("notes")),
        )
        return inc

    def update_incident(self, inc_id: str, **fields: Any) -> None:
        if not fields:
            return
        cols = ",".join(f"{k}=?" for k in fields)
        self._exec(f"UPDATE incidents SET {cols} WHERE id=?", (*fields.values(), inc_id))

    def get_incident(self, inc_id: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM incidents WHERE id=?", (inc_id,))

    def list_incidents(self, ws: str, limit: int = 100) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM incidents WHERE ws=? ORDER BY ts DESC LIMIT ?", (ws, limit))

    # -- rules & versions --------------------------------------------------------
    def save_rule(self, ws: str, rule: dict[str, Any], decided_by: str | None = None) -> None:
        existing = self._one("SELECT id FROM rules WHERE id=?", (rule["id"],))
        if existing:
            self._exec(
                "UPDATE rules SET status=?, json=?, decided_at=?, decided_by=? WHERE id=?",
                (rule["status"], json.dumps(rule), time.time() if decided_by else None, decided_by, rule["id"]),
            )
        else:
            self._exec(
                "INSERT INTO rules VALUES (?,?,?,?,?,?,?)",
                (rule["id"], ws, rule["status"], json.dumps(rule), time.time(), None, None),
            )

    def list_rules(self, ws: str, status: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT json, decided_at, decided_by FROM rules WHERE ws=?" + (" AND status=?" if status else "") + " ORDER BY created_at DESC"
        rows = self._all(sql, (ws, status) if status else (ws,))
        out = []
        for r in rows:
            d = json.loads(r["json"])
            d["decided_at"], d["decided_by"] = r["decided_at"], r["decided_by"]
            out.append(d)
        return out

    def get_rule(self, rule_id: str) -> dict[str, Any] | None:
        r = self._one("SELECT json FROM rules WHERE id=?", (rule_id,))
        return json.loads(r["json"]) if r else None

    def current_version(self, ws: str) -> int:
        r = self._one("SELECT MAX(version) v FROM policy_versions WHERE ws=?", (ws,))
        return int(r["v"] or 0) if r else 0

    def record_version(self, ws: str, change: str, rule_id: str | None, actor: str) -> int:
        with self._lock:
            v = self.current_version(ws) + 1
            self._exec("INSERT INTO policy_versions VALUES (?,?,?,?,?,?)", (ws, v, time.time(), change, rule_id, actor))
            return v

    def versions(self, ws: str, limit: int = 50) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM policy_versions WHERE ws=? ORDER BY version DESC LIMIT ?", (ws, limit))

    # -- regression corpus -------------------------------------------------------
    def add_case(self, ws: str, kind: str, text: str, checkpoint: str, threat_class: str | None, origin: str, meta: dict | None = None) -> str | None:
        cid = "case_" + uuid.uuid4().hex[:10]
        try:
            self._exec(
                "INSERT INTO regression_cases VALUES (?,?,?,?,?,?,?,?,?,?)",
                (cid, ws, kind, threat_class, checkpoint, text, sha(text), origin, time.time(), json.dumps(meta or {})),
            )
            return cid
        except sqlite3.IntegrityError:
            row = self._one("SELECT id FROM regression_cases WHERE ws=? AND kind=? AND text_hash=?", (ws, kind, sha(text)))
            if row and origin in ("incident", "false_positive"):
                # A real incident promotes a seed case to a must-never-regress case.
                self._exec("UPDATE regression_cases SET origin=? WHERE id=?", (origin, row["id"]))
            return row["id"] if row else None

    def regression_case(self, ws: str, case_id: str) -> dict[str, Any] | None:
        return self._one("SELECT id, kind, checkpoint, origin, threat_class, text FROM regression_cases "
                         "WHERE ws=? AND id=?", (ws, case_id))

    def cases(self, ws: str, kind: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM regression_cases WHERE ws=?" + (" AND kind=?" if kind else "") + " ORDER BY created_at"
        rows = self._all(sql, (ws, kind) if kind else (ws,))
        for r in rows:
            r["meta"] = json.loads(r.pop("meta_json"))
        return rows

    # -- audit -------------------------------------------------------------------
    # -- tool privileges ---------------------------------------------------------
    def tool_policies(self, ws: str) -> list[dict[str, Any]]:
        return [json.loads(r["policy_json"]) for r in self._all("SELECT policy_json FROM tool_policies WHERE ws=? ORDER BY tool", (ws,))]

    def put_tool_policy(self, ws: str, policy: dict[str, Any]) -> None:
        self._exec("INSERT INTO tool_policies VALUES (?,?,?,?) ON CONFLICT(ws, tool) DO UPDATE SET policy_json=excluded.policy_json, updated_at=excluded.updated_at",
                   (ws, policy["tool"], json.dumps(policy), time.time()))

    def delete_tool_policy(self, ws: str, tool: str) -> None:
        self._exec("DELETE FROM tool_policies WHERE ws=? AND tool=?", (ws, tool))

    def audit(self, ws: str, actor: str, action: str, detail: dict[str, Any]) -> None:
        self._exec("INSERT INTO audit(ws,ts,actor,action,detail_json) VALUES (?,?,?,?,?)", (ws, time.time(), actor, action, json.dumps(detail)))

    def audit_log(self, ws: str, limit: int = 200) -> list[dict[str, Any]]:
        rows = self._all("SELECT * FROM audit WHERE ws=? ORDER BY id DESC LIMIT ?", (ws, limit))
        for r in rows:
            r["detail"] = json.loads(r.pop("detail_json"))
        return rows
