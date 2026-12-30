"""The filesystem picker and plan index must not stall the shared Core loop."""
import asyncio
import os
import threading
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from lamtools_core.app import open_core_app_db
from lamtools_core.app.plan_library import plan_library_root
from lamtools_core.http import create_core_router


@pytest.mark.asyncio
@pytest.mark.parametrize("gate", ["drive", "directory_stat", "directory_scan", "plan_read"])
async def test_slow_filesystem_read_does_not_stall_core(tmp_path, monkeypatch, gate):
    if gate == "drive" and os.name != "nt":
        pytest.skip("drive root enumeration is Windows-specific")
    db = await open_core_app_db(tmp_path / "core.db")
    entered = threading.Event()
    release = threading.Event()
    progressed = []
    task = None
    try:
        project, _, _ = await db.project_store.create_with_initial_session(tmp_path / "workspace", name="Workspace")
        root = Path(project.work_root)
        folder = root / "pick"
        folder.mkdir()
        (folder / "child").mkdir()
        (folder / "example.txt").write_text("hello", encoding="utf-8")
        plan_dir = plan_library_root(root)
        plan_dir.mkdir()
        plan = plan_dir / "example.md"
        plan.write_text("# Example plan", encoding="utf-8")
        app = FastAPI()
        app.include_router(create_core_router(project_store=db.project_store))

        def block():
            if not entered.is_set():
                entered.set()
                progressed.append(release.wait(2))

        real_exists = Path.exists
        real_scan = os.scandir
        real_read = Path.read_text

        def slow_exists(path, *args, **kwargs):
            if gate == "drive" and path.drive and path == Path(path.anchor):
                block()
                # Synthetic drive inventory: no actual external disk access.
                return path.drive == tmp_path.drive
            if gate == "directory_stat" and path == folder:
                block()
            return real_exists(path, *args, **kwargs)

        def slow_scan(path="."):
            if gate == "directory_scan" and Path(path) == folder:
                block()
            return real_scan(path)

        def slow_read(path, *args, **kwargs):
            if gate == "plan_read" and path == plan:
                block()
            return real_read(path, *args, **kwargs)

        monkeypatch.setattr(Path, "exists", slow_exists)
        monkeypatch.setattr(os, "scandir", slow_scan)
        monkeypatch.setattr(Path, "read_text", slow_read)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            if gate == "plan_read":
                request = client.get(f"/projects/{project.id}/plan-library")
            elif gate == "drive":
                request = client.get("/browse-directory")
            else:
                request = client.get("/browse-directory", params={"path": str(folder)})
            task = asyncio.create_task(request)
            while not entered.is_set() and not task.done():
                await asyncio.sleep(.005)
            assert entered.is_set()
            independent = await client.get(f"/projects/{project.id}")
            assert independent.status_code == 200 and independent.json()["id"] == project.id
            release.set()
            result = await task
            assert result.status_code == 200, result.text
            assert progressed == [True], "filesystem read blocked unrelated Core request"
            if gate == "plan_read":
                assert [entry["title"] for entry in result.json()["entries"]] == ["Example plan"]
            elif gate == "drive":
                assert [entry["name"] for entry in result.json()["entries"]] == [tmp_path.drive]
            else:
                assert [entry["name"] for entry in result.json()["entries"]] == ["child", "example.txt"]
                assert result.json()["path"] == str(folder)
    finally:
        release.set()
        if task:
            await asyncio.gather(task, return_exceptions=True)
        await db.close()

@pytest.mark.asyncio
async def test_directory_picker_preserves_invalid_path_errors(tmp_path):
    file = tmp_path / "file.txt"
    file.write_text("not a directory", encoding="utf-8")
    app = FastAPI()
    app.include_router(create_core_router())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        missing = await client.get("/browse-directory", params={"path": str(tmp_path / "missing")})
        assert missing.status_code == 404
        assert missing.json()["detail"] == "Path not found"
        not_dir = await client.get("/browse-directory", params={"path": str(file)})
        assert not_dir.status_code == 400
        assert not_dir.json()["detail"] == "Path is not a directory"
