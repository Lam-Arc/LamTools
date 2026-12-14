"""Composer command execution, including controlled context compaction."""
from __future__ import annotations

# user:“拆分后依旧很大”+(按业务职责分组，保留兼容入口，避免大文件再次集中。)

import asyncio
import hashlib
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from lamtools_core.composer_commands import (
    build_composer_command_catalog,
    default_core_resource_roots,
    normalize_command_name,
)
from lamtools_core.event import RunItemEvent
from ..command_execution import execute_command_action
from ..event_store import AppEventEnvelope, CORE_RUN_ITEM_METHOD
from ..live_member import DefaultCoreLiveMemberHooks
from ..live_protocol import INVALID_REQUEST, rpc_error, rpc_result
from ..persistence_host import RevisionConflictError
from .context import CoreLiveContext, CoreLiveOperationOutcome


async def handle_command_catalog_operation(
    *, request_id: int | str | None, params: dict[str, Any], context: "CoreLiveContext"
) -> "CoreLiveOperationOutcome":
    commands = await _live_command_catalog(context=context, params=params)
    return CoreLiveOperationOutcome(response=rpc_result(request_id, {"commands": commands}))


async def handle_command_execute_operation(
    *, request_id: int | str | None, params: dict[str, Any], context: "CoreLiveContext"
) -> "CoreLiveOperationOutcome":
    from .context import SessionBusyError
    from .params import _command_arguments, _command_kind, _expected_revision, _thread_id_from_params
    thread_id = _thread_id_from_params(params)
    command = normalize_command_name(params.get("command"))
    if not thread_id or not command:
        return CoreLiveOperationOutcome(
            response=rpc_error(
                request_id,
                code=INVALID_REQUEST,
                message="thread_id and command are required",
            )
        )
    actions = context.host.member_hooks.command_action_handlers()
    catalog = {
        normalize_command_name(item.get("name")): item
        for item in await _live_command_catalog(context=context, params=params)
        if isinstance(item, dict) and normalize_command_name(item.get("name"))
    }
    definition = catalog.get(command)
    # user:“宿主能力补齐和接口完善与文档更新”+(已撤回或冲突的动态命令不能落到旧 actions 的同名处理器)。
    plugin_context = getattr(context.operations, "plugin_context", None)
    owned_commands = plugin_context.service("command_extensions") if plugin_context is not None else None
    if definition is None and owned_commands is not None and command in owned_commands.known_names:
        return CoreLiveOperationOutcome(response=rpc_error(request_id, code=INVALID_REQUEST, message=f"Command not available: {command}"))
    # Allow commands registered as actions even if the catalog (which may
    # go through operations) doesn't list them — e.g. "compact" registered
    # via member_hooks.command_action_handlers() or command.execute operation.
    if definition is None and command not in actions and not context.operations.has("command.execute"):
        return CoreLiveOperationOutcome(
            response=rpc_error(request_id, code=INVALID_REQUEST, message=f"Command not available: {command}")
        )
    if definition is not None and _command_kind(definition) != "action":
        return CoreLiveOperationOutcome(
            response=rpc_error(
                request_id,
                code=INVALID_REQUEST,
                message=f"Command is not executable as an action: {command}",
            )
        )
    arguments = _command_arguments(params)
    if definition is not None and arguments and not bool(definition.get("accepts_args")):
        return CoreLiveOperationOutcome(
            response=rpc_error(
                request_id,
                code=INVALID_REQUEST,
                message=f"Command does not accept arguments: {command}",
            )
        )
    try:
        expected_revision = _expected_revision(params)
    except ValueError as exc:
        return CoreLiveOperationOutcome(
            response=rpc_error(request_id, code=INVALID_REQUEST, message=str(exc))
        )
    work_root = str(params.get("work_root") or params.get("workRoot") or "")
    try:
        # The CAS check is deliberately made immediately before dispatching
        # the action.  The live host serializes ordinary commands for this
        # session, while compact uses the runtime registry because it must
        # remain cancellable by turn.cancel.
        if command != "compact":
            await context.persistence.write(
                lambda db: context.persistence.assert_revision(db, thread_id, expected_revision)
            )
        if command == "compact":
            result, snapshot = await _execute_compact_live_command(
                context=context,
                thread_id=thread_id,
                work_root=work_root,
                actions=actions,
                params={**params, "arguments": arguments},
                expected_revision=expected_revision,
            )
        else:
            result = await _execute_live_command_action(
                context=context,
                command=command,
                thread_id=thread_id,
                work_root=work_root,
                actions=actions,
                params=params,
                arguments=arguments,
                prefer_operation=bool((definition or {}).get("metadata", {}).get("owned_command_token")),
            )
            async with context.session_factory() as db:
                snapshot = await context.persistence.load(db, thread_id)
    except RevisionConflictError as exc:
        return CoreLiveOperationOutcome(
            response=rpc_error(
                request_id,
                code=INVALID_REQUEST,
                message="Revision conflict; refresh the session and retry explicitly",
                data=exc.data,
            )
        )
    except SessionBusyError as exc:
        return CoreLiveOperationOutcome(
            response=rpc_error(
                request_id,
                code=INVALID_REQUEST,
                message=str(exc),
                data=exc.data,
            )
        )
    except (LookupError, RuntimeError, TypeError, ValueError) as exc:
        return CoreLiveOperationOutcome(
            response=rpc_error(request_id, code=INVALID_REQUEST, message=str(exc))
        )
    response_payload: dict[str, Any] = {"result": result}
    if params.get("include_snapshot") is not False:
        response_payload["snapshot"] = snapshot
    return CoreLiveOperationOutcome(response=rpc_result(request_id, response_payload))


