"""LamTools Core HTTP routes — generic FastAPI router for the core skeleton."""

from __future__ import annotations

import asyncio
import errno
import inspect
import json
import logging
import os
import re
import stat
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from lamtools_core.export import ConversationExportService
from lamtools_core.export.serializers import full_to_zip, handoff_to_json, transcript_to_jsonl, transcript_to_markdown, transcript_to_text

from ..app.operation_catalog import OperationCatalog
from ..plugin_system.file_lock import FileLockBusy
from ..app.plan_library import (
    PlanLibraryConflict,
    read_project_text_file,
    write_project_text_file,
    PLAN_LIBRARY_DIRNAME,
    PlanLibraryConflict,
    PlanLibraryError,
    create_folder,
    create_plan,
    delete_folder,
    import_plan,
    read_project_text_file,
    write_project_text_file,
    list_plan_folders,
    move_plan,
    plan_mutation_lease,
    rename_plan,
    scan_plan_library,
    set_plan_favorite,
    set_plan_meta,
)
from ..app.project_store import ActiveProjectSessionsError, CoreProjectStore, ProjectRevisionConflictError
from ..app.session_items import SessionItemsError
from ..app.project_visuals import DEFAULT_PROJECT_COLOR_KEY, DEFAULT_PROJECT_ICON_KEY
from ..provider import ProviderConfig, ProviderRegistry
from ..run_event import (
    InMemoryRuntimeEventStore,
    RuntimeEventRecord,
    RuntimeEventStore,
)
from ..session import (
    InMemorySessionStore,
    MessageRecord,
    SessionRecord,
    SessionStore,
    build_session_record,
)
from ..usage import (
    InMemoryUsageLedger,
    UsageLedger,
    UsageRecord,
)
from ..app.runtime_permissions import merge_session_runtime_preferences

logger = logging.getLogger(__name__)


def _serialize_export_response(serializer: Callable[[Any], str], exported: Any, media_type: str) -> Response:
    # Response also encodes the produced text as UTF-8; keep both steps off-loop.
    return Response(serializer(exported), media_type=media_type)


# ---------------------------------------------------------------------------
# Pydantic request models
# ---------------------------------------------------------------------------

class SessionCreateRequest(BaseModel):
    id: str = Field(min_length=1)
    member_id: str
    title: str
    status: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class SessionUpdateRequest(BaseModel):
    title: str | None = None
    status: str | None = None
    metadata: dict[str, Any] | None = None


class ProjectCreateRequest(BaseModel):
    work_root: str = Field(min_length=1)
    name: str | None = None
    icon_key: str = DEFAULT_PROJECT_ICON_KEY
    color_key: str = DEFAULT_PROJECT_COLOR_KEY


class ProjectUpdateRequest(BaseModel):
    name: str | None = None
    icon_key: str | None = None
    color_key: str | None = None


class ProjectSessionCreateRequest(BaseModel):
    title: str = "New Session"


class AgentsMdUpdateRequest(BaseModel):
    content: str


class MessageCreateRequest(BaseModel):
    id: str = Field(min_length=1)
    role: str
    content: str
    parts: list[dict[str, Any]] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


# user:“入参：{ items: [{ kind, role:'assistant', parts:[...] }] }”+(写入助手展示
# 内容的请求体；client_item_id 是幂等键，turn_id 只在调用方明确要挂到既有回合时给。
class SessionItemsCreateRequest(BaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list)
    client_item_id: str = ""
    turn_id: str = ""


class TurnStartRequest(BaseModel):
    message: str = Field(min_length=1)
    approval_policy: str = "require"
    model_id: str = ""
    work_root: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class EventCreateRequest(BaseModel):
    id: str = ""
    name: str
    category: str
    payload: dict[str, Any] = Field(default_factory=dict)
    run_id: str = ""


class ExportRequest(BaseModel):
    mode: str = "transcript"
    format: str = ""


class ProviderCreateRequest(BaseModel):
    id: str = Field(min_length=1)
    kind: str
    name: str
    base_url: str = ""
    api_key_ref: str = ""
    default_model: str = ""
    models: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class UsageCreateRequest(BaseModel):
    id: str = Field(min_length=1)
    member_id: str
    session_id: str = ""
    provider_id: str = ""
    usage_type: str = ""
    amount: float = 0.0
    unit: str = ""
    cost: float = 0.0
    currency: str = "USD"
    metadata: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Router factory
# ---------------------------------------------------------------------------

