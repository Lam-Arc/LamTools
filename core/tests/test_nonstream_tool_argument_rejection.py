"""Real Core HTTP fallback must retain invalid-argument evidence for the kernel."""

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from types import SimpleNamespace

from lamtools_core.app.sunday_api import SundayApiKey
from lamtools_core.app.sunday_model_gateway import create_model_gateway
from lamtools_core.event import CollectingEventSink
from lamtools_core.kernel import KernelTurn
from lamtools_core.llm import http_client
from lamtools_core.llm.http_client import CoreHttpLLMClient, LLMConfig
from lamtools_core.tool import ToolCall
from test_kernel import MockRuntimeKit, MockKitStep, _make_kernel, _make_turn_input


def _fixture(monkeypatch, arguments):
    requests = []
    def upstream(request):
        import json
        body = json.loads(request.content)
        requests.append(body.get("stream", False))
        if len(requests) > 2 and body.get("stream"):
            return httpx.Response(200, headers={"Content-Type":"text/event-stream"},
                text='data: {"choices":[{"index":0,"delta":{"content":"done"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n')
        if body.get("stream"):
            # A provider with no streamed payload exercises the genuine
            # non-streaming fallback through the kernel, not a mock LLM.
            return httpx.Response(200, headers={"Content-Type":"text/event-stream"},
                                  text="data: [DONE]\n\n")
        return httpx.Response(200, json={"choices":[{"index":0,
            "message":{"role":"assistant","tool_calls":[{"id":"call-fixture","type":"function",
                "function":{"name":"probe","arguments":arguments}}]},
            "finish_reason":"tool_calls"}]})
    monkeypatch.setattr(http_client, "httpx_client_kwargs", lambda _: {
        "transport": httpx.MockTransport(upstream), "trust_env": False})
    monkeypatch.setattr(CoreHttpLLMClient, "_record_usage", lambda *_: None)
    return CoreHttpLLMClient(config=LLMConfig(provider_id="fixture", provider_name="Fixture",
        base_url="https://example.test", provider_api_type="openai", model_record_id="record",
        api_key="fixture", model_id="test", display_name="Test"),
        adapter_profile={"protocol":"openai-chat-completions"}, thinking_enabled=False,
        thinking_budget=0, max_tokens=128, temperature=0.1), requests


@pytest.mark.asyncio
@pytest.mark.parametrize("arguments,expected", [
    ('{"path":', None), ('["unexpected"]', None), ([], None),
    ('{}', {}), ({"path":"fixture"}, {"path":"fixture"}),
])
async def test_http_fallback_does_not_execute_invalid_arguments(monkeypatch, arguments, expected):
    owner, requests = _fixture(monkeypatch, arguments)

    class ResponseDrivenKit(MockRuntimeKit):
        def __init__(self):
            super().__init__([MockKitStep(reply="", decision="done")])
            self.executed = []

        async def parse_model_output(self, state, response):
            self._step_index += 1
            return KernelTurn(reply=response.content, tool_calls=[ToolCall(id=c.id, name=c.name, arguments=c.arguments)
                                          for c in response.tool_calls])

        async def execute_tool(self, state, call):
            self.executed.append(call.arguments)
            return await super().execute_tool(state, call)

    kit = ResponseDrivenKit()
    sink = CollectingEventSink()
    kernel = _make_kernel(kit, llm_client=owner, event_sink=sink)
    await kernel.run(_make_turn_input())
    assert requests == [True, False, True]
    if expected is None:
        assert kit.executed == []
        failures = [e.payload for e in sink.events if e.name == "runtime.tool.finished"
                    and e.payload.get("status") == "failed"]
        assert len(failures) == 1
        assert "incomplete or invalid JSON" in failures[0]["error"]
    else:
        assert kit.executed == [expected]


@pytest.mark.parametrize("arguments", ['{"path":', '["unexpected"]', []])
def test_gateway_does_not_replace_invalid_arguments_with_empty_object(tmp_path, monkeypatch, arguments):
    import json
    owner, requests = _fixture(monkeypatch, arguments)
    key = SundayApiKey(tmp_path/"key")
    records = [{"model_record_id":"record","model_id":"test","display_name":"Test",
                "provider_id":"fixture","output_type":"text","capability":"text"}]
    app = FastAPI()
    app.include_router(create_model_gateway(key=key, client=owner,
        service=lambda: SimpleNamespace(catalog=lambda: {"models": records})))
    with TestClient(app) as http:
        res = http.post("/v1/chat/completions", headers={"Authorization":"Bearer "+key.read()},
                        json={"model":"record","messages":[{"role":"user","content":"test"}]})
    assert res.status_code == 200, res.text
    choice = res.json()["choices"][0]
    assert choice["message"]["tool_calls"][0]["function"]["arguments"] == (
        arguments if isinstance(arguments, str) else json.dumps(arguments))
    assert requests == [False]
