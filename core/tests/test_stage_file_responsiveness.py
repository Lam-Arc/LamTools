import asyncio
import threading
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from lamtools_core.app import open_core_app_db
from lamtools_core.http import create_core_router


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["tree", "exists", "raw"])
async def test_stage_file_access_does_not_block_core(tmp_path, monkeypatch, operation):
    db = await open_core_app_db(tmp_path / "core.db")
    release = threading.Event()
    entered = threading.Event()
    progressed = []
    task = None
    try:
        root = tmp_path / "workspace"
        project, _ = await db.project_store.create(root)
        source = root / "report.txt"
        source.write_bytes(b"report")
        app = FastAPI()
        app.include_router(create_core_router(project_store=db.project_store), prefix="/api/core")
        real_iterdir = Path.iterdir
        real_resolve = Path.resolve

        def block():
            if not entered.is_set():
                entered.set()
                progressed.append(release.wait(2))

        def slow_iterdir(path):
            if operation == "tree" and path == root:
                block()
            return real_iterdir(path)

        def slow_resolve(path, *args, **kwargs):
            if operation != "tree" and path == source:
                block()
            return real_resolve(path, *args, **kwargs)

        monkeypatch.setattr(Path, "iterdir", slow_iterdir)
        monkeypatch.setattr(Path, "resolve", slow_resolve)
        endpoint = f"/api/core/projects/{project.id}/files"
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            if operation == "tree":
                request = client.get(endpoint)
            else:
                request = client.get(f"{endpoint}/{operation}", params={"path": source.name})
            task = asyncio.create_task(request)
            while not entered.is_set() and not task.done():
                await asyncio.sleep(.005)
            assert entered.is_set(), "must reach the slow filesystem operation"
            other = await client.get(f"/api/core/projects/{project.id}")
            assert other.status_code == 200
            release.set()
            response = await task
            assert response.status_code == 200, response.text
            if operation == "tree":
                assert any(row["name"] == source.name for row in response.json()["entries"])
            elif operation == "exists":
                assert response.json() == {"exists": True}
            else:
                assert response.content == b"report"
            assert progressed == [True], "slow file access blocked an independent Core request"

            if operation == "tree":
                assert (await client.get(endpoint, params={"path": "../"})).status_code == 403
                assert (await client.get(endpoint, params={"path": source.name})).status_code == 400
            else:
                path = f"{endpoint}/{operation}"
                assert (await client.get(path, params={"path": "../outside.txt"})).status_code == 403
                missing = await client.get(path, params={"path": "missing.txt"})
                if operation == "exists":
                    assert missing.json() == {"exists": False}
                else:
                    assert missing.status_code == 404
    finally:
        release.set()
        if task:
            await asyncio.gather(task, return_exceptions=True)
        await db.close()

