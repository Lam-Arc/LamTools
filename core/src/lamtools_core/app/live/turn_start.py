"""Turn acceptance and explicit continuation of paused turns."""
from __future__ import annotations

# user:“拆分后依旧很大”+(按业务职责分组，保留兼容入口，避免大文件再次集中。)

import asyncio
import time as time_module
import uuid
from typing import Any
from ..event_store import AppEventInput
from ..live_protocol import INVALID_REQUEST, rpc_error, rpc_result
from ..persistence_host import RevisionConflictError
from ..queue_state import latest_active_turn_id
from ..runtime_permissions import overlay_runtime_permissions
from ..steering import GUIDANCE_HANDOFF_IDS
from ..turn_acceptance import TURN_ACCEPTED_METHODS, build_turn_acceptance_plan
from .context import CoreLiveContext, CoreLiveOperationOutcome
from .handoff import complete_turn_handoff


def _turn_start_lock(context: CoreLiveContext, thread_id: str) -> asyncio.Lock:
    """Per-thread lock serializing Rust-backed turn acceptance without blocking other threads."""
    locks = getattr(context.persistence, "_rust_turn_start_locks", None)
    if not isinstance(locks, dict):
        locks = {}
        setattr(context.persistence, "_rust_turn_start_locks", locks)
    lock = locks.get(thread_id)
    if lock is None:
        lock = asyncio.Lock()
        locks[thread_id] = lock
    return lock


def _resume_target_turn(snapshot: dict[str, Any], requested: str) -> tuple[dict[str, Any], str]:
    """Pick the paused turn a resume request names, not the highest seq."""
    turns = snapshot.get("turns") if isinstance(snapshot.get("turns"), dict) else {}
    core = snapshot.get("core") if isinstance(snapshot.get("core"), dict) else {}
    core_turns = core.get("turns") if isinstance(core.get("turns"), dict) else {}
    all_turns = {**core_turns, **turns}
    requested_record = all_turns.get(requested) if requested else None
    if isinstance(requested_record, dict) and str(requested_record.get("status") or "") == "paused":
        latest = requested_record
    else:
        paused_turns = [
            turn for turn in all_turns.values()
            if isinstance(turn, dict) and str(turn.get("status") or "") == "paused"
        ]
        latest = max(
            paused_turns,
            key=lambda turn: int(turn.get("seq") or turn.get("last_seq") or 0),
            default={},
        )
    return latest, str(latest.get("turn_id") or requested or "")


