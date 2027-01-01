"""Memory browser reads must not block unrelated Core requests on slow disks."""

from concurrent.futures import ThreadPoolExecutor
import threading

import pytest
from fastapi.testclient import TestClient

from lamtools_core import mem as memory
from lamtools_core.app.http_agent_app import create_core_agent_http_app
from lamtools_core.mem import dreaming


@pytest.mark.parametrize("operation, target, attr", [
    ("memory.projects", memory, "has_content"),
    ("memory.read", memory, "read_memory"),
    ("memory.core.get", memory, "read_core_document"),
    ("memory.core.versions", memory, "list_core_versions"),
    ("memory.dream.status", dreaming, "dream_status"),
])
def test_memory_reads_allow_an_independent_core_request(
    tmp_path, monkeypatch, isolated_config_root, operation, target, attr
):
    root = tmp_path / "workspace"
    root.mkdir()
    empty = tmp_path / "empty"
    empty.mkdir()
    memory.write_memory("project", root, "note.md", "sample note")
    memory.write_core_document("project", root, "previous")
    memory.write_core_document("project", root, "current")
    params = {"scope": "project", "work_root": str(root), "path": "note.md",
              "projects": [{"id": "filled", "name": "Filled", "work_root": str(root)},
                           {"id": "empty", "name": "Empty", "work_root": str(empty)}]}
    app = create_core_agent_http_app(core_db=tmp_path / "core.db",
        data_dir=tmp_path / "data", work_root=root)
    entered, release = threading.Event(), threading.Event()
    progressed = []
    original = getattr(target, attr)

    def slow(*args, **kwargs):
        # Exercise the actual filesystem-backed operation (not app startup).
        if not entered.is_set():
            entered.set()
            progressed.append(release.wait(2))
        return original(*args, **kwargs)

    with TestClient(app) as client:
        project = client.post("/api/core/projects", json={"work_root": str(root), "name": "Workspace"})
        assert project.status_code in (200, 201), project.text
        project_url = "/api/core/projects/" + project.json()["project"]["id"]

        def rpc():
            with client.websocket_connect("/api/core/app-server") as ws:
                ws.send_json({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "memory-ui"}}})
                while ws.receive_json().get("id") != 1:
                    pass
                ws.send_json({"id": 2, "method": operation, "params": params})
                while True:
                    received = ws.receive_json()
                    if received.get("id") == 2:
                        return received

        with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as pool:
            patch.setattr(target, attr, slow)
            pending = pool.submit(rpc)
            try:
                assert entered.wait(5), "memory operation was not reached"
                response = client.get(project_url)
                assert response.status_code == 200, response.text
                assert not pending.done(), "slow memory request should still be waiting"
            finally:
                release.set()
            result = pending.result(5)
        assert progressed == [True], "memory disk read blocked an unrelated Core request"
        assert "result" in result, result
        payload = result["result"]
        if operation == "memory.projects":
            assert [p["id"] for p in payload["projects"]] == ["filled"]
            assert not (empty / ".lam").exists()
        elif operation == "memory.read":
            assert payload["content"] == "sample note" and "links" not in payload
        elif operation == "memory.core.get":
            assert payload["content"] == "current" and payload["versions"]
        elif operation == "memory.core.versions":
            assert len(payload["versions"]) == 1
        else:
            assert payload["project"]["last_dream_at"] == ""
