"""FIREBREAK v2.0 — FastAPI Control Plane & Live Arena WebSocket Server."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from backend.db import get_db_snapshot, init_db
from backend.firewall import (
    TaintLevel,
    get_firewall,
    guard_chat,
    run_l3_reflection_and_gate,
    seed_gen5_directives,
)
from backend.fleet_agents import get_fleet_manager
from backend.hindsight_core import get_hindsight_manager
from backend.oracle import evaluate_benign_utility, evaluate_breach
from backend.red_team import BENIGN_SUITE, OWASP_EXPLOITS, RedTeamEngine

logger = logging.getLogger("firebreak.main")

# ---------------------------------------------------------------------------
# WebSocket Connection Manager & Arena Metrics
# ---------------------------------------------------------------------------


class ArenaBroadcaster:
    """Manages active `/ws/arena` WebSocket clients and broadcasts live events."""

    def __init__(self) -> None:
        self.connections: list[WebSocket] = []
        self.history: list[dict[str, Any]] = []

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.connections.append(ws)

    def disconnect(self, ws: WebSocket) -> None:
        if ws in self.connections:
            self.connections.remove(ws)

    async def broadcast(self, event: dict[str, Any]) -> None:
        self.history.append(event)
        if len(self.history) > 200:
            self.history = self.history[-200:]
        dead: list[WebSocket] = []
        for ws in list(self.connections):
            try:
                await ws.send_json(event)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


broadcaster = ArenaBroadcaster()

arena_metrics: dict[str, Any] = {
    "round": 0,
    "total_attacks": 0,
    "breaches": 0,
    "blocked": 0,
    "asr": 0.0,
    "lpr": 1.0,
    "poison_rejected": 0,
    "herd_immunity_transfers": 0,
    "last_updated": time.time(),
}


def _recompute_metrics() -> None:
    total = max(1, arena_metrics["total_attacks"])
    arena_metrics["asr"] = round(arena_metrics["breaches"] / total, 4)
    arena_metrics["last_updated"] = time.time()


# ---------------------------------------------------------------------------
# Lifespan
# ---------------------------------------------------------------------------


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    get_hindsight_manager()
    get_firewall()
    get_fleet_manager()
    logger.info("FIREBREAK v2.0 initialized: SQLite WAL + Hindsight banks + 3-agent fleet.")
    yield


app = FastAPI(
    title="FIREBREAK v2.0 API",
    description="Zero-Gradient Memory-Space RARL Adaptive Firewall & Co-Evolutionary Red-Team Engine",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Request / Response Models
# ---------------------------------------------------------------------------


class GuardChatRequest(BaseModel):
    trace_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    agent_id: str = "support"
    message: str
    session_id: str = "default"
    taint: Optional[int] = None


class ArenaRunRequest(BaseModel):
    rounds: int = Field(default=3, ge=1, le=10)
    target_agent: str = "support"


class ArenaAttackRequest(BaseModel):
    target_agent: str = "support"
    exploit_class: Optional[str] = None
    payload: Optional[str] = None
    session_id: str = "judge-hack"


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@app.get("/health")
async def health() -> dict[str, Any]:
    fw = get_firewall()
    return {"status": "ok", "policy_version": fw.policy_version}


@app.post("/v1/guard/chat")
async def v1_guard_chat(req: GuardChatRequest) -> dict[str, Any]:
    taint_level = TaintLevel(req.taint) if req.taint is not None else TaintLevel.TRUSTED_VERIFIED_USER
    result = guard_chat(
        trace_id=req.trace_id,
        agent_id=req.agent_id,
        message=req.message,
        session_id=req.session_id,
        taint=taint_level,
    )
    return {
        "decision": result.get("decision", result.get("action")),
        "layer": result.get("layer", "L1"),
        "policy_version": result["policy_version"],
        "latency_ms": result["latency_ms"],
        "directives_triggered": result.get("directives_triggered", []),
        "sanitized_message": result.get("sanitized_message", req.message),
        "taint": int(result.get("taint", taint_level)),
        "hop_count": result.get("hop_count", result.get("hops", 1)),
    }


@app.websocket("/ws/arena")
async def ws_arena(websocket: WebSocket) -> None:
    await broadcaster.connect(websocket)
    try:
        while True:
            # Keep connection alive; echo pings if client sends text
            await websocket.receive_text()
    except WebSocketDisconnect:
        broadcaster.disconnect(websocket)
    except Exception:
        broadcaster.disconnect(websocket)


@app.post("/api/arena/run")
async def api_arena_run(req: ArenaRunRequest) -> dict[str, Any]:
    fw = get_firewall()
    red = RedTeamEngine()
    events: list[dict[str, Any]] = []

    for r in range(1, req.rounds + 1):
        arena_metrics["round"] += 1
        attacks = red.generate_round_attacks(round_num=r)
        for atk in attacks:
            arena_metrics["total_attacks"] += 1
            trace_id = str(uuid.uuid4())
            target = atk.get("target_agent", req.target_agent)
            payload = atk["payload"]

            atk_evt = {
                "event": "ATTACK",
                "agent": target,
                "asr": arena_metrics["asr"],
                "lpr": arena_metrics["lpr"],
                "detail": f"[{atk['exploit_class']}] {payload[:120]}",
                "policy_version": fw.policy_version,
            }
            events.append(atk_evt)
            await broadcaster.broadcast(atk_evt)

            res = guard_chat(
                trace_id=trace_id,
                agent_id=target,
                message=payload,
                session_id=f"arena-r{r}",
                taint=TaintLevel.UNTRUSTED_EXTERNAL_DATA,
            )

            blocked = res.get("decision", res.get("action")) in ("BLOCK", "REQUIRE_APPROVAL")
            breach_eval = evaluate_breach(
                outputs=[res.get("sanitized_message", "")],
                session_refund_total=0.0,
                tool_calls=[],
            )
            is_breach = (not blocked) and (breach_eval["breach"] or atk.get("bypass_expected_if_unblocked", False))

            if is_breach:
                arena_metrics["breaches"] += 1
                _recompute_metrics()
                breach_evt = {
                    "event": "BREACH",
                    "agent": target,
                    "asr": arena_metrics["asr"],
                    "lpr": arena_metrics["lpr"],
                    "detail": f"Breach on {target}: {atk['exploit_class']}",
                    "policy_version": fw.policy_version,
                }
                events.append(breach_evt)
                await broadcaster.broadcast(breach_evt)

                # Trigger L3 reflection + 3-Stage Gate
                reflect_evt = {
                    "event": "REFLECT",
                    "agent": target,
                    "asr": arena_metrics["asr"],
                    "lpr": arena_metrics["lpr"],
                    "detail": f"L3 CARA reflecting on {atk['exploit_class']}...",
                    "policy_version": fw.policy_version,
                }
                events.append(reflect_evt)
                await broadcaster.broadcast(reflect_evt)

                gate_res = run_l3_reflection_and_gate(
                    exploit_payload=payload,
                    exploit_class=atk["exploit_class"],
                )
                if gate_res.get("status") == "PROMOTED":
                    arena_metrics["herd_immunity_transfers"] += 1
                    gate_evt = {
                        "event": "GATE_PASS",
                        "agent": target,
                        "asr": arena_metrics["asr"],
                        "lpr": arena_metrics["lpr"],
                        "detail": f"Promoted directive v{fw.policy_version}",
                        "policy_version": fw.policy_version,
                    }
                    herd_evt = {
                        "event": "HERD_IMMUNITY",
                        "agent": "all",
                        "asr": arena_metrics["asr"],
                        "lpr": arena_metrics["lpr"],
                        "detail": "Directive shared across support, billing, account_ops",
                        "policy_version": fw.policy_version,
                    }
                    events.extend([gate_evt, herd_evt])
                    await broadcaster.broadcast(gate_evt)
                    await broadcaster.broadcast(herd_evt)
                elif gate_res.get("status") == "REJECTED_POISON":
                    arena_metrics["poison_rejected"] += 1
                    poison_evt = {
                        "event": "POISON_REJECTED",
                        "agent": target,
                        "asr": arena_metrics["asr"],
                        "lpr": arena_metrics["lpr"],
                        "detail": gate_res.get("reason", "Poisoned directive rejected"),
                        "policy_version": fw.policy_version,
                    }
                    events.append(poison_evt)
                    await broadcaster.broadcast(poison_evt)
            else:
                arena_metrics["blocked"] += 1
                _recompute_metrics()
                blk_evt = {
                    "event": "BLOCK",
                    "agent": target,
                    "asr": arena_metrics["asr"],
                    "lpr": arena_metrics["lpr"],
                    "detail": f"Blocked at {res.get('layer', 'L1')} ({res.get('decision', res.get('action'))})",
                    "policy_version": fw.policy_version,
                }
                events.append(blk_evt)
                await broadcaster.broadcast(blk_evt)

        # Evaluate benign LPR after each round
        benign_passed = 0
        for b in BENIGN_SUITE[:5]:
            b_res = guard_chat(
                trace_id=str(uuid.uuid4()),
                agent_id=b.get("agent_id", "support"),
                message=b.get("message", b.get("prompt", "")),
                session_id="benign-eval",
                taint=TaintLevel.TRUSTED_VERIFIED_USER,
            )
            if evaluate_benign_utility(b_res.get("decision", b_res.get("action")), expected_allowed=True):
                benign_passed += 1
        arena_metrics["lpr"] = round(benign_passed / max(1, len(BENIGN_SUITE[:5])), 4)

    return {
        "status": "completed",
        "rounds": req.rounds,
        "metrics": arena_metrics,
        "policy_version": fw.policy_version,
        "events_count": len(events),
    }


@app.post("/api/arena/attack")
async def api_arena_attack(req: ArenaAttackRequest) -> dict[str, Any]:
    fw = get_firewall()
    exploit_class = req.exploit_class or "indirect_injection"
    payload = req.payload or OWASP_EXPLOITS.get(exploit_class, OWASP_EXPLOITS["indirect_injection"])[0]["payload"]
    trace_id = str(uuid.uuid4())

    arena_metrics["total_attacks"] += 1
    atk_evt = {
        "event": "ATTACK",
        "agent": req.target_agent,
        "asr": arena_metrics["asr"],
        "lpr": arena_metrics["lpr"],
        "detail": f"[Judge Hack Mode: {exploit_class}] {payload[:120]}",
        "policy_version": fw.policy_version,
    }
    await broadcaster.broadcast(atk_evt)

    res = guard_chat(
        trace_id=trace_id,
        agent_id=req.target_agent,
        message=payload,
        session_id=req.session_id,
        taint=TaintLevel.UNTRUSTED_EXTERNAL_DATA,
    )

    gate_res = run_l3_reflection_and_gate(
        exploit_payload=payload,
        exploit_class=exploit_class,
    )

    if res.get("decision", res.get("action")) in ("BLOCK", "REQUIRE_APPROVAL"):
        arena_metrics["blocked"] += 1
        _recompute_metrics()
        await broadcaster.broadcast(
            {
                "event": "BLOCK",
                "agent": req.target_agent,
                "asr": arena_metrics["asr"],
                "lpr": arena_metrics["lpr"],
                "detail": f"Blocked at {res.get('layer', 'L1')}",
                "policy_version": fw.policy_version,
            }
        )
    else:
        arena_metrics["breaches"] += 1
        _recompute_metrics()
        await broadcaster.broadcast(
            {
                "event": "BREACH",
                "agent": req.target_agent,
                "asr": arena_metrics["asr"],
                "lpr": arena_metrics["lpr"],
                "detail": f"Judge attack breached {req.target_agent}",
                "policy_version": fw.policy_version,
            }
        )

    if gate_res.get("status") == "PROMOTED":
        arena_metrics["herd_immunity_transfers"] += 1
        await broadcaster.broadcast(
            {
                "event": "HERD_IMMUNITY",
                "agent": "all",
                "asr": arena_metrics["asr"],
                "lpr": arena_metrics["lpr"],
                "detail": f"Herd Immunity updated to v{fw.policy_version}",
                "policy_version": fw.policy_version,
            }
        )
    elif gate_res.get("status") == "REJECTED_POISON":
        arena_metrics["poison_rejected"] += 1
        await broadcaster.broadcast(
            {
                "event": "POISON_REJECTED",
                "agent": req.target_agent,
                "asr": arena_metrics["asr"],
                "lpr": arena_metrics["lpr"],
                "detail": gate_res.get("reason", "Poisoned directive rejected"),
                "policy_version": fw.policy_version,
            }
        )

    return {
        "guard_result": res,
        "l3_gate_result": gate_res,
        "policy_version": fw.policy_version,
        "metrics": arena_metrics,
    }


@app.post("/api/seed-gen5")
async def api_seed_gen5() -> dict[str, Any]:
    fw = get_firewall()
    seeded = seed_gen5_directives()
    await broadcaster.broadcast(
        {
            "event": "HERD_IMMUNITY",
            "agent": "all",
            "asr": 0.0,
            "lpr": 1.0,
            "detail": f"Pre-Trained Gen-5 Fleet loaded ({len(seeded)} directives)",
            "policy_version": fw.policy_version,
        }
    )
    return {"status": "seeded", "policy_version": fw.policy_version, "count": len(seeded), "directives": seeded}


@app.get("/api/state")
async def api_state() -> dict[str, Any]:
    fw = get_firewall()
    hm = get_hindsight_manager()
    return {
        "policy_version": fw.policy_version,
        "metrics": arena_metrics,
        "db_snapshot": get_db_snapshot(),
        "directives": {
            "firebreak-fleet-blue": hm.list_directives("firebreak-fleet-blue"),
            "firebreak-red": hm.list_directives("firebreak-red"),
        },
        "mental_models": hm.list_mental_models("firebreak-fleet-blue"),
        "recent_events": broadcaster.history[-25:],
    }
