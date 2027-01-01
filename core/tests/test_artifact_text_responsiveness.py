from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lamtools_core.app.http_agent_app import create_core_agent_http_app


def receive(ws, request_id):
    while True:
        message = ws.receive_json()
        if message.get("id") == request_id:
            return message


def initialize(ws):
    ws.send_json({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "test"}}})
    assert receive(ws, 1)["result"]["protocolVersion"] == "core.app_server.v1"
    ws.send_json({"id": 2, "method": "initialized", "params": {}})
    assert receive(ws, 2)["result"]["ok"]


def project(ws, workspace, request_id=3):
    ws.send_json({"id": request_id, "method": "project.create", "params": {
        "name": workspace.name, "work_root": str(workspace),
    }})
    return receive(ws, request_id)["result"]["project"]["id"]


def upload(client, project_id, workspace, content):
    response = client.post(f"/api/core/projects/{project_id}/artifacts", files={
        "file": ("preview.html", content, "text/html"),
    })
    assert response.status_code == 200, response.text
    artifact = response.json()
    return artifact, (workspace / artifact["path"].removeprefix("workspace://")).resolve()


def request_text(ws, project_id, artifact_id, request_id):
    ws.send_json({"id": request_id, "method": "artifact.text", "params": {
        "project_id": project_id, "artifact_id": artifact_id,
    }})


@pytest.mark.parametrize("operation", ["slow_read", "grow_during_read"])
def test_artifact_text_preview_remains_bounded_and_responsive(tmp_path, isolated_config_root, monkeypatch, operation):
    workspace = tmp_path / "work"
    workspace.mkdir()
    app = create_core_agent_http_app(core_db=tmp_path / "core.db", data_dir=tmp_path / "data", work_root=workspace)
    entered, release = threading.Event(), threading.Event()
    payload = b"<p>Preview</p>\r\n"
    with TestClient(app) as client, client.websocket_connect("/api/core/app-server") as ws:
        initialize(ws)
        project_id = project(ws, workspace)
        artifact, target = upload(client, project_id, workspace, payload)
        other = project(ws, tmp_path / "independent", 4)
        real_open = Path.open

        def observed_open(path, *args, **kwargs):
            if path == target and not entered.is_set():
                entered.set()
                if operation == "slow_read":
                    assert release.wait(5)
                else:
                    # Existing content grows after the preview has checked st_size.
                    with real_open(path, "wb") as output:
                        output.write(b"A" * 400_001)
            return real_open(path, *args, **kwargs)

        monkeypatch.setattr(Path, "open", observed_open)
        request_text(ws, project_id, artifact["artifact_id"], 5)
        try:
            assert entered.wait(4), "must enter the real preview file read"
            if operation == "slow_read":
                with ThreadPoolExecutor(max_workers=1) as executor:
                    pending = executor.submit(client.get, f"/api/core/projects/{other}")
                    try:
                        response = pending.result(timeout=2)
                        assert response.status_code == 200, response.text
                    finally:
                        release.set()
            reply = receive(ws, 5)
            if operation == "slow_read":
                assert reply["result"]["text"] == "<p>Preview</p>\n"
            else:
                assert "error" in reply, "preview returned more than its documented byte limit"
                assert "Not previewable" in str(reply["error"])
        finally:
            release.set()


def test_artifact_text_preview_preserves_bounds_scope_and_encoding(tmp_path, isolated_config_root):
    workspace = tmp_path / "work"
    workspace.mkdir()
    app = create_core_agent_http_app(core_db=tmp_path / "core.db", data_dir=tmp_path / "data", work_root=workspace)
    payload = b"a\r\nb\rc\xff"
    with TestClient(app) as client, client.websocket_connect("/api/core/app-server") as ws:
        initialize(ws)
        project_id = project(ws, workspace)
        other = project(ws, tmp_path / "independent", 4)
        item, target = upload(client, project_id, workspace, payload)
        request_text(ws, project_id, item["artifact_id"], 5)
        reply = receive(ws, 5)
        assert reply["result"]["text"] == "a\nb\nc\ufffd"
        assert reply["result"]["path"] == item["path"]
        request_text(ws, other, item["artifact_id"], 6)
        assert "error" in receive(ws, 6)
        target.write_bytes(b"X" * 400_000)
        request_text(ws, project_id, item["artifact_id"], 7)
        assert len(receive(ws, 7)["result"]["text"]) == 400_000
        target.write_bytes(b"X" * 400_001)
        request_text(ws, project_id, item["artifact_id"], 8)
        assert "error" in receive(ws, 8)
        target.unlink()
        request_text(ws, project_id, item["artifact_id"], 9)
        assert "error" in receive(ws, 9)