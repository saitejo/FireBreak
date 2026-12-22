"""Firebreak 4. Single-customer deployment with physically separate website and gateway modes."""

import hmac
import json
import os
import re
import sqlite3
import time
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from backend.actions import ActionLedger
from backend.mcp_proxy import create_mcp_router
from backend.tool_router import ActionGrant, BitBudget, Invocation, PolicyRuleCreate, ProofreadStep, Recovery, Review, RiskFatigue, RiskPolicy, RiskSignal, SpectralRiskRequest, registry, unique
from backend.intake import Inbox
from backend.ledger import Denied, Ledger
from backend.refunds import StripeRefunds
from backend.security import HardeningMiddleware, limit

STATIC = Path(__file__).parent / "operator"
WEB = STATIC.parents[1] / "frontend" / "dist"
ID_PATTERN = r"^[A-Za-z0-9_-]{1,128}$"
Identifier = Annotated[str, Field(pattern=ID_PATTERN)]
Cents = Annotated[int, Field(gt=0, le=99_999_999)]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


Count = Annotated[int, Field(ge=0, le=1_000_000)]


class Limits(Payload):
    read: Count
    private_read: Count
    write: Count
    external: Count


class Run(Payload):
    run_id: Identifier
    limits: Limits
    parent_run_id: Identifier | None = None


class Grant(Payload):
    grant_id: Identifier
    agent: Identifier
    charge: str = Field(pattern=r"^ch_[a-zA-Z0-9]{1,120}$")
    limit_cents: Cents
    expires_at: int


class Refund(Payload):
    grant_id: Identifier
    request_id: Identifier
    amount_cents: Cents


class Receipt(Payload):
    refund_id: str = Field(pattern=r"^re_[a-zA-Z0-9]{1,120}$")


class Pilot(Payload):
    model_config = ConfigDict(str_strip_whitespace=True)
    email: str = Field(max_length=254, pattern=r"^[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+$")
    company: str = Field(min_length=1, max_length=100)
    workflow: str = Field(min_length=10, max_length=1000)


def _tokens(values):
    if (any(not isinstance(t, str) or t.startswith("REPLACE_WITH_") or not re.fullmatch(r"[!-~]{32,256}", t) for t in values)
            or len(set(values)) != len(values)):
        raise RuntimeError("Use distinct, random credentials of at least 32 ASCII characters")


def _agent_map(raw):
    mapping = json.loads(raw, object_pairs_hook=unique)
    if (not isinstance(mapping, dict) or not 1 <= len(mapping) <= 100
            or not all(re.fullmatch(ID_PATTERN, name) for name in mapping)):
        raise RuntimeError("Configure a nonempty agent credential mapping")
    return mapping


def _authorize(request: Request, tokens):
    provided = request.headers.getlist("authorization")
    if len(provided) == 1:
        for role, token in tokens.items():
            if hmac.compare_digest(provided[0].encode(), ("Bearer " + token).encode()):
                return role
    raise HTTPException(401, "unauthorized", headers={"WWW-Authenticate": "Bearer"})


