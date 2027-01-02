import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from lamtools_core.app.http_agent_app import create_core_agent_http_app
from lamtools_core.config.model_selection import SCENE_CHAT, remember_scene_model
from lamtools_core.direct.service import DirectCallService
from lamtools_core.llm import LLMStreamEvent
from lamtools_core.llm.http_client import CoreHttpLLMClient


def write_config(root, capability):
    for provider, model, external, display, mode in [
        ("p1", "chosen", "chosen", "Z selected", capability),
        ("p2", "other-record", "chosen", "A other", "multimodal"),
    ]:
        for directory, name, payload in [
            ("providers", provider, {"id": provider, "name": provider,
                "api_type": "openai", "base_url": "https://example.test/v1", "api_key": "fixture"}),
            ("models", model, {"id": model, "model_id": external, "display_name": display,
                "provider_id": provider, "provider": provider, "capability": mode}),
        ]:
            path = root / directory / (name + ".jsonc")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(payload), encoding="utf8")


@pytest.mark.parametrize("capability,image,expected", [
    ("multimodal", True, 200), ("text", False, 200), ("text", True, 422),
])
def test_ping_keeps_exact_selected_model(tmp_path, monkeypatch, isolated_config_root, capability, image, expected):
    write_config(isolated_config_root, capability)
    calls = []
    async def stream(self, request):
        calls.append((self.config.provider_id, request.model))
        yield LLMStreamEvent(kind="content_delta", content="fixture")
        yield LLMStreamEvent(kind="done")
    monkeypatch.setattr(CoreHttpLLMClient, "stream", stream)
    app = create_core_agent_http_app(model_id="chosen", core_db=tmp_path/"core.db",
        data_dir=tmp_path/"data", work_root=tmp_path/"workspace")
    with TestClient(app) as http:
        remember_scene_model(SCENE_CHAT, "chosen")
        before = http.get("/api/core/sessions").json()
        body = {"text": "test"}
        if image:
            body["image_url"] = "data:image/png;base64,AA=="
        response = http.post("/api/core/quick/ask", json=body)
        assert response.status_code == expected, response.text
        assert calls == ([("p1", "chosen")] if expected == 200 else [])
        if expected == 200:
            assert '"done": true' in response.text
        assert http.get("/api/core/sessions").json() == before


def test_ping_slow_catalog_does_not_stall_core(tmp_path, monkeypatch, isolated_config_root):
    write_config(isolated_config_root, "multimodal")
    async def stream(self, request):
        yield LLMStreamEvent(kind="content_delta", content="fixture")
        yield LLMStreamEvent(kind="done")
    monkeypatch.setattr(CoreHttpLLMClient, "stream", stream)
    app = create_core_agent_http_app(model_id="chosen", core_db=tmp_path/"core.db",
        data_dir=tmp_path/"data", work_root=tmp_path/"workspace")
    entered, release = threading.Event(), threading.Event()
    original = DirectCallService.catalog
    def slow(self, **kwargs):
        entered.set()
        assert release.wait(10)
        return original(self, **kwargs)
    with TestClient(app) as http, ThreadPoolExecutor(max_workers=2) as executor:
        remember_scene_model(SCENE_CHAT, "chosen")
        monkeypatch.setattr(DirectCallService, "catalog", slow)
        ask = executor.submit(http.post, "/api/core/quick/ask", json={"text": "test"})
        try:
            assert entered.wait(5)
            # A real second route on the same Core event loop must not wait
            # for the slow configuration scan to finish.
            status = executor.submit(http.get, "/api/core/sessions")
            assert status.result(timeout=2).status_code == 200
            assert not ask.done()
        finally:
            release.set()
        assert ask.result(timeout=10).status_code == 200


@pytest.mark.parametrize("change", ["disable", "missing-key"])
def test_ping_never_redirects_unavailable_selected_model(tmp_path, monkeypatch, isolated_config_root, change):
    write_config(isolated_config_root, "multimodal")
    calls = []
    async def stream(self, request):
        calls.append(self.config.provider_id)
        yield LLMStreamEvent(kind="done")
    monkeypatch.setattr(CoreHttpLLMClient, "stream", stream)
    app = create_core_agent_http_app(model_id="chosen", core_db=tmp_path/"core.db",
        data_dir=tmp_path/"data", work_root=tmp_path/"workspace")
    with TestClient(app) as http:
        remember_scene_model(SCENE_CHAT, "chosen")
        path = isolated_config_root / ("models/chosen.jsonc" if change == "disable" else "providers/p1.jsonc")
        config = json.loads(path.read_text(encoding="utf8"))
        config.update({"enabled": False} if change == "disable" else {"api_key": ""})
        path.write_text(json.dumps(config), encoding="utf8")
        response = http.post("/api/core/quick/ask", json={"text": "test", "image_url": "data:image/png;base64,AA=="})
        assert response.status_code == 422, response.text
        assert calls == []


