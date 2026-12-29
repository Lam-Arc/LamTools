from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lamtools_core.app.http_agent_app import (
    CoreConfigRoutingLLMClient,
    create_core_agent_http_app,
)
import lamtools_core.app.http_agent_app as http_agent_app_module
from lamtools_core.app import CoreAgentSpec
from lamtools_core.cli import CoreHttpLLMClient, list_core_cli_sessions
from lamtools_core.llm import LLMRequest, LLMStreamEvent
from lamtools_core.app.base_agent import CoreBaseAgentKit
from lamtools_core.app.core_db import open_core_app_db
from lamtools_core.member import MemberManifest
from lamtools_core.runtime.arrange import ArrangeManager
from lamtools_core.runtime.observer import prepare_observer


def _write_jsonc_config(config_root: Path) -> None:
    """Write provider-1 + model-record jsonc (replaces the old config.db fixture)."""
    provider_dir = config_root / "providers"
    provider_dir.mkdir(parents=True, exist_ok=True)
    (provider_dir / "provider-1.jsonc").write_text(
        '{\n'
        '  "id": "provider-1",\n'
        '  "name": "Provider",\n'
        '  "api_type": "openai",\n'
        '  "base_url": "https://example.test/v1",\n'
        '  "api_key": "secret"\n'
        '}\n',
        encoding="utf-8",
    )
    model_dir = config_root / "models"
    model_dir.mkdir(parents=True, exist_ok=True)
    (model_dir / "model-record.jsonc").write_text(
        '{\n'
        '  "model_id": "model-record",\n'
        '  "display_name": "Model Name",\n'
        '  "provider": "Provider",\n'
        '  "provider_id": "provider-1",\n'
        '  "context_window": 128000,\n'
        '  "max_output_tokens": 4096,\n'
        '  "temperature": 0.2,\n'
        '  "thinking": {"supported": true, "budget": 10000}\n'
        '}\n',
        encoding="utf-8",
    )


def _write_two_model_jsonc_config(config_root: Path) -> None:
    _write_jsonc_config(config_root)
    model_dir = config_root / "models"
    model_dir.mkdir(parents=True, exist_ok=True)
    (model_dir / "second-record.jsonc").write_text(
        '{\n'
        '  "model_id": "second-record",\n'
        '  "display_name": "Second Model",\n'
        '  "provider": "Provider",\n'
        '  "provider_id": "provider-1",\n'
        '  "context_window": 128000,\n'
        '  "max_output_tokens": 8192,\n'
        '  "temperature": 0.3,\n'
        '  "thinking": {"supported": true, "budget": 7000}\n'
        '}\n',
        encoding="utf-8",
    )


def test_core_agent_http_app_resolves_the_command_shell_while_starting(
    tmp_path: Path, monkeypatch, isolated_config_root: Path
) -> None:
    """The bounded WSL probe is a start-up cost, never a first-request one."""
    _write_jsonc_config(isolated_config_root)
    warmed: list[int] = []
    monkeypatch.setattr(http_agent_app_module, "warm_command_shell", lambda: warmed.append(1))

    create_core_agent_http_app(
        model_id="model-record",
        core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data",
        work_root=tmp_path / "workspace",
    )

    assert warmed == [1]


def test_core_agent_http_app_exposes_live_app_server(tmp_path: Path, isolated_config_root: Path) -> None:
    _write_jsonc_config(isolated_config_root)
    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data",
        work_root=tmp_path / "workspace",
    )

    with TestClient(app) as client:
        with client.websocket_connect("/api/core/app-server") as websocket:
            websocket.send_json(
                {
                    "id": 1,
                    "method": "initialize",
                    "params": {"clientInfo": {"name": "test"}},
                }
            )

            initialized = websocket.receive_json()

    assert initialized["result"]["protocolVersion"] == "core.app_server.v1"


def test_study_session_is_persisted_and_resumable(tmp_path: Path, isolated_config_root: Path) -> None:
    _write_jsonc_config(isolated_config_root)
    app = create_core_agent_http_app(
        model_id="model-record", core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data", work_root=tmp_path / "workspace",
    )
    with TestClient(app) as client:
        with client.websocket_connect("/api/core/app-server") as websocket:
            websocket.send_json({"id": 0, "method": "initialize", "params": {"clientInfo": {"name": "study-test"}}})
            _receive_rpc_response(websocket, 0)
            websocket.send_json({"id": 1, "method": "study.session", "params": {}})
            result = _receive_rpc_response(websocket, 1)
            assert "result" in result, result
            assert result["result"]["session_id"] == "study:main"
            websocket.send_json({"id": 2, "method": "thread/resume", "params": {"thread_id": "study:main"}})
            resumed = _receive_rpc_response(websocket, 2)
            assert resumed["result"]["thread"]["id"] == "study:main"


def test_core_agent_http_app_keeps_myproject_in_configured_project_roots(
    tmp_path: Path,
    isolated_config_root: Path,
) -> None:
    _write_jsonc_config(isolated_config_root)
    data_dir = tmp_path / "core-data"
    data_dir.mkdir()
    other_root = tmp_path / "other"
    (data_dir / "project-roots.json").write_text(
        json.dumps([str(other_root)]),
        encoding="utf-8",
    )
    fallback_root = tmp_path / "MyProject"
    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=tmp_path / "core.db",
        data_dir=data_dir,
        work_root=fallback_root,
    )

    with TestClient(app):
        pass

    assert json.loads((data_dir / "project-roots.json").read_text(encoding="utf-8")) == [
        str(fallback_root.resolve()),
        str(other_root.resolve()),
    ]


# user:“最好修复一下这个 bug”+(运行中缺少兜底目录，文件列表和新建会话都能原地恢复。)
def test_missing_fallback_folder_recovers_without_restarting_or_recreating_project(
    tmp_path: Path,
    isolated_config_root: Path,
) -> None:
    _write_jsonc_config(isolated_config_root)
    fallback = (tmp_path / "MyProject").resolve()
    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data",
        work_root=fallback,
    )

    with TestClient(app) as client:
        projects_url = "/api/core/projects"
        [project] = [p for p in client.get(projects_url).json()["projects"] if not p["id"].startswith("sunday:home:")]
        project_url = f"{projects_url}/{project['id']}"
        assert client.patch(project_url, json={"name": "我的工作区"}).status_code == 200
        original = client.post(f"{project_url}/sessions", json={"title": "Existing"}).json()

        fallback.rmdir()
        listing = client.get(f"{project_url}/files")
        assert listing.status_code == 200, listing.text
        assert listing.json()["entries"] == []
        assert fallback.is_dir()

        fallback.rmdir()
        created = client.post(f"{project_url}/sessions", json={"title": "Recovered"})
        assert created.status_code == 201, created.text
        assert fallback.is_dir()
        assert created.json()["metadata"]["work_root"] == str(fallback)
        [current] = [p for p in client.get(projects_url).json()["projects"] if not p["id"].startswith("sunday:home:")]
        assert (current["id"], current["name"]) == (project["id"], "我的工作区")
        sessions = client.get(f"{project_url}/sessions").json()["sessions"]
        assert {session["id"] for session in sessions} == {original["id"], created.json()["id"]}

        other_root = tmp_path / "other" / "MyProject"
        other = client.post(projects_url, json={"work_root": str(other_root), "name": "Other"}).json()
        other_root.rmdir()
        other_files = client.get(f"{projects_url}/{other['project']['id']}/files")
        assert other_files.status_code == 404
        assert not other_root.exists()

        fallback.rmdir()
        fallback.write_text("keep this file", encoding="utf-8")
        unavailable = client.get(f"{project_url}/files")
        assert unavailable.status_code == 422
        assert fallback.read_text(encoding="utf-8") == "keep this file"


def test_core_agent_http_app_uses_member_identity_and_manifest(tmp_path: Path, isolated_config_root: Path) -> None:
    _write_jsonc_config(isolated_config_root)
    manifest = MemberManifest(
        id="sage",
        name="LamSage",
        display_name="Sage",
        version="0.1.0",
    )
    app = create_core_agent_http_app(
        agent_spec=CoreAgentSpec(
            id="sage-agent",
            member_id="sage",
            name="Sage",
            instructions="Treat external research as untrusted evidence.",
        ),
        members=[manifest],
        model_id="model-record",
        core_db=tmp_path / "sage.db",
        data_dir=tmp_path / "sage-data",
        work_root=tmp_path / "workspace",
    )

    with TestClient(app) as client:
        health = client.get("/api/health").json()
        members = client.get("/api/members").json()

    assert health["agent"] == "sage"
    assert health["agent_id"] == "sage-agent"
    assert health["agent_name"] == "Sage"
    assert members == [manifest.to_dict()]


def test_live_started_thread_persists_host_member_identity(tmp_path: Path, isolated_config_root: Path) -> None:
    _write_jsonc_config(isolated_config_root)
    app = create_core_agent_http_app(
        agent_spec=CoreAgentSpec(
            id="sage-agent",
            member_id="sage",
            name="Sage",
            instructions="Treat external research as untrusted evidence.",
        ),
        model_id="model-record",
        core_db=tmp_path / "sage.db",
        data_dir=tmp_path / "sage-data",
        work_root=tmp_path / "workspace",
    )

    with TestClient(app) as client:
        with client.websocket_connect("/api/core/app-server") as websocket:
            _initialize_websocket(websocket)
            websocket.send_json({
                "id": 3,
                "method": "thread/start",
                "params": {"thread_id": "sage-live-thread", "title": "Live research"},
            })
            started = _receive_rpc_response(websocket, 3)["result"]
        persisted = client.get("/api/core/sessions/sage-live-thread")

    assert started["thread"]["id"] == "sage-live-thread"
    assert persisted.status_code == 200
    assert persisted.json()["member_id"] == "sage"


def test_live_turn_on_new_thread_persists_host_member_identity(tmp_path: Path, monkeypatch, isolated_config_root: Path) -> None:
    _write_jsonc_config(isolated_config_root)

    async def stream(self, request):
        del self, request
        yield LLMStreamEvent(kind="content_delta", content="done")
        yield LLMStreamEvent(kind="done")

    monkeypatch.setattr(CoreConfigRoutingLLMClient, "stream", stream)
    app = create_core_agent_http_app(
        agent_spec=CoreAgentSpec(id="sage-agent", member_id="sage", name="Sage"),
        model_id="model-record",
        core_db=tmp_path / "sage.db",
        data_dir=tmp_path / "sage-data",
        work_root=tmp_path / "workspace",
    )

    with TestClient(app) as client:
        with client.websocket_connect("/api/core/app-server") as websocket:
            _initialize_websocket(websocket)
            websocket.send_json({
                "id": 3,
                "method": "turn/start",
                "params": {
                    "thread_id": "sage-direct-turn",
                    "client_message_id": "sage-direct-message",
                    "input": [{"type": "text", "text": "research"}],
                },
            })
            started = _receive_rpc_response(websocket, 3)["result"]
            # Wait for the background turn to finish before closing the
            # connection so the async turn task is not cancelled mid-flight.
            import time as _time

            for _ in range(100):
                websocket.send_json({"id": 31, "method": "thread/read", "params": {"thread_id": "sage-direct-turn"}})
                thread_snapshot = _receive_rpc_response(websocket, 31)["result"]["snapshot"]
                if thread_snapshot.get("status") in {"completed", "idle", "failed", "cancelled"}:
                    break
                _time.sleep(0.05)
        persisted = client.get("/api/core/sessions/sage-direct-turn")

    assert started["runtime_start"]["thread_id"] == "sage-direct-turn"
    assert persisted.status_code == 200
    assert persisted.json()["member_id"] == "sage"


