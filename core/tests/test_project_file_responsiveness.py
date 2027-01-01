import asyncio
import threading
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from lamtools_core.app import open_core_app_db
from lamtools_core.file_library import http
from lamtools_core.library.service import LibraryFileService


@pytest.mark.asyncio
@pytest.mark.parametrize("gate", ["root", "normalize", "copy_stat"])
async def test_project_file_slow_metadata_does_not_block_other_requests(tmp_path, monkeypatch, gate):
    core = await open_core_app_db(tmp_path / "core.db")
    root = tmp_path / "workspace"
    entered = threading.Event()
    release = threading.Event()
    progressed = []
    task = None
    try:
        project, _ = await core.project_store.create(root)
        source = root / "original.txt"
        source.write_bytes(b"original")
        dest = root / "dest"
        dest.mkdir()
        service = LibraryFileService(None, None)
        app = FastAPI()
        app.include_router(http.create_file_library_router(lambda: core, tmp_path, lambda: service))

        @app.get("/independent")
        async def independent():
            return {"id": (await core.project_store.get(project.id)).id}

        def block():
            if not entered.is_set():
                entered.set()
                progressed.append(release.wait(2))

        real_resolve = Path.resolve
        real_normalize = http._normalize_path
        real_is_file = Path.is_file

        def slow_resolve(path, *args, **kwargs):
            if gate == "root" and path == root:
                block()
            return real_resolve(path, *args, **kwargs)

        def slow_normalize(*args, **kwargs):
            if gate == "normalize":
                block()
            return real_normalize(*args, **kwargs)

        def slow_is_file(path, *args, **kwargs):
            if gate == "copy_stat" and path == source:
                block()
            return real_is_file(path, *args, **kwargs)

        monkeypatch.setattr(Path, "resolve", slow_resolve)
        monkeypatch.setattr(http, "_normalize_path", slow_normalize)
        monkeypatch.setattr(Path, "is_file", slow_is_file)
        endpoint = f"/file-library/projects/{project.id}"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            if gate == "copy_stat":
                request = client.post(endpoint + "/action", json={
                    "action": "copy", "paths": ["original.txt"], "directory": "dest",
                })
            else:
                request = client.get(endpoint + "/rename-capability", params={"path": "original.txt"})
            task = asyncio.create_task(request)
            while not entered.is_set() and not task.done():
                await asyncio.sleep(.005)
            assert entered.is_set(), "must exercise the slow metadata operation"
            assert (await client.get("/independent")).json() == {"id": project.id}
            release.set()
            response = await task
            assert response.status_code == 200, response.text
            assert progressed == [True], "file metadata blocked an independent Core request"
            if gate == "copy_stat":
                assert response.json()["ok"] == 1
                assert (dest / source.name).read_bytes() == b"original"
                assert source.read_bytes() == b"original"
            else:
                assert response.json()["supported"] is True
    finally:
        release.set()
        if task:
            await asyncio.gather(task, return_exceptions=True)
        await core.close()
