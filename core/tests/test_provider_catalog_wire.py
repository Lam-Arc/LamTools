"""Provider catalog wire contract through Sunday configuration and model routing.

All credentials are synthetic. MockTransport intercepts every HTTP request;
passing these tests is not evidence that an upstream accepts a real account.
"""
from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from lamtools_core.app.http_agent_app import CoreConfigRoutingLLMClient
from lamtools_core.config.operations import build_config_operation_catalog
from lamtools_core.llm import ChatMessage, LLMRequest
from lamtools_core.llm.http_client import CoreHttpLLMClient
from lamtools_core.llm import http_client as wire


KEY = "synthetic-provider-catalog-key"
CALL = "call_catalog"
FUNCTION = "lookup"
ARGS = {"item": "test"}
OUTPUT = "catalog-tool-result"
ARG_JSON = json.dumps(ARGS)
TEXT = "provider wire contract"
TOOL = {"type": "function", "function": {"name": FUNCTION, "parameters": {
    "type": "object", "properties": {"item": {"type": "string"}}, "required": ["item"],
}}}

CHAT = "openai-chat-completions"
RESPONSES = "openai-responses"
MESSAGES = "anthropic-messages"
GEMINI = "gemini"

CHAT_CALL = {"id": CALL, "type": "function", "function": {"name": FUNCTION, "arguments": ARG_JSON}}
RESPONSES_CALL = {"id": f"item_{CALL}", "type": "function_call", "call_id": CALL, "name": FUNCTION, "arguments": ARG_JSON}
MESSAGES_CALL = {"type": "tool_use", "id": CALL, "name": FUNCTION, "input": ARGS}
GEMINI_CALL = {"functionCall": {"id": CALL, "name": FUNCTION, "args": ARGS}}
CHAT_USAGE = {"prompt_tokens": 7, "completion_tokens": 3}
NATIVE_USAGE = {"input_tokens": 7, "output_tokens": 3}
GEMINI_USAGE = {"promptTokenCount": 7, "candidatesTokenCount": 3, "totalTokenCount": 10}


def _gemini_content(parts, finish=False):
    return {"candidates": [{"index": 0, "content": {"role": "model", "parts": parts},
                            **({"finishReason": "STOP"} if finish else {})}]}


def _response(protocol: str, model: str):
    if protocol == CHAT:
        value = {"role": "assistant", "content": TEXT, "tool_calls": [CHAT_CALL]}
        return {"id": "chat-test", "model": model, "choices": [{"index": 0,
                "message": value, "finish_reason": "tool_calls"}], "usage": CHAT_USAGE}
    if protocol == RESPONSES:
        return {"id": "resp-test", "model": model, "status": "completed", "output": [
            {"type": "message", "id": "message-test", "role": "assistant",
             "content": [{"type": "output_text", "text": TEXT}]},
            RESPONSES_CALL,
        ], "usage": NATIVE_USAGE}
    if protocol == MESSAGES:
        return {"id": "msg-test", "model": model, "role": "assistant",
                "content": [{"type": "text", "text": TEXT}, MESSAGES_CALL],
                "stop_reason": "tool_use", "usage": NATIVE_USAGE}
    if protocol in {GEMINI, "gemini-generative-language"}:
        return {**_gemini_content([{"text": TEXT}, GEMINI_CALL], True), "usageMetadata": GEMINI_USAGE}
    raise AssertionError(f"Missing fixture for {protocol}")