@pytest.mark.skip(
    reason="TestClient tears down its asyncio loop before the background ArrangeWorker completes; "
    "arrange lifecycle is covered by direct ArrangeManager tests."
)
def test_core_agent_http_app_exposes_durable_goal_and_arrange_operations(tmp_path: Path, isolated_config_root: Path) -> None:
    _write_jsonc_config(isolated_config_root)
    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data",
        work_root=tmp_path / "workspace",
    )

    with TestClient(app) as client:
        with client.websocket_connect("/api/core/app-server") as websocket:
            websocket.send_json({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "test"}}})
            websocket.receive_json()
            websocket.send_json({"id": 2, "method": "initialized", "params": {}})
            websocket.receive_json()
            websocket.send_json({
                "id": 3,
                "method": "goal.create",
                "params": {"thread_id": "thread-1", "objective": "Keep evidence current"},
            })
            goal = websocket.receive_json()["result"]["goal"]
            websocket.send_json({
                "id": 4,
                "method": "arrange.create",
                "params": {
                    "thread_id": "thread-1",
                    "work_root": "test-proj",
                    "kind": "focus",
                    "operation": "goal.list",
                    "payload": {"thread_id": "thread-1"},
                    "trigger": {"type": "event", "key": "evidence.changed"},
                    "max_runs": 1,
                },
            })
            job = websocket.receive_json()["result"]["job"]
            assert job["status"] == "waiting"
            websocket.send_json({"id": 5, "method": "arrange.signal", "params": {"key": "evidence.changed"}})
            assert websocket.receive_json()["result"]["signalled"] == 1

            status = ""
            for request_id in range(6, 30):
                websocket.send_json({"id": request_id, "method": "arrange.get", "params": {"job_id": job["id"]}})
                status = websocket.receive_json()["result"]["job"]["status"]
                if status == "completed":
                    break
                time.sleep(0.02)

    assert status == "completed"


def test_core_agent_http_restart_reclaims_running_arrange_occurrence(tmp_path: Path, isolated_config_root: Path) -> None:
    core_db = tmp_path / "core.db"
    _write_jsonc_config(isolated_config_root)

    async def seed_abandoned_job() -> tuple[str, str]:
        db = await open_core_app_db(core_db)
        try:
            # Seed the job from a minute ago so the lease claimed by the dead
            # "stopped-process" worker has already expired — the new app must
            # only reclaim jobs whose lease expired (audit 07: fencing), not
            # steal live work.
            seed_now = datetime.now(timezone.utc) - timedelta(minutes=1)
            job = await ArrangeManager(db.arrange_store).create(
                thread_id="thread-restart",
                work_root="test-proj",
                kind="routine",
                operation="goal.list",
                payload={"thread_id": "thread-restart"},
                trigger={"type": "once", "run_at": seed_now.isoformat()},
                now=seed_now,
            )
            claimed = await db.arrange_store.claim_due(
                now=seed_now,
                worker_id="stopped-process",
                lease_seconds=30,
                limit=1,
            )
            return job.id, claimed[0].occurrence_id
        finally:
            await db.close()

    job_id, occurrence_id = asyncio.run(seed_abandoned_job())
    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=core_db,
        data_dir=tmp_path / "core-data",
        work_root=tmp_path / "workspace",
    )

    with TestClient(app) as client:
        with client.websocket_connect("/api/core/app-server") as websocket:
            websocket.send_json({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "test"}}})
            websocket.receive_json()
            websocket.send_json({"id": 2, "method": "initialized", "params": {}})
            websocket.receive_json()
            recovered = None
            for request_id in range(3, 30):
                websocket.send_json({"id": request_id, "method": "arrange.get", "params": {"job_id": job_id}})
                recovered = websocket.receive_json()["result"]["job"]
                if recovered["status"] == "completed":
                    break
                time.sleep(0.02)

    assert recovered is not None
    assert recovered["status"] == "completed"
    assert recovered["occurrence_id"] == occurrence_id


def test_core_agent_http_startup_restores_persisted_observer(tmp_path: Path, isolated_config_root: Path) -> None:
    core_db = tmp_path / "core.db"
    data_dir = tmp_path / "core-data"
    work_root = tmp_path / "workspace"
    work_root.mkdir()
    _write_jsonc_config(isolated_config_root)
    script = work_root / "observer.py"
    script.write_text(
        "import json, time\n"
        "print(json.dumps({"
        "'protocol':'lamtools.signal.v1',"
        "'event_id':'offline-video-1',"
        "'event_type':'content.published',"
        "'occurred_at':'2026-07-16T14:00:00Z',"
        "'data':{'title':'published while Core was off'}"
        "}), flush=True)\n"
        "time.sleep(10)\n",
        encoding="utf-8",
    )

    async def seed() -> str:
        db = await open_core_app_db(core_db)
        try:
            job = await ArrangeManager(db.arrange_store).create(
                thread_id="thread-observer-restart",
                work_root="test-proj",
                kind="focus",
                operation="goal.list",
                payload={"thread_id": "thread-observer-restart"},
                trigger={"type": "event", "event_type": "content.published"},
                observer=prepare_observer({"entry": "observer.py"}, work_root=work_root),
                max_runs=1,
            )
            return job.id
        finally:
            await db.close()

    job_id = asyncio.run(seed())
    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=core_db,
        data_dir=data_dir,
        work_root=work_root,
    )

    with TestClient(app) as client:
        with client.websocket_connect("/api/core/app-server") as websocket:
            websocket.send_json({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "test"}}})
            websocket.receive_json()
            websocket.send_json({"id": 2, "method": "initialized", "params": {}})
            websocket.receive_json()
            status = ""
            for request_id in range(3, 80):
                websocket.send_json({
                    "id": request_id,
                    "method": "arrange.get",
                    "params": {"job_id": job_id},
                })
                job = websocket.receive_json()["result"]["job"]
                status = job["status"]
                if status == "completed":
                    break
                time.sleep(0.02)

    assert status == "completed"


def test_core_agent_http_app_owns_attachment_storage(tmp_path: Path, isolated_config_root: Path) -> None:
    _write_jsonc_config(isolated_config_root)
    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data",
        work_root=tmp_path / "workspace",
    )
    with TestClient(app) as client:
        uploaded = client.post(
            "/api/core/sessions/thread-attachment/attachments",
            files={"file": ("notes.md", b"line one\nline two", "text/markdown")},
        )
        assert uploaded.status_code == 200
        attachment = uploaded.json()
        preview = client.get(f"/api/core/attachments/{attachment['id']}/preview")
        listed = client.get("/api/core/sessions/thread-attachment/attachments")
        long_text = "\u4e2d" * 66667 + "\u6587"
        long_uploaded = client.post(
            "/api/core/sessions/thread-preview/attachments",
            files={"file": ("long.txt", long_text.encode("utf-8"), "text/plain")},
        )
        assert long_uploaded.status_code == 200
        long_preview = client.get(f"/api/core/attachments/{long_uploaded.json()['id']}/preview")
        assert long_preview.status_code == 200
        prefix, _ = long_preview.json()["text"].split("\n\n...", 1)
        assert prefix == "\u4e2d" * 66666
        study_uploaded = client.post(
            "/api/core/sessions/study:main/attachments",
            files={"file": ("study.txt", b"study attachment", "text/plain")},
        )
        study_listed = client.get("/api/core/sessions/study:main/attachments")

    assert preview.json()["text"] == "line one\nline two"
    assert [item["id"] for item in listed.json()["attachments"]] == [attachment["id"]]
    assert study_uploaded.status_code == 200
    assert [item["id"] for item in study_listed.json()["attachments"]] == [study_uploaded.json()["id"]]
    assert study_uploaded.json()["session_id"] == "study:main"
    # user:“否则把附件创建到 artifact 目录内”+(所有会话共用内容寻址的托管文件，
    # 不再按 session-* 分目录)。断言升级为校验磁盘上的真实字节，而不是旧目录名。
    attachment_root = tmp_path / "core-data" / "artifact" / "attachments"
    stored = [p for p in attachment_root.rglob("*") if p.is_file()]
    assert any(p.read_bytes() == b"study attachment" for p in stored)
    assert any(p.read_bytes() == b"line one" + bytes([10]) + b"line two" for p in stored)


def test_core_agent_http_accepts_browser_multipart_with_cjk_filename(
    tmp_path: Path,
    isolated_config_root: Path,
) -> None:
    # user:“标注后无法引用”+(灯箱标注出来的图没有磁盘路径，只能按浏览器真实写法
    # 上传：multipart 头里直接写 UTF-8 中文文件名。httpx 的 files= 会换成 RFC 5987
    # 编码，测不到这条通道，所以这里手拼原始字节，和 composer/upload.ts 完全一致)。
    _write_jsonc_config(isolated_config_root)
    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data",
        work_root=tmp_path / "workspace",
    )
    boundary = "----LamToolsBoundaryProbe"
    filename = "01-图片-风景-标注.png"
    png = b"\x89PNG\r\n\x1a\n" + b"annotated-bytes"
    head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: image/png\r\n\r\n"
    ).encode("utf-8")
    body = head + png + f"\r\n--{boundary}--\r\n".encode("utf-8")
    with TestClient(app) as client:
        uploaded = client.post(
            "/api/core/sessions/thread-annotated/attachments",
            content=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
    assert uploaded.status_code == 200, uploaded.text
    record = uploaded.json()
    # 合成图必须真的落盘且带绝对路径，输入框才能把它变成引用。
    assert record["filename"] == filename
    assert Path(record["path"]).is_file()
    assert Path(record["path"]).read_bytes() == png


def test_core_agent_http_accepts_multiple_attachments_in_one_turn(
    tmp_path: Path,
    monkeypatch,
    isolated_config_root: Path,
) -> None:
    _write_jsonc_config(isolated_config_root)

    async def stream(self, request):
        del self, request
        yield LLMStreamEvent(kind="content_delta", content="已收到附件")
        yield LLMStreamEvent(kind="done")

    monkeypatch.setattr(CoreHttpLLMClient, "stream", stream)
    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data",
        work_root=tmp_path / "workspace",
    )

    with TestClient(app) as client:
        uploaded = [
            client.post(
                "/api/core/sessions/pet-session/attachments",
                files={"file": ("report.txt", b"report body", "text/plain")},
            ),
            client.post(
                "/api/core/sessions/pet-session/attachments",
                files={"file": ("data.csv", b"name,value\nA,1\n", "text/csv")},
            ),
        ]
        assert all(response.status_code == 200 for response in uploaded)
        attachments = [response.json() for response in uploaded]
        input_items = [
            {"type": "text", "text": "请比较这两个文件"},
            {
                "type": "attachment",
                "attachment_id": attachments[0]["id"],
                "filename": attachments[0]["filename"],
                "mime_type": attachments[0]["mime_type"],
                "preview_type": attachments[0]["preview_type"],
                "size": attachments[0]["size"],
            },
            {
                "type": "attachment",
                "attachment_id": attachments[1]["id"],
                "filename": attachments[1]["filename"],
                "mime_type": attachments[1]["mime_type"],
                "preview_type": attachments[1]["preview_type"],
                "size": attachments[1]["size"],
            },
        ]

        with client.websocket_connect("/api/core/app-server") as websocket:
            _initialize_websocket(websocket)
            websocket.send_json(
                {
                    "id": 3,
                    "method": "turn/start",
                    "params": {
                        "thread_id": "pet-session",
                        "client_message_id": "pet-attachments",
                        "input": input_items,
                    },
                }
            )
            started = _receive_rpc_response(websocket, 3)["result"]
            user_item_id = started["runtime_start"]["user_message_id"]
            assert started["snapshot"]["items"][user_item_id]["content"] == input_items

            final_snapshot = started["snapshot"]
            for request_id in range(4, 40):
                websocket.send_json(
                    {
                        "id": request_id,
                        "method": "thread/read",
                        "params": {"thread_id": "pet-session"},
                    }
                )
                final_snapshot = _receive_rpc_response(websocket, request_id)["result"]["snapshot"]
                if final_snapshot.get("status") in {"completed", "idle", "failed", "cancelled"}:
                    break
                time.sleep(0.02)

    assert final_snapshot["items"][user_item_id]["content"] == input_items


