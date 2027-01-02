from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from .turn_acceptance import CoreAppEventSpec
from lamtools_core.turn.model import ACTIVE_TURN_STATUSES as TURN_ACTIVE_STATUSES


#: A paused turn is owned by the session but not executing: resume must be
#: allowed, while queue dispatch still refuses a running/waiting/stopping one.
ACTIVE_TURN_STATUSES = TURN_ACTIVE_STATUSES | {"interrupting"}
QUEUE_TERMINAL_STATUSES = {"cancelled", "deleted", "dispatched", "sent"}


@dataclass(frozen=True)
class QueueGuidancePlan:
    applied: bool
    reason: str
    input_items: list[dict[str, Any]]
    runtime_input_items: list[dict[str, Any]]
    events: tuple[CoreAppEventSpec, ...]


@dataclass(frozen=True)
class QueueUpdatePlan:
    applied: bool
    reason: str
    payload: dict[str, Any] | None = None


def build_queue_guidance_plan(
    snapshot: dict[str, Any],
    *,
    thread_id: str,
    turn_id: str,
    queue_item_id: str,
    client_message_id: str,
    replacement_text: str | None = None,
) -> QueueGuidancePlan:
    queue = snapshot.get("queue")
    item = next(
        (
            value
            for value in queue if isinstance(value, dict) and str(value.get("queue_item_id") or "") == queue_item_id
        ),
        None,
    ) if isinstance(queue, list) else None
    if item is None or str(item.get("status") or "") != "queued":
        return QueueGuidancePlan(False, "queue_item_unavailable", [], [], ())
    if latest_active_turn_id(snapshot) != turn_id:
        return QueueGuidancePlan(False, "active_turn_mismatch", [], [], ())

    raw_input = item.get("input")
    input_items = [dict(value) for value in raw_input if isinstance(value, dict)] if isinstance(raw_input, list) else []
    raw_runtime_input = item.get("runtime_input")
    runtime_input_items = (
        [dict(value) for value in raw_runtime_input if isinstance(value, dict)]
        if isinstance(raw_runtime_input, list)
        else input_items
    )
    if replacement_text is not None and replacement_text.strip():
        # user:“是否会把附件带上”+(修改引导文字时保留文件引用)。
        input_items = [{"type": "text", "text": replacement_text.strip()}, *[i for i in input_items if i.get("type") == "attachment"]]
        runtime_input_items = input_items
    if not input_items:
        return QueueGuidancePlan(False, "queue_input_unavailable", [], [], ())

    answers = item.get("question_answers")
    if not isinstance(answers, dict) or input_items_text(input_items) != input_items_text(raw_input or []):
        answers = None

    # Guidance is announced to the transcript by the kernel event
    # (`runtime.guidance_received` -> a user bubble), i.e. at the point the
    # model actually takes the instruction in.  A click-time user message
    # would be inserted while the still-streaming response has no ordering
    # anchor, so it renders ABOVE that response and stays there in the durable
    # record — the instruction looked like it had been answered by output
    # written before it (2026-09-28).
    events = (
        CoreAppEventSpec(
            event_id=f"{client_message_id}:steer",
            thread_id=thread_id,
            method="turn/steered",
            turn_id=turn_id,
            client_message_id=client_message_id,
            payload={"type": "turn", "input": input_items, **({"question_answers": deepcopy(answers)} if answers is not None else {})},
        ),
        CoreAppEventSpec(
            event_id=f"{client_message_id}:consume",
            thread_id=thread_id,
            method="queue/itemDeleted",
            turn_id=turn_id,
            item_id=queue_item_id,
            client_message_id=client_message_id,
            payload=queue_delete_payload(queue_item_id=queue_item_id, status="sent"),
        ),
    )
    return QueueGuidancePlan(True, "", input_items, runtime_input_items, events)


