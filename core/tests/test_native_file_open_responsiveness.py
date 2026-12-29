from __future__ import annotations

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from lamtools_core.app.http_agent_app import create_core_agent_http_app


def _receive(ws, request_id):
    while True:
        message = ws.receive_json()
        if message.get("id") == request_id:
            return message


def test_open_attachment_and_artifact_do_not_block_core_loop(tmp_path, isolated_config_root, monkeypatch):
    workspace = tmp_path / "work"
    workspace.mkdir()
    artifact = workspace / "report.txt"
    artifact.write_text("report")
    calls = []

    def opener(path):
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            on_loop = False
        else:
            on_loop = True
        calls.append((path, on_loop))

    monkeypatch.setattr("lamtools_core.attachment.service.open_with_default_app", opener)
    monkeypatch.setattr("lamtools_core.attachment.open_with_default_app", opener)
    app = create_core_agent_http_app(core_db=tmp_path / "core.db", data_dir=tmp_path / "data", work_root=workspace)
    with TestClient(app) as client:
        uploaded = client.post("/api/core/sessions/open-demo/attachments", files={"file": ("notes.txt", b"notes", "text/plain")})
        assert uploaded.status_code == 200, uploaded.text
        item = uploaded.json()
        response = client.post(f"/api/core/attachments/{item['id']}/open")
        assert response.status_code == 200, response.text
        with client.websocket_connect("/api/core/app-server") as ws:
            ws.send_json({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "test"}}})
            assert _receive(ws, 1)["result"]["protocolVersion"] == "core.app_server.v1"
            ws.send_json({"id": 2, "method": "initialized", "params": {}})
            assert _receive(ws, 2)["result"]["ok"]
            ws.send_json({"id": 3, "method": "project.create", "params": {"name": "Work", "work_root": str(workspace)}})
            project_id = _receive(ws, 3)["result"]["project"]["id"]
            ws.send_json({"id": 4, "method": "artifact.open", "params": {"project_id": project_id, "path": "report.txt"}})
            assert _receive(ws, 4)["result"]["status"] == "opened"
    assert len(calls) == 2
    assert [on_loop for _, on_loop in calls] == [False, False]


def test_attachment_open_reports_os_failure(tmp_path, isolated_config_root, monkeypatch):
    def fail(path):
        raise OSError("No associated application")
    monkeypatch.setattr("lamtools_core.attachment.service.open_with_default_app", fail)
    app = create_core_agent_http_app(core_db=tmp_path / "core.db", data_dir=tmp_path / "data", work_root=tmp_path / "work")
    with TestClient(app, raise_server_exceptions=False) as client:
        uploaded = client.post("/api/core/sessions/open-demo/attachments", files={"file": ("notes.txt", b"notes", "text/plain")})
        assert uploaded.status_code == 200, uploaded.text
        item = uploaded.json()
        response = client.post(f"/api/core/attachments/{item['id']}/open")
        assert response.status_code == 400, response.text
        assert response.json()["detail"] == "No associated application"


def test_attachment_list_remains_available_while_application_opens(tmp_path, isolated_config_root, monkeypatch):
    entered = threading.Event()
    release = threading.Event()

    def slow_open(path):
        entered.set()
        if not release.wait(5):
            raise OSError("Test gate not released")

    monkeypatch.setattr("lamtools_core.attachment.service.open_with_default_app", slow_open)
    app = create_core_agent_http_app(core_db=tmp_path / "core.db", data_dir=tmp_path / "data", work_root=tmp_path / "work")
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=2) as executor:
        uploaded = client.post("/api/core/sessions/open-demo/attachments", files={"file": ("notes.txt", b"notes", "text/plain")})
        assert uploaded.status_code == 200, uploaded.text
        item = uploaded.json()
        opened = executor.submit(client.post, f"/api/core/attachments/{item['id']}/open")
        try:
            assert entered.wait(3)
            listing = executor.submit(client.get, "/api/core/sessions/open-demo/attachments")
            result = listing.result(timeout=2)
            assert result.status_code == 200
            assert [row["id"] for row in result.json()["attachments"]] == [item["id"]]
            assert not opened.done()
        finally:
            release.set()
        assert opened.result(timeout=3).status_code == 200