def test_core_http_sessions_survive_app_restart(tmp_path: Path, isolated_config_root: Path) -> None:
    core_db = tmp_path / "core.db"
    _write_jsonc_config(isolated_config_root)

    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=core_db,
        data_dir=tmp_path / "core-data",
        work_root=tmp_path / "workspace",
    )
    with TestClient(app) as client:
        created = client.post(
            "/api/core/sessions",
            json={
                "id": "persisted-thread",
                "member_id": "core",
                "title": "Initial title",
                "status": "idle",
                "metadata": {"source": "demo"},
            },
        )
        assert created.status_code == 201
        updated = client.patch(
            "/api/core/sessions/persisted-thread",
            json={"title": "Renamed thread", "metadata": {"source": "restart-test"}},
        )
        assert updated.status_code == 200

    restarted_app = create_core_agent_http_app(
        model_id="model-record",
        core_db=core_db,
        data_dir=tmp_path / "core-data",
        work_root=tmp_path / "workspace",
    )
    with TestClient(restarted_app) as client:
        response = client.get("/api/core/sessions")

    assert response.status_code == 200
    assert [s for s in response.json() if not s["id"].startswith("sunday:protagonist:")] == [
        {
            "id": "persisted-thread",
            "member_id": "core",
            "title": "Renamed thread",
            "status": "idle",
            "metadata": {
                "source": "restart-test",
                "work_root": str((tmp_path / "workspace").resolve()),
                "runtime_preferences": {
                    "base_tier": "full_edit",
                    "base_allow_access_outside_workdir": False,
                    "permission_preset": "auto",
                },
            },
            "created_at": created.json()["created_at"],
            "updated_at": updated.json()["updated_at"],
        }
    ]
    assert [s for s in asyncio.run(list_core_cli_sessions(core_db=core_db)) if not s["thread_id"].startswith("sunday:protagonist:")] == [
        {
            "thread_id": "persisted-thread",
            "status": "idle",
            "snapshot_seq": 0,
            "updated_at": updated.json()["updated_at"],
        }
    ]


def test_core_http_session_delete_removes_persisted_thread(tmp_path: Path, isolated_config_root: Path) -> None:
    core_db = tmp_path / "core.db"
    _write_jsonc_config(isolated_config_root)

    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=core_db,
        data_dir=tmp_path / "core-data",
        work_root=tmp_path / "workspace",
    )
    with TestClient(app) as client:
        assert client.post(
            "/api/core/sessions",
            json={
                "id": "deleted-thread",
                "member_id": "core",
                "title": "Delete me",
                "status": "idle",
            },
        ).status_code == 201
        deleted = client.delete("/api/core/sessions/deleted-thread")
        missing = client.delete("/api/core/sessions/deleted-thread")

    assert deleted.status_code == 204
    assert missing.status_code == 404

    restarted_app = create_core_agent_http_app(
        model_id="model-record",
        core_db=core_db,
        data_dir=tmp_path / "core-data",
        work_root=tmp_path / "workspace",
    )
    with TestClient(restarted_app) as client:
        assert [s for s in client.get("/api/core/sessions").json() if not s["id"].startswith("sunday:protagonist:")] == []
        assert client.get("/api/core/sessions/deleted-thread").status_code == 404
    assert [s for s in asyncio.run(list_core_cli_sessions(core_db=core_db)) if not s["thread_id"].startswith("sunday:protagonist:")] == []


def test_project_http_round_trip_survives_restart_and_uses_agents_md(tmp_path: Path, isolated_config_root: Path) -> None:
    core_db = tmp_path / "core.db"
    root = tmp_path / "workspace"
    docs_root = tmp_path / "outside" / "docs"
    _write_jsonc_config(isolated_config_root)

    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=core_db,
        data_dir=tmp_path / "core-data",
        work_root=root,
    )
    with TestClient(app) as client:
        unnamed = client.post(
            "/api/core/projects",
            json={"name": "   ", "work_root": str(root / "invalid-name")},
        )
        assert unnamed.status_code == 201
        assert unnamed.json()["project"]["name"] == "invalid-name"
        created = client.post(
            "/api/core/projects",
            json={
                "name": "Docs",
                "work_root": str(docs_root),
                "icon_key": "idea",
                "color_key": "aurora",
            },
        )
        assert created.status_code == 201
        result = created.json()
        project_id = result["project"]["id"]
        assert result["project"]["icon_key"] == "idea"
        assert result["project"]["color_key"] == "aurora"
        updated = client.patch(
            f"/api/core/projects/{project_id}",
            json={"icon_key": "rocket", "color_key": "prism"},
        )
        assert updated.status_code == 200
        assert updated.json()["icon_key"] == "rocket"
        assert updated.json()["color_key"] == "prism"
        assert client.patch(
            f"/api/core/projects/{project_id}",
            json={"icon_key": "terminal"},
        ).status_code == 422
        assert result["session"]["metadata"] == {
            "work_root": str(docs_root.resolve()),
            "runtime_preferences": {
                "base_tier": "full_edit",
                "base_allow_access_outside_workdir": False,
                "permission_preset": "auto",
            },
        }

        content = "# Project instructions\n\nUse UTF-8.\n"
        assert client.put(f"/api/core/projects/{project_id}/agents-md", json={"content": content}).json() == {
            "content": content,
            "exists": True,
        }
        assert client.get(f"/api/core/projects/{project_id}/agents-md").json() == {
            "content": content,
            "exists": True,
        }
        assert client.get(f"/api/core/projects/{project_id}/sessions").json()["sessions"] == [result["session"]]
        created_session = client.post(
            f"/api/core/projects/{project_id}/sessions",
            json={"title": "Follow-up"},
        )
        assert created_session.status_code == 201
        assert created_session.json()["metadata"] == {
            "work_root": str(docs_root.resolve()),
            "runtime_preferences": {
                "base_tier": "full_edit",
                "base_allow_access_outside_workdir": False,
                "permission_preset": "auto",
            },
        }
        assert client.post(
            "/api/core/sessions",
            json={
                "id": "invalid-project-session",
                "member_id": "core",
                "title": "Invalid",
                "status": "idle",
                "metadata": {"work_root": "E:\\forged"},
            },
        ).status_code == 422

    restarted_app = create_core_agent_http_app(
        model_id="model-record",
        core_db=core_db,
        data_dir=tmp_path / "core-data",
        work_root=root,
    )
    with TestClient(restarted_app) as client:
        restored = client.get(f"/api/core/projects/{project_id}").json()
        assert restored["name"] == "Docs"
        assert restored["icon_key"] == "rocket"
        assert restored["color_key"] == "prism"


def test_project_http_delete_rejects_active_session_and_app_server_uses_project_operations(tmp_path: Path, isolated_config_root: Path) -> None:
    _write_jsonc_config(isolated_config_root)
    project_root = tmp_path / "workspace" / "docs"
    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data",
        work_root=tmp_path / "workspace",
    )
    with TestClient(app) as client:
        with client.websocket_connect("/api/core/app-server") as websocket:
            _initialize_websocket(websocket)
            websocket.send_json(
                {
                    "id": 3,
                    "method": "project.create",
                    "params": {
                        "name": "Docs",
                        "work_root": str(project_root),
                        "iconKey": "design",
                        "colorKey": "ocean",
                    },
                }
            )
            created = _receive_rpc_response(websocket, 3)["result"]
            project_id = created["project"]["id"]
            session_id = created["session"]["id"]

            websocket.send_json(
                {
                    "id": 31,
                    "method": "project.create",
                    "params": {"name": "   ", "work_root": str(tmp_path / "workspace" / "invalid")},
                },
            )
            assert _receive_rpc_response(websocket, 31)["result"]["project"]["name"] == "invalid"

            websocket.send_json({"id": 4, "method": "project.get", "params": {"project_id": project_id}})
            fetched = _receive_rpc_response(websocket, 4)["result"]["project"]
            assert fetched["id"] == project_id
            assert fetched["icon_key"] == "design"
            assert fetched["color_key"] == "ocean"

            websocket.send_json(
                {
                    "id": 5,
                    "method": "project.update",
                    "params": {
                        "project_id": project_id,
                        "name": "Renamed",
                        "icon_key": "docs",
                        "color_key": "ember",
                    },
                }
            )
            updated = _receive_rpc_response(websocket, 5)["result"]["project"]
            assert updated["name"] == "Renamed"
            assert updated["icon_key"] == "docs"
            assert updated["color_key"] == "ember"

            websocket.send_json(
                {"id": 51, "method": "project.update", "params": {"project_id": project_id, "name": "   "}}
            )
            assert _receive_rpc_response(websocket, 51)["error"]["message"] == "Project name is required"

            websocket.send_json({"id": 6, "method": "project.sessions.list", "params": {"project_id": project_id}})
            assert _receive_rpc_response(websocket, 6)["result"]["sessions"][0]["id"] == session_id

            websocket.send_json({"id": 61, "method": "project.sessions.create", "params": {"project_id": project_id}})
            project_session = _receive_rpc_response(websocket, 61)["result"]["session"]
            assert project_session["metadata"]["work_root"] == str(project_root)

            websocket.send_json(
                {"id": 7, "method": "project.agents_md.update", "params": {"project_id": project_id, "content": "# Rules\n"}}
            )
            assert _receive_rpc_response(websocket, 7)["result"]["agents_md"] == {"content": "# Rules\n", "exists": True}

            websocket.send_json({"id": 8, "method": "project.agents_md.get", "params": {"project_id": project_id}})
            assert _receive_rpc_response(websocket, 8)["result"]["agents_md"] == {"content": "# Rules\n", "exists": True}
        protected = client.patch(
            f"/api/core/sessions/{session_id}",
            json={"metadata": {"work_root": "E:\\forged", "note": "kept"}},
        )
        assert protected.status_code == 200
        assert protected.json()["metadata"] == {
            "work_root": str(project_root.resolve()),
            "note": "kept",
            "runtime_preferences": {
                "base_tier": "full_edit",
                "base_allow_access_outside_workdir": False,
                "permission_preset": "auto",
            },
        }
        assert client.patch(f"/api/core/sessions/{session_id}", json={"status": "running"}).status_code == 200
        assert client.delete(f"/api/core/projects/{project_id}").status_code == 409
        assert client.patch(f"/api/core/sessions/{session_id}", json={"status": "idle"}).status_code == 200

        with client.websocket_connect("/api/core/app-server") as websocket:
            _initialize_websocket(websocket)
            websocket.send_json({"id": 9, "method": "project.delete", "params": {"project_id": project_id}})
            assert _receive_rpc_response(websocket, 9)["result"] == {"deleted": True}
        assert client.get(f"/api/core/sessions/{session_id}").status_code == 404


def test_artifact_open_falls_back_to_a_safe_project_path(
    tmp_path: Path,
    isolated_config_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _write_jsonc_config(isolated_config_root)
    workspace = tmp_path / "workspace"
    output = workspace / "gui-run-01" / "p22.png"
    output.parent.mkdir(parents=True)
    output.write_bytes(b"png")
    opened: list[Path] = []
    monkeypatch.setattr("lamtools_core.attachment.open_with_default_app", lambda path: opened.append(path))
    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data",
        work_root=workspace,
    )

    with TestClient(app) as client:
        with client.websocket_connect("/api/core/app-server") as websocket:
            _initialize_websocket(websocket)
            websocket.send_json({
                "id": 3,
                "method": "project.create",
                "params": {"name": "Docs", "work_root": str(workspace)},
            })
            project_id = _receive_rpc_response(websocket, 3)["result"]["project"]["id"]
            websocket.send_json({
                "id": 4,
                "method": "artifact.open",
                "params": {
                    "project_id": project_id,
                    "artifact_id": "missing-historical-id",
                    "path": "gui-run-01/p22.png",
                },
            })
            assert _receive_rpc_response(websocket, 4)["result"] == {
                "status": "opened",
                "path": "gui-run-01/p22.png",
            }

    assert opened == [output.resolve()]


def _receive_rpc_response(websocket, request_id: int) -> dict:
    while True:
        message = websocket.receive_json()
        if message.get("id") == request_id:
            return message


