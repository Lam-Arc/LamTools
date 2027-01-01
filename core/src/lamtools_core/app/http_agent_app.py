"""FastAPI assembly for the standalone Core Agent HTTP app."""

from __future__ import annotations

import base64
import hashlib

import asyncio
import os
import uuid
from contextlib import aclosing, asynccontextmanager
from dataclasses import replace
from pathlib import Path
from time import perf_counter
from typing import Any
import logging

from fastapi import FastAPI, File, HTTPException, Query, UploadFile, Request
from fastapi.responses import FileResponse, Response

from lamtools_core.cli import (
    CoreHttpLLMClient,
    LLMConfig,
    _resolve_adapter_profile,
    _resolve_core_db,
    configure_model_store_context,
    configured_model_ref,
    list_llm_model_configs,
    load_llm_config,
)
from lamtools_core.http import create_core_router
from .crossdesk_pairing import CrossDeskPairingAuthority
from lamtools_core.llm import LLMRequest
from lamtools_core.llm.http_client import CoreHttpConnectionPool
from lamtools_core.llm.helpers import folded_tool_call_repair_enabled
from lamtools_core.llm.profiles import declared_reasoning_levels, reasoning_off_supported
from lamtools_core.config import build_config_operation_catalog
from lamtools_core.config.provider_store import ProviderConfig, ProviderStore, mask_api_key
from lamtools_core.local_models.binding import MANAGED_PROVIDER_ID, is_local, managed_identity, managed_endpoint, LocalModelUnavailableError
from lamtools_core.config.root import fallback_project_root
from lamtools_core.update.operations import build_update_operation_catalog
from lamtools_core.attachment import CoreAttachmentStore
from lamtools_core.attachment.http import attachment_download_response
from lamtools_core.export import ConversationExportService, build_handoff_context
from lamtools_core.attachment.service import MAX_ATTACHMENT_BYTES
from lamtools_core.runtime import RuntimeTaskRegistry
from lamtools_core.runtime.arrange import ArrangeManager, ArrangeRunner, arranged_operation_payload
from lamtools_core.runtime.background_processes import default_background_process_registry
from lamtools_core.runtime.goal import GoalManager
from lamtools_core.runtime.observer import ObserverSupervisor
from lamtools_core.runtime.single_instance import SchedulerLease
from lamtools_core.runtime.persistent_process_store import PersistentProcessStore
from lamtools_core.member import MemberKit, MemberManifest
from lamtools_core.session import build_session_record
from lamtools_core.plugin_system import (
    PluginSessionVisibility,
    bundled_plugins_dir,
    shutdown_plugin_backends,
)
from lamtools_core.config.root import core_plugins_root

from .base_agent import DEFAULT_CORE_INSTRUCTIONS, default_core_agent_plugin_roots
from .core_db import CoreProject, open_core_app_db
from .core_session_store import CoreDbSessionStore
from .default_agent import CoreAgentPaths, CoreAgentSpec, create_core_agent_operations
from .durable_operations import register_durable_operations
from .event_store import AppEventInput
from .factory import add_spa_fallback, create_app
from .api_access import CoreApiAccessPolicy
from .live_hub import CoreAppEventHub
from .live_member import DefaultCoreLiveMemberHooks
from .live_operations import CoreLiveContext, CoreLiveOperationHost, recover_stale_active_turns
from .memory_resume_supervisor import MemoryResumeSupervisor
from .project_store import ActiveProjectSessionsError, CoreProjectStore, ProjectRevisionConflictError
from .session_items import write_session_items
from lamtools_core.artifact import ArtifactRegistry, ArtifactStore, kind_from_mime
from lamtools_core.artifact.thumbnails import build_thumbnail
from lamtools_core.tool.command_runner import warm_command_shell
from .live_router import create_core_live_router
from .superagent_operations import register_superagent_operations
from .operation_catalog import OperationCatalog, OperationRequest, OperationResult


_logger = logging.getLogger(__name__)


class CoreConfigRoutingLLMClient:
    """LLM client that resolves provider/model from jsonc config files per request."""

    #: Marks the config-file-driven path: the turn host enforces the
    #: "no global default model" contract only for this client.
    uses_config_routing = True
    # user:“如果不需要，就自己继续”+(本包装器实际委托原HTTP客户端，必须向SDK声明其扩展能力，不能误当未知客户端拒绝)。
    supports_request_extensions = True

    def __init__(
        self,
        *,
        default_model_ref: str,
        adapter_dirs: tuple[Path | str, ...] = (),
        thinking_enabled: bool = True,
        thinking_budget: int = 10000,
        reasoning_level: str = "",
        max_tokens: int | None = None,
        temperature: float = 0.2,
        work_root: str | None = None,
        http_pool: CoreHttpConnectionPool | None = None,
    ) -> None:
        self._http_pool = http_pool
        self.default_model_ref = default_model_ref
        self.adapter_dirs = tuple(Path(item) for item in adapter_dirs)
        self.thinking_enabled = thinking_enabled
        self.thinking_budget = thinking_budget
        self.reasoning_level = reasoning_level
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.work_root = work_root
        self._route_guard = None

    def with_runtime_options(
        self,
        *,
        model_id: str = "",
        thinking_enabled: bool | None = None,
        thinking_budget: int | None = None,
        reasoning_level: str | None = None,
        work_root: str | None = None,
    ) -> "CoreConfigRoutingLLMClient":
        selected = CoreConfigRoutingLLMClient(
            default_model_ref=model_id or self.default_model_ref,
            adapter_dirs=self.adapter_dirs,
            thinking_enabled=self.thinking_enabled if thinking_enabled is None else thinking_enabled,
            thinking_budget=self.thinking_budget if thinking_budget is None else thinking_budget,
            reasoning_level=self.reasoning_level if reasoning_level is None else reasoning_level,
            max_tokens=self.max_tokens,
            temperature=self.temperature,
            work_root=self.work_root if work_root is None else work_root,
            http_pool=self._http_pool,
        )
        selected._route_guard = self._route_guard
        return selected

    def with_pinned_model(self, model_ref: str, guard) -> "CoreConfigRoutingLLMClient":
        """Reuse normal model routing with a realtime session's destination/ownership guard."""
        selected = self.with_runtime_options(model_id=model_ref)
        selected._route_guard = guard
        return selected

    async def complete(self, request: LLMRequest):
        config, client = self._client_for_request(request)
        return await client.complete(replace(request, model=config.model_id))

    async def stream(self, request: LLMRequest):
        config, client = self._client_for_request(request)
        repair = folded_tool_call_repair_enabled(config)
        async with aclosing(client.stream(replace(request, model=config.model_id))) as stream:
            async for event in stream:
                if event.kind == "tool_call_delta":
                    # user:“全修，但是不要过度工程化”+(随工具调用传递本次路由解析出的开关)。
                    event = replace(event, metadata={**(event.metadata or {}), "folded_tool_call_repair": repair})
                yield event

    def _client_for_request(self, request: LLMRequest) -> tuple[Any, CoreHttpLLMClient]:
        model_ref = str(request.model or self.default_model_ref or "").strip()
        # An explicit model is part of the caller's routing contract.  Never
        # hide an invalid/misconfigured selection by silently switching to a
        # different default model; fatal config errors are already excluded
        # from the shared retry loop.
        # user:“继续，把 2 阶段都做完”+(项目固定的插件调用沿用同一配置解析器，不能回到全局项目路由)。
        config, profile = self.resolve_route(model_ref)
        if self._route_guard is not None:
            config = self._route_guard(config)
        metadata = request.metadata if isinstance(request.metadata, dict) else {}
        thinking_enabled = (
            metadata.get("thinking_enabled")
            if isinstance(metadata.get("thinking_enabled"), bool)
            else self.thinking_enabled
        )
        thinking_enabled = bool(thinking_enabled) and bool(config.thinking_supported)
        thinking_budget = (
            metadata.get("thinking_budget")
            if isinstance(metadata.get("thinking_budget"), int) and not isinstance(metadata.get("thinking_budget"), bool)
            else self.thinking_budget or config.thinking_budget
        )
        reasoning_level = str(metadata.get("reasoning_level") or self.reasoning_level or "")
        reasoning_effort = str(metadata.get("reasoning_effort") or config.reasoning_effort or "")
        return config, CoreHttpLLMClient(
            config=config,
            adapter_profile=profile,
            thinking_enabled=thinking_enabled,
            thinking_budget=thinking_budget,
            reasoning_effort=reasoning_effort,
            reasoning_level=reasoning_level,
            max_tokens=self.max_tokens or config.max_output_tokens,
            temperature=self.temperature if self.temperature is not None else config.temperature,
            http_pool=self._http_pool,
        )

    def resolve_route(
        self, model_ref: str, *, work_root: str | Path | None = None,
    ) -> tuple[LLMConfig, dict[str, Any]]:
        effective_root = self.work_root if work_root is None else str(work_root)
        config = (
            load_llm_config(model_ref=model_ref, work_root=effective_root)
            if effective_root is not None else load_llm_config(model_ref=model_ref)
        )
        return config, _resolve_adapter_profile(config, self.adapter_dirs)


class _MemberDefaultsHooks(DefaultCoreLiveMemberHooks):
    """Member hooks that inject member_defaults into thread materialization."""

    def __init__(
        self,
        member_defaults: dict[str, Any],
        *,
        skill_registry_factory: Any = None,
        skill_state_store_factory: Any = None,
    ) -> None:
        super().__init__(
            skill_registry_factory=skill_registry_factory,
            skill_state_store_factory=skill_state_store_factory,
        )
        self._member_defaults = member_defaults

    async def materialize_thread(self, *, db, thread_id, params):
        session_defaults = self._member_defaults.get("session") if isinstance(self._member_defaults.get("session"), dict) else {}
        return dict(session_defaults) if session_defaults else {}

    async def materialize_turn(
        self, *, db, thread_id, turn_id, user_item_id, client_message_id, prepared, params
    ):
        materialized = await super().materialize_turn(
            db=db,
            thread_id=thread_id,
            turn_id=turn_id,
            user_item_id=user_item_id,
            client_message_id=client_message_id,
            prepared=prepared,
            params=params,
        )
        session_defaults = self._member_defaults.get("session") if isinstance(self._member_defaults.get("session"), dict) else {}
        if session_defaults:
            materialized = replace(
                materialized,
                turn_payload_extra={**materialized.turn_payload_extra, **session_defaults},
            )
        return materialized



def _arrange_max_active_jobs() -> int:
    """同时执行的任务上限。

    user:“全局并发限制（单实例运行）”+(上限必须可配、有安全默认值，
    改配置不能要求改代码)。
    """
    raw = str(os.environ.get("LAMTOOLS_ARRANGE_MAX_ACTIVE_JOBS") or "").strip()
    if not raw:
        return 3
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 3
    return max(1, value)


def _arrange_job_timeout_seconds() -> float | None:
    """单次执行的最长时长，超时吊销执行并杀进程树。

    user:“确保取消、超时、租约失效后，旧执行不能继续修改工作区”
    +(默认 3600 秒；设成 0 表示关闭超时)。
    """
    raw = str(os.environ.get("LAMTOOLS_ARRANGE_JOB_TIMEOUT_SECONDS") or "").strip()
    if not raw:
        return 3600.0
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return 3600.0
    return value if value > 0 else None


def _runtime_health(app_state: dict[str, Any]) -> dict[str, Any]:
    """把后台循环的真实存活状态暴露到 /api/health。

    user:“后台调度器异常自愈及健康检查”+(ready / degraded / failed 必须能区分，
    并且能读到在跑数、容量、队列深度与最近错误)。
    """
    runner = app_state.get("arrange_runner")
    observer = app_state.get("observer_supervisor")
    arrange = runner.health() if runner is not None and hasattr(runner, "health") else {}
    watch = observer.health() if observer is not None and hasattr(observer, "health") else {}
    alive = True
    if arrange:
        alive = alive and bool(arrange.get("alive"))
    if watch:
        alive = alive and bool(watch.get("alive"))
    failing = bool(arrange.get("consecutive_failures")) or bool(watch.get("consecutive_failures"))
    lease = app_state.get("scheduler_lease")
    startup = app_state.get("startup_recovery") or {}
    startup_state = str(startup.get("state") or "")
    lease_state = (
        "acquired"
        if lease is not None and getattr(lease, "acquired", False)
        else "held-by-another-process"
        if lease is not None
        else "unknown"
    )
    if startup_state == "running":
        # user:“setup/constant 打不开了”+(端口已经能服务，但上次中断的修复还在后台跑：
        # 如实说“启动中”，既不谎报 ok，也不让调用方误以为调度循环死了)。
        status = "starting"
    elif lease_state == "held-by-another-process":
        status = "failed" if not alive else "degraded"
    else:
        status = "failed" if not alive else "degraded" if failing else "ok"
    if startup_state == "failed" and status == "ok":
        # 修复失败只降级：接口仍可用，但残留可能还没修完，重试前要知道。
        status = "degraded"
    return {
        "status": status,
        "startup": startup,
        "arrange": arrange,
        "observer": watch,
        "scheduler_lease": lease_state,
    }


