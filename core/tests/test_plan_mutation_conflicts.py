import asyncio
import threading
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from lamtools_core.app import open_core_app_db
from lamtools_core.app import plan_library
from lamtools_core.http import create_core_router


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["rename", "move", "delete"])
async def test_plan_mutations_do_not_race_editor_save(tmp_path, monkeypatch, operation):
    db = await open_core_app_db(tmp_path / "core.db")
    entered = threading.Event()
    release = threading.Event()
    saved = None
    try:
        root = tmp_path / "workspace"
        project, _ = await db.project_store.create(root)
        entry = plan_library.create_plan(root, "original")
        plan_library.create_folder(root, "archive")
        original = root / entry["path"]
        real_replace = plan_library.os.replace

        def blocked_replace(source, target):
            if Path(target) == original:
                entered.set()
                assert release.wait(5), "test did not release editor save"
            return real_replace(source, target)

        monkeypatch.setattr(plan_library.os, "replace", blocked_replace)
        app = FastAPI()
        app.include_router(create_core_router(project_store=db.project_store), prefix="/api/core")
        base = f"/api/core/projects/{project.id}"
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            async def mutate():
                if operation == "rename":
                    return await client.post(base + "/plan-library/rename", json={"path": entry["path"], "name": "renamed"})
                if operation == "move":
                    return await client.post(base + "/plan-library/move", json={"path": entry["path"], "folder": "archive"})
                return await client.delete(base + "/plan-library", params={"path": entry["path"]})

            saved = asyncio.create_task(client.put(base + "/files/content", params={"path": entry["path"]},
                                                   json={"content": "# Editor update\n", "expected_revision": entry["revision"]}))
            while not entered.is_set() and not saved.done():
                await asyncio.sleep(.005)
            assert entered.is_set(), "must reach atomic publication while holding editor lease"
            conflict = await mutate()
            release.set()
            assert (await saved).status_code == 200
            assert conflict.status_code == 409, conflict.text
            assert original.read_text(encoding="utf-8") == "# Editor update\n"
            retried = await mutate()
            assert retried.status_code == 200, retried.text
            assert not original.exists()
            if operation != "delete":
                target = root / retried.json()["entry"]["path"]
                assert target.read_text(encoding="utf-8") == "# Editor update\n"
            assert not list(original.parent.glob(".plan-*.tmp"))
    finally:
        release.set()
        if saved:
            await asyncio.gather(saved, return_exceptions=True)
        await db.close()