def create_app(env=None, *, transport=None, llm_transport=None, external_scorer=None):
    env = os.environ if env is None else env
    mode = env.get("FB_MODE", "site")
    runtime_os = env.get("FB_RUNTIME_OS", "no") == "yes"
    llm_max_body = min(1_048_576, max(8192, int(env.get("FB_LLM_MAX_BODY_BYTES", "262144"))))
    workspace = env.get("FB_WORKSPACE", "")
    operator = env.get("FB_OPERATOR_TOKEN", "")
    issuer = env.get("FB_ISSUER_TOKEN", "")
    key = env.get("FB_STRIPE_KEY", "")
    inbox_key = env.get("FB_INBOX_TOKEN", "")
    agents = {}
    tools = {}
    daily = unresolved_limit = burst_limit = 0
    if mode == "gateway":
        agents = _agent_map(env.get("FB_AGENTS", "{}"))
        if not re.fullmatch(ID_PATTERN, workspace):
            raise RuntimeError("Configure FB_WORKSPACE")
        tools = registry(env.get("FB_TOOLS", "{}"))
        intent_required = env.get("FB_REQUIRE_ACTION_INTENT", "no")
        if intent_required not in ("yes", "no") or (intent_required == "yes" and not tools):
            raise RuntimeError("Set FB_REQUIRE_ACTION_INTENT to yes or no for tool gateways")
        required = env.get("FB_REQUIRE_RUN_BUDGET", "no")
        if required not in ("yes", "no") or (required == "yes" and not tools):
            raise RuntimeError("Set FB_REQUIRE_RUN_BUDGET to yes or no for tool gateways")
        if key and tools:
            refund_agents = _agent_map(env.get("FB_REFUND_AGENTS", "{}"))
            if set(agents) & set(refund_agents):
                raise RuntimeError("Hybrid agent identities must be distinct")
        elif env.get("FB_REFUND_AGENTS"):
            raise RuntimeError("FB_REFUND_AGENTS is only valid in hybrid mode")
        else:
            refund_agents = agents if key else {}
        if not key and not tools and not runtime_os:
            raise RuntimeError("Configure FB_TOOLS or the Stripe adapter")
        if key:
            daily = int(env.get("FB_DAILY_LIMIT_CENTS", "0"))
            unresolved_limit = int(env.get("FB_UNRESOLVED_LIMIT_CENTS", str(daily)))
            burst_limit = int(env.get("FB_BURST_CENTS", str(daily)))
            if not 0 < burst_limit <= daily:
                raise RuntimeError("FB_BURST_CENTS must be positive and no larger than the daily limit")
            if not 0 < unresolved_limit <= 99_999_999:
                raise RuntimeError("Invalid FB_UNRESOLVED_LIMIT_CENTS")
            if not 0 < daily <= 99_999_999:
                raise RuntimeError("Set FB_DAILY_LIMIT_CENTS between 1 and 99999999")
            if not re.fullmatch(r"[sr]k_(test|live)_[A-Za-z0-9]{16,}", key):
                raise RuntimeError("Configure a Stripe key")
            if "_live_" in key and env.get("FB_ALLOW_LIVE") != "yes":
                raise RuntimeError("Live payments are disabled")
        credentials = [operator, issuer, *agents.values(), *(t.token for t in tools.values())]
        if key and tools:
            credentials.extend(refund_agents.values())
        _tokens(credentials)
        if key in credentials or inbox_key:
            raise RuntimeError("Keep website and gateway credentials separate")
    elif mode == "site":
        if key or operator or issuer or env.get("FB_AGENTS") or env.get("FB_REFUND_AGENTS") or env.get("FB_TOOLS"):
            raise RuntimeError("Never configure gateway credentials on the public site")
        if inbox_key:
            _tokens([inbox_key])
    else:
        raise RuntimeError("FB_MODE must be site or gateway")

    @asynccontextmanager
    async def lifespan(app):
        root = Path(env.get("DATA_DIR", "./data"))
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if mode == "site":
            if inbox_key:
                app.state.inbox = Inbox(root / "pilots.db")
            yield
        else:
            if tools or runtime_os:
                app.state.actions = ActionLedger(str(root / "actions.db"), require_budget=required == "yes",
                                                 require_intent=intent_required == "yes",
                                                 lock=env.get("FB_EXCLUSIVE_LOCK") == "yes")
            try:
                if key:
                    app.state.ledger = Ledger(str(root / "refunds.db"), unresolved_limit=unresolved_limit, burst_limit=burst_limit)
                    app.state.stripe = StripeRefunds(key, transport=transport)
                try:
                    yield
                finally:
                    if key:
                        app.state.stripe.close()
            finally:
                if tools or runtime_os:
                    app.state.actions.close()

    app = FastAPI(title="Firebreak", version="5.0.0", lifespan=lifespan, docs_url=None,
                  redoc_url=None, openapi_url="/openapi.json" if mode == "gateway" else None)

    @app.middleware("http")
    async def validate(request, call_next):
        if request.method == "POST":
            if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
                return JSONResponse({"detail": "expected_json"}, 415)
            req_path = request.url.path
            max_body = llm_max_body if (runtime_os and (req_path in ("/v1/chat/completions", "/v1/messages") or req_path.startswith("/v1/runtime/"))) else 8192
            raw = bytearray()
            async for chunk in request.stream():
                if len(raw) + len(chunk) > max_body:
                    return JSONResponse({"detail": "body_too_large"}, 413)
                raw.extend(chunk)
            try:
                obj = json.loads(raw.decode(), object_pairs_hook=unique)
                if not isinstance(obj, dict):
                    raise ValueError
                json.dumps(obj, ensure_ascii=False, allow_nan=False).encode()
            except (ValueError, RecursionError):
                return JSONResponse({"detail": "invalid_json"}, 400)
            # Starlette's cached request wrapper passes the bounded bytes to the router.
            request._body = bytes(raw)
        response = await call_next(request)
        if request.url.path.startswith("/v1/") or request.url.path == "/console":
            response.headers["Cache-Control"] = "no-store"
        return response

    app.add_middleware(HardeningMiddleware)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse({"detail": "invalid_request"}, 422)

    @app.exception_handler(sqlite3.Error)
    async def unavailable(request, exc):
        return JSONResponse({"detail": "storage_unavailable"}, 503)

    @app.exception_handler(Denied)
    async def denied(request, exc):
        reason = "grant_unavailable" if exc.reason in ("agent_mismatch", "grant_not_found") else exc.reason
        return JSONResponse({"detail": reason}, 409 if reason.endswith("conflict") else 403)

    @app.get("/health")
    def health():
        return {"status": "ok", "mode": mode}

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz():
        if mode == "gateway" and tools:
            try:
                with closing(sqlite3.connect(Path(app.state.actions.path).resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
                    db.execute("BEGIN")
                    db.execute("SELECT 1 FROM action_grants LIMIT 1")
                    db.rollback()
            except sqlite3.Error as exc:
                raise HTTPException(503, "not_ready") from exc
        return {"status": "ready"}

    @app.get("/ready")
    def ready():
        if mode == "site":
            if not inbox_key or not (WEB / "index.html").is_file() or not (WEB / "assets").is_dir():
                raise HTTPException(503, "site_not_configured")
            stores = [(app.state.inbox.path, "applications")]
        else:
            stores = []
            if tools:
                stores.append((app.state.actions.path, "action_operations"))
            if key:
                stores.append((app.state.ledger.path, "refund_operations"))
        for path, table in stores:
            with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=rw", uri=True, timeout=1)) as db:
                db.execute("BEGIN IMMEDIATE")
                db.execute(f"SELECT 1 FROM {table} LIMIT 1")
                db.rollback()
        return {"ready": True, "mode": mode}

    @app.get("/guide")
    def guide():
        return FileResponse(STATIC / "guide.html")

    @app.get("/console")
    def console():
        return FileResponse(STATIC / "index.html")

    app.mount("/operator", StaticFiles(directory=STATIC), name="operator")
    if mode == "site":
        @app.get("/")
        def site():
            if not (WEB / "index.html").is_file():
                raise HTTPException(503, "build_frontend_first")
            return FileResponse(WEB / "index.html")

        if (WEB / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")

        @app.get("/firebreak.svg")
        def favicon():
            return FileResponse(WEB / "firebreak.svg")

        def sales(request: Request):
            if not inbox_key:
                raise HTTPException(503, "inbox_disabled")
            _authorize(request, {"sales": inbox_key})

        @app.post("/v1/pilots", status_code=201, dependencies=[Depends(limit("pilot", 5, 600))])
        def pilot(body: Pilot):
            if not inbox_key:
                raise HTTPException(503, "inbox_disabled")
            return {"reference": app.state.inbox.add(**body.model_dump())}

        @app.get("/v1/pilots", dependencies=[Depends(sales)])
        def applications():
            return app.state.inbox.recent()

        @app.delete("/v1/pilots/{reference}", dependencies=[Depends(sales)])
        def forget(reference: Identifier):
            if not app.state.inbox.remove(reference):
                raise HTTPException(404, "unknown_reference")
            return {"deleted": True}

        return app

    @app.get("/")
    def home():
        return FileResponse(STATIC / "index.html")

    if runtime_os and (WEB / "index.html").is_file():
        if (WEB / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")

        @app.get("/runtime-console")
        def runtime_console():
            return FileResponse(WEB / "index.html")

    def trusted(request: Request):
        _authorize(request, {"issuer": issuer})

    def reviewer(request: Request):
        _authorize(request, {"operator": operator})

    def worker(request: Request):
        return _authorize(request, agents)

    if runtime_os:
        from backend.llm_proxy import create_runtime_router

        runtime_router = create_runtime_router(
            workspace=workspace,
            env=env,
            trusted=trusted,
            reviewer=reviewer,
            worker=worker,
            llm_transport=llm_transport,
            external_scorer=external_scorer,
        )
        for route in runtime_router.routes:
            if getattr(route, "path", None) == "/v1/runtime/telemetry":
                app.state.runtime_telemetry = route.endpoint
                break
        app.include_router(runtime_router)
        if not tools:
            @app.get("/v1/audit/verify", dependencies=[Depends(reviewer)])
            def verify_audit_chain_rt():
                return app.state.actions.verify_audit_chain(workspace)

            @app.get("/v1/audit/export", dependencies=[Depends(reviewer)])
            def export_audit_rt():
                return app.state.actions.export_audit(workspace)

            @app.get("/v1/audit/merkle-root", dependencies=[Depends(reviewer)])
            def audit_merkle_root_rt():
                return app.state.actions.audit_merkle_root(workspace)

            @app.get("/v1/audit/proof/{seq}", dependencies=[Depends(reviewer)])
            def audit_inclusion_proof_rt(seq: int):
                try:
                    return app.state.actions.audit_inclusion_proof(workspace, seq)
                except Denied as exc:
                    if exc.reason == "audit_entry_not_found":
                        raise HTTPException(404, exc.reason) from None
                    raise

    @app.get("/v1/overview", dependencies=[Depends(reviewer)])
    def overview():
        result = {"workspace": workspace}
        if tools:
            result["actions"] = {**app.state.actions.overview(workspace),
                                 "tools": [target.public() for target in tools.values()]}
        if key:
            result.update({**app.state.ledger.overview(workspace), "daily_limit_cents": daily,
                           "burst_cents": burst_limit, "unresolved_limit_cents": unresolved_limit,
                           "live": app.state.stripe.live})
        return result

    @app.get("/metrics", dependencies=[Depends(reviewer)])
    def metrics():
        lines = []
        if tools:
            snap = app.state.actions.metrics_snapshot(workspace)
            lines.append("# TYPE firebreak_reservations_total counter")
            lines.append(f'firebreak_reservations_total{{workspace="{workspace}"}} {snap["reservations_total"]}')
            lines.append("# TYPE firebreak_denials_total counter")
            for reason, count in snap["denials"]:
                safe_reason = str(reason).replace('"', '\\"')
                lines.append(f'firebreak_denials_total{{workspace="{workspace}",reason="{safe_reason}"}} {count}')
            lines.append("# TYPE firebreak_policy_epoch gauge")
            lines.append(f'firebreak_policy_epoch{{workspace="{workspace}"}} {snap["policy_epoch"]}')
            lines.append("# TYPE firebreak_risk_wealth gauge")
            lines.append("# TYPE firebreak_risk_fatigue gauge")
            lines.append("# TYPE firebreak_bits_used counter")
            for rid, wealth, fatigue, bits_used in snap["risk_rows"]:
                lines.append(f'firebreak_risk_wealth{{workspace="{workspace}",run_id="{rid}"}} {wealth:.6f}')
                lines.append(f'firebreak_risk_fatigue{{workspace="{workspace}",run_id="{rid}"}} {fatigue:.6f}')
                lines.append(f'firebreak_bits_used{{workspace="{workspace}",run_id="{rid}"}} {bits_used:.6f}')
        rt_fn = getattr(app.state, "runtime_telemetry", None)
        if runtime_os and callable(rt_fn):
            rt = rt_fn()
            lines.append("# TYPE firebreak_runtime_tokens_saved_total counter")
            lines.append(f'firebreak_runtime_tokens_saved_total{{workspace="{workspace}"}} {rt["tokens_saved_total"]}')
            lines.append("# TYPE firebreak_runtime_ingress_blocks_total counter")
            lines.append(f'firebreak_runtime_ingress_blocks_total{{workspace="{workspace}"}} {rt["ingress_blocks"]}')
            lines.append("# TYPE firebreak_runtime_taint_blocks_total counter")
            lines.append(f'firebreak_runtime_taint_blocks_total{{workspace="{workspace}"}} {rt["taint_blocks"]}')
            lines.append("# TYPE firebreak_runtime_output_blocks_total counter")
            lines.append(f'firebreak_runtime_output_blocks_total{{workspace="{workspace}"}} {rt["output_blocks"]}')
            lines.append("# TYPE firebreak_runtime_output_redactions_total counter")
            lines.append(f'firebreak_runtime_output_redactions_total{{workspace="{workspace}"}} {rt["output_redactions"]}')
            lines.append("# TYPE firebreak_runtime_gray_band_rate gauge")
            lines.append(f'firebreak_runtime_gray_band_rate{{workspace="{workspace}"}} {rt["gray_band_rate"]:.6f}')
        return PlainTextResponse("\n".join(lines) + ("\n" if lines else ""), media_type="text/plain; version=0.0.4")

    if tools:
        @app.post("/v1/policy/rules", dependencies=[Depends(reviewer)])
        def create_policy_rule(body: PolicyRuleCreate):
            return app.state.actions.create_policy_rule(workspace, **body.model_dump())

        @app.get("/v1/policy/rules", dependencies=[Depends(reviewer)])
        def list_policy_rules():
            return app.state.actions.list_policy_rules(workspace)

        @app.post("/v1/policy/rules/{rule_id}/quarantine", dependencies=[Depends(reviewer)])
        def quarantine_policy_rule(rule_id: Identifier):
            return app.state.actions.quarantine_policy_rule(workspace, rule_id)

        @app.post("/v1/policy/rules/{rule_id}/revoke", dependencies=[Depends(reviewer)])
        def revoke_policy_rule(rule_id: Identifier):
            return app.state.actions.revoke_policy_rule(workspace, rule_id)

        @app.post("/v1/policy/epoch/bump", dependencies=[Depends(reviewer)])
        def bump_policy_epoch():
            return app.state.actions.bump_policy_epoch(workspace)

        @app.post("/v1/runs/{run_id}/risk-policy", dependencies=[Depends(reviewer)])
        def set_risk_policy(run_id: Identifier, body: RiskPolicy):
            return app.state.actions.set_risk_policy(
                workspace, run_id, tau0=body.tau0, gamma=body.gamma,
                mode=body.mode, re_low=body.re_low, re_high=body.re_high,
            )

        @app.post("/v1/runs/{run_id}/risk-signal", dependencies=[Depends(reviewer)])
        def record_risk_signal(run_id: Identifier, body: RiskSignal):
            return app.state.actions.record_risk_signal(
                workspace, run_id, score=body.score, mu0=body.mu0,
                bet=body.bet, auto_bet=body.auto_bet,
            )

        @app.post("/v1/runs/{run_id}/bit-budget", dependencies=[Depends(reviewer)])
        def set_bit_budget(run_id: Identifier, body: BitBudget):
            return app.state.actions.set_bit_budget(workspace, run_id, max_bits=body.max_bits)

        @app.post("/v1/runs/{run_id}/fatigue", dependencies=[Depends(reviewer)])
        def set_fatigue(run_id: Identifier, body: RiskFatigue):
            return app.state.actions.set_fatigue(workspace, run_id, fatigue=body.fatigue)

        @app.get("/v1/runs/{run_id}/risk-state", dependencies=[Depends(reviewer)])
        def get_risk_state(run_id: Identifier):
            return app.state.actions.get_risk_state(workspace, run_id)

        @app.get("/v1/audit/verify", dependencies=[Depends(reviewer)])
        def verify_audit_chain():
            return app.state.actions.verify_audit_chain(workspace)

        @app.get("/v1/audit/export", dependencies=[Depends(reviewer)])
        def export_audit():
            return app.state.actions.export_audit(workspace)

        @app.get("/v1/audit/merkle-root", dependencies=[Depends(reviewer)])
        def audit_merkle_root():
            return app.state.actions.audit_merkle_root(workspace)

        @app.get("/v1/audit/proof/{seq}", dependencies=[Depends(reviewer)])
        def audit_inclusion_proof(seq: int):
            try:
                return app.state.actions.audit_inclusion_proof(workspace, seq)
            except Denied as exc:
                if exc.reason == "audit_entry_not_found":
                    raise HTTPException(404, exc.reason) from None
                raise

        @app.post("/v1/action-grants/{grant_id}/proofread-step", dependencies=[Depends(reviewer)])
        def proofread_step(grant_id: Identifier, body: ProofreadStep):
            return app.state.actions.proofread_step(workspace, grant_id, reviewer=body.reviewer)

        @app.post("/v1/runs/{run_id}/spectral-risk", dependencies=[Depends(reviewer)])
        def check_spectral_risk(run_id: Identifier, body: SpectralRiskRequest):
            return app.state.actions.check_spectral_risk(workspace, run_id, matrix=body.matrix)

        @app.post("/v1/action-grants", dependencies=[Depends(trusted)])
        def issue_action(body: ActionGrant):
            now = int(time.time())
            if body.tool not in tools or body.agent not in agents or not now < body.expires_at <= now + 86400:
                raise HTTPException(422, "invalid_action_scope")
            handler = tools[body.tool]
            if "intent_id" in body.model_fields_set and body.intent_id is None:
                raise HTTPException(422, "invalid_intent")
            if "effect_units" in body.model_fields_set and body.effect_units is None:
                raise HTTPException(422, "invalid_unit_count")
            handler.verify_units(body.arguments, body.units_per_call, body.effect_units)
            grant_kwargs = body.model_dump(exclude={"arguments"})
            if grant_kwargs.get("compartments") is None and handler.compartments is not None:
                grant_kwargs["compartments"] = list(handler.compartments)
            if grant_kwargs.get("schema_hash") is None and handler.schema_hash is not None:
                grant_kwargs["schema_hash"] = handler.schema_hash
            elif handler.schema_hash is not None and grant_kwargs.get("schema_hash") != handler.schema_hash:
                raise HTTPException(422, "schema_hash_mismatch")
            return app.state.actions.issue(workspace, binding=handler.binding(body.arguments),
                                           require_budget=handler.unit_field is not None, effect=handler.effect,
                                           **grant_kwargs)

        @app.post("/v1/action-runs", dependencies=[Depends(trusted)])
        def create_run(body: Run):
            if "parent_run_id" in body.model_fields_set and body.parent_run_id is None:
                raise HTTPException(422, "invalid_parent")
            return app.state.actions.create_run(workspace, body.run_id, body.limits.model_dump(),
                                                 parent_run_id=body.parent_run_id)

        @app.get("/v1/action-runs/{run_id}", dependencies=[Depends(reviewer)])
        def run_state(run_id: Identifier):
            return app.state.actions.run_state(workspace, run_id)

        @app.delete("/v1/action-runs/{run_id}", dependencies=[Depends(reviewer)])
        def stop_run(run_id: Identifier):
            return app.state.actions.stop(workspace, run_id)

        @app.delete("/v1/action-grants/{grant_id}", dependencies=[Depends(reviewer)])
        def revoke_action(grant_id: Identifier):
            return app.state.actions.revoke(workspace, grant_id)

        @app.post("/v1/action-grants/{grant_id}/approve", dependencies=[Depends(reviewer)])
        def approve(grant_id: Identifier, body: Review):
            handler = tools.get(body.tool)
            if handler is None or handler.effect != "external":
                raise HTTPException(403, "not_external")
            return app.state.actions.approve(workspace, grant_id, binding=handler.binding(body.arguments),
                                             **body.model_dump(exclude={"arguments"}))

        @app.post("/v1/action-operations/{operation_id}/reconcile", dependencies=[Depends(reviewer)])
        def recover_action(operation_id: Identifier, body: Recovery):
            handler = tools.get(body.tool)
            if handler is None:
                raise HTTPException(403, "unregistered_tool")
            ledger = app.state.actions
            status = ledger.check_receipt_scope(workspace, operation_id, body.tool, handler.binding(body.arguments))
            if status != "completed" and not handler.verify(operation_id, transport):
                raise HTTPException(409, "unverified_receipt")
            return ledger.finish(workspace, operation_id, "completed")

        @app.post("/v1/actions")
        def execute(body: Invocation, agent: Annotated[str, Depends(worker)]):
            handler = tools.get(body.tool)
            if handler is None:
                raise HTTPException(403, "unregistered_tool")
            ledger = app.state.actions
            if handler.schema_hash is not None and body.schema_hash != handler.schema_hash:
                raise HTTPException(403, "schema_hash_mismatch")
            receipt = ledger.reserve(workspace, agent, binding=handler.binding(body.arguments), effect=handler.effect,
                                     schema_hash=body.schema_hash, arguments=body.arguments,
                                     **body.model_dump(exclude={"arguments", "schema_hash"}))
            if not receipt["fresh"]:
                return receipt
            op = receipt["operation_id"]
            result = handler.send(op, agent, body, transport)
            status = "unknown" if result is None else "completed"
            final = ledger.finish(workspace, op, status)
            if result is None and final["status"] == "completed":
                return final  # Receipt only. A concurrent lookup already proved completion.
            return {"operation_id": op, "fresh": True, "status": status,
                    **({"result": result} if result is not None else {})}

        app.include_router(create_mcp_router(workspace=workspace, tools=tools, worker=worker, transport=transport))

    if not key:
        return app

    def refund_worker(request: Request):
        return _authorize(request, refund_agents)

    @app.post("/v1/grants", dependencies=[Depends(trusted)])
    def issue(body: Grant):
        now = int(time.time())
        if body.agent not in refund_agents or not now < body.expires_at <= now + 86400:
            raise HTTPException(422, "unknown_agent_or_invalid_expiry")
        return app.state.ledger.issue(workspace, **body.model_dump())

    @app.delete("/v1/grants/{grant_id}", dependencies=[Depends(reviewer)])
    def revoke(grant_id: Identifier):
        return app.state.ledger.revoke(workspace, grant_id)

    @app.post("/v1/refunds")
    def refund(body: Refund, agent: Annotated[str, Depends(refund_worker)]):
        ledger = app.state.ledger
        op = ledger.reserve(workspace, agent, daily_limit_cents=daily, **body.model_dump())
        if op["fresh"]:
            status, receipt = app.state.stripe.submit(op)
            op = ledger.finish(workspace, op["operation_id"], status, receipt)
        return {field: op[field] for field in ("operation_id", "status", "amount_cents")}

    @app.get("/v1/operations/{operation_id}", dependencies=[Depends(reviewer)])
    def operation(operation_id: Identifier):
        return app.state.ledger.operation(workspace, operation_id)

    @app.post("/v1/operations/{operation_id}/reconcile", dependencies=[Depends(reviewer)])
    def reconcile(operation_id: Identifier, body: Receipt):
        ledger = app.state.ledger
        op = ledger.operation(workspace, operation_id)
        if not app.state.stripe.verify(op, body.refund_id):
            raise HTTPException(409, "unverified_receipt")
        return ledger.finish(workspace, operation_id, "submitted", body.refund_id)

    return app


app = create_app()
