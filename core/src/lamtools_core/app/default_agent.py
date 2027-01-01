"""Default Core Agent assembly."""

from __future__ import annotations

import asyncio
import inspect
import logging
import time as time_module
from collections.abc import Awaitable, Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from typing import Any

_logger = logging.getLogger(__name__)

from lamtools_core.runtime.arrange_history import turn_snapshot_fields
from lamtools_core.event import CollectingEventSink, CoreEvent, EventSink, RunItemEvent
from lamtools_core.llm import ChatMessage, reasoning_level_from_legacy
from lamtools_core.config.model_store import resolve_model_capability
from lamtools_core.composer_commands import (
    build_composer_command_catalog,
    default_core_resource_roots,
    normalize_command_name,
)
from lamtools_core.checkpoint import CoreCheckpointCoordinator, register_checkpoint_operations
from lamtools_core.member import MemberKit, PromptFragment, StaticMemberKit
from lamtools_core.kernel.loop import CoreLoopKernel
from lamtools_core.kernel.policy import LoopPolicy
from lamtools_core.llm import LLMClient
from lamtools_core.runtime import (
    CompletionGate,
    InMemoryRuntimeStateStore,
    RuntimeApprovalStore,
    RuntimeStateConflictError,
    RuntimeStateStore,
    RuntimeTaskRegistry,
    RuntimeTurnInput,
    default_runtime_task_registry,
)
from lamtools_core.runtime.goal import GoalManager
from lamtools_core.runtime.arrange import ArrangeManager
from lamtools_core.skills import SkillRegistry, SkillStateStore
from lamtools_core.skill_runtime import create_skill_runtime
from lamtools_core.session import InMemorySessionStore, SessionStore
from lamtools_core.snapshot import InMemorySnapshotStore, SnapshotStore
from lamtools_core.tool import ToolSpec

from .base_agent import (
    apply_tool_goal_activation,
    assemble_core_agent_plugins,
    stamp_tool_runtime_identity,
    build_core_plugin_operation_catalog,
    CoreBaseAgentConfig,
    CoreBaseAgentKit,
    DEFAULT_CORE_INSTRUCTIONS,
    core_events_to_run_items,
    core_events_to_snapshot,
)
from .command_execution import CommandActionHandler, compact_runtime_history, execute_command_action
from .composer_state import overlay_composer_controls
from .session_architecture import is_protagonist_session
from .approval_resolution import ApprovalDecisionAlreadyCommitted, ApprovalResolutionLifecycle, CommitReceipt
from .agent_app import AgentApp, AgentSpec, ModelProvider, ModelTurnOutput, TurnInput
from .event_store import AppEventEnvelope, CORE_RUN_ITEM_METHOD, SqlAlchemyAppEventStore
from .live_approval import normalize_approval_request
from .operation_catalog import OperationCatalog, OperationRequest, OperationResult
from .persistence_host import AppPersistenceHost
from .snapshot_store import SqlAlchemyThreadSnapshotStore
from .runtime_permissions import (
    overlay_runtime_permissions,
    permissions_from_snapshot,
    resolve_permission_preset,
    resolve_session_permissions,
    runtime_snapshot as build_runtime_snapshot,
)


def _runtime_metadata(metadata: Any) -> dict[str, Any]:
    """Operation metadata that may travel into a runtime turn input.

    The app layer passes live callbacks through operation metadata (for example
    ``approval_decision_durable``, which hands the continuation a way to claim
    the next run). Those callbacks must never reach the turn metadata: it is
    merged into the runtime state and serialized by plugin hooks and providers,
    and a function there fails the whole run with "Object of type function is
    not JSON serializable" before the first model call (2026-10-14).
    """
    if not isinstance(metadata, dict):
        return {}
    return {
        key: value
        for key, value in metadata.items()
        if not callable(value) and not str(key).startswith("_")
    }


@dataclass(frozen=True)
class CoreAgentSpec:
    id: str = "core-agent"
    member_id: str = "core"
    name: str = "Core Agent"
    instructions: str = DEFAULT_CORE_INSTRUCTIONS
    default_model: str = ""
    prompt_fragments: list[PromptFragment] = field(default_factory=list)
    tool_specs: list[ToolSpec] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CoreAgentPaths:
    data_dir: Path | str
    work_root: Path | str

    def __post_init__(self) -> None:
        object.__setattr__(self, "data_dir", Path(self.data_dir))
        object.__setattr__(self, "work_root", Path(self.work_root))


ModelProviderCallable = Callable[[Any], ModelTurnOutput | Awaitable[ModelTurnOutput]]


@dataclass(frozen=True)
class CoreAgentRuntimeOptions:
    model_id: str
    reasoning_level: str = ""
    thinking_enabled: bool | None = None
    thinking_budget: int | None = None
    reasoning_effort: str = ""
    shallow_thinking_enabled: bool = False
    context_window_tokens: int | None = None
    max_tokens: int | None = None
    temperature: float = 0.2
    compact_trigger_tokens: int | None = None
    compact_limit_tokens: int | None = None
    capability: str = ""


_RUNTIME_OPTION_KEYS: tuple[str, ...] = (
    "model_id",
    "reasoning_level",
    "thinking_enabled",
    "thinking_budget",
    "reasoning_effort",
    "shallow_thinking_enabled",
    "context_window_tokens",
    "max_tokens",
    "temperature",
    "compact_trigger_tokens",
    "compact_limit_tokens",
)


def create_kernel(
    kit: Any,
    llm_client: LLMClient,
    state_store: RuntimeStateStore,
    event_sink: EventSink,
    *,
    hook_engine: Any | None = None,
    checkpoint_coordinator: Any | None = None,
    completion_gate: CompletionGate | None = None,
    model_timeout_seconds: float | None = None,
    model_retries: int | None = None,
    retry_policy: Any | None = None,
    persist_steps: bool = False,
    context_window_tokens: int | None = None,
    compact_trigger_tokens: int | None = None,
    compact_limit_tokens: int | None = None,
    compact_retained_steps: int | None = None,
    parallel_tool_names: tuple[str, ...] = ("sub_agent",),
    cancel_event_source: "asyncio.Event | None" = None,
    pause_event_source: "asyncio.Event | None" = None,
    model_context_sink: Callable[[Any, Any], Awaitable[None] | None] | None = None,
    **extra_policy_kwargs: Any,
) -> CoreLoopKernel:
    """Create a CoreLoopKernel with sensible production defaults.

    Centralizes LoopPolicy construction so every kernel-assembly site
    (turn_start, sub-agent handoff, approval continuation) applies the same
    policy knobs. Kit config differs per site and is passed in pre-built.

    ``cancel_event_source`` is the ``RuntimeTaskRegistry`` cancel event for
    the owning thread; when set, the kernel can abort a blocked streaming
    model call cooperatively (see ``CoreLoopKernel._is_external_cancelled``).
    ``pause_event_source`` is that registry's pause event, which ends the run
    in the resumable ``paused`` state instead of the terminal ``cancelled``
    one. Pass None for kernels that answer to no external Stop.

    Retry knobs default to ``{config_dir}/model_retry.jsonc``
    (``config.retry_store.load_model_retry_config``); explicitly passed
    arguments take precedence over the config file, which in turn overrides
    the ``LoopPolicy``/``RetryPolicy`` dataclass defaults.
    """
    from lamtools_core.config.retry_store import (
        load_model_retry_config,
        loop_policy_overrides,
        retry_policy_from_config,
    )

    config = load_model_retry_config()
    policy_kwargs: dict[str, Any] = {**loop_policy_overrides(config)}
    if model_timeout_seconds is not None:
        policy_kwargs["model_timeout_seconds"] = model_timeout_seconds
    policy_kwargs["parallel_tool_names"] = parallel_tool_names
    if model_retries is not None:
        policy_kwargs["model_retries"] = model_retries
    if persist_steps:
        policy_kwargs["persist_steps"] = persist_steps
    if context_window_tokens is not None:
        policy_kwargs["context_window_tokens"] = context_window_tokens
    if compact_trigger_tokens is not None:
        policy_kwargs["compact_trigger_tokens"] = compact_trigger_tokens
    if compact_limit_tokens is not None:
        policy_kwargs["compact_limit_tokens"] = compact_limit_tokens
    if compact_retained_steps is not None:
        policy_kwargs["compact_retained_steps"] = compact_retained_steps
    policy_kwargs.update(extra_policy_kwargs)
    if retry_policy is None:
        retry_policy = retry_policy_from_config(config)
    return CoreLoopKernel(
        kit=kit,
        llm_client=llm_client,
        state_store=state_store,
        event_sink=event_sink,
        policy=LoopPolicy(**policy_kwargs),
        retry_policy=retry_policy,
        hook_engine=hook_engine,
        checkpoint_coordinator=checkpoint_coordinator,
        completion_gate=completion_gate,
        cancel_event_source=cancel_event_source,
        pause_event_source=pause_event_source,
        model_context_sink=model_context_sink,
    )


def _question_answers_from_message(message: str, group: dict[str, Any]) -> dict[str, str]:
    """Read ``Q<n> <title>：<answer>`` lines back onto the group's questions."""
    import re as _re

    questions = group.get("questions") if isinstance(group.get("questions"), list) else []
    answers: dict[str, str] = {}
    for line in str(message or "").splitlines():
        match = _re.match(r"^\s*Q(\d+)\s*(.*?)[：:](.*)$", line)
        if not match:
            continue
        index = int(match.group(1)) - 1
        answer = match.group(3).strip()
        if index < 0 or index >= len(questions) or not answer:
            continue
        question = questions[index]
        if isinstance(question, dict) and question.get("id"):
            answers[str(question["id"])] = answer
    return answers


