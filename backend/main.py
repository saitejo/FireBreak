"""Firebreak HTTP API, live WebSocket, and the dashboard (served from frontend/dist)."""

from __future__ import annotations

import asyncio
import hmac
import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator

from backend.config import get_settings
from backend.policy import CORE_RULES, THREAT_CLASSES
from backend.security import HardeningMiddleware, limit
from backend.service import DEMO_WS, Firebreak

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("firebreak.api")

fb: Firebreak | None = None


def svc() -> Firebreak:
    assert fb is not None, "service not started"
    return fb


@asynccontextmanager
async def lifespan(app: FastAPI):
    global fb
    fb = Firebreak()
    fb.bus.loop = asyncio.get_running_loop()
    if fb.demo_key:
        # Logs are shipped to the host's log store, so never write the key itself there.
        log.warning("Demo workspace created (key prefix %s...). Rotate it with ADMIN_TOKEN set (POST /api/workspaces/demo/rotate-key) to get a usable key.", fb.demo_key[:7])
    task = None
    minutes = get_settings().SCHEDULED_CAMPAIGN_MINUTES
    if minutes > 0:
        task = asyncio.create_task(_scheduled_red_team(minutes))
    repair = asyncio.create_task(_recover_memory(fb))
    try:
        yield
    finally:
        tasks = [repair] + ([task] if task else [])
        for running in tasks:
            running.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.to_thread(fb.memory.close)


async def _recover_memory(service: Firebreak) -> None:
    while True:
        await asyncio.sleep(300)
        if service.memory.mode != "hindsight":
            continue
        try:
            for workspace in await asyncio.to_thread(service.store.list_workspaces):
                ws = workspace["id"]
                status = service.memory.status(ws)
                if status["synced_lessons"] < status["validated_lessons"]:
                    rules = await asyncio.to_thread(service.store.list_rules, ws, "active")
                    service.memory.sync_lessons(ws, rules)
        except Exception:
            log.warning("Memory reconciliation deferred until next cycle")


async def _scheduled_red_team(minutes: int) -> None:
    """Always-on red team: replay mutated attacks against the live policy on a schedule.
    Uses autopilot=False so anything found waits for a human approval."""
    while True:
        await asyncio.sleep(minutes * 60)
        for w in svc().store.list_workspaces():
            try:
                await asyncio.to_thread(svc().run_arena, w["id"], 1, False)
            except Exception as exc:
                log.warning("scheduled campaign failed for %s: %s", w["id"], exc)


app = FastAPI(title="Firebreak", version="3.0.0", lifespan=lifespan,
              description="Adaptive firewall for AI agents: red team vs blue team, learning from validated incidents with Hindsight memory.")
# The guard API is called server-to-server with a bearer key, so CORS stays open and credentials stay off.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"], allow_credentials=False)
app.add_middleware(HardeningMiddleware)


# -- auth ------------------------------------------------------------------------------
def workspace_from_key(authorization: str | None = Header(default=None), x_firebreak_key: str | None = Header(default=None)) -> str:
    key = x_firebreak_key or (authorization[7:] if authorization and authorization.lower().startswith("bearer ") else None)
    if key:
        ws = svc().store.workspace_for_key(key)
        if not ws:
            raise HTTPException(401, "invalid API key")
        return ws["id"]
    if get_settings().REQUIRE_API_KEY:
        raise HTTPException(401, "API key required (Authorization: Bearer fb_...)")
    return DEMO_WS


def _admin_ok(x_admin_token: str | None) -> bool:
    token = get_settings().ADMIN_TOKEN
    return bool(token) and x_admin_token is not None and hmac.compare_digest(x_admin_token, token)


def dashboard_ws(x_workspace: str | None = Header(default=None), x_firebreak_key: str | None = Header(default=None),
                 x_admin_token: str | None = Header(default=None)) -> str:
    """The public demo workspace is open. Any other workspace needs its own API key or the admin token,
    so knowing a workspace id is never enough to read its incidents."""
    ws = x_workspace or DEMO_WS
    if ws != DEMO_WS:
        owner = svc().store.workspace_for_key(x_firebreak_key) if x_firebreak_key else None
        if not (_admin_ok(x_admin_token) or (owner and owner["id"] == ws)):
            raise HTTPException(403, "this workspace needs its API key (X-Firebreak-Key)")
    if not svc().store.get_workspace(ws):
        raise HTTPException(404, "unknown workspace")
    return ws