@complete_turn_handoff
async def handle_turn_resume_operation(
    *, request_id: int | str | None, params: dict[str, Any], context: CoreLiveContext,
) -> CoreLiveOperationOutcome:
    """Explicit continuation of the latest interrupted turn, using committed history."""
    from .background import _LIVE_BACKGROUND_TASKS, _spawn_live_background
    from .interactions import _close_open_interactions
    from .params import _expected_revision, _thread_id_from_params
    from .runtime_tasks import _mirror_turn_started, _start_runtime_task
    from .turn_options import _resolve_turn_approval_policy
    from .turn_pause import _resume_session_members
    thread_id = _thread_id_from_params(params)
    requested = str(params.get("turn_id") or params.get("turnId") or "")
    registry = context.host.runtime_task_registry
    if not thread_id:
        return CoreLiveOperationOutcome(response=rpc_error(request_id, code=INVALID_REQUEST, message="thread_id is required"))
    try:
        _expected_revision(params)  # append operation, same validation as turn.start
    except ValueError as exc:
        return CoreLiveOperationOutcome(response=rpc_error(request_id, code=INVALID_REQUEST, message=str(exc)))
    # Stop acknowledges before settlement. Do not race its detached writers or
    # claim release, particularly when the logical Turn ID is reused. A settling
    # task can spawn another terminal writer, so drain the thread's set fully.
    while True:
        pending = [task for task in tuple(_LIVE_BACKGROUND_TASKS)
                   if not task.done() and task.get_name().endswith(f":{thread_id}")]
        if not pending:
            break
        await asyncio.gather(*(asyncio.shield(task) for task in pending), return_exceptions=True)
    client_id = str(params.get("client_message_id") or params.get("clientMessageId") or uuid.uuid4().hex)
    resolved = await _resolve_turn_approval_policy(context=context, params={"thread_id": thread_id})
    # The text typed while the turn was paused. It rides the same turn as a
    # supplementary user input, which is the whole point of sending instead of
    # pressing Continue: one action, and the model sees both.
    raw_input = params.get("input")
    extra_input = [dict(item) for item in raw_input if isinstance(item, dict)] if isinstance(raw_input, list) else []
    skip_group = params.get("skip_question_group_id")
    if "skip_question_group_id" in params and (
        not isinstance(skip_group, str) or not skip_group.strip()
        or params.get("skip_questions") is not True or extra_input
    ):
        return CoreLiveOperationOutcome(response=rpc_error(
            request_id, code=INVALID_REQUEST, message="skip_question_group_id requires an explicit question skip",
        ))
    claimed = ""

    async def write(db):
        nonlocal claimed
        existing = await context.persistence.find_client_event(
            db, thread_id=thread_id, client_message_id=client_id, methods={"turn/started"},
        )
        if existing is not None:
            if skip_group and (
                (requested and existing.turn_id != requested)
                or existing.payload.get("skip_question_group_id", skip_group) != skip_group
            ):
                raise ValueError("question skip receipt does not match the request")
            return existing, None
        snapshot = await context.persistence.load_metadata(db, thread_id)
        latest, turn_id = _resume_target_turn(snapshot, requested)
        if (not turn_id or (requested and requested != turn_id)
                or latest.get("status") != "paused"):
            # Only a paused turn continues. A terminated one is final on
            # purpose: the user asked for it, and re-running it silently would
            # undo that decision.
            raise ValueError("latest turn is not resumable")
        if latest_active_turn_id(snapshot) or registry.active_run_id(thread_id):
            raise ValueError("session has an active turn")
        state = await context.runtime_state_store.get(thread_id) if context.runtime_state_store else None
        from lamtools_core.runtime_owner import LIVE_RUN_STATES, owner_is_live, read_owner
        if state is not None and state.status in LIVE_RUN_STATES and owner_is_live(read_owner(state.metadata)):
            raise ValueError("previous execution is still settling")
        # A first click from a stale second client is not a replay of the
        # earlier answer/skip. Check the durable card before claiming the run,
        # so it cannot accidentally skip the next question in the same turn.
        # Existing clients without a group ID keep the original resume contract.
        if skip_group:
            groups = state.metadata.get("question_groups") if state is not None else None
            if not isinstance(groups, list) or not any(
                isinstance(group, dict)
                and group.get("group_id") == skip_group
                and group.get("status") == "pending"
                and (group.get("turn_id") == turn_id or (
                    not group.get("turn_id") and group.get("run_id") == state.run_id
                ))
                for group in groups
            ):
                raise ValueError("question group is no longer pending; refresh the conversation")
        # The compact snapshot can contain only a turn's status/IDs. Recover
        # its accepted input and settings from the durable acceptance event,
        # rather than assuming the metadata projection retained the payload.
        if any(key not in latest for key in ("input", "runtime_snapshot", "work_root")):
            accepted = await context.persistence.find_turn_event(
                db, thread_id=thread_id, turn_id=turn_id, method="turn/accepted",
            )
            if accepted is not None:
                latest = {**accepted.payload, **latest}
        runtime_snapshot = overlay_runtime_permissions(
            latest.get("runtime_snapshot") or {}, resolved["runtime_snapshot"]
        )
        # user:“模式、权限、思考强度在下一步生效（即时生效）”+(暂停期间改的模式/
        # 思考/浅层在恢复后的下一步生效；模型保持暂停那一回合的值)。
        from ..composer_state import overlay_composer_controls

        runtime_snapshot = overlay_composer_controls(
            runtime_snapshot,
            resolved.get("session_metadata") or {},
        )
        from ..session_architecture import is_protagonist_session
        if is_protagonist_session(thread_id):
            runtime_snapshot["active_mode"] = "work"
        if not registry.accept_run(thread_id, turn_id, turn_id=turn_id):
            raise ValueError("session has an active turn")
        claimed = turn_id
        execution_id = uuid.uuid4().hex
        get_history = getattr(context.runtime_state_store, "get_history", None)
        history = await get_history(thread_id) if callable(get_history) else []
        original_committed = any(
            row.get("metadata", {}).get("turn_id") == turn_id
            and (
                row.get("role") == "user"
                or (row.get("role") == "system" and row.get("metadata", {}).get("origin")
                    in {"member_wake", "turn_resume"})
            )
            for row in history
        )
        from ..queue_state import input_item_attachment_ids
        # Stop can win before the initial kernel input checkpoint. The accepted
        # input is already committed; use it as system continuation context then.
        original_input = (latest.get("input") or []) if not original_committed else []
        # user:“把它作为一个引导信息发进去”+(恢复只携带尚未入历史的原任务；
        # 补充消息持久化为普通引导，由现有消费、去重和显示流程处理)。
        carry_input = original_input
        carry_text = ""
        if carry_input:
            prepared_carry = await context.host.member_hooks.prepare_turn_input(
                thread_id=thread_id, params={**runtime_snapshot, "work_root": latest.get("work_root") or ""},
                input_items=carry_input,
            )
            carry_text = prepared_carry.runtime_text
        event = await context.persistence.append(db, AppEventInput(
            thread_id=thread_id, turn_id=turn_id, method="turn/started", client_message_id=client_id,
            payload={"status": "running", "resumed": True, "run_id": execution_id,
                     **({"skip_question_group_id": skip_group} if skip_group else {})},
        ))
        if extra_input:
            prepared_guidance = await context.host.member_hooks.prepare_turn_input(
                thread_id=thread_id,
                params={**runtime_snapshot, "work_root": latest.get("work_root") or ""},
                input_items=extra_input,
            )
            guidance_id = f"resume-guide:{client_id}"
            await context.persistence.append(db, AppEventInput(
                thread_id=thread_id, turn_id=turn_id, method="turn/steered",
                client_message_id=guidance_id,
                payload={"type": "turn", "input": prepared_guidance.visible_input,
                         "runtime_input": prepared_guidance.runtime_input,
                         "guidance_id": guidance_id,
                         **({"question_answers": params["question_answers"]}
                            if isinstance(params.get("question_answers"), dict) else {})},
            ))
        runtime_start = {
            **runtime_snapshot, "runtime_snapshot": runtime_snapshot,
            "thread_id": thread_id, "turn_id": turn_id, "run_id": execution_id,
            # Pure continuation: the committed history already carries the task
            # and every finished step, so the resumed run adds no synthetic
            # instruction. Only the original task rides along when the pause
            # won the race against its first checkpoint; supplements are steering.
            "text": carry_text,
            "input": carry_input,
            "user_item_id": f"{turn_id}:input:{client_id}" if carry_input else "",
            "attachment_ids": input_item_attachment_ids(carry_input),
            "goal_id": runtime_snapshot.get("goal_id") or (
                state.metadata.get("goal_id", "") if state is not None
                and str(state.metadata.get("turn_id") or state.run_id) == turn_id else ""
            ),
            "origin": "turn_resume", "work_root": latest.get("work_root") or resolved.get("work_root") or "",
        }
        return event, runtime_start

    try:
        event, runtime_start = await context.persistence.write(write)
    except BaseException as exc:
        if claimed:
            registry.release_run(thread_id, run_id=claimed)
        if isinstance(exc, ValueError):
            return CoreLiveOperationOutcome(response=rpc_error(request_id, code=INVALID_REQUEST, message=str(exc)))
        raise
    if runtime_start is not None:
        # Cards from the paused run are superseded by this resume. Closing them
        # must run outside the write coordinator: cancel_interactions and the
        # closure event are writes themselves, and nesting them under this
        # transaction deadlocked the resume.
        await _close_open_interactions(
            context=context, thread_id=thread_id, reason="turn_resumed"
        )
    if runtime_start is not None and (extra_input or params.get("skip_questions") is True):
        from .question_groups import commit_question_groups
        # Resume supplements are accepted user messages; a bare Continue
        # carries no answer, and an explicit Skip never invents one.
        skipping = params.get("skip_questions") is True and not extra_input
        message = "\n".join(str(item.get("text") or "") for item in extra_input
                            if item.get("type") == "text")
        raw_answers = params.get("question_answers")
        await commit_question_groups(
            store=context.runtime_state_store, thread_id=thread_id,
            reason="skipped" if skipping else "user_message",
            message=message, answers=None if skipping else (
                raw_answers if isinstance(raw_answers, dict) else None),
            db_session_factory=context.session_factory,
            app_event_store=context.host.event_store,
            thread_snapshot_store=context.host.snapshot_store,
            app_event_hub=context.hub,
            write_coordinator=context.persistence.write_coordinator,
        )
    # The parked turn is about to run again: clear the pause request so the
    # resumed kernel does not immediately park on the same signal.
    reset_pause = getattr(context.host.runtime_task_registry, "reset_pause_event", None)
    if callable(reset_pause):
        reset_pause(thread_id)
    await context.hub.publish(event)
    if runtime_start is None:
        return CoreLiveOperationOutcome(response=rpc_result(request_id, {
            "turn_id": event.turn_id, "events": [event.to_dict()],
        }))
    # user:“该修修，相关插件也要修”+(恢复先记录执行再启动，快速结束的回合不能被迟到的启动镜像改回运行中)。
    await _mirror_turn_started(
        context=context,
        thread_id=thread_id,
        turn_id=str(runtime_start.get("turn_id") or ""),
        run_id=str(runtime_start.get("run_id") or ""),
        input_payload={"text": str(runtime_start.get("text") or "")},
        resumed=True,
    )
    failure = await _start_runtime_task(context=context, runtime_start=runtime_start)
    # One press continues the whole session: the members a pause parked start
    # again from their own committed history. Members waiting on a question are
    # untouched, that card is still the user's to answer. Detached so the
    # response never waits on member bookkeeping.
    _spawn_live_background(
        _resume_session_members(context=context, thread_id=thread_id),
        label="resume-session-members",
        thread_id=thread_id,
    )
    events = [event] + ([failure[0]] if failure else [])
    return CoreLiveOperationOutcome(
        response=rpc_result(request_id, {"turn_id": runtime_start["turn_id"], "events": [item.to_dict() for item in events]}),
        notify_events=events, runtime_start=runtime_start,
    )


