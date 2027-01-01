"""OpenAI-compatible model ingress using Sunday’s configured provider routes."""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from contextlib import aclosing
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from ..llm import ChatMessage, LLMRequest, LLMToolCall


class ChatBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str
    messages: list[dict[str, Any]] = Field(min_length=1)
    stream: bool = False
    stream_options: dict[str, Any] | None = None
    temperature: float | None = None
    max_tokens: int | None = Field(default=None, gt=0)
    max_completion_tokens: int | None = Field(default=None, gt=0)
    top_p: float | None = None
    tools: list[dict[str, Any]] = Field(default_factory=list)
    tool_choice: str | dict[str, Any] | None = None
    parallel_tool_calls: bool | None = None
    response_format: dict[str, Any] | None = None
    reasoning_effort: str | None = None
    thinking: bool | None = None
    session_id: str | None = Field(default=None, max_length=256)
    project_id: str | None = Field(default=None, max_length=256)


def _messages(rows):
    messages = []
    for row in rows:
        role = row.get("role")
        if role == "developer":
            role = "system"
        if role not in {"system", "user", "assistant", "tool"}:
            raise ValueError("Unsupported message role")
        content = row.get("content")
        if content is None and role == "assistant":
            content = ""
        if not isinstance(content, (str, list)):
            raise ValueError("Message content must be text or content parts")
        calls = []
        for item in row.get("tool_calls") or []:
            function = item.get("function") or {}
            if item.get("type", "function") != "function" or not item.get("id") or not function.get("name"):
                raise ValueError("Invalid function tool call")
            args = function.get("arguments", "{}")
            if not isinstance(args, (str, dict)):
                raise ValueError("Invalid function arguments")
            calls.append(LLMToolCall(id=item["id"], name=function["name"], arguments=args))
        messages.append(ChatMessage(role=role, content=content,
                                    name=row.get("name") or "",
                                    tool_call_id=row.get("tool_call_id") or "",
                                    tool_calls=calls,
                                    provider_state=row.get("provider_state")))
    return messages


def _tool(call):
    args = call.arguments if isinstance(call.arguments, str) else json.dumps(call.arguments, ensure_ascii=False)
    if call.metadata.get("arguments_parse_error"):
        # Model clients must see the original invalid payload, not a
        # manufactured valid "{}" that could trigger an unintended tool.
        args = call.metadata.get("raw_arguments", args)
    return {"id": call.id, "type": "function",
            "function": {"name": call.name, "arguments": args}}


def _finish(reason, *, has_tools=False):
    reason = {"end_turn": "stop", "completed": "stop", "max_tokens": "length",
              "tool_use": "tool_calls"}.get(reason, reason or "stop")
    return "tool_calls" if reason == "stop" and has_tools else reason


def _sse(value):
    return "data: " + json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n\n"