def create_core_agent_http_app(
    *,
    agent_spec: CoreAgentSpec | None = None,
    member_kit: MemberKit | None = None,
    members: list[MemberManifest] | None = None,
    model_id: str = "",
    core_db: Path | str | None = None,
    data_dir: Path | str | None = None,
    work_root: Path | str | None = None,
    plugin_roots: tuple[Path | str, ...] = (),
    thinking_enabled: bool = True,
    thinking_budget: int = 10000,
    reasoning_level: str = "",
    max_tokens: int | None = None,
    temperature: float = 0.2,
    frontend_dir: Path | str | None = None,
    access_policy: CoreApiAccessPolicy | None = None,
    advertised_url: str | None = None,
    crossdesk_pairing: CrossDeskPairingAuthority | None = None,
    library_catalog_roots: tuple[str, ...] | None = None,
) -> FastAPI:
    # (桌面启动时一次性接收独立令牌，避免命令工具或其他子进程继承控制权限。)
    local_models_token = os.environ.pop("SUNDAY_LOCAL_MODELS_TOKEN", "")
    local_models = None
    realtime = None
    if local_models_token:
        from lamtools_core.local_models.router import DesktopModels, create_router as local_models_router
        from lamtools_core.config.root import core_config_root
        local_models = DesktopModels.for_desktop(core_config_root() / "local-models")
        from lamtools_core.local_models.realtime import Realtime, create_realtime_router
        realtime = Realtime(local_models)
    # user:“给我把 2 阶段做完，前端除外”+(原HTTP静态宿主的公开地址由启动者明确提供，不相信请求Host或推测Tauri端口)。
    from lamtools_core.plugin_system.web_app import WebAppValues
    web_app_value = WebAppValues.from_url(advertised_url) if advertised_url is not None else None
    if web_app_value is not None and frontend_dir is None:
        raise ValueError("An advertised Web app requires the existing HTTP frontend mount")
    access_policy = access_policy if access_policy is not None else CoreApiAccessPolicy.from_env()
    # The launcher must explicitly select and pin the original owner. It never
    # shares registration state with an injected authority or a legacy producer.
    from .crossdesk_product_owner import configured_owner
    if crossdesk_pairing is not None and os.environ.get("SUNDAY_REMOTE_BACKEND") == "crossdesk-original":
        raise ValueError("Explicit product owner and injected authority cannot be combined")
    crossdesk_owner = configured_owner()
    if crossdesk_owner is not None:
        if not os.environ.get("SUNDAY_REMOTE_DESKTOP_LOCAL_TOKEN"):
            raise ValueError("Original remote backend needs the existing private desktop bridge")
        crossdesk_pairing = crossdesk_owner.authority
    # Resolve the command shell while the server starts. Windows automatic
    # selection runs a bounded WSL probe whose cost must not land on the first
    # model request; the cached decision is what the prompt and run_command use.
    warm_command_shell()
    # Apply the stored power preference here, on the event-loop thread: the
    # ES_CONTINUOUS request is tied to the calling thread, and this is the one
    # that lives as long as the backend does.
    from lamtools_core.runtime.power import WorkDisplay, apply_keep_awake

    apply_keep_awake()
    work_display = WorkDisplay()
    resolved_boot_model = ""
    try:
        configured_ref = configured_model_ref()
    except Exception:  # noqa: BLE001 - settings are best-effort at boot
        configured_ref = ""
    try:
        config = load_llm_config(model_ref=model_id)
        resolved_boot_model = config.model_record_id
    except ValueError as exc:
        requested = str(model_id or "").strip() or configured_ref
        if requested:
            # A default WAS configured (or passed) and is unusable: a real
            # misconfiguration, worth a warning with the reason.
            _logger.warning(
                "Configured default model %r is not usable (%s); booting with an "
                "unconfigured placeholder until it is fixed",
                requested,
                exc,
            )
        else:
            # There is deliberately no global default model: the model is chosen
            # per turn from the session/composer. This is the normal boot state,
            # not a failure, so say so plainly at INFO.
            _logger.info(
                "No global default model is configured; booting without one. "
                "Each turn resolves its model from the session/composer "
                "(设置 → 模型与供应商, or --model-id / lamtools.modelRouting)."
            )
        config = LLMConfig(
            provider_name="",
            # user:“如果不需要，就自己继续”+(统一补齐新版模型配置的必填身份；未配模型仍是合法启动状态，不伪造提供方)。
            provider_id="",
            provider_api_type="openai",
            base_url="",
            api_key="",
            model_record_id=str(model_id or ""),
            model_id=str(model_id or ""),
            display_name=str(model_id or ""),
        )
    http_pool = CoreHttpConnectionPool()
    llm_client = CoreConfigRoutingLLMClient(
        http_pool=http_pool,
        default_model_ref=model_id or config.model_record_id or config.model_id,
        thinking_enabled=thinking_enabled,
        thinking_budget=thinking_budget or config.thinking_budget,
        reasoning_level=reasoning_level,
        max_tokens=max_tokens,
        temperature=temperature if temperature is not None else config.temperature,
    )
    runtime_spec = agent_spec or CoreAgentSpec(
        default_model=config.model_id,
        instructions=DEFAULT_CORE_INSTRUCTIONS,
    )
    runtime_spec = replace(
        runtime_spec,
        default_model=runtime_spec.default_model or config.model_id,
        metadata={
            **runtime_spec.metadata,
            "provider": config.provider_name,
            "model_record_id": config.model_record_id,
            "thinking_enabled": thinking_enabled,
            "thinking_budget": thinking_budget or config.thinking_budget,
            "reasoning_level": reasoning_level,
            "context_window": config.context_window,
            "capability": config.capability,
        },
    )
    # First-run seed: when an explicit model was configured for this start
    # (CLI ``--model-id`` / ``LAMTOOLS_LLM_MODEL_ID`` / the launch argument) and a
    # scene has nothing to inherit yet, that model is where the scene starts.
    # Scenes that already remember a model are left alone, so the main
    # conversation and the desktop pet never share a model by accident.
    if resolved_boot_model:
        from lamtools_core.config.model_selection import seed_scenes_with_model

        seed_scenes_with_model(resolved_boot_model)

    core_db_path = _resolve_core_db(core_db)
    # Single work-root contract: unless explicitly overridden, the agent work
    # root is the app-side MyProject fallback. LAMTOOLS_PROJECTS_ROOT still
    # identifies the managed-project container; its parent identifies the app
    # directory consistently in packaged and development environments.
    resolved_work_root = Path(
        work_root
        or os.environ.get("LAMTOOLS_CORE_WORK_ROOT")
        or fallback_project_root()
    ).resolve()
    resolved_data_dir = Path(data_dir or os.environ.get("LAMTOOLS_CORE_DATA_DIR") or core_db_path.parent / "core-agent").resolve()
    resolved_work_root.mkdir(parents=True, exist_ok=True)
    resolved_data_dir.mkdir(parents=True, exist_ok=True)
    # The Tauri shell discards this process's stdout/stderr, so an unattached
    # file handler means a dev run leaves no trace at all.  Idempotent: the
    # packaged entry point already attached the same path.
    from lamtools_core.logging_setup import attach_backend_file_logger, enable_fault_logging

    _backend_log_path = attach_backend_file_logger(resolved_data_dir)
    # Native faults (SIGSEGV/SIGABRT) never reach the logging module; without a
    # faulthandler target the 2026-11-27 backend crash left no stack anywhere.
    _fault_log_path = enable_fault_logging(resolved_data_dir)
    _logger.info("[startup] backend log file: %s", _backend_log_path)
    if _fault_log_path is None:
        _logger.warning(
            "[startup] backend fault logging unavailable: "
            "faulthandler could not open its log file"
        )
    else:
        _logger.info("[startup] backend fault log file: %s", _fault_log_path)
    # Long-lived background processes archive here so a restart can still
    # account for the processes a session had registered.
    default_background_process_registry().attach_store(
        PersistentProcessStore(resolved_data_dir / "background-processes.json")
    )
    # Register the project work_root so load_llm_config resolves project-scoped
    # model jsonc files (models/providers are jsonc-only).
    configure_model_store_context(work_root=str(resolved_work_root))

    # A session may belong to an optional plugin resource rather than Core
    # chat. Keep such sessions out of every normal session read path unless
    # their owning plugin is currently enabled. The gate is generic; Core
    # never names a concrete plugin type here.
    session_plugin_roots = (
        [Path(item) for item in plugin_roots]
        if plugin_roots
        else default_core_agent_plugin_roots(resolved_work_root)
    )
    if core_plugins_root() not in session_plugin_roots:
        session_plugin_roots.insert(0, core_plugins_root())
    if bundled_plugins_dir() not in session_plugin_roots:
        session_plugin_roots.append(bundled_plugins_dir())
    # user:“会话可见性读唯一账本”+一个宿主一个账本，且与装配共享同一实例。
    from lamtools_core.plugin_system import shared_host

    plugin_session_visibility = PluginSessionVisibility(
        host=shared_host(
            roots=session_plugin_roots,
            state_path=resolved_data_dir / "plugin-system.jsonc",
        )
    )

    if frontend_dir is not None:
        from lamtools_core.plugin_system.import_map import set_frontend_dir

        set_frontend_dir(frontend_dir)

    operations = OperationCatalog()
    app_state: dict[str, Any] = {}
    live_hub = CoreAppEventHub()
    runtime_task_registry = RuntimeTaskRegistry(track_work=work_display.track_task)
    if realtime is not None:
        realtime.hold_display = work_display.hold
        from lamtools_core.local_models.realtime_agent import RealtimeMainAgent
        from lamtools_core.config.realtime_preferences import realtime_constraints

        realtime.main_agent_factory = (
            lambda service, session: RealtimeMainAgent(service, session, runtime_task_registry,
                                                       constraints=realtime_constraints)
        )
        from lamtools_core.local_models import realtime_model
        from lamtools_core.local_models.realtime_model import OPENCODE_GO_URL, OPENCODE_REALTIME_OUTPUT_TOKENS
        from lamtools_core.config.provider_store import (
            ApiKeyValidationError, MASKED_API_KEY, validate_api_key_text,
        )

        def selected_realtime_model(model_record_id: str):
            # The composer hands over a stored model-record ID, not a model alias,
            # URL, key, hidden runtime preference, or another chat's history.
            try:
                config, _ = llm_client.resolve_route(model_record_id)
            except ValueError:
                raise HTTPException(409, "所选模型已不可用，请从模型选择器重新选择。") from None
            from lamtools_core.config.model_store import ModelStore
            model = ModelStore().get_by_id(model_record_id, work_root=resolved_work_root)
            if model is None or not model.enabled or config.model_record_id != model_record_id:
                raise HTTPException(409, "请选择普通模型列表中已启用、支持图像的模型。")
            local = is_local(config.base_url, config.provider_extra)
            external = not local
            endpoint = None
            if external:
                if config.capability != "multimodal":
                    raise HTTPException(409, "所选模型不支持图像。")
                if (config.provider_id != "opencode-go" or config.provider_api_type != "openai"
                        or config.base_url.rstrip("/") != OPENCODE_GO_URL):
                    raise HTTPException(409, "当前实时屏幕支持已配置的 OpenCode Go 或支持图像的本地模型。")
                try:
                    key = validate_api_key_text(config.api_key)
                except ApiKeyValidationError:
                    raise HTTPException(409, "请在普通模型设置中检查 OpenCode Go 连接。") from None
                if not key or key == MASKED_API_KEY:
                    raise HTTPException(409, "请在普通模型设置中配置 OpenCode Go。")
            elif config.provider_extra.get("local_runtime") == "external":
                # Explicitly connected loopback services use their normal model
                # declaration; unlike managed engines there is no owned Job.
                if config.capability != "multimodal":
                    raise HTTPException(409, "所选本地服务模型不支持图像。")
            else:
                endpoint = realtime.endpoint()
                try:
                    selected = managed_endpoint(config.base_url, config.provider_extra, config.model_id)
                except LocalModelUnavailableError:
                    selected = None
                if selected is not endpoint:
                    raise HTTPException(409, "请选择当前已启动、支持图像的本地模型记录。")

            def check_route(next_config):
                if next_config != config:
                    raise ValueError("The selected realtime model configuration changed; reopen realtime")
                if endpoint is not None and (
                    realtime.models.endpoint is not endpoint
                    or next_config.provider_extra.get("local_ref") != endpoint.ref
                    or not endpoint.owned()
                ):
                    raise ValueError("The selected local model instance changed; reopen realtime")
                # The exact owned instance, not a saved alias or old port,
                # reports live visual capability.
                return replace(next_config, capability="multimodal") if endpoint else next_config

            return realtime_model.RealtimeSelectedModel(
                model_record_id, config.model_id, config.display_name, external,
                llm_client.with_pinned_model(model_record_id, check_route),
                max_output_tokens=OPENCODE_REALTIME_OUTPUT_TOKENS if external else 1024,
            )

        realtime.selected_model_factory = selected_realtime_model
    session_store = CoreDbSessionStore(
        lambda: app_state["core_db"],
        session_visible=plugin_session_visibility,
        fallback_work_root=resolved_work_root,
    )

    async def execute_core_operation(request: OperationRequest) -> OperationResult:
        actual = app_state.get("operations")
        if not isinstance(actual, OperationCatalog):
            return OperationResult(name=request.name, status="error", payload={"error": "Core Agent is not ready"})
        return await actual.execute(request.name, request.payload, metadata=request.metadata)

    operations.register("turn.start", execute_core_operation)
    operations.register("approval.respond", execute_core_operation)

    # Expose config/project RPC operations directly so UI can query models/projects/sessions.

    async def _config_models_list(request: OperationRequest) -> OperationResult:
        del request
        return OperationResult(name="config.models.list", payload={
            "models": list_llm_model_configs(),
            "default_model_id": config.model_record_id,
        })

    async def _config_providers_list(request: OperationRequest) -> OperationResult:
        del request
        return OperationResult(name="config.providers.list", payload={
            "providers": _list_llm_provider_configs(),
        })

    async def _project_list(request: OperationRequest) -> OperationResult:
        del request
        return await execute_core_operation(OperationRequest(name="project.list", payload={}, metadata={}))

    async def _project_sessions_list(request: OperationRequest) -> OperationResult:
        return await execute_core_operation(OperationRequest(name="project.sessions.list", payload=request.payload, metadata={}))

    operations.register("config.models.list", _config_models_list)
    operations.register("config.providers.list", _config_providers_list)
    operations.register("project.list", _project_list)
    operations.register("project.sessions.list", _project_sessions_list)

    async def startup_core_agent() -> None:
        startup_started = perf_counter()
        phase_started = startup_started
        core_db_handle = await open_core_app_db(
            core_db_path,
            member_defaults={"session": {"member_id": runtime_spec.member_id}},
            project_roots=[resolved_work_root],
            project_roots_file=resolved_data_dir / "project-roots.json",
        )
        _logger.info("[startup] database ready in %.3fs", perf_counter() - phase_started)
        phase_started = perf_counter()
        existing_project_roots = core_db_handle.project_store.project_roots()
        if str(resolved_work_root) not in existing_project_roots:
            core_db_handle.project_store.set_project_roots([
                resolved_work_root,
                *existing_project_roots,
            ])
        app_state["core_db"] = core_db_handle
        session_store.set_sync_journal(core_db_handle.sync_journal)
        session_store.set_sync_publisher(lambda change: live_hub.broadcast(change))
        try:
            await session_store.migrate_legacy_metadata()
        except Exception:
            _logger.exception("[startup] legacy session metadata repair failed; reads remain available")
        await core_db_handle.project_store.ensure_fallback_project(
            resolved_work_root,
            name="MyProject",
            reconcile_once=True,
        )
        await core_db_handle.project_store.ensure_protagonist(resolved_data_dir / "sunday-home")
        _logger.info("[startup] project reconciliation ready in %.3fs", perf_counter() - phase_started)
        phase_started = perf_counter()
        # Sub-agent lifecycle mirrors its durable sqlite record into the
        # turn-control read model so recovery and snapshots can query one
        # cross-thread table. The factory is process-wide because supervisors
        # are created lazily from the kernel.
        from lamtools_core.sub_agent_supervisor import set_agent_run_store_factory
        from lamtools_core.turn.store import TurnStore

        agent_run_store = TurnStore(
            core_db_handle.session_factory,
            core_db_handle.persistence.write_coordinator,
        )
        set_agent_run_store_factory(lambda: agent_run_store)
        core_db_handle.project_store.set_session_visibility(plugin_session_visibility)
        core_db_handle.project_store.set_sync_publisher(
            lambda change: live_hub.broadcast(change)
        )
        core_db_handle.runtime_state_store.set_sync_publisher(
            lambda change: live_hub.broadcast(change)
        )
        app_state["attachment_store"] = CoreAttachmentStore(core_db_handle.session_factory, resolved_data_dir)
        goal_manager = GoalManager(core_db_handle.goal_store)
        arrange_manager = ArrangeManager(core_db_handle.arrange_store)

        async def capture_model_context(state: Any, request: Any) -> None:
            """Persist the exact semantic request context before model I/O."""
            payload = build_handoff_context(getattr(request, "messages", []))
            await core_db_handle.handoff_context_store.save(state.session_id, payload)

        def _resolve_model_display(model_id: str) -> str:
            # jsonc-only: resolve "<provider>/<model>" from the model store.
            try:
                from lamtools_core.config.model_store import ModelStore

                model = ModelStore().get_sync(model_id)
                if model is None:
                    return ""
                if model.provider and model.display_name:
                    return f"{model.provider}/{model.display_name}"
                return model.display_name or model.model_id
            except Exception:
                return ""

        agent_operations = create_core_agent_operations(
            spec=runtime_spec,
            member_kit=member_kit,
            paths=CoreAgentPaths(data_dir=resolved_data_dir, work_root=resolved_work_root),
            session_store=session_store,
            model_provider=llm_client,
            plugin_roots=[Path(item) for item in plugin_roots],
            db_session_factory=core_db_handle.session_factory,
            app_event_store=core_db_handle.event_store,
            thread_snapshot_store=core_db_handle.snapshot_store,
            app_event_hub=live_hub,
            write_coordinator=core_db_handle.persistence.write_coordinator,
            runtime_state_store=core_db_handle.runtime_state_store,
            runtime_task_registry=runtime_task_registry,
            goal_manager=goal_manager,
            arrange_manager=arrange_manager,
            start_plugin_lifecycle=True,
            enable_turn_checkpoints=True,
            model_display_resolver=_resolve_model_display,
            attachment_service=app_state.get("attachment_store"),
            model_context_sink=capture_model_context,
            restore_fallback_workspace=core_db_handle.project_store.restore_fallback_workspace,
        )
        from lamtools_core.plugin_system import await_plugin_backends

        app_state["plugin_runtimes"] = getattr(agent_operations, "plugin_runtimes", [])
        def owned_download_runtime():
            from lamtools_core.plugin_system.paths import bundled_plugins_dir

            owned = (bundled_plugins_dir() / "network-exploration").resolve()
            return next((handle for handle in app_state.get("plugin_runtimes", ())
                         if handle.plugin.name == "easynet" and handle.started
                         and handle.plugin.root.resolve() == owned), None)

        if local_models is not None:
            async def model_download(method: str, payload: dict):
                handle = owned_download_runtime()
                if handle is not None:
                    return await handle.call(method, payload)
                raise ValueError("统一下载服务未就绪。请确认 Easy Net 已启用后重试；不需要开启代理。")

            from lamtools_core.local_models.pinned_transfers import PinnedTransfers

            local_models.download_call = model_download
            from lamtools_core.update.managed_download import resolve_persisted_update

            def resolve_pinned_task(row):
                return resolve_persisted_update(row) or local_models.resolve_pinned_task(row)

            local_models.pinned_transfer_manager = PinnedTransfers(model_download, resolve=resolve_pinned_task)
            app_state["pinned_transfer_manager"] = local_models.pinned_transfer_manager
            market_host = getattr(agent_operations, "plugin_system_host", None)
            if market_host is not None:
                market_host._pinned_transfer_manager = local_models.pinned_transfer_manager
            local_models.pinned_transfer_manager.start()
        _register_core_project_operations(agent_operations, project_store=core_db_handle.project_store)
        _register_core_artifact_operations(
            agent_operations,
            project_store=core_db_handle.project_store,
            artifact_store=core_db_handle.artifact_store,
        )
        # user:“先记到方案，再完成这个PRD”+(Library 本机文件与资产层挂在同一份
        # Core 库里，走共享 live RPC；搜索复用本机 Everything，不建第二套索引)。
        from lamtools_core.library.operations import build_library_service, register_library_operations

        library_service = build_library_service(
            session_factory=core_db_handle.session_factory,
            write_coordinator=core_db_handle.persistence.write_coordinator,
            data_dir=str(resolved_data_dir),
            catalog_roots=library_catalog_roots,
        )
        register_library_operations(agent_operations, service=library_service)
        app_state["library_file_service"] = library_service
        _register_core_session_operations(
            agent_operations,
            session_store=session_store,
            background_process_registry=default_background_process_registry(),
        )
        _register_core_config_operations(
            agent_operations,
            default_model_id=config.model_record_id,
            work_root=resolved_work_root,
            routing_client=llm_client,
        )
        _register_missing_operations(agent_operations, build_config_operation_catalog(
            work_root=resolved_work_root, data_dir=resolved_data_dir,
            set_work_display=work_display.set_enabled,
            publish_preference_change=lambda namespace: live_hub.broadcast({
                "method": "settings/changed", "params": {"namespace": namespace},
            }),
        ))
        _register_missing_operations(agent_operations, build_update_operation_catalog(
            transfers=lambda: app_state.get("pinned_transfer_manager") if owned_download_runtime() else None,
        ))

        # user:“实现，先读现在的模型配置与管理的代码，尽可能复用，如果代码与需求不匹配，咋考虑新增功能”
        # +(直调台复用模型/供应商配置与资料库，只新增 direct.* 这组 RPC，不另造配置体系。)
        from lamtools_core.direct import DirectCallService, build_direct_operation_catalog

        direct_service = DirectCallService(data_dir=resolved_data_dir, work_root=resolved_work_root)
        # Host startup is the only writer that repairs old jobs; CLI list and
        # catalog must never publish state on another process's behalf.
        direct_service.store.recover()
        app_state["direct_call_service"] = direct_service
        _register_missing_operations(
            agent_operations,
            build_direct_operation_catalog(
                direct_service,
                project_store=core_db_handle.project_store,
                artifact_store=core_db_handle.artifact_store,
            ),
        )

        async def _owns_arranged_execution(job: Any) -> bool:
            current = await core_db_handle.arrange_store.get(job.id)
            return bool(
                current and current.status == "running" and job.execution_id
                and current.execution_id == job.execution_id and current.fencing_token == job.fencing_token
                and current.occurrence_id == job.occurrence_id
            )

        async def _record_superagent_result(job: Any, payload: dict[str, Any], result: Any) -> None:
            """把一次工单执行的结果写回工单。

            user:“监控、处理异常、恢复任务、验证成果并完成交付”+(执行完必须把结果落到工单上，
            否则用户看到的永远是一个停在 running 的工单；这里只做回写，不改执行本身)。
            """
            ticket_id = str(payload.get("superagent_ticket_id") or "").strip()
            if not ticket_id:
                return
            service = app_state.get("superagent_service")
            if service is None:
                return
            try:
                status = str(getattr(result, "status", "") or "")
                body = dict(getattr(result, "payload", {}) or {})
                error = str(body.get("error") or "")
                if not await _owns_arranged_execution(job):
                    return
                if body.get("decision") in {"wait", "paused"}:
                    return
                completed = status == "ok" and not error and body.get("decision") in {"done", "completed"}
                await service.record_execution_result(
                    ticket_id,
                    assignment_id=str(payload.get("superagent_assignment_id") or ""),
                    job_id=job.id,
                    occurrence_id=job.occurrence_id,
                    status="completed" if completed else "failed",
                    summary=str(body.get("message") or ""),
                    error=error,
                    report={
                        "decision": body.get("decision"),
                        "thread_id": body.get("thread_id"),
                        "turn_id": body.get("turn_id"),
                        "job_id": job.id,
                    },
                )
            except Exception:
                _logger.exception("[superagent] failed to record result for %s", ticket_id)

        async def _record_superagent_failure(job: Any, payload: dict[str, Any], exc: BaseException) -> None:
            """Record executor failure, not a cancellation initiated by the owner."""
            if isinstance(exc, asyncio.CancelledError):
                return
            ticket_id = str(payload.get("superagent_ticket_id") or "").strip()
            if not ticket_id:
                return
            service = app_state.get("superagent_service")
            if service is None:
                return
            try:
                if not await _owns_arranged_execution(job):
                    return
                await service.record_execution_result(
                    ticket_id,
                    assignment_id=str(payload.get("superagent_assignment_id") or ""),
                    job_id=job.id,
                    occurrence_id=job.occurrence_id,
                    status="failed",
                    error=f"{type(exc).__name__}: {exc}",
                    report={"job_id": job.id},
                )
            except Exception:
                _logger.exception(
                    "[superagent] failed to record failure for %s", ticket_id
                )

        async def execute_arranged_job(job: Any) -> OperationResult:
            payload = arranged_operation_payload(job)
            ticket_id = str(payload.get("superagent_ticket_id") or "").strip()
            if ticket_id:
                service = app_state.get("superagent_service")
                if (
                    service is None or not await _owns_arranged_execution(job)
                    or not await service.is_current_execution(
                        ticket_id, assignment_id=str(payload.get("superagent_assignment_id") or ""), job_id=job.id,
                    )
                ):
                    return OperationResult(name=job.operation, status="error", payload={"error": "工单已取消或更换执行"})

            if job.operation == "turn.start":
                payload["run_id"] = job.occurrence_id
                payload["turn_id"] = f"{job.thread_id}:turn:{job.occurrence_id}"
            if getattr(job, "model_id", ""):
                payload["model_id"] = job.model_id
            # Register new arrange threads as project sessions so the frontend
            # can associate them with the correct workspace.
            if job.session_strategy == "new":
                session_title = job.title or f"Arrange: {(job.payload.get('message') or '')[:50]}"
                _, _, created = await core_db_handle.project_store.ensure_session(
                    work_root=job.work_root, session_id=job.thread_id, title=session_title,
                )
                if created:
                    try:
                        await live_hub.broadcast({
                            "method": "session/created",
                            "thread_id": job.thread_id,
                            "payload": {
                                "session_id": job.thread_id, "title": session_title, "work_root": job.work_root,
                            },
                        })
                    except Exception:
                        _logger.warning("[arrange] session broadcast failed after registration", exc_info=True)
            # Emit turn/accepted and item/started events so the arrange
            # instruction appears as a user message in the conversation,
            # matching the WebSocket turn-acceptance path exactly.
            if job.operation == "turn.start":
                message = (job.payload.get("message") or "").strip()
                if message:
                    turn_id = payload.get("turn_id", "")
                    thread_id = job.thread_id
                    user_item_id = f"{turn_id}:user"
                    client_message_id = uuid.uuid5(
                        uuid.NAMESPACE_URL, f"sunday:arrange:message:{job.id}:{job.occurrence_id}",
                    ).hex

                    async def _emit_arrange_turn_events(db):
                        accepted = await core_db_handle.persistence.find_client_event(
                            db, thread_id=thread_id, client_message_id=client_message_id, methods={"turn/accepted"},
                        )
                        if accepted is not None:
                            return ()
                        envelopes = await core_db_handle.persistence.append_batch(
                            db,
                            app_events=[
                                AppEventInput(
                                    thread_id=thread_id,
                                    method="turn/accepted",
                                    turn_id=turn_id,
                                    client_message_id=client_message_id,
                                    payload={
                                        "type": "turn",
                                        "input": [{"type": "text", "text": message}],
                                        "work_root": job.work_root or "",
                                        "status": "running",
                                    },
                                ),
                                AppEventInput(
                                    thread_id=thread_id,
                                    method="item/started",
                                    turn_id=turn_id,
                                    item_id=user_item_id,
                                    client_message_id=client_message_id,
                                    payload={
                                        "type": "userMessage",
                                        "status": "completed",
                                        "content": [{"type": "text", "text": message}],
                                    },
                                ),
                            ],
                        )
                        return envelopes[0], envelopes[1]

                    envelopes = await core_db_handle.persistence.write(_emit_arrange_turn_events)
                    for envelope in envelopes:
                        try:
                            await live_hub.publish(envelope)
                        except Exception:
                            _logger.warning("[arrange] turn broadcast failed after durable acceptance", exc_info=True)
            try:
                result = await agent_operations.execute(
                    job.operation,
                    payload,
                    metadata={
                        "source": "arrange",
                        "arrange_job_id": job.id,
                        "occurrence_id": job.occurrence_id,
                        **({"arrange_signal": job.signal} if job.signal else {}),
                    },
                )
            except BaseException as exc:
                # user:“监控、处理异常、恢复任务、验证成果并完成交付”+(执行抛异常也必须把
                # 失败写回工单：否则用户看到的是一个永远停在 running 的工单，连失败原因都没有)。
                await _record_superagent_failure(job, payload, exc)
                raise
            await _record_superagent_result(job, payload, result)
            return result

        arrange_runner = ArrangeRunner(
            core_db_handle.arrange_store,
            execute_arranged_job,
            # user:“全局并发限制（单实例运行）”+(同时最多跑几个任务，
            # 与每轮领取批量分开配置；默认 3，可用环境变量覆盖)。
            max_active_jobs=_arrange_max_active_jobs(),
            job_timeout_seconds=_arrange_job_timeout_seconds(),
            new_thread_factory=lambda job: "arrange_thread_" + uuid.uuid5(
                uuid.NAMESPACE_URL, f"sunday:arrange:{job.id}:{job.occurrence_id}",
            ).hex,
        )
        observer_supervisor = ObserverSupervisor(
            core_db_handle.arrange_store,
            data_dir=resolved_data_dir,
            wake_runner=arrange_runner.wake,
            # user:“Observer 正常退出与失败重启策略”+(生命周期要持久化，
            # 否则重启 Sunday 之后正常退出的观察器又会被拉起来)。
            lifecycle_store=getattr(core_db_handle, "observer_lifecycle", None),
        )
        register_durable_operations(
            agent_operations,
            goal_manager=goal_manager,
            arrange_manager=arrange_manager,
            wake_runner=arrange_runner.wake,
            cancel_running=arrange_runner.cancel,
            interrupt_running=arrange_runner.interrupt,
            wake_observers=observer_supervisor.wake,
            observer_status=observer_supervisor.status,
            observer_health=observer_supervisor.health,
            observer_rearm=observer_supervisor.rearm,
            arrange_health=arrange_runner.health,
        )
        # user:“实现 Source、Policy、Eval、Ticket、Assignment、独立 Worktree 和可靠结果交付”
        # +(排期仍由 Arrange 负责：这里注入的 scheduler 就是 arrange_manager.create，
        # 不另外造一套调度器；权限边界由宿主 env 决定，事件正文无法扩权)。
        from lamtools_core.superagent import (
            EffectOutbox,
            GithubCliAdapter,
            InMemorySuperagentStore,
            PolicyConfig,
            PolicyGate,
            SuperagentService,
            WorktreeManager,
        )

        def _split_env(name: str) -> frozenset[str]:
            raw = str(os.environ.get(name) or "")
            return frozenset(item.strip() for item in raw.split(",") if item.strip())

        async def _superagent_model_id() -> str:
            # 工单必须跑在一个确定的模型上：委派时模型要能把这个 id 直接交给 sub_agent，
            # 不能让模型自己猜一个不存在的名字。
            try:
                from lamtools_core.config.model_store import ModelStore

                return str(
                    await ModelStore().default_model_id(work_root=str(resolved_work_root)) or ""
                )
            except Exception:
                return ""

        async def _schedule_superagent_ticket(ticket):
            # user:“让用户能够直接交付复杂目标，由 Super-agent 自主规划、拆解、委派、执行、
            # 监控、处理异常、恢复任务、验证成果并完成交付”+(排期前先把执行现场备好：
            # 独立工作树、分支、指令；排期本身仍然交给 Arrange，不另造调度器)。
            model_id = await _superagent_model_id()
            plan = await superagent_service.begin_execution(
                ticket.ticket_id, model_id=model_id
            )
            job_id = "arrange_superagent_" + plan.assignment_id
            await superagent_service.bind_scheduled_job(
                ticket.ticket_id, assignment_id=plan.assignment_id, job_id=job_id,
            )
            try:
                job = await arrange_manager.create(
                    job_id=job_id,
                    thread_id=plan.thread_id,
                    work_root=plan.work_root,
                    kind="focus",
                    operation="turn.start",
                    payload={
                        "message": plan.prompt,
                        "superagent_ticket_id": ticket.ticket_id,
                        "superagent_assignment_id": plan.assignment_id,
                        "runtime_snapshot": {"permission_preset": plan.permission_preset},
                    },
                    trigger={"type": "once"},
                    title=ticket.title or f"ticket {ticket.ticket_id}",
                    session_strategy="new",
                    model_id=model_id,
                )
            except Exception as exc:
                await superagent_service.fail_scheduled_job(
                    ticket.ticket_id, assignment_id=plan.assignment_id, job_id=job_id, error=str(exc),
                )
                raise
            arrange_runner.wake()
            return job.id

        # user:“将推送分支和创建 PR 变成可控、可追踪、可重试的确定性操作”+(发布复用
        # 同一个 superagent store 里的 effect outbox：幂等键与先查后建都在库里，
        # 认证交给本机 gh，不建第二套 GitHub 客户端)。
        superagent_store = getattr(core_db_handle, "superagent_store", None) or (
            InMemorySuperagentStore()
        )
        superagent_service = SuperagentService(
            store=superagent_store,
            policy=PolicyGate(
                PolicyConfig(
                    allowed_sources=_split_env("LAMTOOLS_SUPERAGENT_SOURCES"),
                    allowed_event_types=_split_env("LAMTOOLS_SUPERAGENT_EVENTS"),
                    trusted_actors=_split_env("LAMTOOLS_SUPERAGENT_ACTORS"),
                    allowed_repos=_split_env("LAMTOOLS_SUPERAGENT_REPOS"),
                    allowed_tools=tuple(sorted(_split_env("LAMTOOLS_SUPERAGENT_TOOLS"))),
                    allow_create_pr=_env_bool("LAMTOOLS_SUPERAGENT_ALLOW_PR", default=False),
                    version="policy.v1",
                )
            ),
            scheduler=_schedule_superagent_ticket,
            job_canceller=arrange_runner.cancel,
            outbox=EffectOutbox(superagent_store),
            github=GithubCliAdapter(),
            worktree_manager=WorktreeManager(
                resolved_data_dir / "superagent",
                allowed_repo_roots=tuple(sorted(_split_env("LAMTOOLS_SUPERAGENT_REPOS"))),
            ),
        )
        register_superagent_operations(agent_operations, service=superagent_service)
        app_state["superagent_service"] = superagent_service
        app_state["operations"] = agent_operations
        # Plugins that inject messages into a desktop session must use the live
        # turn path, not the agent-operation turn.start: only the former writes
        # the acceptance/user-message projection the UI renders.
        from .plugin_sessions import install_plugin_session_services

        plugin_context = getattr(agent_operations, "plugin_context", None)
        if plugin_context is not None:
            # user:“宿主能力补齐和接口完善与文档更新”+(统一插件会话契约与旧频道接口，共用桌面 live 接收路径)。
            app_state["plugin_session_service"] = install_plugin_session_services(plugin_context, live_context)
            if web_app_value is not None:
                plugin_context.set_service("web_app", web_app_value)
                app_state["plugin_web_app"] = web_app_value
        # Publish the complete live host before the first await lets plugin
        # starts bind their dependencies. Reuse the normal readiness join.
        await await_plugin_backends(app_state["plugin_runtimes"])
        _logger.info("[startup] operation catalog ready in %.3fs", perf_counter() - phase_started)
        app_state["plugin_system_host"] = getattr(agent_operations, "plugin_system_host", None)
        app_state["arrange_runner"] = arrange_runner
        app_state["observer_supervisor"] = observer_supervisor
        # user:“setup/constant 打不开了”+(上次中断留下的修复不再挡在“服务就绪”前面：
        # 先把端口开起来，健康检查通过、界面先出来；释放残留所有权、恢复残留回合、
        # 重排未完成任务、对账子代理仍按原顺序在后台完成。顺序不能反：被死进程占着的
        # 会话若先被 reaper 看到，会被当成「别的进程还在跑」直接跳过，用户重试也起不来)。
        #
        # user:“服务器重启后，应能够识别已死亡的执行进程，安全释放旧任务占用，使用户
        # 可以继续或重试”+(修复仍然要做，只是不再计入启动耗时；每一步失败都只降级，
        # 不阻止服务提供接口)。
        #
        # user:“启动有变的异常之久了”+(恢复 5 个残留回合要 26 秒；先把服务起起来，
        # 恢复放到后台，恢复事件写完后界面自然更新。)
        recovery_state: dict[str, Any] = {
            "state": "running",
            "phase": "orphaned-owners",
            "elapsed_seconds": 0.0,
        }
        app_state["startup_recovery"] = recovery_state
        # user:“全局并发限制（单实例运行）”+(同一份数据目录只能有一个调度器在跑；
        # 第二个进程照常提供接口，但不再领任务，避免并发上限被进程数放大)。
        # 取锁只是文件操作，放在前台：健康检查要能立刻说清“谁在调度”。
        scheduler_lease = SchedulerLease(resolved_data_dir / "arrange-scheduler.lock")
        app_state["scheduler_lease"] = scheduler_lease
        scheduler_lease_acquired = scheduler_lease.acquire()
        if not scheduler_lease_acquired:
            _logger.warning(
                "[startup] arrange scheduler disabled: another instance holds %s (pid=%s)",
                scheduler_lease.path,
                scheduler_lease.holder_pid(),
            )
        # Watches host memory so a turn stopped by memory exhaustion continues by
        # itself once the machine can afford it, and closes the turns whose
        # recorded ending never reached the snapshot (a memory crash usually
        # stops the writer between the two). 构造放在前台，启动放到修复之后：
        # 它会把“结尾没写进快照”的回合收掉，和残留回合恢复碰同一个会话时必须排在后面。
        memory_resume_supervisor = MemoryResumeSupervisor(
            context=live_context(),
            sub_agent_data_dir=resolved_data_dir,
        )
        app_state["memory_resume_supervisor"] = memory_resume_supervisor

        async def _recover_after_startup() -> None:
            started = perf_counter()

            def enter_phase(name: str) -> None:
                recovery_state["phase"] = name
                recovery_state["elapsed_seconds"] = round(perf_counter() - started, 3)

            try:
                enter_phase("orphaned-owners")
                try:
                    released = await core_db_handle.runtime_state_store.release_orphaned_owners()
                    if released:
                        _logger.warning("[startup] released %d orphaned run(s)", released)
                except Exception:
                    _logger.exception("[startup] orphaned run release failed (non-fatal)")
                # Reap turns left durably "running"/"waiting"/"interrupting" by an
                # unexpected shutdown, mirroring arrange job recovery. Without this the
                # durable-snapshot guard in turn.start blocks the thread with
                # "active turn already exists" until a manual turn.cancel.
                enter_phase("stale-turns")
                try:
                    await recover_stale_active_turns(context=live_context())
                except Exception:
                    _logger.exception("[startup] stale active turn recovery failed (non-fatal)")
                try:
                    from .live_operations import reconcile_open_interactions

                    await reconcile_open_interactions(context=live_context())
                except Exception:
                    _logger.exception(
                        "[startup] decision pool reconciliation failed (non-fatal)"
                    )
                _logger.info(
                    "[startup:background] stale-turn recovery ready in %.3fs",
                    perf_counter() - started,
                )
                # Reopen continuations without revoking a still-valid lease
                # held by an overlapping host. Each execution retains its own task.
                enter_phase("continuation-jobs")
                try:
                    recovery_context = live_context()
                    recovery_worker = recovery_context.turn_worker
                    recovery_tasks: list[asyncio.Task[Any]] = []
                    for recovery_job in await recovery_context.turn_store.list_unfinished_jobs():
                        recovery_tasks.append(
                            asyncio.create_task(
                                recovery_worker.run_startup_job(recovery_job),
                                name=f"turn-recovery:{recovery_job.get('job_id')}",
                            )
                        )
                    app_state["turn_recovery_tasks"] = recovery_tasks
                except Exception:
                    _logger.exception("[startup] continuation job recovery failed (non-fatal)")
                enter_phase("sub-agents")
                from .sub_agent_recovery import reconcile_sub_agent_state

                try:
                    await reconcile_sub_agent_state(
                        context=live_context(), data_dir=resolved_data_dir, acknowledge_legacy_mail=True,
                    )
                except Exception:
                    _logger.exception("[startup] sub-agent state reconciliation failed; watchdog will retry")
                enter_phase("memory-resume")
                try:
                    await memory_resume_supervisor.start()
                except Exception:
                    _logger.exception("[startup] memory resume supervisor failed to start (non-fatal)")
                # user:“Dreaming 负责…从新增会话中识别具有持续价值的信息”+(回合结束是主路径，
                # 这个循环只在它没跑成时兜底，绝不阻塞启动)。
                from lamtools_core.mem.dreaming import start_memory_dream_supervisor

                enter_phase("memory-dream")
                try:
                    await start_memory_dream_supervisor(context=live_context())
                except Exception:
                    _logger.exception("[startup] memory dream supervisor failed to start (non-fatal)")
                enter_phase("scheduler")
                if scheduler_lease_acquired:
                    await arrange_runner.start()
                    await observer_supervisor.start()
                recovery_state["state"] = "done"
                recovery_state["phase"] = "done"
                recovery_state["elapsed_seconds"] = round(perf_counter() - started, 3)
                _logger.info(
                    "[startup:background] interruption recovery ready in %.3fs",
                    perf_counter() - started,
                )
            except asyncio.CancelledError:
                recovery_state["state"] = "cancelled"
                recovery_state["elapsed_seconds"] = round(perf_counter() - started, 3)
                raise
            except Exception:
                # 修复是尽力而为：失败只标记降级，服务继续提供接口。
                recovery_state["state"] = "failed"
                recovery_state["elapsed_seconds"] = round(perf_counter() - started, 3)
                _logger.exception("[startup:background] interruption recovery failed")

        startup_recovery_task = asyncio.create_task(
            _recover_after_startup(), name="startup-interruption-recovery"
        )
        app_state["startup_recovery_task"] = startup_recovery_task
        # 旧键保留：关机路径与既有巡检按这个名字找恢复任务。
        app_state["stale_recovery_task"] = startup_recovery_task
        # 恢复在后台完成；它自己的日志带 [startup:background]，不再计入启动耗时。
        _logger.info("[startup] backend ready in %.3fs", perf_counter() - startup_started)

        # Optional plugin backends are loaded and started by
        # create_core_agent_operations via the generic plugin lifecycle. Keep
        # only the handles in app state so shutdown uses the same boundary.
        app_state["plugin_runtimes"] = getattr(agent_operations, "plugin_runtimes", [])

        # user:“发送耗时原则上不应随历史会话长度显著增长”+(WAL 检查点从写事务里挪走：
        # 写入路径只做兜底阈值，常态由这里在后台做 PASSIVE 检查点，避免长会话每次发送
        # 都被一次 0.6-1.0s 的同步检查点挡住)。
        from .sqlite_write import wal_maintenance_loop

        sync_journal = getattr(core_db_handle, "sync_journal", None)
        prune_journal = getattr(sync_journal, "prune", None)
        app_state["wal_maintenance_task"] = asyncio.create_task(
            wal_maintenance_loop(
                core_db_handle.session_factory,
                prune=prune_journal if callable(prune_journal) else None,
            ),
            name="sqlite-wal-maintenance",
        )

    async def shutdown_core_agent() -> None:
        work_display.close()
        if realtime is not None:
            await realtime.close()
        if local_models is not None:
            try:
                await local_models.close()
                pinned_transfers = app_state.get("pinned_transfer_manager")
                if pinned_transfers is not None:
                    await pinned_transfers.close()
            except OSError:
                _logger.warning("Local model cleanup could not remove temporary files")
        from lamtools_core.sub_agent_supervisor import (
            set_agent_run_store_factory,
            shutdown_sub_agent_supervisors,
        )

        # Wake passive readers before plugin cleanup or SQLite shutdown.
        if app_state.get("plugin_session_service") is not None:
            app_state["plugin_session_service"].shutdown()
        plugin_context = getattr(app_state.get("operations"), "plugin_context", None)
        if plugin_context is not None and plugin_context.service("web_app") is app_state.get("plugin_web_app"):
            plugin_context.services.pop("web_app", None)
        # Stop the producer first, so no new recovery task can appear after
        # taking the shutdown snapshot. Await every cancelled DB-owning task:
        # cancellation still runs asynchronous rollback/lease cleanup.
        startup_recovery_task = app_state.get("startup_recovery_task")
        if startup_recovery_task is not None:
            if not startup_recovery_task.done():
                startup_recovery_task.cancel()
            await asyncio.gather(startup_recovery_task, return_exceptions=True)
        recovery_tasks = list(app_state.get("turn_recovery_tasks") or [])
        wal_maintenance_task = app_state.get("wal_maintenance_task")
        if wal_maintenance_task is not None:
            recovery_tasks.append(wal_maintenance_task)
        for task in recovery_tasks:
            if not task.done():
                task.cancel()
        if recovery_tasks:
            await asyncio.gather(*recovery_tasks, return_exceptions=True)
        set_agent_run_store_factory(None)
        await shutdown_sub_agent_supervisors()
        await shutdown_plugin_backends(app_state.get("plugin_runtimes") or [])
        memory_resume_supervisor = app_state.get("memory_resume_supervisor")
        if memory_resume_supervisor is not None:
            await memory_resume_supervisor.stop()
        from lamtools_core.mem.dreaming import stop_memory_dream_supervisor

        await stop_memory_dream_supervisor()
        observer_supervisor = app_state.get("observer_supervisor")
        if observer_supervisor is not None:
            await observer_supervisor.stop()
        arrange_runner = app_state.get("arrange_runner")
        if arrange_runner is not None:
            await arrange_runner.stop()
        scheduler_lease = app_state.get("scheduler_lease")
        if scheduler_lease is not None:
            scheduler_lease.release()
            app_state["scheduler_lease"] = None
        library = app_state.get("library_file_service")
        if library is not None:
            await library.close()
        await runtime_task_registry.shutdown()
        core_db_handle = app_state.get("core_db")
        if core_db_handle is not None:
            await core_db_handle.close()

    # One repair queue for this application and database, not per websocket.
    from .live.terminal_repair_ledger import TerminalRepairLedger

    pending_terminal_failures: dict[tuple[str, str, str], str] = {}
    terminal_repair_ledger = TerminalRepairLedger(resolved_data_dir, core_db_path)

    def live_context() -> CoreLiveContext:
        core_db_handle = app_state.get("core_db")
        actual_operations = app_state.get("operations")
        if core_db_handle is None or not isinstance(actual_operations, OperationCatalog):
            raise RuntimeError("Core Agent is not ready")
        return CoreLiveContext(
            operations=actual_operations,
            host=CoreLiveOperationHost(
                session_factory=core_db_handle.session_factory,
                persistence=core_db_handle.persistence,
                hub=live_hub,
                runtime_task_registry=runtime_task_registry,
                runtime_state_store=core_db_handle.runtime_state_store,
                llm_client=llm_client,
                default_model_id=config.model_id,
                session_store=session_store,
                # user:“在正常的目标终止之后，还会多发这条消息出去”+(共享持久化目标状态以阻止过期续跑)。
                goal_manager=GoalManager(core_db_handle.goal_store),
                sync_journal=core_db_handle.sync_journal,
                session_actors=core_db_handle.session_actors,
                pending_terminal_failures=pending_terminal_failures,
                terminal_repair_ledger=terminal_repair_ledger,
                member_hooks=_MemberDefaultsHooks(
                    core_db_handle.member_defaults,
                    skill_registry_factory=getattr(actual_operations, "command_skill_registry_factory", None),
                    skill_state_store_factory=getattr(actual_operations, "command_skill_state_store_factory", None),
                ),
            ),
        )

    def _health_payload() -> dict[str, Any]:
        # 只算一次：同一份运行时状态同时供 status / startup / runtime 使用。
        runtime_health = _runtime_health(app_state)
        return {
            # user:“后台调度器异常自愈及健康检查”+(不能只看 HTTP 是否活着：
            # 调度循环死掉时接口必须自己说出来)。
            "status": runtime_health["status"],
            # user:“setup/constant 打不开了”+(启动阶段可被外部观察：界面/巡检能区分
            # “还在恢复残留”和“调度循环真的挂了”，不用再靠固定超时猜)。
            "startup": runtime_health.get("startup", {}),
            "runtime": runtime_health,
            "agent": runtime_spec.member_id,
            "agent_id": runtime_spec.id,
            "agent_name": runtime_spec.name,
            "model": config.display_name or config.model_id,
            # ``model`` is empty when no global default is configured, which is
            # the normal state: the model is chosen per turn from the
            # session/composer. These two fields state that plainly instead of
            # letting an empty string read as "unconfigured/broken".
            "model_configured": bool(resolved_boot_model),
            "model_selection": "default" if resolved_boot_model else "per_turn",
            # Internal absolute paths (work_root / core_db) were previously
            # exposed to any loopback caller — auxiliary info for targeted
            # attacks (audit 03 S4). Nothing depends on those fields.
        }

    async def startup_crossdesk_owner():
        await asyncio.to_thread(crossdesk_owner.start)

    async def shutdown_crossdesk_owner():
        await asyncio.to_thread(crossdesk_owner.close)

    app = create_app(
        access_policy=access_policy,
        members=members,
        title=runtime_spec.name,
        enable_core_routes=False,
        frontend_dir=frontend_dir,
        health_payload=_health_payload,
        on_startup=[startup_core_agent, *([startup_crossdesk_owner] if crossdesk_owner else [])],
        on_shutdown=[*([shutdown_crossdesk_owner] if crossdesk_owner else []), shutdown_core_agent],
    )
    app_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan_with_http_pool(application):
        # Initialize the installation key before a shell client discovers it.
        # Failure must not prevent the existing desktop UI from starting.
        port = os.environ.get("SUNDAY_CORE_PORT") or os.environ.get("LAMCORE_PORT")
        endpoint = advertised_url or os.environ.get("SUNDAY_CAPABILITY_BASE_URL") or (f"http://127.0.0.1:{port}" if port and port.isdigit() and 0 < int(port) < 65536 else "")
        from .sunday_api import bind_shell_manifest

        with bind_shell_manifest(application.state.sunday_api_key, endpoint,
                                 requires_core_bearer=access_policy.allow_lan):
            async with http_pool, app_lifespan(application) as state:
                try:
                    yield state
                finally:
                    if application.state.sunday_wav_jobs is not None:
                        await application.state.sunday_wav_jobs.close()

    app.router.lifespan_context = lifespan_with_http_pool
    # user:“新增 item 写入端点（推荐）”+(写入复用真实 turn 的路径：runItem 事件
    # → AppPersistenceHost 的事务内投影（core.items + item_order）→ live hub 广播。
    # 这里只做接线，校验、id 派生和事件形状都在 app/session_items.py 里。)
    async def write_thread_items(thread_id: str, body: Any) -> dict[str, Any]:
        handle = app_state.get("core_db")
        if handle is None:
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "ITEM_WRITE_UNAVAILABLE",
                    "message": "Core 数据库尚未就绪，稍后重试。",
                },
            )
        return await write_session_items(
            thread_id=thread_id,
            items=list(getattr(body, "items", None) or []),
            persistence=handle.persistence,
            hub=live_hub,
            session_factory=handle.session_factory,
            client_item_id=str(getattr(body, "client_item_id", "") or ""),
            turn_id=str(getattr(body, "turn_id", "") or ""),
        )

    app.include_router(
        create_core_router(
            session_store=session_store,
            operations=operations,
            project_store=lambda: app_state["core_db"].project_store,
            publish_event=live_hub.publish,
            write_items=write_thread_items,
            export_service=lambda: ConversationExportService(
                app_state["core_db"].session_factory,
                handoff_context_store=app_state["core_db"].handoff_context_store,
            ),
        ),
        prefix="/api/core",
    )
    from .quick_tools import quick_tool_router
    def quick_model_ref():
        # T inherits the user's existing chat model selection, not a fabricated
        # global default. Read only; this does not mutate scene memory.
        from lamtools_core.config.model_selection import SCENE_CHAT, ModelResolutionError, resolve_scene_model
        try:
            return resolve_scene_model(SCENE_CHAT).model_id
        except ModelResolutionError:
            # The boot config already resolved a stable model record ID.
            # Do not reinterpret a missing/disabled record as another provider's alias.
            return resolved_boot_model

    app.include_router(quick_tool_router(llm_client, lambda: app_state["direct_call_service"].catalog()["models"], quick_model_ref), prefix="/api/core")
    app.state.local_realtime = realtime
    app.include_router(create_core_live_router(live_context), prefix="/api/core")

    # The external Shell API calls the same running operation catalog and
    # desktop service. It does not create a second Core or bypass plugin consent.
    from .sunday_api import SundayApiKey, create_sunday_router
    from lamtools_core.config.root import core_config_root as sunday_api_config_root
    from lamtools_core.local_models.speech_download import managed_speech_scope

    sunday_key = SundayApiKey(sunday_api_config_root() / "sunday-api.key")

    async def sunday_desktop_action(body):
        with managed_speech_scope(app_state.get("pinned_transfer_manager")):
            return await local_models.action(body)

    from .sunday_model_gateway import create_model_gateway
    from .sunday_native_bridge import NativeCapabilityBridge
    from lamtools_core.local_models.wav_jobs import WavJobs

    desktop_action = sunday_desktop_action if local_models is not None else None
    app.state.sunday_wav_jobs = WavJobs(desktop_action, history=resolved_data_dir / "sunday-wav-jobs") if desktop_action else None
    sunday_native_bridge = NativeCapabilityBridge.from_env()
    app.include_router(create_sunday_router(
        key=sunday_key, context=live_context, desktop=desktop_action,
        wav_jobs=app.state.sunday_wav_jobs, native=sunday_native_bridge,
        mailbox_path=resolved_data_dir / "sub_agents.sqlite3",
    ))
    app.include_router(create_model_gateway(
        key=sunday_key, service=lambda: app_state.get("direct_call_service"),
        client=llm_client, project_store=lambda: app_state["core_db"].project_store,
    ))
    app.state.sunday_api_key = sunday_key

    if local_models_token:
        @app.post("/api/core/native-usage-drain")
        async def native_usage_drain(request: Request):
            import hmac
            supplied = request.headers.get("X-Sunday-Models", "")
            if not hmac.compare_digest(supplied.encode(), local_models_token.encode()):
                raise HTTPException(status_code=401, detail="Native desktop authorization required")
            # Stop realtime before draining so no completed calls are left in
            # the queue when the Windows host terminates the sidecar.
            if realtime is not None:
                await realtime.close()
            await http_pool.drain_usage()
            return {"ok": True}

        @app.post("/api/core/sunday-api-settings")
        async def sunday_api_settings(request: Request, body: dict):
            import hmac
            supplied = request.headers.get("X-Sunday-Models", "")
            if not hmac.compare_digest(supplied.encode(), local_models_token.encode()):
                raise HTTPException(status_code=401, detail="Native desktop authorization required")
            action = body.get("action")
            if action == "status":
                return {"ready": True, "key_file": str(sunday_key.path)}
            if action == "reveal":
                return {"api_key": sunday_key.read()}
            if action == "rotate":
                return {"api_key": sunday_key.rotate()}
            if action == "export_skills":
                import base64
                from .sunday_api import capability_rows
                from .sunday_capability_docs import skill_bundle
                rows = capability_rows(live_context(), desktop_available=desktop_action is not None,
                                       native_available=sunday_native_bridge is not None)
                return {"zip_base64": base64.b64encode(skill_bundle(rows)).decode("ascii")}
            raise HTTPException(status_code=422, detail="Invalid API settings action")

    if local_models is not None:
        app.include_router(local_models_router(
            local_models, local_models_token, speech_transfers=lambda: app_state.get("pinned_transfer_manager"),
        ), prefix="/api/core")
        app.include_router(create_realtime_router(realtime, native_token=local_models_token), prefix="/api/core")
    from ..file_library.http import create_file_library_router
    app.include_router(
        create_file_library_router(
            lambda: app_state.get("core_db"), resolved_data_dir, lambda: app_state.get("library_file_service"),
        ), prefix="/api/core",
    )

    # user:“让连接上自动在电脑端更新手机端日志，能做到吗？方便排查”+(沿现有 Core 请求通道接收，日志保存在电脑本地)。
    from .mobile_connection_diagnostics import create_mobile_diagnostics_router

    app.include_router(create_mobile_diagnostics_router(resolved_data_dir), prefix="/api/core")

    # user:“把你审查出的问题给处理掉”+(正式 Core 启动时注册原生媒体路由，复用已验证 QA 开关)。
    if crossdesk_pairing is not None or os.environ.get("SUNDAY_ENABLE_NATIVE_MEDIA_CANDIDATE") == "1":
        from .native_media_windows import configured_host
        from .native_remote_desktop import create_router as create_native_remote_desktop_router

        minirtc_profile = crossdesk_pairing is None and os.environ.get("SUNDAY_REMOTE_BACKEND") == "minirtc"
        # Only reuse the existing Windows paired capability/interactive desktop
        # checks in CrossDesk mode, without loading the old encoder or SDK.
        video_host = configured_host(minirtc=minirtc_profile or crossdesk_pairing is not None)
        if video_host is None and crossdesk_owner is not None:
            raise ValueError("Original remote backend needs the existing paired desktop gate")
        if video_host is not None:
            trace_dir = os.environ.get("SUNDAY_REMOTE_TRACE_DIR")
            app.include_router(
                create_native_remote_desktop_router(
                    os.environ.get("SUNDAY_REMOTE_DESKTOP_LOCAL_TOKEN", ""),
                    video_host=video_host,
                    viewer_diagnostics=os.environ.get("SUNDAY_REMOTE_MEDIA_DIAGNOSTICS") == "1",
                    viewer_trace_dir=Path(trace_dir) if trace_dir else None,
                    viewer_frame_trace=os.environ.get("SUNDAY_REMOTE_FRAME_TRACE") == "1",
                    minirtc_reservations=minirtc_profile,
                    crossdesk_pairing=crossdesk_pairing,
                    crossdesk_owner=crossdesk_owner,
                ),
                prefix="/api/core",
            )

    # user:“该调的模块就是该写的东西”+(独立插件窗口走同一操作目录与后端状态)。
    from lamtools_core.plugin_system.http import create_plugin_router
    app.include_router(create_plugin_router(lambda: app_state.get("plugin_system_host"), lambda: app_state.get("operations")), prefix="/api/core")
    # user:“该做就做”+(插件声明的 webhook/OAuth 回调由宿主统一鉴权和分发)。
    from lamtools_core.plugin_system.plugin_http import create_plugin_http_router
    app.include_router(
        create_plugin_http_router(lambda: app_state.get("plugin_system_host"), lambda: app_state.get("operations")),
        prefix="/api/core",
    )

    @app.get("/api/core/config/models")
    async def list_config_models() -> dict[str, Any]:
        return {"models": list_llm_model_configs()}

    @app.get("/api/core/config/providers")
    async def list_config_providers() -> dict[str, Any]:
        return {"providers": _list_llm_provider_configs()}

    @app.get("/api/core/plugin-system/{plugin_name}/assets/{asset_path:path}")
    async def plugin_system_asset(request: Request, plugin_name: str, asset_path: str) -> FileResponse:
        host = app_state.get("plugin_system_host")
        if host is None:
            raise HTTPException(status_code=404, detail="Plugin system is not ready")
        from lamtools_core.plugin_system.assets import headers_for_plugin_asset, media_type_for, resolve_plugin_asset

        target = resolve_plugin_asset(host, plugin_name, asset_path)
        if target is None:
            raise HTTPException(status_code=404, detail="Plugin asset not found")
        # Security follows the actual asset; the URL flag may only opt into
        # a stricter document context, never opt out of isolation.
        headers = headers_for_plugin_asset(
            host, plugin_name, target, str(request.base_url).rstrip("/"),
            document=request.query_params.get("sunday-document") == "1",
        )
        return FileResponse(
            target,
            media_type=media_type_for(target),
            headers=headers,
        )

    def attachment_store() -> CoreAttachmentStore:
        store = app_state.get("attachment_store")
        if not isinstance(store, CoreAttachmentStore):
            raise HTTPException(status_code=503, detail="Core Agent is not ready")
        return store

    @app.post("/api/core/sessions/{session_id}/attachments")
    async def upload_attachment(
        session_id: str,
        file: UploadFile = File(...),
        project_id: str | None = Query(default=None),
    ) -> dict[str, Any]:
        # Reject oversized uploads before reading them into memory (the
        # service layer re-checks the actual byte count).
        if file.size is not None and file.size > MAX_ATTACHMENT_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"Attachment exceeds the {MAX_ATTACHMENT_BYTES // (1024 * 1024)} MB size limit",
            )
        attachments = attachment_store()
        persist, indexed = await attachment_registration(attachments, project_id)
        try:
            record = await attachments.create(
                session_id, file.filename or "attachment", await file.read(), file.content_type,
                persist_record=persist,
            )
        except (LookupError, OSError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {**record, **indexed}

    @app.post("/api/core/sessions/{session_id}/attachments/reference")
    async def reference_attachment(session_id: str, request: Request, project_id: str | None = Query(default=None)) -> dict[str, Any]:
        # user:“若此附件真实存在于计算机则添加绝对路径”+(桌面原件只登记，不经 multipart 复制)。
        payload = await request.json()
        attachments = attachment_store()
        persist, indexed = await attachment_registration(attachments, project_id)
        try:
            record = await attachments.reference(session_id, str(payload.get("path") or ""), persist_record=persist)
        except (LookupError, OSError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {**record, **indexed}

    @app.get("/api/core/projects/{project_id}/references")
    async def search_file_references(project_id: str, q: str = "") -> dict[str, Any]:
        # user:“比如空格加/@#触发”+(文件补全来自真实工作区和 Library，扫描有明确数量上限)。
        import os
        project = await app_state["core_db"].project_store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        from .file_references import MAX_REFERENCE_ENTRIES
        candidates = await app_state["core_db"].artifact_store.reference_candidates(project_id)
        def search():
            root = Path(project.work_root).resolve()
            found = {}
            query = q.casefold()
            def add(path, name):
                # Most files do not match a typed query. Do not touch their
                # contents or metadata, including indexed library records.
                if query not in (name + ' ' + str(path)).casefold():
                    return
                candidate = Path(path)
                if not candidate.is_absolute():
                    return
                try:
                    if not candidate.is_file():
                        return
                    resolved = candidate.resolve(strict=True)
                except (OSError, RuntimeError, ValueError):
                    return  # A stale/inaccessible entry must not ruin suggestions.
                found[str(resolved)] = {"name": name, "path": resolved.as_posix()}
            for raw, name in candidates:
                add(root / raw.removeprefix("workspace://") if raw.startswith("workspace://") else raw, name)
                if len(found) >= 30:
                    return list(found.values())
            visited = 0
            for folder, dirs, files in os.walk(root):
                # Count directories as well as files, so a tree with thousands
                # of empty directories cannot defeat the existing search budget.
                visited += 1
                dirs[:] = sorted(d for d in dirs if not d.startswith('.') and d not in {'node_modules', 'target', 'dist', '__pycache__'})
                if visited >= MAX_REFERENCE_ENTRIES:
                    return list(found.values())
                for name in sorted(files):
                    visited += 1
                    add(Path(folder) / name, name)
                    if visited >= MAX_REFERENCE_ENTRIES or len(found) >= 30:
                        return list(found.values())
            return list(found.values())
        import asyncio
        return {"items": await asyncio.to_thread(search)}

    async def actual_reference(path: str, work_root: str | None = None) -> Path:
        import asyncio
        from .file_references import resolve_file_reference, AmbiguousFileReference
        def resolve():
            root = Path(work_root or resolved_work_root)
            if not root.is_absolute() or not root.is_dir():
                raise HTTPException(status_code=400, detail="项目目录不存在")
            return resolve_file_reference(path, root)
        try:
            return await asyncio.to_thread(resolve)
        except AmbiguousFileReference as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (FileNotFoundError, OSError, ValueError) as exc:
            raise HTTPException(status_code=404, detail="原文件不存在") from exc

    # user:“引用的地址可能不对”+(显示、读取与打开统一使用经过文件存在性检查的实际地址)。
    @app.get("/api/core/files/resolve-reference")
    async def resolve_reference(path: str, work_root: str | None = None) -> dict[str, str]:
        return {"path": (await actual_reference(path, work_root)).as_posix()}

    @app.get("/api/core/files/read-reference")
    async def read_file_reference(path: str, work_root: str | None = None, inline: int = 0) -> FileResponse:
        # user:“‘@文件名’实际为一个 绝对地址”+(恢复后的消息仍可按原路径预览，不依赖旧 UI 附件状态)。
        import mimetypes
        candidate = await actual_reference(path, work_root)
        # user:“必须实测 read-reference 的响应头…如果 FileResponse(..., filename=...) 带出
        # Content-Disposition: attachment，iframe 会变成下载而不是内联渲染”+
        # (实测确实带 attachment：Starlette 的 FileResponse 默认 content_disposition_type='attachment'。
        # 预览器用 iframe 走这个接口取字节，浏览器见到 attachment 会转成下载，所以这里按
        # `inline=1` 显式切成 inline；默认仍是 attachment，不改其他调用方看到的响应头，
        # 路由结构与参数名都不变。)
        return FileResponse(
            candidate,
            media_type=mimetypes.guess_type(candidate.name)[0],
            filename=candidate.name,
            content_disposition_type="inline" if inline else "attachment",
        )

    @app.get("/api/core/library/raw")
    async def library_raw(path: str) -> FileResponse:
        """Library 预览取流：本机任意文件，内联返回，绝不触发下载。

        user:“图片：缩略图、缩放、全屏；视频：播放；音频：播放；PDF：页面预览”
        +(预览器只读这个口子；它就是 Library 搜索结果背后的那个文件，不做拷贝)。
        """
        import mimetypes

        service = app_state.get("library_file_service")
        if service is None:
            raise HTTPException(status_code=503, detail="Library 文件服务未就绪")
        try:
            target = await service.raw_path(path)
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=404, detail="文件不存在") from exc
        return FileResponse(
            target,
            media_type=mimetypes.guess_type(target.name)[0] or "application/octet-stream",
            filename=target.name,
            content_disposition_type="inline",
            # user:“完善文件预览功能”+(桌面预览可核对 PDF 分段返回的实际范围)。
            headers={"Access-Control-Expose-Headers": "Content-Range, ETag"},
        )

    @app.get("/api/core/library/office/{token}.pdf")
    async def library_office_pdf(token: str) -> FileResponse:
        service = app_state.get("library_file_service")
        if service is None:
            raise HTTPException(status_code=503, detail="文件服务未就绪")
        try:
            target = service.office.pdf(token)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return FileResponse(target, media_type="application/pdf", headers={"Access-Control-Expose-Headers": "Content-Range, ETag"})

    @app.get("/api/core/files/list")
    async def list_directory(path: str, work_root: str | None = None, limit: int = 500) -> dict[str, Any]:
        # user:“灯箱加上切换用的左右键”+(同目录同类的文件要能前后翻：只读一层目录，按名字排序，
        # 由前端按预览族过滤，不在这里判断「哪个类型能翻」)。
        import asyncio

        capped = max(1, min(int(limit), 2000))

        def scan() -> dict[str, Any]:
            root = Path(work_root or resolved_work_root)
            if not root.is_absolute() or not root.is_dir():
                raise HTTPException(status_code=400, detail="项目目录不存在")
            target = Path(path)
            if not target.is_absolute():
                target = (root / path).resolve()
            if not target.is_dir():
                raise HTTPException(status_code=404, detail="目录不存在")
            entries: list[dict[str, Any]] = []
            for item in sorted(target.iterdir(), key=lambda entry: entry.name.lower()):
                try:
                    entries.append({"name": item.name, "path": item.as_posix(), "directory": item.is_dir()})
                except OSError:
                    continue
                if len(entries) >= capped:
                    break
            return {"path": target.as_posix(), "entries": entries}

        return await asyncio.to_thread(scan)

    @app.get("/api/core/files/preview-image")
    async def preview_image_reference(path: str, work_root: str | None = None) -> Response:
        # user:“除了Office类，别的都把它修好”+(浏览器认不了的位图（TIF/TIFF）不该只能交给默认应用：
        # 后端本机用 Pillow 转成 PNG 再给预览器看，图片查看器、标注、复制都照常工作。)
        import asyncio
        import io
        from PIL import Image, ImageSequence

        candidate = await actual_reference(path, work_root)

        def rasterize() -> bytes:
            with Image.open(candidate) as source:
                frame = next(ImageSequence.Iterator(source), None) or source
                mode = "RGBA" if frame.mode in {"RGBA", "LA", "P", "PA"} else "RGB"
                buffer = io.BytesIO()
                frame.convert(mode).save(buffer, format="PNG")
                return buffer.getvalue()

        try:
            payload = await asyncio.to_thread(rasterize)
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=f"这份图片无法转换预览：{exc}") from exc
        return Response(payload, media_type="image/png", headers={"Content-Disposition": "inline"})

    @app.post("/api/core/files/open-reference")
    async def open_file_reference(request: Request) -> dict[str, Any]:
        # user:“使用默认应用打开文件、打开文件夹、复制路径”+(桌面文件操作统一走真实绝对路径)。
        import asyncio
        from lamtools_core.attachment.files import open_with_default_app
        payload = await request.json()
        path = await actual_reference(str(payload.get("path") or ""), payload.get("work_root"))
        target = path.parent if payload.get("reveal") else path
        try:
            # user:“‘以默认应用打开’后窗口不再最上层，还要单独翻任务栏”+
            # (把置前的真实结局带回界面：到前台 / 只闪了任务栏 / 失败。界面与自证脚本
            # 因此能看出到底成没成，而不是一律收到一个 opened)。
            foreground = await asyncio.to_thread(open_with_default_app, target)
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        result: dict[str, Any] = {"status": "opened"}
        describe = getattr(foreground, "to_dict", None)
        if callable(describe):
            result["foreground"] = describe()
        return result

    # user:“给现有 search_files 能力一个可见入口”+
    # (检索内核早就在 tool/workspace_files.py 里：glob + 内容匹配 + 扫描预算。
    # 这里只把它接出来给界面用，不新写一套索引，也不改匹配与预算。)
    @app.get("/api/core/files/search")
    async def search_workspace_files(
        query: str = Query(default=""),
        mode: str = Query(default="name"),
        path: str = Query(default="."),
        limit: int = Query(default=50),
        work_root: str | None = Query(default=None),
    ) -> dict[str, Any]:
        # user:“给现有 search_files 能力一个可见入口”+
        # (匹配与扫描预算都在 tool/workspace_files.py；整形与「扫全了没有」的判定在
        # tool/workspace_search.py。内层已把同步扫描放进线程，这里只解析请求与翻译失败。)
        from lamtools_core.tool.workspace_search import search_workspace

        root = Path(work_root or resolved_work_root)
        try:
            return await search_workspace(
                work_root=root, query=query, mode=mode, path=path, limit=limit,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # user:“转换（复用现有 document_normalize.py 的 docx/pdf/xlsx → Markdown）”+
    # (转换是「一个文档 → 一个条目」的完整动作，逻辑在 artifact/convert.py；
    # 这里只解析请求与把失败翻译成明确错误，不再出现第二份实现。)
    @app.post("/api/core/files/convert")
    async def convert_document_reference(request: Request) -> dict[str, Any]:
        import asyncio
        from lamtools_core.artifact.convert import (
            DocumentConversionError,
            convert_document_to_artifact,
        )

        payload = await request.json()
        root = Path(str(payload.get("work_root") or resolved_work_root)).resolve()
        if not root.is_absolute() or not root.is_dir():
            raise HTTPException(status_code=400, detail="项目目录不存在")
        target = await actual_reference(str(payload.get("path") or ""), str(root))
        store: ArtifactStore = app_state["core_db"].artifact_store
        project_id = str(payload.get("project_id") or "") or await store.resolve_project_id(root)
        if not project_id:
            raise HTTPException(status_code=400, detail="无法确定这份转换结果属于哪个项目")
        try:
            record = await convert_document_to_artifact(
                store=store, project_id=project_id, work_root=root, path=target,
            )
        except DocumentConversionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"artifact": record.to_dict()}

    @app.post("/api/core/projects/{project_id}/artifacts")
    async def upload_project_artifact(
        project_id: str,
        file: UploadFile = File(...),
        folder: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """用户从资料库上传的文件落到「资料/」，并立刻登记成一份可交付前的输入成果。"""
        project = await app_state["core_db"].project_store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        if file.size is not None and file.size > MAX_ATTACHMENT_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"File exceeds the {MAX_ATTACHMENT_BYTES // (1024 * 1024)} MB size limit",
            )
        try:
            record = await app_state["core_db"].artifact_store.upload(
                project_id=project.id,
                work_root=project.work_root,
                name=file.filename or "file",
                content=await file.read(),
                mime_type=file.content_type or "",
                folder=folder or "",
            )
        except (LookupError, OSError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return record.to_dict()

    @app.get("/api/core/attachments/{attachment_id}/download")
    async def download_attachment(attachment_id: str) -> FileResponse:
        return await attachment_download_response(attachment_store(), attachment_id)

    @app.get("/api/core/projects/{project_id}/artifacts/{artifact_id}/file")
    async def artifact_file(
        project_id: str,
        artifact_id: str,
        request: Request,
        path: str | None = Query(default=None),
        thumb: bool = Query(default=False),
    ) -> Response:
        """按 Artifact ID 读取当前内容：工作区文件，或上传原件。

        ``path`` 为兜底：旧会话事件里的 artifact_id 是投影派生 id（artifact-{sha1}），
        无法直接命中事实层时按路径解析旧 manifest 别名。

        ``thumb`` 只给卡片墙要一枚小封面：解码、缩放都在服务端完成，
        不再把几十 MB 的原视频/原图搬进渲染进程。
        """
        project = await app_state["core_db"].project_store.get(project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        store: ArtifactStore = app_state["core_db"].artifact_store
        await store.migrate_legacy(project_id=project_id, work_root=project.work_root)
        record = await store.get(artifact_id)
        if record is None and path:
            registry = ArtifactRegistry(project.work_root)
            resolved_id = registry.resolve_artifact_id(path, work_root=project.work_root)
            if resolved_id:
                record = await store.get(resolved_id)
        if record is None or record.project_id != project_id:
            raise HTTPException(status_code=404, detail="Artifact not found")
        target = await store.current_content_path(record)
        if target is None:
            raise HTTPException(status_code=404, detail="Artifact file missing")
        if thumb:
            # user:“桌面端出字卡卡的”+(整面墙只该取几十 KB 的封面：解码与缩放留在服务端，
            # 机械盘上的原视频不再整份跨进程搬运)。
            rendered = await build_thumbnail(target, mime_type=record.mime_type or "")
            if rendered is None:
                raise HTTPException(status_code=415, detail="Thumbnail not available")
            media_type, payload = rendered
            etag = '"%s"' % hashlib.sha1(payload).hexdigest()[:16]
            headers = {"Cache-Control": "private, no-cache", "ETag": etag}
            # A stable artifact ID points at the current file, not an immutable revision.
            # Revalidate it, returning no bytes when the cached thumbnail still matches.
            validators = {value.strip().removeprefix("W/") for value in request.headers.get("if-none-match", "").split(",")}
            if etag in validators or "*" in validators:
                return Response(status_code=304, headers=headers)
            return Response(content=payload, media_type=media_type, headers=headers)
        return FileResponse(target, media_type=record.mime_type or None, filename=record.name)

    async def attachment_registration(attachments: CoreAttachmentStore, project_id: str | None):
        # Reject an unknown project before the upload writes a content blob.
        store: ArtifactStore = app_state["core_db"].artifact_store
        if not project_id:
            project_id = await store.resolve_project_id(resolved_work_root)
        project = await app_state["core_db"].project_store.get(project_id) if project_id else None
        if project is None:
            raise HTTPException(status_code=400, detail="无法确定附件所属项目")
        indexed: dict[str, str] = {}

        async def persist(attachment):
            async def write(db):
                current = await db.get(CoreProject, project.id)
                if current is None or current.work_root != project.work_root:
                    raise ValueError("附件所属项目在上传期间已变化")
                saved = await attachments.stage_record(db, attachment)
                registered = await store.register(
                    project_id=project.id, work_root=project.work_root,
                    kind=kind_from_mime(saved.mime_type), mime_type=saved.mime_type,
                    name=saved.filename, path=saved.storage_path or f"attachment://{saved.id}",
                    source="user_upload", role="input", preferred_id=saved.id,
                    provenance={"attachment_id": saved.id}, transaction=db,
                )
                return saved, registered.artifact_id

            # One transaction for the two public database rows. An unreferenced
            # content-addressed blob may safely remain for reuse on retry.
            saved, artifact_id = await store.write_coordinator.run(write)
            indexed["artifact_id"] = artifact_id
            return saved

        return persist, indexed

    @app.get("/api/core/sessions/{session_id}/attachments")
    async def list_attachments(session_id: str) -> dict[str, Any]:
        try:
            return {"attachments": await attachment_store().list(session_id)}
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/core/attachments/{attachment_id}/preview")
    async def preview_attachment(attachment_id: str) -> dict[str, Any]:
        try:
            return await attachment_store().preview(attachment_id)
        except (LookupError, FileNotFoundError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/core/attachments/{attachment_id}/open")
    async def open_attachment(attachment_id: str) -> dict[str, str]:
        try:
            return await attachment_store().open(attachment_id)
        except (LookupError, FileNotFoundError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    app.state.core_agent_app_state = app_state
    app.state.core_agent_runtime_task_registry = runtime_task_registry
    app.state.core_agent_work_root = resolved_work_root
    app.state.core_agent_data_dir = resolved_data_dir

    # Register SPA fallback LAST so API routes take precedence.
    if frontend_dir is not None:
        from lamtools_core.plugin_system.import_map import import_map_provider_from_state

        add_spa_fallback(
            app,
            Path(frontend_dir),
            import_map_provider=import_map_provider_from_state(app_state, frontend_dir),
        )

    return app


def _register_core_project_operations(catalog: OperationCatalog, *, project_store: CoreProjectStore) -> None:
    async def project_roots_get(request: OperationRequest) -> OperationResult:
        del request
        return OperationResult(
            name="project.roots.get",
            payload={"roots": project_store.project_roots()},
        )

    async def project_roots_set(request: OperationRequest) -> OperationResult:
        raw_roots = request.payload.get("roots")
        if not isinstance(raw_roots, list) or not all(isinstance(item, str) for item in raw_roots):
            return OperationResult(
                name=request.name,
                status="error",
                payload={"error": "roots must be a list of paths"},
            )
        try:
            roots = project_store.set_project_roots(raw_roots)
        except (OSError, ValueError) as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(name=request.name, payload={"roots": roots})

    async def project_list(request: OperationRequest) -> OperationResult:
        del request
        return OperationResult(
            name="project.list",
            payload={"projects": [project.to_dict() for project in await project_store.list()]},
        )

    async def project_create(request: OperationRequest) -> OperationResult:
        payload = request.payload
        work_root = str(payload.get("work_root") or payload.get("workRoot") or "").strip()
        if not work_root:
            return OperationResult(name=request.name, status="error", payload={"error": "work_root is required"})
        visual: dict[str, Any] = {}
        if "icon_key" in payload or "iconKey" in payload:
            visual["icon_key"] = payload.get("icon_key", payload.get("iconKey"))
        if "color_key" in payload or "colorKey" in payload:
            visual["color_key"] = payload.get("color_key", payload.get("colorKey"))
        try:
            project, session, created = await project_store.create_with_initial_session(
                work_root,
                name=payload.get("name") if "name" in payload else None,
                **visual,
            )
        except (OSError, ValueError) as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(
            name=request.name,
            # user:“复用原宿主权威”+(返回原事务判定的新建状态，避免并发时根据读取猜测)。
            payload={"project": project.to_dict(), "session": session.to_dict(), "created": created},
        )

    async def project_get(request: OperationRequest) -> OperationResult:
        project = await project_store.get(_project_id(request))
        if project is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
        return OperationResult(name=request.name, payload={"project": project.to_dict()})

    async def project_resolve(request: OperationRequest) -> OperationResult:
        # user:“继续，自动值守，非必要不停歇，自己不断找下一步做”+(复用原项目数据库读取规范根，缺失不创建目录或项目)。
        root = request.payload.get("work_root")
        if type(root) is not str or not root or len(root) > 4096 or "\x00" in root or not Path(root).is_absolute():
            return OperationResult(name=request.name, status="error", payload={"error": "Invalid project root"})
        try:
            project = await project_store.resolve_by_path(root)
        except (OSError, ValueError):
            return OperationResult(name=request.name, status="error", payload={"error": "Invalid project root"})
        return OperationResult(name=request.name, payload={"project": project.to_dict() if project else None})

    async def project_update(request: OperationRequest) -> OperationResult:
        payload = request.payload
        expected_revision = payload.get("expected_revision")
        # user:“继续，自动值守，非必要不停歇，自己不断找下一步做”+(可选原项目修订直接传给原CAS，旧调用保持原有行为)。
        if expected_revision is not None and (type(expected_revision) is not int or expected_revision < 1):
            return OperationResult(name=request.name, status="error", payload={"error": "Invalid project revision"})
        try:
            project = await project_store.update(
                _project_id(request),
                name=payload.get("name") if "name" in payload else None,
                icon_key=(
                    payload.get("icon_key", payload.get("iconKey"))
                    if "icon_key" in payload or "iconKey" in payload
                    else None
                ),
                color_key=(
                    payload.get("color_key", payload.get("colorKey"))
                    if "color_key" in payload or "colorKey" in payload
                    else None
                ),
                expected_revision=expected_revision,
            )
        except (OSError, ValueError) as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        if project is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
        return OperationResult(name=request.name, payload={"project": project.to_dict()})

    async def project_delete(request: OperationRequest) -> OperationResult:
        expected_revision = request.payload.get("expected_revision")
        if expected_revision is not None and (type(expected_revision) is not int or expected_revision < 1):
            return OperationResult(name=request.name, status="error", payload={"error": "Invalid project revision"})
        try:
            deleted = await project_store.delete_with_sessions(
                _project_id(request), expected_revision=expected_revision,
            )
        except ProjectRevisionConflictError as exc:
            return OperationResult(
                name=request.name, status="error",
                payload={"error": "项目已修改，请刷新后重新确认删除", "code": 409, "reason": "REVISION_CONFLICT"},
            )
        except ActiveProjectSessionsError as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc), "code": 409})
        if not deleted:
            return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
        return OperationResult(name=request.name, payload={"deleted": True})

    async def project_sessions_list(request: OperationRequest) -> OperationResult:
        project_id = _project_id(request)
        if await project_store.get(project_id) is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
        return OperationResult(
            name=request.name,
            payload={"sessions": [session.to_dict() for session in await project_store.list_sessions(project_id)]},
        )

    async def project_session_get(request: OperationRequest) -> OperationResult:
        # user:“复用原宿主权威”+(单次会话查询沿用原项目归属及可见性)。
        session = await project_store.get_session(_project_id(request), str(request.payload.get("session_id") or ""))
        return OperationResult(name=request.name, payload={"session": session.to_dict() if session else None})

    async def project_sessions_pin(request: OperationRequest) -> OperationResult:
        # user:“宿主能力补齐和接口完善与文档更新”+(置顶状态通过原CoreProjectStore事务持久化，不使用插件私有状态)。
        project_id = _project_id(request)
        session_ids = await project_store.pin_session(project_id, str(request.payload.get("session_id") or ""))
        if session_ids is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Session not found in project"})
        return OperationResult(name=request.name, payload={"pinned_session_ids": session_ids})

    async def project_sessions_unpin(request: OperationRequest) -> OperationResult:
        project_id = _project_id(request)
        if await project_store.get(project_id) is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
        session_ids = await project_store.unpin_session(project_id, str(request.payload.get("session_id") or ""))
        return OperationResult(name=request.name, payload={"pinned_session_ids": session_ids})

    async def project_sessions_pinned(request: OperationRequest) -> OperationResult:
        project_id = _project_id(request)
        if await project_store.get(project_id) is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
        session_ids = await project_store.pinned_session_ids(project_id)
        return OperationResult(name=request.name, payload={"pinned_session_ids": session_ids})

    async def project_sessions_insert_before(request: OperationRequest) -> OperationResult:
        project_id = _project_id(request)
        try:
            session_ids = await project_store.insert_session_before(
                project_id,
                str(request.payload.get("session_id") or ""),
                request.payload.get("before_session_id"),
            )
        except LookupError:
            return OperationResult(name=request.name, status="error", payload={
                "error": "Session or anchor is not visible in this project",
                "code": "workspace/move-invalid",
            })
        if session_ids is None:
            return OperationResult(name=request.name, status="error", payload={
                "error": "Project not found", "code": "workspace/not-found",
            })
        return OperationResult(name=request.name, payload={"session_ids": session_ids})

    async def project_sessions_create(request: OperationRequest) -> OperationResult:
        try:
            session = await project_store.create_session(
                _project_id(request),
                title=str(request.payload.get("title") or "New Session"),
            )
        except (LookupError, OSError) as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(name=request.name, payload={"session": session.to_dict()})

    async def project_agents_md_get(request: OperationRequest) -> OperationResult:
        try:
            agents_md = await project_store.read_agents_md(_project_id(request))
        except (OSError, ValueError) as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        if agents_md is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
        return OperationResult(name=request.name, payload={"agents_md": agents_md})

    async def project_agents_md_update(request: OperationRequest) -> OperationResult:
        try:
            agents_md = await project_store.write_agents_md(
                _project_id(request),
                str(request.payload.get("content") or ""),
            )
        except (OSError, ValueError) as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        if agents_md is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
        return OperationResult(name=request.name, payload={"agents_md": agents_md})

    handlers = {
        "project.roots.get": project_roots_get,
        "project.roots.set": project_roots_set,
        "project.list": project_list,
        "project.create": project_create,
        "project.get": project_get,
        "project.resolve": project_resolve,
        "project.update": project_update,
        "project.delete": project_delete,
        "project.sessions.create": project_sessions_create,
        "project.sessions.get": project_session_get,
        "project.sessions.list": project_sessions_list,
        "project.sessions.pin": project_sessions_pin,
        "project.sessions.unpin": project_sessions_unpin,
        "project.sessions.pinned": project_sessions_pinned,
        "project.sessions.insert_before": project_sessions_insert_before,
        "project.agents_md.get": project_agents_md_get,
        "project.agents_md.update": project_agents_md_update,
    }
    for name, handler in handlers.items():
        if not catalog.has(name):
            catalog.register(name, handler)


def _register_core_session_operations(
    catalog: OperationCatalog,
    *,
    session_store: Any,
    background_process_registry: Any | None = None,
) -> None:
    async def session_list(request: OperationRequest) -> OperationResult:
        sessions = await session_store.list()
        return OperationResult(name="session.list", payload={
            "sessions": [{"id": s.id, "title": s.title, "status": s.status} for s in sessions]
        })

    async def session_get(request: OperationRequest) -> OperationResult:
        sid = str(request.payload.get("session_id") or request.payload.get("sessionId") or request.payload.get("id") or "")
        s = await session_store.get(sid)
        if s is None:
            return OperationResult(name="session.get", status="error", payload={"error": "Not found"})
        return OperationResult(name="session.get", payload={"session": {"id": s.id, "title": s.title, "status": s.status}})

    async def session_delete(request: OperationRequest) -> OperationResult:
        sid = str(request.payload.get("session_id") or request.payload.get("sessionId") or request.payload.get("id") or "")
        from .session_architecture import is_protagonist_session
        if is_protagonist_session(sid):
            return OperationResult(name=request.name, status="error", payload={"error": "Sunday protagonist cannot be deleted"})
        from .persistence_host import RevisionConflictError
        from lamtools_core.sub_agent_supervisor import shutdown_parent_sub_agents
        from lamtools_core.runtime.desktop_lease import owned_desktop, stop_desktop

        current = await session_store.get_readonly_revision(sid)
        if current is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Session not found"})
        record, revision = current
        if str(record.status).lower() in {"running", "waiting", "interrupting"}:
            return OperationResult(name=request.name, status="error",
                                   payload={"error": "Stop the active session before deleting it"})
        old_desktop = owned_desktop(sid)
        # Stop child agents before removing their persisted records. Only
        # report success, and clean up persistent processes, after a real delete.
        await shutdown_parent_sub_agents(sid)
        try:
            deleted = await session_store.delete(sid, expected_revision=revision)
        except RevisionConflictError:
            return OperationResult(name=request.name, status="error",
                                   payload={"error": "Session changed; refresh before deleting"})
        if not deleted:
            return OperationResult(name=request.name, status="error", payload={"error": "Session not found"})
        if background_process_registry is not None:
            # Deleting a session also ends its long-lived processes; force
            # cleanup is what exempts nothing (ordinary records die anyway).
            await asyncio.to_thread(background_process_registry.cleanup_session, sid, force=True)
        await stop_desktop(old_desktop, "会话已删除")
        runtime = getattr(session_store, "_persistent_program_runtime", None)
        if runtime is not None:
            runtime.reset(sid)
        return OperationResult(name="session.delete", payload={"deleted": sid})

    for name, handler in [("session.list", session_list), ("session.get", session_get), ("session.delete", session_delete)]:
        if not catalog.has(name):
            catalog.register(name, handler)


def _project_id(request: OperationRequest) -> str:
    return str(request.payload.get("project_id") or request.payload.get("projectId") or request.payload.get("id") or "")


def _register_core_artifact_operations(
    catalog: OperationCatalog,
    *,
    project_store: CoreProjectStore,
    artifact_store: ArtifactStore,
) -> None:
    """Artifact V2 operations backed by the Core runtime database."""

    async def _project_for(request: OperationRequest) -> Any | None:
        project = await project_store.get(_project_id(request))
        if project is not None:
            await artifact_store.migrate_legacy(project_id=project.id, work_root=project.work_root)
        return project

    async def artifact_list(request: OperationRequest) -> OperationResult:
        # user:“库本身的全局与项目划分也仅是一个文件划分”+(all_projects 让库一次列出所有项目的资料；
        # 项目只是条目的归属，不再要求先选中项目才能看库)。
        project_id = None
        if not request.payload.get("all_projects"):
            project = await _project_for(request)
            if project is None:
                return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
            project_id = project.id
        cursor = request.payload.get("cursor", "")
        if not isinstance(cursor, str) or len(cursor) > 128:
            return OperationResult(name=request.name, status="error", payload={"error": "Invalid artifact list cursor"})
        try:
            page = await artifact_store.list_page(
                project_id, include_deleted=bool(request.payload.get("include_deleted")), cursor=cursor,
            )
        except ValueError as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(name=request.name, payload=page)

    async def artifact_read(request: OperationRequest) -> OperationResult:
        project = await _project_for(request)
        if project is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
        artifact_id = str(request.payload.get("artifact_id") or request.payload.get("artifactId") or "")
        record = await artifact_store.get(artifact_id)
        if record is None or record.project_id != project.id:
            return OperationResult(name=request.name, status="error", payload={"error": "Artifact not found"})
        return OperationResult(name=request.name, payload={"artifact": record.to_dict()})

    async def artifact_text(request: OperationRequest) -> OperationResult:
        """读条目背后那份文件的文本。只给资料库预览用，限制大小，不返回二进制。"""
        project = await _project_for(request)
        if project is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
        artifact_id = str(request.payload.get("artifact_id") or request.payload.get("artifactId") or "")
        record = await artifact_store.get(artifact_id)
        if record is None or record.project_id != project.id:
            return OperationResult(name=request.name, status="error", payload={"error": "Artifact not found"})
        path = Path(record.work_root or project.work_root) / record.path.removeprefix("workspace://")
        def read_preview() -> str:
            resolved = path.resolve()
            resolved.relative_to(Path(record.work_root or project.work_root).resolve())
            limit = 400_000
            if not resolved.is_file() or resolved.stat().st_size > limit:
                raise ValueError("Not previewable")
            # A file may grow after the size probe. Cap the actual read as well
            # so a preview cannot load arbitrarily large content into memory.
            with resolved.open("rb") as stream:
                raw = stream.read(limit + 1)
            if len(raw) > limit:
                raise ValueError("Not previewable")
            return raw.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")

        try:
            text = await asyncio.to_thread(read_preview)
        except (OSError, ValueError) as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(name=request.name, payload={"text": text, "path": record.path})

    async def artifact_remove(request: OperationRequest) -> OperationResult:
        project = await _project_for(request)
        if project is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
        raw = request.payload.get("artifact_ids") or request.payload.get("artifactIds")
        ids = [str(item) for item in raw if str(item).strip()] if isinstance(raw, list) else []
        if not ids:
            return OperationResult(name=request.name, status="error", payload={"error": "artifact_ids is required"})
        return OperationResult(
            name=request.name,
            payload={"deleted": await artifact_store.soft_remove(ids, project_id=project.id)},
        )

    async def artifact_restore(request: OperationRequest) -> OperationResult:
        project = await _project_for(request)
        if project is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
        raw = request.payload.get("artifact_ids") or request.payload.get("artifactIds")
        ids = [str(item) for item in raw if str(item).strip()] if isinstance(raw, list) else []
        return OperationResult(
            name=request.name,
            payload={
                "restored": await artifact_store.soft_remove(
                    ids,
                    deleted=False,
                    project_id=project.id,
                )
            },
        )

    async def artifact_open(request: OperationRequest) -> OperationResult:
        project = await _project_for(request)
        if project is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
        artifact_id = str(request.payload.get("artifact_id") or request.payload.get("artifactId") or "")
        record = await artifact_store.get(artifact_id) if artifact_id else None
        if record is not None and record.project_id != project.id:
            record = None
        artifact_path = record.path if record is not None else str(request.payload.get("path") or "").strip()
        if not artifact_path:
            return OperationResult(name=request.name, status="error", payload={"error": "Artifact path not found"})
        if artifact_path.startswith("attachment://"):
            return OperationResult(name=request.name, status="error", payload={"error": "Attachment-backed artifacts must use attachment.open"})

        work_root = project.work_root
        def open_artifact() -> None:
            root = Path(work_root).resolve()
            candidate = (root / artifact_path.removeprefix("workspace://")).resolve()
            if record is None:
                candidate.relative_to(root)
            if not candidate.is_file():
                raise FileNotFoundError(candidate)
            from lamtools_core.attachment import open_with_default_app
            open_with_default_app(candidate)

        try:
            await asyncio.to_thread(open_artifact)
        except (FileNotFoundError, OSError, ValueError) as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(name=request.name, payload={"status": "opened", "path": artifact_path})

    async def artifact_favorite(request: OperationRequest) -> OperationResult:
        project = await _project_for(request)
        if project is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
        artifact_id = str(request.payload.get("artifact_id") or request.payload.get("artifactId") or "")
        if not artifact_id:
            return OperationResult(name=request.name, status="error", payload={"error": "artifact_id is required"})
        record = await artifact_store.get(artifact_id)
        if record is None or record.project_id != project.id:
            return OperationResult(name=request.name, status="error", payload={"error": "Artifact not found"})
        try:
            updated = await artifact_store.set_favorite(
                record.artifact_id, bool(request.payload.get("favorite")),
            )
        except (LookupError, OSError, ValueError) as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(name=request.name, payload={"artifact": updated.to_dict()})

    async def artifact_folder(request: OperationRequest) -> OperationResult:
        project = await _project_for(request)
        if project is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
        artifact_id = str(request.payload.get("artifact_id") or request.payload.get("artifactId") or "")
        if not artifact_id:
            return OperationResult(name=request.name, status="error", payload={"error": "artifact_id is required"})
        record = await artifact_store.get(artifact_id)
        if record is None or record.project_id != project.id:
            return OperationResult(name=request.name, status="error", payload={"error": "Artifact not found"})
        try:
            updated = await artifact_store.set_folder(record.artifact_id, str(request.payload.get("folder") or ""))
        except (LookupError, OSError, ValueError) as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(name=request.name, payload={"artifact": updated.to_dict()})

    async def artifact_tags(request: OperationRequest) -> OperationResult:
        """给条目写标签。整体替换，不做增量：调用方先读后写，语义最清楚。"""
        project = await _project_for(request)
        if project is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
        artifact_id = str(request.payload.get("artifact_id") or request.payload.get("artifactId") or "")
        if not artifact_id:
            return OperationResult(name=request.name, status="error", payload={"error": "artifact_id is required"})
        record = await artifact_store.get(artifact_id)
        if record is None or record.project_id != project.id:
            return OperationResult(name=request.name, status="error", payload={"error": "Artifact not found"})
        raw = request.payload.get("tags")
        tags = [str(item) for item in raw] if isinstance(raw, list) else []
        try:
            updated = await artifact_store.set_tags(record.artifact_id, tags)
        except (LookupError, OSError, ValueError) as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(name=request.name, payload={"artifact": updated.to_dict()})

    async def artifact_rating(request: OperationRequest) -> OperationResult:
        """评分 0 到 5，0 表示未评。"""
        project = await _project_for(request)
        if project is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
        artifact_id = str(request.payload.get("artifact_id") or request.payload.get("artifactId") or "")
        if not artifact_id:
            return OperationResult(name=request.name, status="error", payload={"error": "artifact_id is required"})
        record = await artifact_store.get(artifact_id)
        if record is None or record.project_id != project.id:
            return OperationResult(name=request.name, status="error", payload={"error": "Artifact not found"})
        try:
            rating = int(request.payload.get("rating") or 0)
        except (TypeError, ValueError):
            return OperationResult(name=request.name, status="error", payload={"error": "rating must be an integer"})
        try:
            updated = await artifact_store.set_rating(record.artifact_id, rating)
        except (LookupError, OSError, ValueError) as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(name=request.name, payload={"artifact": updated.to_dict()})

    async def artifact_usage(request: OperationRequest) -> OperationResult:
        """素材的用法三行：从哪进、依赖什么、最小片段。整体替换，空对象表示清空。"""
        project = await _project_for(request)
        if project is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
        artifact_id = str(request.payload.get("artifact_id") or request.payload.get("artifactId") or "")
        if not artifact_id:
            return OperationResult(name=request.name, status="error", payload={"error": "artifact_id is required"})
        record = await artifact_store.get(artifact_id)
        if record is None or record.project_id != project.id:
            return OperationResult(name=request.name, status="error", payload={"error": "Artifact not found"})
        raw = request.payload.get("usage")
        if raw is not None and not isinstance(raw, dict):
            return OperationResult(
                name=request.name,
                status="error",
                payload={"error": "usage must be an object with entry/requires/example"},
            )
        try:
            updated = await artifact_store.set_usage(record.artifact_id, dict(raw or {}))
        except (LookupError, OSError, ValueError) as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(name=request.name, payload={"artifact": updated.to_dict()})

    async def artifact_use(request: OperationRequest) -> OperationResult:
        """取用落痕：次数 +1，记下时间与位置；同一位置只保留最近一次。"""
        project = await _project_for(request)
        if project is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
        artifact_id = str(request.payload.get("artifact_id") or request.payload.get("artifactId") or "")
        if not artifact_id:
            return OperationResult(name=request.name, status="error", payload={"error": "artifact_id is required"})
        record = await artifact_store.get(artifact_id)
        if record is None or record.project_id != project.id:
            return OperationResult(name=request.name, status="error", payload={"error": "Artifact not found"})
        used_in = str(request.payload.get("used_in") or "").strip()
        if not used_in:
            return OperationResult(name=request.name, status="error", payload={"error": "used_in is required"})
        try:
            used = await artifact_store.record_use([record.artifact_id], used_in=used_in)
        except (LookupError, OSError, ValueError) as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(name=request.name, payload={"artifacts": [item.to_dict(list_view=True) for item in used]})

    async def artifact_stats(request: OperationRequest) -> OperationResult:
        if bool(request.payload.get("all_projects")):
            return OperationResult(name=request.name, payload=await artifact_store.stats_all())
        project = await _project_for(request)
        if project is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
        stats = await artifact_store.stats(project.id)
        return OperationResult(name=request.name, payload=stats)

    async def artifact_upload(request: OperationRequest) -> OperationResult:
        """用户从资料库放进来的文件：落成「资料/」下的真实文件并登记为成果。"""
        project = await _project_for(request)
        if project is None:
            return OperationResult(name=request.name, status="error", payload={"error": "Project not found"})
        name = str(request.payload.get("name") or "").strip()
        raw = request.payload.get("content")
        if not name or raw is None:
            return OperationResult(name=request.name, status="error", payload={"error": "name and content are required"})
        try:
            content = bytes(raw) if isinstance(raw, (bytes, bytearray)) else base64.b64decode(str(raw))
        except (ValueError, TypeError):
            return OperationResult(name=request.name, status="error", payload={"error": "content must be base64 or bytes"})
        try:
            record = await artifact_store.upload(
                project_id=project.id,
                work_root=project.work_root,
                name=name,
                content=content,
                mime_type=str(request.payload.get("mime_type") or request.payload.get("mimeType") or ""),
                folder=str(request.payload.get("folder") or ""),
            )
        except (LookupError, OSError, ValueError) as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(name=request.name, payload={"artifact": record.to_dict()})

    handlers = {
        "artifact.list": artifact_list,
        "artifact.read": artifact_read,
        "artifact.show": artifact_read,
        "artifact.delete": artifact_remove,
        "artifact.remove": artifact_remove,
        "artifact.restore": artifact_restore,
        "artifact.open": artifact_open,
        "artifact.favorite": artifact_favorite,
        "artifact.folder": artifact_folder,
        "artifact.tags": artifact_tags,
        "artifact.text": artifact_text,
        "artifact.rating": artifact_rating,
        "artifact.usage": artifact_usage,
        "artifact.use": artifact_use,
        "artifact.stats": artifact_stats,
        "artifact.upload": artifact_upload,
    }
    for name, handler in handlers.items():
        if not catalog.has(name):
            catalog.register(name, handler)


def _register_core_config_operations(
    catalog: OperationCatalog,
    *,
    default_model_id: str,
    work_root: Path | str | None = None,
    routing_client: CoreConfigRoutingLLMClient | None = None,
) -> None:
    router = routing_client if routing_client is not None else CoreConfigRoutingLLMClient(default_model_ref=default_model_id)

    async def config_models_list(request: OperationRequest) -> OperationResult:
        del request
        from lamtools_core.config.model_selection import (
            SCENE_BACKGROUND,
            SCENES,
            background_model_preference,
            scene_recent_models,
        )

        scene_models = {}
        for scene in SCENES:
            recent = scene_recent_models(scene)
            scene_models[scene] = recent[0] if recent else ""
        # user:“改，然后再搞一套兜底逻辑，兜到当前/最新聊天模型，能做到吗？”+(目录 API 返回当前后台偏好。)
        scene_models[SCENE_BACKGROUND] = background_model_preference()
        # ``default_model_id`` is kept as an (always empty) compatibility key:
        # a global default no longer exists, so the UI must not read it.
        return OperationResult(
            name="config.models.list",
            payload={
                "models": list_llm_model_configs(work_root=str(work_root) if work_root is not None else None),
                # Per-scene model preference, before runtime fallback.
                "scene_models": scene_models,
                "default_model_id": "",
            },
        )

    async def config_providers_list(request: OperationRequest) -> OperationResult:
        del request
        return OperationResult(name="config.providers.list", payload={"providers": _list_llm_provider_configs()})

    async def config_resolved_get(request: OperationRequest) -> OperationResult:
        task_type = str(request.payload.get("task_type") or request.payload.get("taskType") or "core")
        model_ref = str(request.payload.get("model_id") or request.payload.get("modelId") or router.default_model_ref or "").strip()
        try:
            config, adapter_profile = router.resolve_route(model_ref, work_root=work_root)
        except (OSError, ValueError) as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(
            name="config.resolved.get",
            payload={
                "resolved": {
                    "task_type": task_type,
                    "model": {
                        "id": config.model_record_id,
                        "model_id": config.model_id,
                        "display_name": config.display_name,
                        "provider_id": config.provider_id,
                        "context_window": config.context_window,
                        "max_output_tokens": config.max_output_tokens,
                        "thinking_supported": config.thinking_supported,
                        "reasoning_off_supported": reasoning_off_supported(adapter_profile),
                        "reasoning_levels": declared_reasoning_levels(adapter_profile),
                        "thinking_budget": config.thinking_budget,
                        "temperature": config.temperature,
                    },
                    "provider": {
                        "name": config.provider_name,
                        "api_type": config.provider_api_type,
                        "base_url": config.base_url,
                    },
                },
            },
        )

    for name, handler in {
        "config.models.list": config_models_list,
        "config.providers.list": config_providers_list,
        "config.resolved.get": config_resolved_get,
    }.items():
        if not catalog.has(name):
            catalog.register(name, handler)

    _register_subagent_guide_operations(catalog, work_root=work_root)
    _register_model_operations(catalog, work_root=work_root)
    _register_loadtools_operations(catalog)


def _register_loadtools_operations(catalog: OperationCatalog) -> None:
    """config.loadtools.get/set — read & manage the mode tool-set config.

    ``loadtools.jsonc`` lives in the unified config directory; when it does
    not exist yet the built-in modes are served (and the UI saves a file on
    first edit). The catalog lists every known tool with its category so the
    UI can render a grouped checklist instead of a raw text editor.
    """
    from lamtools_core.config.root import core_config_file
    from lamtools_core.tool.default_toolbox import (
        DEFAULT_TOOL_CATEGORIES,
        default_core_tool_specs,
    )
    from lamtools_core.tool.durable_tools import durable_tool_specs
    from lamtools_core.tool.loadtools import (
        LoadToolMode,
        LoadTools,
        default_load_tools,
        load_loadtools,
        serialize_loadtools,
    )

    def _config_path() -> Path:
        return core_config_file("loadtools.jsonc")

    def _current_modes() -> tuple[LoadTools, str]:
        path = _config_path()
        if path.is_file():
            loaded = load_loadtools(path)
            if loaded:
                return loaded, "config"
        return default_load_tools(), "builtin"

    def _catalog() -> list[dict[str, str]]:
        specs = [
            *default_core_tool_specs(),
            *durable_tool_specs(goal=True, arrange=True),
        ]
        # Library 的本机文件工具跟随桌面主代理装配；列在 LoadTools 里便于用户看见。
        from lamtools_core.library.tools import library_tool_spec

        specs.append(library_tool_spec())
        # Plugin backends contribute their own model-facing tools. Read the
        # normalized runtime handles exposed by the generic operation catalog
        # instead of importing any plugin implementation from Core.
        for handle in getattr(catalog, "plugin_runtimes", []) or []:
            from lamtools_core.plugin_system import plugin_backend_available

            if not plugin_backend_available(handle.plugin, catalog.plugin_runtimes):
                continue
            runtime_specs = getattr(handle.value, "tool_specs", [])
            if callable(runtime_specs):
                runtime_specs = runtime_specs()
            if isinstance(runtime_specs, (list, tuple)):
                specs.extend(runtime_specs)
        seen: set[str] = set()
        result: list[dict[str, str]] = []
        for spec in specs:
            if spec.name in seen:
                continue
            seen.add(spec.name)
            result.append({
                "name": spec.name,
                "category": str(spec.metadata.get("category") or DEFAULT_TOOL_CATEGORIES.get(spec.name, "other")),
            })
        return result

    def _modes_payload(modes: LoadTools) -> dict[str, dict[str, object]]:
        return {
            name: {"description": mode.description, "tools": list(mode.tools)}
            for name, mode in modes.items()
        }

    async def loadtools_get(request: OperationRequest) -> OperationResult:
        del request
        modes, source = _current_modes()
        return OperationResult(name="config.loadtools.get", payload={
            "modes": _modes_payload(modes),
            "source": source,
            "catalog": _catalog(),
        })

    async def loadtools_set(request: OperationRequest) -> OperationResult:
        raw_modes = (request.payload or {}).get("modes")
        if not isinstance(raw_modes, dict):
            return OperationResult(name=request.name, status="error", payload={"error": "modes is required"})
        modes: LoadTools = {}
        for name, raw in raw_modes.items():
            name = str(name).strip()
            if not name:
                continue
            if not isinstance(raw, dict):
                return OperationResult(name=request.name, status="error", payload={"error": f"mode {name} must be an object"})
            description = str(raw.get("description") or "").strip()
            tools_raw = raw.get("tools")
            if not isinstance(tools_raw, list):
                return OperationResult(name=request.name, status="error", payload={"error": f"mode {name} tools must be a list"})
            tools = [str(t) for t in tools_raw if isinstance(t, str) and str(t).strip()]
            modes[name] = LoadToolMode(description=description, tools=tools)
        if not modes:
            return OperationResult(name=request.name, status="error", payload={"error": "at least one mode is required"})
        path = _config_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(serialize_loadtools(modes), encoding="utf-8")
        except OSError as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(name="config.loadtools.set", payload={
            "modes": _modes_payload(modes),
            "source": "config",
        })

    for name, handler in {
        "config.loadtools.get": loadtools_get,
        "config.loadtools.set": loadtools_set,
    }.items():
        if not catalog.has(name):
            catalog.register(name, handler)


def _register_model_operations(
    catalog: OperationCatalog,
    *,
    work_root: Path | str | None = None,
) -> None:
    from lamtools_core.config.model_group_store import ModelGroupStore
    from lamtools_core.config.model_store import ModelConfig, ModelStore, normalize_pricing, make_model_record_id, retain_managed_catalog_preference
    from lamtools_core.config.provider_store import ProviderStore

    def _store() -> ModelStore:
        from lamtools_core.cli import _get_model_store

        return _get_model_store()

    def _resolve_provider_name(provider_id: str, fallback: str) -> str:
        """Resolve a provider display name from the jsonc provider store."""
        if fallback or not provider_id:
            return fallback
        provider = ProviderStore().get_by_id(provider_id)
        return provider.name if provider is not None else fallback

    def _payload_model_config(record_id: str, payload: dict[str, Any]) -> ModelConfig:
        thinking = payload.get("thinking") if isinstance(payload.get("thinking"), dict) else {}
        extra = payload.get("extra") if isinstance(payload.get("extra"), dict) else {}
        request_body = (
            payload.get("request_body")
            if isinstance(payload.get("request_body"), dict)
            else extra.get("request_body") if isinstance(extra.get("request_body"), dict) else {}
        )
        profile_override = (
            payload.get("adapter_profile_override")
            if isinstance(payload.get("adapter_profile_override"), dict)
            else extra.get("adapter_profile_override")
            if isinstance(extra.get("adapter_profile_override"), dict)
            else {}
        )
        reasoning = (
            payload.get("reasoning")
            if isinstance(payload.get("reasoning"), dict)
            else extra.get("reasoning") if isinstance(extra.get("reasoning"), dict) else {}
        )
        provider_id = str(payload.get("provider_id") or "")
        # Prefer resolving the provider name from the provider store by
        # provider_id so the jsonc file always carries the correct name even
        # if the UI's cached provider_name was stale. Fall back to the
        # payload-provided name.
        if provider_id:
            provider_name = _resolve_provider_name(provider_id, str(payload.get("provider") or payload.get("provider_name") or ""))
        else:
            provider_name = str(payload.get("provider") or payload.get("provider_name") or "")
        return ModelConfig(
            id=record_id,
            model_id=str(payload.get("model_id") or record_id),
            display_name=str(payload.get("display_name") or ""),
            provider=provider_name,
            provider_id=provider_id,
            context_window=int(payload.get("context_window") or 0),
            max_output_tokens=int(payload.get("max_output_tokens") or 4096),
            # user:“温度/推理预算填 0 要能保存”+(0 是合法值，不能被默认值吞掉。)
            temperature=(
                0.2 if payload.get("temperature") in (None, "") else float(payload.get("temperature"))
            ),
            thinking_supported=bool(thinking.get("supported", payload.get("thinking_supported") or False)),
            thinking_budget=(
                10000
                if thinking.get("budget", payload.get("thinking_budget")) in (None, "")
                else int(thinking.get("budget", payload.get("thinking_budget")))
            ),
            reasoning_effort=str(payload.get("reasoning_effort") or ""),
            adapter_profile_id=str(payload.get("adapter_profile_id") or extra.get("adapter_profile_id") or ""),
            request_body=request_body,
            adapter_profile_override=dict(profile_override),
            reasoning=dict(reasoning),
            capability=str(payload.get("capability") or extra.get("capability") or "").strip().lower(), output_type=str(payload.get("output_type") or "text").strip().lower(),
            notes=str(payload.get("notes") or "").strip(),
            is_default=bool(payload.get("is_default") or False),
            enabled=bool(payload.get("enabled", True)),
            pricing=normalize_pricing(payload.get("pricing") or extra.get("pricing")),
        )

    async def models_upsert(request: OperationRequest) -> OperationResult:
        payload = request.payload if isinstance(request.payload, dict) else {}
        upstream_model_id = str(payload.get("model_id") or "").strip()
        if not upstream_model_id:
            return OperationResult(name=request.name, status="error", payload={"error": "model_id is required"})
        scope = str(payload.get("scope") or "global").strip()
        if scope not in ("project", "global"):
            return OperationResult(name=request.name, status="error", payload={"error": "scope must be 'project' or 'global'"})
        root = str(payload.get("work_root") or payload.get("workRoot") or "").strip() or work_root
        if scope == "project" and not root:
            return OperationResult(name=request.name, status="error", payload={"error": "work_root is required for project scope"})
        store = _store()
        record_id = str(payload.get("model_record_id") or payload.get("id") or "").strip()
        original = None
        try:
            if record_id:
                original, scope = store.record_for_edit(
                    record_id, scope=str(payload.get("scope") or "").strip(), work_root=root,
                )
                record_id = original.id
            else:
                provider_ref = str(payload.get("provider_id") or payload.get("provider") or payload.get("provider_name") or "")
                base_id = make_model_record_id(provider_ref, upstream_model_id)
                record_id = store.available_id(base_id, scope=scope, work_root=root)
            model = _payload_model_config(record_id, payload)
            if original is not None:
                from lamtools_core.config.operations import merge_model_update

                model = merge_model_update(original, model, payload)
            retain_managed_catalog_preference(model, original, payload.get("enabled"), root)
            selected = payload.get("is_default")
            path = store.write_managed(
                model, scope=scope, work_root=root, original=original,
                default_selection=selected if isinstance(selected, bool) and (original is not None or selected) else None,
            )
        except (OSError, ValueError) as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(name=request.name, payload={
            "path": str(path),
            "id": model.id,
            "model_record_id": model.id,
            "model_id": model.model_id,
            "scope": scope,
        })

    async def models_delete(request: OperationRequest) -> OperationResult:
        payload = request.payload if isinstance(request.payload, dict) else {}
        model_ref = str(payload.get("model_record_id") or payload.get("model_id") or "").strip()
        scope = str(payload.get("scope") or "").strip()
        if not model_ref:
            return OperationResult(name=request.name, status="error", payload={"error": "model_id is required"})
        root = str(payload.get("work_root") or payload.get("workRoot") or "").strip() or work_root
        store = _store()
        model = store.get_by_id(model_ref, work_root=None if scope == "global" else root)
        if model is None:
            return OperationResult(name=request.name, status="error", payload={"error": f"model not found: {model_ref}"})
        try:
            path, actual_scope = store.deletion_target(model, work_root=root, requested_scope=scope)
            path.unlink()
        except (OSError, ValueError) as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        store._cached_signature = None
        store._cached_models = None
        if actual_scope == "global" and store.get_by_id(model.id, work_root=None) is None:
            ModelGroupStore().remove_model_ids([model.id])
        return OperationResult(name=request.name, payload={"deleted": str(path)})

    async def models_set_default(request: OperationRequest) -> OperationResult:
        payload = request.payload if isinstance(request.payload, dict) else {}
        model_id = str(payload.get("model_id") or payload.get("model_record_id") or "").strip()
        if not model_id:
            return OperationResult(name=request.name, status="error", payload={"error": "model_id is required"})
        scope = str(payload.get("scope") or "global").strip()
        if scope not in ("project", "global"):
            return OperationResult(name=request.name, status="error", payload={"error": "scope must be 'project' or 'global'"})
        root = str(payload.get("work_root") or payload.get("workRoot") or "").strip() or work_root
        if scope == "project" and not root:
            return OperationResult(name=request.name, status="error", payload={"error": "work_root is required for project scope"})
        store = _store()
        model = store.get_by_id(model_id, work_root=root if scope == "project" else None)
        if model is None:
            return OperationResult(name=request.name, status="error", payload={"error": f"model not found: {model_id}"})
        try:
            path = store.set_default(model.id, scope=scope, work_root=root)
        except (OSError, ValueError) as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(name=request.name, payload={
            "path": str(path),
            "id": model.id,
            "model_record_id": model.id,
            "model_id": model.model_id,
            "scope": scope,
        })

    for name, handler in {
        "config.models.upsert": models_upsert,
        "config.models.delete": models_delete,
        "config.models.set_default": models_set_default,
    }.items():
        if not catalog.has(name):
            catalog.register(name, handler)


def _register_subagent_guide_operations(
    catalog: OperationCatalog,
    *,
    work_root: Path | str | None = None,
) -> None:
    from lamtools_core.config.subagent_prompt import (
        DEFAULT_SUBAGENT_GUIDE,
        guide_path_for_scope,
        load_subagent_guide,
        resolve_subagent_guide_path,
        write_subagent_guide,
    )

    async def subagent_guide_get(request: OperationRequest) -> OperationResult:
        return await asyncio.to_thread(_subagent_guide_get, request)

    def _subagent_guide_get(request: OperationRequest) -> OperationResult:
        # Payload may override the work root the server was started with.
        root = str(request.payload.get("work_root") or request.payload.get("workRoot") or "").strip()
        effective_root = root or str(work_root or "").strip() or None
        requested_scope = str(request.payload.get("scope") or "").strip().lower()
        if requested_scope == "project" and not effective_root:
            return OperationResult(
                name=request.name,
                status="error",
                payload={"error": "work_root is required to read a project-scoped guide"},
            )

        # When a specific scope is requested, read only that level's file
        # (used by the global Settings UI which must not touch project scope).
        if requested_scope in ("project", "global"):
            path = guide_path_for_scope(requested_scope, effective_root)
            if path.is_file():
                try:
                    content = path.read_text(encoding="utf-8")
                except OSError:
                    content = ""
                return OperationResult(
                    name=request.name,
                    payload={
                        "content": content,
                        "scope": requested_scope,
                        "resolved_path": str(path),
                        "is_builtin": False,
                    },
                )
            return OperationResult(
                name=request.name,
                payload={
                    "content": DEFAULT_SUBAGENT_GUIDE,
                    "scope": "builtin",
                    "resolved_path": "",
                    "is_builtin": True,
                },
            )

        # Default: merged read (project > global > builtin) for CLI / project settings.
        from lamtools_core.config.subagent_prompt import subagent_guide_dirs

        dirs = subagent_guide_dirs(effective_root)
        resolved = resolve_subagent_guide_path(effective_root)
        if resolved is None:
            scope = "builtin"
        elif effective_root and dirs and resolved == (dirs[0] / "guide.md"):
            scope = "project"
        else:
            scope = "global"
        content = load_subagent_guide(effective_root)
        return OperationResult(
            name=request.name,
            payload={
                "content": content,
                "scope": scope,
                "resolved_path": str(resolved) if resolved is not None else "",
                "is_builtin": resolved is None,
            },
        )

    async def subagent_guide_set(request: OperationRequest) -> OperationResult:
        content = str(request.payload.get("content") or "")
        scope = str(request.payload.get("scope") or "global").strip()
        if scope not in ("project", "global"):
            return OperationResult(
                name=request.name, status="error",
                payload={"error": "scope must be 'project' or 'global'"},
            )
        root = str(request.payload.get("work_root") or request.payload.get("workRoot") or "").strip()
        effective_root = root or str(work_root or "").strip() or None
        if scope == "project" and not effective_root:
            return OperationResult(
                name=request.name, status="error",
                payload={"error": "work_root is required to save a project-scoped guide"},
            )
        try:
            path = write_subagent_guide(content, scope=scope, work_root=effective_root)
        except OSError as exc:
            return OperationResult(
                name=request.name, status="error",
                payload={"error": f"failed to write guide: {exc}"},
            )
        return OperationResult(
            name=request.name,
            payload={"path": str(path), "scope": scope},
        )

    async def subagent_settings_get(request: OperationRequest) -> OperationResult:
        return await asyncio.to_thread(_subagent_settings_get, request)

    def _subagent_settings_get(request: OperationRequest) -> OperationResult:
        from lamtools_core.config.subagent_prompt import (
            DEFAULT_SUBAGENT_SETTINGS,
            DELEGATION_STRATEGY_KEY,
            ROLE_ASSIGNMENTS_KEY,
            load_effective_delegation_strategy,
            load_effective_role_assignments,
            load_global_delegation_strategy,
            load_local_subagent_settings,
            load_subagent_settings,
            normalize_delegation_strategy,
            resolve_subagent_settings_path,
            settings_path_for_scope,
        )

        root = str(request.payload.get("work_root") or request.payload.get("workRoot") or "").strip()
        effective_root = root or str(work_root or "").strip() or None
        requested_scope = str(request.payload.get("scope") or "").strip().lower()
        if requested_scope == "project" and not effective_root:
            return OperationResult(
                name=request.name,
                status="error",
                payload={"error": "work_root is required to read project-scoped settings"},
            )

        # When a specific scope is requested, read only that level's file
        if requested_scope in ("project", "global"):
            path = settings_path_for_scope(requested_scope, effective_root)
            local_settings = load_local_subagent_settings(
                requested_scope, effective_root
            )
            role_assignments_inherited = ROLE_ASSIGNMENTS_KEY not in local_settings
            delegation_strategy_inherited = (
                DELEGATION_STRATEGY_KEY not in local_settings
            )
            settings = {**DEFAULT_SUBAGENT_SETTINGS, **local_settings}
            # The scoped editor always receives local rows. An absent field is
            # represented as [] plus the inheritance marker, never as an
            # effective value that could be written back accidentally.
            settings[ROLE_ASSIGNMENTS_KEY] = local_settings.get(
                ROLE_ASSIGNMENTS_KEY, []
            )
            local_strategy: str | None = None
            if not delegation_strategy_inherited:
                try:
                    local_strategy = normalize_delegation_strategy(
                        local_settings[DELEGATION_STRATEGY_KEY]
                    )
                except ValueError:
                    local_strategy = None
            settings[DELEGATION_STRATEGY_KEY] = local_strategy
            return OperationResult(
                name=request.name,
                payload={
                    "settings": settings,
                    "effective_role_assignments": load_effective_role_assignments(
                        effective_root
                    ),
                    "role_assignments_inherited": role_assignments_inherited,
                    "effective_delegation_strategy": load_effective_delegation_strategy(
                        effective_root
                    ),
                    "global_delegation_strategy": load_global_delegation_strategy(),
                    "delegation_strategy_inherited": delegation_strategy_inherited,
                    "scope": requested_scope,
                    "resolved_path": str(path) if path.is_file() else "",
                    "is_builtin": not path.is_file(),
                },
            )

        # Default: merged read (project > global > builtin)
        resolved = resolve_subagent_settings_path(effective_root)
        settings = load_subagent_settings(effective_root)
        from lamtools_core.config.subagent_prompt import subagent_guide_dirs

        dirs = subagent_guide_dirs(effective_root)
        if resolved is None:
            scope = "builtin"
        elif effective_root and dirs and resolved == (dirs[0] / "settings.json"):
            scope = "project"
        else:
            scope = "global"
        return OperationResult(
            name=request.name,
            payload={
                "settings": settings,
                "effective_role_assignments": load_effective_role_assignments(
                    effective_root
                ),
                "role_assignments_inherited": False,
                "effective_delegation_strategy": load_effective_delegation_strategy(
                    effective_root
                ),
                "global_delegation_strategy": load_global_delegation_strategy(),
                "delegation_strategy_inherited": False,
                "scope": scope,
                "resolved_path": str(resolved) if resolved is not None else "",
                "is_builtin": resolved is None,
            },
        )

    async def subagent_settings_set(request: OperationRequest) -> OperationResult:
        from lamtools_core.config.subagent_prompt import (
            DELEGATION_STRATEGY_KEY,
            normalize_delegation_strategy,
            normalize_role_assignments,
            write_subagent_settings,
        )

        updates = (
            dict(request.payload["settings"])
            if isinstance(request.payload.get("settings"), dict)
            else {}
        )
        # Also accept top-level keys for convenience (e.g. {default_multimodal_model: "..."})
        for key in ("default_multimodal_model",):
            val = request.payload.get(key)
            if val is not None:
                updates[key] = str(val).strip()
        if DELEGATION_STRATEGY_KEY in request.payload:
            updates[DELEGATION_STRATEGY_KEY] = request.payload[
                DELEGATION_STRATEGY_KEY
            ]
        scope = str(request.payload.get("scope") or "global").strip()
        if scope not in ("project", "global"):
            return OperationResult(
                name=request.name, status="error",
                payload={"error": "scope must be 'project' or 'global'"},
            )
        root = str(request.payload.get("work_root") or request.payload.get("workRoot") or "").strip()
        effective_root = root or str(work_root or "").strip() or None
        if scope == "project" and not effective_root:
            return OperationResult(
                name=request.name, status="error",
                payload={"error": "work_root is required to save a project-scoped setting"},
            )
        if "role_assignments" in updates:
            try:
                updates["role_assignments"] = normalize_role_assignments(
                    updates["role_assignments"]
                )
            except ValueError as exc:
                return OperationResult(
                    name=request.name,
                    status="error",
                    payload={"error": str(exc)},
                )
        if DELEGATION_STRATEGY_KEY in updates and updates[DELEGATION_STRATEGY_KEY] is not None:
            try:
                updates[DELEGATION_STRATEGY_KEY] = normalize_delegation_strategy(
                    updates[DELEGATION_STRATEGY_KEY]
                )
            except ValueError as exc:
                return OperationResult(
                    name=request.name,
                    status="error",
                    payload={"error": str(exc)},
                )
        try:
            path = write_subagent_settings(updates, scope=scope, work_root=effective_root)
        except (OSError, ValueError) as exc:
            return OperationResult(
                name=request.name, status="error",
                payload={"error": f"failed to write settings: {exc}"},
            )
        return OperationResult(
            name=request.name,
            payload={"path": str(path), "scope": scope},
        )

    for name, handler in {
        "config.subagent.guide.get": subagent_guide_get,
        "config.subagent.guide.set": subagent_guide_set,
        "config.subagent.settings.get": subagent_settings_get,
        "config.subagent.settings.set": subagent_settings_set,
    }.items():
        if not catalog.has(name):
            catalog.register(name, handler)

    # ── Global AGENTS.md (additive instruction file, applies to all projects) ──
    async def agents_md_get(request: OperationRequest) -> OperationResult:
        del request
        from lamtools_core.config.agents_md import read_global_agents_md
        agents_md = await asyncio.to_thread(read_global_agents_md)
        return OperationResult(name="config.agents_md.get", payload={"agents_md": agents_md})

    async def agents_md_set(request: OperationRequest) -> OperationResult:
        content = str(request.payload.get("content") or "")
        from lamtools_core.config.agents_md import write_global_agents_md
        agents_md = write_global_agents_md(content)
        return OperationResult(name="config.agents_md.set", payload={"agents_md": agents_md})

    for name, handler in {
        "config.agents_md.get": agents_md_get,
        "config.agents_md.set": agents_md_set,
    }.items():
        if not catalog.has(name):
            catalog.register(name, handler)

    _register_memory_operations(catalog)
    _register_load_context_operations(catalog)


def _register_memory_operations(catalog: OperationCatalog) -> None:
    """memory.* — browse and edit the two-tier memory library.

    Memory is a directory of plain files per tier (``project`` and ``global``);
    ``INDEX.md`` is generated from the tree and is never editable here. The
    project tier resolves against the ``work_root`` supplied by the caller.
    """
    from lamtools_core import mem as memory
    from lamtools_core.library.notes import MarkdownVault

    relations_vault = MarkdownVault()

    # user:“记忆重视联结/易读摘要”+(在当前记忆范围复用笔记的双链解析，索引不改变原文)。
    def _connections(scope: str, root: str | None, path: str) -> dict[str, Any]:
        if not path.lower().endswith((".md", ".markdown")):
            return {}
        try:
            document = relations_vault.read(str(memory.memory_root(scope, root)), path)
        except (OSError, ValueError):
            return {}
        return {"links": document["links"], "backlinks": document["backlinks"]}

    def _work_root(request: OperationRequest) -> str:
        payload = request.payload if isinstance(request.payload, dict) else {}
        metadata = request.metadata if isinstance(request.metadata, dict) else {}
        value = (
            payload.get("work_root")
            or payload.get("workRoot")
            or metadata.get("work_root")
            or metadata.get("workRoot")
        )
        return str(value or "")

    def _payload(request: OperationRequest) -> dict[str, Any]:
        return request.payload if isinstance(request.payload, dict) else {}

    def _ok(name: str, **fields: Any) -> OperationResult:
        return OperationResult(name=name, payload=fields)

    def _error(name: str, exc: memory.MemoryError) -> OperationResult:
        return OperationResult(
            name=name,
            status="error",
            payload={"error": str(exc), "error_code": getattr(exc, "code", "memory_error")},
        )

    def _run(name: str, action: Callable[[], Any]) -> OperationResult:
        try:
            result = action()
        except memory.MemoryError as exc:
            return _error(name, exc)
        except ValueError as exc:
            # Bad numeric arguments (max_depth / occurrence) surface as a clean
            # error result instead of an unhandled exception.
            return OperationResult(
                name=name,
                status="error",
                payload={"error": str(exc), "error_code": "invalid_argument"},
            )
        except OSError as exc:
            return OperationResult(name=name, status="error", payload={"error": str(exc)})
        if isinstance(result, dict):
            return OperationResult(name=name, payload=result)
        return _ok(name, path=str(result))

    async def memory_tree(request: OperationRequest) -> OperationResult:
        args = _payload(request)
        scope = str(args.get("scope") or memory.SCOPE_PROJECT)
        root = _work_root(request)

        def action() -> dict[str, Any]:
            entries = memory.list_entries(
                scope,
                root or None,
                path=str(args.get("path") or ""),
                recursive=bool(args.get("recursive", True)),
                max_depth=int(args.get("max_depth") or 0),
            )
            return {
                "scope": memory.normalize_scope(scope),
                "root": str(memory.memory_root(scope, root or None)),
                "index": memory.refresh_index(scope, root or None),
                "entries": [entry.to_dict() for entry in entries],
            }

        return _run("memory.tree", action)

    async def memory_read(request: OperationRequest) -> OperationResult:
        args = _payload(request)
        scope = str(args.get("scope") or memory.SCOPE_PROJECT)
        root = _work_root(request)
        path = str(args.get("path") or "")
        def action() -> dict[str, Any]:
            payload = {"path": path, "content": memory.read_memory(scope, root or None, path)}
            if args.get("include_links") is True:
                payload.update(_connections(scope, root or None, path))
            return payload

        # Even a plain note read can wait on remote or sleeping storage.
        return await asyncio.to_thread(_run, "memory.read", action)

    async def memory_write(request: OperationRequest) -> OperationResult:
        args = _payload(request)
        scope = str(args.get("scope") or memory.SCOPE_PROJECT)
        root = _work_root(request)
        path = str(args.get("path") or "")
        content = str(args.get("content") or "")
        return _run(
            "memory.write",
            lambda: memory.write_memory(scope, root or None, path, content).to_dict(),
        )

    async def memory_append(request: OperationRequest) -> OperationResult:
        args = _payload(request)
        scope = str(args.get("scope") or memory.SCOPE_PROJECT)
        root = _work_root(request)
        path = str(args.get("path") or "")
        content = str(args.get("content") or "")
        return _run(
            "memory.append",
            lambda: memory.append_memory(scope, root or None, path, content).to_dict(),
        )

    async def memory_edit(request: OperationRequest) -> OperationResult:
        args = _payload(request)
        scope = str(args.get("scope") or memory.SCOPE_PROJECT)
        root = _work_root(request)
        path = str(args.get("path") or "")
        old_string = str(args.get("old_string") or "")
        new_string = str(args.get("new_string") or "")

        def action() -> dict[str, Any]:
            raw_occurrence = args.get("occurrence")
            occurrence = int(raw_occurrence) if raw_occurrence else None
            return memory.edit_memory(
                scope, root or None, path, old_string, new_string, occurrence=occurrence
            ).to_dict()

        return _run("memory.edit", action)

    async def memory_delete(request: OperationRequest) -> OperationResult:
        args = _payload(request)
        scope = str(args.get("scope") or memory.SCOPE_PROJECT)
        root = _work_root(request)
        path = str(args.get("path") or "")

        def action() -> dict[str, Any]:
            from lamtools_core.mem import dreaming as memory_dreaming

            # user:“用户要求忘记…不被自动整理机制重新恢复”+(界面删除同样记墓碑)。
            title = ""
            try:
                first = memory.read_memory(scope, root or None, path).strip().splitlines()
                title = first[0][:120] if first else ""
            except (memory.MemoryError, IndexError):
                title = ""
            deleted = memory.delete_memory(scope, root or None, path)
            try:
                memory_dreaming.record_forgotten(scope, root or None, deleted, title=title)
            except Exception:  # noqa: BLE001 - a tombstone must not fail a delete
                pass
            return {"path": deleted}

        return _run("memory.delete", action)

    async def memory_rename(request: OperationRequest) -> OperationResult:
        args = _payload(request)
        scope = str(args.get("scope") or memory.SCOPE_PROJECT)
        root = _work_root(request)
        path = str(args.get("path") or "")
        new_path = str(args.get("new_path") or "")
        return _run(
            "memory.rename",
            lambda: {"path": memory.rename_memory(scope, root or None, path, new_path)},
        )

    async def memory_mkdir(request: OperationRequest) -> OperationResult:
        args = _payload(request)
        scope = str(args.get("scope") or memory.SCOPE_PROJECT)
        root = _work_root(request)
        path = str(args.get("path") or "")
        return _run("memory.mkdir", lambda: {"path": memory.make_directory(scope, root or None, path)})

    async def memory_reveal(request: OperationRequest) -> OperationResult:
        args = _payload(request)
        scope = str(args.get("scope") or memory.SCOPE_PROJECT)
        root = _work_root(request)
        return _run(
            "memory.reveal",
            lambda: {"path": memory.reveal_memory(scope, root or None)},
        )

    async def memory_projects(request: OperationRequest) -> OperationResult:
        """Which of the caller's candidate projects already hold memory.

        The project list itself belongs to the caller (its project store); this
        only filters candidates by on-disk project-tier content — no directory
        is created and no index is refreshed, so probing is side-effect free.
        """
        args = _payload(request)
        candidates = args.get("projects")
        if not isinstance(candidates, list):
            return _error(
                "memory.projects",
                memory.MemoryPathError("'projects' must be a list of {id, name, work_root}"),
            )

        def action() -> dict[str, Any]:
            kept: list[dict[str, str]] = []
            for candidate in candidates:
                if not isinstance(candidate, dict):
                    continue
                work_root = str(candidate.get("work_root") or candidate.get("workRoot") or "")
                if not work_root or not memory.has_content(memory.SCOPE_PROJECT, work_root):
                    continue
                kept.append({
                    "id": str(candidate.get("id") or ""),
                    "name": str(candidate.get("name") or ""),
                    "work_root": work_root,
                })
            return {"projects": kept}

        return await asyncio.to_thread(_run, "memory.projects", action)

    async def memory_core_get(request: OperationRequest) -> OperationResult:
        """memory.core.get — the L1 cognition document of one tier.

        user:“用户应能够查看当前 memory.md / 查看最近一次自动整理时间”+(编辑、版本
        与整理状态一次取回，记忆页不必再拆成三个请求)。
        """
        from lamtools_core.mem import dreaming as memory_dreaming

        args = _payload(request)
        scope = str(args.get("scope") or memory.SCOPE_PROJECT)
        root = _work_root(request) or None

        def action() -> dict[str, Any]:
            normalized = memory.normalize_scope(scope)
            document_root = root if normalized == memory.SCOPE_PROJECT else None
            payload = {
                "scope": normalized,
                "path": str(memory.core_file_path(normalized, document_root)),
                "content": memory.read_core_document(normalized, document_root),
                "versions": memory.list_core_versions(normalized, document_root),
                "dream": memory_dreaming.dream_status(normalized, document_root),
            }
            if args.get("include_links") is True and payload["content"]:
                payload.update(_connections(normalized, document_root, memory.CORE_FILENAME))
            return payload

        return await asyncio.to_thread(_run, "memory.core.get", action)

    async def memory_core_set(request: OperationRequest) -> OperationResult:
        args = _payload(request)
        scope = str(args.get("scope") or memory.SCOPE_PROJECT)
        root = _work_root(request) or None
        content = str(args.get("content") or "")
        return _run(
            "memory.core.set",
            lambda: {
                "path": memory.write_core_document(scope, root, content).path,
                "scope": memory.normalize_scope(scope),
            },
        )

    async def memory_core_clear(request: OperationRequest) -> OperationResult:
        args = _payload(request)
        scope = str(args.get("scope") or memory.SCOPE_PROJECT)
        root = _work_root(request) or None
        return _run(
            "memory.core.clear",
            lambda: {"path": memory.clear_core_document(scope, root)},
        )

    async def memory_core_versions(request: OperationRequest) -> OperationResult:
        args = _payload(request)
        scope = str(args.get("scope") or memory.SCOPE_PROJECT)
        root = _work_root(request) or None
        return await asyncio.to_thread(
            _run,
            "memory.core.versions",
            lambda: {
                "scope": memory.normalize_scope(scope),
                "versions": memory.list_core_versions(scope, root),
            },
        )

    async def memory_core_restore(request: OperationRequest) -> OperationResult:
        args = _payload(request)
        scope = str(args.get("scope") or memory.SCOPE_PROJECT)
        root = _work_root(request) or None
        version = str(args.get("version") or "")
        return _run(
            "memory.core.restore",
            lambda: {
                "path": memory.restore_core_version(scope, root, version).path,
                "version": version,
            },
        )

    async def memory_dream_status(request: OperationRequest) -> OperationResult:
        from lamtools_core.mem import dreaming as memory_dreaming
        from lamtools_core.mem import settings as memory_settings

        root = _work_root(request) or None

        def action() -> dict[str, Any]:
            return {
                "enabled": memory_settings.memory_enabled(),
                "global": memory_dreaming.dream_status(memory.SCOPE_GLOBAL, None),
                "project": (
                    memory_dreaming.dream_status(memory.SCOPE_PROJECT, root)
                    if root
                    else None
                ),
            }

        return await asyncio.to_thread(_run, "memory.dream.status", action)

    async def memory_dream_run(request: OperationRequest) -> OperationResult:
        """memory.dream.run — "整理记忆" now; the pass itself stays in the background."""
        from lamtools_core.mem import dreaming as memory_dreaming
        from lamtools_core.mem import settings as memory_settings

        root = _work_root(request)
        if not memory_settings.memory_enabled():
            return OperationResult(
                name=request.name,
                payload={"accepted": False, "reason": "disabled"},
            )
        accepted = memory_dreaming.request_dream(root)
        return OperationResult(
            name=request.name,
            payload={
                "accepted": accepted,
                "reason": "" if accepted else "supervisor_unavailable",
            },
        )

    for name, handler in {
        "memory.core.clear": memory_core_clear,
        "memory.core.get": memory_core_get,
        "memory.core.restore": memory_core_restore,
        "memory.core.set": memory_core_set,
        "memory.core.versions": memory_core_versions,
        "memory.dream.run": memory_dream_run,
        "memory.dream.status": memory_dream_status,
        "memory.reveal": memory_reveal,
        "memory.projects": memory_projects,
        "memory.tree": memory_tree,
        "memory.read": memory_read,
        "memory.write": memory_write,
        "memory.append": memory_append,
        "memory.edit": memory_edit,
        "memory.delete": memory_delete,
        "memory.rename": memory_rename,
        "memory.mkdir": memory_mkdir,
    }.items():
        if not catalog.has(name):
            catalog.register(name, handler)


def _register_load_context_operations(catalog: OperationCatalog) -> None:
    """config.load_context.get/set — read & write the global load_context.jsonc.

    The file lives in the unified config directory and stacks on top of each
    workspace's own load_context.jsonc (global additions + workspace additions;
    exceptions from either tier apply).
    """
    from lamtools_core.app.project_context import ContextConfig
    from lamtools_core.config.root import atomic_write_text, core_config_file

    def _payload(config: ContextConfig | None) -> dict[str, object]:
        return {
            "addition": [dict(item) for item in config.addition] if config is not None else [],
            "except": list(config.except_files) if config is not None else [],
        }

    async def load_context_get(request: OperationRequest) -> OperationResult:
        path = core_config_file("load_context.jsonc")
        try:
            config = ContextConfig.from_file(path, strict=True)
        except ValueError as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc), "exists": True})
        return OperationResult(name="config.load_context.get", payload={
            **_payload(config),
            "exists": config is not None,
        })

    async def load_context_set(request: OperationRequest) -> OperationResult:
        raw = request.payload if isinstance(request.payload, dict) else {}
        addition_raw = raw.get("addition")
        except_raw = raw.get("except")
        if not isinstance(addition_raw, list) or not isinstance(except_raw, list):
            return OperationResult(
                name=request.name,
                status="error",
                payload={"error": "addition (list) and except (list) are required"},
            )
        try:
            config = ContextConfig.from_payload(raw)
        except ValueError as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        path = core_config_file("load_context.jsonc")
        body = _payload(config)
        from lamtools_core.config.defaults import DEFAULT_LOAD_CONTEXT_JSONC

        header = DEFAULT_LOAD_CONTEXT_JSONC.split("{", 1)[0] if "{" in DEFAULT_LOAD_CONTEXT_JSONC else ""
        try:
            import json as _json
            atomic_write_text(path, header + _json.dumps(body, ensure_ascii=False, indent=2) + "\n")
        except OSError as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(name="config.load_context.set", payload={**body, "exists": True})

    for name, handler in {
        "config.load_context.get": load_context_get,
        "config.load_context.set": load_context_set,
    }.items():
        if not catalog.has(name):
            catalog.register(name, handler)


