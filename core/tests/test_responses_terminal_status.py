"""Provider status must survive actual HTTP streaming and the public gateway."""
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from lamtools_core.app.sunday_api import SundayApiKey
from lamtools_core.app.sunday_model_gateway import create_model_gateway
from lamtools_core.event import CollectingEventSink
from lamtools_core.llm import http_client
from lamtools_core.llm.http_client import CoreHttpLLMClient, LLMConfig
from test_kernel import _make_kernel, _make_turn_input
from test_kernel_stream_eof import ResponseKit


def make_client(monkeypatch, status, reason=None, *, done=False):
    requests, recorded = [], []
    response = {"status": status, "output": [
        {"type":"message", "content":[{"type":"output_text", "text":"Partial"}]}
    ], "usage":{"input_tokens":12,"output_tokens":4,"total_tokens":16}}
    if reason:
        response["incomplete_details"] = {"reason":reason}
    if status == "failed":
        response["error"] = {"code":"server_error","message":"Provider fixture failed"}
    frames = [{"type":"response.output_text.delta","delta":"Partial"},
              {"type":"response." + status,"response":response}]
    def upstream(request):
        body = json.loads(request.content)
        requests.append(body.get("stream", False))
        if body.get("stream"):
            text = "".join("data: "+json.dumps(frame)+"\n\n" for frame in frames)
            return httpx.Response(200, headers={"content-type":"text/event-stream"},
                                  text=text + ("data: [DONE]\n\n" if done else ""))
        return httpx.Response(200, json=response)
    monkeypatch.setattr(http_client,"httpx_client_kwargs",lambda _: {
        "transport":httpx.MockTransport(upstream),"trust_env":False})
    monkeypatch.setattr(CoreHttpLLMClient,"_record_usage",lambda _,req,usage: recorded.append(usage))
    owner = CoreHttpLLMClient(config=LLMConfig(provider_id="fixture",provider_name="Fixture",
        provider_api_type="openai",base_url="https://fixture.test",api_key="fixture",
        model_record_id="record",model_id="fixture",display_name="Fixture"),
        adapter_profile={"protocol":"openai-responses"},thinking_enabled=False,
        thinking_budget=0,max_tokens=128,temperature=0)
    return owner, requests, recorded


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("status,reason,expected", [
    ("completed",None,"stop"),
    ("incomplete","max_output_tokens","length"),
    ("incomplete","content_filter","content_filter"),
    ("failed",None,None), ("cancelled",None,None),
    ("incomplete","unknown_fixture_reason",None),
])
def test_gateway_terminal_status(tmp_path, monkeypatch, stream, status, reason, expected):
    owner, requests, recorded = make_client(monkeypatch,status,reason,done=True)
    key = SundayApiKey(tmp_path/"key")
    records = [{"model_record_id":"record","model_id":"fixture","provider_id":"fixture",
                "display_name":"Fixture","output_type":"text","capability":"text"}]
    app = FastAPI()
    app.include_router(create_model_gateway(key=key,client=owner,
        service=lambda:SimpleNamespace(catalog=lambda:{"models":records})))
    with TestClient(app) as client:
        res = client.post("/v1/chat/completions",headers={"Authorization":"Bearer "+key.read()},
            json={"model":"record","messages":[{"role":"user","content":"test"}],
                  "stream":stream,"stream_options":{"include_usage":True}})
    assert requests == [stream]
    if not stream:
        if expected is None:
            assert res.status_code == 502
        else:
            assert res.status_code == 200
            assert res.json()["choices"][0]["finish_reason"] == expected
            assert res.json()["choices"][0]["message"]["content"] == "Partial"
            assert res.json()["usage"]["total_tokens"] == 16
    else:
        frames = [json.loads(line[6:]) for line in res.text.splitlines()
                  if line.startswith("data: ") and line != "data: [DONE]"]
        assert any(f.get("choices") and f["choices"][0]["delta"].get("content") == "Partial" for f in frames)
        finishes = [f["choices"][0]["finish_reason"] for f in frames if f.get("choices")
                    and f["choices"][0]["finish_reason"]]
        if expected is None:
            assert any("error" in f for f in frames)
            assert not finishes and "data: [DONE]" not in res.text
        else:
            assert finishes == [expected]
            assert res.text.endswith("data: [DONE]\n\n")
            assert [f["usage"]["total_tokens"] for f in frames if "usage" in f] == [16]
    assert len(recorded) == 1 and recorded[0].total_tokens == 16


@pytest.mark.asyncio
@pytest.mark.parametrize("done",[False,True])
async def test_core_kernel_preserves_incomplete_reason_and_usage(monkeypatch, done):
    owner, requests, recorded = make_client(monkeypatch,"incomplete","max_output_tokens",done=done)
    kit = ResponseKit()
    await _make_kernel(kit,llm_client=owner,event_sink=CollectingEventSink()).run(_make_turn_input())
    assert requests == [True]
    assert len(kit.parsed) == 1
    assert kit.parsed[0].content == "Partial"
    assert kit.parsed[0].finish_reason == "length"
    assert kit.parsed[0].usage.total_tokens == 16