def create_core_router(
    *,
    session_store: InMemorySessionStore | SessionStore | None = None,
    event_store: InMemoryRuntimeEventStore | RuntimeEventStore | None = None,
    provider_registry: ProviderRegistry | None = None,
    usage_ledger: InMemoryUsageLedger | UsageLedger | None = None,
    operations: OperationCatalog | None = None,
    project_store: CoreProjectStore | Callable[[], CoreProjectStore] | None = None,
    publish_event: Callable[[dict[str, Any]], Awaitable[None] | None] | None = None,
    export_service: ConversationExportService | Callable[[], ConversationExportService] | None = None,
    # user:“新增 item 写入端点（推荐）”+(写入必须走真实 turn 的投影+广播路径，那条
    # 路径只有宿主进程拿得到，所以由宿主注入；没注入时端点明确报 503，绝不假装
    # 写入成功。)
    write_items: Callable[[str, SessionItemsCreateRequest], Awaitable[dict[str, Any]]] | None = None,
) -> APIRouter:
    """Create an APIRouter with all core LamTools routes.

    Each parameter accepts the concrete in-memory implementation,
    a protocol-compatible object, or None (which creates the
    in-memory default).
    """
    # --- Defaults ---
    if session_store is None:
        _session_store: SessionStore = InMemorySessionStore()
    else:
        _session_store = session_store

    if event_store is None:
        _event_store: RuntimeEventStore = InMemoryRuntimeEventStore()
    else:
        _event_store = event_store

    if provider_registry is None:
        _provider_registry = ProviderRegistry()
    else:
        _provider_registry = provider_registry

    if usage_ledger is None:
        _usage_ledger: UsageLedger = InMemoryUsageLedger()
    else:
        _usage_ledger = usage_ledger

    _operations = operations
    _write_items = write_items

    def require_project_store() -> CoreProjectStore:
        resolved = project_store() if callable(project_store) else project_store
        if resolved is None:
            raise HTTPException(status_code=503, detail="Project storage is not configured")
        return resolved

    router = APIRouter()

    # user:“查一下 computer use 功能怎么做”+(界面要能看到 Agent 正在操作电脑，
    # 并且能随时暂停或结束，所以状态和控制各开一个只读入口)。
    @router.get("/computer-use/status")
    async def computer_use_status() -> dict[str, Any]:
        from lamtools_core.computer_use import session as computer_session

        active = computer_session.current()
        # user:“结束并非结束回合，而是返回一个用户结束了你的computer use”+
        # (结束或失败的任务不再算 active：覆盖层和胶囊要立刻收掉。)
        snapshot = active.status() if active else None
        if snapshot is not None and active is not None:
            # Only the UI needs this trusted presentation hint; model tool results stay unchanged.
            snapshot["presentation"] = active.presentation
            snapshot["window_scoped"] = active.window_scoped_presentation()
        return {"active": snapshot is not None and snapshot["state"] in computer_session.ACTIVE_STATES,
                "session": snapshot}

    @router.post("/computer-use/control")
    async def computer_use_control(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        from lamtools_core.computer_use import session as computer_session
        from lamtools_core.computer_use.session import GuardError

        body = payload or {}
        action = str(body.get("action") or "").strip().lower()
        task_id = body.get("task_id")
        if action == "stop" and (not isinstance(task_id, str) or not task_id):
            raise HTTPException(status_code=400, detail="结束桌面任务需要 task_id")
        active = computer_session.current()
        if active is None:
            raise HTTPException(status_code=404, detail="没有正在运行的桌面任务")
        try:
            if action == "pause":
                active.pause(str(body.get("reason") or "用户从界面暂停"))
            elif action == "resume":
                active.resume()
            elif action == "stop":
                if active.task_id != task_id:
                    raise HTTPException(status_code=409, detail="桌面任务已切换")
                active.stop(str(body.get("reason") or "用户从界面结束"))
            else:
                raise HTTPException(status_code=400, detail=f"不支持的 action: {action}")
        except GuardError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        snapshot = active.status()
        return {"active": snapshot["state"] in computer_session.ACTIVE_STATES, "session": snapshot}

    # user:“AI 直接在屏幕上标记、绘制、互动：箭头、框选、高亮、涂鸦、文字…
    # 用户能直接点击、圈选、批注，与 Agent 实时互动”+(覆盖层页面读标注状态，
    # 用户圈选提交走 control；能投递到会话就直接起一轮，投不进去就留在队列里)。
    @router.get("/overlay/presets/realtime-captions")
    async def desktop_realtime_captions(request: Request) -> StreamingResponse:
        from lamtools_core.overlay.text_presets import TEXT_PRESETS

        if request.client is None or request.client.host not in {"127.0.0.1", "::1"}:
            raise HTTPException(status_code=403, detail="Desktop text is local only")

        async def events():
            async for event in TEXT_PRESETS.realtime_caption_updates():
                if event is None:
                    yield ": heartbeat\n\n"
                else:
                    yield "data: " + json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n\n"

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @router.get("/overlay/presets")
    async def desktop_text_state(request: Request, response: Response) -> dict[str, Any]:
        from lamtools_core.overlay.text_presets import TEXT_PRESETS

        if request.client is None or request.client.host not in {"127.0.0.1", "::1"}:
            raise HTTPException(status_code=403, detail="Desktop text is local only")
        response.headers["Cache-Control"] = "no-store"
        result = TEXT_PRESETS.snapshot()
        realtime = getattr(request.app.state, "local_realtime", None)
        session = getattr(realtime, "session", None)
        if session is not None and not session.error and "firstFrameReceivedAt" in session.telemetry:
            # The badge follows an actual shared frame, not an optimistic UI
            # toggle/startup, and tells the native overlay which screen to use.
            monitor = dict(zip(("x", "y", "width", "height"), session.monitor)) if session.monitor else None
            result["realtime_sharing"] = {"monitor": monitor}
            if getattr(session, "subtitle_divider_ready", False):
                from lamtools_core.config.realtime_preferences import realtime_subtitle_backdrop

                result["realtime_sharing"].update(
                    subtitle_divider=True, subtitle_session=session.id,
                    subtitle_backdrop=realtime_subtitle_backdrop(),
                    tool_busy=bool(getattr(getattr(getattr(session, "main_agent", None), "tools", None),
                                           "active_calls", 0)),
                )
        return result

    # user:“TTS x Interact 对于字幕，TTS，TTS 完成后，字幕再关闭 time=max（音频，长度补偿时间）”
    # +(跨 WebView 的播放回执写入原字幕状态；不让模型猜时长或操作透明窗口)
    @router.post("/overlay/presets/subtitle-playback")
    async def desktop_subtitle_playback(payload: dict[str, Any], request: Request) -> dict[str, Any]:
        from lamtools_core.overlay.text_presets import TEXT_PRESETS

        if request.client is None or request.client.host not in {"127.0.0.1", "::1"}:
            raise HTTPException(status_code=403, detail="Desktop text is local only")
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            raise HTTPException(status_code=415, detail="JSON playback event required")
        try:
            if payload.get("action") == "show" and payload.keys() == {"action", "playbackId", "text"}:
                if not isinstance(payload["playbackId"], str):
                    raise ValueError("需要本机播放的关联编号。")
                return {"accepted": True, **TEXT_PRESETS.subtitle(payload["text"], playback_id=payload["playbackId"])}
            if payload.get("action") == "ended" and payload.keys() == {"action", "playbackId", "reason", "at"}:
                return {"accepted": TEXT_PRESETS.subtitle_playback_ended(
                    payload["playbackId"], payload["reason"], payload["at"]
                )}
            action = payload.get("action")
            required = {"action", "client", "generation", "playbackId", "at"}
            if (action in ("cue", "completed", "detached") and
                    payload.keys() == (required | {"text"} if action == "cue" else required)):
                return {"accepted": TEXT_PRESETS.realtime_playback_event(
                    payload["client"], payload["generation"], payload["playbackId"],
                    action, payload["at"], text=payload.get("text"),
                )}
            raise ValueError("无法识别字幕播放事件。")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    async def overlay_event_payload(request: Request) -> dict:
        if request.client is None or request.client.host not in {"127.0.0.1", "::1"}:
            raise HTTPException(status_code=403, detail="Desktop text is local only")
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            raise HTTPException(status_code=415, detail="JSON desktop audio event required")
        body = await request.body()
        if len(body) > 8_192:
            raise HTTPException(status_code=413, detail="Desktop audio event too large")
        try:
            payload = await request.json()
        except (ValueError, UnicodeDecodeError) as exc:
            raise HTTPException(status_code=400, detail="Invalid desktop audio event") from exc
        if not isinstance(payload, dict):
            raise HTTPException(status_code=400, detail="Desktop audio event must be an object")
        return payload

    @router.post("/overlay/presets/subtitle-listening")
    async def desktop_subtitle_listening(request: Request) -> dict[str, Any]:
        from lamtools_core.overlay.text_presets import TEXT_PRESETS

        payload = await overlay_event_payload(request)
        try:
            source = payload.pop("source", None)
            if source is not None and (source != "realtime" or payload.get("kind") != "start"):
                raise ValueError("Invalid desktop listening source")
            realtime = getattr(request.app.state, "local_realtime", None)
            session = getattr(realtime, "session", None)
            allow_unbound = source == "realtime" and session is not None and not session.error
            return TEXT_PRESETS.subtitle_listening(payload, allow_unbound=allow_unbound)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/overlay/presets/realtime-intro")
    async def desktop_realtime_intro(request: Request) -> dict[str, Any]:
        from lamtools_core.overlay.text_presets import TEXT_PRESETS

        payload = await overlay_event_payload(request)
        kind = payload.get("kind")
        expected = {"kind", "session"} if kind == "cancel" else {"kind", "session", "locale"}
        if payload.keys() != expected:
            raise HTTPException(status_code=400, detail="Invalid realtime entrance event")
        realtime = getattr(request.app.state, "local_realtime", None)
        active = getattr(realtime, "session", None)
        # Desktop confirms the first PCM frame; Core independently requires the
        # first accepted screen sample in the same run. No model prewarm is required.
        if kind == "ready" and (active is None or active.id != payload["session"]
                                or active.error or not active.telemetry.get("firstFrameReceivedAt")):
            return {"accepted": False}
        try:
            accepted = TEXT_PRESETS.realtime_intro(kind, payload["session"], payload.get("locale"))
            # user:“让中间那个线常显可以吗？”+(就绪后分隔线跟随当前实时会话，
            # 不跟着开场超时、听写或播报队列走。原有开场和音频不变。)
            if active is not None and active.id == payload["session"]:
                if kind == "ready" and accepted:
                    active.subtitle_divider_ready = True
                elif kind == "cancel":
                    accepted = accepted or getattr(active, "subtitle_divider_ready", False)
                    active.subtitle_divider_ready = False
            return {"accepted": accepted}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/overlay/presets/subtitle-voice")
    async def desktop_subtitle_voice(request: Request) -> dict[str, Any]:
        from lamtools_core.overlay.text_presets import TEXT_PRESETS

        payload = await overlay_event_payload(request)
        if payload.keys() != {"client", "enabled"}:
            raise HTTPException(status_code=400, detail="Invalid desktop subtitle voice event")
        try:
            return TEXT_PRESETS.subtitle_voice(payload["client"], payload["enabled"])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # user:“直接合成就行，不需要等待标注显示动画结束”+(只接收桌面端当前画布的透明 PNG，不接收路径或脚本)
    @router.post("/overlay/presets/layer/{canvas_id}")
    async def desktop_canvas_layer(canvas_id: str, request: Request) -> dict[str, bool]:
        from lamtools_core.overlay.text_presets import MAX_LAYER_BYTES, TEXT_PRESETS

        if request.client is None or request.client.host not in {"127.0.0.1", "::1"}:
            raise HTTPException(status_code=403, detail="Desktop text is local only")
        if not re.fullmatch(r"[0-9a-f]{32}", canvas_id) or request.headers.get("content-type") != "image/png":
            raise HTTPException(status_code=400, detail="Invalid canvas layer")
        raw = bytearray()
        async for part in request.stream():
            if len(raw) + len(part) > MAX_LAYER_BYTES:
                raise HTTPException(status_code=413, detail="Canvas layer too large")
            raw.extend(part)
        return {"accepted": TEXT_PRESETS.note_layer(canvas_id, bytes(raw))}

    @router.get("/overlay/interactive")
    async def desktop_interactive_state(request: Request, response: Response) -> dict[str, Any]:
        from lamtools_core.overlay.interactive import snapshot

        if request.client is None or request.client.host not in {"127.0.0.1", "::1"}:
            raise HTTPException(status_code=403, detail="Desktop play is local only")
        response.headers["Cache-Control"] = "no-store"
        return {"interactive": snapshot()}

    @router.get("/overlay/state")
    async def overlay_state() -> dict[str, Any]:
        from lamtools_core.overlay import store as overlay_store

        return overlay_store.current().snapshot()

    @router.get("/overlay/assets/{name}")
    async def overlay_asset(name: str) -> Response:
        # 表情包图片只按服务端生成的名字读取，不接受路径片段。
        from lamtools_core.overlay import assets as overlay_assets

        path = overlay_assets.path_for(name)
        if path is None:
            raise HTTPException(status_code=404, detail="标注资源不存在")
        return FileResponse(path)

    @router.post("/overlay/control")
    async def overlay_control(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        from lamtools_core.overlay import store as overlay_store

        body = payload or {}
        action = str(body.get("action") or "").strip().lower()
        active = overlay_store.current()
        if action == "show":
            # 自动化与联调入口：和桌面工具画的是同一份状态。
            try:
                ids = active.apply(body.get("marks") or [])
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            return {"ok": True, "ids": ids, **active.snapshot()}
        if action == "append":
            try:
                added = active.append_shapes(body.get("id"), body.get("shapes") or [])
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            return {"ok": True, "added": added, **active.snapshot()}
        if action == "clear":
            try:
                removed = active.clear(ids=body.get("ids") or [], all_marks=bool(body.get("all")))
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            return {"ok": True, "removed": removed, **active.snapshot()}
        if action == "capture":
            # user:“对外开放API，可外部调用批注功能”+(外部程序让交互层进框选态；
            # 页面取走请求后 snapshot 里的 capture_requested 会变回 false)。
            active.request_capture()
            return {"ok": True, **active.snapshot()}
        if action == "capture_ack":
            active.take_capture_request()
            return {"ok": True, **active.snapshot()}
        raise HTTPException(status_code=400, detail=f"不支持的 action: {action}")

    # user:“让 Agent Loop 能直接调用：打开/切换标签、快照、点击、输入、等待、截图”+
    # (Agent 的 browser 工具在 Core 进程里，网页在桌面宿主的子 webview 里；
    # 主窗口轮询取走待执行请求、用 Tauri 命令执行，再把结构化结果写回来)。
    @router.get("/browser/agent/pending")
    async def browser_agent_pending() -> dict[str, Any]:
        from lamtools_core import browser as browser_agent

        return {"requests": browser_agent.take_pending()}

    @router.post("/browser/agent/result")
    async def browser_agent_result(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        from lamtools_core import browser as browser_agent

        body = payload or {}
        try:
            return browser_agent.submit_result(body)
        except browser_agent.BrowserChannelError as exc:
            raise HTTPException(status_code=422, detail=exc.message) from exc

    def require_export_service() -> ConversationExportService:
        resolved = export_service() if callable(export_service) else export_service
        if resolved is None:
            raise HTTPException(status_code=503, detail="Export service is not configured")
        return resolved

    @router.get("/sessions/{session_id}/export/capabilities")
    async def export_capabilities(session_id: str) -> dict[str, Any]:
        del session_id
        require_export_service()
        return {
            "transcript": ["markdown", "txt", "jsonl"],
            "handoff": ["json"],
            "full": ["zip"],
        }

    @router.post("/sessions/{session_id}/export")
    async def export_session(session_id: str, body: ExportRequest) -> Response:
        service = require_export_service()
        mode = body.mode.strip().lower()
        output_format = body.format.strip().lower()
        full_export = mode == "full" and output_format == "zip"
        export_id = uuid.uuid4().hex[:8] if full_export else None
        request_started_at = time.perf_counter()
        stage = "validate"
        if export_id is not None:
            logger.info("full session export %s stage=request_started", export_id)
        try:
            if mode == "transcript":
                exported = await service.transcript(session_id)
                if output_format == "markdown":
                    return await asyncio.to_thread(_serialize_export_response, transcript_to_markdown, exported, "text/markdown")
                if output_format == "txt":
                    return await asyncio.to_thread(_serialize_export_response, transcript_to_text, exported, "text/plain")
                if output_format == "jsonl":
                    return await asyncio.to_thread(_serialize_export_response, transcript_to_jsonl, exported, "application/x-ndjson")
            elif mode == "full" and output_format == "zip":
                stage = "load_full_archive"
                exported = await service.full(session_id, operation_id=export_id)
            elif mode == "handoff" and output_format == "json":
                exported = await service.handoff(session_id)
            else:
                raise HTTPException(status_code=422, detail="Unsupported export mode or format")
            if mode == "full" and output_format == "zip":
                stage = "serialize_zip"
                zip_started_at = time.perf_counter()
                archive = await asyncio.to_thread(full_to_zip, exported)
                logger.info(
                    "full session export %s stage=zip_ready duration_ms=%d bytes=%d",
                    export_id,
                    round((time.perf_counter() - zip_started_at) * 1000),
                    len(archive),
                )
                stage = "prepare_response"
                response = Response(archive, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{session_id}.zip"'})
                logger.info(
                    "full session export %s stage=response_ready total_ms=%d bytes=%d",
                    export_id,
                    round((time.perf_counter() - request_started_at) * 1000),
                    len(archive),
                )
                return response
            if mode == "handoff":
                return await asyncio.to_thread(_serialize_export_response, handoff_to_json, exported, "application/json")
            raise HTTPException(status_code=422, detail="Unsupported export mode or format")
        except LookupError as exc:
            if export_id is not None:
                logger.info(
                    "full session export %s stage=failed at=%s error=not_found total_ms=%d",
                    export_id,
                    stage,
                    round((time.perf_counter() - request_started_at) * 1000),
                )
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            if export_id is not None:
                logger.warning(
                    "full session export %s stage=failed at=%s error_type=%s total_ms=%d",
                    export_id,
                    stage,
                    type(exc).__name__,
                    round((time.perf_counter() - request_started_at) * 1000),
                )
            raise

    # The public protocol calls sessions "threads"; retain both spellings
    # while the older session endpoints remain supported.
    @router.get("/threads/{thread_id}/export/capabilities")
    async def export_thread_capabilities(thread_id: str) -> dict[str, Any]:
        return await export_capabilities(thread_id)

    @router.post("/threads/{thread_id}/export")
    async def export_thread(thread_id: str, body: ExportRequest) -> Response:
        return await export_session(thread_id, body)

    # ==================================================================
    # Session routes
    # ==================================================================

    @router.get("/sessions")
    async def list_sessions() -> list[dict[str, Any]]:
        sessions = await _store_call(_session_store.list)
        rows = [session.to_dict() for session in sessions]
        get_completion_ids = getattr(_session_store, "list_completion_ids", None)
        if callable(get_completion_ids):
            completed = [session.id for session in sessions if session.status in ("completed", "done")]
            completions = await _store_call(get_completion_ids, completed)
            for row in rows:
                if completion_id := completions.get(row["id"]):
                    row["completion_id"] = completion_id
        return rows

    @router.post("/sessions", status_code=201)
    async def create_session(body: SessionCreateRequest) -> dict[str, Any]:
        from lamtools_core.app.session_architecture import is_protagonist_session
        if is_protagonist_session(body.id or ""):
            raise HTTPException(status_code=409, detail="Sunday protagonist is created by Core")
        if _has_project_metadata(body.metadata):
            raise HTTPException(status_code=422, detail="Use the project session endpoint for project-owned sessions")
        record = build_session_record(
            session_id=body.id,
            member_id=body.member_id,
            title=body.title,
            status=body.status,
            metadata=body.metadata,
        )
        await _store_call(_session_store.create, record)
        return record.to_dict()

    @router.get("/sessions/{session_id}")
    async def get_session(session_id: str) -> dict[str, Any]:
        record = await _store_call(_session_store.get, session_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Session not found")
        return record.to_dict()

    @router.patch("/sessions/{session_id}")
    async def update_session(
        session_id: str,
        body: SessionUpdateRequest,
    ) -> dict[str, Any]:
        existing = await _store_call(_session_store.get, session_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="Session not found")
        from lamtools_core.app.session_architecture import PROTAGONIST_TITLE, is_protagonist_session
        if is_protagonist_session(session_id) and body.title is not None and body.title != PROTAGONIST_TITLE:
            raise HTTPException(status_code=409, detail="Sunday protagonist has a fixed title")
        patch_method = getattr(_session_store, "patch", None)
        # CoreDbSessionStore merges metadata inside its transaction. Passing
        # the earlier full snapshot would replay unrelated settings from before
        # another client could update them. Only legacy replace-style stores
        # need the complete merged record here.
        metadata = _validated_session_metadata(
            existing.metadata, body.metadata, merge=patch_method is None,
        )
        if patch_method is not None:
            record = await _store_call(
                patch_method,
                session_id,
                title=body.title,
                status=body.status,
                metadata=metadata,
            )
            if record is None:
                raise HTTPException(status_code=404, detail="Session not found")
        else:
            record = existing
            if body.title is not None:
                record.title = body.title
            if body.status is not None:
                record.status = body.status
            if metadata is not None:
                record.metadata = metadata
            await _store_call(_session_store.update, record)
        # Mirror the autotitle session/updated broadcast so every live client
        # refreshes its sidebar when a session is renamed through REST.
        if publish_event is not None and body.title is not None:
            await _store_call(
                publish_event,
                {
                    "method": "session/updated",
                    "thread_id": session_id,
                    "payload": {"session": {"title": record.title}},
                },
            )
        return record.to_dict()

    @router.delete("/sessions/{session_id}", status_code=204)
    async def delete_session(session_id: str) -> Response:
        from lamtools_core.app.session_architecture import is_protagonist_session
        if is_protagonist_session(session_id):
            raise HTTPException(status_code=409, detail="Sunday protagonist cannot be deleted")
        from ..app.persistence_host import RevisionConflictError
        from lamtools_core.runtime.desktop_lease import owned_desktop, stop_desktop
        read_revision = getattr(_session_store, "get_readonly_revision", None)
        if read_revision is not None:
            current = await _store_call(read_revision, session_id)
            if current is None:
                raise HTTPException(status_code=404, detail="Session not found")
            record, revision = current
            delete_options = {"expected_revision": revision}
        else:
            record = await _store_call(_session_store.get, session_id)
            delete_options = {}
        if record is None:
            raise HTTPException(status_code=404, detail="Session not found")
        if str(record.status).lower() in {"running", "waiting", "interrupting"}:
            raise HTTPException(status_code=409, detail="Stop the active session before deleting it")
        # Use the revision observed by the same status check: another client
        # can start or edit this session before the delete transaction runs.
        old_desktop = owned_desktop(session_id)
        try:
            deleted = await _store_call(_session_store.delete, session_id, **delete_options)
        except RevisionConflictError as exc:
            raise HTTPException(status_code=409, detail="Session changed; refresh before deleting") from exc
        if not deleted:
            raise HTTPException(status_code=404, detail="Session not found")
        await stop_desktop(old_desktop, "会话已删除")
        runtime = getattr(_session_store, "_persistent_program_runtime", None)
        if runtime is not None:
            runtime.reset(session_id)
        return Response(status_code=204)

    @router.get("/sessions/{session_id}/messages")
    async def list_messages(session_id: str) -> list[dict[str, Any]]:
        return [m.to_dict() for m in await _store_call(_session_store.list_messages, session_id)]

    @router.post("/sessions/{session_id}/messages", status_code=201)
    async def create_message(
        session_id: str,
        body: MessageCreateRequest,
    ) -> dict[str, Any]:
        # user:“把「写得进、看不见」这个陷阱堵上：若最终保留 POST /messages，
        # 它要么改成写 items，要么返回明确提示（不要 201 静默成功）”+(这里只写
        # 对话记录表 messages，界面气泡永远读不到它。助手内容一律指到 items 端点，
        # 用户记录继续可写但回执里写明「界面不显示」。)
        if str(body.role).strip().lower() == "assistant":
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "ASSISTANT_MESSAGE_NOT_VISIBLE",
                    "message": (
                        "POST /messages 只写对话记录表，界面气泡不会出现这条内容。"
                        "助手回复请用 POST /api/core/sessions/{session_id}/items。"
                    ),
                    "use": f"/api/core/sessions/{session_id}/items",
                },
            )
        record = MessageRecord(
            id=body.id,
            session_id=session_id,
            role=body.role,
            content=body.content,
            parts=body.parts,
            metadata=body.metadata,
        )
        await _store_call(_session_store.add_message, record)
        payload = record.to_dict()
        # 明确的可见性回执：避免调用方把 201 当成「用户已经看到」。
        payload["visible_in_ui"] = False
        payload["visibility_notice"] = (
            "这条记录只存在于对话记录表，界面不显示；要出现在会话里请用 items 端点。"
        )
        return payload

    # user:“POST /api/core/sessions/{id}/items”+(写助手展示内容：core.items +
    # item_order 由真实 turn 的投影路径落库，live 通道广播同一套 runItem 事件，
    # 界面立即出气泡；不触发模型运行、不建 user turn、不写 messages 表。)
    @router.post("/sessions/{session_id}/items", status_code=201)
    async def create_session_items(
        session_id: str,
        body: SessionItemsCreateRequest,
    ) -> dict[str, Any]:
        session = await _store_call(_session_store.get, session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found")
        if _write_items is None:
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "ITEM_WRITE_UNAVAILABLE",
                    "message": "这个进程没有接上 item 写入通道（缺少宿主注入的持久化与广播）。",
                },
            )
        try:
            return await _write_items(session_id, body)
        except SessionItemsError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    @router.post("/sessions/{session_id}/turns")
    async def start_turn(
        session_id: str,
        body: TurnStartRequest,
        request: Request,
    ) -> dict[str, Any]:
        session = await _store_call(_session_store.get, session_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found")
        if _operations is None or not _operations.has("turn.start"):
            raise HTTPException(status_code=503, detail="Core turn operation is not configured")

        user_message = MessageRecord(
            id=f"user-{uuid.uuid4().hex[:12]}",
            session_id=session_id,
            role="user",
            content=body.message,
        )
        await _store_call(_session_store.add_message, user_message)
        # Note: the session title is left to the live autotitle path (first
        # message -> LLM-generated title inside the turn.start operation). No
        # text fallback here — a pre-set fallback would trip the autotitle
        # guard and permanently block the LLM title.
        await _update_session_status(session, _session_store, "running")

        # A browser request (carrying an Origin header) cannot self-grant
        # auto-approval; only local non-browser callers may pass an explicit
        # policy (audit 03 S1).
        approval_policy = "require" if request.headers.get("origin") is not None else body.approval_policy
        try:
            result = await _operations.execute(
                "turn.start",
                {
                    "thread_id": session_id,
                    "session_id": session_id,
                    "message": body.message,
                    "approval_policy": approval_policy,
                    **({"model_id": body.model_id} if body.model_id else {}),
                    **({"work_root": body.work_root} if body.work_root else {}),
                    "metadata": body.metadata,
                },
                metadata={"source": "core_http"},
            )
        except Exception as exc:
            await _update_session_status(session, _session_store, "failed")
            failure = MessageRecord(
                id=f"system-{uuid.uuid4().hex[:12]}",
                session_id=session_id,
                role="system",
                content=str(exc),
                parts=[_system_part("Core 执行失败", str(exc), status="error")],
                metadata={"source": "core_http", "error": str(exc)},
            )
            await _store_call(_session_store.add_message, failure)
            raise HTTPException(status_code=500, detail=str(exc))

        payload = dict(result.payload or {})
        run_items = _run_items_from_payload(payload)
        for item in run_items:
            _append_run_item_event(_event_store, session_id=session_id, run_id=str(payload.get("run_id") or ""), item=item)

        part_items = _message_part_items_from_payload(payload, fallback=run_items)
        parts = _message_parts_from_run_items(part_items)
        content = _assistant_content(payload, parts)
        assistant_message = MessageRecord(
            id=f"assistant-{uuid.uuid4().hex[:12]}",
            session_id=session_id,
            role="assistant",
            content=content,
            parts=parts,
            metadata={
                "source": "core_http",
                "operation": result.name,
                "operation_status": result.status,
                "run_id": payload.get("run_id") or "",
                "decision": payload.get("decision") or "",
                "document_path": payload.get("document_path") or "",
            },
        )
        await _store_call(_session_store.add_message, assistant_message)
        await _update_session_status(session, _session_store, "completed" if result.status == "ok" else "failed")

        return {
            "status": result.status,
            "operation": result.name,
            "payload": payload,
            "user_message": user_message.to_dict(),
            "assistant_message": assistant_message.to_dict(),
        }

    # ==================================================================
    # Project routes
    # ==================================================================

    @router.get("/projects")
    async def list_projects() -> dict[str, Any]:
        store = require_project_store()
        return {"projects": [project.to_dict() for project in await store.list()]}

    @router.post("/projects", status_code=201)
    async def create_project(body: ProjectCreateRequest, response: Response) -> dict[str, Any]:
        store = require_project_store()
        try:
            project, session, created = await store.create_with_initial_session(
                body.work_root,
                name=body.name,
                icon_key=body.icon_key,
                color_key=body.color_key,
            )
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if not created:
            response.status_code = 200
        return {"project": project.to_dict(), "session": session.to_dict()}

    @router.get("/projects/{project_id}")
    async def get_project(project_id: str) -> dict[str, Any]:
        project = await require_project_store().get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return project.to_dict()

    @router.patch("/projects/{project_id}")
    async def update_project(project_id: str, body: ProjectUpdateRequest) -> dict[str, Any]:
        try:
            project = await require_project_store().update(
                project_id,
                name=body.name,
                icon_key=body.icon_key,
                color_key=body.color_key,
            )
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return project.to_dict()

    @router.delete("/projects/{project_id}", status_code=204)
    async def delete_project(project_id: str, expected_revision: int | None = None) -> Response:
        # user:“审查这些工作树，合并进主线” + pass the same revision to the existing store transaction.
        if expected_revision is not None and expected_revision < 1:
            raise HTTPException(status_code=422, detail="Invalid project revision")
        try:
            deleted = await require_project_store().delete_with_sessions(
                project_id, expected_revision=expected_revision,
            )
        except ProjectRevisionConflictError as exc:
            raise HTTPException(status_code=409, detail="项目已修改，请刷新后重新确认删除") from exc
        except ActiveProjectSessionsError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if not deleted:
            raise HTTPException(status_code=404, detail="Project not found")
        return Response(status_code=204)

    @router.get("/projects/{project_id}/sessions")
    async def list_project_sessions(project_id: str) -> dict[str, Any]:
        store = require_project_store()
        if await store.get(project_id) is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return {"sessions": [session.to_dict() for session in await store.list_sessions(project_id)]}

    @router.post("/projects/{project_id}/sessions", status_code=201)
    async def create_project_session(project_id: str, body: ProjectSessionCreateRequest) -> dict[str, Any]:
        try:
            session = await require_project_store().create_session(project_id, title=body.title)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail="Project not found") from exc
        except OSError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return session.to_dict()

    @router.get("/projects/{project_id}/agents-md")
    async def get_project_agents_md(project_id: str) -> dict[str, str | bool]:
        try:
            agents_md = await require_project_store().read_agents_md(project_id)
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if agents_md is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return agents_md

    @router.put("/projects/{project_id}/agents-md")
    async def update_project_agents_md(
        project_id: str,
        body: AgentsMdUpdateRequest,
    ) -> dict[str, str | bool]:
        try:
            agents_md = await require_project_store().write_agents_md(project_id, body.content)
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if agents_md is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return agents_md

    # ==================================================================
    # Project file routes (for Stage pane file tree & preview)
    # ==================================================================

    _IGNORED_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", "dist", ".pytest_cache", ".mypy_cache", ".ruff_cache"}

    @router.get("/projects/{project_id}/files")
    async def list_project_files(project_id: str, path: str = "") -> dict[str, Any]:
        store = require_project_store()
        project = await store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return await asyncio.to_thread(_list_stage_files, store, project.work_root, path)

    def _list_stage_files(store, work_root: str, path: str) -> dict[str, Any]:
        root = Path(work_root)
        target = (root / path).resolve() if path else root
        try:
            target.relative_to(root)
        except ValueError:
            raise HTTPException(status_code=403, detail="Path escapes project root")
        # user:“最好修复一下这个 bug”+(打开兜底项目文件列表时即恢复根目录。)
        try:
            store.restore_fallback_workspace(root)
        except OSError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if not target.exists():
            raise HTTPException(status_code=404, detail="Path not found")
        if not target.is_dir():
            raise HTTPException(status_code=400, detail="Path is not a directory")
        entries = []
        try:
            for item in target.iterdir():
                # One metadata snapshot per entry keeps type and size consistent
                # even while an agent is writing, replacing or removing files.
                try:
                    info = item.stat()
                except (FileNotFoundError, NotADirectoryError):
                    continue
                except OSError as exc:
                    if exc.errno == errno.ELOOP or getattr(exc, "winerror", None) == 1921:
                        continue
                    raise
                is_directory = stat.S_ISDIR(info.st_mode)
                if is_directory and item.name in _IGNORED_DIRS:
                    continue
                if not is_directory and not stat.S_ISREG(info.st_mode):
                    continue
                entries.append({
                    "name": item.name,
                    "type": "directory" if is_directory else "file",
                    "size": 0 if is_directory else info.st_size,
                    "ext": "" if is_directory else item.suffix.lower().lstrip("."),
                })
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="Path not found") from None
        except NotADirectoryError:
            raise HTTPException(status_code=400, detail="Path is not a directory") from None
        except PermissionError:
            raise HTTPException(status_code=403, detail="Permission denied") from None
        entries.sort(key=lambda row: (row["type"] != "directory", row["name"].lower()))
        return {"entries": entries, "path": path}

    @router.get("/projects/{project_id}/files/exists")
    async def project_file_exists(project_id: str, path: str) -> dict[str, bool]:
        """Existence check for the turn-outcome registry.

        user:“成果登记处登记胶囊”+(汇报文本里提到的二进制文件也要能进本轮产出，
        不能再用“能按 UTF-8 读出正文”当作存在性判断)。
        """
        if not path:
            raise HTTPException(status_code=400, detail="path is required")
        store = require_project_store()
        project = await store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return await asyncio.to_thread(_stage_file_exists, project.work_root, path)

    def _stage_file_exists(work_root: str, path: str) -> dict[str, bool]:
        root = Path(work_root).resolve()
        target = (root / path).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            raise HTTPException(status_code=403, detail="Path escapes project root") from None
        return {"exists": target.is_file()}

    def project_text_error(error: Exception):
        if isinstance(error, (PlanLibraryConflict, FileLockBusy)):
            return HTTPException(status_code=409, detail="文件已修改或正在保存，你的草稿未覆盖原文件")
        if isinstance(error, FileNotFoundError):
            return HTTPException(status_code=404, detail="File not found")
        if isinstance(error, IsADirectoryError):
            return HTTPException(status_code=400, detail="Path is not a file")
        if isinstance(error, UnicodeError):
            return HTTPException(status_code=422, detail="File is not valid UTF-8 text")
        if isinstance(error, (PermissionError, ValueError)):
            return HTTPException(status_code=403, detail="Path is outside the project or cannot be accessed")
        return HTTPException(status_code=500, detail="Project file operation failed")

    @router.get("/projects/{project_id}/files/content")
    async def read_project_file_content(project_id: str, path: str) -> dict[str, str]:
        if not path:
            raise HTTPException(status_code=400, detail="path is required")
        project = await require_project_store().get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        try:
            return await asyncio.to_thread(read_project_text_file, project.work_root, path)
        except (OSError, ValueError) as error:
            raise project_text_error(error) from None


    @router.get("/projects/{project_id}/files/raw")
    async def read_project_file_raw(project_id: str, path: str):
        if not path:
            raise HTTPException(status_code=400, detail="path is required")
        store = require_project_store()
        project = await store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return await asyncio.to_thread(_read_stage_file_raw, project.work_root, path)

    def _read_stage_file_raw(work_root: str, path: str):
        root = Path(work_root)
        target = (root / path).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            raise HTTPException(status_code=403, detail="Path escapes project root")
        if not target.exists():
            raise HTTPException(status_code=404, detail="File not found")
        if not target.is_file():
            raise HTTPException(status_code=400, detail="Path is not a file")
        return FileResponse(str(target))

    @router.put("/projects/{project_id}/files/content")
    async def write_project_file_content(project_id: str, path: str, body: dict):
        if not path:
            raise HTTPException(status_code=400, detail="path is required")
        content = body.get("content")
        if type(content) is not str:
            raise HTTPException(status_code=400, detail="content must be text")
        revision = body.get("expected_revision")
        if "expected_revision" in body and (
            not isinstance(revision, str) or re.fullmatch(r"sha256:[0-9a-f]{64}", revision) is None
        ):
            raise HTTPException(status_code=400, detail="expected_revision is invalid")
        project = await require_project_store().get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        try:
            return await asyncio.to_thread(
                write_project_text_file, project.work_root, path, content, expected_revision=revision,
            )
        except (OSError, ValueError, PlanLibraryConflict, FileLockBusy) as error:
            raise project_text_error(error) from None


    # ==================================================================
    # Plan library routes (方案/ folder — the library lists what is on disk)
    # ==================================================================

    @router.get("/projects/{project_id}/plan-library")
    async def list_plan_library(project_id: str) -> dict[str, Any]:
        store = require_project_store()
        project = await store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        # Reading every plan and walking nested folders can wait on slow disks.
        return await asyncio.to_thread(lambda: {
            "dir": PLAN_LIBRARY_DIRNAME,
            "entries": scan_plan_library(project.work_root),
            "folders": list_plan_folders(project.work_root),
        })

    @router.post("/projects/{project_id}/plan-library/files")
    async def create_plan_library_file(project_id: str, body: dict) -> dict[str, Any]:
        store = require_project_store()
        project = await store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        try:
            entry = await asyncio.to_thread(
                create_plan,
                project.work_root,
                str(body.get("name") or ""),
                folder=str(body.get("folder") or ""),
                plan_type=str(body.get("type") or ""),
                topic=str(body.get("topic") or ""),
            )
        except PlanLibraryConflict as cause:
            raise project_text_error(cause) from None
        except PlanLibraryError as cause:
            raise HTTPException(status_code=400, detail=str(cause)) from cause
        return {"entry": entry}

    @router.post("/projects/{project_id}/plan-library/folders")
    async def create_plan_library_folder(project_id: str, body: dict) -> dict[str, Any]:
        store = require_project_store()
        project = await store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        try:
            # path 是库内相对目录：`归档` 就是一级，`归档/这一期` 再深一层。
            folder = await asyncio.to_thread(create_folder, project.work_root, str(body.get("path") or ""))
        except PlanLibraryConflict as cause:
            raise project_text_error(cause) from None
        except PlanLibraryError as cause:
            raise HTTPException(status_code=400, detail=str(cause)) from cause
        return {"folder": folder}

    @router.delete("/projects/{project_id}/plan-library/folders")
    async def delete_plan_library_folder(project_id: str, path: str) -> dict[str, Any]:
        store = require_project_store()
        project = await store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        try:
            await asyncio.to_thread(delete_folder, project.work_root, path)
        except PlanLibraryConflict as cause:
            raise project_text_error(cause) from None
        except PlanLibraryError as cause:
            raise HTTPException(status_code=400, detail=str(cause)) from cause
        return {"deleted": path}

    @router.post("/projects/{project_id}/plan-library/rename")
    async def rename_plan_library_file(project_id: str, body: dict) -> dict[str, Any]:
        store = require_project_store()
        project = await store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        try:
            entry = await asyncio.to_thread(rename_plan, project.work_root, str(body.get("path") or ""), str(body.get("name") or ""))
        except PlanLibraryConflict as cause:
            raise HTTPException(status_code=409, detail=str(cause)) from cause
        except PlanLibraryError as cause:
            raise HTTPException(status_code=400, detail=str(cause)) from cause
        return {"entry": entry}

    @router.post("/projects/{project_id}/plan-library/move")
    async def move_plan_library_file(project_id: str, body: dict) -> dict[str, Any]:
        store = require_project_store()
        project = await store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        try:
            entry = await asyncio.to_thread(move_plan, project.work_root, str(body.get("path") or ""), folder=str(body.get("folder") or ""))
        except PlanLibraryConflict as cause:
            raise HTTPException(status_code=409, detail=str(cause)) from cause
        except PlanLibraryError as cause:
            raise HTTPException(status_code=400, detail=str(cause)) from cause
        return {"entry": entry}

    @router.post("/projects/{project_id}/plan-library/favorite")
    async def favorite_plan_library_file(project_id: str, body: dict) -> dict[str, Any]:
        store = require_project_store()
        project = await store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        try:
            entry = await asyncio.to_thread(set_plan_favorite, project.work_root, str(body.get("path") or ""), favorite=bool(body.get("favorite")))
        except PlanLibraryConflict as cause:
            raise HTTPException(status_code=409, detail=str(cause)) from cause
        except PlanLibraryError as cause:
            raise HTTPException(status_code=400, detail=str(cause)) from cause
        return {"entry": entry}

    @router.post("/projects/{project_id}/plan-library/meta")
    async def set_plan_library_meta(project_id: str, body: dict) -> dict[str, Any]:
        store = require_project_store()
        project = await store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        related = body.get("related_sessions")
        try:
            entry = await asyncio.to_thread(
                set_plan_meta,
                project.work_root,
                str(body.get("path") or ""),
                plan_type=body.get("type"),
                design_status=body.get("design_status"),
                impl_status=body.get("impl_status"),
                topic=body.get("topic"),
                summary=body.get("summary"),
                related_sessions=[str(item) for item in related] if isinstance(related, list) else None,
            )
        except PlanLibraryConflict as cause:
            raise HTTPException(status_code=409, detail=str(cause)) from cause
        except PlanLibraryError as cause:
            raise HTTPException(status_code=400, detail=str(cause)) from cause
        return {"entry": entry}

    @router.post("/projects/{project_id}/plan-library/import")
    async def import_plan_library_file(project_id: str, body: dict) -> dict[str, Any]:
        store = require_project_store()
        project = await store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        try:
            entry = await asyncio.to_thread(
                import_plan,
                project.work_root,
                str(body.get("path") or ""),
                folder=str(body.get("folder") or ""),
            )
        except PlanLibraryConflict as cause:
            raise project_text_error(cause) from None
        except PlanLibraryError as cause:
            raise HTTPException(status_code=400, detail=str(cause)) from cause
        return {"entry": entry}

    @router.delete("/projects/{project_id}/plan-library")
    async def delete_plan_library_file(project_id: str, path: str) -> dict[str, Any]:
        if not path:
            raise HTTPException(status_code=400, detail="path is required")
        store = require_project_store()
        project = await store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return await asyncio.to_thread(_delete_plan_file, project.work_root, path)

    def _delete_plan_file(work_root: str, path: str) -> dict[str, Any]:
        root = Path(work_root).resolve()
        library_root = (root / PLAN_LIBRARY_DIRNAME).resolve()
        target = (root / path).resolve()
        try:
            target.relative_to(library_root)
        except ValueError:
            raise HTTPException(status_code=403, detail="Path escapes the plan library")
        if target.suffix.lower() != ".md":
            raise HTTPException(status_code=400, detail="Only plan documents (.md) can be deleted here")
        if not target.is_file():
            raise HTTPException(status_code=404, detail="File not found")
        try:
            with plan_mutation_lease(work_root):
                if not target.is_file():
                    raise HTTPException(status_code=404, detail="File not found")
                target.unlink()
        except PlanLibraryConflict as cause:
            raise HTTPException(status_code=409, detail=str(cause)) from cause
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="File not found")
        except PermissionError:
            raise HTTPException(status_code=403, detail="Permission denied")
        return {"deleted": path}

    # ==================================================================
    # Directory browser route (for FolderBrowserDialog, no project required)
    # ==================================================================

    _BROWSER_IGNORED_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", "dist", ".pytest_cache", ".mypy_cache", ".ruff_cache"}

    def _list_dir(target: Path) -> list[dict[str, Any]]:
        """List a directory, skipping PermissionError per-item."""
        entries: list[dict[str, Any]] = []
        try:
            with os.scandir(target) as it:
                for item in sorted(it, key=lambda p: (not p.is_dir(), p.name.lower())):
                    if item.is_dir() and item.name in _BROWSER_IGNORED_DIRS:
                        continue
                    if item.name.startswith(".") and item.name != ".":
                        continue
                    try:
                        st = item.stat()
                    except OSError:
                        st = type("_st", (), {"st_size": 0})()
                    entries.append({
                        "name": item.name,
                        "type": "directory" if item.is_dir() else "file",
                        "size": st.st_size if not item.is_dir() else 0,
                        "ext": item.name.rsplit(".", 1)[-1].lower() if item.is_file() and "." in item.name else "",
                    })
        except PermissionError:
            raise HTTPException(status_code=403, detail="Permission denied")
        return entries

    @router.get("/browse-directory")
    def browse_directory(path: str = "") -> dict[str, Any]:
        # FastAPI runs synchronous endpoints in its worker pool. Keep drive
        # discovery, path checks and directory enumeration off the Core loop.
        if not path:
            return _browse_root()
        from ..library.identity import normalize_path

        # user:“修，如有类似问题都修”+(目录选择器里输入的盘符也应定位实际磁盘根目录)。
        try:
            target = Path(normalize_path(path))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not target.exists():
            raise HTTPException(status_code=404, detail="Path not found")
        if not target.is_dir():
            raise HTTPException(status_code=400, detail="Path is not a directory")
        return {"entries": _list_dir(target), "path": str(target)}

    def _browse_root() -> dict[str, Any]:
        """Filesystem root — drives on Windows, / on Unix."""
        if os.name == "nt":
            import string
            drives = []
            for letter in string.ascii_uppercase:
                root = f"{letter}:\\"
                if Path(root).exists():
                    drives.append({
                        "name": f"{letter}:",
                        "type": "directory",
                        "size": 0,
                        "ext": "",
                        "path": root,
                    })
            return {"entries": drives, "path": ""}
        return {"entries": _list_dir(Path("/")), "path": "/"}

    # ==================================================================
    # Event routes
    # ==================================================================

    @router.get("/sessions/{session_id}/events")
    async def list_events(session_id: str) -> list[dict[str, Any]]:
        return [e.to_dict() for e in _event_store.list(session_id=session_id)]

    @router.post("/sessions/{session_id}/events", status_code=201)
    async def create_event(
        session_id: str,
        body: EventCreateRequest,
    ) -> dict[str, Any]:
        event_id = body.id or uuid.uuid4().hex[:16]
        record = RuntimeEventRecord(
            id=event_id,
            session_id=session_id,
            name=body.name,
            category=body.category,
            payload=body.payload,
            run_id=body.run_id,
            created_at=datetime.now(),
            sequence=0,
        )
        _event_store.append(record)
        return record.to_dict()

    # ==================================================================
    # Provider routes
    # ==================================================================

    @router.get("/providers")
    async def list_providers() -> list[dict[str, Any]]:
        return [p.to_dict() for p in _provider_registry.list()]

    @router.post("/providers", status_code=201)
    async def create_provider(body: ProviderCreateRequest) -> dict[str, Any]:
        config = ProviderConfig(
            id=body.id,
            kind=body.kind,
            name=body.name,
            base_url=body.base_url,
            api_key_ref=body.api_key_ref,
            default_model=body.default_model,
            models=body.models,
            metadata=body.metadata,
            enabled=body.enabled,
        )
        try:
            _provider_registry.register(config)
        except ValueError:
            raise HTTPException(
                status_code=409,
                detail=f"Provider '{body.id}' is already registered",
            )
        return config.to_dict()

    @router.get("/providers/default")
    async def get_default_provider(
        kind: str | None = None,
    ) -> dict[str, Any]:
        try:
            config = _provider_registry.select_default(kind)
        except KeyError:
            detail = "No enabled provider found"
            if kind is not None:
                detail += f" of kind '{kind}'"
            raise HTTPException(status_code=404, detail=detail)
        return config.to_dict()

    # ==================================================================
    # Usage routes
    # ==================================================================

    @router.get("/usage")
    async def list_usage() -> list[dict[str, Any]]:
        return [r.to_dict() for r in _usage_ledger.list()]

    @router.post("/usage", status_code=201)
    async def create_usage(body: UsageCreateRequest) -> dict[str, Any]:
        record = UsageRecord(
            id=body.id,
            member_id=body.member_id,
            session_id=body.session_id,
            provider_id=body.provider_id,
            usage_type=body.usage_type,
            amount=body.amount,
            unit=body.unit,
            cost=body.cost,
            currency=body.currency,
            metadata=body.metadata,
            created_at=datetime.now(),
        )
        _usage_ledger.append(record)
        return record.to_dict()

    @router.get("/usage/total")
    async def get_usage_total(
        member_id: str | None = None,
        currency: str = "USD",
    ) -> dict[str, Any]:
        total = _usage_ledger.total_cost(member_id=member_id, currency=currency)
        return {"total_cost": total, "currency": currency}

    return router


