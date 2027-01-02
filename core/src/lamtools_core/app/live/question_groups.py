"""Closing question groups without a user message.

user:“跳过等于 done 没问题吧？语义几乎一致。”+(跳过和已答共用同一处关闭逻辑：
组标记 done，只有 closed_reason 不同；跳过不回填任何答案，也不落用户消息。)

The close itself is pure: it mutates the runtime state in place and reports how
many groups it closed, so both the user-message path and the skip path share one
implementation instead of two drifting copies.
"""
from __future__ import annotations

from typing import Any

from lamtools_core.tool.question_spec import close_pending_question_groups, resolve_question_answers


async def commit_question_groups(
    *, store: Any, thread_id: str, reason: str, message: str = "",
    answers: dict[str, Any] | None = None, db_session_factory: Any = None,
    app_event_store: Any = None, thread_snapshot_store: Any = None,
    app_event_hub: Any = None, write_coordinator: Any = None,
) -> None:
    """Persist changed groups and publish the original card's closure fact."""
    if store is None or not thread_id:
        return
    state = await store.get(thread_id)
    if state is None or not isinstance(state.metadata, dict):
        return
    groups = state.metadata.get("question_groups")
    if not isinstance(groups, list) or not groups:
        return
    changed: list[dict[str, Any]] = []
    resolved = resolve_question_answers(groups, message, answers)
    close_pending_question_groups(state, reason=reason, answers=resolved, closed_out=changed)
    if not changed:
        return
    # Existing pre-upgrade groups may lack their logical Turn ID. Recover it
    # from the original card only when the run is not already a canonical Turn.
    snapshot_items = None
    for group in changed:
        run_id = str(group.get("run_id") or state.run_id or "")
        if not group.get("turn_id"):
            if run_id == state.run_id and state.metadata.get("turn_id"):
                group["turn_id"] = str(state.metadata["turn_id"])
            elif run_id.startswith(f"{thread_id}:turn:"):
                group["turn_id"] = run_id
            elif db_session_factory is not None and thread_snapshot_store is not None:
                if snapshot_items is None:
                    async with db_session_factory() as session:
                        snapshot = await thread_snapshot_store.load_items_by_kind(
                            session, thread_id, text_marker='"questionGroup"')
                    snapshot_items = snapshot.get("core", {}).get("items", {})
                item_id = f'{thread_id}:{run_id}:{group.get("call_id")}:tool:question'
                item = snapshot_items.get(item_id, {})
                if item.get("turn_id"):
                    group["turn_id"] = item["turn_id"]
        latest = state.metadata.get("question_group")
        if isinstance(latest, dict) and latest.get("group_id") == group.get("group_id"):
            state.metadata["question_group"] = group
    await store.save(state)
    from lamtools_core.event import CoreEvent
    from ..default_agent import _persist_core_event_live
    for group in changed:
        await _persist_core_event_live(
            CoreEvent(
                name="runtime.question_group", category="decision",
                payload={
                    "group_id": str(group.get("group_id") or ""),
                    "call_id": str(group.get("call_id") or ""),
                    "run_id": str(group.get("run_id") or ""),
                    "questions": list(group.get("questions") or []),
                    "status": "done",
                    "closed_reason": str(group.get("closed_reason") or ""),
                    "asked_at_ms": int(group.get("asked_at_ms") or 0),
                },
                session_id=thread_id, run_id=str(group.get("run_id") or state.run_id or ""),
                turn_id=str(group.get("turn_id") or ""), tags=["question"],
            ), thread_id=thread_id, db_session_factory=db_session_factory,
            app_event_store=app_event_store, thread_snapshot_store=thread_snapshot_store,
            app_event_hub=app_event_hub, write_coordinator=write_coordinator,
        )