def _frames(protocol, model):
    """Canonical event shapes, never invented cross-protocol convenience keys."""
    if protocol == CHAT:
        return [
            {"choices": [{"index": 0, "delta": {"content": TEXT,
                "tool_calls": [{"index": 0, **CHAT_CALL}]}}]},
            {"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}], "usage": CHAT_USAGE},
            "[DONE]",
        ]
    if protocol == RESPONSES:
        return [
            {"type": "response.output_text.delta", "delta": TEXT},
            _responses_start(),
            {"type": "response.function_call_arguments.delta", "output_index": 1,
             "item_id": RESPONSES_CALL["id"], "delta": ARG_JSON},
            {"type": "response.completed", "response": _response(protocol, model)},
        ]
    if protocol == MESSAGES:
        return [
            {"type": "message_start", "message": {"usage": {"input_tokens": 7, "output_tokens": 0}}},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": TEXT}},
            {"type": "content_block_stop", "index": 0},
            {"type": "content_block_start", "index": 1, "content_block": {**MESSAGES_CALL, "input": {}}},
            {"type": "content_block_delta", "index": 1,
             "delta": {"type": "input_json_delta", "partial_json": ARG_JSON}},
            {"type": "content_block_stop", "index": 1},
            {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 3}},
            {"type": "message_stop"},
        ]
    if protocol in {GEMINI, "gemini-generative-language"}:
        return [_gemini_content([{"text": TEXT}, GEMINI_CALL]),
                {**_gemini_content([], True), "usageMetadata": GEMINI_USAGE}]
    raise AssertionError(f"Missing fixture for {protocol}")


def _responses_start():
    return {"type": "response.output_item.added", "output_index": 1,
            "item": {**RESPONSES_CALL, "arguments": "", "status": "in_progress"}}


def _api_preset(name, api_type, base, profile, url, auth, stream_url=None, override=None):
    model_id = "example-model"
    extra = {"adapter_profile_id": profile}
    if override:
        extra["adapter_profile_override"] = override
    return {
        "payload": {"name": name, "api_type": api_type, "base_url": base,
                    "preset_id": name, "extra": extra,
                    "models": [{"model_id": model_id, "is_default": True, "max_output_tokens": 1024, "extra": {}}]},
        "cases": [{"model_id": model_id, "protocol": ({"openai-compatible": CHAT,
                   "anthropic-messages": MESSAGES}.get(profile, profile)),
                   "url": url, "auth": auth, **({"stream_url": stream_url} if stream_url else {})}],
    }


FIXED = [
    _api_preset("chat", "openai", "https://example.invalid/v1", "openai-compatible",
                "https://example.invalid/v1/chat/completions", "bearer"),
    _api_preset("responses", "openai", "https://example.invalid/v1", RESPONSES,
                "https://example.invalid/v1/responses", "bearer"),
    _api_preset("messages", "anthropic", "https://api.anthropic.com/v1", MESSAGES,
                "https://api.anthropic.com/v1/messages", "x-api-key", override={"endpoint": "/messages", "auth": "x-api-key"}),
    _api_preset("gemini", "gemini", "https://generativelanguage.googleapis.com", GEMINI,
                "https://generativelanguage.googleapis.com/v1beta/models/example-model:generateContent",
                "x-goog-api-key",
                "https://generativelanguage.googleapis.com/v1beta/models/example-model:streamGenerateContent?alt=sse"),
]


def _entries():
    # CI can pass the desktop-generated save payload with independently curated wire expectations.
    path = os.environ.get("SUNDAY_PROVIDER_WIRE_MANIFEST")
    entries = list(FIXED)
    if path:
        payload = json.loads(Path(path).read_bytes())
        assert isinstance(payload, list) and payload, "The provider manifest is empty"
        entries.extend(payload)
    return [
        pytest.param(section["payload"], case,
                     id=f'{section["payload"]["preset_id"]}-{case["model_id"]}')
        for section in entries for case in section["cases"]
    ]


def _assert_body(body, protocol, model, *, vertex=False):
    if protocol == CHAT:
        assert body["model"] == model and body["messages"][0]["content"] == TEXT
        assert body["tools"][0]["function"]["name"] == FUNCTION
    elif protocol == RESPONSES:
        assert body["model"] == model and TEXT in json.dumps(body["input"])
        assert body["tools"][0]["name"] == FUNCTION
    elif protocol == MESSAGES:
        if vertex:
            assert "model" not in body and body["anthropic_version"] == "vertex-2023-10-16"
            assert not {"temperature", "top_p", "top_k"}.intersection(body)
        else:
            assert body["model"] == model
        assert TEXT in json.dumps(body["messages"][0]["content"])
        assert body["tools"][0]["name"] == FUNCTION
    else:
        assert TEXT in json.dumps(body["contents"])
        assert body["tools"][0]["functionDeclarations"][0]["name"] == FUNCTION
        assert "model" not in body