def build_queue_update_plan(
    snapshot: dict[str, Any],
    *,
    queue_item_id: str,
    input_items: list[dict[str, Any]],
    runtime_input_items: list[dict[str, Any]] | None = None,
    mode: str | None = None,
) -> QueueUpdatePlan:
    queue = snapshot.get("queue")
    item = next(
        (
            value
            for value in queue
            if isinstance(value, dict) and str(value.get("queue_item_id") or "") == queue_item_id
        ),
        None,
    ) if isinstance(queue, list) else None
    if item is None or str(item.get("status") or "") != "queued":
        return QueueUpdatePlan(False, "queue_item_unavailable")
    # user:“是否会把附件带上”+(旧版纯文字编辑请求也不能删除附件引用)。
    if not any(i.get("type") == "attachment" for i in input_items):
        retained = [dict(i) for i in item.get("input", []) if i.get("type") == "attachment"]
        input_items = [*input_items, *retained]
        if runtime_input_items is not None:
            runtime_input_items = [*runtime_input_items, *retained]
    payload = queue_item_payload(
        queue_item_id=queue_item_id,
        input_items=input_items,
        runtime_input_items=runtime_input_items,
        mode=mode or str(item.get("mode") or "next_turn"),
        runtime_snapshot=(
            dict(item.get("runtime_snapshot"))
            if isinstance(item.get("runtime_snapshot"), dict)
            else None
        ),
    )
    # An edited answer must not retain a stale explicit card identity.
    # A mode-only or unchanged-text edit preserves the original answer.
    if isinstance(item.get("question_answers"), dict) and (
        input_items_text(input_items) != input_items_text(item.get("input") or [])
    ):
        payload["question_answers"] = None
    return QueueUpdatePlan(True, "", payload)