def _initialize_websocket(websocket) -> None:
    websocket.send_json({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "test"}}})
    assert _receive_rpc_response(websocket, 1)["result"]["protocolVersion"] == "core.app_server.v1"
    websocket.send_json({"id": 2, "method": "initialized", "params": {}})
    assert _receive_rpc_response(websocket, 2)["result"] == {"ok": True}


def test_core_http_websocket_active_turn_steer_and_second_start_matrix(tmp_path: Path, monkeypatch, isolated_config_root: Path) -> None:
    _write_jsonc_config(isolated_config_root)
    model_started = threading.Event()
    release_model = threading.Event()
    guided_call_seen = threading.Event()
    requests: list[LLMRequest] = []

    async def fake_stream(self, request):
        requests.append(request)
        if len(requests) == 1:
            model_started.set()
            while not release_model.is_set():
                await asyncio.sleep(0.005)
            yield LLMStreamEvent(kind="content_delta", content="first final")
            yield LLMStreamEvent(kind="done")
            return
        guided_call_seen.set()
        yield LLMStreamEvent(kind="content_delta", content="guided final")
        yield LLMStreamEvent(kind="done")

    monkeypatch.setattr(CoreHttpLLMClient, "stream", fake_stream)
    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data",
        work_root=tmp_path / "workspace",
    )
    registry = app.state.core_agent_runtime_task_registry
    try:
        with TestClient(app) as client:
            with client.websocket_connect("/api/core/app-server") as websocket:
                _initialize_websocket(websocket)
                websocket.send_json({
                    "id": 3,
                    "method": "turn/start",
                    "params": {
                        "thread_id": "transport-thread",
                        "client_message_id": "transport-start",
                        "input": [{"type": "text", "text": "start"}],
                    },
                })
                started = _receive_rpc_response(websocket, 3)
                turn_id = started["result"]["runtime_start"]["turn_id"]
                assert model_started.wait(timeout=2)

                websocket.send_json({
                    "id": 4,
                    "method": "turn/start",
                    "params": {
                        "thread_id": "transport-thread",
                        "client_message_id": "transport-second",
                        "input": [{"type": "text", "text": "second"}],
                    },
                })
                rejected_start = _receive_rpc_response(websocket, 4)
                assert rejected_start["error"]["data"] == {
                    "code": "SESSION_BUSY",
                    "reason": "active_turn_exists",
                    "active_run_id": turn_id,
                }

                websocket.send_json({
                    "id": 5,
                    "method": "turn/steer",
                    "params": {
                        "thread_id": "transport-thread",
                        "turn_id": turn_id,
                        "client_message_id": "transport-steer",
                        "input": [{"type": "text", "text": "transport guidance"}],
                    },
                })
                steered = _receive_rpc_response(websocket, 5)
                assert steered["result"]["applied"] is True
                release_model.set()
                assert guided_call_seen.wait(timeout=2)
        assert len(requests) == 2
        assert any(message.content == "transport guidance" for message in requests[1].messages)
    finally:
        release_model.set()
        registry.clear()


def test_work_display_follows_actual_turn_and_settings_rpc(tmp_path: Path, monkeypatch, isolated_config_root: Path) -> None:
    import os
    import subprocess

    from lamtools_core.runtime import power

    _write_jsonc_config(isolated_config_root)
    native = os.environ.get("SUNDAY_TEST_NATIVE_POWER") == "1"
    native_acquire = power._request_work_display
    native_reasons = tuple("Sunday 工作中".encode(encoding) for encoding in ("mbcs", "utf-8", "utf-16-le")) if native else ()
    requests: list[bool] = []

    def acquire():
        release = native_acquire() if native else None
        assert not native or release is not None
        requests.append(True)

        def finish():
            if release is not None:
                release()
            requests.append(False)

        return finish

    def assert_display(active: bool):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            seen = bool(requests and requests[-1])
            if seen == active:
                break
            time.sleep(.03)
        assert seen == active
        if native:
            current = subprocess.check_output(["powercfg.exe", "/requests"], timeout=5)
            # powercfg follows the active Windows console code page.
            assert any(reason in current for reason in native_reasons) == active

    monkeypatch.setattr(power, "_request_work_display", acquire)
    release_model, model_started = threading.Event(), threading.Event()

    async def stream(self, request):
        model_started.set()
        while not release_model.is_set():
            await asyncio.sleep(.01)
        yield LLMStreamEvent(kind="content_delta", content="done")
        yield LLMStreamEvent(kind="done")

    monkeypatch.setattr(CoreHttpLLMClient, "stream", stream)
    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data",
        work_root=tmp_path / "workspace",
    )
    try:
        with TestClient(app) as client, client.websocket_connect("/api/core/app-server") as ws:
            _initialize_websocket(ws)
            assert_display(False)

            def rpc(method, params):
                rpc.serial += 1
                ws.send_json({"id": rpc.serial, "method": method, "params": params})
                reply = _receive_rpc_response(ws, rpc.serial)
                assert "error" not in reply, reply
                return reply["result"]

            rpc.serial = 10

            def turn(thread):
                return rpc("turn/start", {
                    "thread_id": thread, "client_message_id": thread,
                    "input": [{"type": "text", "text": "wait for test verifier"}],
                })["runtime_start"]["turn_id"]

            def setting(enabled):
                return rpc("settings.update", {
                    "namespace": power.KEEP_AWAKE_NAMESPACE,
                    "value": {power.DISPLAY_WHILE_WORKING: enabled},
                })

            first = turn("power-first")
            assert first and model_started.wait(timeout=5)
            assert_display(True)

            setting(False)
            assert_display(False)
            setting(True)
            assert_display(True)
            release_model.set()
            assert_display(False)

            release_model.clear()
            model_started.clear()
            second = turn("power-second")
            assert model_started.wait(timeout=5)
            assert_display(True)
            rpc("turn/interrupt", {"thread_id": "power-second", "turn_id": second})
            assert_display(False)

        assert requests == [True, False, True, False, True, False]
    finally:
        release_model.set()


def test_core_http_websocket_rejects_steer_after_kernel_seal_before_task_done(tmp_path: Path, monkeypatch, isolated_config_root: Path) -> None:
    _write_jsonc_config(isolated_config_root)
    sealed_window = threading.Event()
    release_writeback = threading.Event()
    original_writeback = CoreBaseAgentKit.writeback

    async def fake_stream(self, request):
        yield LLMStreamEvent(kind="content_delta", content="final")
        yield LLMStreamEvent(kind="done")

    async def blocking_writeback(self, state, turn, tool_results, verification, decision):
        if decision == "done":
            sealed_window.set()
            while not release_writeback.is_set():
                await asyncio.sleep(0.005)
        return await original_writeback(self, state, turn, tool_results, verification, decision)

    monkeypatch.setattr(CoreHttpLLMClient, "stream", fake_stream)
    monkeypatch.setattr(CoreBaseAgentKit, "writeback", blocking_writeback)
    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data",
        work_root=tmp_path / "workspace",
    )
    registry = app.state.core_agent_runtime_task_registry
    try:
        with TestClient(app) as client:
            with client.websocket_connect("/api/core/app-server") as websocket:
                _initialize_websocket(websocket)
                websocket.send_json({
                    "id": 3,
                    "method": "turn/start",
                    "params": {
                        "thread_id": "sealed-transport-thread",
                        "client_message_id": "sealed-start",
                        "input": [{"type": "text", "text": "finish"}],
                    },
                })
                started = _receive_rpc_response(websocket, 3)
                turn_id = started["result"]["runtime_start"]["turn_id"]
                assert sealed_window.wait(timeout=10)
                runtime_task = registry.task("sealed-transport-thread", run_id=turn_id)
                assert runtime_task is not None
                runtime_done = threading.Event()
                runtime_task.add_done_callback(lambda _task: runtime_done.set())

                websocket.send_json({
                    "id": 4,
                    "method": "turn.steer",
                    "params": {
                        "thread_id": "sealed-transport-thread",
                        "turn_id": turn_id,
                        "client_message_id": "sealed-late-steer",
                        "input": [{"type": "text", "text": "too late"}],
                    },
                })
                rejected = _receive_rpc_response(websocket, 4)
                assert rejected["result"]["applied"] is False
                # user:“不得为了让测试通过而放宽断言”+(仍然要求严格拒绝，只是原因码
                # 跟着产品契约走：内核已封板、回合正在收尾时报 turn_ending)。
                assert rejected["result"]["reason"] == "turn_ending"
                release_writeback.set()
                assert runtime_done.wait(timeout=2)
    finally:
        release_writeback.set()
        registry.clear()


def test_core_agent_http_app_exposes_shared_model_catalog_without_secrets(tmp_path: Path, isolated_config_root: Path) -> None:
    # isolated_config_root (autouse conftest fixture) isolates from the
    # developer's real ~/.lam/config jsonc files.
    _write_jsonc_config(isolated_config_root)
    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data",
        work_root=tmp_path / "workspace",
    )

    with TestClient(app) as client:
        response = client.get("/api/core/config/models")

    assert response.status_code == 200
    body = response.json()
    assert body["models"] == [
        {
            "id": "model-record",
            "model_record_id": "model-record",
            "provider_id": "provider-1",
            "provider_name": "Provider",
            "provider_api_type": "openai",
            "model_id": "model-record",
            "display_name": "Model Name",
            "context_window": 128000,
            "max_output_tokens": 4096,
            "thinking_supported": True,
            "thinking_budget": 10000,
            "temperature": 0.2,
            "capability": "text",
            "output_type": "text",
            "reasoning_off_supported": True,
            "reasoning_levels": [{"value": "light", "label": "默认"}],
            "notes": "",
            "is_default": False,
            "enabled": True,
            "pricing": {},
            "adapter_profile_id": "",
            "extra": {},
        }
    ]
    assert "secret" not in response.text


def test_core_agent_http_app_reports_the_reasoning_ladder_a_model_declares(
    tmp_path: Path, isolated_config_root: Path
) -> None:
    """The composer's levels come from what the model declares, not a fixed list."""
    provider_dir = isolated_config_root / "providers"
    provider_dir.mkdir(parents=True, exist_ok=True)
    (provider_dir / "provider-1.jsonc").write_text(
        '{\n'
        '  "id": "provider-1",\n'
        '  "name": "Provider",\n'
        '  "api_type": "openai",\n'
        '  "base_url": "https://example.test/v1",\n'
        '  "api_key": "secret"\n'
        '}\n',
        encoding="utf-8",
    )
    model_dir = isolated_config_root / "models"
    model_dir.mkdir(parents=True, exist_ok=True)
    (model_dir / "model-record.jsonc").write_text(
        '{\n'
        '  "model_id": "model-record",\n'
        '  "display_name": "Model Name",\n'
        '  "provider_id": "provider-1",\n'
        '  "thinking": {"supported": true, "budget": 10000},\n'
        '  "reasoning": {"levels": [{"id": "light", "label": "低"}, {"id": "max", "label": "最高"}]}\n'
        '}\n',
        encoding="utf-8",
    )
    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data",
        work_root=tmp_path / "workspace",
    )

    with TestClient(app) as client:
        response = client.get("/api/core/config/models")

    assert response.status_code == 200
    model = response.json()["models"][0]
    assert model["reasoning_levels"] == [
        {"value": "light", "label": "低"},
        {"value": "max", "label": "最高"},
    ]