def create_core_agent_operations(
    *,
    spec: CoreAgentSpec | None = None,
    member_kit: MemberKit | None = None,
    paths: CoreAgentPaths,
    model_provider: ModelProvider | ModelProviderCallable,
    plugin_roots: list[Path | str] | None = None,
    session_store: SessionStore | None = None,
    snapshot_store: SnapshotStore | None = None,
    db_session_factory: Callable[[], Any] | None = None,
    app_event_store: SqlAlchemyAppEventStore | None = None,
    thread_snapshot_store: SqlAlchemyThreadSnapshotStore | None = None,
    app_event_hub: Any | None = None,
    write_coordinator: Any | None = None,
    command_core_roots: list[Path | str] | None = None,
    command_member_roots: list[Path | str] | None = None,
    command_action_handlers: Mapping[str, CommandActionHandler] | None = None,
    runtime_state_store: RuntimeStateStore | None = None,
    runtime_task_registry: RuntimeTaskRegistry | None = None,
    goal_manager: GoalManager | None = None,
    arrange_manager: ArrangeManager | None = None,
    start_plugin_lifecycle: bool = False,
    enable_turn_checkpoints: bool = False,
    attachment_service: Any | None = None,
    model_display_resolver: Callable[[str], str] | None = None,
    model_context_sink: Callable[[Any, Any], Awaitable[None] | None] | None = None,
    restore_fallback_workspace: Callable[[Path], None] | None = None,
) -> OperationCatalog:
    spec = spec or CoreAgentSpec()

    def _model_display(model_id: str) -> str:
        if not model_id or model_display_resolver is None:
            return ""
        return model_display_resolver(model_id)
    runtime_state_store = runtime_state_store or InMemoryRuntimeStateStore()
    runtime_task_registry = runtime_task_registry or default_runtime_task_registry()
    session_store = session_store or InMemorySessionStore()
    from lamtools_core.plugin_system.persistent_program import runtime_for
    persistent_programs = runtime_for(session_store)
    kit = member_kit or StaticMemberKit(
        id=spec.member_id,
        display_name=spec.name,
        prompts=spec.prompt_fragments,
        tools=spec.tool_specs,
    )
    app = AgentApp(
        spec=AgentSpec(
            id=spec.id,
            name=spec.name,
            instructions=spec.instructions,
            default_model=spec.default_model,
            tools=spec.tool_specs,
            metadata={
                **spec.metadata,
                "data_dir": str(paths.data_dir),
                "work_root": str(paths.work_root),
            },
        ),
        kit=kit,
        model_provider=model_provider,
        session_store=session_store,
        snapshot_store=snapshot_store or InMemorySnapshotStore(),
    )
    catalog = OperationCatalog()
    artifact_store = None
    if db_session_factory is not None:
        from lamtools_core.artifact import ArtifactStore

        artifact_store = ArtifactStore(
            db_session_factory,  # type: ignore[arg-type]
            write_coordinator,
        )
    resolved_command_core_roots = [
        Path(item) for item in (command_core_roots or default_core_resource_roots())
    ]
    resolved_command_member_roots = [Path(item) for item in (command_member_roots or [])]
    command_skill_state_store = SkillStateStore(Path(paths.data_dir) / "skill_state.json")

    def checkpoint_coordinator(work_root: Path | str) -> CoreCheckpointCoordinator | None:
        if db_session_factory is None or not enable_turn_checkpoints:
            return None
        return CoreCheckpointCoordinator(
            work_root=work_root,
            session_factory=db_session_factory,  # type: ignore[arg-type]
        )

    # user:“排查并修复 Sunday 在长会话中，随着使用次数、历史消息和工具调用记录不断
    # 增加，用户发送新消息越来越慢的问题”+(发送前每条消息都重新装配一遍插件层再建
    # 技能注册表，实测 115ms/次，与会话长短无关却吃掉发送确认时间的一半)。
    # 技能注册表自己按文件签名失效（SKILL.md 改了照旧生效），所以只需要把装配结果
    # 缓存起来，插件账本变化时重建即可，不必每条消息重扫一遍插件目录。
    _skill_registry_cache: dict[str, object] = {"key": None, "registry": None}

    def _plugin_state_signature() -> tuple[object, ...]:
        """Cheap signature of everything that changes the registry's roots."""
        ledger = Path(paths.data_dir) / "plugin-system.jsonc"
        try:
            stat = ledger.stat()
            stamp: tuple[int, int] = (int(stat.st_mtime_ns), int(stat.st_size))
        except OSError:
            stamp = (0, 0)
        return (
            str(Path(paths.work_root)),
            tuple(str(item) for item in plugin_roots or ()),
            tuple(str(item) for item in resolved_command_member_roots),
            stamp,
        )

    def command_skill_registry() -> SkillRegistry:
        signature = _plugin_state_signature()
        cached = _skill_registry_cache["registry"]
        if cached is not None and _skill_registry_cache["key"] == signature:
            return cached  # type: ignore[return-value]
        plugin_assembly = assemble_core_agent_plugins(
            data_dir=paths.data_dir,
            work_root=paths.work_root,
            plugin_roots=plugin_roots,
            context=plugin_context,
            plugin_runtimes=getattr(plugin_operations, "plugin_runtimes", []),
        )
        registry = create_skill_runtime(
            plugin_skill_roots=[
                *resolved_command_member_roots,
                *plugin_assembly.get("skill_roots", []),
            ],
            plugin_skill_modes=plugin_assembly.get("skill_modes") or {},
            runtime_skills=_plugin_skill_provider(plugin_assembly),
            builtin_skill_roots=resolved_command_core_roots,
        ).registry
        _skill_registry_cache["key"] = signature
        _skill_registry_cache["registry"] = registry
        return registry

    def command_plugin_manifest_inputs() -> tuple[list[Any], list[Any], tuple[Any, ...]]:
        # Inspect live ownership only on the event loop. The returned manifests
        # are read-only declarations for this request, not a cache across calls.
        host = getattr(plugin_operations, "plugin_system_host", None)
        if host is None:
            return [], [], ()
        from lamtools_core.plugin_system import plugin_backend_available

        handles = getattr(plugin_operations, "plugin_runtimes", [])
        legacy = [plugin for plugin in host.discover() if plugin_backend_available(plugin, handles)]
        v2_host = getattr(catalog, "plugin_system_host", None)
        if v2_host is None:
            return legacy, [], ()
        manager = getattr(v2_host, "backend_manager", None)
        generation = tuple(sorted(getattr(manager, "generation", {}).items()))
        return legacy, v2_host.runtime_manifests(), generation

    async def read_composer_commands(work_root: str | Path):
        from lamtools_core.plugin_system.commands import composer_plugin_handles_from_manifests

        # Keep service registration (on a cold registry) on the owner loop.
        # Only capability declaration parsing and catalog file reads run on a
        # worker; live plugin command merging happens after the worker returns.
        for _ in range(2):
            registry = command_skill_registry()
            legacy, v2_manifests, generation = command_plugin_manifest_inputs()

            def build():
                return build_composer_command_catalog(
                    core_roots=resolved_command_core_roots,
                    member_roots=resolved_command_member_roots,
                    work_root=work_root,
                    skill_registry=registry,
                    skill_state_store=command_skill_state_store,
                    plugin_manifests=[*legacy, *composer_plugin_handles_from_manifests(v2_manifests)],
                )

            commands = await asyncio.to_thread(build)
            # A plugin can be disabled, reloaded or replaced while we parse.
            # Re-check the live snapshot before serving or executing commands;
            # never dispatch a stale effect-only or operation definition.
            if command_plugin_manifest_inputs() == (legacy, v2_manifests, generation):
                return commands
        raise RuntimeError("Plugin commands changed while reading the catalog; retry")

    # The live input hooks and command.catalog must resolve skills from the
    # same roots.  Keep the factory on the operation catalog as a small seam
    # for the HTTP/Tauri live host; the operation catalog remains the owner of
    # command registration and execution.
    catalog.command_skill_registry_factory = command_skill_registry
    catalog.command_skill_state_store_factory = lambda: command_skill_state_store

    def attachment_resolver(session_id: str, capability: str):
        # user:“比如图片，可以直传”+(普通、恢复和运行中追加都按实际会话与模型解析。)
        from lamtools_core.attachment.service import build_attachment_user_content
        return partial(build_attachment_user_content, session_id=session_id,
                       attachment_service=attachment_service, capability=capability)

    async def _close_question_groups_for_user_message(
        *, thread_id: str, origin: str, is_continuation: bool,
        answers: dict[str, Any] | None = None, message: str = "",
    ) -> None:
        """user:“普通聊天输入…当前会话所有未处理问题统一转为 done”+(新消息是最高
        优先级的提问终止方式：先把仍打开的提问组收束，再照常开启这一轮。组记录
        保留在原位置，卡片仍可追加回答。)
        """
        if runtime_state_store is None or not thread_id:
            return
        if is_continuation or origin in {"member_wake", "turn_resume"}:
            return
        state = await runtime_state_store.get(thread_id)
        if state is None or not isinstance(state.metadata, dict):
            return
        groups = state.metadata.get("question_groups")
        if not isinstance(groups, list) or not groups:
            return
        from .live.question_groups import close_pending_question_groups

        # user:“已确认但尚未提交的回答应与该消息一并携带”+(输入栏回答没有结构化
        # 参数，按界面拼出的 `Q<n> <题目>：<回答>` 行回填题级状态；组在同一次
        # 落库里关闭。关闭动作与「跳过」共用一处实现，只靠 closed_reason 区分。)
        resolved: dict[str, Any] = dict(answers) if isinstance(answers, dict) else {}
        if not resolved and message:
            for group in groups:
                if not isinstance(group, dict):
                    continue
                parsed = _question_answers_from_message(message, group)
                if isinstance(parsed, dict):
                    resolved[str(group.get("group_id") or "")] = parsed
        closed_groups: list[dict[str, Any]] = []
        closed = close_pending_question_groups(
            state,
            reason="user_message",
            answers=resolved or None,
            closed_out=closed_groups,
        )
        if closed:
            await runtime_state_store.save(state)
            # user:“根据模型的回复它确实收到了我的回答”+(关闭必须成为可投影的事实：
            # 同一 run_id + call_id 再发一次 question 事件，投影就会更新原来那张卡，
            # 而不是让它在刷新后退回"待回答"。)
            for group in closed_groups:
                # 关闭事实走这一处既有的"落库 + 广播"通道：投影从事件存储读到它，
                # 才能把原卡从 waiting 改成已完成并带上答案。
                await _persist_core_event_live(
                    CoreEvent(
                        name="runtime.question_group",
                        category="decision",
                        payload={
                            "group_id": str(group.get("group_id") or ""),
                            "call_id": str(group.get("call_id") or ""),
                            "run_id": str(group.get("run_id") or ""),
                            "questions": list(group.get("questions") or []),
                            "status": "done",
                            "closed_reason": str(group.get("closed_reason") or ""),
                            "asked_at_ms": int(group.get("asked_at_ms") or 0),
                        },
                        session_id=thread_id,
                        run_id=str(group.get("run_id") or state.run_id or ""),
                        tags=["question"],
                    ),
                    thread_id=thread_id,
                    db_session_factory=db_session_factory,
                    app_event_store=app_event_store,
                    thread_snapshot_store=thread_snapshot_store,
                    app_event_hub=app_event_hub,
                    write_coordinator=write_coordinator,
                )

    async def finish_turn_events(events, *, thread_id: str, work_root: Path, publish_resumed: bool = False):
        """One terminal event-to-storage boundary for both runtime entry points."""
        run_items = core_events_to_run_items(events, thread_id=thread_id)
        publication = {"app_event_hub": app_event_hub} if publish_resumed else {"write_coordinator": write_coordinator}
        snapshot = await _persist_run_items(
            run_items,
            artifact_store=artifact_store,
            work_root=work_root,
            db_session_factory=db_session_factory,
            app_event_store=app_event_store,
            thread_snapshot_store=thread_snapshot_store,
            **publication,
        )
        persisted_snapshot = snapshot is not None
        if snapshot is None:
            snapshot = core_events_to_snapshot(events, thread_id=thread_id)
        return run_items, snapshot, persisted_snapshot

    async def turn_start(request: OperationRequest) -> OperationResult:
        thread_id = str(request.payload.get("thread_id") or request.payload.get("session_id") or "").strip()
        message = str(request.payload.get("message") or request.payload.get("user_message") or "").strip()
        requested_turn_id = str(request.payload.get("turn_id") or request.payload.get("turnId") or "").strip()
        requested_run_id = str(request.payload.get("run_id") or request.payload.get("runId") or requested_turn_id).strip()
        effective_turn_id = requested_turn_id or (
            f"{thread_id}:turn:{requested_run_id}" if requested_run_id else ""
        )
        guidance_run_id = (
            effective_turn_id if request.payload.get("origin") == "turn_resume"
            else requested_run_id or effective_turn_id
        )
        goal_id = str(
            request.payload.get("goal_id")
            or request.payload.get("goalId")
            or dict(request.payload.get("metadata") or {}).get("goal_id")
            or ""
        ).strip()
        if not thread_id:
            return OperationResult(name=request.name, status="error", payload={"error": "thread_id is required"})
        # user:“做成真正的“主聊天助手””+(所有开始、队列与继续路径都在模型调用前读取真实来源；附加信息不混入用户正文)。
        from .auxiliary_chat import prepare_auxiliary_request
        try:
            request = replace(request, payload=await prepare_auxiliary_request(session_store, runtime_state_store, request.payload))
        except (ValueError, OSError) as error:
            return OperationResult(name=request.name, status="error", payload={"error": str(error)})
        # A continuation of a paused turn starts from the committed history and
        # deliberately carries no new text; queued member events are appended
        # below, so it is only empty when there is genuinely nothing to run on.
        is_continuation = str(
            request.payload.get("origin") or request.payload.get("turn_origin") or ""
        ).strip() == "turn_resume"
        if not message and not is_continuation and not request.payload.get("attachment_ids"):
            return OperationResult(name=request.name, status="error", payload={"error": "message is required"})
        raw_answers = request.payload.get("question_answers")
        await _close_question_groups_for_user_message(
            thread_id=thread_id,
            message=message,
            origin=str(
                request.payload.get("origin")
                or request.payload.get("turn_origin")
                or ""
            ),
            is_continuation=is_continuation,
            answers=raw_answers if isinstance(raw_answers, dict) else None,
        )
        from lamtools_core.sub_agent_supervisor import (
            acknowledge_parent_mailbox,
            drain_parent_mailbox,
        )

        sub_agent_database = Path(paths.data_dir) / "sub_agents.sqlite3"
        child_messages = drain_parent_mailbox(
            sub_agent_database,
            thread_id,
            mark_delivered=False,
        )
        if child_messages:
            guidance = "\n".join(
                (f"[conversation {item['name'][13:]}] {item['body']}" if item["name"].startswith("conversation:") else f"[sub-agent {item['name']}] {item['body']}") for item in child_messages
            )
            message = f"{message}\n\n[Mailbox guidance]\n{guidance}"
        from lamtools_core.sub_agent_supervisor import (
            peek_member_events, member_event_is_reportable, member_wake_prompt,
            mark_member_events_delivered,
        )
        # user:“所有message均唤醒”+(父子通信只剩信箱一个载体：完成/失败也写成
        # 信箱消息，因此这里只注入信箱正文；生命周期事件降级为审计行，仅标记
        # 投递、不再重复拼进用户消息。)
        member_events = []
        if str(request.payload.get("origin") or request.payload.get("turn_origin") or "") != "member_wake":
            member_events = [
                item for item in peek_member_events(sub_agent_database, thread_id)
                if member_event_is_reportable(item.get("payload") or {})
            ]

        # Only real guidance ids belong in the durable consumption log; the
        # same acknowledgement also carries sub-agent mailbox ids.
        recordable_guidance_ids: set[str] = set()

        async def acknowledge_input(ids: list[str]) -> None:
            from lamtools_core.sub_agent_supervisor import acknowledge_parent_guidance
            mark_member_events_delivered(sub_agent_database, ids)
            acknowledge_parent_mailbox(sub_agent_database, thread_id, ids)
            acknowledge_parent_guidance(sub_agent_database, thread_id, ids)
            runtime_task_registry.acknowledge_guidance(
                thread_id, run_id=guidance_run_id,
                guidance_ids=ids,
            )
            # user:“将回合暂停并输入引导信息并发送的时候，有可能会将大量已经成功发送并被处理过的用户信息再次发送”+(内核真正收下引导后立即落一条持久确认；暂停回写压缩历史时不会再把它们当成待发送)。
            from .steering import record_consumed_guidance
            has_guidance = getattr(runtime_task_registry, "has_guidance", None)
            guidance_ids = [
                guidance_id for guidance_id in ids
                if guidance_id and (
                    guidance_id in recordable_guidance_ids
                    or (callable(has_guidance) and has_guidance(
                        thread_id, run_id=guidance_run_id, guidance_id=guidance_id,
                    ))
                )
            ]
            try:
                await record_consumed_guidance(
                    db_session_factory,
                    thread_id=thread_id,
                    turn_id=guidance_run_id,
                    guidance_ids=guidance_ids,
                    event_store=app_event_store,
                    write_coordinator=write_coordinator,
                )
            except Exception:  # noqa: BLE001 — bookkeeping must not fail the turn
                _logger.warning(
                    "[default:turn_start] failed to persist guidance consumption thread_id=%s",
                    thread_id, exc_info=True,
                )
        recovered_steering = []
        if db_session_factory is not None:
            from .steering import pending_steering
            recovered_steering = await pending_steering(
                db_session_factory, thread_id,
                event_store=app_event_store, write_coordinator=write_coordinator,
            )
            recordable_guidance_ids.update(
                str(item["id"]) for item in recovered_steering if item.get("id")
            )
            if recovered_steering and not is_continuation:
                prior = "\n\n".join(item["content"] for item in recovered_steering)
                message = f"[Previously accepted steering not yet checkpointed]\n{prior}\n\n[Current user input]\n{message}"
        goal_for_execution = None
        if goal_id:
            if goal_manager is None:
                return OperationResult(
                    name=request.name,
                    status="error",
                    payload={"error": "Goal storage is not configured"},
                )
            goal = await goal_manager.get(goal_id)
            if goal is None:
                return OperationResult(
                    name=request.name,
                    status="error",
                    payload={"error": f"Goal not found: {goal_id}"},
                )
            if goal.thread_id != thread_id:
                return OperationResult(
                    name=request.name,
                    status="error",
                    payload={"error": "Goal belongs to a different thread"},
                )
            if goal.status == "archived":
                return OperationResult(name=request.name, status="error", payload={"error": "目标已取消或结束"})
            if goal.status == "pending" and goal.metadata.get("initial_turn_id") != effective_turn_id:
                return OperationResult(name=request.name, status="error", payload={"error": "目标仍在等待原始回合启动"})
            goal_for_execution = goal

        async def admit_goal_execution() -> None:
            if goal_for_execution is not None and goal_manager is not None:
                resuming_original = False
                if is_continuation and runtime_state_store is not None:
                    saved = await runtime_state_store.get(thread_id)
                    resuming_original = bool(
                        saved is not None
                        and str(saved.metadata.get("turn_id") or saved.run_id or "") == effective_turn_id
                        and str(saved.metadata.get("goal_id") or "") == goal_for_execution.id
                    )
                await goal_manager.confirm_turn_start(goal_for_execution, effective_turn_id, resume=resuming_original)

        runtime_work_root = await _resolve_turn_work_root(
            paths, request, thread_id=thread_id,
            session_store=session_store, runtime_state_store=runtime_state_store,
        )
        # user:“最好修复一下这个 bug”+(从已经打开的会话发消息时，也在运行前补建兜底目录。)
        if restore_fallback_workspace is not None:
            try:
                restore_fallback_workspace(runtime_work_root)
            except OSError as exc:
                return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        turn_spec = spec
        if _is_llm_client(model_provider):
            from lamtools_core.tool.default_toolbox import build_core_toolbox

            runtime_snapshot = _runtime_snapshot_from_payload(request.payload)
            runtime_request = request
            if runtime_snapshot is not None:
                runtime_request = replace(
                    request,
                    payload={
                        **request.payload,
                        **{key: runtime_snapshot[key] for key in _RUNTIME_OPTION_KEYS if key in runtime_snapshot},
                    },
                )
            turn_spec, model_error = await _inherit_turn_model(
                turn_spec,
                request=runtime_request,
                runtime_state_store=runtime_state_store,
                model_provider=model_provider,
                work_root=runtime_work_root,
            )
            if model_error is not None:
                return OperationResult(
                    name=request.name, status="error", payload={"error": model_error}
                )
            runtime_options = _runtime_options_from_request(
                turn_spec,
                runtime_request,
                work_root=runtime_work_root,
                resolved_model_id=turn_spec.default_model if getattr(model_provider, "uses_config_routing", False) else "",
            )
            runtime_model_provider = _model_provider_for_runtime(
                model_provider, runtime_options=runtime_options, work_root=runtime_work_root,
            )

            async def live_callback(event: Any) -> None:
                await _persist_core_event_live(
                    event,
                    artifact_store=artifact_store,
                    work_root=runtime_work_root,
                    thread_id=thread_id,
                    db_session_factory=db_session_factory,
                    app_event_store=app_event_store,
                    thread_snapshot_store=thread_snapshot_store,
                    app_event_hub=app_event_hub,
                    write_coordinator=write_coordinator,
                )

            sink = CollectingEventSink(
                live_callback if app_event_hub is not None else None,
                should_collect=_should_collect_core_event,
            )
            approval_policy = str(
                (runtime_snapshot or {}).get("approval_policy")
                or request.payload.get("approval_policy")
                or "require"
            )
            if approval_policy not in {"require", "auto_approve"}:
                approval_policy = "require"
            active_tier = (runtime_snapshot or {}).get("active_tier", request.payload.get("active_tier"))
            if active_tier not in ("read_only", "limited_edit", "full_edit"):
                active_tier = None
            raw_tier_tools = (runtime_snapshot or {}).get("tier_tools", request.payload.get("tier_tools"))
            tier_tools = raw_tier_tools if isinstance(raw_tier_tools, dict) else None
            active_mode = (runtime_snapshot or {}).get("active_mode", request.payload.get("active_mode"))
            if not isinstance(active_mode, str) or not active_mode.strip():
                active_mode = None
            if is_protagonist_session(thread_id):
                active_mode = "work"
            # Optional per-turn instructions override (for a plugin mode or
            # another host-provided context).
            turn_instructions = str(request.payload.get("instructions") or "").strip() or None
            request_local_late_context = str(
                request.payload.get("request_local_late_context") or ""
            ).strip()
            allow_access_outside_workdir = bool(
                (runtime_snapshot or {}).get(
                    "allow_access_outside_workdir",
                    request.payload.get("allow_access_outside_workdir"),
                )
            )
            raw_imagegen = request.payload.get("imagegen_config")
            imagegen_config = raw_imagegen if isinstance(raw_imagegen, dict) else None
            plugin_assembly = assemble_core_agent_plugins(
                data_dir=paths.data_dir,
                work_root=runtime_work_root,
                plugin_roots=plugin_roots,
                context=plugin_context,
                plugin_runtimes=getattr(plugin_operations, "plugin_runtimes", []),
            )
            _logger.info("[default:turn_start] plugin assembly done thread_id=%s", thread_id)
            # Load existing session state to get activated MCP servers.
            # Also accept them from the turn-start payload so callers (and
            # tests) can pre-activate servers without a prior state.
            activated_mcp_servers: set[str] = set()
            raw_payload = request.payload.get("activated_mcp_servers") or request.payload.get("activatedMcpServers")
            if isinstance(raw_payload, list):
                activated_mcp_servers = {str(item) for item in raw_payload}
            if runtime_state_store is not None and thread_id:
                try:
                    existing_state = await runtime_state_store.get(thread_id)
                    if existing_state is not None and existing_state.metadata:
                        raw = existing_state.metadata.get("activated_mcp_servers")
                        if isinstance(raw, list):
                            activated_mcp_servers |= {str(item) for item in raw}
                except Exception:
                    pass
            turn_checkpoint_coordinator = checkpoint_coordinator(runtime_work_root)
            session_metadata: dict[str, Any] = {}
            try:
                stored_session = session_store.get(thread_id)
                if inspect.isawaitable(stored_session):
                    stored_session = await stored_session
                raw_session_metadata = getattr(stored_session, "metadata", None)
                if isinstance(raw_session_metadata, dict):
                    session_metadata = dict(raw_session_metadata)
            except Exception:  # noqa: BLE001 — metadata is optional context
                session_metadata = {}
            def parent_guidance_sink(parent_id, run_id, text, guidance_id, metadata=None):
                return runtime_task_registry.inject_guidance(
                    parent_id, text,
                    run_id=runtime_task_registry.active_run_id(parent_id) or run_id,
                    guidance_id=guidance_id, metadata=metadata,
                )
            parent_guidance_sink.acknowledges_after_checkpoint = True
            toolbox, mcp_registry = await _build_core_runtime_toolbox(
                work_root=runtime_work_root,
                artifact_store=artifact_store,
                plugin_assembly=plugin_assembly,
                approval_policy=approval_policy,
                llm_client=runtime_model_provider,
                model_id=runtime_options.model_id,
                instructions=turn_instructions or spec.instructions,
                context_window_tokens=runtime_options.context_window_tokens,
                compact_trigger_tokens=runtime_options.compact_trigger_tokens,
                compact_limit_tokens=runtime_options.compact_limit_tokens,
                compact_retained_steps=getattr(runtime_options, "compact_retained_steps", None),
                reasoning_level=runtime_options.reasoning_level,
                thinking_enabled=runtime_options.thinking_enabled,
                thinking_budget=runtime_options.thinking_budget,
                temperature=runtime_options.temperature,
                max_tokens=runtime_options.max_tokens,
                sub_agent_state_store=runtime_state_store,
                sub_agent_session_prefix=thread_id,
                sub_agent_event_sink=sink,
                checkpoint_coordinator=turn_checkpoint_coordinator,
                operation_catalog=catalog,
                enable_goal_tool=goal_manager is not None,
                enable_arrange_tool=arrange_manager is not None,
                active_tier=active_tier,
                tier_tools=tier_tools,
                runtime_permissions_provider=_session_runtime_permissions_provider(
                    session_store, thread_id=thread_id, tier_tools=tier_tools
                ),
                active_mode=active_mode,
                permission_preset=(runtime_snapshot or {}).get("permission_preset", "ask"),
                runtime_snapshot=runtime_snapshot,
                activated_mcp_servers=activated_mcp_servers,
                attachment_service=attachment_service,
                imagegen_config=imagegen_config,
                allow_access_outside_workdir=allow_access_outside_workdir,
                parent_guidance_sink=parent_guidance_sink,
            )
            _mcp_count = len(mcp_registry._tools_by_name) if mcp_registry is not None else 0
            _logger.info("[default:turn_start] toolbox built thread_id=%s mcp_tools=%d", thread_id, _mcp_count)
            kernel = None
            try:
                kernel = create_kernel(
                    kit=CoreBaseAgentKit(
                        persistent_programs=persistent_programs,
                        work_root=runtime_work_root,
                        config=CoreBaseAgentConfig(
                            agent_id=spec.id,
                            model_id=runtime_options.model_id,
                            model_display_name=_model_display(runtime_options.model_id),
                            instructions=turn_instructions or spec.instructions,
                            use_custom_system_prompt=turn_instructions is None,
                            reasoning_level=runtime_options.reasoning_level,
                            thinking_enabled=runtime_options.thinking_enabled,
                            thinking_budget=runtime_options.thinking_budget,
                            reasoning_effort=runtime_options.reasoning_effort,
                            temperature=runtime_options.temperature,
                            max_tokens=runtime_options.max_tokens,
                            approval_policy=approval_policy,  # type: ignore[arg-type]
                            active_mode=active_mode,
                            capability=runtime_options.capability,
                            request_local_late_context=request_local_late_context,
                        ),
                        toolbox=toolbox,
                        plugin_agents=plugin_assembly.get("plugin_agents") or [],
                        plugin_context_files=plugin_assembly.get("plugin_context_files") or [],
                        verification_policy=kit.verification_policy(),
                        prompt_waterfall=plugin_assembly.get("prompt_waterfall"),
                    ),
                    llm_client=runtime_model_provider,  # type: ignore[arg-type]
                    state_store=runtime_state_store,
                    event_sink=sink,
                    context_window_tokens=runtime_options.context_window_tokens,
                    compact_trigger_tokens=runtime_options.compact_trigger_tokens,
                    compact_limit_tokens=runtime_options.compact_limit_tokens,
                    hook_engine=plugin_assembly["hook_engine"],
                    checkpoint_coordinator=turn_checkpoint_coordinator,
                    cancel_event_source=runtime_task_registry.get_cancel_event(thread_id),
                    pause_event_source=runtime_task_registry.get_pause_event(thread_id),
                    model_context_sink=model_context_sink,
                )
                _logger.info("[default:turn_start] kernel created, starting run thread_id=%s model=%s",
                              thread_id, runtime_options.model_id)
                _kernel_start_ts = time_module.time()
                resolve_attachments = attachment_resolver(thread_id, runtime_options.capability)
                user_content = await resolve_attachments(
                    message, list(request.payload.get("attachment_ids") or []),
                )
                # user:“把它作为一个引导信息发进去”+(恢复补充复用普通引导的
                # 入历史、回执和界面事件，不生成每次请求都移到末尾的 system 指令)。
                if is_continuation:
                    from .queue_state import input_item_attachment_ids
                    for item in recovered_steering:
                        attachment_ids = input_item_attachment_ids(item.get("input") or [])
                        guidance_text = item["content"] or (
                            "附件：" + ", ".join(attachment_ids) if attachment_ids else ""
                        )
                        runtime_task_registry.inject_guidance(
                            thread_id, guidance_text, run_id=guidance_run_id,
                            guidance_id=item["id"],
                            metadata={"attachment_ids": attachment_ids} if attachment_ids else {},
                        )
                await admit_goal_execution()
                kernel_result = await kernel.run(
                    RuntimeTurnInput(
                        user_message=message,
                        user_content=user_content,
                        run_id=requested_run_id,
                        turn_id=effective_turn_id,
                        guidance_attachments=resolve_attachments,
                        guidance_source=runtime_task_registry.guidance_source(
                            thread_id,
                            run_id=guidance_run_id,
                            include_metadata=True,
                        ),
                        guidance_finalizer=runtime_task_registry.guidance_finalizer(
                            thread_id,
                            run_id=guidance_run_id,
                            include_metadata=True,
                        ),
                        # user:“建立明确的回合结束边界”+(非正常收尾也要封口：等待
                        # 输入、失败、暂停、取消之后到的引导不再进这一轮)。
                        guidance_sealer=lambda: runtime_task_registry.seal_guidance(
                            thread_id, run_id=guidance_run_id
                        ),
                        # user:“最终 Step 开始后收到的所有引导，都应开启下一回合”
                        # +(主回合：自然结束的最终步不再消费引导，执行层投成新回合)。
                        defer_tail_guidance=True,
                        # user:“模式、权限、思考强度在下一步生效（即时生效）”+(运行中
                        # 的回合每步来取一次最新的输入参数组；模型不在补丁里)。
                        settings_source=runtime_task_registry.settings_source(
                            thread_id,
                            run_id=guidance_run_id,
                        ),
                        metadata={
                            **_runtime_metadata(request.metadata),
                            **dict(request.payload.get("metadata") or {}),
                            "session_id": thread_id,
                            "input_acknowledgement_ids": [
                                *[str(item["id"]) for item in member_events],
                                *[str(item["id"]) for item in child_messages],
                            ],
                            "initial_guidance_ids": [] if is_continuation else [item["id"] for item in recovered_steering],
                            "session_metadata": session_metadata,
                            **(
                                {
                                    "origin": str(
                                        request.payload.get("origin")
                                        or request.payload.get("turn_origin")
                                        or ""
                                    ).strip()
                                }
                                if str(
                                    request.payload.get("origin")
                                    or request.payload.get("turn_origin")
                                    or ""
                                ).strip()
                                else {}
                            ),
                            **({"goal_id": goal_id} if goal_id else {}),
                            **(
                                {"goal_continuation": True}
                                if request.payload.get("goal_continuation")
                                else {}
                            ),
                            **(
                                {
                                    "goal_continuation_text": str(
                                        request.payload.get("goal_continuation_text") or ""
                                    ).strip()
                                }
                                if str(request.payload.get("goal_continuation_text") or "").strip()
                                else {}
                            ),
                            "data_dir": str(paths.data_dir),
                            "work_root": str(runtime_work_root),
                            "model_id": runtime_options.model_id,
                            "capability": runtime_options.capability,
                            "deferred_attachments": [],
                            **(
                                {
                                    "runtime_snapshot": deepcopy(runtime_snapshot),
                                    "runtime_snapshot_fresh": True,
                                    "permission_preset": runtime_snapshot.get("permission_preset"),
                                    "active_tier": runtime_snapshot.get("active_tier"),
                                    "tier_tools": runtime_snapshot.get("tier_tools"),
                                    "approval_policy": runtime_snapshot.get("approval_policy"),
                                    "allow_access_outside_workdir": runtime_snapshot.get(
                                        "allow_access_outside_workdir"
                                    ),
                                }
                                if runtime_snapshot is not None
                                else {}
                            ),
                            "max_tokens": runtime_options.max_tokens,
                            "temperature": runtime_options.temperature,
                            "reasoning_level": runtime_options.reasoning_level,
                            **(
                                {"compact_trigger_tokens": runtime_options.compact_trigger_tokens}
                                if runtime_options.compact_trigger_tokens is not None
                                else {}
                            ),
                            **(
                                {"compact_limit_tokens": runtime_options.compact_limit_tokens}
                                if runtime_options.compact_limit_tokens is not None
                                else {}
                            ),
                            **(
                                {"thinking_enabled": runtime_options.thinking_enabled}
                                if runtime_options.thinking_enabled is not None
                                else {}
                            ),
                            **(
                                {"thinking_budget": runtime_options.thinking_budget}
                                if runtime_options.thinking_budget is not None
                                else {}
                            ),
                            "shallow_thinking_enabled": runtime_options.shallow_thinking_enabled,
                            **(
                                {"context_window_tokens": runtime_options.context_window_tokens}
                                if runtime_options.context_window_tokens is not None
                                else {}
                            ),
                        },
                        guidance_acknowledger=acknowledge_input,
                    )
                )
                if child_messages:
                    acknowledge_parent_mailbox(
                        sub_agent_database,
                        thread_id,
                        [str(item.get("id") or "") for item in child_messages],
                    )
            finally:
                # Keep execution ownership until Stop has committed its history
                # and terminal state; Resume must never race detached writeback.
                await _finish_runtime_resources(kernel, mcp_registry)
            _kernel_elapsed = time_module.time() - _kernel_start_ts
            _logger.info("[default:turn_start] kernel.run returned thread_id=%s decision=%s error=%s steps=%d elapsed=%.2fs",
                          thread_id, kernel_result.decision,
                          kernel_result.error or "",
                          len(kernel_result.steps),
                          _kernel_elapsed)
            run_items, snapshot, persisted_snapshot = await finish_turn_events(
                sink.events, thread_id=thread_id, work_root=runtime_work_root,
            )
            # user:“有 goal 生效时，模型主动结束回合和起一个新的回合并追加”
            # +回合结束后把仍激活的目标交给队列层，由它起新回合并追加提醒。
            active_goal = None
            bound_goal_id = goal_id
            if not bound_goal_id and runtime_state_store is not None:
                current_state = await runtime_state_store.get(thread_id)
                if current_state is not None and isinstance(current_state.metadata, dict):
                    bound_goal_id = str(current_state.metadata.get("goal_id") or "").strip()
            if goal_manager is not None and bound_goal_id:
                current_goal = await goal_manager.get(bound_goal_id)
                if current_goal is not None and current_goal.status == "active":
                    active_goal = {
                        "id": current_goal.id,
                        "objective": current_goal.objective,
                        "completion_criteria": list(current_goal.completion_criteria),
                    }
            return OperationResult(
                name=request.name,
                status="ok" if kernel_result.decision in {"done", "wait"} else "error",
                payload={
                    "thread_id": kernel_result.session_id,
                    "run_id": kernel_result.run_id,
                    "turn_id": effective_turn_id or f"{kernel_result.session_id}:turn:{kernel_result.run_id}",
                    "message": kernel_result.message,
                    "decision": kernel_result.decision,
                    "active_goal": active_goal,
                    **turn_snapshot_fields(
                        snapshot, persisted=persisted_snapshot,
                        arranged=(request.metadata.get("source") == "arrange"
                                  and request.metadata.get("occurrence_id") == kernel_result.run_id
                                  and bool(request.metadata.get("arrange_job_id"))),
                        thread_id=kernel_result.session_id, run_id=kernel_result.run_id,
                        turn_id=effective_turn_id or f"{kernel_result.session_id}:turn:{kernel_result.run_id}",
                    ),
                    "run_items": [item.to_dict() for item in run_items],
                    "events": [event.to_dict() for event in sink.events],
                    **({"events_persisted_live": True} if app_event_hub is not None else {}),
                    **({"error": kernel_result.error} if kernel_result.error else {}),
                },
            )
        await admit_goal_execution()
        result = await app.run_turn(
            TurnInput(
                thread_id=thread_id,
                user_message=message,
                run_id=requested_run_id,
                turn_id=effective_turn_id,
                metadata={
                    **_runtime_metadata(request.metadata),
                    **dict(request.payload.get("metadata") or {}),
                    "data_dir": str(paths.data_dir),
                    "work_root": str(runtime_work_root),
                },
            )
        )
        if child_messages:
            acknowledge_parent_mailbox(
                sub_agent_database,
                thread_id,
                [str(item.get("id") or "") for item in child_messages],
            )
        if member_events:
            mark_member_events_delivered(sub_agent_database, [str(item["id"]) for item in member_events])
        return OperationResult(
            name=request.name,
            payload={
                "thread_id": result.thread_id,
                "run_id": result.run_id,
                "turn_id": result.turn_id,
                "message": result.message,
                "snapshot": result.snapshot,
                "events": [event.to_dict() for event in result.events],
            },
        )

    async def approval_respond(request: OperationRequest) -> OperationResult:
        # turn_instructions is referenced when rebuilding the agent kit below;
        # it is defined in turn_start but not in this scope, so re-resolve it
        # from the request payload (same source as turn_start line ~332).
        turn_instructions = str(request.payload.get("instructions") or "").strip() or None
        request_local_late_context = str(
            request.payload.get("request_local_late_context") or ""
        ).strip()
        # Re-resolve approval policy from payload (injected by live_operations
        # via _resolve_turn_approval_policy) so the continuation kernel inherits
        # the same tier as the original turn_start — not a hardcoded "require".
        runtime_snapshot = _runtime_snapshot_from_payload(request.payload)
        approval_policy = str(
            (runtime_snapshot or {}).get("approval_policy")
            or request.payload.get("approval_policy")
            or "require"
        )
        if approval_policy not in {"require", "auto_approve"}:
            approval_policy = "require"
        active_tier = (runtime_snapshot or {}).get("active_tier", request.payload.get("active_tier"))
        if active_tier not in ("read_only", "limited_edit", "full_edit"):
            active_tier = None
        raw_tier_tools = (runtime_snapshot or {}).get("tier_tools", request.payload.get("tier_tools"))
        tier_tools = raw_tier_tools if isinstance(raw_tier_tools, dict) else None
        active_mode = (runtime_snapshot or {}).get("active_mode", request.payload.get("active_mode"))
        if not isinstance(active_mode, str) or not active_mode.strip():
            active_mode = None
        allow_access_outside_workdir = bool(
            (runtime_snapshot or {}).get(
                "allow_access_outside_workdir",
                request.payload.get("allow_access_outside_workdir"),
            )
        )
        if _is_llm_client(model_provider):
            from lamtools_core.event import CoreEvent
            from lamtools_core.tool import ToolCall
            from lamtools_core.tool.approval_continuation import (
                ApprovedToolExecution,
                approved_tool_continuation_prompt,
                approved_tool_failure_continuation_prompt,
                approved_tool_blocked_continuation_prompt,
                denied_tool_continuation_prompt,
                guidance_continuation_prompt,
                question_answer_continuation_prompt,
                resolve_waiting_decision,
            )
            from lamtools_core.tool.default_toolbox import build_core_toolbox

            async def resolve_pending_request(thread_id: str) -> str | None:
                pending_state = await runtime_state_store.get(thread_id)
                pending = pending_state.metadata.get("pending_approval") if pending_state is not None else None
                pending_call = pending.get("tool_call") if isinstance(pending, dict) else None
                return str(
                    pending.get("request_id") if isinstance(pending, dict) else pending_call.get("id") if isinstance(pending_call, dict) else ""
                ) or None

            try:
                normalized = await normalize_approval_request(
                    request.payload,
                    resolve_pending_request=resolve_pending_request,
                )
            except ValueError as exc:
                return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
            approval_request_id = normalized.request_id
            thread_id = normalized.thread_id
            state = await runtime_state_store.get(thread_id) if thread_id else None
            if approval_request_id and isinstance(runtime_state_store, RuntimeApprovalStore):
                candidate_pending = (
                    state.metadata.get("pending_approval")
                    if state is not None and isinstance(state.metadata, dict)
                    else None
                )
                candidate_call = (
                    candidate_pending.get("tool_call")
                    if isinstance(candidate_pending, dict)
                    else None
                )
                candidate_request_id = str(
                    candidate_pending.get("request_id")
                    if isinstance(candidate_pending, dict)
                    else candidate_call.get("id") if isinstance(candidate_call, dict) else ""
                )
                if state is None or candidate_request_id != approval_request_id:
                    matched_state = await runtime_state_store.find_pending_approval(
                        approval_request_id
                    )
                    if matched_state is not None:
                        state = matched_state
                        thread_id = str(matched_state.session_id or "")
            if not thread_id:
                return OperationResult(
                    name=request.name,
                    status="error",
                    payload={"error": "thread_id or pending request_id is required"},
                )
            if state is None:
                return OperationResult(name=request.name, status="error", payload={"error": "thread state not found"})
            # user:“模式、权限、思考强度在下一步生效（即时生效）”+(权限跟随会话
            # 实时状态；模式/思考/浅层也从会话参数组刷新，模型保持暂停回合的值。
            # 没有 composer_state 的旧会话/插件会话不套用产品默认值)。
            persisted_snapshot = _runtime_snapshot_from_payload(state.metadata)
            if persisted_snapshot is not None:
                live_permission_snapshot = runtime_snapshot or {}
                runtime_snapshot = overlay_runtime_permissions(
                    persisted_snapshot, live_permission_snapshot
                )
                try:
                    stored_session = session_store.get(thread_id)
                    if inspect.isawaitable(stored_session):
                        stored_session = await stored_session
                    stored_metadata = getattr(stored_session, "metadata", None)
                except Exception:  # noqa: BLE001 — metadata is optional context
                    stored_metadata = None
                if isinstance(stored_metadata, dict):
                    runtime_snapshot = overlay_composer_controls(
                        runtime_snapshot, stored_metadata
                    )
                    if isinstance(state.metadata, dict):
                        state.metadata["runtime_snapshot"] = deepcopy(runtime_snapshot)
                        for live_key in (
                            "active_mode",
                            "reasoning_level",
                            "shallow_thinking_enabled",
                        ):
                            if live_key in runtime_snapshot:
                                state.metadata[live_key] = runtime_snapshot[live_key]
                approval_policy = str(runtime_snapshot.get("approval_policy") or "require")
                active_tier = runtime_snapshot.get("active_tier")
                if active_tier not in ("read_only", "limited_edit", "full_edit"):
                    active_tier = None
                raw_tier_tools = runtime_snapshot.get("tier_tools")
                tier_tools = raw_tier_tools if isinstance(raw_tier_tools, dict) else None
                active_mode = runtime_snapshot.get("active_mode")
                if not isinstance(active_mode, str) or not active_mode.strip():
                    active_mode = None
                if runtime_snapshot.get("auxiliary_read_only") is True:
                    turn_instructions = runtime_snapshot.get("instructions") or turn_instructions
                    request_local_late_context = runtime_snapshot.get("request_local_late_context") or request_local_late_context
                allow_access_outside_workdir = bool(
                    runtime_snapshot.get("allow_access_outside_workdir", False)
                )
            if is_protagonist_session(thread_id):
                active_mode = "work"
                if runtime_snapshot is not None:
                    runtime_snapshot["active_mode"] = "work"
            pending = state.metadata.get("pending_approval") if isinstance(state.metadata, dict) else None
            pending_call = pending.get("tool_call") if isinstance(pending, dict) else None
            if not isinstance(pending_call, dict):
                return OperationResult(name=request.name, status="error", payload={"error": "no pending approval"})
            expected_request_id = str(pending.get("request_id") or pending_call.get("id") or "")
            if approval_request_id and expected_request_id and approval_request_id != expected_request_id:
                # Older clients and already-persisted cards use the provider's
                # tool-call id. Accept it as an alias for the composite request
                # id without weakening the match for a genuinely different ask.
                if approval_request_id == str(pending_call.get("id") or ""):
                    approval_request_id = expected_request_id
                else:
                    return OperationResult(name=request.name, status="error", payload={"error": "approval request mismatch"})
            if str(pending.get("status") or "") == "executing":
                return OperationResult(
                    name=request.name,
                    status="error",
                    payload={"error": "approval already resolving"},
                )
            if str(getattr(state, "status", "") or "") == "paused":
                # The pause already closed this card and parked the turn. A
                # stale window (or the automatic skip) must not answer the
                # invisible request and silently revive the turn.
                return OperationResult(
                    name=request.name,
                    status="error",
                    payload={"error": "turn is paused", "code": "turn_paused"},
                )
            delegated_session = (
                pending.get("delegated_session")
                if isinstance(pending, dict)
                else None
            )
            if not isinstance(delegated_session, dict) and isinstance(state.metadata, dict):
                stored_delegation = state.metadata.get("delegated_session")
                delegated_session = (
                    stored_delegation if isinstance(stored_delegation, dict) else None
                )
            event_thread_id = str(
                (delegated_session or {}).get("parent_thread_id") or thread_id
            )
            try:
                decision = resolve_waiting_decision(
                    normalized.decision,
                    normalized.guidance,
                )
            except ValueError as exc:
                return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
            approval_runtime_session_id = state.session_id
            approval_runtime_run_id = state.run_id
            for claim_attempt in range(2):
                state = deepcopy(state)
                claimed_pending = dict(pending)
                claimed_pending["status"] = "executing"
                claimed_pending["decision"] = decision.action
                state.metadata["pending_approval"] = claimed_pending
                try:
                    save_approval_checkpoint = getattr(runtime_state_store, "save_approval_checkpoint", None)
                    if callable(save_approval_checkpoint):
                        await save_approval_checkpoint(state, [])
                    else:
                        await runtime_state_store.save(state)
                    break
                except RuntimeStateConflictError:
                    if claim_attempt > 0:
                        return OperationResult(
                            name=request.name,
                            status="error",
                            payload={"error": "approval already resolving"},
                        )
                    refreshed = await runtime_state_store.get(approval_runtime_session_id)
                    refreshed_pending = (
                        refreshed.metadata.get("pending_approval")
                        if refreshed is not None and isinstance(refreshed.metadata, dict)
                        else None
                    )
                    refreshed_call = (
                        refreshed_pending.get("tool_call")
                        if isinstance(refreshed_pending, dict)
                        else None
                    )
                    if (
                        refreshed is None
                        or not approval_runtime_run_id or refreshed.run_id != approval_runtime_run_id
                        or refreshed.status != state.status or refreshed.loop_state != state.loop_state
                        or not isinstance(refreshed_pending, dict)
                        or not isinstance(refreshed_call, dict)
                        or str(refreshed_pending.get("status") or "") != "waiting"
                        or str(refreshed_pending.get("request_id") or refreshed_call.get("id") or "")
                        != (expected_request_id or approval_request_id)
                    ):
                        return OperationResult(
                            name=request.name,
                            status="error",
                            payload={"error": "approval already resolving"},
                        )
                    state = refreshed
                    pending = refreshed_pending
                    pending_call = refreshed_call

            runtime_work_root = _work_root_from_state(paths, state)
            runtime_options = _runtime_options_from_state(
                spec,
                state,
                work_root=runtime_work_root,
            )
            runtime_model_provider = _model_provider_for_runtime(
                model_provider, runtime_options=runtime_options, work_root=runtime_work_root,
            )

            async def persist_approval_items(
                run_items: list[Any],
                on_committed: CommitReceipt | None = None,
                consume_decision: bool = False,
            ) -> dict[str, Any] | None:
                return await _persist_run_items(
                    run_items,
                    artifact_store=artifact_store,
                    work_root=runtime_work_root,
                    db_session_factory=db_session_factory,
                    app_event_store=app_event_store,
                    thread_snapshot_store=thread_snapshot_store,
                    write_coordinator=write_coordinator,
                    app_event_hub=app_event_hub,
                    on_committed=on_committed,
                    consume_decision=consume_decision,
                )

            lifecycle = ApprovalResolutionLifecycle(
                operation_name=request.name,
                thread_id=event_thread_id,
                state=state,
                state_store=runtime_state_store,
                request_id=expected_request_id or approval_request_id,
                tool_call=pending_call,
                decision=decision.action,
                guidance=decision.guidance_text,
                persist_run_items=persist_approval_items,
                persist_with_receipt=persist_approval_items,
                run_items_from_events=lambda events: core_events_to_run_items(events, thread_id=event_thread_id),
                snapshot_from_events=lambda events: core_events_to_snapshot(events, thread_id=event_thread_id),
            )
            decision_failure = await lifecycle.persist_decision()
            if decision_failure is not None:
                return decision_failure
            decision_durable = request.metadata.get("approval_decision_durable")
            if callable(decision_durable):
                resolved_is_child = bool(
                    isinstance(state.metadata, dict)
                    and state.metadata.get("actor_kind") == "sub_agent"
                )
                resolved_tool_name = str(pending_call.get("name") or "")
                # user:“修”+(主代理拒绝工具后仍要续跑，必须登记任务并及时释放审批 RPC。)
                # Only a delegated child's non-question denial ends inline;
                # the main agent continues with a blocked tool result.
                continues = (
                    decision.action in {"approve", "guide", "skip"}
                    or (
                        decision.action == "deny"
                        and (
                            resolved_tool_name == "question"
                            or not isinstance(delegated_session, dict)
                        )
                    )
                )
                try:
                    durable_result = decision_durable({
                        "thread_id": event_thread_id,
                        "run_id": state.run_id,
                        "turn_id": str(state.metadata.get("turn_id") or state.run_id),
                        "work_root": str(runtime_work_root),
                        "decision": decision.action,
                        "tool_name": resolved_tool_name,
                        "continues": continues,
                        "snapshot": lifecycle.decision_snapshot,
                        # Child continuations are admitted per child session.
                        "claim_thread_id": str(state.session_id) if resolved_is_child else "",
                    })
                    if inspect.isawaitable(durable_result):
                        await durable_result
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    return await lifecycle.settle_failed_admission(exc)

            from lamtools_core.runtime import original_turn_task

            original_task = original_turn_task(state)
            tool_name = str(pending_call.get("name") or "")
            tool_args = pending_call.get("arguments") if isinstance(pending_call.get("arguments"), dict) else {}

            if decision.trust:
                pending_call = {**pending_call, "metadata": {**dict(pending_call.get("metadata") or {}), "trust_requested": True}}

            skipped = decision.action == "skip"
            deny_without_terminal = False
            approval_events: list[CoreEvent] = []
            if decision.action in {"deny", "skip"}:
                if tool_name == "question":
                    # A skipped question is still an answer-shaped outcome: the
                    # model must continue with a clear "no answer" signal, not
                    # have the whole turn cancelled.  ``skip`` is explicit now,
                    # so a literal option labelled "cancel" is no longer
                    # mistaken for this path.
                    answer = (
                        "（用户跳过了这个问题，未提供回答。）"
                        if skipped
                        else "用户取消了该问题，未提供回答。"
                    )
                    question_text = str(tool_args.get("question") or "")
                elif isinstance(delegated_session, dict):
                    # A denied child approval ends that member, not the parent
                    # turn. Sync the registry immediately; otherwise it stayed
                    # "paused" while the child state was already cancelled.
                    from lamtools_core.sub_agent_supervisor import (
                        find_sub_agent_supervisor,
                    )

                    child_supervisor = find_sub_agent_supervisor(event_thread_id)
                    child_name = str(delegated_session.get("agent") or "")
                    if child_supervisor is not None and child_name:
                        try:
                            await child_supervisor.finalize_terminal(
                                child_name,
                                status="interrupted",
                                summary="The user denied the requested action.",
                            )
                        except BaseException:
                            pass
                    return await lifecycle.finalize_cancelled()
                else:
                    # A denied tool is a blocked outcome, not the end of the
                    # user's task. The continuation is prepared after the
                    # pending record is cleared.
                    deny_without_terminal = True
            else:
                answer = ""

            try:
                await lifecycle.clear_pending_for_execution()
            except BaseException as exc:
                if isinstance(exc, asyncio.CancelledError):
                    raise
                return await lifecycle.finalize_failure(exc)
            state = lifecycle.state

            async def persist_deferred_approval_calls() -> None:
                """Give every call deferred behind this card an explicit result.

                The kernel commits non-approval calls before parking, but a
                second approval call cannot be answered from the same step:
                the batch is serialized.  Leaving it without a tool result made
                history repair fabricate an interruption, so the model believed
                the call ran and failed.  A named deferral tells the model to
                re-issue it after this decision instead.
                """
                raw = pending.get("deferred_calls") if isinstance(pending, dict) else None
                deferred: list[ChatMessage] = []
                for item in raw or []:
                    if not isinstance(item, dict):
                        continue
                    call_id = str(item.get("id") or "")
                    if not call_id:
                        continue
                    deferred.append(
                        ChatMessage(
                            role="tool",
                            name=str(item.get("name") or ""),
                            tool_call_id=call_id,
                            content=(
                                "status: blocked\n"
                                "error: Deferred: this call was part of a batch with another "
                                "approval. Re-issue it as a separate call if it is still needed."
                            ),
                            metadata={"deferred_approval": True},
                        )
                    )
                await lifecycle.persist_tool_history_batch(deferred)

            if deny_without_terminal:
                try:
                    await lifecycle.persist_tool_history(
                        ChatMessage(
                            role="tool",
                            name=tool_name,
                            tool_call_id=str(pending_call.get("id") or ""),
                            content=(
                                "status: blocked\n"
                                "error: The user denied this action; it was not executed. "
                                "Do not repeat the same call; choose another path or ask "
                                "the user what to do instead."
                            ),
                        )
                    )
                    continuation = denied_tool_continuation_prompt(
                        original_task=original_task,
                        tool_name=tool_name,
                        tool_args=tool_args,
                    )
                except BaseException as exc:
                    return await lifecycle.finalize_failure(exc)
                approval_events = [
                    CoreEvent(
                        name="runtime.tool.finished",
                        category="tool",
                        payload={
                            "tool_name": tool_name,
                            "call_id": str(pending_call.get("id") or ""),
                            "status": "blocked",
                            "content": "",
                            "error": "User denied this action.",
                            "artifacts": [],
                            "metadata": {"decision": "denied"},
                        },
                        session_id=thread_id,
                        run_id=state.run_id,
                        tags=["tool", "blocked"],
                    )
                ]

            # question tool: inject the user's answer as the tool result and
            # continue the loop with a question-specific continuation prompt.
            # An answered question resumes the child that asked it: the answer
            # is that child's own tool result, persisted in the child session
            # (by the child runner), never in the thread that renders the card.
            child_question = bool(
                tool_name == "question"
                and isinstance(delegated_session, dict)
                and isinstance(state.metadata, dict)
                and state.metadata.get("actor_kind") == "sub_agent"
            )
            if tool_name == "question":
                if decision.action == "guide":
                    answer = decision.guidance_text
                elif decision.action == "approve":
                    # An option click is delivered as an approval decision with
                    # the option text in the guidance payload. A question is
                    # answered, not executed: the option text IS the answer.
                    answer = decision.guidance_text.strip() or "用户未提供具体回答。"
                question_text = str(tool_args.get("question") or "")
                question_events: list[CoreEvent] = [
                    CoreEvent(
                        name="runtime.tool.finished",
                        category="tool",
                        payload={
                            "tool_name": "question",
                            "call_id": str(pending_call.get("id") or ""),
                            "status": "ok",
                            "content": answer,
                            "error": "",
                            "artifacts": [],
                            "metadata": {
                                "question": question_text,
                                "answer": answer,
                                **({"skipped": True} if skipped else {}),
                            },
                        },
                        session_id=thread_id,
                        run_id=state.run_id,
                        tags=["tool"],
                    ),
                ]
                try:
                    if not child_question:
                        # A child's history row is written by the child runner
                        # with the child's identity and session; writing it here
                        # would put a child tool result in the parent's history.
                        await lifecycle.persist_tool_history(
                            ChatMessage(
                                role="tool",
                                name="question",
                                tool_call_id=str(pending_call.get("id") or ""),
                                content=answer,
                            )
                        )
                    if child_question:
                        # This branch returns through the child runner, before the common tail.
                        await persist_deferred_approval_calls()
                    continuation = question_answer_continuation_prompt(
                        original_task=original_task,
                        question=question_text,
                        answer=answer,
                        skipped=skipped,
                    )
                except BaseException as exc:
                    return await lifecycle.finalize_failure(exc)
                approval_events = question_events

            if child_question or (isinstance(delegated_session, dict) and decision.action == "approve"):
                async def delegated_live_callback(event: Any) -> None:
                    await _persist_core_event_live(
                        event,
                        artifact_store=artifact_store,
                        work_root=runtime_work_root,
                        thread_id=event_thread_id,
                        db_session_factory=db_session_factory,
                        app_event_store=app_event_store,
                        thread_snapshot_store=thread_snapshot_store,
                        write_coordinator=write_coordinator,
                        app_event_hub=app_event_hub,
                    )

                sink = CollectingEventSink(
                    delegated_live_callback if app_event_hub is not None else None,
                    should_collect=_should_collect_core_event,
                )
                mcp_registry = None
                kernel = None
                try:
                    # Load activated MCP servers from session state
                    delegated_activated_mcp: set[str] = set()
                    if isinstance(state.metadata, dict):
                        raw = state.metadata.get("activated_mcp_servers")
                        if isinstance(raw, list):
                            delegated_activated_mcp = {str(item) for item in raw}
                    plugin_assembly = assemble_core_agent_plugins(
                        data_dir=paths.data_dir,
                        work_root=runtime_work_root,
                        plugin_roots=plugin_roots,
                        context=plugin_context,
                        plugin_runtimes=getattr(plugin_operations, "plugin_runtimes", []),
                    )
                    # user:“是不是因为它在重建的时候有一个时序错误？所以导致可能会漏？”
                    # +审批恢复没有原始 turn 载荷，必须重新解析生图设置，否则
                    # generate_image 会被当成未启用而少一个工具。
                    imagegen_config = _resolve_imagegen_config(paths.data_dir)
                    toolbox, mcp_registry = await _build_core_runtime_toolbox(
                        work_root=runtime_work_root,
                        artifact_store=artifact_store,
                        plugin_assembly=plugin_assembly,
                        approval_policy=approval_policy,
                        llm_client=runtime_model_provider,
                        model_id=runtime_options.model_id,
                        instructions=turn_instructions or spec.instructions,
                        context_window_tokens=runtime_options.context_window_tokens,
                        compact_trigger_tokens=runtime_options.compact_trigger_tokens,
                        compact_limit_tokens=runtime_options.compact_limit_tokens,
                        compact_retained_steps=getattr(runtime_options, "compact_retained_steps", None),
                        reasoning_level=runtime_options.reasoning_level,
                        thinking_enabled=runtime_options.thinking_enabled,
                        thinking_budget=runtime_options.thinking_budget,
                        temperature=runtime_options.temperature,
                        max_tokens=runtime_options.max_tokens,
                        sub_agent_state_store=runtime_state_store,
                        sub_agent_session_prefix=event_thread_id,
                        sub_agent_event_sink=sink,
                        operation_catalog=catalog,
                        enable_goal_tool=goal_manager is not None,
                        enable_arrange_tool=arrange_manager is not None,
                        active_tier=active_tier,
                        tier_tools=tier_tools,
                        runtime_permissions_provider=_session_runtime_permissions_provider(
                            session_store, thread_id=event_thread_id, tier_tools=tier_tools
                        ),
                        active_mode=active_mode,
                        permission_preset=(runtime_snapshot or {}).get("permission_preset", "ask"),
                        runtime_snapshot=runtime_snapshot,
                        activated_mcp_servers=delegated_activated_mcp,
                        allow_access_outside_workdir=allow_access_outside_workdir,
                        imagegen_config=imagegen_config,
                        attachment_service=attachment_service,
                        model_context_sink=model_context_sink,
                    )
                    sub_agent_runner = toolbox.sub_agent_runner
                    if sub_agent_runner is None or not hasattr(sub_agent_runner, "resume_approved"):
                        raise RuntimeError("Sub-agent approval continuation is unavailable")
                    if child_question and not hasattr(sub_agent_runner, "resume_question"):
                        raise RuntimeError("Sub-agent question continuation is unavailable")
                    from lamtools_core.sub_agent_supervisor import get_sub_agent_supervisor

                    supervisor = await get_sub_agent_supervisor(
                        parent_thread_id=event_thread_id,
                        runner=sub_agent_runner,
                        data_dir=paths.data_dir,
                    )
                    continuation_kwargs = {
                        "session_id": str(
                            delegated_session.get("session_id") or state.session_id or ""
                        ),
                        "pending_call": pending_call,
                        "task": str(delegated_session.get("task") or ""),
                        "agent": str(delegated_session.get("agent") or ""),
                        "parent_call_id": str(delegated_session.get("parent_call_id") or ""),
                        "parent_run_id": str(delegated_session.get("parent_run_id") or state.run_id),
                        "parent_turn_id": str(
                            delegated_session.get("parent_turn_id")
                            or state.metadata.get("turn_id")
                            or state.run_id
                        ),
                        "model": str(delegated_session.get("model") or ""),
                        "reasoning_level": str(delegated_session.get("reasoning_level") or ""),
                        "mode": str(delegated_session.get("mode") or ""),
                        "attachments": list(delegated_session.get("attachments") or []) or None,
                        "supervisor": supervisor,
                    }
                    # The continuation runs inline in this request; track it as
                    # member work so a user Stop can pause it like any other.
                    # The supervisor lock is what serializes it with a drive
                    # task (or another continuation) for the same child session.
                    async with supervisor.agent_lock(str(delegated_session.get("agent") or "")):
                        member_execution_token = supervisor.track_inline_task(
                            delegated_session.get("agent"), asyncio.current_task()
                        )
                        try:
                            if child_question:
                                child_result = await sub_agent_runner.resume_question(
                                    **continuation_kwargs,
                                    answer=answer,
                                    question=str(tool_args.get("question") or ""),
                                    skipped=skipped,
                                )
                            else:
                                child_result = await sub_agent_runner.resume_approved(
                                    **continuation_kwargs,
                                )
                        finally:
                            supervisor.track_inline_task(delegated_session.get("agent"), None)
                    # user:“修 问题严重的话 就重新设计”+(控制动作使本次执行失效后，禁止发布迟到的审批、问题或结束结果)。
                    if not supervisor.result_is_current(str(delegated_session.get("agent") or ""), member_execution_token):
                        await _finish_runtime_resources(None, mcp_registry)
                        mcp_registry = None
                        return OperationResult(name=request.name, status="ok", payload={
                            "thread_id": event_thread_id, "decision": "cancelled",
                            "run_id": state.run_id,
                            "turn_id": str(state.metadata.get("turn_id") or ""),
                        })
                    if child_result.decision == "wait" and child_result.pending_approval:
                        await _finish_runtime_resources(None, mcp_registry)
                        mcp_registry = None
                        state.metadata["pending_approval"] = {
                            **dict(child_result.pending_approval),
                            "delegated_session": dict(delegated_session),
                        }
                        if child_result.pending_waiting_request:
                            state.metadata["pending_waiting_request"] = dict(
                                child_result.pending_waiting_request
                            )
                        state.status = "waiting"
                        state.loop_state = "wait"
                        await runtime_state_store.save(state)

                        events = _without_approval_response_events(sink.events)
                        run_items = core_events_to_run_items(events, thread_id=event_thread_id)
                        snapshot = await _persist_run_items(
                            run_items,
                            artifact_store=artifact_store,
                            work_root=runtime_work_root,
                            db_session_factory=db_session_factory,
                            app_event_store=app_event_store,
                            thread_snapshot_store=thread_snapshot_store,
                            write_coordinator=write_coordinator,
                            app_event_hub=app_event_hub,
                        )
                        if snapshot is None:
                            snapshot = core_events_to_snapshot(events, thread_id=event_thread_id)
                        return OperationResult(
                            name=request.name,
                            status="ok",
                            payload={
                                "thread_id": event_thread_id,
                                "run_id": state.run_id,
                                "turn_id": str(
                                    state.metadata.get("turn_id")
                                    or f"{thread_id}:turn:{state.run_id}"
                                ),
                                "message": child_result.message,
                                "decision": "wait",
                                "snapshot": snapshot,
                                "run_items": [
                                    item.to_dict()
                                    for item in [*lifecycle.decision_run_items, *run_items]
                                ],
                                "events": [event.to_dict() for event in events],
                            },
                        )
                    if not child_result.succeeded:
                        raise RuntimeError(child_result.failure_message())
                    standalone_child_state = bool(
                        isinstance(state.metadata, dict)
                        and state.metadata.get("actor_kind") == "sub_agent"
                    )
                    if standalone_child_state:
                        await _finish_runtime_resources(None, mcp_registry)
                        mcp_registry = None
                        await supervisor.finalize_resumed(
                            str(delegated_session.get("agent") or ""),
                            child_result,
                            expected_token=member_execution_token,
                        )
                        events = _without_approval_response_events(sink.events)
                        run_items = core_events_to_run_items(
                            events,
                            thread_id=event_thread_id,
                        )
                        snapshot = await _persist_run_items(
                            run_items,
                            artifact_store=artifact_store,
                            work_root=runtime_work_root,
                            db_session_factory=db_session_factory,
                            app_event_store=app_event_store,
                            thread_snapshot_store=thread_snapshot_store,
                            write_coordinator=write_coordinator,
                            app_event_hub=app_event_hub,
                        )
                        if snapshot is None:
                            snapshot = core_events_to_snapshot(
                                events,
                                thread_id=event_thread_id,
                            )
                        return OperationResult(
                            name=request.name,
                            status="ok",
                            payload={
                                "thread_id": event_thread_id,
                                "run_id": state.run_id,
                                "turn_id": str(
                                    delegated_session.get("parent_turn_id")
                                    or state.metadata.get("turn_id")
                                    or state.run_id
                                ),
                                "message": child_result.message,
                                "decision": child_result.decision,
                                "snapshot": snapshot,
                                "run_items": [
                                    item.to_dict()
                                    for item in [*lifecycle.decision_run_items, *run_items]
                                ],
                                "events": [event.to_dict() for event in events],
                            },
                        )
                    handoff_metadata = {
                        "agent": str(delegated_session.get("agent") or ""),
                        "sub_session_id": child_result.session_id,
                        "sub_run_id": child_result.run_id,
                        "decision": child_result.decision,
                        "model_id": child_result.model_id,
                        "tool_call_count": child_result.tool_call_count,
                        "ended_with_final_response": child_result.ended_with_final_response,
                    }
                    await sink.emit(CoreEvent(
                        name="runtime.tool.finished",
                        category="tool",
                        payload={
                            "tool_name": "sub_agent",
                            "call_id": str(delegated_session.get("parent_call_id") or ""),
                            "status": "ok",
                            "content": child_result.message,
                            "error": "",
                            "metadata": handoff_metadata,
                        },
                        session_id=event_thread_id,
                        run_id=state.run_id,
                        tags=["tool"],
                    ))
                    kernel = create_kernel(
                        kit=CoreBaseAgentKit(
                            persistent_programs=persistent_programs,
                            work_root=runtime_work_root,
                            config=CoreBaseAgentConfig(
                                agent_id=spec.id,
                                model_id=runtime_options.model_id,
                                model_display_name=_model_display(runtime_options.model_id),
                                instructions=turn_instructions or spec.instructions,
                                use_custom_system_prompt=turn_instructions is None,
                                reasoning_level=runtime_options.reasoning_level,
                                thinking_enabled=runtime_options.thinking_enabled,
                                thinking_budget=runtime_options.thinking_budget,
                                reasoning_effort=runtime_options.reasoning_effort,
                                temperature=runtime_options.temperature,
                                max_tokens=runtime_options.max_tokens,
                                capability=runtime_options.capability,
                                request_local_late_context=request_local_late_context,
                            ),
                            toolbox=toolbox,
                            plugin_agents=plugin_assembly.get("plugin_agents") or [],
                            plugin_context_files=plugin_assembly.get("plugin_context_files") or [],
                            verification_policy=kit.verification_policy(),
                        ),
                        llm_client=runtime_model_provider,  # type: ignore[arg-type]
                        state_store=runtime_state_store,
                        event_sink=sink,
                        persist_steps=True,
                        context_window_tokens=runtime_options.context_window_tokens,
                        compact_trigger_tokens=runtime_options.compact_trigger_tokens,
                        compact_limit_tokens=runtime_options.compact_limit_tokens,
                        hook_engine=plugin_assembly["hook_engine"],
                        checkpoint_coordinator=(
                            checkpoint_coordinator(runtime_work_root)
                            if callable(checkpoint_coordinator)
                            else None
                        ),
                        cancel_event_source=(
                            runtime_task_registry.get_cancel_event(thread_id)
                            if runtime_task_registry is not None
                            else None
                        ),
                        pause_event_source=(
                            runtime_task_registry.get_pause_event(thread_id)
                            if runtime_task_registry is not None
                            else None
                        ),
                        model_context_sink=model_context_sink,
                    )
                    kernel_result = await kernel.run(
                        RuntimeTurnInput(
                            user_message=(
                                "Sub-agent completed the delegated task and handed off this result:\n"
                                f"{child_result.message}"
                            ),
                            state=state,
                            run_id=state.run_id,
                            turn_id=str(state.metadata.get("turn_id") or ""),
                            guidance_attachments=attachment_resolver(thread_id, runtime_options.capability),
                            guidance_source=(
                                runtime_task_registry.guidance_source(
                                    thread_id,
                                    run_id=str(state.run_id or ""),
                                    include_metadata=True,
                                )
                                if runtime_task_registry is not None
                                else None
                            ),
                            guidance_finalizer=(
                                runtime_task_registry.guidance_finalizer(
                                    thread_id,
                                    run_id=str(state.run_id or ""),
                                    include_metadata=True,
                                )
                                if runtime_task_registry is not None
                                else None
                            ),
                            guidance_sealer=(
                                lambda: runtime_task_registry.seal_guidance(
                                    thread_id, run_id=str(state.run_id or "")
                                )
                                if runtime_task_registry is not None
                                else None
                            ),
                            # user:“最终 Step 开始后收到的所有引导，都应开启下一回合”
                            # +(主回合：自然结束的最终步不再消费引导)。
                            defer_tail_guidance=True,
                            metadata={
                                **_runtime_metadata(request.metadata),
                                **dict(request.payload.get("metadata") or {}),
                                "session_id": thread_id,
                                "goal_id": str(state.metadata.get("goal_id") or ""),
                                "data_dir": str(paths.data_dir),
                                "work_root": str(runtime_work_root),
                                "model_id": runtime_options.model_id,
                                "reasoning_level": runtime_options.reasoning_level,
                                **(
                                    {"thinking_enabled": runtime_options.thinking_enabled}
                                    if runtime_options.thinking_enabled is not None
                                    else {}
                                ),
                                **(
                                    {"thinking_budget": runtime_options.thinking_budget}
                                    if runtime_options.thinking_budget is not None
                                    else {}
                                ),
                            },
                        )
                    )
                except BaseException as exc:
                    try:
                        await _finish_runtime_resources(kernel, mcp_registry)
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        _logger.warning("Runtime cleanup failed after continuation failure", exc_info=True)
                    if not isinstance(exc, Exception):
                        raise
                    return await lifecycle.finalize_failure(exc)
                try:
                    await _finish_runtime_resources(kernel, mcp_registry)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    return await lifecycle.finalize_failure(exc)
                events = _without_approval_response_events(sink.events)
                run_items = core_events_to_run_items(events, thread_id=thread_id)
                try:
                    snapshot = await _persist_run_items(
                        run_items,
                        artifact_store=artifact_store,
                        work_root=runtime_work_root,
                        db_session_factory=db_session_factory,
                        app_event_store=app_event_store,
                        thread_snapshot_store=thread_snapshot_store,
                        app_event_hub=app_event_hub,
                    )
                except BaseException as exc:
                    return await lifecycle.finalize_failure(exc)
                if snapshot is None:
                    snapshot = core_events_to_snapshot(events, thread_id=thread_id)
                return OperationResult(
                    name=request.name,
                    status="ok" if kernel_result.decision in {"done", "wait"} else "error",
                    payload={
                        "thread_id": kernel_result.session_id,
                        "run_id": kernel_result.run_id,
                        "turn_id": str(
                            kernel_result.state.metadata.get("turn_id")
                            or f"{kernel_result.session_id}:turn:{kernel_result.run_id}"
                        ),
                        "message": kernel_result.message,
                        "decision": kernel_result.decision,
                        "snapshot": snapshot,
                        "run_items": [
                            item.to_dict()
                            for item in [*lifecycle.decision_run_items, *run_items]
                        ],
                        "events": [event.to_dict() for event in events],
                        **({"error": kernel_result.error} if kernel_result.error else {}),
                    },
                )

            if deny_without_terminal or tool_name == "question":
                # A denied main-agent tool and an answered question already
                # have their continuation and events prepared.
                pass
            elif decision.action == "guide":
                try:
                    continuation = guidance_continuation_prompt(
                        original_task=original_task,
                        tool_name=tool_name,
                        tool_args=tool_args,
                        guidance_text=decision.guidance_text,
                    )
                except BaseException as exc:
                    return await lifecycle.finalize_failure(exc)
                approval_events: list[CoreEvent] = []
            else:
                mcp_registry = None
                try:
                    # Load activated MCP servers from session state
                    approval_activated_mcp: set[str] = set()
                    if isinstance(state.metadata, dict):
                        raw = state.metadata.get("activated_mcp_servers")
                        if isinstance(raw, list):
                            approval_activated_mcp = {str(item) for item in raw}
                    plugin_assembly = assemble_core_agent_plugins(
                        data_dir=paths.data_dir,
                        work_root=runtime_work_root,
                        plugin_roots=plugin_roots,
                        context=plugin_context,
                        plugin_runtimes=getattr(plugin_operations, "plugin_runtimes", []),
                    )
                    toolbox, mcp_registry = await _build_core_runtime_toolbox(
                        work_root=runtime_work_root,
                        artifact_store=artifact_store,
                        plugin_assembly=plugin_assembly,
                        # This continuation keeps the original turn's runtime
                        # options; the toolbox refreshes permissions from the
                        # current session before executing the approved call.
                        approval_policy=approval_policy,
                        llm_client=runtime_model_provider,
                        model_id=runtime_options.model_id,
                        instructions=turn_instructions or spec.instructions,
                        context_window_tokens=runtime_options.context_window_tokens,
                        compact_trigger_tokens=runtime_options.compact_trigger_tokens,
                        compact_limit_tokens=runtime_options.compact_limit_tokens,
                        compact_retained_steps=getattr(runtime_options, "compact_retained_steps", None),
                        reasoning_level=runtime_options.reasoning_level,
                        thinking_enabled=runtime_options.thinking_enabled,
                        thinking_budget=runtime_options.thinking_budget,
                        temperature=runtime_options.temperature,
                        max_tokens=runtime_options.max_tokens,
                        sub_agent_state_store=runtime_state_store,
                        sub_agent_session_prefix=thread_id,
                        operation_catalog=catalog,
                        enable_goal_tool=goal_manager is not None,
                        enable_arrange_tool=arrange_manager is not None,
                        active_tier=active_tier,
                        tier_tools=tier_tools,
                        runtime_permissions_provider=_session_runtime_permissions_provider(
                            session_store, thread_id=thread_id, tier_tools=tier_tools
                        ),
                        active_mode=active_mode,
                        permission_preset=(runtime_snapshot or {}).get("permission_preset", "ask"),
                        activated_mcp_servers=approval_activated_mcp,
                        attachment_service=attachment_service,
                        allow_access_outside_workdir=allow_access_outside_workdir,
                        runtime_snapshot=runtime_snapshot,
                        model_context_sink=model_context_sink,
                    )
                    call = ToolCall(
                        id=str(pending_call.get("id") or ""),
                        name=tool_name,
                        arguments=tool_args,
                        metadata={
                            **(pending_call.get("metadata") if isinstance(pending_call.get("metadata"), dict) else {}),
                            "approval": {"approved": True, "auto_approved": True},
                        },
                    )
                    # user:“生成历史所有PRD的实现并给出优化spec或PRD，并执行”+(方案开工审批恢复时，以当前认领的运行状态绑定目标)。
                    stamp_tool_runtime_identity(lifecycle.state, call)
                    if decision.trust:
                        toolbox.approval_gate.trust_operation(tool_name, tool_args)
                    call = toolbox.prepare_approved_call(call)
                    tool_result = await toolbox.execute(call)
                    if call.name == "goal":
                        apply_tool_goal_activation(lifecycle.state, tool_result)
                except BaseException as exc:
                    try:
                        await _finish_runtime_resources(None, mcp_registry)
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        _logger.warning("Runtime cleanup failed after continuation failure", exc_info=True)
                    if not isinstance(exc, Exception):
                        raise
                    return await lifecycle.finalize_failure(exc)
                try:
                    await _finish_runtime_resources(None, mcp_registry)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    return await lifecycle.finalize_failure(exc)
                approved_tool = ApprovedToolExecution(
                    tool_name=call.name,
                    tool_args=call.arguments,
                    tool_content=(
                        (tool_result.content or tool_result.error)
                        + (
                            f"\nerror_code: {tool_result.error_code}"
                            if tool_result.error_code
                            else ""
                        )
                    ),
                    tool_status="completed" if tool_result.status == "ok" else "failed",
                )
                approval_events = [
                    CoreEvent(
                        name="runtime.tool.finished",
                        category="tool",
                        payload={
                            "tool_name": call.name,
                            "call_id": call.id,
                            "status": tool_result.status,
                            "content": tool_result.content or "",
                            "error": tool_result.error or "",
                            "artifacts": [artifact.to_dict() for artifact in tool_result.artifacts],
                            "metadata": tool_result.metadata if isinstance(tool_result.metadata, dict) else {},
                            **({"error_code": tool_result.error_code} if tool_result.error_code else {}),
                        },
                        session_id=thread_id,
                        run_id=state.run_id,
                        tags=["tool"],
                    )
                ]
                if tool_result.status == "failed":
                    # The approved tool *ran* and reported a failure (bad edit
                    # context, missing file, non-zero exit).  That is a
                    # correctable tool failure, not a run-level one: hand the
                    # real result back to the model and continue, exactly as
                    # the main loop does for a failure it executed itself.
                    # Ending the turn here left the user with a dead round and
                    # no way to correct the call.  Only a refused call
                    # (``blocked``) or an exception from execution itself stays
                    # terminal below.
                    try:
                        await lifecycle.persist_tool_history(
                            ChatMessage(
                                role="tool",
                                name=call.name,
                                tool_call_id=call.id,
                                content=tool_result.content or tool_result.error,
                            )
                        )
                        continuation = approved_tool_failure_continuation_prompt(
                            original_task=original_task,
                            approved_tool=approved_tool,
                        )
                    except BaseException as exc:
                        return await lifecycle.finalize_failure(exc)
                elif tool_result.status == "blocked":
                    # The call was approved while the card was open, but a
                    # permission/plugin/path boundary changed before execution.
                    # Re-running cannot succeed; hand the blocked result back
                    # and let the model choose another path or ask again.
                    try:
                        await lifecycle.persist_tool_history(
                            ChatMessage(
                                role="tool",
                                name=call.name,
                                tool_call_id=call.id,
                                content=tool_result.content or tool_result.error or "blocked",
                            )
                        )
                        continuation = approved_tool_blocked_continuation_prompt(
                            original_task=original_task,
                            tool_name=call.name,
                            tool_args=call.arguments,
                            reason=tool_result.error or tool_result.content or "blocked",
                        )
                        approval_events = [
                            CoreEvent(
                                name="runtime.tool.finished",
                                category="tool",
                                payload={
                                    "tool_name": call.name,
                                    "call_id": call.id,
                                    "status": "blocked",
                                    "content": tool_result.content or "",
                                    "error": tool_result.error or "",
                                    "artifacts": [],
                                    "metadata": (
                                        tool_result.metadata
                                        if isinstance(tool_result.metadata, dict)
                                        else {}
                                    ),
                                },
                                session_id=thread_id,
                                run_id=state.run_id,
                                tags=["tool", "blocked"],
                            )
                        ]
                    except BaseException as exc:
                        return await lifecycle.finalize_failure(exc)
                elif not approved_tool.completed:
                    return await lifecycle.finalize_failure(
                        approved_tool.tool_content,
                        tool_event=approval_events[-1],
                        tool_history=ChatMessage(
                            role="tool",
                            name=call.name,
                            tool_call_id=call.id,
                            content=tool_result.content or tool_result.error,
                        ),
                        failure_origin="tool_execution",
                    )
                else:
                    try:
                        await lifecycle.persist_tool_history(
                            ChatMessage(
                                role="tool",
                                name=call.name,
                                tool_call_id=call.id,
                                content=tool_result.content or tool_result.error,
                            )
                        )
                        continuation = approved_tool_continuation_prompt(
                            original_task=original_task,
                            approved_tool=approved_tool,
                        )
                    except BaseException as exc:
                        return await lifecycle.finalize_failure(exc)

            try:
                await persist_deferred_approval_calls()
            except BaseException as exc:
                return await lifecycle.finalize_failure(exc)

            async def approval_live_callback(event: Any) -> None:
                await _persist_core_event_live(
                    event,
                    artifact_store=artifact_store,
                    work_root=runtime_work_root,
                    thread_id=thread_id,
                    db_session_factory=db_session_factory,
                    app_event_store=app_event_store,
                    thread_snapshot_store=thread_snapshot_store,
                    write_coordinator=write_coordinator,
                    app_event_hub=app_event_hub,
                )

            sink = CollectingEventSink(
                approval_live_callback if app_event_hub is not None else None,
                should_collect=_should_collect_core_event,
            )
            mcp_registry = None
            kernel = None
            try:
                # Load activated MCP servers from session state
                continuation_activated_mcp: set[str] = set()
                if isinstance(lifecycle.state.metadata, dict):
                    raw = lifecycle.state.metadata.get("activated_mcp_servers")
                    if isinstance(raw, list):
                        continuation_activated_mcp = {str(item) for item in raw}
                plugin_assembly = assemble_core_agent_plugins(
                    data_dir=paths.data_dir,
                    work_root=runtime_work_root,
                    plugin_roots=plugin_roots,
                    context=plugin_context,
                    plugin_runtimes=getattr(plugin_operations, "plugin_runtimes", []),
                )
                toolbox, mcp_registry = await _build_core_runtime_toolbox(
                    work_root=runtime_work_root,
                    artifact_store=artifact_store,
                    plugin_assembly=plugin_assembly,
                    approval_policy=approval_policy,
                    llm_client=runtime_model_provider,
                    model_id=runtime_options.model_id,
                    instructions=turn_instructions or spec.instructions,
                    context_window_tokens=runtime_options.context_window_tokens,
                    compact_trigger_tokens=runtime_options.compact_trigger_tokens,
                    compact_limit_tokens=runtime_options.compact_limit_tokens,
                    compact_retained_steps=getattr(runtime_options, "compact_retained_steps", None),
                    reasoning_level=runtime_options.reasoning_level,
                    thinking_enabled=runtime_options.thinking_enabled,
                    thinking_budget=runtime_options.thinking_budget,
                    temperature=runtime_options.temperature,
                    max_tokens=runtime_options.max_tokens,
                    sub_agent_state_store=runtime_state_store,
                    sub_agent_session_prefix=thread_id,
                    sub_agent_event_sink=sink,
                    operation_catalog=catalog,
                    enable_goal_tool=goal_manager is not None,
                    enable_arrange_tool=arrange_manager is not None,
                    active_tier=active_tier,
                    tier_tools=tier_tools,
                    runtime_permissions_provider=_session_runtime_permissions_provider(
                        session_store, thread_id=thread_id, tier_tools=tier_tools
                    ),
                    active_mode=active_mode,
                    permission_preset=(runtime_snapshot or {}).get("permission_preset", "ask"),
                    activated_mcp_servers=continuation_activated_mcp,
                    attachment_service=attachment_service,
                    allow_access_outside_workdir=allow_access_outside_workdir,
                    runtime_snapshot=runtime_snapshot,
                    model_context_sink=model_context_sink,
                )
                kernel = create_kernel(
                    kit=CoreBaseAgentKit(
                        persistent_programs=persistent_programs,
                        work_root=runtime_work_root,
                        config=CoreBaseAgentConfig(
                            agent_id=spec.id,
                            model_id=runtime_options.model_id,
                            model_display_name=_model_display(runtime_options.model_id),
                            instructions=turn_instructions or spec.instructions,
                            use_custom_system_prompt=turn_instructions is None,
                            reasoning_level=runtime_options.reasoning_level,
                            thinking_enabled=runtime_options.thinking_enabled,
                            thinking_budget=runtime_options.thinking_budget,
                            temperature=runtime_options.temperature,
                            max_tokens=runtime_options.max_tokens,
                            capability=runtime_options.capability,
                            request_local_late_context=request_local_late_context,
                        ),
                        toolbox=toolbox,
                        plugin_agents=plugin_assembly.get("plugin_agents") or [],
                        plugin_context_files=plugin_assembly.get("plugin_context_files") or [],
                        verification_policy=kit.verification_policy(),
                        prompt_waterfall=plugin_assembly.get("prompt_waterfall"),
                    ),
                    llm_client=runtime_model_provider,  # type: ignore[arg-type]
                    state_store=runtime_state_store,
                    event_sink=sink,
                    context_window_tokens=runtime_options.context_window_tokens,
                    compact_trigger_tokens=runtime_options.compact_trigger_tokens,
                    compact_limit_tokens=runtime_options.compact_limit_tokens,
                    hook_engine=plugin_assembly["hook_engine"],
                    checkpoint_coordinator=(
                        checkpoint_coordinator(runtime_work_root)
                        if callable(checkpoint_coordinator)
                        else None
                    ),
                    cancel_event_source=(
                        runtime_task_registry.get_cancel_event(thread_id)
                        if runtime_task_registry is not None
                        else None
                    ),
                    pause_event_source=(
                        runtime_task_registry.get_pause_event(thread_id)
                        if runtime_task_registry is not None
                        else None
                    ),
                    model_context_sink=model_context_sink,
                )
                kernel_result = await kernel.run(
                    RuntimeTurnInput(
                        user_message=continuation,
                        user_content=continuation,
                        state=lifecycle.state,
                        run_id=lifecycle.state.run_id,
                        turn_id=str(lifecycle.state.metadata.get("turn_id") or ""),
                        guidance_attachments=attachment_resolver(thread_id, runtime_options.capability),
                        guidance_source=(
                            runtime_task_registry.guidance_source(
                                thread_id,
                                run_id=str(lifecycle.state.run_id or ""),
                                include_metadata=True,
                            )
                            if runtime_task_registry is not None
                            else None
                        ),
                        guidance_finalizer=(
                            runtime_task_registry.guidance_finalizer(
                                thread_id,
                                run_id=str(lifecycle.state.run_id or ""),
                                include_metadata=True,
                            )
                            if runtime_task_registry is not None
                            else None
                        ),
                        guidance_sealer=(
                            lambda: runtime_task_registry.seal_guidance(
                                thread_id, run_id=str(lifecycle.state.run_id or "")
                            )
                            if runtime_task_registry is not None
                            else None
                        ),
                        # user:“最终 Step 开始后收到的所有引导，都应开启下一回合”
                        # +(主回合：自然结束的最终步不再消费引导)。
                        defer_tail_guidance=True,
                        metadata={
                            **_runtime_metadata(request.metadata),
                            **dict(request.payload.get("metadata") or {}),
                            "session_id": thread_id,
                            "goal_id": str(lifecycle.state.metadata.get("goal_id") or ""),
                            "data_dir": str(paths.data_dir),
                            "work_root": str(runtime_work_root),
                            "model_id": runtime_options.model_id,
                            "reasoning_level": runtime_options.reasoning_level,
                            **(
                                {"thinking_enabled": runtime_options.thinking_enabled}
                                if runtime_options.thinking_enabled is not None
                                else {}
                            ),
                            **(
                                {"thinking_budget": runtime_options.thinking_budget}
                                if runtime_options.thinking_budget is not None
                                else {}
                            ),
                            "shallow_thinking_enabled": runtime_options.shallow_thinking_enabled,
                            **(
                                {"context_window_tokens": runtime_options.context_window_tokens}
                                if runtime_options.context_window_tokens is not None
                                else {}
                            ),
                        },
                    )
                )
            except BaseException as exc:
                try:
                    await _finish_runtime_resources(kernel, mcp_registry)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    _logger.warning("Runtime cleanup failed after continuation failure", exc_info=True)
                if not isinstance(exc, Exception):
                    raise
                return await lifecycle.finalize_failure(exc)
            try:
                await _finish_runtime_resources(kernel, mcp_registry)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                return await lifecycle.finalize_failure(exc)
            events = [*approval_events, *sink.events]
            try:
                run_items, snapshot, _ = await finish_turn_events(
                    events, thread_id=thread_id, work_root=runtime_work_root, publish_resumed=True,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                return await lifecycle.finalize_failure(exc)
            return OperationResult(
                name=request.name,
                status="ok" if kernel_result.decision in {"done", "wait"} else "error",
                payload={
                    "thread_id": kernel_result.session_id,
                    "run_id": kernel_result.run_id,
                    "turn_id": str(kernel_result.state.metadata.get("turn_id") or f"{kernel_result.session_id}:turn:{kernel_result.run_id}"),
                    "message": kernel_result.message,
                    "decision": kernel_result.decision,
                    "snapshot": snapshot,
                    "run_items": [
                        item.to_dict()
                        for item in [*lifecycle.decision_run_items, *run_items]
                    ],
                    "events": [event.to_dict() for event in events],
                    **({"error": kernel_result.error} if kernel_result.error else {}),
                },
            )
        return OperationResult(
            name=request.name,
            status="error",
            payload={"error": "approval.respond requires a runtime with a pending approval"},
        )

    def owned_command_host():
        context = getattr(catalog, "plugin_context", None)
        return context.service("command_extensions") if context is not None else None

    def merge_owned_commands(commands, payload):
        # user:“宿主能力补齐和接口完善与文档更新”+(目录与执行均实时合并同一份受管贡献，避免只在发现页可见却无法执行)。
        host = owned_command_host()
        session_id = str(payload.get("thread_id") or payload.get("threadId") or payload.get("session_id") or payload.get("sessionId") or "").strip()
        return host.merge_catalog(commands, session_id=session_id) if host is not None else commands

    async def command_catalog(request: OperationRequest) -> OperationResult:
        work_root = request.payload.get("work_root") or request.payload.get("workRoot") or paths.work_root
        # user:“setup/constant 打不开了”+(命令目录要扫技能目录、读插件清单、解析 JSON，
        # 这些同步文件工作不能再跑在事件循环上：一次冷扫描曾阻塞 39.8 秒，
        # 健康检查、会话读取全部跟着排队。放进工作线程，事件循环继续服务)。
        try:
            commands = await read_composer_commands(work_root)
        except RuntimeError as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(
            name="command.catalog",
            payload={"commands": [command.to_dict() for command in merge_owned_commands(commands, request.payload)]},
        )

    async def command_execute(request: OperationRequest) -> OperationResult:
        thread_id = str(
            request.payload.get("thread_id")
            or request.payload.get("threadId")
            or request.payload.get("session_id")
            or request.payload.get("sessionId")
            or ""
        ).strip()
        command = normalize_command_name(request.payload.get("command"))
        if not thread_id or not command:
            return OperationResult(
                name=request.name,
                status="error",
                payload={"error": "thread_id and command are required"},
            )
        # 同 command_catalog：执行命令也要建目录，同样不能堵事件循环。
        try:
            available_commands = await read_composer_commands(
                request.payload.get("work_root") or request.payload.get("workRoot") or paths.work_root
            )
        except RuntimeError as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        available = {
            item.name: item
            for item in merge_owned_commands(available_commands, request.payload)
        }
        definition = available.get(command)
        if definition is None:
            return OperationResult(
                name=request.name,
                status="error",
                payload={"error": f"Command not available: {command}"},
            )
        if definition.kind != "action":
            return OperationResult(
                name=request.name,
                status="error",
                payload={"error": f"Command is not executable as an action: {command}"},
            )
        arguments = str(
            request.payload.get("arguments")
            if request.payload.get("arguments") is not None
            else request.payload.get("args") or ""
        ).strip()
        if arguments and not definition.accepts_args:
            return OperationResult(
                name=request.name,
                status="error",
                payload={"error": f"Command does not accept arguments: {command}"},
            )
        handlers = dict(command_action_handlers or {})
        if definition.metadata.get("owned_command_token"):
            # user:“宿主能力补齐和接口完善与文档更新”+(命令保持既有用户动作通道，注册令牌和租约阻止停用后或替换后误调用)。
            if request.payload.get("attachments") or request.payload.get("images") or request.payload.get("files"):
                return OperationResult(name=request.name, status="error", payload={"error": "Dynamic commands do not accept attachments"})
            async def owned_action(thread_id: str, work_root: str = "", arguments: str = "", **_: Any):
                host = owned_command_host()
                result = await host.dispatch(definition.metadata["owned_command_token"], name=command,
                    session_id=thread_id, arguments=arguments, work_root=work_root)
                if result.status == "error":
                    raise RuntimeError(result.text or "Plugin command failed")
                return {"plugin_name": definition.metadata["plugin_name"], "status": result.status, "text": result.text}
            handlers[command] = owned_action
        elif definition.source == "plugin":
            async def plugin_action(arguments: str = "", **_: Any) -> dict[str, Any]:
                metadata = dict(definition.metadata)
                operation_name = str(metadata.get("operation") or "").strip()
                operation_payload = dict(metadata.get("payload") or {})
                if arguments:
                    operation_payload["arguments"] = arguments
                operation_result: dict[str, Any] | None = None
                if operation_name:
                    if not catalog.has(operation_name):
                        raise RuntimeError(f"Plugin command operation is unavailable: {operation_name}")
                    executed = await catalog.execute(
                        operation_name,
                        operation_payload,
                        metadata={"source": "plugin_composer_command", "plugin": metadata.get("plugin_name")},
                    )
                    if executed.status != "ok":
                        raise RuntimeError(str(executed.payload.get("error") or executed.status))
                    operation_result = dict(executed.payload)
                effects = metadata.get("effects")
                return {
                    "plugin_id": metadata.get("plugin_id"),
                    "plugin_name": metadata.get("plugin_name"),
                    **({"operation": operation_result} if operation_result is not None else {}),
                    **({"effects": effects} if isinstance(effects, list) else {}),
                }

            handlers.setdefault(command, plugin_action)
        async def goal_action(thread_id: str, arguments: str = "", **_: Any) -> dict[str, Any]:
            if goal_manager is None:
                raise RuntimeError("Goal storage is not configured")
            text = str(arguments or "").strip()
            active = next(
                (
                    item for item in reversed(await goal_manager.list(thread_id=thread_id))
                    if item.status in {"pending", "active", "blocked"}
                ),
                None,
            )
            if not text:
                return {"goal": active.to_dict() if active is not None else None}
            if text.lower() == "cancel":
                if active is None:
                    return {"goal": None}
                cancelled = await goal_manager.update(
                    active.id,
                    status="archived",
                    status_reason="cancelled by user command",
                )
                return {"goal": cancelled.to_dict()}
            if active is not None and active.objective == text and active.metadata.get("initial_turn_id"):
                goal = active
                if goal.status != "pending":
                    return {"goal": goal.to_dict(), "turn": {"turn_id": goal.metadata["initial_turn_id"], "replayed": True}}
            else:
                try:
                    goal = await goal_manager.create(thread_id=thread_id, objective=text, awaiting_admission=True)
                except ValueError:
                    # The persistent insert may race with the same click in a second client.
                    goal = next((row for row in reversed(await goal_manager.list(thread_id=thread_id))
                                 if row.status != "archived" and row.objective == text and row.metadata.get("initial_turn_id")), None)
                    if goal is None:
                        raise
                    if goal.status != "pending":
                        return {"goal": goal.to_dict(), "turn": {"turn_id": goal.metadata["initial_turn_id"], "replayed": True}}
            turn_id = goal.metadata["initial_turn_id"]
            failure = ""
            try:
                started = await catalog.execute(
                    "turn.start",
                    {
                        "thread_id": thread_id, "turn_id": turn_id, "run_id": turn_id,
                        "message": text, "goal_id": goal.id,
                        **({"work_root": request.payload.get("work_root")} if request.payload.get("work_root") else {}),
                    },
                    metadata={"source": "composer_command"},
                )
                if started.status == "error":
                    failure = str(started.payload.get("error") or "目标回合未完成")
            except Exception as error:
                failure = str(error) or type(error).__name__
            if failure:
                try:
                    await goal_manager.note_start_failure(goal.id, turn_id, failure)
                except RuntimeError:
                    # A second client may have crossed the start boundary in the meantime.
                    pass
                observed = await goal_manager.get(goal.id)
                if observed is not None and observed.status == "pending":
                    raise RuntimeError(f"目标已保存但尚未启动。重发原目标可继续：{failure}")
                raise RuntimeError(failure)
            observed = await goal_manager.get(goal.id)
            return {"goal": (observed or goal).to_dict(), "turn": started.payload}

        handlers.setdefault("goal", goal_action)
        handlers.setdefault(
            "compact",
            lambda thread_id, on_event=None: compact_runtime_history(
                runtime_state_store=runtime_state_store,
                thread_id=thread_id,
                llm_client=model_provider if _is_llm_client(model_provider) else None,  # type: ignore[arg-type]
                model=_background_scene_model(),
                on_event=on_event,
            ),
        )

        async def fork_action(thread_id: str, arguments: str = "", **_: Any) -> dict[str, Any]:
            del arguments
            if not catalog.has("session.fork"):
                raise RuntimeError("session.fork operation is unavailable")
            forked = await catalog.execute(
                "session.fork",
                {"thread_id": thread_id},
                metadata={"source": "composer_command"},
            )
            if forked.status != "ok":
                raise RuntimeError(str(forked.payload.get("error") or "session.fork failed"))
            return dict(forked.payload)

        handlers.setdefault("fork", fork_action)
        try:
            on_event = request.payload.get("_on_event")
            result = await execute_command_action(
                command=command,
                thread_id=thread_id,
                work_root=str(request.payload.get("work_root") or request.payload.get("workRoot") or paths.work_root),
                arguments=arguments,
                handlers=handlers,
                on_event=on_event if callable(on_event) else None,
            )
        except (LookupError, RuntimeError, TypeError, ValueError) as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(name=request.name, payload={"result": result})

    catalog.register("turn.start", turn_start)
    catalog.register("approval.respond", approval_respond)
    catalog.register("command.catalog", command_catalog)
    catalog.register("command.execute", command_execute)
    if db_session_factory is not None:
        register_checkpoint_operations(
            catalog,
            session_factory=db_session_factory,  # type: ignore[arg-type]
            default_work_root=paths.work_root,
            app_event_store=app_event_store,
            thread_snapshot_store=thread_snapshot_store,
            app_event_hub=app_event_hub,
        )
    from lamtools_core.plugin_system.context import PluginContext
    from lamtools_core.tool.approval import ApprovalGate
    from lamtools_core.tool.permission import ASK_USER

    plugin_permission_service = ApprovalGate(
        work_root=Path(paths.work_root),
        tool_permissions={"run_command": ASK_USER},
    )

    async def emit_plugin_event(event: Any) -> None:
        event_thread_id = str(getattr(event, "thread_id", "") or paths.work_root)
        await _persist_core_event_live(
            event,
            artifact_store=artifact_store,
            work_root=paths.work_root,
            thread_id=event_thread_id,
            db_session_factory=db_session_factory,
            app_event_store=app_event_store,
            thread_snapshot_store=thread_snapshot_store,
            app_event_hub=app_event_hub,
        )

    def plugin_sub_agent_runner_factory(*, work_root: str | Path | None = None) -> Any:
        """Provide a host-owned sub-agent runner to plugin backends on demand."""
        from lamtools_core.tool.sub_agent_runner import KernelSubAgentRunner

        plugin_assembly = assemble_core_agent_plugins(
            data_dir=paths.data_dir,
            work_root=paths.work_root,
            plugin_roots=plugin_roots,
            context=plugin_context,
            plugin_runtimes=getattr(plugin_operations, "plugin_runtimes", []),
        )
        skill_runtime = create_skill_runtime(
            plugin_skill_roots=plugin_assembly.get("skill_roots") or [],
            plugin_skill_modes=plugin_assembly.get("skill_modes") or {},
            runtime_skills=_plugin_skill_provider(plugin_assembly),
        )
        plugin_tooling = _plugin_toolbox_contributions(plugin_assembly)

        from .runtime_permissions import load_global_runtime_controls
        controls = load_global_runtime_controls()
        return KernelSubAgentRunner(
            work_root=Path(work_root) if work_root else paths.work_root,
            llm_client=model_provider,
            model_id=_background_scene_model(),
            # user:“把 MCP 从 toolbox 里面拿出去，通过 command 运行”+(后台入口同样交给命令服务装配，连接归单轮所有)。
            mcp_config_files=plugin_assembly.get("mcp_files") or [],
            approval_policy="require",
            permission_preset=controls["permission_preset"],
            active_tier=controls["base_tier"],
            allow_access_outside_workdir=bool(controls["base_allow_access_outside_workdir"]),
            session_prefix="plugin-sub-agent",
            state_store=runtime_state_store,
            artifact_store=artifact_store,
            loaded_skill_roots=skill_runtime.roots,
            skill_registry=skill_runtime.registry,
            plugin_tool_specs=plugin_tooling["specs"],
            skill_state_store=SkillStateStore(Path(paths.data_dir) / "skill_state.json"),
            plugin_tool_handlers=plugin_tooling["handlers"],
            plugin_tool_providers=plugin_tooling["providers"],
            plugin_mode_tool_sets=plugin_tooling["mode_tool_sets"],
            plugin_availability=plugin_tooling["availability"],
            agent_presets=plugin_assembly.get("agent_presets"),
            prompt_waterfall=plugin_assembly.get("prompt_waterfall"),
        )

    async def plugin_run_profile(
        *,
        profile: str,
        task: str,
        agent: str = "",
        **kwargs: Any,
    ) -> Any:
        """Resolve a declared run profile and start one headless sub-agent round."""
        from lamtools_core.app.base_agent import default_core_agent_plugin_roots
        from lamtools_core.plugin_system import resolve_profile, shared_host

        roots = (
            [Path(item) for item in plugin_roots]
            if plugin_roots
            else default_core_agent_plugin_roots(paths.work_root)
        )
        host = shared_host(roots=roots, state_path=Path(paths.data_dir) / "plugin-system.jsonc")
        spec = resolve_profile(host.discover(), profile)
        runner = plugin_sub_agent_runner_factory()
        return await runner.run(
            task=task,
            agent=agent or spec.profile,
            profile_spec=spec,
            **kwargs,
        )

    plugin_context = PluginContext(
        work_root=Path(paths.work_root),
        data_dir=Path(paths.data_dir),
        operation_catalog=catalog,
        permission_service=plugin_permission_service,
        event_bus=app_event_hub,
        runtime_task_registry=runtime_task_registry,
        llm_client=model_provider,
        event_sink=emit_plugin_event,
        services={
            "session_store": session_store,
            "sub_agent_runner": None,
            "sub_agent_runner_factory": plugin_sub_agent_runner_factory,
            "run_profile": plugin_run_profile,
        },
    )
    plugin_operations = build_core_plugin_operation_catalog(
        data_dir=paths.data_dir,
        work_root=paths.work_root,
        plugin_roots=plugin_roots,
        context=plugin_context,
        start_lifecycle=start_plugin_lifecycle,
    )
    # Mount the complete plugin operation surface once. The plugin catalog
    # keeps disabled operations registered behind availability guards,
    # allowing a live enable transition to expose them without rebuilding the
    # outer Core catalog. The outer wrapper applies the same guard, while
    # list and has still hide unavailable operations from clients.
    for operation_name in plugin_operations.registered():
        # plugin.system.* 与 plugin.market.* 由外层自己注册，内层已经挂过一次，不能重复。
        if operation_name.startswith(("plugin.system.", "plugin.market.")):
            continue
        operation_owner = plugin_operations.owner_of(operation_name)
        async def execute_plugin_operation(
            request: OperationRequest,
            name: str = operation_name,
        ) -> OperationResult:
            return await plugin_operations.execute(name, request.payload, metadata=request.metadata)

        catalog.register(
            operation_name,
            execute_plugin_operation,
            owner=operation_owner,
            availability=(
                (lambda name=operation_name: plugin_operations.has(name))
                if operation_owner
                else None
            ),
        )
    # The redesigned plugin system runs alongside the legacy catalog during the
    # rewrite. Its ledger is separate so the preview page cannot flip the
    # enablement of a plugin the legacy system is still assembling.
    from lamtools_core.app.base_agent import default_core_agent_plugin_roots
    from lamtools_core.plugin_system import PluginHost
    from lamtools_core.plugin_system.operations import register_plugin_system_operations

    # 内层插件目录已经建过同一份 v2 宿主和后端管理器；复用它，
    # 否则启用插件只会改账本，后端不会起来。
    plugin_system_host = getattr(plugin_operations, "plugin_system_host", None)
    if plugin_system_host is None:
        from lamtools_core.plugin_system import shared_host

        plugin_system_host = shared_host(
            roots=(
                [Path(item) for item in plugin_roots]
                if plugin_roots
                else default_core_agent_plugin_roots(paths.work_root)
            ),
            state_path=Path(paths.data_dir) / "plugin-system.jsonc",
        )
    # user:“重启，我看”+(启动路径里 base_agent 已经注册过同一份插件操作；跳过重复注册，避免 plugin.market.list 冲突导致后端退出)。
    if "plugin.system.list" not in catalog.registered():
        register_plugin_system_operations(catalog, plugin_system_host)

    # user:“我们提供了 new chat 接口吗？或者 profile 接口？”+运行档的只读 RPC：
    # 插件和界面不再只能靠 CLI 或 import 宿主内部模块来发现/解析运行档。
    from dataclasses import asdict
    from lamtools_core.plugin_system import available_profiles, resolve_profile

    def _profile_payload(spec: Any) -> dict[str, Any]:
        payload = asdict(spec)
        for key in ("tools", "mcp_servers", "mcp_tools", "skills", "approved_tools"):
            payload[key] = list(payload.get(key) or ())
        return payload

    async def profile_list(request: OperationRequest) -> OperationResult:
        specs = available_profiles(plugin_system_host.discover())
        return OperationResult(
            name=request.name,
            payload={"profiles": [_profile_payload(spec) for spec in specs]},
        )

    async def profile_resolve(request: OperationRequest) -> OperationResult:
        payload = request.payload if isinstance(request.payload, dict) else {}
        name = str(payload.get("name") or payload.get("profile") or "")
        try:
            spec = resolve_profile(plugin_system_host.discover(), name)
        except ValueError as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(name=request.name, payload={"profile": _profile_payload(spec)})

    if not catalog.has("profile.list"):
        catalog.register("profile.list", profile_list, owner="profile")
    if not catalog.has("profile.resolve"):
        catalog.register("profile.resolve", profile_resolve, owner="profile")

    # user:“wiki 内置进 library，作为第四项”+只读文档集经操作通道出。
    # user:“建议以左侧以窄栏显示文件层级”+README 的目录结构随列表一起给出，UI 直接渲染层级。
    from lamtools_core.app.wiki_library import read_wiki_article, scan_wiki, wiki_tree

    async def library_wiki_list(request: OperationRequest) -> OperationResult:
        articles = await asyncio.to_thread(scan_wiki)
        navigation = await asyncio.to_thread(wiki_tree, articles)
        return OperationResult(name=request.name, payload={"articles": articles, "navigation": navigation})

    async def library_wiki_read(request: OperationRequest) -> OperationResult:
        payload = request.payload if isinstance(request.payload, dict) else {}
        try:
            article = await asyncio.to_thread(read_wiki_article, str(payload.get("slug") or ""))
        except ValueError as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
        return OperationResult(name=request.name, payload=article)

    from lamtools_core.tool.operation_trust import OperationTrustStore

    async def trust_list(request: OperationRequest) -> OperationResult:
        return OperationResult(name=request.name, payload={"entries": OperationTrustStore().list()})

    async def trust_revoke(request: OperationRequest) -> OperationResult:
        key = str(request.payload.get("key") or "")
        if not key:
            return OperationResult(name=request.name, status="error", payload={"error": "key is required"})
        OperationTrustStore().revoke(key)
        return OperationResult(name=request.name, payload={"revoked": True})

    catalog.register("permissions.trust.list", trust_list, owner="permissions")
    catalog.register("permissions.trust.revoke", trust_revoke, owner="permissions")
    catalog.register("library.wiki.list", library_wiki_list, owner="library")
    catalog.register("library.wiki.read", library_wiki_read, owner="library")
    catalog.plugin_system_host = plugin_system_host
    catalog.plugin_context = plugin_context
    catalog.plugin_runtimes = getattr(plugin_operations, "plugin_runtimes", [])
    from lamtools_core.sub_agent_supervisor import register_sub_agent_lifecycle_operations

    register_sub_agent_lifecycle_operations(
        catalog,
        runner_factory=plugin_sub_agent_runner_factory,
        data_dir=paths.data_dir,
    )
    return catalog


def _is_llm_client(value: Any) -> bool:
    return callable(getattr(value, "complete", None)) and callable(getattr(value, "stream", None))


def _work_root_from_request(paths: CoreAgentPaths, request: OperationRequest) -> Path:
    payload = request.payload if isinstance(request.payload, dict) else {}
    metadata = request.metadata if isinstance(request.metadata, dict) else {}
    supplied = (
        payload.get("work_root")
        or payload.get("workRoot")
        or metadata.get("work_root")
        or metadata.get("workRoot")
    )
    return Path(supplied or paths.work_root).expanduser().resolve()


async def _resolve_turn_work_root(
    paths: CoreAgentPaths, request: OperationRequest, *, thread_id: str,
    session_store: Any, runtime_state_store: Any,
) -> Path:
    """Prefer the session's project to the process default when a caller omits it."""
    payload = request.payload if isinstance(request.payload, dict) else {}
    metadata = request.metadata if isinstance(request.metadata, dict) else {}
    if payload.get("work_root") or payload.get("workRoot") or metadata.get("work_root") or metadata.get("workRoot"):
        return _work_root_from_request(paths, request)
    session = session_store.get(thread_id)
    if inspect.isawaitable(session):
        session = await session
    bound_metadata = getattr(session, "metadata", None)
    if isinstance(bound_metadata, dict) and bound_metadata.get("work_root"):
        return Path(bound_metadata["work_root"]).expanduser().resolve()
    # Low-level CLI callers may have a runtime session without a project
    # catalog record. Keep their existing root rather than resetting it.
    state = await runtime_state_store.get(thread_id)
    state_metadata = getattr(state, "metadata", None)
    if isinstance(state_metadata, dict) and state_metadata.get("work_root"):
        return Path(state_metadata["work_root"]).expanduser().resolve()
    return _work_root_from_request(paths, request)


def _work_root_from_state(paths: CoreAgentPaths, state: Any) -> Path:
    metadata = state.metadata if isinstance(getattr(state, "metadata", None), dict) else {}
    return Path(metadata.get("work_root") or paths.work_root).expanduser().resolve()


def _session_runtime_permissions_provider(
    session_store: Any,
    *,
    thread_id: str,
    tier_tools: dict[str, Any] | None,
) -> Callable[[], Mapping[str, Any] | None] | None:
    """Build a synchronous view of the current session permission state."""
    getter = getattr(session_store, "runtime_preferences", None)
    if not callable(getter) or not thread_id:
        return None

    def current() -> Mapping[str, Any] | None:
        preferences = getter(thread_id)
        if not isinstance(preferences, Mapping):
            return None
        # Resolved live (not from a cached snapshot) so flipping the global
        # out-of-workspace switch reaches running sessions on their next tool.
        resolved = resolve_session_permissions(
            preset=preferences.get("permission_preset"),
            base_tier=preferences.get("base_tier"),
            base_allow_access_outside_workdir=preferences.get(
                "base_allow_access_outside_workdir"
            ),
            tier_tools=tier_tools,
        )
        return {
            "permission_preset": resolved.permission_preset,
            "approval_policy": resolved.approval_policy,
            "active_tier": resolved.active_tier,
            "tier_tools": resolved.tier_tools,
            "allow_access_outside_workdir": resolved.allow_access_outside_workdir,
        }

    return current



def _effective_imagegen_config(
    imagegen_config: dict[str, Any] | None,
    plugin_assembly: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Use the caller's config, or read the saved one when it was not passed.

    Turn payloads, queue dispatches, goal continuations and approval rebuilds
    do not all carry imagegen_config. Treating "not passed" as "disabled" made
    generate_image appear and disappear between turns, changing the tool array
    and invalidating the cached prefix.
    """
    if isinstance(imagegen_config, dict):
        return imagegen_config
    data_dir = plugin_assembly.get("data_dir") if isinstance(plugin_assembly, Mapping) else None
    return _resolve_imagegen_config(data_dir)


def _resolve_imagegen_config(data_dir: Any) -> dict[str, Any] | None:
    """Resolve the imagegen settings for a toolbox rebuilt outside turn.start.

    The approval continuation does not receive the original turn payload, and
    its internal operation catalog does not expose settings.get. Read the same
    plugins/imagegen.jsonc the settings page writes; otherwise `generate_image`
    is treated as disabled and disappears from the tool array, invalidating the
    cached prefix.
    """
    if not data_dir:
        return None
    try:
        from lamtools_core.config.imagegen_store import load_imagegen_config

        value = load_imagegen_config(data_dir)
    except Exception:
        return None
    return value if isinstance(value, dict) else None


def _runtime_snapshot_from_payload(payload: Mapping[str, Any]) -> dict[str, Any] | None:
    """Normalize the accepted turn snapshot before live permission overlays.

    The live operation normally supplies a canonical ``runtime_snapshot``.
    Direct/legacy callers may still send the old expanded fields; those are
    retained as a compatibility path and are never allowed to override a
    valid snapshot.
    """
    raw = payload.get("runtime_snapshot")
    if isinstance(raw, dict):
        permissions = permissions_from_snapshot(raw)
        if permissions is None:
            return None
        snapshot = build_runtime_snapshot(
            permissions=permissions,
            active_mode=(
                str(raw.get("active_mode") or "").strip()
                if raw.get("active_mode") is not None
                else None
            ),
        )
        for key in _RUNTIME_OPTION_KEYS:
            if key in raw and raw[key] is not None:
                snapshot[key] = deepcopy(raw[key])
        if raw.get("auxiliary_read_only") is True:
            # The hard cap and bound source must survive approval reconstruction.
            for key in ("auxiliary_read_only", "auxiliary_parent_session_id", "auxiliary_additional_information", "instructions", "request_local_late_context"):
                if key in raw:
                    snapshot[key] = deepcopy(raw[key])
        return snapshot

    # Old internal callers already provide the resolved fields.  Preserve
    # their semantics while making the values available to state/continuation
    # code under one name.
    has_legacy = any(
        key in payload
        for key in (
            "approval_policy",
            "active_tier",
            "tier_tools",
            "allow_access_outside_workdir",
            "permission_preset",
        )
    )
    if not has_legacy:
        return None
    raw_preset = payload.get("permission_preset")
    if raw_preset is not None:
        try:
            permissions = resolve_session_permissions(
                preset=raw_preset,
                base_tier=payload.get("active_tier") or "full_edit",
                base_allow_access_outside_workdir=payload.get(
                    "allow_access_outside_workdir", False
                ),
                tier_tools=payload.get("tier_tools"),
            )
        except ValueError:
            return None
        snapshot = build_runtime_snapshot(
            permissions=permissions,
            active_mode=(
                str(payload.get("active_mode") or "").strip()
                if payload.get("active_mode") is not None
                else None
            ),
        )
    else:
        snapshot = {
            "permission_preset": "auto"
            if payload.get("approval_policy") == "auto_approve"
            else "ask",
            "active_tier": payload.get("active_tier"),
            "tier_tools": deepcopy(payload.get("tier_tools")),
            "approval_policy": payload.get("approval_policy") or "require",
            "allow_access_outside_workdir": bool(
                payload.get("allow_access_outside_workdir")
            ),
            "active_mode": payload.get("active_mode"),
        }
    for key in _RUNTIME_OPTION_KEYS:
        if key in payload and payload[key] is not None:
            snapshot[key] = deepcopy(payload[key])
    return snapshot


async def _inherit_turn_model(
    spec: CoreAgentSpec,
    *,
    request: OperationRequest,
    runtime_state_store: Any,
    model_provider: Any = None,
    work_root: str | Path | None = None,
) -> tuple[CoreAgentSpec, str | None]:
    """Pick the model this turn runs, or explain why it cannot.

    Resolution order (never a silent substitution to an unrelated provider):

    1. an explicit model named by the caller (recorded as the scene's current
       model so the *next* turn in the scene inherits it);
    2. the session's own last-used model (what the previous turn actually ran);
    3. the same scene's most recently used model, with a visible notice when
       the scene's first choice is gone and a different same-scene model is
       used instead.

    When nothing resolves the turn fails with a clear message instead of
    running some other model the UI never showed.

    Hosts that inject their own LLM client (the config-routing client is the
    one that reads the jsonc config) keep whatever model id they were built
    with — this contract governs the config-file-driven product path.
    """
    from lamtools_core.config.model_selection import (
        SCENE_CHAT,
        ModelResolutionError,
        model_is_usable,
        record_model_notice,
        remember_and_resolve,
        remember_scene_model,
        resolve_scene_model,
    )
    from lamtools_core.config.model_store import ModelStore

    if not getattr(model_provider, "uses_config_routing", False):
        return spec, None
    payload = request.payload if isinstance(request.payload, dict) else {}
    metadata = request.metadata if isinstance(request.metadata, dict) else {}
    scene = str(payload.get("scene") or metadata.get("scene") or SCENE_CHAT).strip() or SCENE_CHAT
    requested = str(
        payload.get("model_id")
        or payload.get("modelId")
        or metadata.get("model_id")
        or ""
    ).strip()
    scoped_root = str(work_root) if work_root else None
    if requested:
        try:
            resolution = remember_and_resolve(scene, requested, work_root=scoped_root)
        except ModelResolutionError as exc:
            return spec, str(exc)
        return replace(spec, default_model=resolution.model_id), None

    session_model = await _session_last_used_model(runtime_state_store, request)
    if session_model:
        model = ModelStore().get_sync(session_model, work_root=scoped_root)
        if model is not None and model_is_usable(model, work_root=scoped_root):
            remember_scene_model(scene, model.id)
            return replace(spec, default_model=model.id), None
    try:
        resolution = resolve_scene_model(scene, work_root=scoped_root)
    except ModelResolutionError as exc:
        return spec, str(exc)
    if resolution.notice:
        record_model_notice(resolution.notice)
    return replace(spec, default_model=resolution.model_id), None


def _background_scene_model() -> str:
    """Resolve the background preference or a recent usable chat model."""
    from lamtools_core.config.model_selection import SCENE_BACKGROUND, ModelResolutionError, resolve_scene_model

    try:
        return resolve_scene_model(SCENE_BACKGROUND).model_id
    except ModelResolutionError:
        return ""


async def _session_last_used_model(runtime_state_store: Any, request: OperationRequest) -> str:
    """Return the model the session's previous turn actually used (or "")."""
    if runtime_state_store is None:
        return ""
    payload = request.payload if isinstance(request.payload, dict) else {}
    metadata = request.metadata if isinstance(request.metadata, dict) else {}
    thread_id = str(
        payload.get("thread_id")
        or payload.get("session_id")
        or metadata.get("session_id")
        or ""
    ).strip()
    if not thread_id:
        return ""
    try:
        state = await runtime_state_store.get(thread_id)
    except Exception:
        return ""
    if state is None:
        return ""
    state_metadata = getattr(state, "metadata", None)
    if not isinstance(state_metadata, dict):
        return ""
    snapshot = state_metadata.get("runtime_snapshot")
    if isinstance(snapshot, dict):
        model = str(snapshot.get("model_id") or "").strip()
        if model:
            return model
    return str(state_metadata.get("model_id") or "").strip()


def _runtime_options_from_request(
    spec: CoreAgentSpec, request: OperationRequest, work_root: str | Path | None = None,
    *, resolved_model_id: str = "",
) -> CoreAgentRuntimeOptions:
    payload = request.payload if isinstance(request.payload, dict) else {}
    metadata = request.metadata if isinstance(request.metadata, dict) else {}
    model_id = str(
        resolved_model_id or payload.get("model_id")
        or payload.get("modelId")
        or metadata.get("model_id")
        or spec.default_model
        or ""
    )
    reasoning_level = str(
        payload.get("reasoning_level")
        or payload.get("reasoningLevel")
        or metadata.get("reasoning_level")
        or metadata.get("reasoningLevel")
        or spec.metadata.get("reasoning_level")
        or ""
    ).strip()
    thinking_enabled = _optional_bool(
        payload.get("thinking_enabled"),
        payload.get("thinkingEnabled"),
        metadata.get("thinking_enabled"),
        spec.metadata.get("thinking_enabled"),
    )
    thinking_budget = _optional_int(
        payload.get("thinking_budget"),
        payload.get("thinkingBudget"),
        metadata.get("thinking_budget"),
        spec.metadata.get("thinking_budget"),
    )
    reasoning_effort = str(
        payload.get("reasoning_effort")
        or payload.get("reasoningEffort")
        or metadata.get("reasoning_effort")
        or spec.metadata.get("reasoning_effort")
        or ""
    )
    reasoning_level = reasoning_level_from_legacy(
        reasoning_level=reasoning_level,
        thinking_enabled=thinking_enabled,
        reasoning_effort=reasoning_effort,
        fallback="off",
    ) if reasoning_level or thinking_enabled is not None or reasoning_effort else ""
    shallow_thinking_enabled = bool(
        _optional_bool(
            payload.get("shallow_thinking_enabled"),
            payload.get("shallowThinkingEnabled"),
            metadata.get("shallow_thinking_enabled"),
            spec.metadata.get("shallow_thinking_enabled"),
        )
    )
    from lamtools_core.cli_commands.config import active_gguf_context

    # A previously persisted 8K limit (or an older UI's request) must not
    # compact a live GGUF turn before its actual engine window fills.
    context_window_tokens = active_gguf_context(model_id, work_root=work_root) or _optional_int(
        payload.get("context_window_tokens"),
        payload.get("contextWindowTokens"),
        payload.get("context_window"),
        metadata.get("context_window_tokens"),
        metadata.get("contextWindowTokens"),
        metadata.get("context_window"),
        spec.metadata.get("context_window"),
    )
    max_tokens = _optional_int(
        payload.get("max_tokens"), payload.get("maxTokens"), metadata.get("max_tokens")
    )
    temperature = _optional_float(
        payload.get("temperature"), metadata.get("temperature")
    )
    compact_trigger_tokens = _optional_int(
        payload.get("compact_trigger_tokens"),
        payload.get("compactTriggerTokens"),
        metadata.get("compact_trigger_tokens"),
    )
    compact_limit_tokens = _optional_int(
        payload.get("compact_limit_tokens"),
        payload.get("compactLimitTokens"),
        metadata.get("compact_limit_tokens"),
    )
    return CoreAgentRuntimeOptions(
        model_id=model_id,
        reasoning_level=reasoning_level,
        thinking_enabled=thinking_enabled,
        thinking_budget=thinking_budget,
        reasoning_effort=reasoning_effort,
        shallow_thinking_enabled=shallow_thinking_enabled,
        context_window_tokens=context_window_tokens,
        max_tokens=max_tokens,
        temperature=0.2 if temperature is None else temperature,
        compact_trigger_tokens=compact_trigger_tokens,
        compact_limit_tokens=compact_limit_tokens,
        capability=resolve_model_capability(model_id, work_root=work_root),
    )


def _runtime_options_from_state(spec: CoreAgentSpec, state: Any, work_root: str | None = None) -> CoreAgentRuntimeOptions:
    metadata = state.metadata if isinstance(getattr(state, "metadata", None), dict) else {}
    runtime_snapshot = metadata.get("runtime_snapshot")
    snapshot = runtime_snapshot if isinstance(runtime_snapshot, dict) else {}
    model_id = str(snapshot.get("model_id") or metadata.get("model_id") or spec.default_model or "")
    from lamtools_core.cli_commands.config import active_gguf_context

    temperature = _optional_float(metadata.get("temperature"))
    reasoning_level = str(snapshot.get("reasoning_level") or metadata.get("reasoning_level") or "").strip()
    thinking_enabled = _optional_bool(
        snapshot.get("thinking_enabled"), metadata.get("thinking_enabled"), spec.metadata.get("thinking_enabled")
    )
    thinking_budget = _optional_int(
        snapshot.get("thinking_budget"), metadata.get("thinking_budget"), spec.metadata.get("thinking_budget")
    )
    reasoning_effort = str(snapshot.get("reasoning_effort") or metadata.get("reasoning_effort") or "")
    reasoning_level = reasoning_level_from_legacy(
        reasoning_level=reasoning_level,
        thinking_enabled=thinking_enabled,
        reasoning_effort=reasoning_effort,
        fallback="off",
    ) if reasoning_level or thinking_enabled is not None or reasoning_effort else ""
    return CoreAgentRuntimeOptions(
        model_id=model_id,
        reasoning_level=reasoning_level,
        thinking_enabled=thinking_enabled,
        thinking_budget=thinking_budget,
        reasoning_effort=reasoning_effort,
        shallow_thinking_enabled=bool(
            _optional_bool(
                snapshot.get("shallow_thinking_enabled"),
                metadata.get("shallow_thinking_enabled"),
                spec.metadata.get("shallow_thinking_enabled"),
            )
        ),
        context_window_tokens=active_gguf_context(model_id, work_root=work_root) or _optional_int(
            snapshot.get("context_window_tokens"),
            metadata.get("context_window_tokens"),
            metadata.get("context_window"),
        ),
        max_tokens=_optional_int(snapshot.get("max_tokens"), metadata.get("max_tokens")),
        temperature=(
            _optional_float(snapshot.get("temperature"))
            if _optional_float(snapshot.get("temperature")) is not None
            else 0.2 if temperature is None else temperature
        ),
        compact_trigger_tokens=_optional_int(
            snapshot.get("compact_trigger_tokens"), metadata.get("compact_trigger_tokens")
        ),
        compact_limit_tokens=_optional_int(
            snapshot.get("compact_limit_tokens"), metadata.get("compact_limit_tokens")
        ),
        capability=resolve_model_capability(model_id, work_root=work_root),
    )


def _optional_bool(*values: Any) -> bool | None:
    for value in values:
        if isinstance(value, bool):
            return value
    return None


def _optional_int(*values: Any) -> int | None:
    for value in values:
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    return None


def _optional_float(*values: Any) -> float | None:
    for value in values:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return None


def _model_provider_for_runtime(
    model_provider: Any, *, runtime_options: CoreAgentRuntimeOptions,
    work_root: str | Path | None = None,
) -> Any:
    provider = model_provider
    with_runtime_options = getattr(provider, "with_runtime_options", None)
    if callable(with_runtime_options):
        options = {
            "model_id": runtime_options.model_id,
            "reasoning_level": runtime_options.reasoning_level,
            "thinking_enabled": runtime_options.thinking_enabled,
            "thinking_budget": runtime_options.thinking_budget,
        }
        if work_root is not None:
            options["work_root"] = str(work_root)
        try:
            params = inspect.signature(with_runtime_options).parameters
        except (TypeError, ValueError):
            params = None
        if params is not None:
            if not any(parameter.kind == inspect.Parameter.VAR_KEYWORD for parameter in params.values()):
                options = {
                    key: value for key, value in options.items()
                    if key in params and params[key].kind != inspect.Parameter.POSITIONAL_ONLY
                }
        else:
            # Non-introspectable external providers retain the pre-scope API.
            options.pop("work_root", None)
            options.pop("reasoning_level", None)
        maybe_provider = with_runtime_options(**options)
        if maybe_provider is not None:
            provider = maybe_provider
    # user:“模式、权限、思考强度在下一步生效（即时生效）”+(浅层思考包装器常驻，
    # 由 enabled 决定是否注入提示，这样运行中可以在步边界切换)。
    from lamtools_core.llm.shallow_thinking import ShallowThinkingClient

    provider = ShallowThinkingClient(
        provider,
        enabled=bool(runtime_options.shallow_thinking_enabled),
    )
    return provider


async def _persist_run_items(
    run_items: list[Any],
    *,
    db_session_factory: Callable[[], Any] | None,
    app_event_store: SqlAlchemyAppEventStore | None,
    thread_snapshot_store: SqlAlchemyThreadSnapshotStore | None,
    app_event_hub: Any | None = None,
    write_coordinator: Any | None = None,
    artifact_store: Any | None = None,
    work_root: Path | str | None = None,
    on_committed: CommitReceipt | None = None,
    consume_decision: bool = False,
) -> dict[str, Any] | None:
    if not run_items or db_session_factory is None or app_event_store is None or thread_snapshot_store is None:
        return None
    # user:“调整为自动检验输出的 绝对地址和项目相对地址”+(登记先于投影，实时事件与最终落库保持一致)。
    if artifact_store is not None and work_root is not None:
        for item in run_items:
            try:
                await artifact_store.ingest_run_item(item, work_root=work_root)
            except Exception:
                _logger.warning("[artifact] outcome indexing failed thread=%s", getattr(item, "thread_id", ""), exc_info=True)
    persistence = AppPersistenceHost(
        app_event_store,
        thread_snapshot_store,
        session_factory=db_session_factory,
        write_coordinator=write_coordinator,
    )

    async def append_with_receipt() -> tuple[list[Any], dict[str, Any] | None]:
        try:
            envelopes, snapshot = await persistence.append_batch_atomic(
                run_item_events=run_items, return_state=True, only_new=consume_decision,
            )
        except Exception:
            minimal = _terminal_status_run_items(run_items)
            if not minimal or consume_decision:
                raise
            # A terminal must not be lost with heavyweight result content.
            _logger.exception(
                "[default:persist_run_items] batch append failed; retrying with %d terminal item(s)",
                len(minimal),
            )
            envelopes, snapshot = await persistence.append_batch_atomic(
                run_item_events=minimal, return_state=True,
            )
        if consume_decision and not envelopes:
            raise ApprovalDecisionAlreadyCommitted("approval decision already exists")
        if on_committed is not None:
            on_committed(snapshot)
        return envelopes, snapshot

    if on_committed is None:
        envelopes, snapshot = await append_with_receipt()
    else:
        # Finish the atomic commit independently of the cancelled caller,
        # never run downstream tools in this task.
        writing = asyncio.create_task(append_with_receipt())
        try:
            envelopes, snapshot = await asyncio.shield(writing)
        except asyncio.CancelledError:
            try:
                await asyncio.shield(writing)
            except Exception:
                _logger.warning("[approval] commit did not finish during cancellation", exc_info=True)
            raise

    if app_event_hub is not None:
        publish = getattr(app_event_hub, "publish", None)
        if callable(publish):
            for envelope in envelopes:
                try:
                    published = publish(envelope)
                    if inspect.isawaitable(published):
                        await published
                except Exception:
                    _logger.warning("[default:persist_run_items] committed event notification failed", exc_info=True)
    try:
        await _mirror_run_items_as_interactions(
            _committed_interaction_items(envelopes),
            db_session_factory=db_session_factory,
            write_coordinator=write_coordinator,
        )
    except Exception:
        _logger.warning("[default:persist_run_items] committed interaction mirror failed", exc_info=True)
    return snapshot


def _committed_interaction_items(envelopes: list[AppEventEnvelope]) -> list[RunItemEvent]:
    """The projection receives facts returned by the journal, never the attempted batch."""
    items: list[RunItemEvent] = []
    for envelope in envelopes:
        payload = envelope.payload
        if envelope.method != CORE_RUN_ITEM_METHOD or payload.get("kind") not in {"approval_request", "approval_response"}:
            continue
        items.append(RunItemEvent.from_dict({
            **payload, "thread_id": envelope.thread_id, "event_id": envelope.event_id, "seq": envelope.seq,
            "created_at_ms": payload.get("created_at_ms") or int(envelope.created_at.timestamp() * 1000),
        }))
    return items


async def _mirror_run_items_as_interactions(
    run_items: list[Any],
    *,
    db_session_factory: Callable[[], Any] | None,
    write_coordinator: Any | None,
) -> None:
    """Keep the interaction read model in step with the event projection.

    The event log remains the source of truth.  This mirror gives the new
    broker surface a stable, queryable interaction identity without requiring
    the kernel to know about it yet.
    """
    if db_session_factory is None or write_coordinator is None:
        return
    relevant = [
        item
        for item in run_items
        if getattr(item, "kind", "") in {"approval_request", "approval_response"}
    ]
    if not relevant:
        return
    try:
        from lamtools_core.config.automation import ASK_AUTO_CONTINUE_TIMEOUT_MINUTES
        from lamtools_core.turn.model import (
            Interaction,
            InteractionAnswer,
            InteractionOption,
            now_ms,
        )
        from lamtools_core.turn.store import TurnStore

        store = TurnStore(db_session_factory, write_coordinator)
        project_by_thread: dict[str, str] = {}

        async def _project_for(thread_id: str) -> str:
            if thread_id in project_by_thread:
                return project_by_thread[thread_id]
            project_id = ""
            try:
                from .core_db import CoreThreadSnapshot

                async with db_session_factory() as db:
                    row = await db.get(CoreThreadSnapshot, thread_id)
                state = row.snapshot_json if row is not None else {}
                session = state.get("session") if isinstance(state, dict) else {}
                metadata = (
                    session.get("metadata")
                    if isinstance(session, dict)
                    and isinstance(session.get("metadata"), dict)
                    else {}
                )
                project_id = str(metadata.get("project_id") or "")
            except BaseException:
                project_id = ""
            project_by_thread[thread_id] = project_id
            return project_id

        for item in relevant:
            payload = getattr(item, "payload", None)
            payload = payload if isinstance(payload, dict) else {}
            request_id = str(
                payload.get("request_id") or getattr(item, "item_id", "") or getattr(item, "event_id", "")
            )
            if not request_id:
                continue
            if getattr(item, "kind", "") == "approval_request":
                tool_name = str(payload.get("tool_name") or "")
                kind = "question" if tool_name == "question" else "approval"
                sub_agent = payload.get("sub_agent") if isinstance(payload.get("sub_agent"), dict) else None
                scope = "main"
                if isinstance(sub_agent, dict):
                    scope = "agent:" + str(
                        sub_agent.get("sub_session_id")
                        or sub_agent.get("session_id")
                        or sub_agent.get("agent")
                        or "agent"
                    )
                agent_name = str(
                    (sub_agent or {}).get("agent")
                    or (sub_agent or {}).get("name")
                    or ""
                )
                agent_session_id = str(
                    (sub_agent or {}).get("sub_session_id")
                    or (sub_agent or {}).get("session_id")
                    or ""
                )
                project_id = str(
                    payload.get("project_id") or payload.get("projectId") or ""
                ) or await _project_for(
                    str(getattr(item, "thread_id", "") or "")
                )
                options = [
                    InteractionOption.from_dict(option)
                    for option in payload.get("options") or []
                    if isinstance(option, dict)
                ]
                interaction = Interaction(
                    interaction_id=request_id,
                    turn_id=str(getattr(item, "turn_id", "") or ""),
                    thread_id=str(getattr(item, "thread_id", "") or ""),
                    run_id=str(getattr(item, "run_id", "") or ""),
                    scope=scope,
                    kind=kind,  # type: ignore[arg-type]
                    status="open",
                    tool_call_id=str(payload.get("tool_call_id") or request_id),
                    title=str(payload.get("message") or ""),
                    body="",
                    context=str(payload.get("context") or ""),
                    options=options,
                    expires_at_ms=(
                        (getattr(item, "created_at_ms", 0) or now_ms()) + ASK_AUTO_CONTINUE_TIMEOUT_MINUTES * 60 * 1000
                        if kind == "question"
                        else 0
                    ),
                    legacy_request_id=request_id,
                    project_id=project_id,
                    agent_name=agent_name,
                    agent_session_id=agent_session_id,
                    delivered_by=(
                        "main"
                        if scope == "main"
                        else "agent:" + (agent_name or agent_session_id or "agent")
                    ),
                    metadata={"item_id": str(getattr(item, "item_id", "") or "")},
                )
                await store.create_interaction(interaction)
            else:
                decision = str(payload.get("decision") or "")
                skipped = decision in {"skip", "skipped"}
                status = "cancelled" if decision in {"deny", "denied"} else "answered"
                await store.resolve_interaction(
                    request_id,
                    status=status,
                    answer=InteractionAnswer(
                        kind="skip" if skipped else "text",
                        text=str(payload.get("guidance") or ""),
                        skipped=skipped,
                    ),
                )
    except Exception:
        # The mirror is an index, not the record. A failure here must never
        # undo or block the event batch that was just committed.
        _logger.exception("[default:persist_run_items] interaction mirror failed")


def _terminal_status_run_items(run_items: list[Any]) -> list[Any]:
    """The turn-level terminal status items inside a batch (failed / cancelled).

    Used as the last-resort payload when the full batch cannot be persisted:
    these few rows are what make the session stop claiming it is running.
    """
    minimal: list[Any] = []
    for item in run_items:
        if getattr(item, "kind", "") != "status":
            continue
        if getattr(item, "status", "") not in {"failed", "cancelled"}:
            continue
        payload = getattr(item, "payload", None)
        if not isinstance(payload, dict) or str(payload.get("type") or "") != "turn":
            continue
        minimal.append(item)
    return minimal


def _should_collect_core_event(event: Any) -> bool:
    return getattr(event, "metadata", {}).get("delivery") != "transient"


async def _persist_core_event_live(
    event: Any,
    *,
    thread_id: str,
    db_session_factory: Callable[[], Any] | None,
    app_event_store: SqlAlchemyAppEventStore | None,
    thread_snapshot_store: SqlAlchemyThreadSnapshotStore | None,
    app_event_hub: Any | None,
    write_coordinator: Any | None = None,
    artifact_store: Any | None = None,
    work_root: Path | str | None = None,
) -> None:
    if getattr(event, "metadata", {}).get("delivery") == "transient":
        if app_event_hub is None:
            return
        run_items = core_events_to_run_items([event], thread_id=thread_id, include_transient=True)
        for item in run_items:
            await app_event_hub.publish(AppEventEnvelope(
                event_id=item.event_id,
                protocol_version="core.app_server.v1",
                seq=0,
                thread_id=item.thread_id,
                method=CORE_RUN_ITEM_METHOD,
                payload=item.to_dict(),
                created_at=datetime.fromtimestamp(
                    item.created_at_ms / 1000,
                    timezone.utc,
                ),
                turn_id=item.turn_id or None,
                item_id=item.item_id or None,
                parent_item_id=item.parent_item_id or None,
                client_message_id=None,
            ))
        return
    if db_session_factory is None or app_event_store is None or thread_snapshot_store is None:
        return
    run_items = core_events_to_run_items([event], thread_id=thread_id)
    if not run_items:
        return
    # user:“调整为自动检验输出的 绝对地址和项目相对地址”+(登记先于投影，实时事件与最终落库保持一致)。
    if artifact_store is not None and work_root is not None:
        for item in run_items:
            try:
                await artifact_store.ingest_run_item(item, work_root=work_root)
            except Exception:
                _logger.warning("[artifact] outcome indexing failed thread=%s", getattr(item, "thread_id", ""), exc_info=True)
    persistence = AppPersistenceHost(
        app_event_store,
        thread_snapshot_store,
        session_factory=db_session_factory,
        write_coordinator=write_coordinator,
    )

    try:
        # user:“check，事件通道压力过高：可靠通道 32/64；已丢弃 257 帧可丢进度；正在自动恢复，无需操作”+(实时事件落库仅返回并广播真正新写入的事件，防止重复 event_id 反复冲刷可靠通道)
        envelopes = await persistence.append_batch_atomic(
            run_item_events=run_items,
            only_new=True,
        )
        if not envelopes:
            return
        await _mirror_run_items_as_interactions(
            _committed_interaction_items(envelopes),
            db_session_factory=db_session_factory,
            write_coordinator=write_coordinator,
        )
        if app_event_hub is None:
            return
        for envelope in envelopes:
            publish = getattr(app_event_hub, "publish", None)
            if callable(publish):
                result = publish(envelope)
                if hasattr(result, "__await__"):
                    await result
    except Exception:  # noqa: BLE001 — 事件落库/广播失败不能杀死整轮
        # 模型与工具都成功了，却因为一次事件写入失败把整轮判成 failed
        # （2026-09-25 审计 P2）。快照与下一次写入仍会补上后续事件。
        _logger.warning(
            "[default:live_event] persistence failed for thread_id=%s event=%s",
            thread_id,
            type(event).__name__,
            exc_info=True,
        )


def _plugin_skill_provider(plugin_assembly):
    # user:“宿主能力补齐和接口完善与文档更新”+(目录、主代理、子代理和后台入口读取同一宿主的动态技能，不使用跨宿主全局状态)。
    context = plugin_assembly.get("plugin_context")
    host = context.service("skill_extensions") if context is not None else None
    return host.snapshot if host is not None else None


def _plugin_toolbox_contributions(plugin_assembly: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize plugin tool declarations for main and child Agent toolboxes."""

    # user:“换芯声明”+半声明补全已在 plugin_system.runtime 的装配里完成，
    # 这里只做归并：声明工具 + 后端动态工具 + 模式表 + 可用性。
    specs = list(plugin_assembly.get("plugin_runtime_specs") or [])

    availability = None
    plugin_context = plugin_assembly.get("plugin_context")
    providers = list(plugin_assembly.get("plugin_tool_providers") or [])
    if plugin_context is not None:
        # user:“宿主能力补齐和接口完善与文档更新”+(把宿主动态工具沿已有装配路径同时传入主代理与子代理)。
        tool_host = plugin_context.service("tool_extensions")
        if tool_host is not None and tool_host.provider not in providers:
            providers.append(tool_host.provider)
        manager = plugin_context.service("plugin.v2_runtime_manager")
        candidate = getattr(manager, "is_enabled", None)
        if callable(candidate):
            availability = candidate
    return {
        "specs": specs,
        "handlers": dict(plugin_assembly.get("plugin_tool_handlers") or {}),
        "providers": providers,
        "mode_tool_sets": dict(plugin_assembly.get("plugin_mode_tool_sets") or {}),
        "mode_exclusive_tools": dict(plugin_assembly.get("plugin_mode_exclusive_tools") or {}),
        "availability": availability,
    }


async def _build_core_runtime_toolbox(
    *,
    work_root: Path | str,
    plugin_assembly: dict[str, Any],
    approval_policy: str,
    llm_client: Any | None = None,
    model_id: str = "",
    instructions: str = "",
    context_window_tokens: int | None = None,
    compact_trigger_tokens: int | None = None,
    compact_limit_tokens: int | None = None,
    compact_retained_steps: int | None = None,
    temperature: float = 0.2,
    max_tokens: int | None = None,
    reasoning_level: str = "",
    thinking_enabled: bool | None = None,
    thinking_budget: int | None = None,
    sub_agent_state_store: RuntimeStateStore | None = None,
    sub_agent_session_prefix: str = "core-sub-agent",
    sub_agent_event_sink: EventSink | None = None,
    checkpoint_coordinator: Any | None = None,
    operation_catalog: OperationCatalog | None = None,
    enable_goal_tool: bool = False,
    enable_arrange_tool: bool = False,
    enable_plugin_manager: bool = True,
    active_tier: str | None = None,
    tier_tools: dict | None = None,
    active_mode: str | None = None,
    permission_preset: str = "ask",
    runtime_snapshot: dict[str, Any] | None = None,
    activated_mcp_servers: set[str] | None = None,
    attachment_service: Any = None,
    imagegen_config: dict | None = None,
    allow_access_outside_workdir: bool = False,
    runtime_permissions_provider: Callable[[], Mapping[str, Any] | None] | None = None,
    model_context_sink: Callable[[Any, Any], Awaitable[None] | None] | None = None,
    parent_guidance_sink: Callable[..., bool] | None = None,
    artifact_store: Any | None = None,
):
    # user:“继续”+(桌面会话原项目缺失时先失败，不能让工具箱构造器重建一个空项目冒充恢复)。
    directory_context = getattr(operation_catalog, "plugin_context", None) if operation_catalog is not None else None
    if directory_context is not None and directory_context.service("working_directory") is not None:
        from lamtools_core.plugin_system.working_directory import directory_exists, WorkingDirectoryError
        if not directory_exists(Path(work_root), Path(work_root)):
            raise WorkingDirectoryError("working-directory/missing", "Original session project is unavailable")
    from lamtools_core.mcp import MCPToolRegistry
    from lamtools_core.tool.sub_agent_runner import KernelSubAgentRunner
    from lamtools_core.tool.default_toolbox import build_core_toolbox
    from lamtools_core.tool.loadtools import LoadTools, default_load_tools, load_loadtools
    from lamtools_core.artifact import ArtifactRegistry

    registry = MCPToolRegistry(work_root, config_files=plugin_assembly.get("mcp_files") or [],
        plugin_host=getattr(plugin_assembly.get("plugin_context"), "service", lambda *_: None)("plugin.v2_host"))
    from lamtools_core.mcp.command_service import MCPCommandService
    mcp_service = MCPCommandService(registry)
    hook_engine = plugin_assembly.get("hook_engine")
    if hook_engine is not None:
        hook_engine.set_mcp_caller(mcp_service)
    normalized_policy = approval_policy if approval_policy in {"require", "auto_approve"} else "require"
    skill_runtime = create_skill_runtime(
        plugin_skill_roots=plugin_assembly.get("skill_roots") or [],
        plugin_skill_modes=plugin_assembly.get("skill_modes") or {},
        runtime_skills=_plugin_skill_provider(plugin_assembly),
    )
    skill_roots = set(skill_runtime.roots)
    # Load tools configuration — prefer config dir, then member override, fallback to Core default
    load_tools: LoadTools = default_load_tools()
    from lamtools_core.config.root import core_config_file

    config_candidate = core_config_file("loadtools.jsonc")
    try:
        if config_candidate.exists():
            member_loadtools = load_loadtools(config_candidate)
            if member_loadtools:
                load_tools = member_loadtools
    except (OSError, ValueError):
        pass
    if load_tools is default_load_tools():
        data_dir = plugin_assembly.get("data_dir")
        if data_dir:
            member_loadtools = load_loadtools(Path(data_dir) / "loadtools.jsonc")
            if member_loadtools:
                load_tools = member_loadtools
    sub_agent_runner = None
    if llm_client is not None:
        sub_agent_runner = KernelSubAgentRunner(
            work_root=work_root,
            llm_client=llm_client,
            model_id=model_id,
            instructions=instructions,
            temperature=temperature,
            max_tokens=max_tokens,
            reasoning_level=reasoning_level,
            thinking_enabled=thinking_enabled,
            thinking_budget=thinking_budget,
            approval_policy=normalized_policy,
            permission_preset=permission_preset,
            active_tier=active_tier,
            tier_tools=tier_tools,
            loaded_skill_roots=skill_roots,
            skill_registry=skill_runtime.registry,
            mcp_config_files=plugin_assembly.get("mcp_files") or [],
            context_window_tokens=context_window_tokens,
            compact_trigger_tokens=compact_trigger_tokens,
            compact_limit_tokens=compact_limit_tokens,
            compact_retained_steps=compact_retained_steps,
            state_store=sub_agent_state_store,
            session_prefix=sub_agent_session_prefix,
            parent_event_sink=sub_agent_event_sink,
            checkpoint_coordinator=checkpoint_coordinator,
            artifact_store=artifact_store,
            activated_mcp_servers=activated_mcp_servers,
            active_mode=active_mode,
            load_tools=load_tools,
            attachment_service=attachment_service,
            allow_access_outside_workdir=allow_access_outside_workdir,
            runtime_permissions_provider=runtime_permissions_provider,
            runtime_snapshot=runtime_snapshot,
            model_context_sink=model_context_sink,
            parent_guidance_sink=parent_guidance_sink,
            agent_presets=plugin_assembly.get("agent_presets"),
            prompt_waterfall=plugin_assembly.get("prompt_waterfall"),
        )
    async def execute_operation(name: str, payload: dict[str, Any], metadata: dict[str, Any]) -> Any:
        if operation_catalog is None:
            raise RuntimeError("Operation catalog is not configured")
        return await operation_catalog.execute(name, payload, metadata=metadata)

    # Plugin backends provide their dynamic tool providers and handlers through
    # the generic assembly result.
    plugin_context = plugin_assembly.get("plugin_context")
    if plugin_context is not None:
        plugin_context.operation_catalog = operation_catalog
        plugin_context.services["sub_agent_runner"] = sub_agent_runner
        for runtime_handle in plugin_assembly.get("plugin_runtimes") or []:
            runner = getattr(runtime_handle.value, "runner", None)
            if runner is not None:
                runner.sub_agent_runner = sub_agent_runner
    plugin_tooling = _plugin_toolbox_contributions(plugin_assembly)
    plugin_tool_providers = plugin_tooling["providers"]
    plugin_tool_handlers = plugin_tooling["handlers"]
    plugin_availability = plugin_tooling["availability"]
    # user:“这种经常配置一会儿被读到，一会儿没被读到的原因是什么”
    # +不同启动路径（直接发送、队列、目标续跑、审批恢复）不一定携带
    # imagegen_config；没传时回退到已保存配置，避免工具数组忽有忽无。
    imagegen_config = _effective_imagegen_config(imagegen_config, plugin_assembly)
    # generate_image 是否上传工具集：除 loadtools 模式白名单外，还受
    # 设置 → 生图 的启用开关控制；未启用时从模型可见工具中剔除，
    # 即使模型仍尝试调用也会被 execute() 以 "Tool disabled" 拦截。
    disabled_tools: set[str] = set()
    from lamtools_core.agent import SUB_AGENT_MESSAGE_TOOL_NAME, SUB_AGENT_TOOL_NAME
    from lamtools_core.config.subagent_prompt import load_effective_delegation_strategy

    if load_effective_delegation_strategy(work_root) == "forbidden":
        disabled_tools.update(
            {SUB_AGENT_TOOL_NAME, SUB_AGENT_MESSAGE_TOOL_NAME}
        )
    imagegen_enabled = bool((imagegen_config or {}).get("enabled"))
    runtime_imagegen_config: dict | None = None
    if imagegen_enabled:
        runtime_imagegen_config = dict(imagegen_config or {})
        try:
            runtime_imagegen_config["artifact_registry"] = ArtifactRegistry(work_root)
        except OSError:
            runtime_imagegen_config.pop("artifact_registry", None)
    if not imagegen_enabled:
        disabled_tools.add("generate_image")
    plugin_tool_specs = plugin_tooling["specs"]
    if sub_agent_runner is not None:
        # Keep workflow Agent nodes and ordinary sub-agents on the same
        # plugin-aware toolbox as the parent Agent.
        sub_agent_runner.plugin_tool_specs = list(plugin_tool_specs)
        sub_agent_runner.plugin_tool_handlers = dict(plugin_tool_handlers)
        sub_agent_runner.plugin_tool_providers = list(plugin_tool_providers)
        sub_agent_runner.plugin_mode_tool_sets = dict(plugin_tooling["mode_tool_sets"])
        sub_agent_runner.plugin_mode_exclusive_tools = dict(plugin_tooling["mode_exclusive_tools"])
        sub_agent_runner.plugin_availability = plugin_availability

    # 插件 skill 禁用状态（缺口 #1）：load_skill 查 SkillStateStore
    skill_state_store = None
    data_dir = plugin_assembly.get("data_dir")
    if data_dir:
        from lamtools_core.skills import SkillStateStore

        skill_state_store = SkillStateStore(Path(data_dir) / "skill_state.json")
    if sub_agent_runner is not None:
        # user:“宿主能力补齐和接口完善与文档更新”+(主/子助手共享禁用状态，子工具箱不能只继承技能正文而遗漏调用限制)。
        sub_agent_runner.skill_state_store = skill_state_store
    # 用户权限覆盖（E3 共识）：{data_dir}/tool_permissions.jsonc，
    # 形如 {"permissions": {"rag_search": "ask_user"}}；仅作用于没有
    # manifest 声明的工具。manifest hard_block/permission 优先，disabled_tools
    # 仍保持独立的最高执行边界（见 CoreToolbox）。
    permission_overrides: dict[str, str] | None = None
    if data_dir:
        overrides_path = Path(data_dir) / "tool_permissions.jsonc"
        if overrides_path.exists():
            try:
                from lamtools_core.plugin_system.jsonc import load_jsonc_text

                raw = load_jsonc_text(overrides_path)
                perms = raw.get("permissions") if isinstance(raw, dict) else None
                if isinstance(perms, dict):
                    permission_overrides = {
                        str(key): str(value)
                        for key, value in perms.items()
                        if isinstance(value, str)
                    }
            except (OSError, ValueError) as exc:
                _logger.warning(
                    "[plugins:permissions] unreadable overrides %s: %s",
                    overrides_path,
                    exc,
                )
    # user:“做成真正的“主聊天助手””+(在普通工具箱内注册来源聊天只读查询，保留统一的工具执行和审批通道)。
    from .auxiliary_chat import auxiliary_tool_contributions, lock_auxiliary_toolbox
    auxiliary_specs, auxiliary_handlers = auxiliary_tool_contributions(runtime_snapshot, sub_agent_state_store)
    plugin_tool_specs = [*plugin_tool_specs, *auxiliary_specs]
    plugin_tool_handlers = {**plugin_tool_handlers, **auxiliary_handlers}
    toolbox = build_core_toolbox(
        work_root=work_root,
        approval_policy=normalized_policy,
        # user:“处于完全访问状态，但是它运行命令的时候弹审批了”+(新回合与审批恢复重建工具箱时传递完整权限模式)。
        permission_preset=permission_preset,
        loaded_skill_roots=skill_roots,
        skill_registry=skill_runtime.registry,
        mcp_service=mcp_service,
        sub_agent_runner=sub_agent_runner,
        operation_executor=execute_operation if operation_catalog is not None else None,
        enable_goal_tool=enable_goal_tool,
        enable_arrange_tool=enable_arrange_tool,
        # user:“Sunday Agent 与用户使用同一套文件能力”+(主代理可搜索整机文件、
        # 按标签/评分筛选、收藏与入集合；文件写操作不在这里开放)。
        enable_library_tool=True,
        imagegen_config=runtime_imagegen_config,
        disabled_tools=disabled_tools,
        active_tier=active_tier,
        tier_tools=tier_tools,
        load_tools=load_tools,
        active_mode=active_mode,
        activated_mcp_servers=activated_mcp_servers,
        plugin_tool_providers=plugin_tool_providers,
        plugin_mode_tool_sets=plugin_tooling["mode_tool_sets"],
        plugin_mode_exclusive_tools=plugin_tooling["mode_exclusive_tools"],
        plugin_availability=plugin_availability,
        allow_access_outside_workdir=allow_access_outside_workdir,
        runtime_permissions_provider=runtime_permissions_provider,
        plugin_tool_specs=plugin_tool_specs,
        plugin_tool_handlers=plugin_tool_handlers,
        skill_state_store=skill_state_store,
        permission_overrides=permission_overrides,
        enable_plugin_manager=enable_plugin_manager,
        data_dir=data_dir,
        artifact_store=artifact_store,
    )
    if (runtime_snapshot or {}).get("auxiliary_read_only") is True:
        lock_auxiliary_toolbox(toolbox)
    # user:“继续”+(统一工具箱构造路径接通主代理、恢复与审批重建后的目录读取)。
    directory_context = getattr(operation_catalog, "plugin_context", None) if operation_catalog is not None else None
    if directory_context is not None:
        from .plugin_working_directory import install_runtime_directory_source
        install_runtime_directory_source(toolbox, directory_context)
    return toolbox, registry


async def _finish_runtime_resources(kernel: Any, registry: Any) -> None:
    """Keep ownership through persisted cancellation and tool connection shutdown."""
    if kernel is None and registry is None:
        return

    async def release() -> None:
        try:
            if kernel is not None:
                await kernel.await_background_persistence()
        finally:
            await asyncio.wait_for(_close_mcp_registry(registry), timeout=12.0)

    task = asyncio.create_task(release())
    interrupted = None
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError as exc:
            if task.cancelled():
                raise
            interrupted = exc
        except Exception:
            break
    if interrupted is not None:
        try:
            task.result()
        except Exception:
            _logger.warning("Runtime resource cleanup failed after cancellation", exc_info=True)
        raise interrupted
    task.result()


async def _close_mcp_registry(registry: Any) -> None:
    close = getattr(registry, "close", None)
    if close is None:
        return
    result = close()
    if hasattr(result, "__await__"):
        await result


def _without_approval_response_events(events: list[Any]) -> list[Any]:
    return [event for event in events if event.name != "runtime.approval_response"]


__all__ = [
    "CoreAgentPaths",
    "CoreAgentSpec",
    "create_core_agent_operations",
]