def create_model_gateway(*, key, service: Callable[[], Any], client, project_store: Callable[[], Any] | None = None):
    router = APIRouter(prefix="/v1", dependencies=[Depends(key.require)])

    async def resolve_root(project_id):
        if not project_id:
            return None
        if project_store is None:
            raise HTTPException(503, "Project catalog unavailable")
        project = await project_store().get(project_id)
        if project is None:
            raise HTTPException(404, "Project not found")
        return str(project.work_root)

    def catalog(root=None):
        svc = service()
        if svc is None:
            raise HTTPException(503, "Model catalog is starting")
        return (svc.catalog(work_root=root) if root is not None else svc.catalog())["models"]

    def select(model, root=None):
        rows = catalog(root)
        exact = [r for r in rows if r["model_record_id"] == model]
        matches = exact or [r for r in rows if r["model_id"] == model]
        if not matches:
            raise HTTPException(404, "Enabled model not found")
        if len(matches) != 1:
            raise HTTPException(409, "Ambiguous model name; use the ID returned by /v1/models")
        return matches[0]

    @router.get("/models")
    async def list_models(project_id: str | None = None):
        root = await resolve_root(project_id)
        return {"object": "list", "data": [
            {"object": "model", "id": r["model_record_id"], "created": 0,
             "owned_by": r["provider_id"] or "sunday",
             "display_name": r["display_name"], "model_id": r["model_id"],
             "output_type": r["output_type"], "capability": r["capability"],
             "context_window": r.get("context_window"),
             "operation": "/v1/chat/completions" if r["output_type"] == "text"
                          else "/api/sunday/v1/operations/direct.run"}
            for r in await asyncio.to_thread(catalog, root)
        ]}

    @router.post("/chat/completions")
    async def complete(body: ChatBody):
        root = await resolve_root(body.project_id)
        selected = await asyncio.to_thread(select, body.model, root)
        routed_client = client.with_runtime_options(work_root=root) if root is not None else client
        if selected["output_type"] != "text":
            raise HTTPException(422, "This model is not a text-output model; use the direct-call API")
        model = selected["model_record_id"]
        identifier = "chatcmpl-" + uuid.uuid4().hex
        try:
            request = LLMRequest(model=model, messages=_messages(body.messages),
                temperature=body.temperature, max_tokens=body.max_completion_tokens or body.max_tokens,
                top_p=body.top_p, tools=body.tools, tool_choice=body.tool_choice,
                parallel_tool_calls=body.parallel_tool_calls, response_format=body.response_format,
                metadata={k: v for k, v in {"thinking_enabled": body.thinking,
                                        "reasoning_effort": body.reasoning_effort,
                                        "_runtime_session_id": body.session_id or identifier}.items() if v is not None})
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise HTTPException(422, str(exc)) from exc
        created = int(time.time())
        common = {"id": identifier, "created": created, "model": model}
        if not body.stream:
            try:
                result = await routed_client.complete(request)
            except Exception as exc:
                raise HTTPException(502, "Configured model request failed: " + type(exc).__name__) from exc
            message = {"role": "assistant", "content": result.content}
            if result.thinking:
                message["reasoning_content"] = result.thinking
            if result.tool_calls:
                message["tool_calls"] = [_tool(call) for call in result.tool_calls]
            if result.provider_state is not None:
                message["provider_state"] = result.provider_state
            return {**common, "object": "chat.completion", "choices": [
                {"index": 0, "message": message, "finish_reason": _finish(result.finish_reason, has_tools=bool(result.tool_calls))}
            ], **({"usage": result.usage.to_dict()} if result.usage else {})}

        def chunk(delta, finish=None):
            return _sse({**common, "object": "chat.completion.chunk",
                         "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]})

        async def events():
            yield chunk({"role": "assistant"})
            finish = None
            terminal = False
            usage = None
            had_tool_delta = False
            has_tools = False
            # Anthropic block indices and Responses output indices also count
            # text and reasoning. Chat Completions indexes only tool calls.
            tool_indices = {}
            try:
                async with aclosing(routed_client.stream(request)) as stream:
                    async for event in stream:
                        if event.usage:
                            usage = event.usage
                        # A finish reason can be attached to the final content/tool
                        # delta; a usage-only event or natural EOF is not completion.
                        if event.finish_reason:
                            finish = _finish(event.finish_reason)
                            terminal = True
                        if event.kind in {"finish", "done"}:
                            terminal = True
                        if event.kind == "content_delta" and event.content:
                            yield chunk({"content": event.content})
                        elif event.kind == "thinking_delta" and event.content:
                            yield chunk({"reasoning_content": event.content})
                        elif event.kind == "refusal_delta":
                            yield chunk({"refusal": event.refusal or event.content})
                        elif event.kind == "tool_call_delta":
                            deltas = event.metadata.get("tool_calls_delta") or []
                            if deltas:
                                had_tool_delta = True
                                has_tools = True
                                raw_type = (event.raw or {}).get("type")
                                if raw_type in {"content_block_start", "content_block_delta",
                                                "response.output_item.added",
                                                "response.function_call_arguments.delta"}:
                                    deltas = [
                                        {**delta, "index": tool_indices.setdefault(delta["index"], len(tool_indices))}
                                        for delta in deltas
                                    ]
                                yield chunk({"tool_calls": deltas})
                        elif event.kind == "tool_calls" and not had_tool_delta:
                            has_tools = has_tools or bool(event.tool_calls)
                            yield chunk({"tool_calls": [{"index": i, **_tool(call)}
                                                        for i, call in enumerate(event.tool_calls)]})
                        elif event.kind == "error":
                            raise RuntimeError("Configured model stream failed")
                if not terminal:
                    # Headers and deltas have already been sent. Signal a failed
                    # stream in-band, without inventing a stop or replaying a call.
                    yield _sse({"error": {"message": "Configured model stream ended before a completion marker",
                                          "type": "upstream_error", "code": "stream_incomplete"}})
                    return
                yield chunk({}, _finish(finish, has_tools=has_tools))
                if usage and (body.stream_options or {}).get("include_usage"):
                    yield _sse({**common, "object": "chat.completion.chunk",
                                "choices": [], "usage": usage.to_dict()})
            except Exception as exc:
                yield _sse({"error": {"message": "Configured model stream failed: " + type(exc).__name__,
                                      "type": "upstream_error"}})
                return
            yield "data: [DONE]\n\n"
        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    return router