async def handle_turn_replace_operation(
    *, request_id: int | str | None, params: dict[str, Any], context: CoreLiveContext,
) -> CoreLiveOperationOutcome:
    # user:“全做”+(编辑使用独立请求，旧服务端无法把替换误当成普通发送)。
    target = params.get("replace_turn_id")
    if not isinstance(target, str) or not target.strip():
        return CoreLiveOperationOutcome(response=rpc_error(
            request_id, code=INVALID_REQUEST, message="replace_turn_id must identify a turn",
        ))
    return await handle_turn_start_operation(
        request_id=request_id, params=params, context=context, replaced_turn_id=target.strip(),
    )


@complete_turn_handoff
async def handle_turn_start_operation(
    *,
    request_id: int | str | None,
    params: dict[str, Any],
    context: CoreLiveContext,
    guidance_handoff_ids: tuple[str, ...] = (),
    replaced_turn_id: str = "",
) -> CoreLiveOperationOutcome:
    from .background import _logger
    from .events import _app_event_input, _get_running_loop
    from .params import _expected_revision, _include_snapshot_param, _load_snapshot_outside_write_lock
    from .runtime_tasks import _auto_title_session, _fail_runtime_start, _mirror_turn_started, _start_runtime_task
    from .terminal_state import _paused_turn_id
    from .turn_options import (
        _select_turn_active_mode,
        _resolve_turn_approval_policy,
        _runtime_snapshot_with_turn_options,
    )
    thread_id = str(params.get("thread_id") or params.get("threadId") or params.get("session_id") or "").strip()
    client_message_id = str(params.get("client_message_id") or params.get("clientMessageId") or uuid.uuid4().hex)
    # Provenance of an automatic (non-user) turn, e.g. "member_wake". It rides the
    # acceptance and runtime payloads so the projection can mark the turn and its
    # input item, and the kernel can preserve the wake as a marked system-history
    # entry at the model boundary.
    turn_origin = str(params.get("origin") or params.get("turn_origin") or "").strip()
    input_items = params.get("input")
    if not thread_id or not isinstance(input_items, list):
        return CoreLiveOperationOutcome(
            response=rpc_error(request_id, code=INVALID_REQUEST, message="thread_id and input are required")
        )
    # user:“手动终止后才能继续”+(失败收尾遇到暂时性数据库故障时，下次发送先补写终态，无需手动终止)。
    from ..session_architecture import validate_live_role
    try:
        await validate_live_role(context, thread_id, params)
    except ValueError as exc:
        return CoreLiveOperationOutcome(response=rpc_error(request_id, code=INVALID_REQUEST, message=str(exc)))
    from .terminal_repair_ledger import TerminalRepairDeferred, TerminalRepairObsolete

    repairs = context.host.pending_terminal_failures
    if not context.host.runtime_task_registry.active_run_id(thread_id):
        ledger = context.host.terminal_repair_ledger
        durable = await asyncio.to_thread(ledger.for_thread, thread_id) if ledger is not None else {}
        pending = {**durable, **{key: value for key, value in repairs.items() if key[0] == thread_id}}
        for key, failure_message in pending.items():
            _, pending_turn, pending_attempt = key
            if context.host.runtime_task_registry.active_run_id(thread_id):
                break
            try:
                await _fail_runtime_start(
                    context=context, thread_id=thread_id, turn_id=pending_turn,
                    run_id=pending_attempt, message=failure_message, repair_only=True,
                )
            except (TerminalRepairDeferred, TerminalRepairObsolete):
                continue
    try:
        expected_revision = _expected_revision(params)
    except ValueError as exc:
        return CoreLiveOperationOutcome(response=rpc_error(request_id, code=INVALID_REQUEST, message=str(exc)))
    if replaced_turn_id and expected_revision is None:
        return CoreLiveOperationOutcome(response=rpc_error(
            request_id, code=INVALID_REQUEST, message="expected_revision is required for historical replacement",
        ))

    turn_id = str(params.get("turn_id") or params.get("turnId") or f"{thread_id}:turn:{uuid.uuid4().hex[:12]}")
    user_item_id = str(params.get("user_item_id") or params.get("userItemId") or f"{turn_id}:user")
    run_claimed = False
    # 发送确认的分段计时：从请求落到本处理器开始，到运行时任务起来为止。
    # 一行一条，只用于观察发送链路，不参与任何业务判断。
    _enter = time_module.perf_counter()

    # Capture the session's initial permission state in the acceptance event.
    # Running toolboxes refresh these fields from the session before each tool
    # boundary, while the remaining runtime options stay turn-scoped.
    # user:“全修”+(历史替换校验前只读旧会话配置，缺省值初始化不能改变需要校验的版本)。
    async def replay_acceptance(accepted):
        result: dict[str, Any] = {"events": [accepted.to_dict()]}
        if _include_snapshot_param(params):
            refreshed = await _load_snapshot_outside_write_lock(context, thread_id)
            if refreshed is not None:
                result["snapshot"] = refreshed
        return CoreLiveOperationOutcome(response=rpc_result(request_id, result), notify_events=[accepted])

    async with context.session_factory() as read_db:
        known = await context.persistence.find_client_event(
            read_db, thread_id=thread_id, client_message_id=client_message_id, methods=TURN_ACCEPTED_METHODS,
        )
        accepted_mode = None if known is not None else await context.persistence.first_accepted_mode(read_db, thread_id)
    if known is not None:
        return await replay_acceptance(known)

    edit_options = {"persist_defaults": False}
    try:
        resolved = await _resolve_turn_approval_policy(
            context=context, params={**params, "thread_id": thread_id}, **edit_options,
        )
    except ValueError as exc:
        return CoreLiveOperationOutcome(
            response=rpc_error(request_id, code=INVALID_REQUEST, message=str(exc))
        )
    # user:“架构调整，输入框的信息作为‘输入参数组’按会话持久化保存”+(显式参数
    # 优先；CLI/自动回合没带模式、模型、档位时，从该会话自己的参数组补齐)。
    from ..composer_state import inherit_composer_params

    _t_resolved = time_module.perf_counter()
    raw_requested_mode = params.get("active_mode", params.get("activeMode"))
    params = inherit_composer_params(params, resolved.get("session_metadata") or {})
    if accepted_mode is None and not turn_origin and raw_requested_mode is None:
        params.pop('active_mode', None)  # old abandoned draft modes must not become the default
    params, fixed_active_mode = _select_turn_active_mode(
        params=params, session_metadata=resolved.get("session_metadata") or {}, accepted_mode=accepted_mode, thread_id=thread_id,
    )
    if fixed_active_mode is not None:
        resolved["active_mode"] = fixed_active_mode
    # Clients and automatic continuations need not repeat the project path on
    # every message. Resolve it before composer preparation and persist the
    # same root that the tools/runtime will receive.
    if not (params.get("work_root") or params.get("workRoot")) and resolved.get("work_root"):
        params = {**params, "work_root": resolved["work_root"]}
    _t_prep_start = time_module.perf_counter()
    try:
        prepared = await context.host.member_hooks.prepare_turn_input(
            thread_id=thread_id, params=params, input_items=input_items,
        )
    except ValueError as exc:
        return CoreLiveOperationOutcome(
            response=rpc_error(request_id, code=INVALID_REQUEST, message=str(exc))
        )
    _t_prep_done = time_module.perf_counter()
    turn_runtime_snapshot = _runtime_snapshot_with_turn_options(
        resolved["runtime_snapshot"],
        params=params,
        active_mode=resolved.get("active_mode"),
    )
    _t_prepared = time_module.perf_counter()


    async def _run_turn_acceptance(db: Any, *, use_atomic_append: bool = False):
        nonlocal run_claimed
        if run_claimed:
            # user:“全做”+(写事务回滚后重试，释放上一次还未提交的运行占位)。
            context.host.runtime_task_registry.release_run(thread_id, run_id=turn_id)
            run_claimed = False
        _w0 = time_module.perf_counter()
        existing = await context.persistence.find_client_event(
            db,
            thread_id=thread_id,
            client_message_id=client_message_id,
            methods=TURN_ACCEPTED_METHODS,
        )
        _w1 = time_module.perf_counter()
        _logger.info("[PERF:turn_start:write] find_client_event=%.3fs", _w1 - _w0)
        if existing is not None:
            return ("existing", existing, None, None, None, False, [])

        # user:“全修”+(编辑只允许在打开编辑时看到的历史版本上截断；已接收的同一请求可查回执)。
        if replaced_turn_id:
            await context.persistence.assert_revision(db, thread_id, expected_revision)
        _w2 = time_module.perf_counter()
        snapshot = await context.persistence.load_metadata(db, thread_id)
        _w3 = time_module.perf_counter()
        _logger.info("[PERF:turn_start:write] load_metadata=%.3fs", _w3 - _w2)
        active_run_id = latest_active_turn_id(snapshot) or context.host.runtime_task_registry.active_run_id(thread_id)
        if active_run_id:
            return CoreLiveOperationOutcome(
                response=rpc_error(
                    request_id,
                    code=INVALID_REQUEST,
                    message="session has an active turn",
                    data={
                        "code": "SESSION_BUSY",
                        "reason": "active_turn_exists",
                        "active_run_id": active_run_id,
                    },
                )
            )
        is_continuation = not replaced_turn_id and str(
            params.get("origin") or params.get("turn_origin") or ""
        ).strip() == "turn_resume"
        # Historical replacement removes the paused tail as part of the same transaction.
        paused_turn_id = "" if is_continuation or replaced_turn_id else _paused_turn_id(snapshot)
        if paused_turn_id:
            return CoreLiveOperationOutcome(
                response=rpc_error(
                    request_id,
                    code=INVALID_REQUEST,
                    message="session has a paused turn",
                    data={
                        "code": "SESSION_PAUSED",
                        "reason": "paused_turn_exists",
                        "paused_turn_id": paused_turn_id,
                    },
                )
            )
        revision_before_mode = await context.persistence.current_revision(db, thread_id) if use_atomic_append else None
        current_mode = await context.persistence.first_accepted_mode(db, thread_id)
        if current_mode != accepted_mode and fixed_active_mode is not None:
            _, current_choice = _select_turn_active_mode(
                params=params, session_metadata=resolved.get("session_metadata") or {}, accepted_mode=current_mode, thread_id=thread_id,
            )
            if current_choice != fixed_active_mode:
                return CoreLiveOperationOutcome(response=rpc_error(
                    request_id, code=INVALID_REQUEST, message="会话模式已由先接收的消息确定，请重发此消息",
                    data={"code": "SESSION_MODE_CHANGED"},
                ))
        pin_mode = fixed_active_mode if not turn_origin and current_mode is None else None
        mode_revision = revision_before_mode if pin_mode is not None else None
        prior_item_order = snapshot.get("item_order") if isinstance(snapshot, dict) else None
        is_first_message = not prior_item_order
        if not context.host.runtime_task_registry.accept_run(thread_id, turn_id, turn_id=turn_id):
            return CoreLiveOperationOutcome(
                response=rpc_error(
                    request_id,
                    code=INVALID_REQUEST,
                    message="session has an active turn",
                    data={
                        "code": "SESSION_BUSY",
                        "reason": "active_turn_exists",
                        "active_run_id": context.host.runtime_task_registry.active_run_id(thread_id),
                    },
                )
            )

        run_claimed = True
        try:
            rollback_events = []
            if replaced_turn_id:
                from lamtools_core.checkpoint import CoreCheckpointConversationBackend, _require_inactive_session_in_db

                # user:“全做”+(回退和接收替换消息在同一个写事务中提交，任一步失败都保留原来历史)。
                await _require_inactive_session_in_db(db, thread_id)
                backend = CoreCheckpointConversationBackend(
                    context.session_factory,
                    event_store=context.event_store,
                    snapshot_store=context.snapshot_store,
                )
                await backend.rollback_conversation_before_turn(
                    db, session_id=thread_id, turn_id=replaced_turn_id, event_sink=rollback_events,
                )
                remaining = await context.persistence.load_metadata(db, thread_id)
                is_first_message = not remaining.get("item_order")
            materialized = await context.host.member_hooks.materialize_turn(
                db=db,
                thread_id=thread_id,
                turn_id=turn_id,
                user_item_id=user_item_id,
                client_message_id=client_message_id,
                prepared=prepared,
                params=params,
            )
            if materialized.turn_id != turn_id or materialized.user_item_id != user_item_id:
                raise ValueError("member turn materialization must preserve Core acceptance ids")
            plan = build_turn_acceptance_plan(
                thread_id=thread_id,
                turn_id=turn_id,
                user_item_id=user_item_id,
                client_message_id=client_message_id,
                input_items=prepared.visible_input,
                work_root=prepared.work_root,
                turn_payload_extra={
                    **materialized.turn_payload_extra,
                    "runtime_snapshot": turn_runtime_snapshot,
                    **({"session_active_mode": pin_mode} if pin_mode is not None else {}),
                    **({"origin": turn_origin} if turn_origin else {}),
                    **({"replaces_turn_id": replaced_turn_id, "rollback_event_id": rollback_events[0].event_id}
                       if rollback_events else {}),
                    # user:“去找消息发送/引导/排队/分叉/编辑中最应优化/重构的地方”+(引导转成新回合时，回合接收和转发凭据同一次提交)。
                    **({GUIDANCE_HANDOFF_IDS: list(guidance_handoff_ids)} if guidance_handoff_ids else {}),
                },
                user_payload_extra={
                    **materialized.user_payload_extra,
                    **(
                        {"origin": turn_origin, "type": "systemMessage", "role": "system"}
                        if turn_origin
                        else {}
                    ),
                },
                include_turn_status=materialized.include_turn_status,
            )
            _w4 = time_module.perf_counter()
            if use_atomic_append:
                envelopes = await context.persistence.append_batch_atomic(
                    app_events=[_app_event_input(plan.turn_accepted), _app_event_input(plan.user_item)],
                    run_item_events=[plan.running_status],
                    **({"expected_revision": mode_revision, "revision_thread_id": thread_id}
                       if mode_revision is not None else {}),
                )
            else:
                envelopes = await context.persistence.append_batch(
                    db,
                    app_events=[_app_event_input(plan.turn_accepted), _app_event_input(plan.user_item)],
                    run_item_events=[plan.running_status],
                )
            _w5 = time_module.perf_counter()
            _logger.info("[PERF:turn_start:write] append_batch=%.3fs", _w5 - _w4)
            accepted, user, running = envelopes[0], envelopes[1], envelopes[2]
            return ("applied", accepted, user, running, materialized, is_first_message, rollback_events)
        except BaseException:
            context.host.runtime_task_registry.release_run(thread_id, run_id=turn_id)
            run_claimed = False
            raise

    try:
        if context.persistence.can_use_rust_write and not replaced_turn_id:
            # user:“实现，我需要最后可感觉到的体验优化”+(发送确认走 Rust 读池+单写事务，不再占着 Python SQLiteWriteCoordinator)。
            async with _turn_start_lock(context, thread_id):
                async with context.session_factory() as read_db:
                    write_result = await _run_turn_acceptance(read_db, use_atomic_append=True)
        else:
            write_result = await context.persistence.write(_run_turn_acceptance)
    except RevisionConflictError as exc:
        async with context.session_factory() as check_db:
            prior = await context.persistence.find_client_event(
                check_db, thread_id=thread_id, client_message_id=client_message_id, methods=TURN_ACCEPTED_METHODS,
            )
        if prior is not None:
            return await replay_acceptance(prior)
        return CoreLiveOperationOutcome(response=rpc_error(
            request_id, code=INVALID_REQUEST, message="会话已更新，本条消息没有接收，请刷新后重试",
            data={"code": "REVISION_CONFLICT", "current_revision": exc.current_revision},
        ))
    except (LookupError, ValueError) as exc:
        if not replaced_turn_id:
            raise
        return CoreLiveOperationOutcome(response=rpc_error(request_id, code=INVALID_REQUEST, message=str(exc)))
    except BaseException:
        if run_claimed:
            context.host.runtime_task_registry.release_run(thread_id, run_id=turn_id)
        raise
    _t1 = time_module.perf_counter()
    if isinstance(write_result, CoreLiveOperationOutcome):
        return write_result
    include_snapshot = _include_snapshot_param(params)
    response_snapshot: dict[str, Any] | None = None
    outcome_kind, accepted, user, running, materialized, is_first_message, rollback_events = write_result
    if outcome_kind == "existing":
        return await replay_acceptance(accepted)

    # Best-effort: generate a short title from the first user message.
    if is_first_message and context.host.llm_client and prepared.runtime_text:
        loop = _get_running_loop()
        loop.create_task(_auto_title_session(
            context=context,
            thread_id=thread_id,
            first_message=prepared.runtime_text,
            model_id=str(params.get("model_id") or params.get("modelId") or "").strip(),
        ))

    # The toolbox reads imagegen credentials from the app's private config.
    # Never embed even a masked settings snapshot in the turn acceptance.
    _t_assembled = time_module.perf_counter()
    runtime_start = {
        "thread_id": thread_id,
        "turn_id": turn_id,
        "user_message_id": user_item_id,
        "text": prepared.runtime_text,
        "input": prepared.runtime_input,
        "question_answers": params.get("question_answers")
            if isinstance(params.get("question_answers"), dict) else None,
        "work_root": prepared.work_root,
        "approval_policy": turn_runtime_snapshot["approval_policy"],
        "active_tier": turn_runtime_snapshot["active_tier"],
        "tier_tools": resolved["tier_tools"],
        "active_mode": resolved["active_mode"],
        "instructions": str(params.get("instructions") or ""),
        "request_local_late_context": str(params.get("request_local_late_context") or ""),
        "allow_access_outside_workdir": turn_runtime_snapshot["allow_access_outside_workdir"],
        "permission_preset": turn_runtime_snapshot["permission_preset"],
        "runtime_snapshot": turn_runtime_snapshot,
        "model_id": str(params.get("model_id") or params.get("modelId") or ""),
        "reasoning_level": str(params.get("reasoning_level") or params.get("reasoningLevel") or ""),
        "thinking_enabled": params.get("thinking_enabled") if isinstance(params.get("thinking_enabled"), bool) else None,
        "thinking_budget": params.get("thinking_budget") if isinstance(params.get("thinking_budget"), int) else None,
        "reasoning_effort": str(params.get("reasoning_effort") or params.get("reasoningEffort") or ""),
        "shallow_thinking_enabled": (
            params.get("shallow_thinking_enabled")
            if isinstance(params.get("shallow_thinking_enabled"), bool)
            else None
        ),
        "context_window_tokens": (
            params.get("context_window_tokens")
            if isinstance(params.get("context_window_tokens"), int)
            and not isinstance(params.get("context_window_tokens"), bool)
            and params.get("context_window_tokens") > 0
            else None
        ),
        "goal_id": str(params.get("goal_id") or params.get("goalId") or "").strip(),
        "max_tokens": (
            params.get("max_tokens")
            if isinstance(params.get("max_tokens"), int)
            and not isinstance(params.get("max_tokens"), bool)
            and params.get("max_tokens") > 0
            else None
        ),
        "temperature": (
            float(params.get("temperature"))
            if isinstance(params.get("temperature"), (int, float))
            and not isinstance(params.get("temperature"), bool)
            else None
        ),
        "compact_trigger_tokens": (
            params.get("compact_trigger_tokens")
            if isinstance(params.get("compact_trigger_tokens"), int)
            and not isinstance(params.get("compact_trigger_tokens"), bool)
            and params.get("compact_trigger_tokens") > 0
            else None
        ),
        "compact_limit_tokens": (
            params.get("compact_limit_tokens")
            if isinstance(params.get("compact_limit_tokens"), int)
            and not isinstance(params.get("compact_limit_tokens"), bool)
            and params.get("compact_limit_tokens") > 0
            else None
        ),
        **prepared.runtime_extras,
        **materialized.runtime_extras,
        **({"origin": turn_origin} if turn_origin else {}),
    }
    events = [*rollback_events, accepted, user, running]
    _t2 = time_module.perf_counter()
    for event in events:
        await context.hub.publish(event)
    _t3 = time_module.perf_counter()
    await _mirror_turn_started(
        context=context,
        thread_id=thread_id,
        turn_id=turn_id,
        run_id=turn_id,
        input_payload={"text": str(runtime_start.get("text") or "")},
        resumed=False,
    )
    start_failure = await _start_runtime_task(context=context, runtime_start=runtime_start)
    _t4 = time_module.perf_counter()
    if start_failure is not None:
        failure_event, failure_snapshot = start_failure
        events.append(failure_event)
        # 失败终态快照比提交后的常规快照更新（含 failed 终态），必须覆盖。
        if include_snapshot:
            response_snapshot = failure_snapshot
    elif include_snapshot:
        # user:“修”+(可选的完整响应快照装配放到事件广播与后台启动之后，
        # 避免慢快照把界面可见与任务开跑卡在“已写 running 但未通知”的窗口里)。
        response_snapshot = await _load_snapshot_outside_write_lock(context, thread_id)
    _logger.info("[live:handle_turn_start] dispatched background task thread_id=%s turn_id=%s model=%s",
                  thread_id, turn_id, runtime_start.get("model_id") or "default")
    response_payload = {
        "events": [event.to_dict() for event in events],
        "runtime_start": runtime_start,
    }
    if response_snapshot is not None:
        response_payload["snapshot"] = response_snapshot
    # 发送链路唯一一条分段计时（approve=选项解析 prepare=输入准备 write=接收事务
    # assemble=响应装配 publish=事件广播 start=运行时启动），长期盯发送耗时用。
    _t_total = time_module.perf_counter()
    _logger.info(
        "[PERF:turn_start] total=%.3fs approve=%.3fs hooks=%.3fs prepare=%.3fs"
        " write=%.3fs assemble=%.3fs publish=%.3fs start=%.3fs events=%d thread_id=%s",
        _t_total - _enter,
        _t_resolved - _enter,
        _t_prep_done - _t_prep_start,
        _t_prepared - _t_prep_done,
        _t1 - _t_prepared,
        _t_assembled - _t1,
        _t3 - _t_assembled,
        _t4 - _t3,
        len(events),
        thread_id,
    )
    return CoreLiveOperationOutcome(
        response=rpc_result(request_id, response_payload),
        notify_events=events,
        runtime_start=runtime_start,
    )