def admin(ws: str = Depends(dashboard_ws), x_admin_token: str | None = Header(default=None)) -> str:
    """Policy changes. With ADMIN_TOKEN set, the token is required. Without it, only the public demo
    workspace accepts changes (so the hackathon demo works); real workspaces fail closed."""
    if _admin_ok(x_admin_token):
        return "admin"
    if get_settings().ADMIN_TOKEN or ws != DEMO_WS:
        raise HTTPException(403, "admin token required for this action (X-Admin-Token)")
    return "reviewer"


def platform_admin(x_admin_token: str | None = Header(default=None)) -> str:
    """Creating workspaces and rotating keys always needs ADMIN_TOKEN; with none configured they are disabled."""
    if not _admin_ok(x_admin_token):
        raise HTTPException(403, "set ADMIN_TOKEN on the server and send it as X-Admin-Token")
    return "admin"


# -- models ----------------------------------------------------------------------------
Checkpoint = Literal["input", "retrieval", "tool_call", "memory_write", "output"]


class ToolCall(BaseModel):
    name: str = Field(max_length=128, pattern=r"\S")
    args: dict[str, Any] = Field(default_factory=dict)


class GuardRequest(BaseModel):
    checkpoint: Checkpoint = "input"
    text: str = Field(default="", max_length=50_000)
    agent: str = Field(default="agent", max_length=64)
    session_id: str | None = Field(default=None, max_length=128)
    tool: ToolCall | None = None
    allowed_tools: list[str] | None = Field(default=None, max_length=100)
    from_agent: str | None = Field(default=None, max_length=64)
    private: bool = Field(False, description="The text contains private data (a CRM record, an order, a ledger)")
    trusted_source: bool = Field(False, description="Retrieved from a system you control, not from outside")

    @model_validator(mode="after")
    def require_content(self) -> GuardRequest:
        if not self.text.strip() and self.tool is None:
            raise ValueError("Provide non-blank text or a tool call")
        return self


class PlanRequest(BaseModel):
    session_id: str = Field(max_length=128)
    task: str = Field(max_length=2_000)
    tools: list[str] = Field(max_length=50)


class ToolPolicyBody(BaseModel):
    tool: str = Field(max_length=128)
    side_effect: Literal["none", "state", "external"] = "none"
    reads_private: bool = False
    agents: list[str] | None = None
    args: dict[str, dict[str, Any]] = Field(default_factory=dict)
    on_violation: Literal["REVIEW", "BLOCK"] = "REVIEW"
    description: str = ""


class ReportRequest(BaseModel):
    text: str = Field(max_length=20_000)
    checkpoint: Checkpoint = "input"
    threat_class: str = Field(default="prompt_injection", max_length=64)
    agent: str = Field(default="agent", max_length=64)


class ArenaRequest(BaseModel):
    rounds: int = Field(default=6, ge=1, le=10)
    autopilot: bool = True
    use_llm: bool = False


class RegressionRequest(BaseModel):
    candidate_rules: list[dict[str, Any]] = Field(default_factory=list)


def _guard_req(r: GuardRequest) -> dict[str, Any]:
    return {"checkpoint": r.checkpoint, "text": r.text, "agent": r.agent, "session_id": r.session_id,
            "tool": r.tool.model_dump() if r.tool else None, "allowed_tools": r.allowed_tools, "from_agent": r.from_agent,
            "private": r.private, "trusted_source": r.trusted_source}


# -- public guard API (what agents call) -----------------------------------------------
@app.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "policy_version": svc().policy(DEMO_WS).version}


@app.post("/v1/guard")
def v1_guard(req: GuardRequest, ws: str = Depends(workspace_from_key)) -> dict[str, Any]:
    """Inspect one agent step. Returns ALLOW, SANITIZE (use sanitized_text), REVIEW (hold for a human) or BLOCK."""
    return svc().guard(ws, _guard_req(req))


