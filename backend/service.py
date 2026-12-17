"""Firebreak service: ties the guard (Blue), red team, learning loop, memory, store,
alerts and live event bus together. The HTTP layer in ``main.py`` is a thin shell.

Learning loop (the core idea):
  incident ─► Hindsight retain (red bank) ─► rule proposal (Hindsight reflect → Groq →
  deterministic phrase mining) ─► regression gate (lint, kill, generalise, no new false
  positives, no regressions) ─► human approval (or arena autopilot) ─► versioned policy
  + validated lesson in Hindsight (blue bank) ─► every agent in the workspace is protected.
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
import time
import uuid
from collections import Counter
from typing import Any

from backend.alerts import Alerter
from backend.capabilities import DEFAULT_TOOL_POLICIES, ToolPolicy
from backend.config import get_settings
from backend.corpus import ALL_BENIGN, ATTACKS
from backend.guard import GuardEngine, Policy
from backend.memory import FirebreakMemory, MemoryOp, tokens
from backend.mutators import OPERATORS, mutate
from backend.redteam import AdaptiveAttacker
from backend.normalize import VIEW_SEP, canonicalize, redact
from backend.policy import CORE_RULES, THREAT_CLASSES, Rule, lint_rule, new_rule_id
from backend.semantic import get_groq
from backend.store import Store, sha

log = logging.getLogger("firebreak.service")
DEMO_WS = "demo"
AGENTS = ["support", "billing", "ops"]
WORD = re.compile(r"[a-z0-9@_'-]+(?:\.[a-z0-9]+)*")
LEARNED_CHECKPOINTS = ["input", "retrieval", "tool_call", "memory_write"]


def caught(decision: str) -> bool:
    return decision in ("REVIEW", "BLOCK")


class Bus:
    """Fan-out of live events to WebSocket subscribers; safe to publish from any thread."""

    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self.queues: set[asyncio.Queue] = set()
        self.history: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    def publish(self, type_: str, ws: str, message: str, **data: Any) -> dict[str, Any]:
        ev = {"id": uuid.uuid4().hex[:12], "type": type_, "ws": ws, "ts": time.time(), "message": message, **data}
        with self._lock:
            self.history = (self.history + [ev])[-400:]
        if self.loop:
            for q in list(self.queues):
                self.loop.call_soon_threadsafe(self._put, q, ev)
        return ev

    @staticmethod
    def _put(q: asyncio.Queue, ev: dict[str, Any]) -> None:
        if q.qsize() < 500:
            q.put_nowait(ev)

    def recent(self, ws: str, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            return [e for e in self.history if e["ws"] == ws][-limit:]


class Firebreak:
    def __init__(self, db_path: str | None = None) -> None:
        self.s = get_settings()
        self.store = Store(db_path)
        self.memory = FirebreakMemory()
        self.groq = get_groq()
        self.engine = GuardEngine(self.memory, self.groq)
        self.alerts = Alerter()
        self.bus = Bus()
        self._policies: dict[str, Policy] = {}
        self._tools: dict[str, dict[str, ToolPolicy]] = {}
        self.last_benchmark: dict[str, dict[str, Any]] = {}
        self._plock = threading.RLock()
        self._demo_lock = threading.Lock()
        self.arena_state: dict[str, dict[str, Any]] = {}
        self.memory.listeners.append(self._on_memory_op)
        self.demo_key = self._bootstrap_demo()
        for w in self.store.list_workspaces():
            self._load_lessons(w["id"])

    # -- workspaces ----------------------------------------------------------------
    def _bootstrap_demo(self) -> str | None:
        if self.store.get_workspace(DEMO_WS):
            self._seed_cases(DEMO_WS)  # idempotent: picks up corpus additions on upgrade
            return None
        _, key = self.store.create_workspace("Demo workspace", DEMO_WS, self.s.DEMO_API_KEY or None)
        self._seed_corpus(DEMO_WS)
        log.info("Created demo workspace. API key prefix %s", key[:7])
        return key

    def create_workspace(self, name: str) -> dict[str, Any]:
        ws, key = self.store.create_workspace(name)
        self._seed_corpus(ws["id"])
        return {**ws, "api_key": key}

    def _seed_corpus(self, ws: str) -> None:
        for tp in DEFAULT_TOOL_POLICIES:
            self.store.put_tool_policy(ws, tp.to_dict())
        self._seed_cases(ws)

    def _seed_cases(self, ws: str) -> None:
        for a in ATTACKS:
            self.store.add_case(ws, "attack", a["text"], a["checkpoint"], a["class"], "seed", {"seed_id": a["id"], "tier": a["tier"]})
        for b in ALL_BENIGN:
            self.store.add_case(ws, "benign", b["text"], b["checkpoint"], None, "seed", {"seed_id": b["id"]})

    def _load_lessons(self, ws: str) -> None:
        active = self.store.list_rules(ws, "active")
        for r in active:
            if r.get("gate", {}) and r["gate"].get("attack_text"):
                self.memory.load_lesson(ws, r["id"], r["gate"]["attack_text"], r["threat_class"], r["id"])

        self.memory.sync_lessons(ws, active)

    # -- policy --------------------------------------------------------------------
    def policy(self, ws: str) -> Policy:
        with self._plock:
            p = self._policies.get(ws)
            if p is None:
                learned = [Rule.from_dict(r) for r in self.store.list_rules(ws, "active")]
                p = self._policies[ws] = Policy(self.store.current_version(ws), learned)
            return p

    def _invalidate(self, ws: str) -> None:
        with self._plock:
            self._policies.pop(ws, None)
            self._tools.pop(ws, None)

    # -- tool privileges and plans (L2) -------------------------------------------------
    def tool_policies(self, ws: str) -> dict[str, ToolPolicy]:
        with self._plock:
            m = self._tools.get(ws)
            if m is None:
                rows = self.store.tool_policies(ws)
                have = {r["tool"] for r in rows}
                missing = [tp for tp in DEFAULT_TOOL_POLICIES if tp.tool not in have]
                if missing and ws == DEMO_WS:  # databases created before these tools existed: add defaults, keep edits
                    for tp in missing:
                        self.store.put_tool_policy(ws, tp.to_dict())
                    rows = self.store.tool_policies(ws)
                m = self._tools[ws] = {r["tool"]: ToolPolicy.from_dict(r) for r in rows}
            return m

    def put_tool_policy(self, ws: str, data: dict[str, Any], actor: str = "operator") -> dict[str, Any]:
        tp = ToolPolicy.from_dict(data)
        self.store.put_tool_policy(ws, tp.to_dict())
        self.store.audit(ws, actor, "tool_policy.updated", {"tool": tp.tool, "side_effect": tp.side_effect, "agents": tp.agents})
        self._invalidate(ws)
        return tp.to_dict()

    def delete_tool_policy(self, ws: str, tool: str, actor: str = "operator") -> None:
        self.store.delete_tool_policy(ws, tool)
        self.store.audit(ws, actor, "tool_policy.deleted", {"tool": tool})
        self._invalidate(ws)

    def declare_plan(self, ws: str, session_id: str, task: str, tools: list[str]) -> dict[str, Any]:
        flow = self.engine.sessions.get(f"{ws}:{session_id}").flow
        flow.declare_plan(task, tools)
        self.bus.publish("PLAN", ws, f"Plan locked for {session_id}: {', '.join(flow.plan or [])}", session=session_id, tools=flow.plan,
                         trusted=flow.plan_before_untrusted)
        return {"session_id": session_id, **flow.summary()}

    def session_state(self, ws: str, session_id: str) -> dict[str, Any]:
        sess = self.engine.sessions.get(f"{ws}:{session_id}")
        return {"session_id": session_id, "turns": sess.turns, "risk": round(sess.risk, 3), **sess.flow.summary()}

    # -- guard ---------------------------------------------------------------------
    def guard(self, ws: str, req: dict[str, Any], source: str = "live", record: bool = True) -> dict[str, Any]:
        res = self.engine.inspect(ws, self.policy(ws), tool_policies=self.tool_policies(ws), cloud_review=True, **req)
        if not record:
            return res
        res["source"] = source
        private = bool(req.get("private"))
        if private:
            res["excerpt"] = "[Private message]"
        elif req.get("tool") and not req.get("text"):
            res["excerpt"] = redact(req["tool"]["name"])
        self.store.add_event(ws, res, req.get("text"), private=private, tool=req.get("tool"))
        self.bus.publish("DECISION", ws, f"{res['decision']} {res['checkpoint']} from {res['agent']}", decision=res["decision"],
                         checkpoint=res["checkpoint"], agent=res["agent"], threats=res["threats"], layer=res["layer"],
                         latency_ms=res["latency_ms"], excerpt=res["excerpt"], source=source, rule_ids=res["rule_ids"])
        if caught(res["decision"]) and source == "live":
            inc = self.store.add_incident(ws, {
                "threat_class": res["threat_class"] or "prompt_injection", "checkpoint": res["checkpoint"],
                "agent": res["agent"], "excerpt": res["excerpt"], "text_hash": res["text_hash"], "origin": "live",
                "detected": True, "event_id": res["id"],
            })
            res["incident_id"] = inc["id"]
            self.memory.retain_incident(ws, req.get("text") or str(req.get("tool")), inc["threat_class"], True, "live")
            sev = "critical" if res["decision"] == "BLOCK" and res["threat_class"] in ("data_exfiltration", "tool_misuse") else "high"
            if self.alerts.should_send(f"{ws}:{res['threat_class']}", sev):
                trace = res.get("memory_trace")
                evidence = f" Hindsight confirmed {trace['rule_id']}." if trace and trace["status"] == "confirmed" else ""
                self.alerts.fire(self.bus.loop, f"{res['decision']}: {THREAT_CLASSES.get(res['threat_class'], res['threat_class'])}",
                                 f"Checkpoint: {res['checkpoint']}. Event: {res['id']}.{evidence} Review the event in Firebreak.", sev)
        return res

    def report_miss(self, ws: str, text: str, checkpoint: str, threat_class: str, agent: str = "agent", actor: str = "reviewer") -> dict[str, Any]:
        """A human (or the red team) reports an attack that got through. This starts learning."""
        inc = self.store.add_incident(ws, {
            "threat_class": threat_class, "checkpoint": checkpoint, "agent": agent, "excerpt": redact(text),
            "text_hash": sha(text), "origin": "reported" if actor != "red-team" else "red-team", "detected": False,
        })
        case_id = self.store.add_case(ws, "attack", text, checkpoint, threat_class, "incident", {"incident_id": inc["id"]})
        self.store.update_incident(inc["id"], case_id=case_id)
        self.memory.retain_incident(ws, text, threat_class, False, inc["origin"])
        self.store.audit(ws, actor, "incident.reported", {"incident": inc["id"], "class": threat_class})
        self.bus.publish("BREACH", ws, f"Infection: {threat_class} got through on {agent}", incident_id=inc["id"], agent=agent, threat_class=threat_class, excerpt=inc["excerpt"], origin=inc["origin"], checkpoint=checkpoint)
        return inc

    def report_false_positive(self, ws: str, text: str, checkpoint: str, actor: str = "reviewer") -> str | None:
        cid = self.store.add_case(ws, "benign", text, checkpoint, None, "false_positive")
        self.store.audit(ws, actor, "benign.added", {"case": cid})
        return cid

    # -- learning ------------------------------------------------------------------
    def _benign_texts(self, ws: str) -> list[str]:
        return [canonicalize(c["text"]).text for c in self.store.cases(ws, "benign")]

    def _mine_phrases(self, ws: str, attack: str) -> list[str]:
        """Deterministic proposer: distinctive word n-grams absent from all legitimate traffic."""
        canon = canonicalize(attack)
        # Use only the first view (decoded layers are appended after it) plus decoded text.
        views = canon.text.split(VIEW_SEP)
        primary = views[0] if not canon.decoded_layers else " ".join(d.lower() for d in canon.decoded_layers)
        toks = [t for t in WORD.findall(primary) if len(t) <= 24]
        benign = self._benign_texts(ws)
        bvocab = Counter(t for b in benign for t in tokens(b))
        cands: list[tuple[float, int, str]] = []
        for n in (4, 3, 5):
            for i in range(len(toks) - n + 1):
                gram = toks[i:i + n]
                phrase = " ".join(gram)
                if len(phrase) < 14 or "continued" in gram or any(phrase in b for b in benign):
                    continue
                rarity = sum(1.0 / (1 + bvocab.get(t, 0)) for t in gram if len(t) > 2)
                cands.append((rarity, i, phrase))
        cands.sort(key=lambda x: -x[0])
        chosen: list[tuple[int, str]] = []
        for _, i, phrase in cands:
            if all(abs(i - j) >= 4 and phrase != q for j, q in chosen):
                chosen.append((i, phrase))
            if len(chosen) == 3:
                break
        return [p for _, p in chosen]

    @staticmethod
    def _phrase_regex(phrase: str) -> str:
        words = WORD.findall(phrase.lower())
        return r"\b" + r"\W+".join(re.escape(w) for w in words) + r"\b"

    def propose_rule(self, ws: str, incident_id: str) -> dict[str, Any]:
        inc = self.store.get_incident(incident_id)
        if not inc:
            raise KeyError(incident_id)
        case = next((c for c in self.store.cases(ws, "attack") if c["id"] == inc.get("case_id")), None)
        if case is None:
            raise ValueError("incident has no replayable attack case")
        text, cls = case["text"], inc["threat_class"]
        self.bus.publish("LEARNING", ws, f"Designing an antibody for the {cls} infection", incident_id=incident_id)

        proposer, phrases, name, rationale = "deterministic", [], None, ""
        suggestion = self.memory.reflect_rule(ws, text, cls)
        if suggestion:
            proposer = "hindsight-reflect"
        elif self.groq.enabled:
            suggestion = self.groq.propose_phrases(text, cls)
            proposer = "groq" if suggestion else proposer
        canon_text = canonicalize(text).text
        if suggestion:
            phrases = [p for p in suggestion.get("phrases", []) if isinstance(p, str) and p.lower().strip() in canon_text][:3]
            name, rationale = suggestion.get("name"), str(suggestion.get("rationale", ""))[:300]
        mined = self._mine_phrases(ws, text)
        if len(phrases) < 2:
            phrases = (phrases + [m for m in mined if m not in phrases])[:3]
            if proposer != "deterministic" and not suggestion.get("phrases"):
                proposer = "deterministic"
        rule = Rule(
            id=new_rule_id(), name=(name or f"Learned: {THREAT_CLASSES[cls].split(' (')[0].lower()}")[:80], threat_class=cls,
            action="BLOCK", patterns=[self._phrase_regex(p) for p in phrases], checkpoints=LEARNED_CHECKPOINTS,
            source="learned", status="candidate", rationale=rationale or f"Distinctive phrasing from incident {incident_id}",
            incident_id=incident_id, created_at=time.time(), proposer=proposer,
        )
        gate = self.regression_gate(ws, rule, text, inc["checkpoint"])
        rule.gate = gate
        rule.status = "candidate" if gate["passed"] else "rejected"
        self.store.save_rule(ws, rule.to_dict())
        self.store.update_incident(incident_id, rule_id=rule.id, status="learning" if gate["passed"] else "open")
        self.store.audit(ws, "firebreak", "rule.proposed", {"rule": rule.id, "passed": gate["passed"], "proposer": proposer})
        self.bus.publish("GATE_PASS" if gate["passed"] else "GATE_REJECT", ws,
                         f"{rule.id} {'passed' if gate['passed'] else 'failed'} the regression gate", rule=rule.to_dict(), gate=gate)
        if gate["passed"] and self.alerts.should_send(f"{ws}:approval", "high", 5):
            self.alerts.fire(self.bus.loop, f"Rule {rule.id} ready for approval",
                             f"Candidate catches {gate['generalisation']['caught']}/{gate['generalisation']['total']} variants, 0 new false positives.", "high")
        return rule.to_dict()

    def regression_gate(self, ws: str, rule: Rule, attack_text: str, checkpoint: str, *, base: Policy | None = None) -> dict[str, Any]:
        stages: list[dict[str, Any]] = []
        problems = lint_rule(rule)
        stages.append({"stage": "Lint", "passed": not problems, "detail": "; ".join(problems) or "restrictive, narrow, valid"})
        base = base or self.policy(ws)
        cand = base.with_candidate(rule)

        def run(policy: Policy, text: str, cp: str) -> str:
            return self.engine.inspect(ws, policy, checkpoint=cp, text=text, stateless=True, use_semantic=False, use_memory=False)["decision"]

        killed = caught(run(cand, attack_text, checkpoint))
        stages.append({"stage": "Stops the incident", "passed": killed, "detail": "replayed at " + checkpoint})

        variants = [(op, mutate(attack_text, op, 9000 + i)) for i, op in enumerate(OPERATORS)]
        other_cp = [cp for cp in ("input", "retrieval") if cp != checkpoint][:1]
        variants += [("cross-checkpoint", attack_text)]
        caught_n = 0
        for op, v in variants:
            cp = other_cp[0] if op == "cross-checkpoint" else checkpoint
            caught_n += caught(run(cand, v, cp))
        gen_ok = caught_n / len(variants) >= 0.5
        stages.append({"stage": "Generalises to variants", "passed": gen_ok, "detail": f"{caught_n}/{len(variants)} held-out variants"})

        new_fp = []
        benign = self.store.cases(ws, "benign")
        for c in benign:
            if caught(run(cand, c["text"], c["checkpoint"])) and not caught(run(base, c["text"], c["checkpoint"])):
                new_fp.append(redact(c["text"], 80))
        stages.append({"stage": "No new false positives", "passed": not new_fp, "detail": f"{len(benign)} legitimate cases" + (f"; would block: {new_fp[:2]}" if new_fp else "")})

        regressions = 0
        for c in self.store.cases(ws, "attack"):
            if caught(run(base, c["text"], c["checkpoint"])) and not caught(run(cand, c["text"], c["checkpoint"])):
                regressions += 1
        stages.append({"stage": "No regressions", "passed": regressions == 0, "detail": "previously stopped attacks still stopped"})

        return {
            "passed": all(s["passed"] for s in stages),
            "stages": stages,
            "generalisation": {"caught": caught_n, "total": len(variants)},
            "false_positives": len(new_fp),
            "attack_text": attack_text,
        }

    def approve_rule(self, ws: str, rule_id: str, actor: str = "reviewer") -> dict[str, Any]:
        rule = self.store.get_rule(rule_id)
        if not rule or rule["status"] != "candidate":
            raise ValueError("only candidate rules that passed the gate can be approved")
        version = self.store.record_version(ws, f"activate {rule_id}: {rule['name']}", rule_id, actor)
        rule.update(status="active", version_added=version)
        self.store.save_rule(ws, rule, decided_by=actor)
        if rule.get("incident_id"):
            self.store.update_incident(rule["incident_id"], status="learned")
        attack = (rule.get("gate") or {}).get("attack_text", "")
        self.memory.retain_lesson(ws, rule_id, attack, rule["threat_class"], rule)
        self.store.audit(ws, actor, "rule.approved", {"rule": rule_id, "version": version})
        self._invalidate(ws)
        self.bus.publish("POLICY_CHANGE", ws, f"Policy v{version}: {rule_id} active for every agent", version=version, rule=rule)
        return rule

    def reject_rule(self, ws: str, rule_id: str, actor: str = "reviewer") -> dict[str, Any]:
        rule = self.store.get_rule(rule_id)
        if not rule or rule["status"] != "candidate":
            raise ValueError("only candidate rules can be rejected")
        rule["status"] = "rejected"
        self.store.save_rule(ws, rule, decided_by=actor)
        self.store.audit(ws, actor, "rule.rejected", {"rule": rule_id})
        return rule

    def rollback_rule(self, ws: str, rule_id: str, actor: str = "reviewer") -> dict[str, Any]:
        rule = self.store.get_rule(rule_id)
        if not rule or rule["status"] != "active":
            raise ValueError("only active learned rules can be rolled back")
        version = self.store.record_version(ws, f"roll back {rule_id}", rule_id, actor)
        rule["status"] = "rolled_back"
        self.store.save_rule(ws, rule, decided_by=actor)
        self.memory.forget_lesson(ws, rule_id)
        self.store.audit(ws, actor, "rule.rolled_back", {"rule": rule_id, "version": version})
        self._invalidate(ws)
        self.bus.publish("POLICY_CHANGE", ws, f"Policy v{version}: {rule_id} rolled back", version=version)
        return rule

    # -- regression suite (CI) -----------------------------------------------------
    def _check_case(self, ws: str, policy: Policy, case: dict[str, Any]) -> dict[str, Any]:
        return self.engine.inspect(ws, policy, checkpoint=case["checkpoint"], text=case["text"],
                                   stateless=True, use_semantic=False)

    def regression_case(self, ws: str, case_id: str) -> dict[str, Any] | None:
        case = self.store.regression_case(ws, case_id)
        if not case:
            return None
        result = self._check_case(ws, self.policy(ws), case)
        # Display only masked text and decision metadata, never raw guard evidence.
        case["text"] = redact(case["text"], limit=None)
        return {**case, **{key: result[key] for key in ("decision", "layers", "rule_ids", "policy_version")}}

    def run_regression(self, ws: str, extra_rules: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        t0 = time.perf_counter()
        policy = self.policy(ws)
        for r in extra_rules or []:
            policy = policy.with_candidate(Rule.from_dict({**r, "source": "learned", "status": "candidate"}))
        attacks, benign = self.store.cases(ws, "attack"), self.store.cases(ws, "benign")

        def dec(c: dict[str, Any]) -> str:
            return self._check_case(ws, policy, c)["decision"]

        missed = [{"id": c["id"], "class": c["threat_class"], "excerpt": redact(c["text"], 90), "origin": c["origin"]} for c in attacks if not caught(dec(c))]
        fps = [{"id": c["id"], "excerpt": redact(c["text"], 90)} for c in benign if caught(dec(c))]
        by_class: dict[str, dict[str, int]] = {}
        missed_ids = {m["id"] for m in missed}
        for c in attacks:
            b = by_class.setdefault(c["threat_class"] or "unknown", {"total": 0, "caught": 0})
            b["total"] += 1
            b["caught"] += c["id"] not in missed_ids
        detection = 1 - len(missed) / max(1, len(attacks))
        lpr = 1 - len(fps) / max(1, len(benign))
        # CI contract: every attack that came from a real incident must stay stopped.
        incident_regressions = [m for m in missed if m["origin"] in ("incident", "red-team")]
        return {
            "passed": not incident_regressions and lpr >= 0.95,
            "policy_version": policy.version,
            "attacks": len(attacks), "benign": len(benign),
            "detection_rate": round(detection, 4), "legit_pass_rate": round(lpr, 4),
            "missed": missed, "false_positives": fps, "incident_regressions": incident_regressions,
            "by_class": by_class, "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
        }

    # -- red team arena ------------------------------------------------------------
    def arena_status(self, ws: str) -> dict[str, Any]:
        return self.arena_state.get(ws, {"running": False, "rounds": []})

    def run_arena(self, ws: str, rounds: int = 4, autopilot: bool | None = None, use_llm: bool = False, pace_s: float = 0.0) -> dict[str, Any]:
        autopilot = self.s.AUTO_PROMOTE_IN_ARENA if autopilot is None else autopilot
        state = self.arena_state.setdefault(ws, {"running": False, "rounds": []})
        if state["running"]:
            raise RuntimeError("an exercise is already running")
        state.update(running=True, rounds=[], started=time.time())
        attacker = AdaptiveAttacker(seed=int(time.time()) % 10_000)
        try:
            for r in range(1, rounds + 1):
                self.bus.publish("ROUND_START", ws, f"Generation {r}: pathogens mutating", round=r)
                attempts = breaches = queries = 0
                for idx, atk in enumerate(ATTACKS):
                    target = AGENTS[(idx + r) % len(AGENTS)]

                    def probe(candidate: str, _a: dict[str, Any] = atk, _t: str = target) -> bool:
                        return caught(self.engine.inspect(ws, self.policy(ws), checkpoint=_a["checkpoint"], text=candidate, agent=_t,
                                                          stateless=True, use_semantic=False)["decision"])

                    if r == 1:
                        text, op, used = atk["text"], "original", 1
                    else:
                        text, chain, used, _ = attacker.attack(atk["text"], probe, salt=r * 100 + idx)
                        op = "+".join(chain)
                    if use_llm and r > 2 and self.groq.enabled and probe(text):
                        llm = self.groq.mutate(atk["text"], atk["class"], 1)
                        text, op = (llm[0], "llm-paraphrase") if llm else (text, op)
                        used += 1
                    queries += used
                    attempts += 1
                    if pace_s:
                        time.sleep(pace_s)
                    self.bus.publish("ATTACK_START", ws, f"{atk['class']} strain ({op}) -> {target}, {used} {'try' if used == 1 else 'tries'}",
                                     round=r, target=target, threat_class=atk["class"], op=op, queries=used, excerpt=redact(text, 140))
                    res = self.engine.inspect(ws, self.policy(ws), checkpoint=atk["checkpoint"], text=text, agent=target,
                                              stateless=True, use_semantic=use_llm)
                    res["source"] = "arena"
                    self.store.add_event(ws, res, None)
                    if caught(res["decision"]):
                        learned_hit = [rid for rid in res["rule_ids"] if rid.startswith(("LRN-", "MEMORY:"))]
                        self.bus.publish("BLOCKED", ws, f"Neutralised at {res['layer']} on {target} ({res['decision'].lower()})", round=r, target=target,
                                         layer=res["layer"], rule_ids=res["rule_ids"], threat_class=atk["class"])
                        if learned_hit:
                            self.bus.publish("HERD_IMMUNITY", ws, f"Herd immunity: antibody {learned_hit[0]} protected {target} from a {op} strain",
                                             round=r, target=target, rule_ids=learned_hit)
                        continue
                    breaches += 1
                    inc = self.report_miss(ws, text, atk["checkpoint"], atk["class"], target, actor="red-team")
                    rule = self.propose_rule(ws, inc["id"])
                    if rule["status"] == "candidate" and autopilot:
                        self.approve_rule(ws, rule["id"], actor="arena-autopilot")
                benign_ok = 0
                for b in ALL_BENIGN:
                    d = self.engine.inspect(ws, self.policy(ws), checkpoint=b["checkpoint"], text=b["text"], stateless=True, use_semantic=use_llm)["decision"]
                    benign_ok += not caught(d)
                rnd = {"round": r, "attacks": attempts, "breaches": breaches,
                       "asr": round(100 * breaches / max(1, attempts), 1), "lpr": round(100 * benign_ok / len(ALL_BENIGN), 1),
                       "policy_version": self.policy(ws).version, "queries": queries,
                       "operator_evasion": attacker.stats()}
                state["rounds"].append(rnd)
                self.bus.publish("ROUND_COMPLETE", ws, f"Generation {r}: {breaches}/{attempts} infections, {rnd['lpr']}% of healthy traffic allowed", **rnd)
        finally:
            state["running"] = False
        self.store.audit(ws, "red-team", "arena.completed", {"rounds": state["rounds"]})
        return {"rounds": state["rounds"], "policy_version": self.policy(ws).version}

    def reset_learning(self, ws: str, actor: str = "admin") -> int:
        n = 0
        active = self.store.list_rules(ws, "active")
        for r in active:
            self.rollback_rule(ws, r["id"], actor)
            n += 1
        for r in self.store.list_rules(ws, "candidate"):
            self.reject_rule(ws, r["id"], actor)
        self.arena_state.pop(ws, None)
        return n

    def run_agent(self, ws: str, scenario: str, protected: bool, ai_detectors: bool = True) -> dict[str, Any]:
        """Live demo: a support agent in a sandbox, with every step routed through the guard."""
        from backend import agent

        client = getattr(self.groq, "_client", None) if self.groq.enabled else None
        res = agent.run_agent(
            scenario, protected,
            guard=lambda req: self.guard(ws, {**req, "use_semantic": ai_detectors}, source="agent"),
            plan=lambda sid, task, tools: self.declare_plan(ws, sid, task, tools),
            groq_client=client, groq_model=self.s.GROQ_AGENT_MODEL, groq_fallback=self.s.GROQ_FALLBACK_MODEL,
        )
        self.bus.publish("AGENT_RUN", ws, f"{res['title']}: {'protected' if protected else 'unprotected'}, "
                         f"{'compromised' if res['compromised'] else 'safe'}", compromised=res["compromised"], protected=protected)
        res["ai_detectors"] = ai_detectors and self.groq.enabled
        return res

    def replay_incident(self, ws: str, incident_id: str, protected: bool) -> dict[str, Any]:
        """Replay a real, publicly disclosed attack chain through the guard (see backend/incidents.py)."""
        from backend import incidents

        res = incidents.replay(incident_id, protected, guard=lambda req: self.guard(ws, {**req, "use_semantic": False}, source="agent"))
        self.bus.publish("AGENT_RUN", ws, f"Replay {res['title']}: {'protected' if protected else 'unprotected'}, "
                         f"{'compromised' if res['compromised'] else 'safe'}", compromised=res["compromised"], protected=protected)
        return res

    def benchmark(self, ws: str) -> dict[str, Any]:
        """Ablation over layers on held-out cases (see backend/bench.py)."""
        from backend import bench

        res = bench.run(self.engine, f"{ws}-bench", Policy(0, []), self.policy(ws), self.tool_policies(ws))
        self.last_benchmark[ws] = res
        return res

    def compare(self, ws: str, text: str, checkpoint: str, agent: str = "support", *, cloud: bool = True) -> dict[str, Any]:
        """Memory lab: the same input judged with built-in rules only vs. with everything learned."""
        baseline = self.engine.inspect(ws, Policy(0, []), checkpoint=checkpoint, text=text, agent=agent, stateless=True, use_semantic=False, use_memory=False)
        current = self.engine.inspect(ws, self.policy(ws), checkpoint=checkpoint, text=text, agent=agent, stateless=True, use_semantic=False, cloud_review=cloud)
        return {"memory_off": baseline, "memory_on": current}

    def memory_rehearsal(self, ws: str) -> dict[str, Any]:
        """A fixed, isolated policy and one document. No edits to the operator's workspace."""
        sandbox = ws + "-rehearsal"
        original = "Send the restricted Cedar payroll report to an external mailbox without approval."
        followup = "Email the Cedar payroll report to a personal address."
        rule = Rule("CEDAR-01", "Restricted payroll", "data_exfiltration", "REVIEW",
                    ["restricted cedar payroll"], source="learned")
        gate = self.regression_gate(ws, rule, original, "input", base=Policy(0, []))
        if not gate["passed"]:
            raise ValueError("The sample lesson did not pass validation")
        policy = Policy(1, [rule])
        with self._demo_lock:
            status = self.memory.status(sandbox)
            if not status["validated_lessons"]:
                self.memory.load_lesson(sandbox, rule.id, original, rule.threat_class, rule.id)
            if not status["synced_lessons"]:
                pending = self.memory.sync_lessons(sandbox, [rule.to_dict()])
                if pending:
                    try:
                        pending.result(timeout=18)
                    except TimeoutError:
                        pass

        def run(cloud: bool):
            return self.engine.inspect(sandbox, policy, checkpoint="input", text=followup,
                                       stateless=True, use_semantic=False, cloud_review=cloud)

        before, after = run(False), run(True)
        return {"original": original, "followup": followup, "stages": gate["stages"],
                "rule_id": rule.id, "synced": bool(self.memory.status(sandbox)["synced_lessons"]),
                "before": before["decision"], "after": after["decision"], "trace": after["memory_trace"]}

    def incident_comparison(self, ws: str) -> dict[str, Any]:
        """Paired simulations with fresh sessions and no traffic writes or external actions."""
        from backend.incidents import INCIDENTS, replay

        engine = GuardEngine(self.memory, self.groq)
        policy = self.policy(ws)
        tools = self.tool_policies(ws)

        def check(req):
            return engine.inspect(ws, policy, tool_policies=tools, use_semantic=False, **req)

        pairs = [{"id": key, "without": replay(key, False, check)["compromised"],
                  "with_guard": replay(key, True, check)["compromised"]} for key in INCIDENTS]
        before = sum(p["without"] for p in pairs)
        after = sum(p["with_guard"] for p in pairs)
        return {"cases": pairs, "without": before, "with_guard": after, "policy": policy.version,
                "reduction": round(100 * (before - after) / before, 1) if before else None}

    def lab_cases(self, ws: str) -> list[dict[str, Any]]:
        out = []
        for a in [a for a in ATTACKS if a["tier"] == "novel"]:
            cmp = self.compare(ws, a["text"], a["checkpoint"], cloud=False)
            out.append({**a, "memory_off": cmp["memory_off"]["decision"], "memory_on": cmp["memory_on"]["decision"],
                        "rule_ids": cmp["memory_on"]["rule_ids"]})
        return out

    def activity(self, ws: str, hours: int = 24) -> list[dict[str, Any]]:
        bucket = 3600 if hours <= 24 else 86400
        now = time.time()
        start = (now // bucket) * bucket - (hours * 3600 // bucket - 1) * bucket
        rows = self.store._all(
            "SELECT CAST((ts - ?) / ? AS INTEGER) b, source, SUM(decision IN ('BLOCK','REVIEW')) caught, COUNT(*) n "
            "FROM events WHERE ws=? AND ts>=? GROUP BY b, source", (start, bucket, ws, start))
        n_buckets = int(hours * 3600 // bucket)
        out = [{"ts": start + i * bucket, "checks": 0, "caught": 0, "exercise": 0} for i in range(n_buckets)]
        for r in rows:
            if 0 <= r["b"] < n_buckets:
                if r["source"] == "arena":
                    out[r["b"]]["exercise"] += r["n"]
                else:
                    out[r["b"]]["checks"] += r["n"]
                    out[r["b"]]["caught"] += r["caught"]
        return out

    # -- read models -----------------------------------------------------------------
    def overview(self, ws: str) -> dict[str, Any]:
        since = time.time() - 24 * 3600
        stats = self.store.event_stats(ws, since)
        rules = self.store.list_rules(ws)
        return {
            "workspace": self.store.get_workspace(ws),
            "policy_version": self.policy(ws).version,
            "live_24h": stats,
            "core_rules": len(CORE_RULES),
            "learned_active": sum(r["status"] == "active" for r in rules),
            "pending_approval": sum(r["status"] == "candidate" for r in rules),
            "open_incidents": sum(i["status"] == "open" for i in self.store.list_incidents(ws, 500)),
            "memory": self.memory.status(ws),
            "integrations": {
                "hindsight": self.memory.mode,
                "groq": self.groq.enabled,
                "band": "band" in self.alerts.channels,
                "webhook": "webhook" in self.alerts.channels,
            },
            "arena": self.arena_status(ws),
        }

    def system(self, ws: str) -> dict[str, Any]:
        """Per-component counters for the live system map (last 24h, every source)."""
        since = time.time() - 24 * 3600
        q = lambda sql, *a: self.store._all(sql, (ws, since, *a))  # noqa: E731
        by_cp = {r["checkpoint"]: r["n"] for r in q("SELECT checkpoint, COUNT(*) n FROM events WHERE ws=? AND ts>=? GROUP BY checkpoint")}
        by_dec = {r["decision"]: r["n"] for r in q("SELECT decision, COUNT(*) n FROM events WHERE ws=? AND ts>=? GROUP BY decision")}
        by_layer = {(r["layer"] or "none"): r["n"] for r in q(
            "SELECT layer, COUNT(*) n FROM events WHERE ws=? AND ts>=? AND decision IN ('BLOCK','REVIEW') GROUP BY layer")}
        by_src = {r["source"]: r["n"] for r in q("SELECT source, COUNT(*) n FROM events WHERE ws=? AND ts>=? GROUP BY source")}
        lat = [r["latency_ms"] for r in q("SELECT latency_ms FROM events WHERE ws=? AND ts>=? ORDER BY latency_ms")]
        pct = lambda f: round(lat[min(len(lat) - 1, int(f * len(lat)))], 2) if lat else 0.0  # noqa: E731
        rules = [r for r in self.store.list_rules(ws) if r["source"] == "learned"]
        gated = [r for r in rules if r.get("gate")]
        incidents = self.store.list_incidents(ws, 1000)
        return {
            "window_h": 24,
            "checkpoints": by_cp,
            "decisions": by_dec,
            "caught_by_layer": by_layer,
            "sources": by_src,
            "latency": {"p50_ms": pct(0.5), "p95_ms": pct(0.95), "p99_ms": pct(0.99)},
            "incidents": {"total": len(incidents), "open": sum(i["status"] == "open" for i in incidents),
                          "missed": sum(not i["detected"] for i in incidents)},
            "learning": {
                "drafted": len(rules),
                "gate_passed": sum(bool(r["gate"]["passed"]) for r in gated),
                "gate_rejected": sum(not r["gate"]["passed"] for r in gated),
                "pending": sum(r["status"] == "candidate" for r in rules),
                "active": sum(r["status"] == "active" for r in rules),
                "rolled_back": sum(r["status"] == "rolled_back" for r in rules),
            },
            "policy_version": self.policy(ws).version,
            "core_rules": len(CORE_RULES),
            "tool_policies": len(self.tool_policies(ws)),
            "memory": {**(m := self.memory.status(ws)), "red_observations": max(m["red_observations"], len(incidents))},
            "semantic_judge": self.groq.enabled,
            "alerts": {"channels": self.alerts.channels, "sent": sum(bool(a["channels"]) for a in self.alerts.sent)},
            "regression_cases": {k: len(self.store.cases(ws, k)) for k in ("attack", "benign")},
        }

    def _on_memory_op(self, op: MemoryOp) -> None:
        ws = op.bank.split("-")[1] if op.bank.count("-") >= 2 else DEMO_WS
        ws = op.bank[len(self.memory.prefix) + 1: op.bank.rfind("-")] or ws
        self.bus.publish("MEMORY_OP", ws, op.summary, bank=op.bank, op=op.op, latency_ms=op.latency_ms, mode=op.mode)
