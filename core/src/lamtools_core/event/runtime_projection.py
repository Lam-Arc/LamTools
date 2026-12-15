"""Map runtime facts into canonical run item events."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha1
from pathlib import Path
from typing import Any

from lamtools_core.event.run_item import RunItemEvent
from lamtools_core.llm.helpers import (
    _cache_creation_tokens_from_usage,
    _cached_tokens_from_usage,
)
from lamtools_core.tool.text_preview import bounded_text, utf8_prefix
from lamtools_core.turn.model import TERMINAL_ITEM_STATUSES

TERMINAL_STATUSES = TERMINAL_ITEM_STATUSES
DEFAULT_RUNTIME_PREVIEW_CHARS = 25565
APPROVAL_OPTIONS = [
    {
        "id": "approve",
        "label": "批准执行",
        "description": "允许后端继续执行这个工具调用。",
        "response": "approve",
    },
    {
        "id": "deny",
        "label": "拒绝执行",
        "description": "不执行这个工具调用，本轮停在等待点。",
        "response": "deny",
    },
]


@dataclass
class RuntimeProjectionInput:
    id: str
    thread_id: str
    group: str
    source: str
    phase: str | None
    status: str | None
    sequence: int | None
    summary: str = ""
    preview: str = ""
    full_text: str = ""
    metadata: dict[str, Any] | None = None
    created_at: datetime | None = None


def runtime_group_from_event_name(event_name: str) -> str:
    if event_name.startswith("runtime.tool"):
        return "tool"
    if event_name.startswith("runtime.verification"):
        return "verification"
    if event_name.startswith("runtime.repair"):
        return "verification"
    if event_name in {
        "runtime.done", "runtime.failed", "runtime.cancelled", "runtime.waiting",
        "runtime.paused", "runtime.started",
    }:
        return "system"
    return "plan"


def runtime_summary_from_event_name(event_name: str, payload: dict[str, Any]) -> str:
    if event_name == "runtime.started":
        return "开始理解任务。"
    if event_name == "runtime.tool.started":
        return f"开始执行工具：{payload.get('tool_name') or 'tool'}"
    if event_name == "runtime.tool.finished":
        return f"工具完成：{payload.get('tool_name') or 'tool'}"
    if event_name == "runtime.verification":
        return str(payload.get("summary") or "正在验证结果。")
    if event_name == "runtime.repair":
        return "根据验证结果调整。"
    if event_name == "runtime.done":
        return str(payload.get("message") or "任务已完成。")
    if event_name == "runtime.failed":
        return str(payload.get("error") or payload.get("message") or "任务失败。")
    if event_name == "runtime.cancelled":
        return str(payload.get("message") or "任务已取消。")
    if event_name == "runtime.paused":
        return str(payload.get("message") or "任务已暂停。")
    if event_name == "runtime.reply":
        return "生成最终回复。"
    if event_name == "runtime.reply_delta":
        return str(payload.get("summary") or payload.get("message") or "")
    if event_name == "runtime.model_phase":
        return {
            "request_building": "正在准备模型请求。",
            "request_sent": "请求已发送，等待模型回应。",
            "first_token": "模型开始返回内容。",
        }.get(str(payload.get("phase") or ""), "模型请求进行中。")
    return str(payload.get("summary") or payload.get("message") or event_name)


def runtime_payload_preview(value: Any, *, max_text_chars: int = DEFAULT_RUNTIME_PREVIEW_CHARS) -> Any:
    if isinstance(value, dict):
        return {
            str(k): runtime_payload_preview(v, max_text_chars=max_text_chars)
            for k, v in list(value.items())[:40]
        }
    if isinstance(value, list):
        return [runtime_payload_preview(v, max_text_chars=max_text_chars) for v in value[:20]]
    if isinstance(value, str):
        return value[:max_text_chars]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:max_text_chars]


def event_run_id(metadata: dict[str, Any] | None, *, fallback_run_id: str) -> str:
    payload = (metadata or {}).get("payload")
    if isinstance(payload, dict) and payload.get("run_id"):
        return str(payload.get("run_id"))
    if (metadata or {}).get("run_id"):
        return str((metadata or {}).get("run_id"))
    return fallback_run_id


def event_response_index(payload: dict[str, Any]) -> str:
    raw = payload.get("response_index")
    if raw is None or raw == "":
        return ""
    return str(raw)


def event_model_call_id(metadata: dict[str, Any] | None, *, fallback_run_id: str) -> str:
    payload = (metadata or {}).get("payload")
    payload = payload if isinstance(payload, dict) else {}
    run_id = event_run_id(metadata, fallback_run_id=fallback_run_id)
    response_index = event_response_index(payload)
    return f"{run_id}:response-{response_index}" if response_index else run_id


def tool_call_id_from_payload(payload: dict[str, Any], *, fallback_call_id: str, sequence: int, turn_id: str) -> str:
    direct = payload.get("tool_call_id") or payload.get("call_id")
    if direct:
        raw = str(direct)
        return raw if raw.startswith(f"{fallback_call_id}:") else f"{fallback_call_id}:{raw}"
    part_id = str(payload.get("part_id") or "")
    if part_id.startswith("part-") and len(part_id) > 5:
        raw = part_id[5:]
        return raw if raw.startswith(f"{fallback_call_id}:") else f"{fallback_call_id}:{raw}"
    return f"{turn_id}:{fallback_call_id}:tool:{sequence}"


def raw_tool_call_id_from_payload(payload: dict[str, Any], storage_tool_call_id: str) -> str:
    direct = payload.get("tool_call_id") or payload.get("call_id")
    if direct:
        return str(direct)
    part_id = str(payload.get("part_id") or "")
    if part_id.startswith("part-") and len(part_id) > 5:
        return part_id[5:]
    return storage_tool_call_id


def tool_args_from_payload(payload: dict[str, Any]) -> dict[str, Any] | None:
    raw = payload.get("tool_args") or payload.get("arguments") or payload.get("args")
    return raw if isinstance(raw, dict) else None


def usage_tokens(usage: dict[str, Any], *names: str) -> int | None:
    for name in names:
        value = usage.get(name)
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.isdigit():
            return int(value)
    return None


def visible_runtime_part_content(
    payload: dict[str, Any],
    *,
    full_text: str,
    preview: str,
    summary: str,
) -> str:
    for value in (
        payload.get("content"),
        payload.get("detail"),
        payload.get("summary"),
        full_text,
        preview,
        summary,
    ):
        text = str(value or "").strip()
        if text and text != "runtime.part":
            return text
    return ""


def runtime_projection_to_run_item_events(fact: RuntimeProjectionInput) -> list[RunItemEvent]:
    return runtime_fact_to_run_item_events(
        thread_id=fact.thread_id,
        event_id=fact.id,
        group=fact.group,
        source=fact.source,
        phase=fact.phase,
        status=fact.status,
        sequence=fact.sequence,
        summary=fact.summary,
        preview=fact.preview,
        full_text=fact.full_text,
        metadata=fact.metadata,
        created_at=fact.created_at,
    ) or []


def runtime_fact_to_run_item_events(
    *,
    thread_id: str,
    event_id: str,
    group: str,
    source: str,
    phase: str | None,
    status: str | None,
    sequence: int | None,
    summary: str = "",
    preview: str = "",
    full_text: str = "",
    metadata: dict[str, Any] | None = None,
    created_at: datetime | None = None,
) -> list[RunItemEvent] | None:
    fact = RuntimeProjectionInput(
        id=event_id,
        thread_id=thread_id,
        group=group,
        source=source,
        phase=phase,
        status=status,
        sequence=sequence,
        summary=summary,
        preview=preview,
        full_text=full_text,
        metadata=metadata,
        created_at=created_at or datetime.now(timezone.utc),
    )
    payload = _payload(fact)
    sub_agent = payload.get("sub_agent") if isinstance(payload.get("sub_agent"), dict) else None
    phase = str(fact.phase or "")
    status = str(fact.status or "")
    run_id = event_run_id(fact.metadata, fallback_run_id="")
    turn_id = _turn_id(fact, payload)
    base = {
        "thread_id": fact.thread_id,
        "event_id": fact.id,
        "run_id": run_id,
        "turn_id": turn_id,
        "seq": int(fact.sequence or 0),
        "source": fact.source,
        "created_at_ms": _created_at_ms(fact),
        "parent_item_id": _sub_agent_parent_item_id(fact, sub_agent),
        "metadata": {
            "runtime_phase": phase,
            "runtime_group": fact.group,
            "run_id": run_id,
            "turn_id": turn_id,
            **({"sub_agent": sub_agent} if sub_agent is not None else {}),
        },
    }

    if phase == "runtime.model_phase":
        model_phase = str(payload.get("phase") or "").strip()
        if not model_phase:
            return None
        phase_payload: dict[str, Any] = {"phase": model_phase}
        for key in ("response_index", "at_ms", "elapsed_ms", "ttft_ms"):
            value = payload.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                phase_payload[key] = value
        # Turn-level live fact: no item_id, so clients must not materialize a
        # transcript row for it. The app store applies it to the owning turn.
        return [
            RunItemEvent(
                kind="model_phase",
                item_id="",
                status="running",
                payload=phase_payload,
                **base,
            )
        ]

    if phase == "runtime.reply_delta":
        text = _text_from_event(fact, payload)
        metrics = (
            {}
            if payload.get("usage_reported_separately") is True
            else _usage_metrics(payload)
        )
        events: list[RunItemEvent] = []
        if text:
            content_base = {**base, "event_id": _content_event_id(fact, "reply-delta", text)}
            events.append(RunItemEvent(
                kind="message",
                item_id=_agent_item_id(fact, payload),
                status="running",
                payload={"type": "agentMessage", "delta": text},
                **content_base,
            ))
        if metrics:
            events.append(RunItemEvent(
                kind="usage",
                item_id=_usage_item_id(fact, payload),
                status="running",
                payload={"type": "turn", "runtime_metrics": metrics},
                usage=metrics,
                **base,
            ))
        return events

    if phase == "runtime.tool.started":
        arguments = payload.get("arguments") or payload.get("tool_args") or {}
        item_payload = {
            "type": "dynamicToolCall",
            "tool_name": _tool_name(payload),
            "arguments": _display_tool_arguments(_tool_name(payload), arguments),
            "summary": fact.summary or fact.preview or "",
        }
        input_preview = extract_tool_input_preview_from_arguments(_tool_name(payload), arguments)
        if input_preview:
            item_payload["input_preview"] = input_preview
        return [
            RunItemEvent(
                kind="tool_call",
                item_id=_tool_item_id(fact, payload),
                status="running",
                payload=item_payload,
                **base,
            )
        ]

    if phase == "runtime.tool.finished":
        payload_metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
        completed_status = (
            "waiting"
            if payload_metadata.get("decision") == "wait"
            else "completed"
            if status in {"ok", "completed", "done"}
            else "failed"
        )
        item_id = _tool_item_id(fact, payload)
        result_text = str(payload.get("content") or payload.get("tool_result") or fact.preview or fact.summary or "")
        return [
            RunItemEvent(
                kind="tool_result",
                item_id=item_id,
                status=completed_status,
                payload={
                    "type": "dynamicToolCall",
                    "tool_name": _tool_name(payload),
                    "delta": fact.preview or fact.summary or str(payload.get("result") or payload.get("error") or ""),
                    "tool_result": result_text,
                    "replace": True,
                    # 图片 data URL 只保留在条目 artifacts 里（UI 从那里渲染）；
                    # payload 元数据不再携带第二份，否则每张图在快照里存三遍。
                    "metadata": _metadata_without_inline_image(payload_metadata),
                    "status": completed_status,
                    "error": str(payload.get("error") or "") or None,
                    **(
                        {"error_code": str(payload.get("error_code") or "")}
                        if str(payload.get("error_code") or "")
                        else {}
                    ),
                },
                artifacts=[
                    _artifact_payload(fact.thread_id, turn_id, item_id, artifact)
                    for artifact in _artifact_sources(payload)
                ],
                **base,
            )
        ]

    if phase == "runtime.question_group":
        # user:“不将原始聊天输入栏替换为提问卡”+(提问先以正文清单呈现：用户直接读题、
        # 直接在输入栏回答；组内控件另行接入，不阻塞这条链路。)
        questions = payload.get("questions")
        questions = questions if isinstance(questions, list) else []
        lines: list[str] = []
        for index, item in enumerate(questions, start=1):
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            marks = []
            if bool(item.get("required")):
                marks.append("必答")
            kind = str(item.get("type") or "text")
            marks.append({"single": "单选", "multiple": "多选", "text": "文本"}.get(kind, kind))
            options = [
                str(option.get("label") or "").strip()
                for option in item.get("options") or []
                if isinstance(option, dict) and str(option.get("label") or "").strip()
            ]
            suffix = f"（{'，'.join(marks)}）" if marks else ""
            option_text = " / ".join(options) if options else "自由输入"
            lines.append(f"{index}. {title}{suffix}：{option_text}")
        content = ("需要你回答：" + "\n".join(lines)) if lines else "需要你回答（题目数据缺失）"
        # user:“它确实收到了我的回答”+(组关掉之后要发一条同一身份的事件：这里把关闭原因与
        # 题目上的答案一起投影进分片，界面据此判定"已回答"；没关的仍然是 waiting。)
        closed_reason = str(payload.get("closed_reason") or "").strip()
        group_status = str(payload.get("status") or "pending").strip().lower()
        is_closed = bool(closed_reason) or group_status in {"done", "closed", "completed"}
        question_payload: dict[str, Any] = {
            "type": "questionGroup",
            "content": content,
            "question_group_id": str(payload.get("group_id") or ""),
            "questions": list(questions),
        }
        if is_closed:
            question_payload["closed_reason"] = closed_reason or "done"
        return [
            RunItemEvent(
                # user:“为什么显示已回答？”+(提问在等用户，它的行状态是 waiting；
                # 写成 completed 会让卡片一出现就自称已回答——只有真的关闭了才转 completed。)
                kind="message",
                item_id=f"{_tool_item_id(fact, payload)}:question",
                status="completed" if is_closed else "waiting",
                payload=question_payload,
                **base,
            )
        ]

    if phase == "runtime.approval_request":
        tool_item_id = _tool_item_id(fact, payload)
        kind = str(payload.get("request_kind") or "approval")
        message = str(payload.get("message") or payload.get("question") or fact.summary or "Waiting for user decision")
        approval_sub_agent = payload.get("sub_agent")
        return [
            RunItemEvent(
                kind="approval_request",
                item_id=tool_item_id,
                status="waiting",
                payload={
                    "type": "serverRequest",
                    "request_id": str(payload.get("request_id") or payload.get("decision_id") or f"{fact.id}:request"),
                    "tool_call_id": str(payload.get("tool_call_id") or ""),
                    "kind": kind,
                    "message": message,
                    "tool_name": _tool_name(payload),
                    "options": _request_options(payload),
                    "metadata": payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {},
                    **({"context": str(payload.get("context"))} if payload.get("context") else {}),
                    # Provenance also rides the payload (not only the item
                    # metadata, which the snapshot drops): the session reducer
                    # needs it to keep a delegated member's card open when the
                    # parent turn ends, and the interface needs it to attribute
                    # and answer the card.
                    **({"sub_agent": approval_sub_agent} if isinstance(approval_sub_agent, dict) else {}),
                },
                **base,
            )
        ]

    if phase == "runtime.approval_response":
        request_id = str(payload.get("request_id") or payload.get("tool_call_id") or fact.id)
        lifecycle_state = str(
            payload.get("state") or payload.get("lifecycle") or "ending"
        )
        response_payload = {
            "type": "serverRequest",
            "request_id": request_id,
            "interaction_id": str(
                payload.get("interaction_id") or request_id
            ),
            "decision_id": str(payload.get("decision_id") or ""),
            "sequence": int(payload.get("sequence") or 0),
            "tool_call_id": str(payload.get("tool_call_id") or ""),
            "legacy_request_id": str(
                payload.get("legacy_request_id") or payload.get("tool_call_id") or ""
            ),
            "turn_id": str(payload.get("turn_id") or ""),
            "kind": str(payload.get("kind") or ""),
            "scope": str(payload.get("scope") or ""),
            "agent_name": str(payload.get("agent_name") or ""),
            "agent_session_id": str(payload.get("agent_session_id") or ""),
            "delivered_by": str(payload.get("delivered_by") or ""),
            "project_id": str(payload.get("project_id") or ""),
            "title": str(payload.get("title") or ""),
            "options": list(payload.get("options") or []),
            "state": lifecycle_state,
            "lifecycle": lifecycle_state,
            "status": {
                "appearing": "open",
                "processing": "processing",
                "ending": "resolved",
            }.get(lifecycle_state, "resolved"),
            "decision": str(payload.get("decision") or ""),
            "action": str(payload.get("action") or payload.get("decision") or ""),
            "guidance": str(payload.get("guidance") or ""),
        }
        failure_reason = str(payload.get("failure_reason") or "")
        if failure_reason:
            response_payload["failure_reason"] = failure_reason
        return [
            RunItemEvent(
                kind=(
                    "interaction_update"
                    if lifecycle_state in {"appearing", "processing"}
                    else "approval_response"
                ),
                item_id=(
                    _tool_item_id(fact, payload)
                    if sub_agent is not None
                    else request_id
                ),
                status={
                    "appearing": "pending",
                    "processing": "processing",
                    "ending": "completed",
                }.get(lifecycle_state, "completed"),
                payload=response_payload,
                **base,
            )
        ]

    if phase == "runtime.guidance_received":
        guidance_metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
        if guidance_metadata.get("source") != "sub_agent":
            # Parent-run guidance becomes the visible user bubble here — the
            # moment the kernel drains it — instead of at the click that sent
            # it.  A click-time bubble is inserted while the response that is
            # still streaming has no ordering anchor (its progress events are
            # transient), so the bubble lands ABOVE that response and the
            # durable record then keeps it there (the response anchors on its
            # own final part): the instruction read as if the model had
            # answered it with output written before it.  Anchoring the
            # message to this event puts it after everything written so far
            # and before everything written from here on.
            guidance_text = str(
                payload.get("content") or fact.full_text or fact.preview or fact.summary or ""
            ).strip()
            if not guidance_text:
                return None
            guidance_item_id = f"{turn_id}:user:guide:{fact.id}"
            return [
                RunItemEvent(
                    kind="message",
                    item_id=guidance_item_id,
                    status="completed",
                    payload={
                        "type": "userMessage",
                        "status": "completed",
                        "content": [{"type": "text", "text": guidance_text}],
                    },
                    **base,
                )
            ]
        guidance_sub_agent = dict(guidance_metadata)
        guidance_base = {
            **base,
            "parent_item_id": _sub_agent_parent_item_id(fact, guidance_sub_agent),
            "metadata": {
                **base["metadata"],
                "sub_agent": guidance_sub_agent,
            },
        }
        content = str(payload.get("content") or fact.full_text or fact.preview or fact.summary or "")
        arguments = {
            "name": str(guidance_metadata.get("name") or ""),
            "type": str(guidance_metadata.get("type") or ""),
        }
        return [
            RunItemEvent(
                kind="tool_result",
                item_id=f"{_sub_agent_item_scope(fact, guidance_sub_agent)}:receive:{fact.id}",
                status="completed",
                payload={
                    "type": "dynamicToolCall",
                    "tool_name": "sub_agent_receive",
                    "arguments": arguments,
                    "delta": content,
                    "tool_result": content,
                    "replace": True,
                    "status": "completed",
                    "error": None,
                    "metadata": {
                        **guidance_metadata,
                        "lifecycle_action": "message_received",
                    },
                },
                **guidance_base,
            )
        ]

    if phase == "runtime.usage":
        metrics = _usage_metrics(payload)
        if not metrics:
            return []
        return [
            RunItemEvent(
                kind="usage",
                item_id=_usage_item_id(fact, payload),
                status="running",
                payload={"type": "turn", "runtime_metrics": metrics},
                usage=metrics,
                **base,
            )
        ]

    if phase == "runtime.metrics":
        metrics = payload.get("runtime_metrics")
        if not isinstance(metrics, dict):
            return []
        return [
            RunItemEvent(
                kind="usage",
                item_id=_usage_item_id(fact, payload),
                status="running",
                payload={"type": "turn", "runtime_metrics": metrics, "replace": True},
                usage=metrics,
                **base,
            )
        ]

    if phase == "runtime.waiting":
        kind = str(payload.get("request_kind") or "")
        # The decision card has exactly one author: runtime.approval_request.
        # A waiting fact only says the run stopped, and the record it carries
        # (pending_waiting_request) is a routing/history copy — not a second
        # card. Emitting one here duplicated every question and permission card
        # (the waiting record used to be option-less), and the duplicate could
        # reopen a request the user had already answered. Anything else that
        # waits without an approval card (no_progress, verification, a bare
        # wait) is a status row, never an unanswerable empty card.
        #
        # 用户要求（原文）：“一张带选项 另一张不带选项，问的是同一个问题”
        # 用户要求（原文）：“为什么会出现广播两次这件事儿呢？”
        if kind in {"permission", "approval", "question"}:
            return []
        tool_item_id = _tool_item_id(fact, payload)
        message = str(payload.get("message") or payload.get("question") or fact.summary or "Waiting for user decision")
        return [
            RunItemEvent(
                kind="status",
                item_id=tool_item_id,
                status="running",
                payload={
                    "type": "status",
                    "content": message,
                    "status": "running",
                },
                **base,
            )
        ]

    if phase == "runtime.part":
        part_type = str(payload.get("part_type") or "text")
        if part_type == "tool_call":
            if status in TERMINAL_STATUSES:
                return []
            arguments = payload.get("tool_args") or payload.get("arguments") or {}
            item_payload = {
                "type": "dynamicToolCall",
                "tool_name": _tool_name(payload),
                "arguments": _display_tool_arguments(_tool_name(payload), arguments),
                "summary": str(payload.get("content") or payload.get("label") or fact.summary or ""),
                "message": str(payload.get("detail") or fact.preview or ""),
            }
            input_preview = extract_tool_input_preview_from_arguments(_tool_name(payload), arguments)
            if input_preview:
                item_payload["input_preview"] = input_preview
            return [
                RunItemEvent(
                    kind="tool_call",
                    item_id=_tool_item_id(fact, payload),
                    status=_canonical_status(status or "running"),
                    payload=item_payload,
                    **base,
                )
            ]
        if part_type == "tool_input_delta":
            arguments_text = str(payload.get("arguments_text") or "")
            input_preview = extract_tool_input_preview(
                _tool_name(payload),
                arguments_text,
            )
            if input_preview is None:
                return []
            input_base = {
                **base,
                "event_id": _content_event_id(fact, "runtime-part-tool-input", arguments_text),
            }
            item_payload: dict[str, Any] = {
                "type": "dynamicToolCall",
                "tool_name": _tool_name(payload),
                "summary": str(payload.get("content") or payload.get("label") or fact.summary or ""),
                "message": str(payload.get("detail") or fact.preview or ""),
                "input_preview": input_preview,
            }
            arguments = payload.get("tool_args") or payload.get("arguments")
            if isinstance(arguments, dict) and arguments:
                item_payload["arguments"] = _display_tool_arguments(_tool_name(payload), arguments)
            return [
                RunItemEvent(
                    kind="tool_call",
                    item_id=_tool_item_id(fact, payload),
                    status=_canonical_status(status or "running"),
                    payload=item_payload,
                    **input_base,
                )
            ]
        if part_type == "tool_result":
            result_text = _complete_text_from_event(fact, payload) if status in TERMINAL_STATUSES else _text_from_event(fact, payload)
            if not result_text or result_text == "runtime.part":
                return []
            payload_metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
            return [
                RunItemEvent(
                    kind="tool_result",
                    item_id=_tool_item_id(fact, payload),
                    status="completed" if status in {"done", "ok"} else _canonical_status(status),
                    payload={
                        "type": "dynamicToolCall",
                        "tool_name": _tool_name(payload),
                        "delta": result_text,
                        "tool_result": result_text,
                        "replace": status in TERMINAL_STATUSES,
                        "metadata": _metadata_without_inline_image(payload_metadata),
                        "status": "completed" if status in {"done", "ok"} else _canonical_status(status),
                        "error": str(payload.get("error") or payload.get("tool_error") or "") or None,
                        **(
                            {
                                "error_code": str(
                                    payload.get("error_code") or payload_metadata.get("error_code") or ""
                                )
                            }
                            if str(payload.get("error_code") or payload_metadata.get("error_code") or "")
                            else {}
                        ),
                    },
                    **base,
                )
            ]
        item_type = "agentMessage" if part_type in {"text", "model_text"} else part_type
        item_id = _agent_item_id(fact, payload)
        content = _complete_text_from_event(fact, payload) if status in TERMINAL_STATUSES else _text_from_event(fact, payload)
        delta = payload.get("delta")
        if isinstance(delta, str) and delta and status not in TERMINAL_STATUSES:
            content = delta
        if (not content and part_type != "compaction") or content == "runtime.part":
            return []
        item_payload: dict[str, Any] = {"type": item_type}
        if item_type == "agentMessage":
            # Keep response-level semantics through live events and snapshots.
            # Presence matters: older producers omit these markers entirely.
            for key in ("final_response", "has_tool_calls"):
                if key in payload:
                    item_payload[key] = payload[key]
        if isinstance(delta, str) and delta and status not in TERMINAL_STATUSES:
            item_payload["delta"] = delta
        else:
            item_payload["content"] = content
        if part_type == "compaction":
            for key in (
                "label",
                "detail",
                "before_tokens",
                "after_tokens",
                "trigger_tokens",
                "limit_tokens",
                "window_tokens",
                "removed_messages",
                "trigger",
                "phase",
                "segment",
                "segments",
                "reason",
                "message",
            ):
                if key in payload:
                    item_payload[key] = payload[key]
            item_payload["compaction_status"] = str(payload.get("status") or status or "running")
            if "limit_tokens" not in item_payload and "target_tokens" in payload:
                item_payload["limit_tokens"] = payload["target_tokens"]
        elif part_type == "status":
            # Model-retry progress must retain the failure and backoff details
            # instead of projecting only the generic "retrying n/N" label.
            # The UI can then explain a timeout/HTTP error while it happens.
            for key in (
                "label",
                "detail",
                "attempt",
                "max_retries",
                "delay_seconds",
                "error_kind",
                "error",
            ):
                if key in payload:
                    item_payload[key] = payload[key]
            detail = str(payload.get("detail") or "").strip()
            if detail:
                item_payload["message"] = detail
        content_base = {**base, "event_id": _content_event_id(fact, f"runtime-part-{part_type}", content)}
        return [
            RunItemEvent(
                kind="thinking" if part_type in {"reasoning", "thinking"} else "message",
                item_id=item_id,
                status="completed" if status in {"done", "ok"} else _canonical_status(status),
                payload=item_payload,
                **content_base,
            )
        ]

    if phase in {"runtime.sub_agent_wait", "runtime.sub_agent_report"}:
        # The harness holding the main turn open for background members shows up
        # here. It must be visible as its own fact so a client can tell "the main
        # agent is still working" (a) from "the main agent is done, only members
        # are still running" (b) without guessing from the turn status alone.
        # ``waiting_on_members`` is written on every event of this pair so the
        # last projection wins: the report (drain finished) clears it. The item id
        # is stable per turn, so repeated wait rounds refresh one row instead of
        # stacking a bubble per round.
        waiting = phase == "runtime.sub_agent_wait"
        raw_members = payload.get("members")
        members = (
            [dict(member) for member in raw_members if isinstance(member, dict)]
            if isinstance(raw_members, list) and waiting
            else []
        )
        status_payload: dict[str, Any] = {
            "type": "subAgents",
            "status": "running",
            "waiting_on_members": waiting,
            "members": members,
        }
        wait_seconds = payload.get("wait_seconds")
        if isinstance(wait_seconds, (int, float)) and not isinstance(wait_seconds, bool):
            status_payload["wait_seconds"] = max(0, int(wait_seconds))
        content = str(payload.get("content") or fact.summary or fact.preview or "").strip()
        if content:
            status_payload["content"] = content
        return [
            RunItemEvent(
                kind="status",
                item_id=f"{turn_id}:sub-agent-wait",
                status="running",
                payload=status_payload,
                **base,
            )
        ]

    if phase == "runtime.sub_agent_status":
        # One member's own lifecycle status, published as it changes while the
        # parent turn is still open — so a member that finishes mid-turn reads as
        # finished without waiting for the turn to end or for a record poll. The
        # item id is stable per member, so each transition refreshes one row
        # instead of stacking a row per event. ``kind="message"`` with a nested
        # ``sub_agent`` payload keeps the parent turn's own status untouched (the
        # reducer treats a sub_agent payload as a nested child row).
        record = payload.get("sub_agent") if isinstance(payload.get("sub_agent"), dict) else None
        if not record or not str(record.get("name") or "").strip():
            return None
        member_status = str(record.get("status") or "").strip().lower()
        item_status: Any = {
            "running": "running",
            "idle": "completed",
            "closed": "completed",
            "failed": "failed",
            "error": "failed",
            "paused": "waiting",
            "suspended": "waiting",
            "interrupted": "cancelled",
            "deleted": "completed",
        }.get(member_status, "running")
        return [
            RunItemEvent(
                kind="message",
                item_id=f"{_sub_agent_item_scope(fact, record)}:status",
                status=item_status,
                payload={
                    "type": "subAgentStatus",
                    "tool_name": "sub_agent",
                    "event": str(payload.get("event") or ""),
                    "sub_agent": record,
                },
                **base,
            )
        ]

    if sub_agent is not None and phase in {"runtime.done", "runtime.failed", "runtime.cancelled"}:
        # Child completion must close the nested timeline without ever
        # producing a main-line ``status`` item (which would terminate the
        # parent turn in the app-server reducer).
        child_status = {
            "runtime.done": "idle",
            "runtime.failed": "error",
            "runtime.cancelled": "interrupted",
        }[phase]
        item_status = {
            "runtime.done": "completed",
            "runtime.failed": "failed",
            "runtime.cancelled": "cancelled",
        }[phase]
        child_summary = max(
            [
                text
                for text in (
                    str(sub_agent.get("summary") or ""),
                    str(payload.get("error") or payload.get("message") or ""),
                    str(fact.summary or ""),
                    str(fact.preview or ""),
                    str(fact.full_text or ""),
                )
                if text
            ],
            key=len,
            default="",
        )
        terminal_sub_agent = {
            **sub_agent,
            "status": child_status,
            "summary": child_summary,
            "completed_at": sub_agent.get("completed_at") or _created_at_ms(fact) / 1000,
            "elapsed_ms": max(0, int(sub_agent.get("elapsed_ms") or 0)),
        }
        terminal_base = {
            **base,
            "metadata": {
                **base["metadata"],
                "sub_agent": terminal_sub_agent,
            },
        }
        return [
            RunItemEvent(
                kind="message",
                item_id=f"{_sub_agent_item_scope(fact, terminal_sub_agent)}:terminal",
                status=item_status,
                payload={
                    "type": "agentMessage",
                    "content": child_summary,
                    "sub_agent_terminal": True,
                    "tool_name": "sub_agent",
                    "sub_agent": terminal_sub_agent,
                },
                **terminal_base,
            )
        ]

    if phase == "runtime.paused":
        if sub_agent is not None:
            # A paused child keeps its own row: publishing a main-line status
            # item here would end the parent turn in the app-server reducer.
            # ``waiting`` is the item vocabulary for a member that is neither
            # running nor finished; the nested record carries the pause.
            return [
                RunItemEvent(
                    kind="message",
                    item_id=f"{_sub_agent_item_scope(fact, sub_agent)}:status",
                    status="waiting",
                    payload={
                        "type": "subAgentStatus",
                        "tool_name": "sub_agent",
                        "event": "member_paused",
                        "sub_agent": {**sub_agent, "status": "paused"},
                    },
                    **base,
                )
            ]
        # The turn stopped on request and stays resumable. The row is a plain
        # status item carrying the frozen duration, so the transcript shows
        # "已暂停" and stops counting time until the resumed run reports again.
        paused_payload: dict[str, Any] = {
            "type": "turn",
            "status": "paused",
            "pause_reason": str(payload.get("pause_reason") or "user_pause"),
            "message": _terminal_message(payload, str(fact.summary or "")),
        }
        paused_metrics = payload.get("runtime_metrics") if isinstance(payload.get("runtime_metrics"), dict) else None
        if paused_metrics is not None:
            paused_payload["runtime_metrics"] = paused_metrics
        paused_duration = payload.get("duration_ms")
        if isinstance(paused_duration, (int, float)) and not isinstance(paused_duration, bool):
            paused_payload["duration_ms"] = max(0, round(paused_duration))
        return [
            RunItemEvent(
                kind="status",
                item_id=f"{turn_id}:paused:{run_id}" if run_id else f"{turn_id}:paused",
                status="paused",
                payload=paused_payload,
                usage=paused_metrics or {},
                **base,
            )
        ]

    if phase in {"runtime.done", "runtime.failed", "runtime.cancelled"}:
        completed_status = {
            "runtime.done": "completed",
            "runtime.failed": "failed",
            "runtime.cancelled": "cancelled",
        }[phase]
        message = max(
            [text for text in [str(fact.summary or ""), str(fact.preview or ""), str(fact.full_text or "")] if text],
            key=len,
            default="",
        )
        if completed_status == "cancelled":
            # The longest-text pick lets a raw English error string ("cancelled")
            # outrun the user-facing summary; a cancelled turn always speaks the
            # projected summary ("任务已取消。" or a named failure's message).
            message = str(fact.summary or "") or message
        completed_payload: dict[str, Any] = {
            "type": "turn",
            "status": completed_status,
            "raw_end_reason": _terminal_end_reason(payload, completed_status),
            "message": _terminal_message(payload, message),
        }
        runtime_metrics = payload.get("runtime_metrics") if isinstance(payload.get("runtime_metrics"), dict) else None
        if runtime_metrics is not None:
            completed_payload["runtime_metrics"] = runtime_metrics
        duration_ms = payload.get("duration_ms")
        if isinstance(duration_ms, (int, float)) and not isinstance(duration_ms, bool):
            completed_payload["duration_ms"] = max(0, round(duration_ms))
        return [
            RunItemEvent(
                kind="status",
                item_id=f"{turn_id}:terminal",
                status=completed_status,
                payload=completed_payload,
                usage=runtime_metrics or {},
                **base,
            )
        ]

    return None


def _terminal_end_reason(payload: dict[str, Any], fallback: str) -> str:
    """Machine-readable reason a turn ended.

    A named failure (host memory exhaustion, for instance) publishes its own
    code; it is more useful — and far shorter — than the raw error string the
    generic fallback would surface.
    """
    code = payload.get("failure_code")
    if isinstance(code, str) and code.strip():
        return code.strip()
    return str(payload.get("decision") or payload.get("error") or fallback)


def _terminal_message(payload: dict[str, Any], fallback: str) -> str:
    """User-facing text for a terminal item.

    A named failure publishes an explanation (what happened, when the turn
    resumes); otherwise the longest text on the event stands in, which for a
    successful turn is the final answer.
    """
    message = payload.get("failure_message")
    if isinstance(message, str) and message.strip():
        return message.strip()
    return fallback


def _payload(fact: RuntimeProjectionInput) -> dict[str, Any]:
    metadata = fact.metadata if isinstance(fact.metadata, dict) else {}
    payload = metadata.get("payload")
    return payload if isinstance(payload, dict) else {}


def _metadata(fact: RuntimeProjectionInput) -> dict[str, Any]:
    return fact.metadata if isinstance(fact.metadata, dict) else {}


def _turn_id(fact: RuntimeProjectionInput, payload: dict[str, Any]) -> str:
    metadata = _metadata(fact)
    run_id = event_run_id(metadata, fallback_run_id="")
    return str(
        payload.get("turn_id")
        or metadata.get("turn_id")
        or metadata.get("turnId")
        or run_id
        or f"{fact.thread_id}:turn:unknown"
    )


def _tool_call_id(fact: RuntimeProjectionInput, payload: dict[str, Any]) -> str:
    raw = payload.get("tool_call_id") or payload.get("call_id")
    if not raw:
        part_id = str(payload.get("part_id") or "")
        raw = part_id[5:] if part_id.startswith("part-") and len(part_id) > 5 else part_id
    if not raw and payload.get("response_index") not in {None, ""}:
        raw = f"invalid-tool-call:{payload.get('response_index')}"
    if not raw:
        raw = f"tool:{fact.sequence or fact.id}"
    return str(raw)


def _tool_name(payload: dict[str, Any]) -> str:
    name = str(payload.get("tool_name") or "").strip()
    return name or "invalid_tool_call"


# (事件只存展示摘要；原 ToolCall 与审批、重试所用的参数保持原值)。
_FILE_TOOL_TEXT_FIELDS = frozenset({
    "content", "new_text", "old_text", "new_string", "old_string",
    "before_context", "after_context",
})
_FILE_TOOL_INPUT_PREVIEW_BYTES = 1024


def _display_tool_arguments(tool_name: str, arguments: Any) -> Any:
    if not _tool_input_preview_fields(tool_name) or not isinstance(arguments, dict):
        return arguments
    display = dict(arguments)
    for key in _FILE_TOOL_TEXT_FIELDS & arguments.keys():
        value = arguments[key]
        if isinstance(value, str):
            display[key] = bounded_text(value, 512)
        elif value is not None:
            display[key] = "[invalid text argument omitted]"
    return display


def extract_tool_input_preview(tool_name: str, arguments_text: str) -> dict[str, Any] | None:
    name = tool_name.strip().lower()
    fields = _tool_input_preview_fields(name)
    if not fields or not arguments_text:
        return None
    field = ""
    value = None
    for candidate in fields:
        value = _partial_json_string_field(arguments_text, candidate)
        if value is not None:
            field = candidate
            break
    if value is None:
        return None
    content, truncated = utf8_prefix(value, _FILE_TOOL_INPUT_PREVIEW_BYTES)
    return {
        "field": field,
        "content": content,
        "chars": len(value),
        "truncated": truncated,
    }


def extract_tool_input_preview_from_arguments(tool_name: str, arguments: Any) -> dict[str, Any] | None:
    if not isinstance(arguments, dict):
        return None
    for field in _tool_input_preview_fields(tool_name.strip().lower()):
        value = arguments.get(field)
        if not isinstance(value, str):
            continue
        content, truncated = utf8_prefix(value, _FILE_TOOL_INPUT_PREVIEW_BYTES)
        return {
            "field": field,
            "content": content,
            "chars": len(value),
            "truncated": truncated,
        }
    return None


def _tool_input_preview_fields(name: str) -> list[str]:
    if name == "write_file":
        return ["content"]
    if name == "edit_file":
        return ["new_text", "new_string"]
    return []


def _partial_json_string_field(text: str, field: str) -> str | None:
    marker = f'"{field}"'
    start = text.find(marker)
    if start < 0:
        return None
    colon = text.find(":", start + len(marker))
    if colon < 0:
        return None
    quote = text.find('"', colon + 1)
    if quote < 0:
        return None

    chars: list[str] = []
    escaped = False
    for char in text[quote + 1:]:
        if escaped:
            chars.append({
                "n": "\n",
                "r": "\r",
                "t": "\t",
                '"': '"',
                "\\": "\\",
            }.get(char, char))
            escaped = False
            continue
        if char == "\\":
            escaped = True
            continue
        if char == '"':
            break
        chars.append(char)
    if escaped:
        chars.append("\\")
    return "".join(chars)


def _tool_item_id(fact: RuntimeProjectionInput, payload: dict[str, Any]) -> str:
    sub_agent = payload.get("sub_agent")
    if isinstance(sub_agent, dict):
        return f"{_sub_agent_item_scope(fact, sub_agent)}:{_tool_call_id(fact, payload)}:tool"
    metadata = _metadata(fact)
    run_id = str(payload.get("run_id") or metadata.get("run_id") or "").strip()
    scope_id = run_id or _turn_id(fact, payload)
    return f"{fact.thread_id}:{scope_id}:{_tool_call_id(fact, payload)}:tool"


def _sub_agent_item_scope(
    fact: RuntimeProjectionInput,
    sub_agent: dict[str, Any],
) -> str:
    session_id = str(
        sub_agent.get("sub_session_id")
        or sub_agent.get("session_id")
        or sub_agent.get("parent_item_key")
        or f"{fact.thread_id}:sub:{sub_agent.get('name') or sub_agent.get('agent') or 'agent'}"
    ).strip()
    child_run_id = str(sub_agent.get("run_id") or "").strip()
    invocation_id = str(sub_agent.get("invocation_id") or "").strip()
    suffix = ":".join(part for part in (child_run_id, invocation_id) if part)
    return f"{session_id}:{suffix}" if suffix else session_id


def _sub_agent_parent_item_id(
    fact: RuntimeProjectionInput,
    sub_agent: dict[str, Any] | None,
) -> str:
    if not sub_agent:
        return ""
    parent_call_id = str(sub_agent.get("parent_call_id") or "").strip()
    if not parent_call_id:
        return ""
    metadata = _metadata(fact)
    parent_run_id = str(
        sub_agent.get("parent_run_id")
        or metadata.get("run_id")
        or ""
    ).strip()
    scope_id = parent_run_id or _turn_id(fact, _payload(fact))
    return f"{fact.thread_id}:{scope_id}:{parent_call_id}:tool"


def _agent_item_id(fact: RuntimeProjectionInput, payload: dict[str, Any]) -> str:
    sub_agent = payload.get("sub_agent")
    direct = payload.get("part_id")
    if direct:
        raw_item_id = str(direct)
        return (
            f"{_sub_agent_item_scope(fact, sub_agent)}:{raw_item_id}"
            if isinstance(sub_agent, dict)
            else raw_item_id
        )
    metadata = _metadata(fact)
    run_id = str(payload.get("run_id") or metadata.get("run_id") or "").strip()
    response_index = payload.get("response_index")
    response_suffix = f":response-{response_index}" if response_index not in {None, ""} else ""
    raw_item_id = (
        f"{run_id}{response_suffix}:model_text"
        if run_id
        else f"{_turn_id(fact, payload)}:model_text"
    )
    return (
        f"{_sub_agent_item_scope(fact, sub_agent)}:{raw_item_id}"
        if isinstance(sub_agent, dict)
        else raw_item_id
    )


def _usage_item_id(fact: RuntimeProjectionInput, payload: dict[str, Any]) -> str:
    call_id = event_model_call_id(fact.metadata, fallback_run_id=event_run_id(fact.metadata, fallback_run_id=""))
    sub_agent = payload.get("sub_agent")
    if isinstance(sub_agent, dict):
        raw_item_id = f"{call_id}:usage" if call_id else f"usage:{fact.id}"
        return f"{_sub_agent_item_scope(fact, sub_agent)}:{raw_item_id}"
    if call_id:
        return f"{call_id}:usage"
    return f"{fact.thread_id}:usage:{fact.id}"


def _content_event_id(fact: RuntimeProjectionInput, suffix: str, content: str) -> str:
    return _content_delta_event_id(fact.id, suffix, content)


def _content_delta_event_id(event_id: str, suffix: str, content: str) -> str:
    digest = sha1(content.encode("utf-8")).hexdigest()[:12]
    return f"{event_id}:{suffix}:{digest}"


def _artifact_sources(payload: dict[str, Any]) -> list[dict[str, Any]]:
    raw = payload.get("artifacts")
    metadata = payload.get("metadata")
    if not raw and isinstance(metadata, dict):
        raw = metadata.get("artifacts")
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def _metadata_without_inline_image(metadata: dict[str, Any]) -> dict[str, Any]:
    """Drop the inline image data URL from event payload metadata.

    read_file-style image artifacts keep the base64 data URL on the artifact
    itself (the copy the UI renders). Persisting the same bytes again in the
    payload metadata (and again in the core.artifacts registry) tripled every
    image inside thread snapshots; see snapshot_store._strip_inline_image_copies
    for the read-side cleanup of rows written before this rule.
    """
    if "image_data_url" in metadata:
        return {key: value for key, value in metadata.items() if key != "image_data_url"}
    return metadata


def _artifact_id(thread_id: str, turn_id: str, item_id: str, artifact: dict[str, Any]) -> str:
    existing = artifact.get("artifact_id") or artifact.get("id")
    if existing:
        return str(existing)
    seed = "|".join(
        [
            thread_id,
            turn_id,
            item_id,
            str(artifact.get("artifact_type") or artifact.get("kind") or "file"),
            str(artifact.get("path") or artifact.get("file_path") or artifact.get("name") or ""),
        ]
    )
    return f"artifact-{sha1(seed.encode('utf-8', errors='ignore')).hexdigest()[:16]}"


def _artifact_payload(thread_id: str, turn_id: str, item_id: str, artifact: dict[str, Any]) -> dict[str, Any]:
    metadata = artifact.get("metadata") if isinstance(artifact.get("metadata"), dict) else {}
    uri = str(artifact.get("uri") or "")
    path = str(artifact.get("path") or artifact.get("file_path") or metadata.get("path") or uri)
    name = str(artifact.get("name") or (Path(path).name if path else artifact.get("description") or "artifact"))
    kind = str(artifact.get("kind") or artifact.get("artifact_type") or "file")
    return {
        "artifact_id": _artifact_id(thread_id, turn_id, item_id, artifact),
        "thread_id": thread_id,
        "turn_id": turn_id,
        "item_id": item_id,
        "kind": kind,
        "name": name,
        "path": path,
        "uri": uri or path,
        "content": artifact.get("content"),
        "mime_type": artifact.get("mime_type") or artifact.get("mimeType"),
        "size_bytes": artifact.get("size_bytes") or artifact.get("sizeBytes"),
        "content_hash": artifact.get("content_hash") or artifact.get("contentHash"),
        "metadata": {
            **metadata,
            "description": artifact.get("description") or metadata.get("description") or "",
            "diff": artifact.get("diff") or metadata.get("diff"),
            "has_content_after": bool(artifact.get("content_after")),
            "has_content_before": bool(artifact.get("content_before")),
        },
    }


def _text_from_event(fact: RuntimeProjectionInput, payload: dict[str, Any]) -> str:
    for key in ("content", "tool_result", "detail"):
        value = payload.get(key)
        if isinstance(value, str) and value:
            return value
    return str(fact.full_text or fact.preview or "")


def _complete_text_from_event(fact: RuntimeProjectionInput, payload: dict[str, Any]) -> str:
    candidates: list[str] = []
    for key in ("content", "tool_result", "detail"):
        value = payload.get(key)
        if isinstance(value, str) and value and value != "runtime.part":
            candidates.append(value)
    for value in (fact.full_text, fact.preview, fact.summary):
        if isinstance(value, str) and value and value != "runtime.part":
            candidates.append(value)
    if not candidates:
        return ""
    return max(candidates, key=len)


def _request_options(payload: dict[str, Any]) -> list[dict[str, Any]]:
    options = payload.get("options")
    if isinstance(options, list) and options:
        return [item for item in options if isinstance(item, dict)]
    return [dict(item) for item in APPROVAL_OPTIONS]


def _usage_metrics(payload: dict[str, Any]) -> dict[str, Any]:
    raw_usage = payload.get("usage")
    usage = raw_usage if isinstance(raw_usage, dict) else {}
    raw_call_count = usage.get("llm_calls", payload.get("llm_calls"))
    if raw_call_count is None and not isinstance(raw_usage, dict):
        return {}
    try:
        llm_calls = int(raw_call_count) if raw_call_count is not None else 1
    except (TypeError, ValueError):
        llm_calls = 1
    metrics: dict[str, Any] = {"llm_calls": llm_calls}

    # Missing provider usage is different from a provider explicitly
    # reporting zero.  Do not materialize absent counters as zero: doing so
    # made the UI claim that a successful request consumed zero tokens.
    usage_available = usage.get("usage_available")
    if not isinstance(usage_available, bool):
        usage_available = any(
            _has_usage_key(usage, key)
            for key in (
                "input_tokens", "prompt_tokens", "output_tokens",
                "completion_tokens", "total_tokens",
            )
        )
    metrics["usage_available"] = usage_available
    metrics["usage_status"] = str(
        usage.get("usage_status") or ("reported" if usage_available else "missing")
    )
    metrics["usage_source"] = str(usage.get("usage_source") or "provider")

    input_tokens = _optional_usage_int(usage, "input_tokens", "prompt_tokens")
    output_tokens = _optional_usage_int(usage, "output_tokens", "completion_tokens")
    total_tokens = _optional_usage_int(usage, "total_tokens")
    if total_tokens is None and (input_tokens is not None or output_tokens is not None):
        total_tokens = (input_tokens or 0) + (output_tokens or 0)
    if input_tokens is not None:
        metrics["input_tokens"] = input_tokens
    if output_tokens is not None:
        metrics["output_tokens"] = output_tokens
    if total_tokens is not None:
        metrics["total_tokens"] = total_tokens

    if _has_cache_usage(usage):
        cached_tokens = _cached_tokens_from_usage(usage)
        metrics["cached_tokens"] = cached_tokens
        if input_tokens is not None and input_tokens > 0:
            metrics["cache_hit_rate"] = round(cached_tokens / input_tokens, 4)
    cache_creation_tokens = _cache_creation_tokens_from_usage(usage)
    if _has_usage_key(
        usage,
        "cache_creation_input_tokens",
        "cache_write_input_tokens",
        "cache_creation_tokens",
    ) or _has_nested_cache_key(usage, "write"):
        metrics["cache_creation_tokens"] = cache_creation_tokens
    explicit_rate = usage.get("cache_hit_rate")
    if "cache_hit_rate" not in metrics and explicit_rate is not None:
        try:
            metrics["cache_hit_rate"] = float(explicit_rate)
        except (TypeError, ValueError):
            pass
    return metrics


def _optional_usage_int(usage: dict[str, Any], *keys: str) -> int | None:
    for key in keys:
        if key not in usage or usage.get(key) is None:
            continue
        try:
            return int(usage[key])
        except (TypeError, ValueError):
            continue
    return None


def _has_usage_key(usage: dict[str, Any], *keys: str) -> bool:
    return any(key in usage and usage.get(key) is not None for key in keys)


def _has_nested_cache_key(usage: dict[str, Any], key: str) -> bool:
    for container in (usage.get("tokens"), usage):
        if isinstance(container, dict):
            cache = container.get("cache")
            if isinstance(cache, dict) and key in cache and cache.get(key) is not None:
                return True
    return False


def _has_cache_usage(usage: dict[str, Any]) -> bool:
    if _has_usage_key(
        usage,
        "cached_tokens",
        "prompt_cache_hit_tokens",
        "cache_read_input_tokens",
        "cache_read_tokens",
    ):
        return True
    for details_key in ("prompt_tokens_details", "input_tokens_details"):
        details = usage.get(details_key)
        if isinstance(details, dict) and _has_usage_key(
            details, "cached_tokens", "prompt_cache_hit_tokens", "cache_read_input_tokens", "cache_read_tokens"
        ):
            return True
    return _has_nested_cache_key(usage, "read")


def _created_at_ms(fact: RuntimeProjectionInput) -> int:
    created_at = fact.created_at or datetime.now(timezone.utc)
    return int(created_at.timestamp() * 1000)


def _canonical_status(status: str) -> str:
    if status in {"ok", "done", "completed", "compacted", "not_needed"}:
        return "completed"
    if status in {"error", "failed"}:
        return "failed"
    if status in {"cancelled", "skipped", "queued", "waiting", "running"}:
        return status
    return "running"


__all__ = [
    "DEFAULT_RUNTIME_PREVIEW_CHARS",
    "RuntimeProjectionInput",
    "extract_tool_input_preview",
    "event_model_call_id",
    "event_response_index",
    "event_run_id",
    "raw_tool_call_id_from_payload",
    "runtime_group_from_event_name",
    "runtime_fact_to_run_item_events",
    "runtime_payload_preview",
    "runtime_projection_to_run_item_events",
    "runtime_summary_from_event_name",
    "tool_args_from_payload",
    "tool_call_id_from_payload",
    "usage_tokens",
    "visible_runtime_part_content",
]