def input_items_text(input_items: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for item in input_items:
        if isinstance(item, dict) and item.get("type") == "text":
            parts.append(str(item.get("text") or ""))
    return "".join(parts).strip()


def input_item_attachment_ids(input_items: list[dict[str, Any]]) -> list[str]:
    ids: list[str] = []
    seen: set[str] = set()
    for item in input_items:
        if not isinstance(item, dict) or item.get("type") != "attachment":
            continue
        raw_id = item.get("attachment_id") or item.get("attachmentId") or item.get("id")
        attachment_id = str(raw_id or "").strip()
        if not attachment_id:
            raise ValueError("attachment_id is required")
        if attachment_id in seen:
            continue
        seen.add(attachment_id)
        ids.append(attachment_id)
    return ids


def queue_item_payload(
    *,
    queue_item_id: str,
    input_items: list[dict[str, Any]],
    runtime_input_items: list[dict[str, Any]] | None = None,
    mode: str = "next_turn",
    status: str = "queued",
    runtime_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    runtime_items = runtime_input_items if runtime_input_items is not None else input_items
    payload = {
        "type": "queue",
        "queue_item_id": queue_item_id,
        "status": status,
        "mode": mode,
        "input": input_items,
        "runtime_input": runtime_items,
    }
    # A queue item owns the exact runtime configuration captured when it was
    # accepted.  Keep this optional for old callers/old queue events, while
    # ensuring new snapshots do not alias mutable request dictionaries.
    if isinstance(runtime_snapshot, dict):
        payload["runtime_snapshot"] = deepcopy(runtime_snapshot)
    return payload


def queue_delete_payload(*, queue_item_id: str, status: str = "cancelled") -> dict[str, Any]:
    return {
        "type": "queue",
        "queue_item_id": queue_item_id,
        "status": status,
    }


def queue_dispatch_payload(
    item: dict[str, Any],
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]] | None:
    queue_item_id = str(item.get("queue_item_id") or "")
    input_items = item.get("input")
    runtime_input_items = item.get("runtime_input")
    if not queue_item_id or not isinstance(input_items, list):
        return None
    if not isinstance(runtime_input_items, list):
        runtime_input_items = input_items
    payload = queue_item_payload(
        queue_item_id=queue_item_id,
        input_items=input_items,
        runtime_input_items=runtime_input_items,
        mode=str(item.get("mode") or "next_turn"),
        status="dispatched",
        runtime_snapshot=(
            dict(item.get("runtime_snapshot"))
            if isinstance(item.get("runtime_snapshot"), dict)
            else None
        ),
    )
    return queue_item_id, input_items, runtime_input_items, payload


def effective_thread_status(snapshot: dict[str, Any]) -> str:
    core = snapshot.get("core")
    core_status = core.get("status") if isinstance(core, dict) else None
    if core_status and core_status != "idle":
        return str(core_status)
    return str(snapshot.get("status") or "idle")


def effective_turn_status(snapshot: dict[str, Any], turn_id: str) -> str:
    core = snapshot.get("core")
    core_turns = core.get("turns") if isinstance(core, dict) else None
    core_turn = core_turns.get(turn_id) if isinstance(core_turns, dict) else None
    core_status = core_turn.get("status") if isinstance(core_turn, dict) else None
    if core_status:
        return str(core_status)

    turns = snapshot.get("turns")
    turn = turns.get(turn_id) if isinstance(turns, dict) else None
    if isinstance(turn, dict):
        return str(turn.get("status") or "")
    return ""


def latest_active_turn_id(snapshot: dict[str, Any]) -> str | None:
    core = snapshot.get("core")
    has_thread_status = bool(snapshot.get("status")) or (
        isinstance(core, dict) and bool(core.get("status"))
    )
    if has_thread_status and effective_thread_status(snapshot) not in ACTIVE_TURN_STATUSES:
        return None
    turns = _merged_turns(snapshot)
    active: list[dict[str, Any]] = []
    for turn_id, turn in turns.items():
        if not isinstance(turn, dict):
            continue
        turn_status = effective_turn_status(snapshot, str(turn.get("turn_id") or turn_id))
        if turn_status in ACTIVE_TURN_STATUSES:
            active.append({**turn, "turn_id": turn.get("turn_id") or turn_id})
    if not active:
        return None
    active.sort(key=lambda item: int(item.get("last_seq") or item.get("seq") or 0), reverse=True)
    return str(active[0].get("turn_id") or "") or None


def queue_order_key(item: dict[str, Any]) -> tuple[int, int, str]:
    """Sort key for queue dispatch/display order.

    user:“排队项可拖拽上下移动重新排序”+(重排序给条目写 position：有 position 的
    条目按它排且始终在无 position 条目之前——那些是重排序之后才入队的新条目，按
    事件序 seq 垫底；旧数据没有任何 position 时行为与原来的 seq 排序一致)。
    """
    position = item.get("position")
    if isinstance(position, (int, float)) and not isinstance(position, bool):
        return (0, int(position), str(item.get("queue_item_id") or ""))
    return (1, int(item.get("seq") or 0), str(item.get("queue_item_id") or ""))


def next_dispatchable_queue_item(snapshot: dict[str, Any]) -> dict[str, Any] | None:
    status = effective_thread_status(snapshot)
    if status not in {"completed", "idle"}:
        return None
    if status == "idle" and snapshot.get("turns"):
        return None

    queue = snapshot.get("queue")
    if not isinstance(queue, list):
        return None
    queued = [
        item
        for item in queue
        if isinstance(item, dict)
        and item.get("status") == "queued"
        and str(item.get("mode") or "next_turn") == "next_turn"
    ]
    if not queued:
        return None
    queued.sort(key=queue_order_key)
    return queued[0]


def _merged_turns(snapshot: dict[str, Any]) -> dict[str, Any]:
    turns: dict[str, Any] = {}
    outer = snapshot.get("turns")
    if isinstance(outer, dict):
        turns.update(outer)
    core = snapshot.get("core")
    core_turns = core.get("turns") if isinstance(core, dict) else None
    if isinstance(core_turns, dict):
        turns.update(core_turns)
    return turns


__all__ = [
    "ACTIVE_TURN_STATUSES",
    "QUEUE_TERMINAL_STATUSES",
    "QueueGuidancePlan",
    "QueueUpdatePlan",
    "build_queue_guidance_plan",
    "build_queue_update_plan",
    "effective_thread_status",
    "effective_turn_status",
    "input_item_attachment_ids",
    "input_items_text",
    "latest_active_turn_id",
    "next_dispatchable_queue_item",
    "queue_delete_payload",
    "queue_dispatch_payload",
    "queue_item_payload",
    "queue_order_key",
]
