import json

import httpx
import pytest

from lamtools_core.llm import ChatMessage, LLMRequest
from lamtools_core.llm.helpers import merge_tool_call_deltas
from lamtools_core.llm.http_client import CoreHttpLLMClient, LLMConfig
from lamtools_core.llm import http_client


async def collect(monkeypatch, protocol, frames):
    body = "".join("data: " + json.dumps(frame) + "\n\n" for frame in frames) + "data: [DONE]\n\n"
    mock = httpx.MockTransport(lambda request: httpx.Response(
        200, headers={"Content-Type": "text/event-stream"}, text=body,
    ))
    monkeypatch.setattr(http_client, "httpx_client_kwargs", lambda _: {"transport": mock, "trust_env": False})
    monkeypatch.setattr(http_client.CoreHttpLLMClient, "_record_usage", lambda *_: None)
    client = CoreHttpLLMClient(
        config=LLMConfig(provider_id="fixture", provider_name="Fixture", base_url="https://example.test",
                         provider_api_type="openai", model_record_id="model", api_key="test-key", model_id="example", display_name="Example"),
        adapter_profile={"protocol": protocol},
        thinking_enabled=False, thinking_budget=0, max_tokens=128, temperature=0.1,
    )
    return [event async for event in client.stream(LLMRequest(
        model="example", messages=[ChatMessage(role="user", content="example")],
    ))]


def calls(events):
    result = {}
    for event in events:
        if event.kind == "tool_call_delta":
            merge_tool_call_deltas(result, {"tool_calls": event.metadata["tool_calls_delta"]})
    return [(v["id"], v["function"]["name"], json.loads(v["function"]["arguments"])) for v in result.values()]


@pytest.mark.asyncio
async def test_responses_separates_item_id_from_tool_call_and_deduplicates_state(monkeypatch):
    first = {"type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "inspect", "arguments": ""}
    events = await collect(monkeypatch, "openai-responses", [
        {"type": "response.output_item.added", "output_index": 1, "item": first},
        {"type": "response.function_call_arguments.delta", "output_index": 1, "item_id": "fc_1", "delta": '{"n":'},
        {"type": "response.function_call_arguments.delta", "output_index": 1, "item_id": "fc_1", "delta": '7}'},
        {"type": "response.output_item.done", "output_index": 1, "item": dict(first, arguments='{"n":7}')},
        {"type": "response.completed", "response": {"usage": {"total_tokens": 12}}},
    ])
    assert calls(events) == [("call_1", "inspect", {"n": 7})]
    assert [e.kind for e in events][-2:] == ["finish", "done"]
    assert [e.usage.total_tokens for e in events if e.usage] == [12]
    assert events[-1].provider_state["output"] == [dict(first, arguments='{"n":7}')]


@pytest.mark.asyncio
async def test_gemini_keeps_all_kinds_and_preserves_same_named_calls_across_frames(monkeypatch):
    def frame(parts, **more):
        return {"candidates": [{"content": {"role":"model", "parts": parts}, **more}]}

    def tool(n):
        return {"functionCall": {"name": "inspect", "args": {"n": n}}}

    events = await collect(monkeypatch, "gemini", [
        frame([{"text": "thought", "thought": True}, {"text": "text"}, tool(1), tool(2)]),
        {**frame([tool(3)], finishReason="STOP"), "usageMetadata": {"promptTokenCount": 10, "totalTokenCount": 17}},
    ])
    assert [(e.kind, e.content) for e in events if e.kind in ("thinking_delta", "content_delta")] == [
        ("thinking_delta", "thought"), ("content_delta", "text"),
    ]
    tool_calls = calls(events)
    assert [v[2] for v in tool_calls] == [{"n": 1}, {"n": 2}, {"n": 3}]
    assert len({v[0] for v in tool_calls}) == 3
    assert [e.usage.total_tokens for e in events if e.usage] == [17]
    assert [(e.kind, e.finish_reason) for e in events if e.kind == "finish"] == [("finish", "stop")]
    assert [part["functionCall"]["args"] for part in events[-1].provider_state["content"]["parts"] if "functionCall" in part] == [
        {"n": 1}, {"n": 2}, {"n": 3},
    ]


@pytest.mark.asyncio
async def test_gemini_reports_text_stop_then_late_usage(monkeypatch):
    events = await collect(monkeypatch, "gemini-generative-language", [
        {"candidates": [{"content": {"parts": [{"text": "end"}]}, "finishReason": "STOP"}]},
        {"usageMetadata": {}},
        {"usageMetadata": {"promptTokenCount": 3, "candidatesTokenCount": 2, "totalTokenCount": 5}},
    ])
    assert [event.kind for event in events] == ["content_delta", "finish", "usage", "done"]
    assert events[0].content == "end"
    assert events[1].finish_reason == "stop"
    assert events[2].usage.total_tokens == 5


@pytest.mark.asyncio
async def test_gemini_echoes_only_provider_assigned_function_ids(monkeypatch):
    from lamtools_core.llm.profiles import build_profiled_gemini_request

    events = await collect(monkeypatch, "gemini", [
        {"candidates": [{"content": {"role": "model", "parts": [
            {"functionCall": {"id": "provider-id", "name": "inspect", "args": {"n": 1}}},
            {"functionCall": {"name": "inspect", "args": {"n": 2}}},
        ]}}]},
    ])
    client_profile = events[-1].provider_state
    # Use the same identity configured by the HTTP fixture so native parts are restored.
    profile = http_client._scoped_provider_profile(LLMConfig(
        provider_id="fixture", provider_name="Fixture", provider_api_type="openai",
        base_url="https://example.test", api_key="test-key", model_record_id="model",
        model_id="example", display_name="Example",
    ), {"protocol": "gemini"})
    req = LLMRequest(model="example", messages=[
        ChatMessage(role="assistant", content="", provider_state=client_profile),
        ChatMessage(role="tool", name="inspect", tool_call_id="provider-id", content="first"),
        ChatMessage(role="tool", name="inspect", tool_call_id="gemini-call-1", content="second"),
    ])
    payload = build_profiled_gemini_request(req, profile)["payload"]
    parts = [p["functionResponse"] for msg in payload["contents"] for p in msg["parts"] if "functionResponse" in p]
    assert [p.get("id") for p in parts] == ["provider-id", None]
