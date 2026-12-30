import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from lamtools_core.app.http_agent_app import create_core_agent_http_app
from lamtools_core.direct.service import DirectCallService
from lamtools_core.llm import LLMResponse
from lamtools_core.llm.http_client import CoreHttpLLMClient


@pytest.mark.parametrize("route", ["models", "chat", "direct-catalog"])
def test_sunday_api_slow_catalog_does_not_block_other_core_requests(
    tmp_path, monkeypatch, isolated_config_root, route
):
    for directory, data in [
        ("providers", {"id": "fixture", "name": "Fixture", "api_type": "openai",
                       "base_url": "https://example.test/v1", "api_key": "fixture"}),
        ("models", {"id": "fixture", "model_id": "external", "display_name": "Fixture",
                    "provider_id": "fixture", "provider": "fixture", "capability": "text"}),
    ]:
        path = isolated_config_root / directory / "fixture.jsonc"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf8")

    calls = []
    async def complete(self, request):
        calls.append(request.model)
        return LLMResponse(content="fixture response")
    monkeypatch.setattr(CoreHttpLLMClient, "complete", complete)
    app = create_core_agent_http_app(model_id="fixture", core_db=tmp_path/"core.db",
        data_dir=tmp_path/"data", work_root=tmp_path/"workspace")
    entered, release = threading.Event(), threading.Event()
    original = DirectCallService.catalog
    def slow(self, **kwargs):
        entered.set()
        assert release.wait(10)
        return original(self, **kwargs)

    with TestClient(app) as http, ThreadPoolExecutor(max_workers=2) as executor:
        auth = {"Authorization": "Bearer " + app.state.sunday_api_key.read()}
        monkeypatch.setattr(DirectCallService, "catalog", slow)
        if route == "models":
            pending = executor.submit(http.get, "/v1/models", headers=auth)
        elif route == "chat":
            pending = executor.submit(http.post, "/v1/chat/completions", headers=auth,
                json={"model": "fixture", "messages": [{"role": "user", "content": "test"}]})
        else:
            pending = executor.submit(http.post, "/api/sunday/v1/operations/direct.catalog",
                                      headers=auth, json={})
        try:
            assert entered.wait(5), "catalog route was not reached"
            status = executor.submit(http.get, "/api/core/sessions")
            assert status.result(timeout=2).status_code == 200
            assert not pending.done()
        finally:
            release.set()
        response = pending.result(timeout=10)
        assert response.status_code == 200, response.text
        if route == "chat":
            assert response.json()["choices"][0]["message"]["content"] == "fixture response"
            assert calls == ["external"]
        else:
            assert "fixture" in response.text
            assert not calls