async def _update_session_status(
    session: SessionRecord,
    store: SessionStore,
    status: str,
) -> None:
    session.status = status
    await _store_call(store.update, session)


async def _store_call(method: Any, *args: Any, **kwargs: Any) -> Any:
    result = method(*args, **kwargs)
    return await result if inspect.isawaitable(result) else result


def _run_items_from_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    raw_items = payload.get("run_items")
    if not isinstance(raw_items, list):
        return []
    return [item for item in raw_items if isinstance(item, dict)]


def _message_part_items_from_payload(payload: dict[str, Any], *, fallback: list[dict[str, Any]]) -> list[dict[str, Any]]:
    snapshot_items = _run_items_from_snapshot(payload)
    return snapshot_items or fallback


def _run_items_from_snapshot(payload: dict[str, Any]) -> list[dict[str, Any]]:
    snapshot = payload.get("snapshot")
    if not isinstance(snapshot, dict):
        return []
    core_snapshot = snapshot.get("core") if isinstance(snapshot.get("core"), dict) else snapshot
    items = core_snapshot.get("items") if isinstance(core_snapshot, dict) else None
    if not isinstance(items, dict) or not items:
        return []
    raw_order = core_snapshot.get("item_order")
    ordered_ids = [str(item_id) for item_id in raw_order] if isinstance(raw_order, list) else []
    if not ordered_ids:
        ordered_ids = sorted(
            (str(item_id) for item_id in items),
            key=lambda item_id: int((items.get(item_id) or {}).get("last_seq") or 0),
        )
    thread_id = str(core_snapshot.get("thread_id") or payload.get("thread_id") or "")
    run_id = str(payload.get("run_id") or "")
    result: list[dict[str, Any]] = []
    for item_id in ordered_ids:
        item = items.get(item_id)
        if isinstance(item, dict):
            result.append(_run_item_from_snapshot_item(item, thread_id=thread_id, run_id=run_id))
    return result


