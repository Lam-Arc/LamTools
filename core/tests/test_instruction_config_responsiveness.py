from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading

import pytest
from fastapi.testclient import TestClient

from lamtools_core.app.http_agent_app import create_core_agent_http_app


@pytest.mark.parametrize("operation, filename, params", [
    ("config.subagent.guide.get", "guide.md", {"scope": "project"}),
    ("config.subagent.guide.get", "guide.md", {}),
    ("config.subagent.settings.get", "settings.json", {"scope": "project"}),
    ("config.subagent.settings.get", "settings.json", {}),
    ("config.agents_md.get", "AGENTS.md", {}),
])
def test_config_read_does_not_block_other_requests(tmp_path, isolated_config_root, monkeypatch, operation, filename, params):
    root = tmp_path / "workspace"
    root.mkdir()
    subagent = root / ".lam" / "config" / "subagent"
    subagent.mkdir(parents=True)
    target = isolated_config_root / filename if filename == "AGENTS.md" else subagent / filename
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text('{"delegation_strategy":"low"}' if filename == "settings.json" else "Test instructions", encoding="utf-8")
    app = create_core_agent_http_app(core_db=tmp_path / "core.db", data_dir=tmp_path / "data", work_root=root)
    entered, release = threading.Event(), threading.Event()
    real_read = Path.read_text
    progressed = []

    def slow_read(path, *args, **kwargs):
        if path == target and not entered.is_set():
            entered.set()
            progressed.append(release.wait(3))
        return real_read(path, *args, **kwargs)

    with TestClient(app) as client:
        response = client.post("/api/core/projects", json={"name": "Workspace", "work_root": str(root)})
        assert response.status_code in (200, 201), response.text
        url = "/api/core/projects/" + response.json()["project"]["id"]

        def rpc():
            with client.websocket_connect("/api/core/app-server") as ws:
                ws.send_json({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "config-ui"}}})
                while ws.receive_json().get("id") != 1:
                    pass
                ws.send_json({"id": 2, "method": operation, "params": {"work_root": str(root), **params}})
                while True:
                    message = ws.receive_json()
                    if message.get("id") == 2:
                        return message

        with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as pool:
            patch.setattr(Path, "read_text", slow_read)
            pending = pool.submit(rpc)
            try:
                assert entered.wait(6), "did not reach real configuration read"
                independent = pool.submit(client.get, url)
                assert independent.result(timeout=2).status_code == 200
                assert not pending.done()
            finally:
                release.set()
            reply = pending.result(5)
        assert progressed == [True]
        assert "result" in reply, reply
        if filename == "settings.json":
            assert reply["result"]["effective_delegation_strategy"] == "low"
        elif filename == "AGENTS.md":
            assert reply["result"]["agents_md"]["content"] == "Test instructions"
        else:
            assert reply["result"]["content"] == "Test instructions"