@pytest.mark.parametrize("events,expected_text,expected_error", [
    ([LLMStreamEvent(kind="content_delta", content="partial"),
      LLMStreamEvent(kind="finish", finish_reason="length"),
      LLMStreamEvent(kind="done")], "partial", "输出长度"),
    ([LLMStreamEvent(kind="content_delta", content="partial", finish_reason="max_tokens"),
      LLMStreamEvent(kind="done", metadata={"finish_reason": "stop"})], "partial", "输出长度"),
    ([LLMStreamEvent(kind="content_delta", content="partial"),
      LLMStreamEvent(kind="done", metadata={"finish_reason": "length"})], "partial", "输出长度"),
    ([LLMStreamEvent(kind="refusal_delta", refusal="无法回答"),
      LLMStreamEvent(kind="finish", finish_reason="content_filter"),
      LLMStreamEvent(kind="done")], "无法回答", "内容限制"),
    ([LLMStreamEvent(kind="content_delta", content="partial"),
      LLMStreamEvent(kind="tool_call_delta"),
      LLMStreamEvent(kind="finish", finish_reason="stop")], "partial", "工具"),
    ([LLMStreamEvent(kind="content_delta", content="partial"),
      LLMStreamEvent(kind="finish", finish_reason="pause_turn")], "partial", "未正常结束"),
    ([LLMStreamEvent(kind="refusal_delta", refusal="无法回答"),
      LLMStreamEvent(kind="finish", finish_reason="stop")], "无法回答", ""),
    ([LLMStreamEvent(kind="content_delta", content="complete"),
      LLMStreamEvent(kind="finish", finish_reason="end_turn")], "complete", ""),
    ([LLMStreamEvent(kind="content_delta", content="complete"),
      LLMStreamEvent(kind="done")], "complete", ""),
    ([LLMStreamEvent(kind="content_delta", content="partial")], "partial", "提前结束"),
], ids=["length", "anthropic-length-delta", "done-metadata", "filtered-refusal",
        "unsolicited-tool", "pause-turn", "normal-refusal", "anthropic-stop",
        "legacy-done", "disconnect"])
def test_ping_distinguishes_terminal_state(tmp_path, monkeypatch, isolated_config_root,
                                          events, expected_text, expected_error):
    write_config(isolated_config_root, "text")
    closed = []

    async def stream(self, request):
        try:
            assert not request.tools
            for event in events:
                yield event
        finally:
            closed.append(True)

    monkeypatch.setattr(CoreHttpLLMClient, "stream", stream)
    app = create_core_agent_http_app(model_id="chosen", core_db=tmp_path/"core.db",
        data_dir=tmp_path/"data", work_root=tmp_path/"workspace")
    with TestClient(app) as http:
        remember_scene_model(SCENE_CHAT, "chosen")
        before = http.get("/api/core/sessions").json()
        response = http.post("/api/core/quick/ask", json={"text": "test"})
        assert response.status_code == 200
        records = [json.loads(line) for line in response.text.splitlines()]
        assert "".join(record.get("delta", "") for record in records) == expected_text
        if expected_error:
            assert expected_error in records[-1].get("error", "")
            assert not any(record.get("done") for record in records)
        else:
            assert records[-1] == {"done": True}
            assert not any(record.get("error") for record in records)
        assert closed == [True]
        assert http.get("/api/core/sessions").json() == before


@pytest.mark.parametrize("status,reason,expected", [
    ("incomplete", "max_output_tokens", "输出长度"),
    ("incomplete", "content_filter", "内容限制"),
    ("completed", None, ""),
])
def test_ping_responses_wire_terminal_status(monkeypatch, status, reason, expected):
    # Exercise the actual Core HTTP client and SSE normalizer with a mock
    # provider transport, then consume the same NDJSON route the UI uses.
    from fastapi import FastAPI
    from lamtools_core.app.quick_tools import quick_tool_router
    from test_responses_terminal_status import make_client

    owner, calls, recorded = make_client(monkeypatch, status, reason, done=True)
    records = [{"model_record_id": "record", "output_type": "text",
                "capability": "text", "has_api_key": True}]
    app = FastAPI()
    app.include_router(quick_tool_router(owner, lambda: records, lambda: "record"), prefix="/api/core")
    with TestClient(app) as http:
        response = http.post("/api/core/quick/ask", json={"text": "test"})
    assert response.status_code == 200
    frames = [json.loads(line) for line in response.text.splitlines()]
    assert frames[0] == {"delta": "Partial"}
    if expected:
        assert expected in frames[-1]["error"]
        assert not any(frame.get("done") for frame in frames)
    else:
        assert frames[-1] == {"done": True}
    assert calls == [True]
    assert len(recorded) == 1 and recorded[0].total_tokens == 16


def test_ping_followup_has_original_image_and_alternating_roles_without_saved_session(tmp_path, monkeypatch, isolated_config_root):
    write_config(isolated_config_root, "multimodal")
    calls = []
    async def stream(self, request):
        calls.append(request)
        yield LLMStreamEvent(kind="content_delta", content="follow-up")
        yield LLMStreamEvent(kind="done")
    monkeypatch.setattr(CoreHttpLLMClient, "stream", stream)
    app = create_core_agent_http_app(model_id="chosen", core_db=tmp_path/"core.db",
        data_dir=tmp_path/"data", work_root=tmp_path/"workspace")
    with TestClient(app) as http:
        remember_scene_model(SCENE_CHAT, "chosen")
        before = http.get("/api/core/sessions").json()
        body = {"text":"Why?", "image_url":"data:image/png;base64,AA==",
                "history":[{"question":"What is this?", "answer":"A table"}]}
        response = http.post("/api/core/quick/ask", json=body)
        assert response.status_code == 200, response.text
        assert len(calls) == 1
        messages = calls[0].messages
        assert [m.role for m in messages] == ["system", "user", "assistant", "user"]
        assert messages[1].content[0]["text"] == "What is this?"
        assert messages[1].content[1]["image_url"]["url"] == body["image_url"]
        assert messages[2].content == "A table" and messages[3].content == "Why?"
        assert http.get("/api/core/sessions").json() == before
        response = http.post("/api/core/quick/ask", json={**body, "history": [{"question":"a"*25000,"answer":"b"*25000}]})
        assert response.status_code == 422
        assert len(calls) == 1