async def _live_command_catalog(
    *, context: CoreLiveContext, params: dict[str, Any]
) -> list[dict[str, Any]]:
    if isinstance(context.host.member_hooks, DefaultCoreLiveMemberHooks) and context.operations.has("command.catalog"):
        result = await context.operations.execute("command.catalog", params, metadata={"source": "core_live"})
        if result.status != "ok":
            raise ValueError(str(result.payload.get("error") or result.status))
        commands = result.payload.get("commands")
        return [dict(item) for item in commands if isinstance(item, dict)] if isinstance(commands, list) else []
    hooks = context.host.member_hooks
    work_root = params.get("work_root") or params.get("workRoot")
    commands = build_composer_command_catalog(
        core_roots=default_core_resource_roots(),
        member_roots=[Path(item) for item in hooks.command_member_roots()],
        work_root=work_root if isinstance(work_root, (str, Path)) else None,
        skill_registry=hooks.command_skill_registry(),
        skill_state_store=(
            hooks.command_skill_state_store()
            if callable(getattr(hooks, "command_skill_state_store", None))
            else None
        ),
    )
    return [command.to_dict() for command in commands]


async def _execute_live_command_action(
    *,
    context: CoreLiveContext,
    command: str,
    thread_id: str,
    work_root: str,
    actions: dict[str, Any],
    params: dict[str, Any],
    arguments: str = "",
    on_event: Callable[[dict[str, Any]], Any] | None = None,
    prefer_operation: bool = False,
) -> dict[str, Any]:
    # user:“宿主能力补齐和接口完善与文档更新”+(目录已选择受管命令时必须走其令牌与租约检查，不能被旧 actions 同名处理器抢占)。
    if command in actions and not prefer_operation:
        return await execute_command_action(
            command=command,
            thread_id=thread_id,
            work_root=work_root,
            arguments=arguments,
            handlers=actions,
            on_event=on_event,
        )
    if not context.operations.has("command.execute"):
        raise ValueError(f"Command is not executable as an action: {command}")
    result = await context.operations.execute(
        "command.execute",
        {
            **params,
            "thread_id": thread_id,
            "command": command,
            "arguments": arguments,
            "_on_event": on_event,
        },
        metadata={"source": "core_live"},
    )
    if result.status != "ok":
        raise ValueError(str(result.payload.get("error") or result.status))
    nested = result.payload.get("result")
    return dict(nested) if isinstance(nested, dict) else dict(result.payload)