# user: "让Astra ultra去做模型协议适配，覆盖市面上已知的所有provider，可参考opencode有多少个供应商"
# Save the same payload as the product form, then exercise the configured request over a synthetic wire.
@pytest.mark.parametrize(("preset", "case"), _entries())
@pytest.mark.asyncio
async def test_provider_catalog_wire(isolated_config_root, monkeypatch, preset, case):
    monkeypatch.delenv("LAMTOOLS_LLM_ADAPTER_DIR", raising=False)
    monkeypatch.setenv("LAMTOOLS_LLM_RAW_RECORDING", "0")
    assert "api_key" not in preset, "Manifest must never contain a credential"
    record = await build_config_operation_catalog().execute(
        "config.provider.create", {**preset, "api_key": KEY})
    assert record.status == "ok", record.payload
    model = case["model_id"]
    saved = next(m for m in record.payload["models"] if m["model_id"] == model)
    router = CoreConfigRoutingLLMClient(default_model_ref=saved["id"])
    protocol = case["protocol"]
    _, profile = router.resolve_route(saved["id"])
    actual_protocol = profile.get("protocol")
    if actual_protocol == "gemini-generative-language":
        actual_protocol = GEMINI
    assert actual_protocol == protocol, profile
    seen = []
    auth = case["auth"].lower()
    header, value = ("authorization", f"Bearer {KEY}") if auth in {
        "bearer", "authorization",
    } else (auth, KEY)

    def respond(req: httpx.Request):
        expected = (case.get("stream_url") or case["url"]) if len(seen) == 1 else case["url"]
        assert req.method == "POST"
        assert str(req.url) == expected
        for name in ("authorization", "x-api-key", "x-goog-api-key", "api-key"):
            assert req.headers.get(name) == (value if name == header else None)
        vertex = preset["preset_id"] == "google-vertex-anthropic"
        if vertex:
            assert "anthropic-version" not in req.headers
        elif protocol == MESSAGES:
            assert req.headers.get("anthropic-version") == "2023-06-01"
        if case.get("session_header"):
            assert req.headers.get("x-opencode-session") == "catalog-test"
        body = json.loads(req.content)
        if preset["preset_id"] == "sap-ai-core":
            assert req.headers["AI-Resource-Group"] == "team-a" and expected.endswith("/responses")
        else:
            assert "AI-Resource-Group" not in req.headers
        if preset["preset_id"] == "watsonx":
            assert body.get("project_id") == "team-a" and "space_id" not in body
            assert "stream_options" not in body and "tool_choice" not in body
            assert body.get("tool_choice_option") == "auto"
        else:
            assert "project_id" not in body
        _assert_body(body, protocol, model, vertex=vertex)
        seen.append(str(req.url))
        if len(seen) == 1:
            assert body.get("stream", False) is False
            return httpx.Response(200, json=_response(protocol, model))
        if len(seen) == 3:
            if protocol == CHAT:
                message = body["messages"][-1]
                assert (
                    message.get("role"), message.get("content"), message.get("tool_call_id")
                ) == ("tool", OUTPUT, CALL)
            elif protocol == RESPONSES:
                assert any(item.get("type") == "function_call_output" and item.get("call_id") == CALL
                           and item.get("output") == OUTPUT for item in body["input"])
            elif protocol == MESSAGES:
                message = body["messages"][-1]
                assert any(item.get("type") == "tool_result" and item.get("tool_use_id") == CALL
                           and OUTPUT in json.dumps(item.get("content")) for item in message["content"])
            else:
                part = body["contents"][-1]["parts"][0]["functionResponse"]
                assert part["name"] == FUNCTION and OUTPUT in json.dumps(part["response"])
            return httpx.Response(200, json=_response(protocol, model))
        if protocol not in {GEMINI, "gemini-generative-language"}:
            assert body.get("stream") is True
        lines = "".join(
            "data: " + (frame if isinstance(frame, str) else json.dumps(frame)) + "\n\n"
            for frame in _frames(protocol, model)
        )
        return httpx.Response(200, text=lines, headers={"content-type": "text/event-stream"})

    transport = httpx.MockTransport(respond)
    # Replace client kwargs, including any real proxy settings, not the HTTP transport functions.
    monkeypatch.setattr(wire, "httpx_client_kwargs", lambda _endpoint: {"transport": transport, "trust_env": False})
    monkeypatch.setattr(CoreHttpLLMClient, "_record_usage", lambda *a: None)
    request = LLMRequest(model=saved["id"], messages=[ChatMessage("user", TEXT)], tools=[TOOL],
                         tool_choice="auto" if preset["preset_id"] == "watsonx" else None,
                         metadata={"_runtime_session_id": "catalog-test"})
    result = await router.complete(request)
    assert result.content == TEXT
    calls = [(call.name, call.arguments) for call in result.tool_calls]
    assert calls == [(FUNCTION, ARGS)]
    assert result.usage and result.usage.total_tokens == 10 and result.finish_reason
    events = [e async for e in router.stream(request)]
    assert len(seen) == 2
    assert "".join(e.content for e in events if e.kind == "content_delta") == TEXT
    assert any(e.kind in {"finish", "done"} or e.finish_reason for e in events)
    assert not any(e.kind == "error" for e in events)
    assert max(e.usage.prompt_tokens for e in events if e.usage) == 7
    assert max(e.usage.completion_tokens for e in events if e.usage) == 3
    deltas = [call["function"] for e in events if e.kind == "tool_call_delta"
              for call in e.metadata["tool_calls_delta"]]
    assert [x["name"] for x in deltas if x.get("name")] == [FUNCTION]
    assert json.loads("".join(x.get("arguments", "") for x in deltas)) == ARGS
    call = result.tool_calls[0]
    dialogue = [*request.messages,
                ChatMessage("assistant", result.content, tool_calls=result.tool_calls, provider_state=result.provider_state),
                ChatMessage("tool", OUTPUT, name=call.name, tool_call_id=call.id)]
    replay = await router.complete(replace(request, messages=dialogue))
    assert replay.content == TEXT and len(seen) == 3