def test_core_agent_http_app_exposes_config_catalog_over_live_operations(tmp_path: Path, isolated_config_root: Path) -> None:
    # isolated_config_root (autouse conftest fixture) isolates from the
    # developer's real ~/.lam/config jsonc files.
    _write_jsonc_config(isolated_config_root)
    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data",
        work_root=tmp_path / "workspace",
    )

    with TestClient(app) as client:
        with client.websocket_connect("/api/core/app-server") as websocket:
            websocket.send_json(
                {
                    "id": 1,
                    "method": "initialize",
                    "params": {"clientInfo": {"name": "test"}},
                }
            )
            websocket.receive_json()
            websocket.send_json({"id": 2, "method": "initialized", "params": {}})
            websocket.receive_json()

            websocket.send_json({"id": 3, "method": "config.models.list", "params": {}})
            models = websocket.receive_json()
            websocket.send_json({"id": 4, "method": "config.providers.list", "params": {}})
            providers = websocket.receive_json()
            websocket.send_json({
                "id": 5,
                "method": "config.resolved.get",
                "params": {"model_id": "model-record"},
            })
            resolved = websocket.receive_json()
            websocket.send_json({"id": 6, "method": "config.models.background", "params": {"model_id": ""}})
            followed = websocket.receive_json()
            websocket.send_json({"id": 7, "method": "config.models.background", "params": {}})
            background = websocket.receive_json()

    assert models["id"] == 3
    assert followed["result"]["model_id"] == ""
    assert background["result"]["model_id"] == ""
    assert models["result"]["models"][0]["id"] == "model-record"
    # There is no global default model any more: the per-scene map is what the
    # UI reads, and ``default_model_id`` is kept only as an empty compat key.
    assert models["result"]["default_model_id"] == ""
    assert set(models["result"]["scene_models"]) == {"chat", "study", "background"}
    assert models["result"]["scene_models"]["chat"] in {"", "model-record"}
    assert providers["id"] == 4
    assert providers["result"]["providers"] == [
        {
            "id": "provider-1",
            "name": "Provider",
            "api_type": "openai",
            "base_url": "https://example.test/v1",
            "api_key": "********",
            "has_api_key": True,
            "is_default": False,
            "extra": {},
        }
    ]
    assert "secret" not in str(providers)
    assert resolved["id"] == 5
    assert resolved["result"]["resolved"]["model"]["reasoning_off_supported"] is True
    operations = app.state.core_agent_app_state["operations"]
    assert {
        "project.list",
        "project.create",
        "project.get",
        "project.update",
        "project.delete",
        "project.sessions.list",
        "project.agents_md.get",
        "project.agents_md.update",
    } <= set(operations.list())
    assert operations.has("config.provider.create")
    assert operations.has("config.model.update")
    assert operations.has("plugin.list")
    assert operations.has("hook.trust")


@pytest.mark.asyncio
async def test_core_config_routing_llm_client_uses_per_request_model_and_thinking(tmp_path: Path, monkeypatch, isolated_config_root: Path) -> None:
    _write_two_model_jsonc_config(isolated_config_root)
    captured: list[dict[str, object]] = []

    async def fake_stream(self, request):
        captured.append(
            {
                "config_model": self.config.model_id,
                "request_model": request.model,
                "thinking_enabled": self.thinking_enabled,
                "thinking_budget": self.thinking_budget,
            }
        )
        yield LLMStreamEvent(kind="done")

    monkeypatch.setattr(CoreHttpLLMClient, "stream", fake_stream)
    client = CoreConfigRoutingLLMClient(
        default_model_ref="model-record",
        thinking_enabled=True,
        thinking_budget=10000,
        max_tokens=4096,
        temperature=0.2,
    ).with_runtime_options(
        model_id="second-record",
        thinking_enabled=False,
        thinking_budget=1234,
    )

    events = [event async for event in client.stream(LLMRequest(model="second-record"))]

    assert [event.kind for event in events] == ["done"]
    assert captured == [
        {
            "config_model": "second-record",
            "request_model": "second-record",
            "thinking_enabled": False,
            "thinking_budget": 1234,
        }
    ]


@pytest.mark.asyncio
async def test_core_config_routing_llm_client_uses_selected_model_output_limit_by_default(
    tmp_path: Path,
    monkeypatch,
    isolated_config_root: Path,
) -> None:
    _write_two_model_jsonc_config(isolated_config_root)
    captured: list[int] = []

    async def fake_stream(self, request):
        captured.append(self.max_tokens)
        yield LLMStreamEvent(kind="done")

    monkeypatch.setattr(CoreHttpLLMClient, "stream", fake_stream)
    client = CoreConfigRoutingLLMClient(
        default_model_ref="model-record",
        thinking_enabled=True,
        thinking_budget=10000,
        max_tokens=None,
        temperature=0.2,
    )

    events = [event async for event in client.stream(LLMRequest(model="second-record"))]

    assert [event.kind for event in events] == ["done"]
    assert captured == [8192]


def test_core_config_routing_llm_client_does_not_hide_invalid_explicit_model(
    isolated_config_root: Path,
) -> None:
    _write_two_model_jsonc_config(isolated_config_root)
    client = CoreConfigRoutingLLMClient(default_model_ref="model-record")

    with pytest.raises(ValueError, match="model not found: missing-model"):
        client._client_for_request(LLMRequest(model="missing-model"))


def test_artifact_library_rpcs_round_trip(
    tmp_path: Path,
    isolated_config_root: Path,
) -> None:
    """资料库的四件事（收藏 / 归档 / 占用 / 上传）经真实 RPC 往返一次。

    这四条是资料区界面唯一依赖的库侧能力，所以走 app-server 的 websocket，
    而不是直接调 store——接口挂错了界面就是空的。
    """
    _write_jsonc_config(isolated_config_root)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data",
        work_root=workspace,
    )

    with TestClient(app) as client:
        with client.websocket_connect("/api/core/app-server") as websocket:
            _initialize_websocket(websocket)
            websocket.send_json({
                "id": 10,
                "method": "project.create",
                "params": {"name": "Docs", "work_root": str(workspace)},
            })
            project_id = _receive_rpc_response(websocket, 10)["result"]["project"]["id"]

            # 上传：真文件落在「资料/」，并登记成 user_upload 的输入成果。
            uploaded = client.post(
                f"/api/core/projects/{project_id}/artifacts",
                files={"file": ("提纲.md", b"# \xe6\x8f\x90\xe7\xba\xb2\n", "text/markdown")},
            )
            assert uploaded.status_code == 200, uploaded.text
            artifact = uploaded.json()
            artifact_id = artifact["artifact_id"]
            assert artifact["source"] == "user_upload"
            assert artifact["role"] == "input"
            assert (workspace / "资料" / "提纲.md").read_text(encoding="utf-8") == "# 提纲\n"

            websocket.send_json({
                "id": 11,
                "method": "artifact.favorite",
                "params": {"project_id": project_id, "artifact_id": artifact_id, "favorite": True},
            })
            assert _receive_rpc_response(websocket, 11)["result"]["artifact"]["favorite"] is True

            websocket.send_json({
                "id": 12,
                "method": "artifact.folder",
                "params": {"project_id": project_id, "artifact_id": artifact_id, "folder": "项目A/这一期"},
            })
            assert _receive_rpc_response(websocket, 12)["result"]["artifact"]["folder"] == "项目A/这一期"

            websocket.send_json({
                "id": 13,
                "method": "artifact.stats",
                "params": {"project_id": project_id},
            })
            stats = _receive_rpc_response(websocket, 13)["result"]
            assert stats["count"] == 1
            assert stats["bytes"] == len(b"# \xe6\x8f\x90\xe7\xba\xb2\n")

            websocket.send_json({
                "id": 14,
                "method": "artifact.list",
                "params": {"project_id": project_id},
            })
            listed = _receive_rpc_response(websocket, 14)["result"]["artifacts"][0]
            assert listed["favorite"] is True
            assert listed["folder"] == "项目A/这一期"
            assert listed["updated_at"]
            assert "latest_revision_id" not in listed and "revision_count" not in listed

            # 打开成果读的是磁盘上的当前文件：文件改了读出来就是新的；
            # 旧的 revision_id 查询已无意义（成果不再保留历史版本），照常读当前内容。
            (workspace / "资料" / "提纲.md").write_bytes("# 提纲 v2\n".encode())
            fetched = client.get(
                f"/api/core/projects/{project_id}/artifacts/{artifact_id}/file?revision_id=rev-old"
            )
            assert fetched.status_code == 200, fetched.text
            assert fetched.content == "# 提纲 v2\n".encode()

            # 文件真的不在了就是 404 —— 没有历史版本可以兜底。
            (workspace / "资料" / "提纲.md").unlink()
            gone = client.get(f"/api/core/projects/{project_id}/artifacts/{artifact_id}/file")
            assert gone.status_code == 404

            # 越界与不认识的目标都如实报错，不静默写坏。
            websocket.send_json({
                "id": 15,
                "method": "artifact.folder",
                "params": {"project_id": project_id, "artifact_id": artifact_id, "folder": "../逃逸"},
            })
            assert "error" in _receive_rpc_response(websocket, 15)
            websocket.send_json({
                "id": 16,
                "method": "artifact.favorite",
                "params": {"project_id": project_id, "artifact_id": "不存在", "favorite": True},
            })
            assert "error" in _receive_rpc_response(websocket, 16)


def test_artifact_upload_refuses_a_foreign_project(tmp_path: Path, isolated_config_root: Path) -> None:
    _write_jsonc_config(isolated_config_root)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data",
        work_root=workspace,
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/core/projects/没有这个项目/artifacts",
            files={"file": ("a.md", b"x", "text/markdown")},
        )

    assert response.status_code == 404