def _register_missing_operations(target: OperationCatalog, source: OperationCatalog) -> None:
    for operation_name in source.list():
        if target.has(operation_name):
            continue

        async def execute(
            request: OperationRequest,
            name: str = operation_name,
        ) -> OperationResult:
            return await source.execute(name, request.payload, metadata=request.metadata)

        target.register(operation_name, execute)


def _list_llm_provider_configs() -> list[dict[str, Any]]:
    """List providers from the jsonc provider store (api keys masked)."""
    providers = ProviderStore().list_sync()
    return [
        {
            "id": provider.id,
            "name": provider.name,
            "api_type": provider.api_type,
            "base_url": provider.base_url,
            "api_key": mask_api_key(provider.api_key),
            "has_api_key": bool(provider.api_key),
            # (启动与刷新返回同一免填标记，防止首次引导反复弹出。)
            **({"key_optional": True} if is_local(provider.base_url, provider.extra) else {}),
            **({"catalog_provider_id": MANAGED_PROVIDER_ID} if managed_identity(provider.base_url, provider.extra) else {}),
            "is_default": provider.is_default,
            "extra": dict(provider.extra),
        }
        for provider in providers
    ]


def create_default_core_agent_http_app(
    *,
    access_policy: CoreApiAccessPolicy | None = None,
    frontend_dir: Path | str | None = None,
    crossdesk_pairing: CrossDeskPairingAuthority | None = None,
) -> FastAPI:
    # No built-in "default-model" anymore: empty model_id means "unconfigured",
    # and the app boots with a placeholder until the user sets up a model.
    model_id = os.environ.get("LAMTOOLS_CORE_MODEL_ID") or ""
    core_db = os.environ.get("LAMTOOLS_CORE_DB") or None
    data_dir = os.environ.get("LAMTOOLS_CORE_DATA_DIR") or None
    work_root = os.environ.get("LAMTOOLS_CORE_WORK_ROOT") or None
    return create_core_agent_http_app(
        access_policy=access_policy,
        frontend_dir=frontend_dir,
        crossdesk_pairing=crossdesk_pairing,
        model_id=model_id,
        core_db=core_db,
        data_dir=data_dir,
        work_root=work_root,
        thinking_enabled=_env_bool("LAMTOOLS_CORE_THINKING_ENABLED", default=True),
        thinking_budget=_env_int("LAMTOOLS_CORE_THINKING_BUDGET", default=10000),
        max_tokens=_env_int("LAMTOOLS_CORE_MAX_TOKENS", default=0) or None,
        temperature=_env_float("LAMTOOLS_CORE_TEMPERATURE", default=0.2),
    )


def _env_bool(name: str, *, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() not in {"0", "false", "no", "off"}


def _env_int(name: str, *, default: int) -> int:
    value = os.environ.get(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _env_float(name: str, *, default: float) -> float:
    value = os.environ.get(name)
    if value is None:
        return default
    try:
        return float(value)
    except ValueError:
        return default


__all__ = [
    "CoreConfigRoutingLLMClient",
    "create_core_agent_http_app",
    "create_default_core_agent_http_app",
]
