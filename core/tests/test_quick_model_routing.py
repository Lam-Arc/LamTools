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