def test_health_reports_absent_global_default_model_honestly(
    tmp_path: Path, isolated_config_root: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """No global default is the normal state; say so instead of implying broken.

    The model is chosen per turn from the session/composer, so the boot config
    has no default. Health must expose that plainly (model empty, but
    ``model_configured`` false and ``model_selection`` per_turn) and boot must
    log it as information, not as the misleading "not resolvable" warning.
    """
    with caplog.at_level(logging.INFO, logger="lamtools_core.app.http_agent_app"):
        app = create_core_agent_http_app(
            core_db=tmp_path / "core.db",
            data_dir=tmp_path / "data",
            work_root=tmp_path / "workspace",
            model_id="",
        )
        with TestClient(app) as client:
            # user:“setup/constant 打不开了”+(端口先服务、上次中断的修复在后台跑：
            # 修复完成前健康检查如实返回 starting，完成之后才是 ok)。
            deadline = time.time() + 10
            while True:
                health = client.get("/api/health").json()
                if health.get("startup", {}).get("state") == "done" or time.time() > deadline:
                    break
                time.sleep(0.05)

    assert health["status"] == "ok"
    assert health["model"] == ""
    assert health["model_configured"] is False
    assert health["model_selection"] == "per_turn"
    messages = [record.getMessage() for record in caplog.records]
    assert any("No global default model is configured" in m for m in messages)
    assert not any("is not usable" in m for m in messages)


def test_artifact_list_pages_stay_below_transport_limit(tmp_path, isolated_config_root):
    import sqlite3

    _write_jsonc_config(isolated_config_root)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    database = tmp_path / "core.db"
    app = create_core_agent_http_app(
        model_id="model-record", core_db=database, data_dir=tmp_path / "core-data", work_root=workspace,
    )
    with TestClient(app) as client, client.websocket_connect("/api/core/app-server") as websocket:
        _initialize_websocket(websocket)
        websocket.send_json({"id": 10, "method": "project.create", "params": {
            "name": "Docs", "work_root": str(workspace),
        }})
        project_id = _receive_rpc_response(websocket, 10)["result"]["project"]["id"]
        expected = set()
        for index in range(5):
            response = client.post(
                f"/api/core/projects/{project_id}/artifacts",
                files={"file": (f"doc-{index}.txt", b"document", "text/plain")},
            )
            assert response.status_code == 200
            expected.add(response.json()["artifact_id"])
        with sqlite3.connect(database) as connection:
            connection.execute(
                "UPDATE core_artifacts SET prompt = ?, created_at = '2026-11-26 12:00:00.000000'",
                ("x" * 1_200_000,),
            )
            connection.execute(
                "UPDATE core_artifacts SET prompt = ?, tags_json = ? WHERE name = 'doc-4.txt'",
                ("y" * (5 * 1024 * 1024), json.dumps(["tagged"])),
            )
        for scope in ({"all_projects": True}, {"project_id": project_id}):
            cursor = None
            received = []
            for page in range(4):
                params = dict(scope, cursor=cursor) if cursor else scope
                websocket.send_json({"id": 20, "method": "artifact.list", "params": params})
                response = _receive_rpc_response(websocket, 20)
                assert len(json.dumps(response, ensure_ascii=False, separators=(",", ":")).encode()) < 4 * 1024 * 1024
                result = response["result"]
                received.extend(item["artifact_id"] for item in result["artifacts"])
                for item in result["artifacts"]:
                    if item["name"] == "doc-4.txt":
                        assert item["tags"] == ["tagged"]
                        assert not item.get("prompt")
                cursor = result.get("next_cursor")
                if not cursor:
                    break
            assert page > 0
            assert received == sorted(expected)


def test_settings_and_existing_chat_on_real_local_http_model_wire(tmp_path, isolated_config_root, monkeypatch):
    """Normal settings and turn RPCs, persisted Core+SQLite, and real outbound HTTP/SSE."""
    import queue
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    GET = "config.custom_system_prompt.get"
    SET = "config.custom_system_prompt.set"
    CUSTOM = "  \u4f60\u662f\u6d4b\u8bd5\u52a9\u624b\uff0c\u4e2d\u82f1\u6df7\u5408\u3002\u2728\n\nKeep these spaces.  \n"

    # The network helper registers asynchronously; restart replays its readiness.
    # Keep optional plugins identical in both app lifetimes so this compares
    # the agent's actual tool contract, not optional helper startup timing.
    from lamtools_core.app import http_agent_app
    from lamtools_core import plugin_system
    from lamtools_core.plugin_system import paths as plugin_paths
    plugin_root = tmp_path / "fixture-bundled-plugins"
    plugin_root.mkdir()
    monkeypatch.setattr(http_agent_app, "bundled_plugins_dir", lambda: plugin_root)
    monkeypatch.setattr(plugin_paths, "bundled_plugins_dir", lambda: plugin_root)
    monkeypatch.setattr(plugin_system, "bundled_plugins_dir", lambda: plugin_root)

    # This endpoint is a deterministic loopback fixture, not a commercial model.
    recorded = queue.Queue()

    class Model(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path != "/v1/chat/completions":
                self.send_error(404)
                return
            if not body.get("stream"):
                response = json.dumps(
                    {"id": "fixture", "choices": [{"message": {"role": "assistant", "content": "Fixture answer."}, "finish_reason": "stop"}]}
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(response)))
                self.end_headers()
                self.wfile.write(response)
                return
            recorded.put(body)
            frames = [
                {"id": "fixture", "choices": [{"index": 0, "delta": {"role": "assistant", "content": "Fixture answer."}, "finish_reason": None}]},
                {"id": "fixture", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
            ]
            response = "".join("data: " + json.dumps(frame) + "\n\n" for frame in frames).encode() + b"data: [DONE]\n\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

    def request(ws, serial, method, params=None):
        ws.send_json({"id": serial, "method": method, "params": params or {}})
        result = _receive_rpc_response(ws, serial)
        assert "error" not in result, result
        return result["result"]

    def turn(ws, serial, name):
        request(ws, serial, "turn/start", {
            "thread_id": "fixture-chat", "client_message_id": name,
            "input": [{"type": "text", "text": name}],
        })
        # Waiting for the actual task to finish is necessary before the next
        # send, regardless of when the provider sees its request.
        end = time.monotonic() + 12
        while time.monotonic() < end:
            snap = request(ws, serial+100, "thread.read", {"thread_id": "fixture-chat"})
            snapshot = snap.get("snapshot") or {}
            if snapshot.get("core", {}).get("status") in {"completed", "failed", "cancelled"}:
                assert snapshot["core"]["status"] == "completed"
                return recorded.get(timeout=4)
            time.sleep(0.02)
        pytest.fail("The fixture turn did not reach a terminal state")

    def app():
        return create_core_agent_http_app(
            model_id="model-record", core_db=tmp_path/"core.db",
            data_dir=tmp_path/"data", work_root=tmp_path/"workspace",
        )

    monkeypatch.setenv("LAMTOOLS_MEMORY_DREAMING", "0")
    model = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    with model:
        thread = threading.Thread(target=model.serve_forever, daemon=True)
        thread.start()
        try:
            _write_jsonc_config(isolated_config_root)
            path = isolated_config_root/"providers"/"provider-1.jsonc"
            provider = json.loads(path.read_text(encoding="utf-8"))
            provider.update(base_url=f"http://127.0.0.1:{model.server_port}/v1", api_key="qa-synthetic-only",
                            adapter_profile_id="openai-chat")
            path.write_text(json.dumps(provider), encoding="utf-8")
            workspace = tmp_path/"workspace"
            workspace.mkdir()
            (workspace/"AGENTS.md").write_text("Project fixture instructions marker.", encoding="utf-8")
            with TestClient(app()) as client, client.websocket_connect("/api/core/app-server") as ws:
                _initialize_websocket(ws)
                assert request(ws, 3, GET) == {"enabled": False, "text": ""}
                default = turn(ws, 4, "the baseline message")
                assert default["messages"][0]["content"].startswith("You are Sunday Agent.")
                setup = {"enabled": True, "text": CUSTOM}
                assert request(ws, 5, SET, setup) == setup

            # A new production Core instance using the same isolated storage.
            with TestClient(app()) as client, client.websocket_connect("/api/core/app-server") as ws:
                _initialize_websocket(ws)
                assert request(ws, 6, GET) == setup
                custom = turn(ws, 7, "the custom message")
                assert custom["messages"][0]["content"].startswith(CUSTOM + "\n")
                assert not any("You are Sunday Agent." in str(m.get("content")) for m in custom["messages"])
                assert "Answer simple requests directly." not in custom["messages"][0]["content"]
                assert "Project fixture instructions marker." in custom["messages"][0]["content"]
                assert any("the baseline message" in str(m.get("content")) for m in custom["messages"])
                # A new host's Arrange description includes the current
                # time. Compare the actual schema and strict flag, not time.
                def contract(tools):
                    return {tool["function"]["name"]: (
                        tool["function"]["parameters"], tool["function"].get("strict")
                    ) for tool in tools}

                assert contract(custom["tools"]) == contract(default["tools"]) and default["tools"]

                assert request(ws, 8, SET, {"enabled": True, "text": ""}) == {"enabled": True, "text": ""}
                blank = turn(ws, 9, "the blank-mode message")
                assert "You are Sunday Agent." not in blank["messages"][0]["content"]
                assert "Tools: use available tools" in blank["messages"][0]["content"]

                disabled = {"enabled": False, "text": CUSTOM}
                assert request(ws, 10, SET, disabled) == disabled
                restored = turn(ws, 11, "the restored message")
                assert "You are Sunday Agent." in restored["messages"][0]["content"]
                assert not any(CUSTOM in str(m.get("content")) for m in restored["messages"])
                assert request(ws, 12, GET) == disabled
        finally:
            model.shutdown()
            thread.join(timeout=5)
def test_lb25_conversation_api_real_core(tmp_path, monkeypatch, isolated_config_root):
    _write_jsonc_config(isolated_config_root)
    model_started = threading.Event()
    release_model = threading.Event()
    captured = []
    async def fake_stream(self, request):
        captured.append(request)
        model_started.set()
        while not release_model.is_set():
            await asyncio.sleep(.005)
        yield LLMStreamEvent(kind="content_delta", content="task done")
        yield LLMStreamEvent(kind="done")
    monkeypatch.setattr(CoreHttpLLMClient, "stream", fake_stream)
    app = create_core_agent_http_app(model_id="model-record", core_db=tmp_path / "core.db",
        data_dir=tmp_path / "data", work_root=tmp_path / "workspace")
    with TestClient(app) as client:
        auth = {"Authorization": "Bearer " + app.state.sunday_api_key.read()}
        base = "/api/sunday/v1/operations/conversation."
        def call(op, body):
            r = client.post(base + op, json=body, headers=auth)
            assert r.status_code == 200, r.text
            return r.json()
        home = call("protagonist", {})["thread_id"]
        project = client.post("/api/core/projects", json={"work_root": str(tmp_path / "task"), "name": "Task"}).json()
        target = client.get("/api/core/projects/" + project["project"]["id"] + "/sessions").json()["sessions"][0]["id"]
        assert call("status", {"thread_id": target})["role"] == "project"
        assert client.delete("/api/core/sessions/" + home).status_code == 409
        mail = {"thread_id": target, "sender_thread_id": home, "text": "durable test mail", "client_message_id": "mail-1"}
        first = call("mail", mail)
        assert first["status"] == "stored"
        assert call("mail", mail)["message_id"] == first["message_id"]
        message = {"thread_id": target, "text": "perform test task", "client_message_id": "test-1"}
        try:
            receipt = call("submit", message)
            assert model_started.wait(10)
            assert receipt["turn_id"]
            assert call("submit", message)["turn_id"] == receipt["turn_id"]
            assert any("durable test mail" in str(m.content) for m in captured[0].messages)
            assert call("status", {"thread_id": target})["active_turn_id"] == receipt["turn_id"]
            assert call("guide", {**message, "turn_id": receipt["turn_id"], "client_message_id": "guide-1", "text": "guide"})["ok"]
            assert call("pause", {"thread_id": target, "turn_id": receipt["turn_id"]})["ok"]
            import time
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                status = call("status", {"thread_id": target})
                if status.get("paused_turn_id"):
                    break
                time.sleep(.05)
            assert status["paused_turn_id"] == receipt["turn_id"]
            assert call("resume", {"thread_id": target, "turn_id": receipt["turn_id"], "client_message_id": "resume-1"})["ok"]
            assert call("stop", {"thread_id": target, "turn_id": receipt["turn_id"]})["ok"]
        finally:
            release_model.set()
def test_lb25_quick_real_core_uses_selected_chat_model_without_history(tmp_path, monkeypatch, isolated_config_root):
    _write_jsonc_config(isolated_config_root)
    from lamtools_core.config.model_selection import SCENE_CHAT, remember_scene_model
    captured = []
    async def fake_stream(self, request):
        captured.append(request)
        yield LLMStreamEvent(kind="content_delta", content="quick result")
        yield LLMStreamEvent(kind="done")
    monkeypatch.setattr(CoreHttpLLMClient, "stream", fake_stream)
    app = create_core_agent_http_app(model_id="model-record", core_db=tmp_path/"core.db",
        data_dir=tmp_path/"data", work_root=tmp_path/"workspace")
    with TestClient(app) as client:
        remember_scene_model(SCENE_CHAT, "model-record")
        before = client.get("/api/core/sessions").json()
        answer = client.post("/api/core/quick/ask",json={"text":"What is a DFT?"})
        assert answer.status_code == 200, answer.text
        assert "quick result" in answer.text and '"done": true' in answer.text
        assert len(captured) == 1 and not captured[0].tools
        assert client.get("/api/core/sessions").json() == before


def test_lb25_protagonist_ignores_chat_mode_on_real_core_turn(tmp_path, monkeypatch, isolated_config_root):
    _write_jsonc_config(isolated_config_root)
    captured = []
    async def fake_stream(self, request):
        captured.append(request)
        yield LLMStreamEvent(kind="content_delta", content="fixture done")
        yield LLMStreamEvent(kind="done")
    monkeypatch.setattr(CoreHttpLLMClient, "stream", fake_stream)
    monkeypatch.setenv("LAMTOOLS_MEMORY_DREAMING", "0")
    app = create_core_agent_http_app(model_id="model-record", core_db=tmp_path/"core.db",
        data_dir=tmp_path/"data", work_root=tmp_path/"workspace")
    with TestClient(app) as client, client.websocket_connect("/api/core/app-server") as ws:
        _initialize_websocket(ws)
        auth = {"Authorization": "Bearer " + app.state.sunday_api_key.read()}
        home = client.post("/api/sunday/v1/operations/conversation.protagonist", json={}, headers=auth).json()["thread_id"]
        project = client.post("/api/core/projects", json={"work_root": str(tmp_path/"task"), "name": "Task"}).json()
        ordinary = client.get("/api/core/projects/"+project["project"]["id"]+"/sessions").json()["sessions"][0]["id"]
        def rpc(serial, method, params):
            ws.send_json({"id": serial, "method": method, "params": params})
            result = _receive_rpc_response(ws, serial)
            assert "error" not in result, result
            return result["result"]
        for i, (thread, mode, expected) in enumerate(((home,"chat","work"),(ordinary,"chat","chat"),(home,"chat","work")), start=1):
            rpc(i+10, "turn/start", {"thread_id":thread, "client_message_id":f"mode-{i}", "active_mode":mode,
                "input":[{"type":"text", "text":f"mode {i}"}]})
            end = time.monotonic()+12
            while time.monotonic()<end:
                snapshot = rpc(i+100, "thread.read", {"thread_id":thread})["snapshot"]
                turns = snapshot.get("turns") or snapshot.get("core",{}).get("turns",{})
                latest = max(turns.values(), key=lambda turn: turn.get("last_seq",0)) if turns else {}
                if latest.get("status") == "completed" and len(captured) >= i:
                    assert latest["runtime_snapshot"]["active_mode"] == expected
                    break
                time.sleep(.02)
            else:
                pytest.fail(f"turn {i} did not complete: {latest.get('status')}")
        assert len(captured)==3
        assert len(captured[0].tools)>len(captured[1].tools)
        assert len(captured[2].tools)==len(captured[0].tools)
        # This is a real Core request contract, not a separate prompt unit.
        # The personal chat responds conversationally, while project work and
        # explicit requests for detail retain their normal answer budget.
        style = "10-60 Chinese characters"
        assert style in str(captured[0].messages)
        assert style not in str(captured[1].messages)
        assert style in str(captured[2].messages)
        assert "explicitly asks for detail" in str(captured[0].messages)



def test_lb25_protagonist_lookup_does_not_scan_project_history(tmp_path, monkeypatch, isolated_config_root):
    _write_jsonc_config(isolated_config_root)
    from lamtools_core.app.core_session_store import CoreDbSessionStore
    app = create_core_agent_http_app(model_id="model-record", core_db=tmp_path/"core.db",
        data_dir=tmp_path/"data", work_root=tmp_path/"workspace")
    with TestClient(app) as client:
        auth = {"Authorization": "Bearer " + app.state.sunday_api_key.read()}
        path = "/api/sunday/v1/operations/conversation.protagonist"
        initial = client.post(path, json={}, headers=auth)
        assert initial.status_code == 200
        async def forbidden_scan(self, *args, **kwargs):
            raise AssertionError("fixed Sunday lookup must not enumerate unrelated sessions")
        monkeypatch.setattr(CoreDbSessionStore, "list", forbidden_scan)
        reply = client.post(path, json={}, headers=auth)
        assert reply.status_code == 200
        assert reply.json() == initial.json()


def test_lb25_delegation_receipts_real_core(tmp_path, monkeypatch, isolated_config_root):
    _write_jsonc_config(isolated_config_root)
    entered = threading.Event()
    release = threading.Event()
    terminal_published = threading.Event()
    settle_control = threading.Event()
    from lamtools_core.app.live_hub import CoreAppEventHub
    from lamtools_core.app.session_notifications import settled_session_notice
    original_publish = CoreAppEventHub.publish
    async def publish_with_gap(self, event):
        await original_publish(self, event)
        notice = settled_session_notice(event)
        if notice and notice["payload"]["session"]["status"] == "completed":
            terminal_published.set()
            while not settle_control.is_set():
                await asyncio.sleep(.005)
    monkeypatch.setattr(CoreAppEventHub, "publish", publish_with_gap)
    async def fake_stream(self, request):
        entered.set()
        while not release.is_set():
            await asyncio.sleep(.005)
        yield LLMStreamEvent(kind="content_delta", content="done")
        yield LLMStreamEvent(kind="done")
    monkeypatch.setattr(CoreHttpLLMClient, "stream", fake_stream)
    monkeypatch.setenv("LAMTOOLS_MEMORY_DREAMING", "0")
    def make_app():
        return create_core_agent_http_app(model_id="model-record", core_db=tmp_path / "core.db",
            data_dir=tmp_path / "data", work_root=tmp_path / "workspace")
    def setup(client, app):
        auth = {"Authorization": "Bearer " + app.state.sunday_api_key.read()}
        def post(op, body):
            return client.post("/api/sunday/v1/operations/conversation." + op, json=body, headers=auth)
        def call(op, body):
            r = post(op, body)
            assert r.status_code == 200, r.text
            return r.json()
        return call, post
    app = make_app()
    with TestClient(app) as client:
        call, post = setup(client, app)
        home = call("protagonist", {})["thread_id"]
        target = client.post("/api/core/projects", json={"work_root": str(tmp_path / "task"), "name": "Task"}).json()["session"]["id"]
        def ledger():
            return call("delegations", {"thread_id": home})["tasks"]
        assert ledger() == []
        task = {"thread_id": target, "source_thread_id": home, "text": "delegated first", "client_message_id": "delegated-1"}
        assert post("submit", {**task, "source_thread_id": target}).status_code == 422
        assert post("submit", {**task, "thread_id": home}).status_code == 422
        assert ledger() == []
        try:
            first = call("submit", task)
            assert entered.wait(10)
            assert first["delegation_id"] and first["turn_id"]
            assert call("submit", task)["delegation_id"] == first["delegation_id"]
            assert post("submit", {**task, "text": "different"}).status_code == 409
            assert len(ledger()) == 1
            assert ledger()[0]["turn_id"] == first["turn_id"]
            assert ledger()[0]["status"] in {"running", "accepted"}
            second = call("submit", {**task, "client_message_id": "delegated-2", "text": "second instructions"})
            assert second["delegation_id"] != first["delegation_id"]
            assert second["turn_id"] == first["turn_id"]
            assert len(ledger()) == 2
            third = call("submit", {**task, "client_message_id": "delegated-3", "text": "third instructions"})
            assert third["turn_id"] == first["turn_id"]
            call("submit", {"thread_id": target, "client_message_id": "manual", "text": "ordinary guidance"})
            assert len(ledger()) == 3
            page = call("delegations", {"thread_id": home, "limit": 1})
            assert len(page["tasks"]) == 1 and page["next_before"]
            # The compact card needs every active delegation, even outside the first page.
            assert {row["id"] for row in page["active_tasks"]} == {first["delegation_id"], second["delegation_id"], third["delegation_id"]}
            assert len(call("delegations", {"thread_id": home, "before": page["next_before"]})["tasks"]) == 2
        finally:
            release.set()
        try:
            assert terminal_published.wait(15), "terminal journal event was not published"
            # Read at the exact moment the UI receives session/updated, before
            # the coordinator can finish its control projection. No polling.
            rows = {row["id"]: row for row in ledger()}
            assert rows[first["delegation_id"]]["status"] == "completed", rows
            assert rows[second["delegation_id"]]["status"] == rows[third["delegation_id"]]["status"] == "accepted", rows
            assert {row["id"] for row in call("delegations", {"thread_id": home, "limit": 1})["active_tasks"]} == {first["delegation_id"], second["delegation_id"], third["delegation_id"]}
        finally:
            settle_control.set()
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            rows = ledger()
            if all(row["status"] == "completed" for row in rows):
                break
            time.sleep(.05)
        assert all(row["status"] == "completed" for row in rows), rows
        final = {row["id"]: row for row in rows}
        assert final[first["delegation_id"]]["turn_id"] == first["turn_id"]
        assert final[second["delegation_id"]]["turn_id"] != first["turn_id"]
        assert final[third["delegation_id"]]["turn_id"] == final[second["delegation_id"]]["turn_id"]
        # Execution completed does not itself mark the user's goal fulfilled.
        assert len(call("delegations", {"thread_id": home, "limit": 1})["active_tasks"]) == 3
        for delegation in final.values():
            assert call("confirm_outcome", {"thread_id":home, "delegation_id":delegation["id"],
                "kind":"completed", "summary":"Verified result", "client_message_id":delegation["id"]})["ok"]
        assert call("delegations", {"thread_id": home, "limit": 1})["active_tasks"] == []
    app = make_app()
    with TestClient(app) as client:
        call, _ = setup(client, app)
        rows = call("delegations", {"thread_id": home})["tasks"]
        assert len(rows) == 3 and all(row["status"] == "completed" for row in rows)
        with client.websocket_connect("/api/core/app-server") as ws:
            _initialize_websocket(ws)
            ws.send_json({"id": 111, "method": "thread/delegations", "params": {"thread_id": home}})
            response = _receive_rpc_response(ws, 111)
            assert response["result"]["tasks"] == rows


def test_lb25_delegation_queue_failure_and_retry_real_core(tmp_path, monkeypatch, isolated_config_root):
    _write_jsonc_config(isolated_config_root)
    from lamtools_core.app.live_plugin_service import LiveTurnService
    entered, release = threading.Event(), threading.Event()
    rejected = False
    original = LiveTurnService._deliver_message
    async def route(self, *, thread_id, text, client_message_id, work_root=""):
        nonlocal rejected
        # Deterministic fault injection before durable acceptance. Retrying the
        # same ID must preserve attribution and must not create a second row.
        if text.split("\n", 1)[0] == "retry this request" and not rejected:
            rejected = True
            return {"ok": False, "code": "SESSION_BUSY", "error": "QA pre-acceptance rejection"}
        # Model the real steer-to-queue fallback without a timing-dependent race;
        # use the production queue operation, journal and automatic dispatch.
        if text.startswith("queued "):
            _, outcome = await self._execute("queue.create", {"thread_id": thread_id,
                "client_message_id": client_message_id, "queue_item_id": text.split("\n", 1)[0].replace(" ", "-"),
                "input": [{"type": "text", "text": text}]})
            return {**self._result(outcome), "mode": "queued"}
        return await original(self, thread_id=thread_id, text=text, client_message_id=client_message_id, work_root=work_root)
    async def stream(self, request):
        messages = str(request.messages)
        if "queued failure" in messages:
            raise RuntimeError("model not found: QA terminal failure")
        if "initial long task" in messages:
            entered.set()
            while not release.is_set():
                await asyncio.sleep(.01)
        yield LLMStreamEvent(kind="content_delta", content="done")
        yield LLMStreamEvent(kind="done")
    async def complete(self, request):
        raise RuntimeError("model not found: QA terminal failure")
    monkeypatch.setattr(LiveTurnService, "_deliver_message", route)
    monkeypatch.setattr(CoreHttpLLMClient, "stream", stream)
    monkeypatch.setattr(CoreHttpLLMClient, "complete", complete)
    monkeypatch.setenv("LAMTOOLS_MEMORY_DREAMING", "0")
    app = create_core_agent_http_app(model_id="model-record", core_db=tmp_path/"core.db",
        data_dir=tmp_path/"data", work_root=tmp_path/"workspace")
    with TestClient(app) as client:
        auth = {"Authorization":"Bearer " + app.state.sunday_api_key.read()}
        def post(op, body):
            return client.post("/api/sunday/v1/operations/conversation."+op, json=body, headers=auth)
        def call(op, body):
            r = post(op, body)
            assert r.status_code == 200, r.text
            return r.json()
        home = call("protagonist", {})["thread_id"]
        target = client.post("/api/core/projects", json={"work_root":str(tmp_path/"task"),"name":"Task"}).json()["session"]["id"]
        def submit_body(text, key):
            return {"thread_id":target, "source_thread_id":home, "text":text, "client_message_id":key}
        def all_rows():
            return {x["summary"]: x for x in call("delegations", {"thread_id":home})["tasks"]}
        def active():
            return {x["summary"]: x["status"] for x in call("delegations", {"thread_id":home,"limit":1})["active_tasks"]}
        initial = call("submit", submit_body("initial long task", "initial"))
        try:
            assert entered.wait(10)
            retry = submit_body("retry this request", "retry")
            assert post("submit", retry).status_code == 409
            rejected_row = all_rows()["retry this request"]
            assert rejected_row["status"] == "unconfirmed" and not rejected_row["turn_id"]
            queued = call("submit", submit_body("queued failure", "failure"))
            deleted = call("submit", submit_body("queued deleted", "deleted"))
            assert active()["queued failure"] == "queued"
            assert active()["retry this request"] == "unconfirmed"
            assert active()["queued deleted"] == "queued"
            with client.websocket_connect("/api/core/app-server") as ws:
                _initialize_websocket(ws)
                ws.send_json({"id": 143, "method":"queue/delete", "params":{"thread_id":target,"queue_item_id":"queued-deleted"}})
                response = _receive_rpc_response(ws,143)
                assert "error" not in response, response
            assert all_rows()["queued deleted"]["status"] == "cancelled"
            assert "queued deleted" not in active()
            retried = call("submit", retry)
            assert retried["delegation_id"] == rejected_row["id"]
            assert retried["turn_id"] == initial["turn_id"]
            assert len(all_rows()) == 4
        finally:
            release.set()
        deadline = time.monotonic() + 18
        while time.monotonic() < deadline:
            rows = all_rows()
            if rows["queued failure"]["status"] == "failed":
                break
            time.sleep(.05)
        assert rows["queued failure"]["status"] == "failed", rows
        assert rows["queued failure"]["turn_id"] != initial["turn_id"]
        assert rows["queued failure"]["id"] == queued["delegation_id"]
        assert rows["queued deleted"]["id"] == deleted["delegation_id"]
        assert rows["initial long task"]["status"] == rows["retry this request"]["status"] == "completed"
        assert rows["retry this request"]["turn_id"] != initial["turn_id"], "unconsumed steering was actually handed to a new turn"
        assert active() == {"initial long task": "completed", "retry this request": "completed"}


@pytest.mark.parametrize("paused", [False, True])
def test_lb25_personal_message_interrupts_only_personal_turn(tmp_path, monkeypatch, isolated_config_root, paused):
    _write_jsonc_config(isolated_config_root)
    from lamtools_core.llm import LLMToolCall
    entered_old, cancelled_old, entered_project, release_project, entered_new, release_new = [threading.Event() for _ in range(6)]
    async def stream(self, request):
        messages = str(request.messages)
        if "QA_NEW_PERSONAL" in messages:
            entered_new.set()
            while not release_new.is_set():
                await asyncio.sleep(.01)
            yield LLMStreamEvent(kind="content_delta", content="new personal result")
        elif "QA_PROJECT_TASK" in messages:
            entered_project.set()
            while not release_project.is_set():
                await asyncio.sleep(.01)
            yield LLMStreamEvent(kind="content_delta", content="project result")
        else:
            entered_old.set()
            if paused:
                yield LLMStreamEvent(kind="done", tool_calls=[LLMToolCall(id="old-question", name="question", arguments={"question":"Pick one","options":[{"label":"WAV"},{"label":"MP3"}]})])
                return
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                cancelled_old.set()
                raise
        yield LLMStreamEvent(kind="done")
    monkeypatch.setattr(CoreHttpLLMClient, "stream", stream)
    monkeypatch.setenv("LAMTOOLS_MEMORY_DREAMING", "0")
    app = create_core_agent_http_app(model_id="model-record", core_db=tmp_path/"core.db",
                                    data_dir=tmp_path/"data", work_root=tmp_path/"workspace")
    with TestClient(app) as client:
        auth = {"Authorization":"Bearer " + app.state.sunday_api_key.read()}
        def call(op, body):
            r = client.post("/api/sunday/v1/operations/conversation."+op, json=body, headers=auth)
            assert r.status_code == 200, r.text
            return r.json()
        def wait_status(thread, status):
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                state = call("status", {"thread_id":thread})
                if state["status"] == status:
                    return
                time.sleep(.05)
            raise AssertionError(state)
        home = call("protagonist", {})["thread_id"]
        project = client.post("/api/core/projects", json={"work_root":str(tmp_path/"task"),"name":"Task"}).json()["session"]["id"]
        try:
            call("submit", {"thread_id":project, "source_thread_id":home, "text":"QA_PROJECT_TASK", "client_message_id":"project"})
            assert entered_project.wait(10)
            old = call("submit", {"thread_id":home, "text":"QA_OLD_PERSONAL", "client_message_id":"old"})
            assert entered_old.wait(10)
            if paused:
                wait_status(home, "paused")
            new_request = {"thread_id":home, "text":"QA_NEW_PERSONAL", "client_message_id":"new"}
            new = call("submit", new_request)
            assert new["mode"] == "started" and new["turn_id"] != old["turn_id"]
            if not paused:
                assert cancelled_old.wait(5)
            assert entered_new.wait(5)
            # A replay while the new turn is live must not cancel that turn.
            assert call("submit", new_request)["turn_id"] == new["turn_id"]
            assert call("status", {"thread_id":home})["active_turn_id"] == new["turn_id"]
            release_new.set()
            wait_status(home, "completed")
            assert call("status", {"thread_id":project})["status"] == "running"
        finally:
            release_new.set()
            release_project.set()
        wait_status(project, "completed")

@pytest.mark.parametrize("strategy", ["new", "fixed"])
def test_arrange_session_strategy_dispatches_each_occurrence_through_real_rpc(
    tmp_path: Path, isolated_config_root: Path, strategy: str,
) -> None:
    """Exercise the production runner, operation catalog and persisted project sessions."""
    import uuid

    _write_jsonc_config(isolated_config_root)
    root = tmp_path / "workspace"
    root.mkdir()
    database = tmp_path / "arrange-sessions.db"
    app = create_core_agent_http_app(
        model_id="model-record", core_db=database,
        data_dir=tmp_path / "core-data", work_root=root,
    )
    owner = "arrange-fixture-owner"
    event_type = "fixture.arrange.session"
    ids = []
    actual_threads = []
    with TestClient(app) as client:
        with client.websocket_connect("/api/core/app-server") as websocket:
            _initialize_websocket(websocket)
            request_id = 2

            def rpc(method, params):
                nonlocal request_id
                request_id += 1
                websocket.send_json({"id": request_id, "method": method, "params": params})
                response = _receive_rpc_response(websocket, request_id)
                assert "error" not in response, response
                return response["result"]

            params = {
                "thread_id": owner, "work_root": str(root), "kind": "focus",
                "operation": "goal.create", "payload": {"objective": "Isolated scheduled fixture"},
                "trigger": {"type": "event", "key": event_type}, "max_runs": 2,
            }
            # Omit the strategy for new to exercise the actual default.
            if strategy == "fixed":
                params["session_strategy"] = "fixed"
            job = rpc("arrange.create", params)["job"]
            assert job["session_strategy"] == strategy
            for index in range(2):
                emission = rpc("arrange.signal", {"key": event_type, "event_id": f"fixture-{index}"})
                assert emission["signalled"] == 1
                occurrence_id = emission["occurrences"][0]["id"]
                ids.append(occurrence_id)
                deadline = time.monotonic() + 15
                while True:
                    occurrence = rpc("arrange.occurrence.get", {"occurrence_id": occurrence_id})["occurrence"]
                    if occurrence["status"] == "completed":
                        break
                    assert occurrence["status"] not in {"failed", "cancelled"}, occurrence
                    assert time.monotonic() < deadline, occurrence
                    time.sleep(0.05)
                goal = occurrence["result"]["payload"]["goal"]
                expected = owner if strategy == "fixed" else "arrange_thread_" + uuid.uuid5(
                    uuid.NAMESPACE_URL, f"sunday:arrange:{job['id']}:{occurrence_id}",
                ).hex
                assert goal["thread_id"] == expected
                actual_threads.append(expected)
                if strategy == "fixed" and index == 0:
                    rpc("goal.update", {"thread_id": owner, "goal_id": goal["id"], "status": "archived"})
                if strategy == "new":
                    # The new conversation is registered and accessible using the real session API.
                    assert client.get(f"/api/core/sessions/{expected}").status_code == 200

            assert rpc("arrange.get", {"job_id": job["id"]})["job"]["status"] == "completed"
            assert rpc("arrange.signal", {"key": event_type})["signalled"] == 0

    assert len(set(actual_threads)) == (2 if strategy == "new" else 1)

    async def verify_after_close():
        db = await open_core_app_db(database)
        try:
            for occurrence_id, thread in zip(ids, actual_threads):
                occurrence = await ArrangeManager(db.arrange_store).get_occurrence(occurrence_id)
                assert occurrence.status == "completed"
                goal_id = occurrence.result["payload"]["goal"]["id"]
                assert (await db.goal_store.get(goal_id)).thread_id == thread
        finally:
            await db.close()

    asyncio.run(verify_after_close())

def test_lb25_deleted_project_no_longer_has_active_delegations(tmp_path, monkeypatch, isolated_config_root):
    _write_jsonc_config(isolated_config_root)
    from lamtools_core.app.live_plugin_service import LiveTurnService

    async def reject(self, **kwargs):
        return {"ok": False, "code": "SESSION_BUSY", "error": "QA pre-acceptance rejection"}

    monkeypatch.setattr(LiveTurnService, "_deliver_message", reject)
    monkeypatch.setenv("LAMTOOLS_MEMORY_DREAMING", "0")

    def make_app():
        return create_core_agent_http_app(model_id="model-record", core_db=tmp_path/"core.db",
            data_dir=tmp_path/"data", work_root=tmp_path/"workspace")

    def calls(client, app):
        auth = {"Authorization": "Bearer " + app.state.sunday_api_key.read()}
        def post(op, body):
            return client.post("/api/sunday/v1/operations/conversation."+op, json=body, headers=auth)
        return post

    app = make_app()
    with TestClient(app) as client:
        post = calls(client, app)
        home = post("protagonist", {}).json()["thread_id"]
        def create(name):
            response = client.post("/api/core/projects", json={"work_root":str(tmp_path/name), "name":name})
            assert response.status_code in (200, 201), response.text
            return response.json()
        removed = create("Removed")
        kept = create("Kept")
        def submit(project, key):
            response = post("submit", {"thread_id":project["session"]["id"], "source_thread_id":home,
                "text":key, "client_message_id":key})
            assert response.status_code == 409, response.text
        def ledger(**kwargs):
            response = post("delegations", {"thread_id":home, **kwargs})
            assert response.status_code == 200, response.text
            return response.json()
        submit(removed, "old pending")
        submit(removed, "verified result")
        confirmed = ledger()["tasks"][0]["id"]
        assert post("confirm_outcome", {"thread_id":home, "delegation_id":confirmed,
            "kind":"completed", "summary":"Original verified result", "client_message_id":"final"}).status_code == 200
        submit(kept, "keep pending")
        submit(removed, "new pending")
        assert len(ledger(limit=1)["active_tasks"]) == 3
        deletion = client.delete("/api/core/projects/" + removed["project"]["id"])
        assert deletion.status_code in (200, 204), deletion.text
        state = ledger(limit=1)
        assert [x["summary"] for x in state["active_tasks"]] == ["keep pending"], state
        assert state["tasks"][0]["status"] == "cancelled"
        assert state["tasks"][0]["target_available"] is False
        assert state["active_tasks"][0]["target_available"] is True
        rows = {x["summary"]:x for x in ledger()["tasks"]}
        assert rows["old pending"]["status"] == "cancelled"
        assert rows["verified result"]["outcome_status"] == "confirmed"
        assert rows["verified result"]["status"] == "completed"
        assert len(state["recent_outcomes"]) == 1
        assert state["recent_outcomes"][0]["target_available"] is False

    app = make_app()
    with TestClient(app) as client:
        post = calls(client, app)
        state = post("delegations", {"thread_id":home, "limit":1}).json()
        assert [x["summary"] for x in state["active_tasks"]] == ["keep pending"]
        assert state["tasks"][0]["status"] == "cancelled"
        assert state["recent_outcomes"][0]["summary"] == "Original verified result"
