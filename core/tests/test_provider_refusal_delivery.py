"""Explicit refusals from a provider must not disappear or cause another model request."""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from lamtools_core.app.session_autotitle import generate_session_title
from lamtools_core.event import CollectingEventSink
from lamtools_core.llm import ChatMessage, LLMRequest, http_client
from lamtools_core.llm.http_client import CoreHttpLLMClient, LLMConfig
from .test_kernel import _make_kernel, _make_turn_input
from .test_kernel_stream_eof import ResponseKit

REFUSAL = "I cannot complete this request."


def _provider(monkeypatch, protocol, *, refusal=True):
    requests, usage = [], []
    parts = ["I cannot ", "complete this request."] if refusal else ["A normal ", "answer."]
    if protocol == "openai-responses":
        part = {"type": "refusal", "refusal": "".join(parts)} if refusal else {
            "type": "output_text", "text": "".join(parts)}
        final = {"status": "completed", "output": [{"type": "message", "content": [part]}],
                 "usage": {"input_tokens": 12, "output_tokens": 4, "total_tokens": 16}}
        frames = [{"type": "response.refusal.delta" if refusal else "response.output_text.delta",
                   "delta": text} for text in parts]
        frames += [{"type": "response.completed", "response": final}]
    else:
        key = "refusal" if refusal else "content"
        final = {"choices": [{"message": {"role": "assistant", "content": None, key: "".join(parts)},
                              "finish_reason": "stop"}],
                 "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16}}
        frames = [{"choices": [{"delta": {key: text}, "finish_reason": None}]} for text in parts]
        frames += [{"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": final["usage"]}]

    def upstream(request):
        body = json.loads(request.content)
        requests.append(body.get("stream", False))
        if not body.get("stream"):
            return httpx.Response(200, json=final)
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
            text="".join("data: " + json.dumps(frame) + "\n\n" for frame in frames) + "data: [DONE]\n\n")

    monkeypatch.setattr(http_client, "httpx_client_kwargs", lambda _: {
        "transport": httpx.MockTransport(upstream), "trust_env": False})
    monkeypatch.setattr(CoreHttpLLMClient, "_record_usage", lambda _, req, value: usage.append(value))
    owner = CoreHttpLLMClient(
        config=LLMConfig(provider_id="fixture", provider_name="Fixture", provider_api_type="openai",
            base_url="https://fixture.test/v1", api_key="fixture", model_record_id="record",
            model_id="fixture", display_name="Fixture"),
        adapter_profile={"protocol": protocol}, thinking_enabled=False,
        thinking_budget=0, max_tokens=128, temperature=0)
    return owner, requests, usage


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol", ["openai-chat-completions", "openai-responses"])
@pytest.mark.parametrize("refusal", [True, False])
async def test_explicit_provider_reply_reaches_kernel_once(monkeypatch, protocol, refusal):
    owner, requests, usage = _provider(monkeypatch, protocol, refusal=refusal)
    kit = ResponseKit()
    sink = CollectingEventSink()
    result = await _make_kernel(kit, llm_client=owner, event_sink=sink).run(_make_turn_input())
    expected = REFUSAL if refusal else "A normal answer."
    assert requests == [True]
    assert len(kit.parsed) == 1
    assert kit.parsed[0].content == expected
    assert kit.parsed[0].usage.total_tokens == 16
    assert not kit.executed
    assert result.message == expected
    assert "".join(event.payload.get("content", "") for event in sink.events
                   if event.name == "runtime.reply_delta") == expected
    assert len(usage) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol", ["openai-chat-completions", "openai-responses"])
@pytest.mark.parametrize("refusal", [True, False])
async def test_nonstream_provider_reply_and_autotitle(monkeypatch, protocol, refusal):
    owner, requests, _usage = _provider(monkeypatch, protocol, refusal=refusal)
    answer = await owner.complete(LLMRequest(model="fixture",
        messages=[ChatMessage(role="user", content="test")]))
    assert answer.content == (REFUSAL if refusal else "A normal answer.")
    assert answer.finish_reason == ("refusal" if refusal else "stop")
    assert answer.usage.total_tokens == 16
    title = await generate_session_title(owner, "fixture", "Test")
    assert title == (None if refusal else "A normal answer.")
    assert requests == [False, False]


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol", ["openai-chat-completions", "openai-responses"])
async def test_explicit_refusal_persists_in_actual_core_turn(tmp_path, monkeypatch, protocol):
    from .test_core_live import (
        _live_core_context, _wait_turn_terminal, handle_turn_start_operation,
    )

    owner, requests, _usage = _provider(monkeypatch, protocol)
    monkeypatch.setenv("LAMTOOLS_MEMORY_DREAMING", "0")
    engine, context = await _live_core_context(tmp_path, owner)
    try:
        outcome = await handle_turn_start_operation(
            request_id=1, params={"thread_id": "refusal-thread",
                "client_message_id": "refusal-request",
                "input": [{"type": "text", "text": "test"}]},
            context=context,
        )
        turn_id = outcome.response["result"]["runtime_start"]["turn_id"]
        task = context.runtime_task_registry.task("refusal-thread", run_id=turn_id)
        if task is not None:
            await asyncio.wait_for(task, timeout=10)
        snapshot = await _wait_turn_terminal(context, "refusal-thread", turn_id)
        assert snapshot["turns"][turn_id]["status"] == "completed"
        assert requests.count(True) == 1
        async with context.session_factory() as session:
            restored = await context.persistence.load(session, "refusal-thread")
        items = restored["core"]["items"]
        replies = [item for item in items.values()
                   if item.get("kind") == "message" and item.get("turn_id") == turn_id]
        assert any(REFUSAL in json.dumps(item, ensure_ascii=False) for item in replies), items
    finally:
        context.runtime_task_registry.clear()
        await engine.dispose()