async def _execute_compact_live_command(
    *,
    context: CoreLiveContext,
    thread_id: str,
    work_root: str,
    actions: dict[str, Any],
    params: dict[str, Any],
    expected_revision: int | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    from .context import SessionBusyError
    ids = _compact_command_ids(
        thread_id,
        client_command_id=str(params.get("client_command_id") or params.get("clientCommandId") or ""),
    )
    replay = await _replay_compaction(context, thread_id, ids, params)
    if replay is not None:
        return replay
    registry = context.host.runtime_task_registry
    if not registry.accept_run(thread_id, ids["run_id"], turn_id=ids.get("turn_id") or ""):
        raise SessionBusyError(
            reason="active_turn_exists",
            message="A context compaction is already running",
            active_run_id=registry.active_run_id(thread_id) or "",
        )
    operation_task = asyncio.create_task(_execute_claimed_compact_live_command(
        context=context,
        thread_id=thread_id,
        work_root=work_root,
        actions=actions,
        params=params,
        ids=ids,
        expected_revision=expected_revision,
    ))
    if not registry.register(
        thread_id, operation_task, run_id=ids["run_id"], turn_id=ids.get("turn_id") or ""
    ):
        operation_task.cancel()
        try:
            await operation_task
        except asyncio.CancelledError:
            pass
        registry.release_run(thread_id, run_id=ids["run_id"])
        raise SessionBusyError(
            reason="active_turn_exists",
            message="A context compaction is already running",
            active_run_id=registry.active_run_id(thread_id) or "",
        )
    try:
        return await operation_task
    finally:
        registry.release_run(thread_id, run_id=ids["run_id"])


async def _compact_snapshot(context: CoreLiveContext, thread_id: str, params: dict[str, Any]) -> dict[str, Any]:
    if params.get("include_snapshot") is False or params.get("includeSnapshot") is False:
        return {}
    from .params import _load_snapshot_outside_write_lock
    return await _load_snapshot_outside_write_lock(context, thread_id)


async def _replay_compaction(context, thread_id, ids, params, *, just_claimed: bool = False):
    async with context.session_factory() as db:
        last = await context.persistence.find_turn_event(
            db, thread_id=thread_id, turn_id=ids["turn_id"], run_id=ids["run_id"], terminal_only=True,
        )
        if last is None:
            started = await context.persistence.find_turn_event(
                db, thread_id=thread_id, turn_id=ids["turn_id"], run_id=ids["run_id"],
            )
            if started is None:
                return None
    if last is None:
        active = not just_claimed and context.host.runtime_task_registry.active_run_id(thread_id) == ids["run_id"]
        result = {
            "status": "running" if active else "outcome_unknown",
            "reason": "already_started" if active else "previous_attempt_has_no_terminal_receipt",
        }
    else:
        raw_payload = last.payload.get("payload")
        payload = raw_payload if isinstance(raw_payload, dict) else {}
        raw = payload.get("compaction_receipt")
        result = dict(raw) if isinstance(raw, dict) else {
            "status": last.payload.get("status") or "outcome_unknown",
        }
        if result.get("status") in {"failed", "error"}:
            raise RuntimeError(str(result.get("error") or payload.get("message") or "上下文压缩未完成"))
    return {**result, "replayed": True}, await _compact_snapshot(context, thread_id, params)


async def _execute_claimed_compact_live_command(
    *, context: CoreLiveContext, thread_id: str, work_root: str, actions: dict[str, Any],
    params: dict[str, Any], ids: dict[str, str], expected_revision: int | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    from .params import _command_arguments
    running = _compact_command_event(thread_id, {}, ids=ids, status="running")
    running.event_id = f"{ids['run_id']}:accepted"
    try:
        saved = await _persist_compaction_events(context, [running], expected_revision=expected_revision)
    except RevisionConflictError:
        replay = await _replay_compaction(context, thread_id, ids, params, just_claimed=True)
        if replay is None:
            raise
        return replay
    if not saved:
        replay = await _replay_compaction(context, thread_id, ids, params, just_claimed=True)
        if replay is None:
            raise RuntimeError("未能确认原压缩请求，没有重复执行")
        return replay

    final_progress: dict[str, Any] = {}

    async def on_event(payload: dict[str, Any]) -> None:
        status = str(payload.get("status") or "running")
        if status in {"failed", "error", "cancelled", "compacted", "not_needed"} or payload.get("reason") == "cancelled":
            final_progress.clear()
            final_progress.update(payload)
            return
        if payload.get("delta") or payload.get("phase") or payload.get("segment"):
            # Progress is live, replaceable data, not another copy of the conversation.
            await _publish_transient_compaction_delta(context=context, thread_id=thread_id, ids=ids, payload=payload)

    async def settle(result: dict[str, Any]) -> None:
        from lamtools_core.async_tasks import finish_on_cancel
        status = str(result.get("status") or "completed")
        event_status = "cancelled" if status == "cancelled" else "failed" if status in {"error", "failed"} else "completed"
        summary = _compact_command_event(thread_id, result, ids=ids, status=event_status)
        summary.event_id = f"{ids['run_id']}:summary"
        terminal = _compact_command_terminal_event(
            thread_id, ids=ids, status=event_status, error=str(result.get("error") or result.get("message") or ""),
            receipt=result,
        )
        await finish_on_cancel(_persist_compaction_events(context, [summary, terminal]), name=f"compact-terminal:{thread_id}")

    try:
        result = await _execute_live_command_action(
            context=context, command="compact", thread_id=thread_id, work_root=work_root,
            actions=actions, params=params, arguments=_command_arguments(params), on_event=on_event,
        )
    except asyncio.CancelledError:
        result = {"status": "cancelled", "reason": "cancelled", "message": "上下文压缩已取消"}
        await settle(result)
    except Exception as exc:
        await settle({"status": "failed", "error": str(exc)})
        raise
    else:
        result = {**final_progress, **result, "status": result.get("status") or final_progress.get("status") or "completed"}
        await settle(result)
        if result.get("status") in {"failed", "error"}:
            raise RuntimeError(str(result.get("error") or result.get("message") or "上下文压缩未完成"))
    return result, await _compact_snapshot(context, thread_id, params)


async def _publish_transient_compaction_delta(
    *,
    context: CoreLiveContext,
    thread_id: str,
    ids: dict[str, str],
    payload: dict[str, Any],
) -> None:
    event = _compact_command_event(thread_id, payload, ids=ids, status="running")
    await context.hub.publish(AppEventEnvelope(
        event_id=event.event_id,
        protocol_version="core.app_server.v1",
        seq=0,
        thread_id=thread_id,
        method=CORE_RUN_ITEM_METHOD,
        payload=event.to_dict(),
        created_at=datetime.now(timezone.utc),
        turn_id=event.turn_id or None,
        item_id=event.item_id or None,
        parent_item_id=event.parent_item_id or None,
        client_message_id=None,
    ))


async def _persist_compaction_events(
    context: CoreLiveContext, events: list[RunItemEvent], *, expected_revision: int | None = None,
) -> list[AppEventEnvelope]:
    envelopes = await context.persistence.append_batch_atomic(
        run_item_events=events, expected_revision=expected_revision,
        revision_thread_id=events[0].thread_id, only_new=True, return_state=False,
    )
    for envelope in envelopes:
        await context.hub.publish(envelope)
    return envelopes


def _compact_command_ids(thread_id: str, *, client_command_id: str = "") -> dict[str, str]:
    suffix = client_command_id.strip()
    if not suffix:
        suffix = uuid.uuid4().hex[:12]
    elif len(suffix) > 256 or any(ord(c) < 32 for c in suffix):
        raise ValueError("invalid client_command_id")
    elif len(suffix) > 64 or not suffix.isalnum():
        suffix = "cid-" + hashlib.sha256(suffix.encode("utf-8")).hexdigest()[:32]
    run_id = f"{thread_id}:command:compact:{suffix}"
    return {"run_id": run_id, "turn_id": run_id, "item_id": f"{run_id}:summary"}


def _compact_command_event(
    thread_id: str,
    result: dict[str, Any],
    *,
    ids: dict[str, str],
    status: str,
) -> RunItemEvent:
    content = str(result.get("content") or result.get("summary") or result.get("error") or "")
    cancelled = status == "cancelled" or str(result.get("reason") or "") == "cancelled"
    business_status = "cancelled" if cancelled else str(result.get("status") or status)
    default_label = (
        "正在压缩上下文"
        if status == "running"
        else "压缩已取消"
        if cancelled
        else "压缩未完成"
        if status == "failed"
        else "上下文已压缩"
    )
    payload: dict[str, Any] = {
        "type": "compaction",
        "label": "压缩已取消" if cancelled else str(result.get("label") or default_label),
        "trigger": "manual",
        "compaction_status": business_status,
    }
    if content:
        payload["content"] = content
    if result.get("delta"):
        payload["delta"] = str(result["delta"])
    if result.get("error"):
        payload["error"] = str(result["error"])
    for key in (
        "compacted_messages",
        "retained_messages",
        "before_tokens",
        "after_tokens",
        "limit_tokens",
        "phase",
        "segment",
        "segments",
        "reason",
        "message",
    ):
        if result.get(key) is not None:
            payload[key] = result[key]
    return RunItemEvent(
        kind="message",
        thread_id=thread_id,
        event_id=f"compact:{status}:{uuid.uuid4().hex[:16]}",
        run_id=ids["run_id"],
        turn_id=ids["turn_id"],
        item_id=ids["item_id"],
        status=status,
        payload=payload,
        source="command.execute",
        metadata={"command": "compact"},
    )


def _compact_command_terminal_event(
    thread_id: str,
    *,
    ids: dict[str, str],
    status: str,
    error: str = "",
    receipt: dict[str, Any] | None = None,
) -> RunItemEvent:
    keys = ("status", "reason", "message", "error", "content", "summary", "before_tokens",
            "after_tokens", "limit_tokens", "compacted_messages", "retained_messages", "session_id", "trigger", "label")
    evidence = {key: value[:65536] if isinstance(value, str) else value
                for key in keys if isinstance((value := (receipt or {}).get(key)), (str, int, float, bool))}
    return RunItemEvent(
        kind="status",
        thread_id=thread_id,
        event_id=f"{ids['run_id']}:terminal",
        run_id=ids["run_id"],
        turn_id=ids["turn_id"],
        status=status,
        payload={
            "type": "turn",
            "status": status,
            "raw_end_reason": "command_failed" if status == "failed" else status,
            "message": error,
            "compaction_receipt": evidence,
        },
        source="command.execute",
        metadata={"command": "compact"},
    )