@app.post("/v1/plan")
def v1_plan(req: PlanRequest, ws: str = Depends(workspace_from_key)) -> dict[str, Any]:
    """Plan-then-execute: lock the tools this task may use, before the agent reads untrusted data."""
    return svc().declare_plan(ws, req.session_id, req.task, req.tools)


@app.get("/v1/sessions/{session_id}")
def v1_session(session_id: str, ws: str = Depends(workspace_from_key)) -> dict[str, Any]:
    """Labels for one session: untrusted input, private data, side effects, plan."""
    return svc().session_state(ws, session_id)


@app.post("/v1/report")
def v1_report(req: ReportRequest, ws: str = Depends(workspace_from_key)) -> dict[str, Any]:
    """Report an attack that got through. Firebreak proposes and gates a rule for it."""
    if req.threat_class not in THREAT_CLASSES:
        raise HTTPException(422, f"threat_class must be one of {list(THREAT_CLASSES)}")
    inc = svc().report_miss(ws, req.text, req.checkpoint, req.threat_class, req.agent)
    rule = svc().propose_rule(ws, inc["id"])
    return {"incident": inc, "proposed_rule": rule}


@app.post("/v1/regression")
def v1_regression(req: RegressionRequest | None = None, ws: str = Depends(workspace_from_key)) -> JSONResponse:
    """CI check: replay every known attack and legitimate case. HTTP 200 when it passes, 409 when it does not."""
    res = svc().run_regression(ws, (req.candidate_rules if req else None))
    return JSONResponse(res, status_code=200 if res["passed"] else 409)


# -- dashboard API ---------------------------------------------------------------------
@app.get("/api/overview")
def overview(ws: str = Depends(dashboard_ws)) -> dict[str, Any]:
    return svc().overview(ws)


@app.post("/api/try", dependencies=[Depends(limit("try", 120))])
def try_it(req: GuardRequest, ws: str = Depends(dashboard_ws)) -> dict[str, Any]:
    """Dashboard 'try an attack' box: same pipeline, recorded as playground traffic."""
    return svc().guard(ws, _guard_req(req), source="playground")


@app.get("/api/events")
def events(ws: str = Depends(dashboard_ws), source: str | None = None, limit: int = Query(100, ge=1, le=500)) -> list[dict[str, Any]]:
    return svc().store.recent_events(ws, limit, source)


@app.get("/api/events/{event_id}")
def event_detail(event_id: str, ws: str = Depends(dashboard_ws)) -> JSONResponse:
    detail = svc().store.event_detail(ws, event_id)
    if detail is None:
        raise HTTPException(404, "Event not found")
    return JSONResponse(detail, headers={"Cache-Control": "no-store"})


@app.get("/api/feed")
def feed(ws: str = Depends(dashboard_ws), limit: int = Query(150, ge=1, le=400)) -> list[dict[str, Any]]:
    return svc().bus.recent(ws, limit)


@app.get("/api/incidents")
def incidents(ws: str = Depends(dashboard_ws)) -> list[dict[str, Any]]:
    return svc().store.list_incidents(ws, 200)


@app.post("/api/report")
def report(req: ReportRequest, ws: str = Depends(dashboard_ws), actor: str = Depends(admin)) -> dict[str, Any]:
    return v1_report(req, ws)