# user:“做模型协议适配”+(同一条文字加图片输入，在真实路由出口检查原生图片块或只发正文。)
@pytest.mark.asyncio
@pytest.mark.parametrize("preset", FIXED, ids=lambda x: x["payload"]["name"])
@pytest.mark.parametrize("capability", ["multimodal", "text"])
async def test_provider_image_input(isolated_config_root, monkeypatch, preset, capability):
    monkeypatch.delenv("LAMTOOLS_LLM_ADAPTER_DIR", raising=False)
    monkeypatch.setenv("LAMTOOLS_LLM_RAW_RECORDING", "0")
    data = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    uri = "data:image/png;base64," + data
    part = {"type": "image_url", "image_url": {"url": uri}}
    case = preset["cases"][0]
    saved = preset["payload"]
    model = {**saved["models"][0], "capability": capability, "extra": {"capability": capability}}
    record = await build_config_operation_catalog().execute(
        "config.provider.create", {**saved, "models": [model], "api_key": KEY})
    assert record.status == "ok"
    ref = record.payload["models"][0]["id"]
    router = CoreConfigRoutingLLMClient(default_model_ref=ref)
    protocol = case["protocol"]

    def respond(req: httpx.Request):
        assert str(req.url) == case["url"]
        body = json.loads(req.content)
        assert TEXT in json.dumps(body)
        if capability == "text":
            assert data not in json.dumps(body)
        elif protocol == CHAT:
            assert body["messages"][0]["content"][1] == part
        elif protocol == RESPONSES:
            assert any(p.get("type") == "input_image" and p["image_url"] == uri
                       for p in body["input"][0]["content"])
        elif protocol == MESSAGES:
            assert body["messages"][0]["content"][1]["source"] == {
                "type": "base64", "media_type": "image/png", "data": data}
        else:
            assert body["contents"][0]["parts"][1]["inlineData"] == {"mimeType": "image/png", "data": data}
        return httpx.Response(200, json=_response(protocol, case["model_id"]))

    monkeypatch.setattr(wire, "httpx_client_kwargs",
                        lambda _: {"transport": httpx.MockTransport(respond), "trust_env": False})
    monkeypatch.setattr(CoreHttpLLMClient, "_record_usage", lambda *a: None)
    parts = [{"type": "text", "text": TEXT}, part]
    request = LLMRequest(model=ref, messages=[ChatMessage("user", parts)])
    assert (await router.complete(request)).content == TEXT
    assert request.messages[0].content[1]["image_url"]["url"] == uri


