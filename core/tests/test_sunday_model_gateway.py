from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from lamtools_core.app.sunday_api import SundayApiKey
from lamtools_core.app.sunday_model_gateway import create_model_gateway
from lamtools_core.llm import LLMResponse, LLMStreamEvent, LLMToolCall, LLMUsage


def test_gateway_enabled_model_catalog_and_stream(tmp_path):
    key = SundayApiKey(tmp_path / "key")
    seen = []

    class Client:
        async def complete(self, req):
            seen.append(req)
            return LLMResponse(content="ok", tool_calls=[LLMToolCall("call_1", "lookup", {"q": 42})],
                               usage=LLMUsage(3, 5), finish_reason="tool_calls")

        async def stream(self, req):
            seen.append(req)
            yield LLMStreamEvent(kind="thinking_delta", content="thought")
            yield LLMStreamEvent(kind="content_delta", content="answer")
            yield LLMStreamEvent(kind="tool_call_delta", metadata={"tool_calls_delta": [
                {"index": 0, "id": "call_1", "type": "function", "function": {"name": "lookup", "arguments": "{}"}}]})
            yield LLMStreamEvent(kind="finish", finish_reason="tool_calls", usage=LLMUsage(3, 5))

    records = [
        {"model_record_id": "record-a", "model_id": "duplicate", "provider_id": "provider-a",
         "display_name": "A", "output_type": "text", "capability": "vision", "context_window": 64000},
        {"model_record_id": "record-b", "model_id": "duplicate", "provider_id": "provider-b",
         "display_name": "B", "output_type": "text", "capability": "text"},
        {"model_record_id": "audio-a", "model_id": "audio", "provider_id": "provider-b",
         "display_name": "Audio", "output_type": "audio", "capability": "audio"},
    ]
    app = FastAPI()
    app.include_router(create_model_gateway(key=key, service=lambda: SimpleNamespace(catalog=lambda: {"models": records}), client=Client()))
    auth = {"Authorization": "Bearer " + key.read()}
    with TestClient(app) as client:
        assert client.get("/v1/models").status_code == 401
        models = client.get("/v1/models", headers=auth).json()["data"]
        assert [m["id"] for m in models] == ["record-a", "record-b", "audio-a"]
        data = {"model": "record-a", "messages": [{"role": "user", "content": [
            {"type": "text", "text": "Describe"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}]}],
            "tools": [{"type": "function", "function": {"name": "lookup", "parameters": {"type": "object"}}}],
            "max_tokens": 128, "temperature": 0.3}
        res = client.post("/v1/chat/completions", headers=auth, json=data)
        assert res.status_code == 200, res.text
        assert res.json()["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] == '{"q": 42}'
        assert seen[-1].model == "record-a" and seen[-1].messages[0].content == data["messages"][0]["content"]
        assert seen[-1].tools == data["tools"] and seen[-1].max_tokens == 128
        res = client.post("/v1/chat/completions", headers=auth, json={**data, "stream": True, "stream_options": {"include_usage": True}})
        assert "reasoning_content" in res.text and "answer" in res.text and "tool_calls" in res.text
        assert "total_tokens" in res.text and res.text.endswith("data: [DONE]\n\n")
        for model, code in [("duplicate", 409), ("disabled", 404), ("audio-a", 422)]:
            assert client.post("/v1/chat/completions", headers=auth, json={**data, "model": model}).status_code == code

def test_project_scope_is_selected_without_changing_global_model(tmp_path):
    key = SundayApiKey(tmp_path / "key")
    scopes = []
    class Client:
        def __init__(self, root=None):
            self.root = root
        def with_runtime_options(self, *, work_root):
            return Client(work_root)
        async def complete(self, req):
            scopes.append((self.root, req.model))
            return LLMResponse(content="ok")
    def catalog(*, work_root=None):
        model = "project-model" if work_root == "E:/Project" else "global-model"
        return {"models": [{"model_record_id": model, "model_id": model, "provider_id": "p",
                            "display_name": model, "output_type": "text", "capability": "text"}]}
    async def project(id_):
        return SimpleNamespace(work_root="E:/Project") if id_ == "project-1" else None
    app = FastAPI()
    app.include_router(create_model_gateway(key=key,
        service=lambda: SimpleNamespace(catalog=catalog), client=Client(),
        project_store=lambda: SimpleNamespace(get=project)))
    auth = {"Authorization": "Bearer " + key.read()}
    with TestClient(app) as http:
        assert http.get("/v1/models", headers=auth).json()["data"][0]["id"] == "global-model"
        assert http.get("/v1/models?project_id=project-1", headers=auth).json()["data"][0]["id"] == "project-model"
        request = {"model": "project-model", "messages": [{"role": "user", "content": "test"}]}
        assert http.post("/v1/chat/completions", headers=auth, json=request).status_code == 404
        response = http.post("/v1/chat/completions", headers=auth, json={**request, "project_id": "project-1"})
        assert response.status_code == 200, response.text
        assert scopes == [("E:/Project", "project-model")]
        assert http.get("/v1/models?project_id=not-found", headers=auth).status_code == 404


@contextmanager
def _loopback_client(app):
    import socket
    import threading
    import time
    import httpx
    import uvicorn

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="error", proxy_headers=False, ws="none"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 5
            while not server.started and thread.is_alive() and time.monotonic() < deadline:
                time.sleep(.01)
            assert server.started, "loopback Gateway did not start"
            with httpx.Client(base_url=f"http://127.0.0.1:{listener.getsockname()[1]}", trust_env=False) as client:
                yield client
        finally:
            server.should_exit = True
            thread.join(5)
            assert not thread.is_alive()

@pytest.mark.parametrize("index", range(14), ids=[
    "chat-truncated", "tool-truncated", "usage-without-finish", "finish-eof", "done-only", "finish-done", "merged-finish",
    "anthropic-eof", "anthropic-finish", "gemini-eof", "gemini-finish", "responses-eof", "responses-finish", "provider-error",
])
def test_gateway_does_not_turn_provider_eof_into_success(tmp_path, monkeypatch, index):
    import json
    import httpx
    from lamtools_core.llm import http_client
    from lamtools_core.llm.http_client import CoreHttpLLMClient, LLMConfig

    key = SundayApiKey(tmp_path / "key")
    responses = []
    attempted = []

    def upstream(request):
        attempted.append(request.method)
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text=responses.pop(0))

    monkeypatch.setattr(http_client, "httpx_client_kwargs", lambda _: {"transport": httpx.MockTransport(upstream), "trust_env": False})
    monkeypatch.setattr(CoreHttpLLMClient, "_record_usage", lambda *_: None)
    protocol = "openai-chat-completions" if index < 7 else "anthropic-messages" if index < 9 else "gemini" if index < 11 else "openai-responses" if index < 13 else "openai-chat-completions"
    owner = CoreHttpLLMClient(
        config=LLMConfig(provider_id="fixture", provider_name="Fixture", base_url="https://example.test",
                         provider_api_type="openai", model_record_id="record", api_key="fixture", model_id="test", display_name="Test"),
        adapter_profile={"protocol": protocol},
        thinking_enabled=False, thinking_budget=0, max_tokens=128, temperature=0.1,
    )
    rows = [{"model_record_id": "record", "model_id": "test", "provider_id": "fixture",
             "display_name": "Test", "output_type": "text", "capability": "text"}]
    app = FastAPI()
    app.include_router(create_model_gateway(key=key, service=lambda: SimpleNamespace(catalog=lambda: {"models": rows}), client=owner))
    auth = {"Authorization": "Bearer " + key.read()}
    data = {"model": "record", "messages": [{"role": "user", "content": "fixture"}], "stream": True,
            "stream_options": {"include_usage": True}}

    def frame(delta, finish=None):
        return {"id": "fixture", "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}

    usage = {"choices": [], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
    text = frame({"content": "partial text"})
    tool = frame({"tool_calls": [{"index": 0, "id": "fixture-call", "type": "function", "function": {"name": "lookup", "arguments": '{"x":'}}]})
    cases = [
        ("text interrupted", [text], False, None),
        ("tool interrupted", [tool], False, None),
        ("usage is not a finish marker", [text, usage], False, None),
        ("finish followed by EOF", [text, frame({}, "length"), usage], False, "length"),
        ("transport done only", [text], True, "stop"),
        ("finish then done", [text, frame({}, "stop"), usage], True, "stop"),
        ("merged finish and delta", [frame({"content": "complete"}, "stop")], False, "stop"),
        ("anthropic interrupted", [{"type": "content_block_delta", "delta": {"type": "text_delta", "text": "partial text"}}], False, None),
        ("anthropic terminal", [{"type": "content_block_delta", "delta": {"type": "text_delta", "text": "partial text"}},
                                {"type": "message_delta", "delta": {"stop_reason": "end_turn"}}, {"type": "message_stop"}], False, "stop"),
        ("gemini interrupted", [{"candidates": [{"content": {"parts": [{"text": "partial text"}]}}]}], False, None),
        ("gemini terminal", [{"candidates": [{"content": {"parts": [{"text": "partial text"}]}, "finishReason": "STOP"}]}], False, "stop"),
        ("responses interrupted", [{"type": "response.output_text.delta", "delta": "partial text"}], False, None),
        ("responses terminal", [{"type": "response.output_text.delta", "delta": "partial text"}, {"type": "response.completed", "response": {}}], False, "stop"),
        ("explicit provider error", [text, {"error": {"message": "fixture provider error"}}], False, None),
    ]
    cases = [cases[index]]
    expected_attempts = len(cases)
    with (_loopback_client(app) if index == 0 else TestClient(app)) as http:
        for label, frames, done, expected in cases:
            responses.append("".join("data: " + json.dumps(f) + "\n\n" for f in frames) + ("data: [DONE]\n\n" if done else ""))
            response = http.post("/v1/chat/completions", headers=auth, json=data)
            assert response.status_code == 200  # streaming headers precede later errors
            chunks = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ") and line != "data: [DONE]"]
            reasons = [choice.get("finish_reason") for chunk in chunks for choice in chunk.get("choices", []) if choice.get("finish_reason") is not None]
            if expected is None:
                assert reasons == [], label
                assert not response.text.endswith("data: [DONE]\n\n"), label
                if label != "explicit provider error":
                    assert chunks[-1]["error"]["code"] == "stream_incomplete", label
                assert chunks[-1]["error"]["type"] == "upstream_error", label
            else:
                assert reasons == [expected], label
                assert response.text.endswith("data: [DONE]\n\n"), label
                assert all("error" not in chunk for chunk in chunks), label
                if usage in frames:
                    assert chunks[-1]["usage"]["total_tokens"] == 2, label
            assert "partial text" in response.text or "fixture-call" in response.text or "complete" in response.text, label
        # When the standard SDK is installed, also verify its real loopback
        # streaming consumer raises an API error after delivering the partial delta.
        if index == 0:
            try:
                import openai
            except ImportError:
                pass
            else:
                responses.append("data: " + json.dumps(text) + "\n\n")
                delivered = []
                with openai.OpenAI(base_url=str(http.base_url).rstrip("/") + "/v1",
                                   api_key=key.read(), max_retries=0,
                                   http_client=httpx.Client(trust_env=False)) as sdk:
                    with sdk.chat.completions.create(model="record", messages=data["messages"], stream=True) as stream:
                        with pytest.raises(openai.APIError) as error:
                            for event in stream:
                                if event.choices and event.choices[0].delta.content:
                                    delivered.append(event.choices[0].delta.content)
                    assert error.value.code == "stream_incomplete"
                    assert delivered == ["partial text"]
                # One additional, deliberate SDK request; no transparent replay.
                expected_attempts += 1
    assert len(attempted) == expected_attempts, "gateway must not repeat a partial model call"


@pytest.mark.parametrize("protocol,stream,with_tools", [
    ("anthropic-messages", True, True), ("openai-responses", True, True),
    ("openai-responses", False, True), ("openai-chat-completions", True, True),
    ("openai-responses", False, False),
])
def test_gateway_tool_indices_and_completion(tmp_path, monkeypatch, protocol, stream, with_tools):
    import json
    import httpx
    from lamtools_core.llm import http_client
    from lamtools_core.llm.http_client import CoreHttpLLMClient, LLMConfig

    key = SundayApiKey(tmp_path / "key")
    calls = [("call_a", "lookup", '{"x":1}'), ("call_b", "search", '{"q":"Tokyo"}')]
    frames = []
    expected_finish = "tool_calls"
    if protocol == "anthropic-messages":
        frames.append({"type": "content_block_delta", "index": 0,
                       "delta": {"type": "text_delta", "text": "Working"}})
        for index, (id_, name, _) in zip((1, 3), calls):
            frames.append({"type": "content_block_start", "index": index,
                           "content_block": {"type": "tool_use", "id": id_, "name": name, "input": {}}})
        for pos in (slice(0, 5), slice(5, None)):
            for index, (_, _, args) in zip((1, 3), calls):
                frames.append({"type": "content_block_delta", "index": index,
                               "delta": {"type": "input_json_delta", "partial_json": args[pos]}})
        frames += [{"type": "message_delta", "delta": {"stop_reason": "tool_use"}}, {"type": "message_stop"}]
    elif protocol == "openai-responses":
        output = [{"type": "reasoning", "id":"rs1", "summary": []},
                  {"type": "function_call", "id": "fc1", "call_id": calls[0][0],
                   "name": calls[0][1], "arguments": calls[0][2]},
                  {"type": "message", "id": "msg1", "role": "assistant",
                   "content": [{"type": "output_text", "text": "Working"}]},
                  {"type": "function_call", "id": "fc2", "call_id": calls[1][0],
                   "name": calls[1][1], "arguments": calls[1][2]}]
        completed = {"status": "completed", "output": output}
        if not with_tools:
            completed["output"] = [output[0], output[2]]
            calls = []
            expected_finish = "stop"
        frames.append({"type": "response.output_text.delta", "output_index": 2, "delta": "Working"})
        for index in (1, 3):
            frames.append({"type": "response.output_item.added", "output_index": index,
                           "item": {**output[index], "arguments": ""}})
        for pos in (slice(0, 5), slice(5, None)):
            for index, (_, _, args) in zip((1, 3), calls):
                frames.append({"type": "response.function_call_arguments.delta", "output_index": index,
                               "item_id": output[index]["id"], "delta": args[pos]})
        frames.append({"type": "response.completed", "response": completed})
    else:
        # Native Chat indices are already dense; preserve non-success finishes even with tools.
        expected_finish = "length"
        frames = [{"choices": [{"index": 0, "delta": {"content": "Working"}}]}]
        for index, (id_, name, args) in enumerate(calls):
            frames.append({"choices": [{"index": 0, "delta": {"tool_calls": [
                {"index": index, "id": id_, "type": "function",
                 "function": {"name": name, "arguments": args}}]}}]})
        frames.append({"choices": [{"index": 0, "delta": {}, "finish_reason": "length"}]})

    attempted = []
    def upstream(request):
        attempted.append(request.method)
        if not stream:
            return httpx.Response(200, json=completed)
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"},
                              text="".join("data: " + json.dumps(f) + "\n\n" for f in frames))

    monkeypatch.setattr(http_client, "httpx_client_kwargs", lambda _: {
        "transport": httpx.MockTransport(upstream), "trust_env": False})
    monkeypatch.setattr(CoreHttpLLMClient, "_record_usage", lambda *_: None)
    owner = CoreHttpLLMClient(
        config=LLMConfig(provider_id="fixture", provider_name="Fixture", base_url="https://example.test",
                         provider_api_type="openai", model_record_id="record", api_key="fixture",
                         model_id="test", display_name="Test"),
        adapter_profile={"protocol": protocol}, thinking_enabled=False,
        thinking_budget=0, max_tokens=128, temperature=0.1)
    rows = [{"model_record_id": "record", "model_id": "test", "provider_id": "fixture",
             "display_name": "Test", "output_type": "text", "capability": "text"}]
    app = FastAPI()
    app.include_router(create_model_gateway(key=key, service=lambda: SimpleNamespace(
        catalog=lambda: {"models": rows}), client=owner))
    with TestClient(app) as http:
        res = http.post("/v1/chat/completions", headers={"Authorization": "Bearer " + key.read()},
                        json={"model": "record", "messages": [{"role": "user", "content": "fixture"}],
                              "stream": stream})
    assert res.status_code == 200, res.text
    if stream:
        assert res.text.endswith("data: [DONE]\n\n"), res.text
        chunks = [json.loads(line[6:]) for line in res.text.splitlines()
                  if line.startswith("data: ") and line != "data: [DONE]"]
        # Strict OpenAI consumer: a new call's index is its position in the tool array.
        assembled = []
        reasons = []
        for chunk in chunks:
            choice = chunk["choices"][0]
            if choice.get("finish_reason") is not None:
                reasons.append(choice["finish_reason"])
            for delta in choice["delta"].get("tool_calls", []):
                index = delta["index"]
                if index == len(assembled):
                    assembled.append([delta["id"], delta["function"]["name"], ""])
                assert 0 <= index < len(assembled), "provider block index is not a tool array position"
                assembled[index][2] += delta.get("function", {}).get("arguments", "")
        assert [tuple(call) for call in assembled] == calls
        assert reasons == [expected_finish]
    else:
        choice = res.json()["choices"][0]
        assert [(c["id"], c["function"]["name"], json.loads(c["function"]["arguments"]))
                for c in choice["message"].get("tool_calls", [])] == [(id_, name, json.loads(args)) for id_, name, args in calls]
        assert choice["finish_reason"] == expected_finish
    assert attempted == ["POST"]
