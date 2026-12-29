"""A transport EOF is not permission to execute a partially generated call."""
import json

import httpx
import pytest

from lamtools_core.event import CollectingEventSink
from lamtools_core.kernel import KernelTurn
from lamtools_core.llm import http_client
from lamtools_core.llm.http_client import CoreHttpLLMClient, LLMConfig
from lamtools_core.tool import ToolCall
from test_kernel import MockRuntimeKit, MockKitStep, _make_kernel, _make_turn_input


class ResponseKit(MockRuntimeKit):
    def __init__(self):
        super().__init__([MockKitStep(reply="", decision="done")])
        self.executed = []
        self.parsed = []

    async def parse_model_output(self, state, response):
        self.parsed.append(response)
        self._step_index += 1
        return KernelTurn(reply=response.content, tool_calls=[
            ToolCall(id=c.id, name=c.name, arguments=c.arguments)
            for c in response.tool_calls
        ])

    async def execute_tool(self, state, call):
        self.executed.append(call.id)
        return await super().execute_tool(state, call)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["text", "tool", "tool-with-usage", "tool-finish-eof", "text-finish-eof", "tool-done", "text-done"])
async def test_http_eof_completion_boundary(monkeypatch, kind):
    tool = kind.startswith("tool")
    complete = kind.endswith("finish-eof") or kind.endswith("-done")
    delta = {"tool_calls": [{"index": 0, "id": "call-1", "type": "function",
        "function": {"name": "read_file", "arguments": '{"path":"fixture.txt"}'}}]} if tool else {"content": "Partial answer"}
    frames = [{"choices": [{"delta": delta, "finish_reason": None}]}]
    if kind.endswith("finish-eof"):
        frames.append({"choices": [{"delta": {}, "finish_reason": "tool_calls" if tool else "stop"}]})
    if kind == "tool-with-usage" or complete:
        frames.append({"choices": [], "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16}})
    requests = []
    def upstream(request):
        requests.append(json.loads(request.content))
        if len(requests) > 1:
            return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"Final"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n')
        return httpx.Response(200, headers={"content-type":"text/event-stream"},
            text="".join("data: " + json.dumps(frame) + "\n\n" for frame in frames)
                + ("data: [DONE]\n\n" if kind.endswith("-done") else ""))
    monkeypatch.setattr(http_client, "httpx_client_kwargs", lambda _: {"transport": httpx.MockTransport(upstream), "trust_env": False})
    monkeypatch.setattr(CoreHttpLLMClient, "_record_usage", lambda *args: None)
    llm = CoreHttpLLMClient(
        config=LLMConfig(provider_name="Fixture", provider_id="fixture", provider_api_type="openai",
            base_url="https://fixture.test/v1", api_key="fixture", model_record_id="fixture", model_id="fixture", display_name="Fixture"),
        adapter_profile={"protocol":"openai-chat-completions"}, thinking_enabled=False, thinking_budget=0, max_tokens=128, temperature=0)
    sink = CollectingEventSink()
    kit = ResponseKit()
    kernel = _make_kernel(kit, llm_client=llm, event_sink=sink)
    result = await kernel.run(_make_turn_input())
    if complete:
        assert kit.parsed
        assert kit.parsed[0].usage.total_tokens == 16
        assert kit.executed == (["call-1"] if tool else [])
    else:
        assert not kit.parsed and not kit.executed
        assert result.decision == "failed"
        assert "completion" in result.error.lower()
        assert len(requests) == 1
        assert not [event for event in sink.events if event.name == "runtime.reply_delta" and "done" in event.tags]