@pytest.mark.asyncio
async def test_provider_edit_clears_old_wire_defaults_without_rewriting_pinned_models(isolated_config_root, monkeypatch):
    monkeypatch.delenv("LAMTOOLS_LLM_ADAPTER_DIR", raising=False)
    monkeypatch.setenv("LAMTOOLS_LLM_RAW_RECORDING", "0")
    op = build_config_operation_catalog()
    created = await op.execute("config.provider.create", {
        "name": "EditTest", "api_type": "responses", "base_url": "https://example.invalid/v1", "api_key": KEY,
        "extra": {"adapter_profile_id": RESPONSES, "adapter_profile_override": {"auth": "api-key"}},
        "models": [{"model_id": "default-model"},
                   {"model_id": "explicit-model", "extra": {"adapter_profile_id": RESPONSES}}],
    })
    assert created.status == "ok"
    identity = created.payload["provider"]["id"]
    first, second = [r["id"] for r in created.payload["models"]]
    route = CoreConfigRoutingLLMClient(default_model_ref=first)
    assert route.resolve_route(first)[1]["protocol"] == RESPONSES
    saved = await op.execute("config.provider.update", {
        "provider_id": identity, "api_type": "openai",
        "extra": {"adapter_profile_id": "", "adapter_profile_override": {}, "reasoning": {}, "request_body": {}},
    })
    assert saved.status == "ok"
    assert route.resolve_route(first)[1]["protocol"] == CHAT
    assert route.resolve_route(second)[1]["protocol"] == RESPONSES
    assert not saved.payload["provider"]["extra"].get("adapter_profile_override")
    assert saved.payload["provider"]["has_api_key"] is True


@pytest.mark.asyncio
async def test_gemini_custom_base_with_existing_api_version(isolated_config_root, monkeypatch):
    monkeypatch.delenv("LAMTOOLS_LLM_ADAPTER_DIR", raising=False)
    monkeypatch.setenv("LAMTOOLS_LLM_RAW_RECORDING", "0")
    config = {**FIXED[3]["payload"], "base_url": "https://gemini.example.invalid/proxy/v1beta", "api_key": KEY}
    result = await build_config_operation_catalog().execute("config.provider.create", config)
    assert result.status == "ok"
    ref = result.payload["models"][0]["id"]
    router = CoreConfigRoutingLLMClient(default_model_ref=ref)
    def respond(req):
        assert req.url.path == "/proxy/v1beta/models/example-model:generateContent"
        return httpx.Response(200, json=_response(GEMINI, "example-model"))
    monkeypatch.setattr(wire, "httpx_client_kwargs",
                        lambda _: {"transport": httpx.MockTransport(respond), "trust_env": False})
    monkeypatch.setattr(CoreHttpLLMClient, "_record_usage", lambda *a: None)
    response = await router.complete(LLMRequest(model=ref, messages=[ChatMessage("user", TEXT)]))
    assert response.content == TEXT
