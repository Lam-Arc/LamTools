"""Both authentication layers must remain independent when Core LAN mode is enabled."""
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lamtools_core.app.api_access import CoreApiAccessPolicy
from lamtools_core.app.http_agent_app import create_core_agent_http_app

TOKEN = "fixture-core-token-" + "a" * 48


@pytest.mark.parametrize("lan", [False, True])
def test_sunday_auth_with_real_core_middleware(tmp_path, monkeypatch, isolated_config_root, lan):
    monkeypatch.setenv("SUNDAY_CAPABILITY_BASE_URL", "http://127.0.0.1:12345")
    for directory, data in [
        ("providers", {"id": "fixture", "name": "Fixture", "api_type": "openai",
                       "base_url": "https://example.test/v1", "api_key": "fixture"}),
        ("models", {"id": "fixture", "model_id": "external", "display_name": "Fixture",
                    "provider_id": "fixture", "provider": "fixture", "capability": "text"}),
    ]:
        path = isolated_config_root / directory / "fixture.jsonc"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf8")
    app = create_core_agent_http_app(model_id="fixture", core_db=tmp_path / "core.db",
        data_dir=tmp_path / "data", work_root=tmp_path / "work",
        access_policy=CoreApiAccessPolicy(allow_lan=lan, token=TOKEN if lan else ""))
    with TestClient(app) as client:
        key = app.state.sunday_api_key.read()
        assert key != TOKEN
        sunday = {"Authorization": "Bearer " + key}
        core = {"Authorization": "Bearer " + TOKEN}
        dual = {**core, "X-Sunday-API-Key": key}
        manifest = json.loads(Path(os.environ["SUNDAY_API_MANIFEST"]).read_text())
        for path in ("/api/sunday/v1/capabilities", "/v1/models"):
            assert client.get(path, headers={}).status_code == 401
            assert client.get(path, headers=core).status_code == 401
            assert client.get(path, headers=sunday).status_code == (401 if lan else 200)
            assert client.get(path, headers={"X-Sunday-API-Key": key}).status_code == (401 if lan else 200)
            assert client.get(path, headers=dual).status_code == 200
            assert client.get(path, headers={**core, "X-Sunday-API-Key": "invalid"}).status_code == 401
            assert client.get(path, headers=[*core.items(), ("X-Sunday-API-Key", key),
                ("X-Sunday-API-Key", key)]).status_code == 401
        actual = client.post("/api/sunday/v1/operations/config.models.list", headers=dual, json={})
        assert actual.status_code == 200, actual.text
        assert client.get("/api/core/sessions", headers=core).status_code == 200
        assert client.get("/api/core/sessions", headers=sunday).status_code == (401 if lan else 200)
        assert client.get("/api/core/sessions", headers={"X-Sunday-API-Key": key}).status_code == (401 if lan else 200)
        new = app.state.sunday_api_key.rotate()
        assert client.get("/api/sunday/v1/capabilities", headers=dual).status_code == 401
        assert client.get("/api/sunday/v1/capabilities", headers={**core, "X-Sunday-API-Key": new}).status_code == 200
        assert manifest["requires_core_bearer"] is lan
        assert TOKEN not in str(manifest) and key not in str(manifest)


def test_lan_authorized_shell_submits_real_delegation(tmp_path, monkeypatch, isolated_config_root):
    import socket
    import subprocess
    import sys
    import threading
    import time

    import uvicorn
    from lamtools_core.config.network import subprocess_env
    from lamtools_core.llm import LLMResponse, LLMStreamEvent
    from lamtools_core.llm.http_client import CoreHttpLLMClient

    monkeypatch.setenv("LAMTOOLS_CORE_API_TOKEN", TOKEN)
    monkeypatch.setenv("LAMTOOLS_MEMORY_DREAMING", "0")
    monkeypatch.setenv("LAMTOOLS_PROJECTS_ROOT", str(tmp_path / "projects"))
    (tmp_path / "projects").mkdir()
    for directory, data in [
        ("providers", {"id": "fixture", "name": "Fixture", "api_type": "openai",
                       "base_url": "http://127.0.0.1:1/v1", "api_key": "fixture"}),
        ("models", {"id": "fixture", "model_id": "external", "display_name": "Fixture",
                    "provider_id": "fixture", "provider": "fixture", "capability": "text"}),
    ]:
        path = isolated_config_root / directory / "fixture.jsonc"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf8")
    seen = threading.Event()

    async def stream(self, request):
        if "fixture delegated task" in str(request.messages):
            seen.set()
        yield LLMStreamEvent(kind="content_delta", content="fixture completed")
        yield LLMStreamEvent(kind="done")

    async def complete(self, request):
        return LLMResponse(content="fixture completed")

    monkeypatch.setattr(CoreHttpLLMClient, "stream", stream)
    monkeypatch.setattr(CoreHttpLLMClient, "complete", complete)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    monkeypatch.setenv("SUNDAY_CAPABILITY_BASE_URL", f"http://127.0.0.1:{sock.getsockname()[1]}")
    app = create_core_agent_http_app(model_id="fixture", core_db=tmp_path / "core.db",
        data_dir=tmp_path / "data", work_root=tmp_path / "work",
        access_policy=CoreApiAccessPolicy(allow_lan=True, token=TOKEN))
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
    worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    worker.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started and worker.is_alive() and time.monotonic() < deadline:
            time.sleep(.01)
        assert server.started
        script = r"""
import json, os, pathlib, urllib.request
manifest = json.loads(pathlib.Path(os.environ["SUNDAY_API_MANIFEST"]).read_text())
assert manifest["requires_core_bearer"] is True
key = pathlib.Path(manifest["key_file"]).read_text().strip()
headers = {"Authorization": "Bearer " + os.environ["LAMTOOLS_CORE_API_TOKEN"],
           "X-Sunday-API-Key": key, "Content-Type": "application/json"}
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
def call(operation, body):
    request = urllib.request.Request(manifest["capability_base_url"] + "/operations/" + operation,
                                    data=json.dumps(body).encode(), headers=headers)
    with opener.open(request, timeout=10) as response:
        return json.load(response)
home = call("conversation.protagonist", {})["thread_id"]
target = call("project.create", {"name": "Fixture", "work_root": str(pathlib.Path(os.environ["LAMTOOLS_PROJECTS_ROOT"]) / "n")})["session"]["id"]
receipt = call("conversation.submit", {"source_thread_id": home, "thread_id": target,
               "text": "fixture delegated task", "client_message_id": "dual-auth-delegation"})
assert receipt["turn_id"] and receipt["delegation_id"]
assert call("conversation.status", {"thread_id": target})["thread_id"] == target
print("delegation accepted")
"""
        env = subprocess_env()
        assert app.state.sunday_api_key.read() not in env.values()
        result = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True,
                                text=True, timeout=20)
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "delegation accepted"
        assert seen.wait(10), "real delegated turn never reached synthetic model"
    finally:
        server.should_exit = True
        worker.join(timeout=15)
        sock.close()
    assert not worker.is_alive()
