"""user:“Question 是纯提问工具，只负责向用户提出问题，不负责等待、收集或返回答案”
+(提问的数据模型在这里一次定清：题目身份、类型、必答性、选项与输入提示都在进入
界面之前规范化；非法载荷直接拒绝，而不是让界面去猜。)

The question tool used to accept a flat ``question``/``options``/``multiSelect``
payload and leave every semantic decision to the renderer. This module owns the
one normal form:

    {id, title, description, type, required, options, placeholder}

``type`` is ``single`` / ``multiple`` / ``text``. A question that declares no
options degrades to ``text`` — the interface must never show a selection control
that cannot select anything. ``required`` defaults to true because asking used
to mean waiting; a model that only wants optional background information has to
say ``required: false`` explicitly.
"""
from __future__ import annotations

import re
import time
from typing import Any

from lamtools_core.tool.optional_arguments import optional_string

QUESTION_TYPES = ("single", "multiple", "text")
MAX_QUESTIONS = 10
MAX_TITLE = 4000
MAX_DESCRIPTION = 2000
MAX_LABEL = 256
MAX_PLACEHOLDER = 256
MAX_ID = 128


def _text(
    value: Any,
    *,
    field: str,
    maximum: int,
    required: bool,
) -> str:
    if value is None:
        if required:
            raise ValueError(f"{field} is required")
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    text = value.strip()
    if required and not text:
        raise ValueError(f"{field} must not be blank")
    if len(text) > maximum:
        raise ValueError(f"{field} must be at most {maximum} characters")
    return text