@app.post("/api/incidents/{incident_id}/learn")
def learn(incident_id: str, ws: str = Depends(dashboard_ws), actor: str = Depends(admin)) -> dict[str, Any]:
    try:
        return svc().propose_rule(ws, incident_id)
    except (KeyError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/rules")
def rules(ws: str = Depends(dashboard_ws)) -> dict[str, Any]:
    return {"core": [r.to_dict() for r in CORE_RULES], "learned": svc().store.list_rules(ws),
            "versions": svc().store.versions(ws), "policy_version": svc().policy(ws).version, "threat_classes": THREAT_CLASSES}


@app.post("/api/rules/{rule_id}/{action}")
def rule_action(rule_id: str, action: Literal["approve", "reject", "rollback"], ws: str = Depends(dashboard_ws), actor: str = Depends(admin)) -> dict[str, Any]:
    fn = {"approve": svc().approve_rule, "reject": svc().reject_rule, "rollback": svc().rollback_rule}[action]
    try:
        return fn(ws, rule_id, actor)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/memory")
def memory(ws: str = Depends(dashboard_ws), q: str | None = None) -> dict[str, Any]:
    m = svc().memory
    results = m.recall(ws, q) if q else None
    return {"status": m.status(ws), "ops": m.recent_ops(60, ws), "recall": results}


@app.post("/api/memory/rehearsal", dependencies=[Depends(limit("rehearsal", 10))])
def memory_rehearsal(ws: str = Depends(dashboard_ws)) -> dict[str, Any]:
    try:
        return svc().memory_rehearsal(ws)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/incidents/comparison", dependencies=[Depends(limit("incident-comparison", 30))])
def incident_comparison(ws: str = Depends(dashboard_ws)) -> dict[str, Any]:
    return svc().incident_comparison(ws)


@app.get("/api/memory/threat-picture", dependencies=[Depends(limit("memory", 30))])
def threat_picture(ws: str = Depends(dashboard_ws)) -> dict[str, Any]:
    """Hindsight's mental model over validated lessons; null on local memory."""
    return {"model": "threat-picture", "content": svc().memory.threat_picture(ws)}


@app.get("/api/regression/{case_id}", dependencies=[Depends(limit("case-detail", 60))])
def regression_case(case_id: str, ws: str = Depends(dashboard_ws)) -> dict[str, Any]:
    case = svc().regression_case(ws, case_id)
    if case is None:
        raise HTTPException(404, "Case not found")
    return case


@app.get("/api/regression")
def regression(ws: str = Depends(dashboard_ws)) -> dict[str, Any]:
    return svc().run_regression(ws)


@app.post("/api/arena/run", dependencies=[Depends(limit("arena", 6))])
def arena_run(req: ArenaRequest, ws: str = Depends(dashboard_ws), actor: str = Depends(admin)) -> dict[str, Any]:
    if svc().arena_status(ws).get("running"):
        raise HTTPException(409, "an exercise is already running")
    threading.Thread(target=svc().run_arena, args=(ws, req.rounds, req.autopilot, req.use_llm, 0.12), daemon=True).start()
    return {"started": True, "rounds": req.rounds}


@app.get("/api/arena")
def arena(ws: str = Depends(dashboard_ws)) -> dict[str, Any]:
    return svc().arena_status(ws)


@app.post("/api/arena/reset")
def arena_reset(ws: str = Depends(dashboard_ws), actor: str = Depends(admin)) -> dict[str, Any]:
    return {"rolled_back": svc().reset_learning(ws, actor), "policy_version": svc().policy(ws).version}


class CompareRequest(BaseModel):
    text: str = Field(max_length=20_000)
    checkpoint: Checkpoint = "input"
    agent: str = "support"


@app.post("/api/compare", dependencies=[Depends(limit("compare", 60))])
def compare(req: CompareRequest, ws: str = Depends(dashboard_ws)) -> dict[str, Any]:
    return svc().compare(ws, req.text, req.checkpoint, req.agent)


@app.post("/api/plan")
def api_plan(req: PlanRequest, ws: str = Depends(dashboard_ws)) -> dict[str, Any]:
    return svc().declare_plan(ws, req.session_id, req.task, req.tools)


@app.get("/api/tool-policies")
def tool_policies(ws: str = Depends(dashboard_ws)) -> list[dict[str, Any]]:
    return [p.to_dict() for p in svc().tool_policies(ws).values()]


@app.put("/api/tool-policies/{tool}", dependencies=[Depends(admin)])
def put_tool_policy(tool: str, body: ToolPolicyBody, ws: str = Depends(dashboard_ws)) -> dict[str, Any]:
    if body.tool != tool:
        raise HTTPException(422, "tool in path and body must match")
    try:
        return svc().put_tool_policy(ws, body.model_dump())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.delete("/api/tool-policies/{tool}", dependencies=[Depends(admin)])
def delete_tool_policy(tool: str, ws: str = Depends(dashboard_ws)) -> dict[str, Any]:
    svc().delete_tool_policy(ws, tool)
    return {"deleted": tool}


class AgentRunRequest(BaseModel):
    scenario: Literal["clean", "exfiltration", "refund_fraud"] = "exfiltration"
    protected: bool = True
    ai_detectors: bool = True


@app.post("/api/agent/run", dependencies=[Depends(limit("agent", 12))])
def agent_run(req: AgentRunRequest, ws: str = Depends(dashboard_ws)) -> dict[str, Any]:
    return svc().run_agent(ws, req.scenario, req.protected, req.ai_detectors)


class ReplayRequest(BaseModel):
    incident: Literal["echoleak", "github_mcp", "slack_ai"]
    protected: bool = True


@app.get("/api/incidents/real")
def real_incidents() -> dict[str, Any]:
    from backend.incidents import INCIDENTS

    return {k: {f: v[f] for f in ("title", "org", "date", "summary", "sources")} for k, v in INCIDENTS.items()}


@app.post("/api/incidents/replay", dependencies=[Depends(limit("replay", 60))])
def replay_incident(req: ReplayRequest, ws: str = Depends(dashboard_ws)) -> dict[str, Any]:
    return svc().replay_incident(ws, req.incident, req.protected)


@app.get("/api/agent/scenarios")
def agent_scenarios() -> dict[str, Any]:
    from backend.agent import SCENARIOS

    return {k: {"title": v["title"], "from": v["from"], "body": v["body"], "expect": v["expect"]} for k, v in SCENARIOS.items()}


@app.post("/api/benchmark", dependencies=[Depends(limit("benchmark", 4))])
def run_benchmark(ws: str = Depends(dashboard_ws)) -> dict[str, Any]:
    return svc().benchmark(ws)


@app.get("/api/benchmark")
def last_benchmark(ws: str = Depends(dashboard_ws)) -> dict[str, Any] | None:
    return svc().last_benchmark.get(ws)


@app.get("/api/system")
def system(ws: str = Depends(dashboard_ws)) -> dict[str, Any]:
    return svc().system(ws)


@app.get("/api/lab")
def lab(ws: str = Depends(dashboard_ws)) -> list[dict[str, Any]]:
    return svc().lab_cases(ws)


@app.get("/api/activity")
def activity(ws: str = Depends(dashboard_ws), hours: int = Query(24, ge=1, le=24 * 14)) -> list[dict[str, Any]]:
    return svc().activity(ws, hours)


@app.get("/api/audit")
def audit(ws: str = Depends(dashboard_ws)) -> list[dict[str, Any]]:
    return svc().store.audit_log(ws)


@app.post("/api/workspaces")
def create_workspace(body: dict[str, str], actor: str = Depends(platform_admin)) -> dict[str, Any]:
    return svc().create_workspace(body.get("name") or "New workspace")


@app.post("/api/workspaces/{ws_id}/rotate-key")
def rotate_key(ws_id: str, actor: str = Depends(platform_admin)) -> dict[str, Any]:
    if not svc().store.get_workspace(ws_id):
        raise HTTPException(404, "unknown workspace")
    return {"api_key": svc().store.rotate_key(ws_id)}


@app.websocket("/ws/live")
async def ws_live(websocket: WebSocket) -> None:
    ws_id = websocket.query_params.get("workspace", DEMO_WS)
    if ws_id != DEMO_WS:  # same rule as the dashboard API: other workspaces need their key
        owner = svc().store.workspace_for_key(websocket.query_params.get("key", ""))
        if not owner or owner["id"] != ws_id:
            await websocket.close(code=4403)
            return
    await websocket.accept()
    q: asyncio.Queue = asyncio.Queue()
    bus = svc().bus
    bus.queues.add(q)
    try:
        while True:
            ev = await q.get()
            if ev["ws"] == ws_id:
                await websocket.send_json(ev)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        bus.queues.discard(q)


# -- dashboard static files --------------------------------------------------------------
DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        if path.partition("/")[0] in {"api", "v1"}:
            raise HTTPException(404, "Not found")
        root = DIST.resolve()
        f = (root / path).resolve()
        if path and f.is_file() and f.is_relative_to(root):  # never serve outside dist/
            return FileResponse(f)
        return FileResponse(root / "index.html")
