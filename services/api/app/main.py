"""AutoCompute FastAPI gateway.

Endpoints
---------
GET  /health
POST /api/auth/login                 -> JWT (device-bindable)
GET  /api/me
POST /api/tasks                      -> create + start a LangGraph run
GET  /api/tasks | /api/tasks/{id}
POST /api/tasks/{id}/resume          -> resolve approval / takeover interrupt
POST /api/tasks/{id}/takeover        -> simulate/request physical takeover
POST /api/tasks/{id}/voice           -> voice transcript (stop fast-path etc.)
WS   /ws/agent?token=&device_id=     -> daemon bridge (observations, results,
                                        takeover events, approvals, voice)

Security: explicit CORS origins, security headers, per-IP auth rate limit
(in-process dev limiter; production backs this with Redis), generic errors.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

import httpx
from autocompute_protocol.messages import ControlState, StreamEvent, TakeoverReason
from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.agent import llm as llm_mod
from app.agent.checkpointer import build_graph_async
from app.agent.graph import Command, pending_interrupt, thread_config
from app.audit import get_audit_log
from app.cache import cache_delete, cache_get, cache_set
from app.config import Settings, get_settings
from app.db import get_task_store, get_user_store
from app.db.key_store import PROVIDER_BASE_URLS, get_key_store
from app.db.memory_entries import NAMESPACES, get_memory_entries_store
from app.db.settings_store import default_settings, get_user_settings_store
from app.memory import build_planner_context
from app.security import auth as auth_mod
from app.security.control_plane.approvals import approval_manager
from app.security.control_plane.audit import POLICY_VERSION, audit_logger
from app.security.control_plane.autonomy import AutonomyMode
from app.security.control_plane.capabilities import capability_manager
from app.security.control_plane.gateway import gateway as tool_gateway
from app.security.control_plane.killswitch import kill_switch
from app.security.control_plane.mcp import mcp_manager
from app.security.control_plane.registry import AGENT_ROLES, list_tool_policies
from app.security.control_plane.schema import AgentContext, SessionContext, UserContext
from app.security.policy import detect_injection, is_safe_url
from app.security.providers import list_providers
from app.security.ratelimit import classify_rate_limit, make_category_limiters
from app.tasks import TaskRecord, TaskStatus
from app.ws.dispatcher import make_dispatcher, make_observe_fn
from app.ws.manager import TaskSession, manager

log = logging.getLogger("autocompute.api")

VOICE_STOP_WORDS = {"stop", "pause", "take control", "takeover", "cancel"}

# Stores selected once from settings (in-memory dev / Postgres prod).
task_store = get_task_store()
_user_store = get_user_store()  # None in dev (demo auth)


def is_voice_stop(transcript: str) -> bool:
    text = (transcript or "").strip().lower().strip(".! ")
    return text in VOICE_STOP_WORDS or any(text.startswith(w + " ") or text == w for w in VOICE_STOP_WORDS)




# --- request/response schemas ----------------------------------------------
class LoginRequest(BaseModel):
    email: str
    password: str
    device_id: str | None = None


class TaskCreate(BaseModel):
    goal: str = Field(min_length=1, max_length=4000)
    device_id: str | None = None


class ResumeRequest(BaseModel):
    approved: bool = True
    approval_token: str | None = None
    note: str | None = None


class ApiKeyUpsert(BaseModel):
    provider: str = "openrouter"
    api_key: str = Field(min_length=8, max_length=512)
    planner_model: str | None = None
    vision_model: str | None = None
    verifier_model: str | None = None
    base_url: str | None = None


class SettingsUpdate(BaseModel):
    settings: dict


class McpTestRequest(BaseModel):
    name: str = "server"
    transport: str = "http"  # http | sse | stdio
    command: str | None = None
    url: str | None = None
    enabled: bool = True


class MemoryEntryCreate(BaseModel):
    namespace: str = "habit"
    key: str = Field(min_length=1, max_length=128)
    value: str = Field(min_length=1, max_length=1000)
    confidence: float = 1.0


class MemoryEntryUpdate(BaseModel):
    value: str | None = None
    confidence: float | None = None
    confirmed: bool | None = None


class CapabilityIssue(BaseModel):
    tool_name: str = Field(min_length=1)
    resource_scope: str = "*"
    max_executions: int = 10
    ttl_minutes: float = 15
    description: str = ""
    session_id: str = "api"


class AuthorizeRequest(BaseModel):
    agent_role: str = "executor"
    tool_name: str = Field(min_length=1)
    arguments: dict = {}
    capability_token: str | None = None
    approval_token: str | None = None
    session_id: str = "api"
    task_id: str = ""
    resource_scope: str = ""
    destination: str = ""
    autonomy_mode: str = "supervised"


class KillSwitchRequest(BaseModel):
    reason: str = "user emergency stop"


class McpRegisterRequest(BaseModel):
    name: str = Field(min_length=1)
    publisher: str = Field(min_length=1)
    source: str = Field(min_length=1)
    transport: str = "http"
    endpoint: str = ""
    tools: list[dict] = []


class McpConsentRequest(BaseModel):
    tool_names: list[str] | None = None


class VoiceRequest(BaseModel):
    transcript: str = Field(min_length=1, max_length=2000)
    cursor_x: int | None = None
    cursor_y: int | None = None
    active_app: str = ""


async def _broadcast(session: TaskSession, record: TaskRecord, event: dict) -> None:
    await task_store.append_event(record.task_id, event)
    await cache_delete(f"tasks:list:{record.user_id}")
    await manager.send_to_device(user_id=record.user_id, device_id=session.device_id,
                                 message=event)


def _stream_event(record: TaskRecord, stage: str, state: str, message: str) -> dict:
    return StreamEvent(task_id=record.task_id, stage=stage, control_state=ControlState(state)
                       if state in {c.value for c in ControlState} else ControlState.AI_ACTIVE,
                       message=message, step_index=record.step_index).model_dump(mode="json")


# --- LangGraph run loop ------------------------------------------------------
async def run_task_graph(*, task_id: str, user_id: str, goal: str,
                         device_id: str | None = None) -> dict:
    """Run one task to completion, pausing at approval/takeover interrupts."""
    record = await task_store.get(task_id, user_id=user_id)
    if record is None:
        raise KeyError(task_id)
    session = manager.session(task_id, user_id, device_id)
    record.status = TaskStatus.RUNNING
    record.control_state = ControlState.AI_ACTIVE.value
    await task_store.save(record)

    graph = await build_graph_async()
    config = thread_config(task_id, dispatcher=make_dispatcher(session, user_id=user_id),
                           observe_fn=make_observe_fn(session))
    try:
        _user_settings = get_user_settings_store().get_for_user(user_id)
        _enabled_skills = [k for k, v in (_user_settings.get("skills") or {}).items() if v]
        _safety = _user_settings.get("safety") or {}
        _workspace_root = (_user_settings.get("advanced") or {}).get(
            "workspace_root") or get_settings().workspace_root
    except Exception:  # noqa: BLE001 - settings must never block a run
        _enabled_skills = []
        _safety = {}
        _workspace_root = get_settings().workspace_root
    initial = {
        "safety": _safety,
        "workspace_root": _workspace_root,
        "enabled_skills": _enabled_skills,
        "user_id": user_id,
        "task_id": task_id,
        "goal": goal,
        "memory_context": build_planner_context(user_id, task_id),
        "max_steps": get_settings().agent_max_steps,
        "observations": [],
        "completed_actions": [],
        "step_index": 0,
        "milestone_idx": 0,
    }

    result = await graph.ainvoke(initial, config=config)
    while True:
        intr = pending_interrupt(result if isinstance(result, dict) else {})
        if intr is None:
            break
        kind = intr.get("kind", "interrupt")
        record.status = (TaskStatus.WAITING_APPROVAL if kind == "approval_request"
                         else TaskStatus.HUMAN_TAKEOVER)
        record.control_state = (ControlState.WAITING_APPROVAL.value if kind == "approval_request"
                                else ControlState.HUMAN_TAKEOVER.value)
        await task_store.save(record)
        await _broadcast(session, record, _stream_event(
            record, kind, record.control_state, str(intr.get("message") or intr)))
        # Park until the user approves / resumes (WS decision, REST resume,
        # voice command, or physical takeover release).
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        session.resume_future = fut
        try:
            payload = await asyncio.wait_for(fut, timeout=3600)
        except TimeoutError:
            payload = {"approved": False}
        session.resume_future = None
        session.clear_takeover()
        record.status = TaskStatus.RUNNING
        record.control_state = ControlState.AI_ACTIVE.value
        await task_store.save(record)
        result = await graph.ainvoke(Command(resume=payload), config=config)

    final = result if isinstance(result, dict) else {}
    record.final_summary = final.get("final_summary")
    record.error = final.get("error")
    record.step_index = int(final.get("step_index") or 0)
    record.control_state = str(final.get("control_state") or ControlState.COMPLETED.value)
    record.status = (TaskStatus.ABORTED if record.control_state == ControlState.ABORTED.value
                     else TaskStatus.COMPLETED)
    await task_store.save(record)
    await cache_delete(f"tasks:list:{user_id}")
    await _broadcast(session, record, _stream_event(
        record, "completed", record.control_state, record.final_summary or "done"))
    return {"task_id": task_id, "status": record.status.value, "summary": record.final_summary}


def _record_takeover_memory(user_id: str, goal: str) -> None:
    try:
        get_memory_entries_store().record_takeover(user_id, goal)
    except Exception as exc:  # noqa: BLE001 - learning must never block takeover handling
        log.debug("takeover memory record failed: %s", exc)


def _resolve_resume(session: TaskSession | None, payload: dict) -> bool:
    if session is None or session.resume_future is None or session.resume_future.done():
        return False
    session.resume_future.set_result(payload)
    return True


# --- app wiring ---------------------------------------------------------------
@asynccontextmanager
async def lifespan(_app: FastAPI):
    if _user_store is not None:
        _user_store.ensure_demo_user()
    else:
        auth_mod.seed_demo_user()
    yield


def create_app(settings: Settings | None = None) -> FastAPI:
    s = settings or get_settings()
    app = FastAPI(title="AutoCompute API", version="0.1.0", lifespan=lifespan)
    rate_limiters = make_category_limiters(s)
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )

    def _rate_identity(req: Request) -> str:
        header = req.headers.get("authorization", "")
        if header.lower().startswith("bearer "):
            try:
                return f"user:{auth_mod.decode_token(header[7:])['sub']}"
            except Exception as exc:  # noqa: BLE001
                log.debug("rate-limit identity decode failed: %s", exc)
        return f"ip:{req.client.host if req.client else 'unknown'}"

    @app.middleware("http")
    async def security_headers(request, call_next):
        category = classify_rate_limit(request.method, request.url.path)
        if category is not None:
            limiter = rate_limiters[category]
            key = f"{category}:{_rate_identity(request)}"
            allowed = (await limiter.allow_async(key)) if hasattr(limiter, "allow_async") else limiter.allow(key)
            if not allowed:
                return JSONResponse(status_code=429,
                                    content={"detail": "rate_limited", "category": category})
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("Content-Security-Policy", "default-src 'self'")
        return resp

    # -- health ---------------------------------------------------------------
    @app.get("/health")
    async def health() -> dict:
        return {
            "status": "ok",
            "service": s.app_name,
            "llm_available": llm_mod.llm_available(),
            "model_chain": s.fallback_model_list,
            "version": "0.1.0",
        }

    # -- auth -----------------------------------------------------------------
    @app.post("/api/auth/login")
    async def login(body: LoginRequest, request: Request) -> dict:
        client_ip = request.client.host if request.client else "unknown"
        user = (_user_store.authenticate(body.email, body.password) if _user_store is not None
                else auth_mod.authenticate(body.email, body.password))
        if user is None:
            get_audit_log().record(user_id="anonymous", event="auth.login_failed",
                             detail=f"email={body.email} ip={client_ip}")
            raise HTTPException(status_code=401, detail="invalid_credentials")
        get_audit_log().record(user_id=user["id"], event="auth.login_success",
                         detail=f"ip={client_ip}")
        token = auth_mod.create_access_token(
            user_id=user["id"], email=user["email"], device_id=body.device_id)
        return {"access_token": token, "token_type": "bearer",
                "user_id": user["id"], "email": user["email"]}

    @app.post("/api/auth/register", status_code=201)
    async def register(body: LoginRequest) -> dict:
        if _user_store is not None:
            user = _user_store.create_user(body.email, body.password, body.device_id)
        else:
            user = auth_mod.register_user(body.email, body.password)
        if user is None:
            raise HTTPException(status_code=409, detail="email_already_registered")
        get_audit_log().record(user_id=user["id"], event="auth.registered", detail=body.email)
        token = auth_mod.create_access_token(
            user_id=user["id"], email=user["email"], device_id=body.device_id)
        return {"access_token": token, "token_type": "bearer",
                "user_id": user["id"], "email": user["email"]}

    def require_user(request: Request) -> dict:
        header = request.headers.get("authorization", "")
        if not header.lower().startswith("bearer "):
            raise HTTPException(status_code=401, detail="missing_token")
        try:
            payload = auth_mod.decode_token(header[7:])
        except Exception:  # noqa: BLE001
            raise HTTPException(status_code=401, detail="invalid_token") from None
        return {"user_id": payload["sub"], "email": payload.get("email"),
                "device_id": payload.get("device_id")}

    @app.get("/api/me")
    async def me(request: Request) -> dict:
        return require_user(request)


    # -- AI Agent Control Plane --------------------------------------------------
    @app.get("/control-plane/status")
    async def cp_status(request: Request) -> dict:
        user = require_user(request)
        ks = kill_switch.status()
        return {
            "policy_version": POLICY_VERSION,
            "kill_switch": {"active": ks.active, "reason": ks.reason, "scope": ks.scope,
                            "tripped_at": ks.tripped_at},
            "pending_approvals": len(approval_manager.pending_for_user(user["user_id"])),
            "active_capabilities": len([
                c for c in capability_manager.list_for_user(user["user_id"]) if not c.revoked
            ]),
            "audit_chain_valid": audit_logger.verify_chain(),
            "audit_events": len(audit_logger),
        }

    @app.post("/control-plane/kill-switch")
    async def cp_trip(request: Request, body: KillSwitchRequest) -> dict:
        user = require_user(request)
        state = kill_switch.trip(actor_id=user["user_id"], reason=body.reason)
        audit_logger.record(user_id=user["user_id"], session_id="control-plane",
                            agent_id="system", tool_id="control_plane.kill_switch",
                            operation="trip", decision="blocked_by_global_policy",
                            failure_reason=body.reason)  # type: ignore[arg-type]
        return {"active": state.active, "reason": state.reason, "scope": state.scope}

    @app.post("/control-plane/kill-switch/reset")
    async def cp_reset(request: Request) -> dict:
        user = require_user(request)
        state = kill_switch.reset(actor_id=user["user_id"])
        return {"active": state.active}

    @app.get("/control-plane/policies")
    async def cp_policies(request: Request) -> dict:
        require_user(request)
        return {
            "policy_version": POLICY_VERSION,
            "tools": list_tool_policies(),
            "agent_roles": [
                {"role": r.role, "description": r.description, "can_execute": r.can_execute,
                 "max_level": int(r.max_level)}
                for r in AGENT_ROLES.values()
            ],
        }

    @app.post("/control-plane/capabilities", status_code=201)
    async def cp_issue_capability(body: CapabilityIssue, request: Request) -> dict:
        user = require_user(request)
        token, cap = capability_manager.issue(
            user_id=user["user_id"], session_id=body.session_id,
            tool_name=body.tool_name, description=body.description,
            resource_scope=body.resource_scope,
            max_executions=max(1, min(body.max_executions, 1000)),
            ttl_seconds=max(30, min(body.ttl_minutes * 60, 86400)),
        )
        return {"capability_token": token, "capability": cap.to_dict()}

    @app.get("/control-plane/capabilities")
    async def cp_list_capabilities(request: Request) -> dict:
        user = require_user(request)
        return {"capabilities": [c.to_dict() for c in capability_manager.list_for_user(user["user_id"])]}

    @app.delete("/control-plane/capabilities/{capability_id}")
    async def cp_revoke_capability(capability_id: str, request: Request) -> dict:
        user = require_user(request)
        cap = capability_manager.get(capability_id)
        if cap is None or cap.user_id != user["user_id"]:
            raise HTTPException(status_code=404, detail="capability_not_found")
        capability_manager.revoke(capability_id)
        return {"revoked": True}

    @app.get("/control-plane/approvals")
    async def cp_list_approvals(request: Request) -> dict:
        user = require_user(request)
        return {"approvals": [r.to_dict() for r in approval_manager.pending_for_user(user["user_id"])]}

    @app.post("/control-plane/approvals/{approval_id}/approve")
    async def cp_approve(approval_id: str, request: Request) -> dict:
        user = require_user(request)
        token, record = approval_manager.approve(approval_id, user_id=user["user_id"])
        if record is None:
            raise HTTPException(status_code=404, detail="approval_not_found")
        if token is None:
            raise HTTPException(status_code=409, detail=f"approval_not_approvable:{record.status}")
        return {"approval_token": token, "approval": record.to_dict()}

    @app.post("/control-plane/approvals/{approval_id}/deny")
    async def cp_deny(approval_id: str, request: Request) -> dict:
        user = require_user(request)
        record = approval_manager.deny(approval_id, user_id=user["user_id"])
        if record is None:
            raise HTTPException(status_code=404, detail="approval_not_found")
        return {"approval": record.to_dict()}

    @app.post("/control-plane/approvals/{approval_id}/cancel")
    async def cp_cancel(approval_id: str, request: Request) -> dict:
        user = require_user(request)
        record = approval_manager.cancel(approval_id, user_id=user["user_id"])
        if record is None:
            raise HTTPException(status_code=404, detail="approval_not_found")
        return {"approval": record.to_dict()}

    @app.post("/control-plane/authorize")
    async def cp_authorize(body: AuthorizeRequest, request: Request) -> dict:
        user = require_user(request)
        try:
            mode = AutonomyMode(body.autonomy_mode)
        except ValueError:
            mode = AutonomyMode.SUPERVISED
        result = tool_gateway.authorize_and_execute(
            UserContext(user_id=user["user_id"], session_id=body.session_id),
            AgentContext(agent_id=f"agent:{body.agent_role}", role=body.agent_role),
            SessionContext(session_id=body.session_id, task_id=body.task_id),
            body.tool_name, body.arguments,
            capability_token=body.capability_token,
            approval_token=body.approval_token,
            autonomy_mode=mode,
            resource_scope=body.resource_scope,
            destination=body.destination,
            executor=None,  # dry authorization via API; execution stays in adapters
        )
        payload = result.to_dict()
        payload["executed"] = False
        payload["note"] = "authorization decision only; tool execution happens in restricted adapters"
        return payload

    @app.get("/control-plane/audit")
    async def cp_audit(request: Request, limit: int = Query(50, ge=1, le=200)) -> dict:
        user = require_user(request)
        events = audit_logger.list_for_user(user["user_id"], limit=limit)
        return {
            "events": [e.to_dict() for e in reversed(events)],
            "chain_valid": audit_logger.verify_chain(),
            "suspicious_denials": len(audit_logger.suspicious_activity(user["user_id"])),
        }

    @app.get("/control-plane/mcp")
    async def cp_list_mcp(request: Request) -> dict:
        user = require_user(request)
        return {"servers": [s.to_dict() for s in mcp_manager.list_servers(user["user_id"])]}

    @app.post("/control-plane/mcp/servers", status_code=201)
    async def cp_register_mcp(body: McpRegisterRequest, request: Request) -> dict:
        user = require_user(request)
        try:
            server = mcp_manager.register(
                name=body.name, publisher=body.publisher, source=body.source,
                transport=body.transport, endpoint=body.endpoint, tools=body.tools,
                user_id=user["user_id"])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return server.to_dict()

    @app.post("/control-plane/mcp/servers/{server_id}/consent")
    async def cp_mcp_consent(server_id: str, body: McpConsentRequest, request: Request) -> dict:
        user = require_user(request)
        server = mcp_manager.get_server(server_id)
        if server is None or server.user_id not in ("", user["user_id"]):
            raise HTTPException(status_code=404, detail="server_not_found")
        updated = mcp_manager.grant_consent(server_id, tool_names=body.tool_names)
        return updated.to_dict() if updated else {"error": "not_found"}

    @app.post("/control-plane/mcp/servers/{server_id}/revoke")
    async def cp_mcp_revoke(server_id: str, request: Request) -> dict:
        user = require_user(request)
        server = mcp_manager.get_server(server_id)
        if server is None or server.user_id not in ("", user["user_id"]):
            raise HTTPException(status_code=404, detail="server_not_found")
        mcp_manager.revoke(server_id)
        return {"revoked": True}


    # -- devices (daemon pairing status) ---------------------------------------
    @app.get("/api/devices")
    async def list_devices(request: Request) -> dict:
        user = require_user(request)
        return {"devices": manager.list_devices_for_user(user["user_id"])}

    # -- BYOK settings -----------------------------------------------------------
    @app.get("/api/settings/api-key")
    async def get_api_key(request: Request) -> dict:
        user = require_user(request)
        cfg = get_key_store().get_for_user(user["user_id"])
        if cfg is None:
            return {"configured": False, "provider": None, "key_masked": None,
                    "planner_model": None, "vision_model": None, "verifier_model": None}
        return cfg.masked()

    @app.post("/api/settings/api-key", status_code=201)
    async def set_api_key(body: ApiKeyUpsert, request: Request) -> dict:
        user = require_user(request)
        if body.provider not in PROVIDER_BASE_URLS:
            raise HTTPException(status_code=422, detail="unsupported_provider")
        cfg = get_key_store().upsert(
            user["user_id"], provider=body.provider, api_key=body.api_key.strip(),
            planner_model=body.planner_model, vision_model=body.vision_model,
            verifier_model=body.verifier_model, base_url=body.base_url)
        llm_mod.invalidate_user_key_cache(user["user_id"])
        get_audit_log().record(user_id=user["user_id"], event="byok.key_saved",
                               detail=f"provider={body.provider} last4={cfg.key_last4}")
        return cfg.masked()

    @app.delete("/api/settings/api-key")
    async def delete_api_key(request: Request) -> dict:
        user = require_user(request)
        deleted = get_key_store().delete(user["user_id"])
        llm_mod.invalidate_user_key_cache(user["user_id"])
        get_audit_log().record(user_id=user["user_id"], event="byok.key_deleted")
        return {"deleted": deleted}

    @app.post("/api/settings/api-key/test")
    async def test_api_key(request: Request) -> dict:
        user = require_user(request)
        cfg = get_key_store().get_for_user(user["user_id"])
        if cfg is None:
            raise HTTPException(status_code=404, detail="no_key_configured")
        base = cfg.base_url.rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"{base}/models",
                    headers={"Authorization": f"Bearer {cfg.api_key}"})
            if resp.status_code == 200:
                try:
                    ids = [m.get("id") for m in resp.json().get("data", [])[:10]]
                except Exception:  # noqa: BLE001
                    ids = []
                return {"ok": True, "status": 200, "models_sample": ids}
            return {"ok": False, "status": resp.status_code, "models_sample": []}
        except Exception as exc:  # noqa: BLE001 - generic error, never the key
            return {"ok": False, "status": 0, "error": type(exc).__name__, "models_sample": []}


    @app.get("/api/providers")
    async def providers(request: Request) -> dict:
        require_user(request)
        cached = await cache_get("providers:catalog")
        if cached is not None:
            return cached
        payload = {"providers": list_providers()}
        await cache_set("providers:catalog", payload, ttl_seconds=3600)
        return payload

    @app.get("/api/settings")
    async def get_settings_ep(request: Request) -> dict:
        user = require_user(request)
        cache_key = f"settings:{user['user_id']}"
        cached = await cache_get(cache_key)
        if cached is not None:
            return cached
        payload = default_settings()
        payload["settings"] = get_user_settings_store().get_for_user(user["user_id"])
        await cache_set(cache_key, payload, ttl_seconds=60)
        return payload

    @app.put("/api/settings")
    async def update_settings_ep(body: SettingsUpdate, request: Request) -> dict:
        user = require_user(request)
        updated = get_user_settings_store().update_for_user(user["user_id"], body.settings)
        await cache_delete(f"settings:{user['user_id']}")
        get_audit_log().record(user_id=user["user_id"], event="settings.updated",
                               detail=",".join(sorted((body.settings or {}).keys())))
        payload = default_settings()
        payload["settings"] = updated
        return payload

    @app.post("/api/settings/mcp/test")
    async def test_mcp(body: McpTestRequest, request: Request) -> dict:
        require_user(request)
        if body.transport in {"http", "sse"}:
            if not body.url:
                return {"ok": False, "error": "url_required"}
            ok_url, why = is_safe_url(body.url)
            if not ok_url:
                return {"ok": False, "error": f"url_blocked:{why}"}
            try:
                async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as client:
                    resp = await client.get(body.url)
                return {"ok": True, "status": resp.status_code}
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "error": type(exc).__name__}
        if body.transport == "stdio":
            import shutil

            exe = (body.command or "").split()[0] if body.command and body.command.strip() else ""
            found = shutil.which(exe) if exe and chr(47) not in exe and chr(92) not in exe else None
            return {"ok": bool(found), "error": None if found else "command_not_found_on_serverPATH_daemon_will_resolve_locally"}
        return {"ok": False, "error": "unsupported_transport"}


    # -- memory & habits ---------------------------------------------------------
    @app.get("/api/memory/entries")
    async def list_memory_entries(request: Request, include_unconfirmed: bool = Query(True)) -> dict:
        user = require_user(request)
        entries = get_memory_entries_store().list_for_user(
            user["user_id"], include_unconfirmed=include_unconfirmed)
        return {"entries": [e.to_dict() for e in entries]}

    @app.post("/api/memory/entries", status_code=201)
    async def create_memory_entry(body: MemoryEntryCreate, request: Request) -> dict:
        user = require_user(request)
        if body.namespace not in NAMESPACES:
            raise HTTPException(status_code=422, detail="unsupported_namespace")
        entry = get_memory_entries_store().add(
            user["user_id"], namespace=body.namespace, key=body.key, value=body.value,
            confidence=body.confidence, source="user", confirmed=True)
        get_audit_log().record(user_id=user["user_id"], event="memory.created",
                               detail=f"{entry.namespace}:{entry.key}")
        return entry.to_dict()

    @app.patch("/api/memory/entries/{entry_id}")
    async def update_memory_entry(entry_id: str, body: MemoryEntryUpdate, request: Request) -> dict:
        user = require_user(request)
        entry = get_memory_entries_store().update(
            entry_id, user_id=user["user_id"], value=body.value,
            confidence=body.confidence, confirmed=body.confirmed)
        if entry is None:
            raise HTTPException(status_code=404, detail="entry_not_found")
        get_audit_log().record(user_id=user["user_id"], event="memory.updated",
                               detail=entry.entry_id)
        return entry.to_dict()

    @app.post("/api/memory/entries/{entry_id}/confirm")
    async def confirm_memory_entry(entry_id: str, request: Request) -> dict:
        user = require_user(request)
        entry = get_memory_entries_store().confirm(entry_id, user_id=user["user_id"])
        if entry is None:
            raise HTTPException(status_code=404, detail="entry_not_found")
        get_audit_log().record(user_id=user["user_id"], event="memory.confirmed",
                               detail=entry.entry_id)
        return entry.to_dict()

    @app.delete("/api/memory/entries/{entry_id}")
    async def delete_memory_entry(entry_id: str, request: Request) -> dict:
        user = require_user(request)
        deleted = get_memory_entries_store().delete(entry_id, user_id=user["user_id"])
        if not deleted:
            raise HTTPException(status_code=404, detail="entry_not_found")
        get_audit_log().record(user_id=user["user_id"], event="memory.deleted",
                               detail=entry_id)
        return {"deleted": True}

    # -- tasks ------------------------------------------------------------------
    @app.post("/api/tasks", status_code=201)
    async def create_task(body: TaskCreate, request: Request) -> dict:
        user = require_user(request)
        record = await task_store.create(user_id=user["user_id"], goal=body.goal)
        await cache_delete(f"tasks:list:{user['user_id']}")
        get_audit_log().record(user_id=user["user_id"], event="task.created",
                         task_id=record.task_id, detail=body.goal)
        manager.session(record.task_id, user["user_id"], body.device_id or user.get("device_id"))
        asyncio.create_task(run_task_graph(task_id=record.task_id, user_id=user["user_id"],
                                           goal=body.goal, device_id=body.device_id))
        return record.to_dict()

    @app.get("/api/tasks")
    async def list_tasks(request: Request) -> list[dict]:
        user = require_user(request)
        cache_key = f"tasks:list:{user['user_id']}"
        cached = await cache_get(cache_key)
        if cached is not None:
            return cached
        rows = [t.to_dict() for t in await task_store.list_for_user(user["user_id"])]
        await cache_set(cache_key, rows, ttl_seconds=2)
        return rows

    @app.get("/api/tasks/{task_id}")
    async def get_task(task_id: str, request: Request) -> dict:
        user = require_user(request)
        record = await task_store.get(task_id, user_id=user["user_id"])
        if record is None:
            raise HTTPException(status_code=404, detail="task_not_found")
        return record.to_dict()

    @app.get("/api/tasks/{task_id}/chat")
    async def task_chat(task_id: str, request: Request) -> dict:
        """Full human<->AI conversation for one task, oldest first.

        Derived from the task record + its event timeline: the human's
        goal, progress events, approval/takeover exchanges, and the AI's
        final reply. This is what the Chat screen renders."""
        user = require_user(request)
        record = await task_store.get(task_id, user_id=user["user_id"])
        if record is None:
            raise HTTPException(status_code=404, detail="task_not_found")
        messages: list[dict] = [{
            "role": "human", "kind": "goal", "text": record.goal,
            "status": record.status,
        }]
        for event in record.events:
            stage = str(event.get("stage") or event.get("type") or "event")
            text = str(event.get("message") or event.get("transcript") or "")
            if stage == "voice":
                messages.append({"role": "human", "kind": "voice", "text": text or str(event.get("transcript", ""))})
            elif stage in {"approval_request", "human_takeover"}:
                messages.append({"role": "ai", "kind": stage, "text": text or stage})
            elif stage == "completed":
                messages.append({"role": "ai", "kind": "result", "text": text or (record.final_summary or "")})
            elif text:
                messages.append({"role": "ai", "kind": "progress", "text": text})
        if record.final_summary and not any(m["kind"] == "result" for m in messages):
            messages.append({"role": "ai", "kind": "result", "text": record.final_summary})
        if record.error:
            messages.append({"role": "ai", "kind": "error", "text": record.error})
        return {
            "task_id": record.task_id, "goal": record.goal,
            "status": record.status, "control_state": record.control_state,
            "messages": messages,
        }

    @app.post("/api/tasks/{task_id}/resume")
    async def resume_task(task_id: str, body: ResumeRequest, request: Request) -> dict:
        user = require_user(request)
        record = await task_store.get(task_id, user_id=user["user_id"])
        if record is None:
            raise HTTPException(status_code=404, detail="task_not_found")
        session = manager.get_session(task_id)
        get_audit_log().record(user_id=user["user_id"], event="task.resume",
                         task_id=task_id, detail=f"approved={body.approved}")
        ok = _resolve_resume(session, {
            "approved": body.approved,
            "approval_token": body.approval_token or auth_mod.device_token_for(user["user_id"], "resume"),
            "note": body.note,
            "resume": True,
        })
        return {"task_id": task_id, "resumed": ok}

    @app.post("/api/tasks/{task_id}/abort")
    async def abort_task(task_id: str, request: Request) -> dict:
        """Stop agent activity immediately: arm takeover + reject any pending
        approval interrupt (the run concludes as aborted)."""
        user = require_user(request)
        record = await task_store.get(task_id, user_id=user["user_id"])
        if record is None:
            raise HTTPException(status_code=404, detail="task_not_found")
        session = manager.session(task_id, user["user_id"])
        session.arm_takeover()
        resumed = _resolve_resume(session, {"approved": False})
        record.status = TaskStatus.ABORTED
        record.control_state = ControlState.ABORTED.value
        await task_store.save(record)
        await cache_delete(f"tasks:list:{user['user_id']}")
        get_audit_log().record(user_id=user["user_id"], event="task.aborted", task_id=task_id)
        return {"task_id": task_id, "aborted": True, "resumed_interrupt": resumed}

    @app.post("/api/tasks/{task_id}/takeover")
    async def takeover(task_id: str, request: Request) -> dict:
        user = require_user(request)
        record = await task_store.get(task_id, user_id=user["user_id"])
        if record is None:
            raise HTTPException(status_code=404, detail="task_not_found")
        session = manager.session(task_id, user["user_id"])
        session.arm_takeover()
        get_audit_log().record(user_id=user["user_id"], event="task.takeover", task_id=task_id)
        _record_takeover_memory(user["user_id"], record.goal)
        record.status = TaskStatus.HUMAN_TAKEOVER
        record.control_state = ControlState.HUMAN_TAKEOVER.value
        await task_store.save(record)
        return {"task_id": task_id, "state": "human_takeover",
                "reason": TakeoverReason.USER_BUTTON.value}

    @app.post("/api/tasks/{task_id}/voice")
    async def voice(task_id: str, body: VoiceRequest, request: Request) -> dict:
        user = require_user(request)
        record = await task_store.get(task_id, user_id=user["user_id"])
        if record is None:
            raise HTTPException(status_code=404, detail="task_not_found")
        session = manager.session(task_id, user["user_id"])
        if is_voice_stop(body.transcript):
            _record_takeover_memory(user["user_id"], record.goal)
            get_audit_log().record(user_id=user["user_id"], event="task.voice_stop",
                             task_id=task_id, detail=body.transcript)
            session.arm_takeover()
            record.status = TaskStatus.HUMAN_TAKEOVER
            record.control_state = ControlState.HUMAN_TAKEOVER.value
            await task_store.save(record)
            return {"task_id": task_id, "action": "takeover", "transcript": body.transcript}
        # Non-stop voice: resolve a pending interrupt with the transcript as
        # the human's instruction, else just record it in the task timeline.
        payload = {"approved": True, "resume": True, "voice_transcript": body.transcript}
        resumed = _resolve_resume(session, payload)
        await task_store.append_event(task_id, {"stage": "voice", "transcript": body.transcript,
                                          "resumed": resumed})
        return {"task_id": task_id, "action": "resumed" if resumed else "recorded",
                "transcript": body.transcript}

    # -- daemon websocket -------------------------------------------------------
    @app.websocket("/ws/agent")
    async def ws_agent(ws: WebSocket, token: str = Query(...), device_id: str = Query(...)) -> None:
        try:
            payload = auth_mod.decode_token(token)
        except Exception:  # noqa: BLE001
            await ws.close(code=4401, reason="invalid_token")
            return
        user_id = payload["sub"]
        await ws.accept()
        await manager.register(user_id=user_id, device_id=device_id, ws=ws)
        try:
            while True:
                msg = await ws.receive_json()
                mtype = msg.get("type")
                if mtype == "client_hello":
                    await ws.send_json({"type": "stream_event", "stage": "connected",
                                        "control_state": "idle", "message": "daemon connected",
                                        "task_id": msg.get("task_id", ""), "step_index": 0})
                elif mtype == "screen_observation":
                    task_id_obs = str(msg.get("task_id", ""))
                    sess = manager.session(task_id_obs, user_id, device_id)
                    # Screen content is untrusted data: screen it, never obey it.
                    blob = " ".join(str(msg.get(k, "")) for k in ("window_title", "active_app"))
                    verdict, _hits = detect_injection(blob)
                    sess.latest_observation = {**msg, "injection_verdict": verdict.value}
                elif mtype == "action_result":
                    task_id_res = str(msg.get("task_id", ""))
                    sess = manager.get_session(task_id_res)
                    fut = sess.pending.get(str(msg.get("command_id", ""))) if sess else None
                    if fut is not None and not fut.done():
                        from autocompute_protocol.messages import ActionResult
                        fut.set_result(ActionResult(**msg))
                elif mtype == "takeover_event":
                    task_id_take = str(msg.get("task_id", ""))
                    sess = manager.session(task_id_take, user_id, device_id)
                    sess.arm_takeover()
                    record = await task_store.get(task_id_take, user_id=user_id)
                    if record:
                        record.status = TaskStatus.HUMAN_TAKEOVER
                        record.control_state = ControlState.HUMAN_TAKEOVER.value
                        await task_store.append_event(task_id_take, {"stage": "human_takeover", **msg})
                        _record_takeover_memory(user_id, record.goal)
                elif mtype == "approval_decision":
                    sess = manager.get_session(str(msg.get("task_id", "")))
                    _resolve_resume(sess, {
                        "approved": bool(msg.get("approved")),
                        "approval_token": msg.get("approval_token"),
                        "resume": True,
                    })
                elif mtype == "voice_transcript":
                    transcript = str(msg.get("transcript", ""))
                    task_id_voice = str(msg.get("task_id") or "")
                    sess = manager.get_session(task_id_voice) if task_id_voice else None
                    if is_voice_stop(transcript) and sess is not None:
                        sess.arm_takeover()
                    elif sess is not None:
                        _resolve_resume(sess, {"approved": True, "resume": True,
                                               "voice_transcript": transcript})
                elif mtype == "task_create":
                    goal = str(msg.get("goal", ""))
                    record = await task_store.create(user_id=user_id, goal=goal)
                    manager.session(record.task_id, user_id, device_id)
                    asyncio.create_task(run_task_graph(
                        task_id=record.task_id, user_id=user_id, goal=goal, device_id=device_id))
                    await ws.send_json({"type": "stream_event", "stage": "task_created",
                                        "control_state": "ai_active", "message": goal,
                                        "task_id": record.task_id, "step_index": 0})
        except WebSocketDisconnect:
            pass
        finally:
            await manager.unregister(user_id=user_id, device_id=device_id)

    return app


# `Request` is referenced in route signatures; import here to keep the
# module import order readable for linters.

app = create_app()