def _run_item_from_snapshot_item(item: dict[str, Any], *, thread_id: str, run_id: str) -> dict[str, Any]:
    payload, artifacts = _payload_from_snapshot_item(item)
    converted = {
        "kind": str(item.get("kind") or ""),
        "thread_id": thread_id,
        "event_id": str(item.get("event_id") or item.get("item_id") or uuid.uuid4().hex[:16]),
        "turn_id": str(item.get("turn_id") or ""),
        "item_id": str(item.get("item_id") or item.get("event_id") or ""),
        "seq": int(item.get("last_seq") or item.get("seq") or 0),
        "status": str(item.get("status") or ""),
        "payload": payload,
        "run_id": run_id,
    }
    if artifacts:
        converted["artifacts"] = artifacts
    return converted


def _payload_from_snapshot_item(item: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    payload = dict(item.get("payload") if isinstance(item.get("payload"), dict) else {})
    artifacts = [artifact for artifact in item.get("artifacts", []) if isinstance(artifact, dict)]
    raw_content = item.get("content")
    parsed_content = _json_object(raw_content)
    parsed_payload_content = _json_object(payload.get("content"))
    parsed_payload_delta = _json_object(payload.get("delta"))

    if isinstance(parsed_payload_content, dict) and parsed_payload_content.get("part_type"):
        payload.update(_payload_from_runtime_part(parsed_payload_content, payload_type=str(payload.get("type") or "")))
    elif isinstance(parsed_content, dict) and parsed_content.get("part_type"):
        payload.update(_payload_from_runtime_part(parsed_content, payload_type=str(payload.get("type") or "")))

    if str(item.get("kind") or "") == "tool_result" and isinstance(parsed_content, dict):
        tool_name = parsed_content.get("tool_name")
        if isinstance(tool_name, str) and tool_name:
            payload["tool_name"] = tool_name
        result_content = parsed_content.get("content")
        if isinstance(result_content, str):
            payload["tool_result"] = result_content
        error = parsed_content.get("error")
        if isinstance(error, str):
            payload["error"] = error
        parsed_artifacts = parsed_content.get("artifacts")
        if isinstance(parsed_artifacts, list):
            artifacts = [artifact for artifact in parsed_artifacts if isinstance(artifact, dict)]

    if isinstance(parsed_payload_delta, dict) and parsed_payload_delta.get("finish_reason"):
        payload["finish_reason"] = str(parsed_payload_delta.get("finish_reason") or "")
        payload["content"] = str(parsed_payload_delta.get("content") or "")
        payload.pop("delta", None)
        payload.setdefault("summary", payload["finish_reason"])
    return payload, artifacts


def _payload_from_runtime_part(part: dict[str, Any], *, payload_type: str) -> dict[str, Any]:
    mapped = {
        "type": payload_type or "agentMessage",
        "content": str(part.get("content") or ""),
        "label": str(part.get("label") or ""),
    }
    if "final_response" in part:
        mapped["final_response"] = part.get("final_response")
    if "has_tool_calls" in part:
        mapped["has_tool_calls"] = part.get("has_tool_calls")
    return mapped


def _json_object(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, str) or not value.strip().startswith("{"):
        return None
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _append_run_item_event(
    store: RuntimeEventStore,
    *,
    session_id: str,
    run_id: str,
    item: dict[str, Any],
) -> None:
    event_id = str(item.get("event_id") or uuid.uuid4().hex[:16])
    store.append(
        RuntimeEventRecord(
            id=event_id,
            session_id=session_id,
            name="core.run_item",
            category="runtime",
            payload=item,
            run_id=str(item.get("run_id") or run_id),
            created_at=_datetime_from_ms(item.get("created_at_ms")),
            sequence=int(item.get("seq") or 0),
        )
    )


def _message_parts_from_run_items(run_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    completed_tool_item_ids = {
        str(item.get("item_id") or "")
        for item in run_items
        if item.get("kind") == "tool_result" and _part_status(str(item.get("status") or "")) == "completed"
    }
    parts: list[dict[str, Any]] = []
    for index, item in enumerate(run_items, 1):
        part = _message_part_from_run_item(item, index=index, completed_tool_item_ids=completed_tool_item_ids)
        if part is not None:
            parts.append(part)
    return parts


def _message_part_from_run_item(
    item: dict[str, Any],
    *,
    index: int,
    completed_tool_item_ids: set[str],
) -> dict[str, Any] | None:
    kind = str(item.get("kind") or "")
    payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    part_type = _part_type(kind, payload)
    if part_type is None:
        return None
    item_id = str(item.get("item_id") or item.get("event_id") or f"part-{index}")
    raw_status = str(item.get("status") or "")
    status = _part_status(raw_status)
    if kind == "tool_call" and item_id in completed_tool_item_ids:
        status = "completed"
    if _is_terminal_message_metadata_only(kind, payload):
        return None
    content = _part_content(kind, payload)
    if part_type in {"text", "model_text"} and not content.strip():
        return None
    tool_name = str(payload.get("tool_name") or "")
    part: dict[str, Any] = {
        "id": f"{item_id}:{kind}:{index}",
        "partType": part_type,
        "status": status,
        "content": content,
        "label": _part_label(part_type, payload),
        "detail": str(payload.get("message") or payload.get("summary") or ""),
        "runId": str(item.get("run_id") or ""),
        "metadata": {
            "coreRunItem": item,
            **(payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}),
        },
    }
    if tool_name:
        part["toolName"] = tool_name
    arguments = payload.get("arguments")
    if isinstance(arguments, dict):
        part["toolArgs"] = arguments
    input_preview = payload.get("input_preview") or payload.get("inputPreview")
    if isinstance(input_preview, dict):
        part["inputPreview"] = input_preview
    if kind == "tool_result" or part_type == "tool_result":
        part["toolResult"] = str(payload.get("tool_result") or payload.get("content") or payload.get("delta") or "")
        error = str(payload.get("error") or "")
        if error:
            part["toolError"] = error
    artifacts = item.get("artifacts")
    if isinstance(artifacts, list) and artifacts:
        part["artifacts"] = [artifact for artifact in artifacts if isinstance(artifact, dict)]
    return part


def _is_terminal_message_metadata_only(kind: str, payload: dict[str, Any]) -> bool:
    if kind != "message":
        return False
    if "finish_reason" not in payload and "usage" not in payload:
        return False
    for key in ("content", "delta", "message", "error"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return False
    return True


def _part_type(kind: str, payload: dict[str, Any]) -> str | None:
    payload_type = str(payload.get("type") or "")
    if kind == "thinking" or payload_type in {"reasoning", "thinking"}:
        return "reasoning"
    if kind == "tool_call" or payload_type == "dynamicToolCall":
        return "tool_call"
    if kind == "tool_result":
        return "tool_result"
    if kind == "approval_request" or payload_type == "serverRequest":
        return "decision"
    if kind == "error":
        return "error"
    if kind == "status":
        return "status"
    if kind == "message":
        return "model_text" if payload_type == "agentMessage" else "text"
    return None


def _part_status(status: str) -> str:
    if status in {"completed", "done", "ok", "skipped"}:
        return "completed"
    if status in {"failed", "error", "cancelled"}:
        return "error"
    if status in {"waiting", "queued", "pending"}:
        return "pending"
    return "running"


def _part_content(kind: str, payload: dict[str, Any]) -> str:
    if kind == "tool_result":
        return str(payload.get("tool_result") or payload.get("content") or payload.get("delta") or payload.get("error") or "")
    for key in ("content", "delta", "message", "summary", "error"):
        value = payload.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def _part_label(part_type: str, payload: dict[str, Any]) -> str:
    if part_type == "reasoning":
        return "思考"
    if part_type == "model_text":
        return "正文"
    if part_type in {"tool_call", "tool_result"}:
        return str(payload.get("tool_name") or "tool")
    if part_type == "decision":
        return "确认"
    if part_type == "error":
        return "错误"
    return str(payload.get("label") or part_type)


def _assistant_content(payload: dict[str, Any], parts: list[dict[str, Any]]) -> str:
    message = str(payload.get("message") or "").strip()
    if message:
        return message
    texts = [
        str(part.get("content") or "")
        for part in parts
        if part.get("partType") in {"text", "model_text"} and str(part.get("content") or "").strip()
    ]
    return "\n".join(texts).strip()


def _system_part(label: str, content: str, *, status: str) -> dict[str, Any]:
    return {
        "id": f"system-{uuid.uuid4().hex[:12]}",
        "partType": "error" if status == "error" else "status",
        "status": status,
        "label": label,
        "content": content,
    }


def _datetime_from_ms(value: Any) -> datetime:
    try:
        return datetime.fromtimestamp(int(value) / 1000)
    except (TypeError, ValueError, OSError, OverflowError):
        return datetime.now()


def _has_project_metadata(metadata: dict[str, Any]) -> bool:
    return "work_root" in metadata


def _validated_session_metadata(
    existing: dict[str, Any], requested: dict[str, Any] | None, *, merge: bool = True,
) -> dict[str, Any] | None:
    if requested is None:
        return None
    metadata = dict(requested)
    work_root = existing.get("work_root")
    if not isinstance(work_root, str) or not work_root:
        if _has_project_metadata(metadata):
            raise HTTPException(status_code=422, detail="Use the project session endpoint for project-owned sessions")
    elif "work_root" in metadata:
        metadata["work_root"] = str(work_root)
    try:
        validated = merge_session_runtime_preferences(existing, metadata)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return validated if merge else metadata
