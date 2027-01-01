import asyncio
import threading
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from lamtools_core.app import open_core_app_db, plan_library
from lamtools_core.http import create_core_router, routes


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", [
    "create", "import", "create-folder", "delete-folder",
    "rename", "move", "favorite", "meta", "delete",
])
async def test_plan_mutation_does_not_block_independent_core_request(tmp_path, monkeypatch, operation):
    db = await open_core_app_db(tmp_path / "core.db")
    release, entered = threading.Event(), threading.Event()
    progressed = []
    task = None
    try:
        root = tmp_path / "workspace"
        project, _ = await db.project_store.create(root)
        other, _ = await db.project_store.create(tmp_path / "independent")
        entry = plan_library.create_plan(root, "original")
        plan_library.create_folder(root, "archive")
        source = root / "source.md"
        source.write_text("# Imported\n", encoding="utf-8")

        def block():
            if not entered.is_set():
                entered.set()
                progressed.append(release.wait(1.5))

        names = {
            "create": "create_plan", "import": "import_plan",
            "create-folder": "create_folder", "delete-folder": "delete_folder",
            "rename": "rename_plan", "move": "move_plan",
            "favorite": "set_plan_favorite", "meta": "set_plan_meta",
        }
        if operation == "delete":
            original = Path.unlink
            def slow(path, *args, **kwargs):
                if path == root / entry["path"]:
                    block()
                return original(path, *args, **kwargs)
            monkeypatch.setattr(Path, "unlink", slow)
        else:
            name = names[operation]
            original = getattr(routes, name)
            def slow(*args, **kwargs):
                block()
                return original(*args, **kwargs)
            monkeypatch.setattr(routes, name, slow)

        app = FastAPI()
        app.include_router(create_core_router(project_store=db.project_store), prefix="/api/core")
        base = f"/api/core/projects/{project.id}/plan-library"
        requests = {
            "create": ("POST", "/files", {"name": "new"}),
            "import": ("POST", "/import", {"path": str(source), "folder": "archive"}),
            "create-folder": ("POST", "/folders", {"path": "new-folder"}),
            "delete-folder": ("DELETE", "/folders", {"path": plan_library.PLAN_LIBRARY_DIRNAME + "/archive"}),
            "rename": ("POST", "/rename", {"path": entry["path"], "name": "renamed"}),
            "move": ("POST", "/move", {"path": entry["path"], "folder": "archive"}),
            "favorite": ("POST", "/favorite", {"path": entry["path"], "favorite": True}),
            "meta": ("POST", "/meta", {"path": entry["path"], "summary": "summary"}),
            "delete": ("DELETE", "", {"path": entry["path"]}),
        }
        method, suffix, payload = requests[operation]
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            task = asyncio.create_task(client.request(method, base + suffix, **({"params": payload} if method == "DELETE" else {"json": payload})))
            while not entered.is_set() and not task.done():
                await asyncio.sleep(.005)
            assert entered.is_set(), "must enter the disk operation"
            response = await client.get(f"/api/core/projects/{other.id}")
            assert response.status_code == 200
            release.set()
            result = await task
            assert result.status_code == 200, result.text
            assert progressed == [True], "independent request waited for plan mutation"
            if operation == "import":
                assert source.read_text(encoding="utf-8") == "# Imported\n"
                assert (root / result.json()["entry"]["path"]).read_bytes() == source.read_bytes()
            if operation == "delete":
                assert not (root / entry["path"]).exists()
            if operation == "favorite":
                assert result.json()["entry"]["favorite"] is True
            if operation == "meta":
                assert result.json()["entry"]["summary"] == "summary"
    finally:
        release.set()
        if task:
            await asyncio.gather(task, return_exceptions=True)
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["create", "import"])
async def test_new_plan_publication_shares_existing_path_mutation_lease(tmp_path, monkeypatch, operation):
    db = await open_core_app_db(tmp_path / "core.db")
    release, entered = threading.Event(), threading.Event()
    task = None
    try:
        root = tmp_path / "workspace"
        project, _ = await db.project_store.create(root)
        entry = plan_library.create_plan(root, "original")
        dest = plan_library.plan_library_root(root) / "new.md"
        source = root / "new.md"
        source.write_text("# Imported\n", encoding="utf-8")
        real_publish = plan_library._publish_plan_bytes

        def slow_publish(target, *args, **kwargs):
            if target == dest:
                entered.set()
                assert release.wait(3)
            return real_publish(target, *args, **kwargs)

        monkeypatch.setattr(plan_library, "_publish_plan_bytes", slow_publish)
        app = FastAPI()
        app.include_router(create_core_router(project_store=db.project_store), prefix="/api/core")
        base = f"/api/core/projects/{project.id}/plan-library"
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            task = asyncio.create_task(client.post(base + ("/files" if operation == "create" else "/import"),
                 json={"name": "new"} if operation == "create" else {"path": str(source)}))
            while not entered.is_set() and not task.done():
                await asyncio.sleep(.005)
            assert entered.is_set()
            conflict = await client.post(base + "/rename", json={"path": entry["path"], "name": "new"})
            release.set()
            published = await task
            assert conflict.status_code == 409, conflict.text
            assert published.status_code == 200, published.text
            assert (root / entry["path"]).exists()
            assert dest.is_file()
            assert not list(dest.parent.glob(".plan-*.tmp"))
    finally:
        release.set()
        if task:
            await asyncio.gather(task, return_exceptions=True)
        await db.close()
