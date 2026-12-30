from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from lamtools_core.app.core_db import open_core_app_db
from lamtools_core.file_library.http import create_file_library_router


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["host", "missing", "legacy", "android"])
async def test_import_uses_the_receiving_host_directory(tmp_path, monkeypatch, source):
    from hashlib import sha256

    root = tmp_path / "project"
    root.mkdir()
    data = tmp_path / "core"
    data.mkdir()
    legacy = tmp_path / "instance" / "received"
    inbox = tmp_path / "host" / "received"
    relative = "2026-12-29/note.txt"
    content = b"actual file"
    decoy = b"wrong file!"
    assert len(content) == len(decoy)
    for directory in (legacy, inbox):
        (directory / "2026-12-29").mkdir(parents=True)
    (legacy / relative).write_bytes(decoy if source in {"host", "missing"} else content)
    monkeypatch.setenv("LAMTOOLS_HOME", str(legacy.parent))
    monkeypatch.delenv("SUNDAY_RECEIVED_ROOT", raising=False)
    receipt = {"receipt_id": "receipt", "from_peer": "phone", "name": "note.txt",
               "size": len(content), "relative": relative}
    if source in {"host", "missing"}:
        monkeypatch.setenv("SUNDAY_RECEIVED_ROOT", str(inbox))
        if source == "host":
            (inbox / relative).write_bytes(content)
    elif source == "android":
        key = sha256(b"phone:receipt").hexdigest()
        stage = data.parent / "file-library-stage"
        stage.mkdir()
        (stage / key).write_bytes(content)
        receipt.pop("relative")
        receipt["staging_key"] = key
        monkeypatch.setenv("SUNDAY_RECEIVED_ROOT", str(inbox))

    db = await open_core_app_db(data / "test.db")
    try:
        project, _ = await db.project_store.create(root)
        core = SimpleNamespace(project_store=db.project_store, artifact_store=db.artifact_store)
        app = FastAPI()
        app.include_router(create_file_library_router(lambda: core, data, lambda: None))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            url = f"/file-library/projects/{project.id}/received"
            response = await client.post(url, json=receipt)
            if source == "missing":
                assert response.status_code == 404, response.text
                assert not await db.artifact_store.list(project.id)
                return
            assert response.status_code == 200, response.text
            result = response.json()
            assert (root / result["file"]["path"]).read_bytes() == content
            assert result["received_revision"] == "sha256:" + sha256(content).hexdigest()
            assert (await client.post(url, json=receipt)).json() == result
            assert len(await db.artifact_store.list(project.id)) == 1
    finally:
        await db.close()

@pytest.mark.asyncio
@pytest.mark.parametrize("gate", ["root", "normalize", "historical_receipt"])
async def test_received_import_metadata_does_not_stall_core(tmp_path, monkeypatch, gate):
    import asyncio
    import threading
    from pathlib import Path
    from lamtools_core.file_library import http
    from lamtools_core.artifact import store as artifact_store_module

    root = tmp_path / "project"
    root.mkdir()
    data = tmp_path / "core"
    data.mkdir()
    inbox = tmp_path / "received"
    (inbox / "2026-12-29").mkdir(parents=True)
    (inbox / "2026-12-29/note.txt").write_bytes(b"hello")
    monkeypatch.setenv("SUNDAY_RECEIVED_ROOT", str(inbox))
    receipt = {"receipt_id": "receipt", "from_peer": "phone", "name": "note.txt",
               "size": 5, "relative": "2026-12-29/note.txt"}
    db = await open_core_app_db(data / "test.db")
    entered = threading.Event()
    release = threading.Event()
    progressed = []
    task = None
    try:
        project, _ = await db.project_store.create(root)
        app = FastAPI()
        app.include_router(create_file_library_router(lambda: db, data, lambda: None))

        @app.get("/independent")
        async def independent():
            return {"id": (await db.project_store.get(project.id)).id}

        real_resolve = Path.resolve
        real_normalize = http._normalize_path
        real_content_exists = artifact_store_module._content_exists
        probes = []
        root_probe_threads = []
        loop_thread = threading.get_ident()

        def block():
            if not entered.is_set():
                entered.set()
                progressed.append(release.wait(2))

        def slow_resolve(path, *args, **kwargs):
            if gate == "root" and path == root:
                root_probe_threads.append(threading.get_ident())
                block()
            return real_resolve(path, *args, **kwargs)

        def slow_normalize(*args, **kwargs):
            if gate == "normalize":
                block()
            return real_normalize(*args, **kwargs)

        def record_probe(record):
            probes.append(record.path)
            return real_content_exists(record)

        monkeypatch.setattr(Path, "resolve", slow_resolve)
        monkeypatch.setattr(http, "_normalize_path", slow_normalize)
        if gate == "historical_receipt":
            monkeypatch.setattr(artifact_store_module, "_content_exists", record_probe)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            url = f"/file-library/projects/{project.id}/received"
            task = asyncio.create_task(client.post(url, json=receipt))
            if gate != "historical_receipt":
                while not entered.is_set() and not task.done():
                    await asyncio.sleep(.005)
                assert entered.is_set(), "must exercise slow metadata"
                assert (await client.get("/independent")).json() == {"id": project.id}
                release.set()
            response = await task
            assert response.status_code == 200, response.text
            result = response.json()
            target = root / result["file"]["path"]
            assert target.read_bytes() == b"hello"
            if gate == "historical_receipt":
                target.unlink()
                assert (await client.post(url, json=receipt)).json() == result
                assert probes == [], "historical receipt should not probe live file availability"
                monkeypatch.setattr(artifact_store_module, "_content_exists", real_content_exists)
                assert (await db.artifact_store.get(result["artifact_id"])).availability == "missing"
            else:
                assert progressed == [True], "incoming file metadata blocked independent Core request"
                if gate == "root":
                    assert root_probe_threads and loop_thread not in root_probe_threads
            assert len(await db.artifact_store.list(project.id)) == 1
    finally:
        release.set()
        if task:
            await asyncio.gather(task, return_exceptions=True)
        await db.close()