def _options(value: Any, *, field: str) -> list[dict[str, str]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{field} must be a list")
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for index, item in enumerate(value):
        if isinstance(item, str):
            label = _text(item, field=f"{field}[{index}].label", maximum=MAX_LABEL, required=True)
            description = ""
        elif isinstance(item, dict):
            label = _text(
                item.get("label"),
                field=f"{field}[{index}].label",
                maximum=MAX_LABEL,
                required=True,
            )
            description = _text(
                item.get("description"),
                field=f"{field}[{index}].description",
                maximum=MAX_DESCRIPTION,
                required=False,
            )
        else:
            raise ValueError(f"{field}[{index}] must be a label or an object with a label")
        if label in seen:
            raise ValueError(f"duplicate option label: {label}")
        seen.add(label)
        result.append({"label": label, "description": description})
    return result


def _question(raw: dict[str, Any], index: int) -> dict[str, Any]:
    identifier = _text(
        raw.get("id"),
        field=f"questions[{index}].id",
        maximum=MAX_ID,
        required=False,
    ) or f"q{index + 1}"
    title = raw.get("title")
    if title is None:
        # 旧字段映射：question 就是题目正文。
        title = raw.get("question")
    resolved_title = _text(
        title,
        field=f"questions[{index}].title",
        maximum=MAX_TITLE,
        required=True,
    )
    description = _text(
        raw.get("description"),
        field=f"questions[{index}].description",
        maximum=MAX_DESCRIPTION,
        required=False,
    )
    if not description:
        # 旧字段映射：header 原本是短标题，作为补充说明保留下来。
        description = _text(
            raw.get("header"),
            field=f"questions[{index}].header",
            maximum=MAX_DESCRIPTION,
            required=False,
        )
    placeholder = _text(
        raw.get("placeholder"),
        field=f"questions[{index}].placeholder",
        maximum=MAX_PLACEHOLDER,
        required=False,
    )
    options = _options(raw.get("options"), field=f"questions[{index}].options")
    raw_type = raw.get("type")
    if raw_type is None:
        raw_type = (
            "multiple" if raw.get("multiSelect") is True else "single"
        ) if options else "text"
    if raw_type not in QUESTION_TYPES:
        raise ValueError(
            f"questions[{index}].type must be one of {', '.join(QUESTION_TYPES)}"
        )
    if raw_type == "text":
        options = []
    elif not options:
        # user:“选项不存在时自动退化为纯文本交互”+(没有可选项就不能展示选择控件。)
        raw_type = "text"
    required = raw.get("required", True)
    # A strict tool schema advertises every property, so "not supplied" arrives
    # as JSON null — or as the literal word "null" a model writes instead of
    # omitting the key. Both mean "use the default", not "false". A quoted
    # "true"/"false" is the same JSON mistake in string form and is accepted.
    if required is None:
        required = True
    elif isinstance(required, str):
        lowered = required.strip().lower()
        if lowered in {"true", "false"}:
            required = lowered == "true"
        elif not optional_string(required):
            required = True
    if not isinstance(required, bool):
        raise ValueError(f"questions[{index}].required must be a boolean")
    return {
        "id": identifier,
        "title": resolved_title,
        "description": description,
        "type": raw_type,
        "required": required,
        "options": options,
        "placeholder": placeholder,
    }


def normalize_questions(args: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the canonical question list for one ``question`` tool call."""
    if not isinstance(args, dict):
        raise ValueError("question arguments must be an object")
    raw = args.get("questions")
    if raw is not None:
        if not isinstance(raw, list) or not raw:
            raise ValueError("questions must be a non-empty list")
        items: list[Any] = list(raw)
    else:
        if args.get("question") is None:
            raise ValueError("question or questions is required")
        items = [args]
    if len(items) > MAX_QUESTIONS:
        raise ValueError(f"at most {MAX_QUESTIONS} questions are allowed")
    questions = [
        _question(item if isinstance(item, dict) else {}, index)
        for index, item in enumerate(items)
    ]
    seen: set[str] = set()
    for item in questions:
        if item["id"] in seen:
            raise ValueError(f"duplicate question id: {item['id']}")
        seen.add(item["id"])
    return questions


def has_required(questions: list[dict[str, Any]]) -> bool:
    """Whether this group must pause the turn (a required question exists)."""
    return any(bool(item.get("required")) for item in questions)


def question_input_schema() -> dict[str, Any]:
    """The JSON schema advertised to the model."""
    option = {
        "type": "object",
        "properties": {
            "label": {"type": "string", "description": "Short option label."},
            "description": {"type": "string", "description": "Optional detail."},
        },
        "required": ["label"],
    }
    question = {
        "type": "object",
        "properties": {
            "id": {"type": "string", "description": "Stable id within this call."},
            "title": {"type": "string", "description": "The question itself."},
            "description": {"type": "string", "description": "Optional detail."},
            "type": {
                "type": "string",
                "enum": list(QUESTION_TYPES),
                "description": "single / multiple / text. Omit to derive it from options.",
            },
            "required": {
                "type": "boolean",
                "description": (
                    "True pauses the session until answered. Defaults to true; "
                    "use false for optional background information."
                ),
            },
            "options": {"type": "array", "items": option},
            "placeholder": {"type": "string", "description": "Hint for free text."},
        },
        "required": ["title"],
    }
    return {
        "type": "object",
        "properties": {
            "questions": {
                "type": "array",
                "description": "Several questions, presented as one group.",
                "items": question,
            },
            "question": {
                "type": "string",
                "description": "Shorthand for a single question (legacy form).",
            },
            "options": {"type": "array", "items": option},
            "multiSelect": {"type": "boolean"},
            "context": {"type": "string", "description": "Optional background."},
        },
        "anyOf": [{"required": ["question"]}, {"required": ["questions"]}],
    }


__all__ = [
    "MAX_QUESTIONS",
    "QUESTION_TYPES",
    "has_required",
    "normalize_questions",
    "question_input_schema",
]


def close_pending_question_groups(
    state: Any,
    *,
    reason: str,
    answers: dict[str, Any] | None = None,
    closed_out: list[dict[str, Any]] | None = None,
) -> int:
    """Mark every pending question group done; return how many were closed.

    ``answers`` is keyed by group id and then by question id. When a group has no
    entry there, its questions keep whatever status they already carry — a skip
    must not invent answers.
    """
    metadata = getattr(state, "metadata", None)
    if not isinstance(metadata, dict):
        return 0
    groups = metadata.get("question_groups")
    if not isinstance(groups, list) or not groups:
        return 0

    closed = 0
    now_ms = int(time.time() * 1000)
    for group in groups:
        if not isinstance(group, dict):
            continue
        group_id = str(group.get("group_id") or "")
        provided = answers.get(group_id) if isinstance(answers, dict) else None
        status = str(group.get("status") or "")

        if status != "pending":
            # user:“已回答过的卡展开之后再补充回答，点确定之后会出问题”+(已关闭的组也要
            # 收下补充的答案：以前这里整组跳过，补答既不进组状态、也不发事件，
            # 卡片这一侧就什么也没记住。补答只更新题目，不重新关组。)
            if status == "done" and isinstance(provided, dict):
                updated = False
                for question in group.get("questions") or []:
                    if not isinstance(question, dict):
                        continue
                    answer = provided.get(str(question.get("id") or ""))
                    if (isinstance(answer, str) and answer.strip()
                            and (question.get("status") != "answered"
                                 or question.get("answer") != answer.strip())):
                        question["status"] = "answered"
                        question["answer"] = answer.strip()
                        updated = True
                if updated and isinstance(closed_out, list):
                    closed_out.append(group)
            continue

        if isinstance(provided, dict):
            for question in group.get("questions") or []:
                if not isinstance(question, dict):
                    continue
                answer = provided.get(str(question.get("id") or ""))
                if isinstance(answer, str) and answer.strip():
                    question["status"] = "answered"
                    question["answer"] = answer.strip()
        group["status"] = "done"
        group["closed_reason"] = reason
        group["closed_at_ms"] = now_ms
        if isinstance(closed_out, list):
            closed_out.append(group)
        closed += 1
    return closed

def resolve_question_answers(
    groups: list[Any], message: str, answers: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Explicit card IDs win; legacy text may identify only one exact title."""
    if isinstance(answers, dict) and answers:
        return answers
    resolved: dict[str, Any] = {}
    for line in str(message or "").splitlines():
        match = re.match(r"^\s*Q(\d+)\s+(.*)$", line)
        if not match:
            continue
        index = int(match.group(1)) - 1
        candidates = []
        for group in groups:
            if not isinstance(group, dict) or group.get("status") not in {"pending", "done"}:
                continue
            questions = group.get("questions")
            if not isinstance(questions, list) or not 0 <= index < len(questions):
                continue
            question = questions[index]
            if not isinstance(question, dict):
                continue
            title = str(question.get("title") or "").strip()
            if not title:
                continue
            remainder = match.group(2)
            if not remainder.startswith(title):
                continue
            suffix = remainder[len(title):].lstrip()
            if suffix[:1] not in {":", "："} or not suffix[1:].strip():
                continue
            gid, qid = str(group.get("group_id") or ""), str(question.get("id") or "")
            if gid and qid:
                candidates.append((gid, qid, suffix[1:].strip()))
        if len(candidates) == 1:
            gid, qid, answer = candidates[0]
            resolved.setdefault(gid, {})[qid] = answer
    return resolved


