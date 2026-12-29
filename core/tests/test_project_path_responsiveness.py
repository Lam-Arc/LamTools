import asyncio
import threading
from pathlib import Path

import pytest

from lamtools_core.app import open_core_app_db
from lamtools_core.app.http_agent_app import _register_core_project_operations
from lamtools_core.app.operation_catalog import OperationCatalog


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["project.create", "project.resolve", "project.agents_md.get", "project.agents_md.update"])
async def test_slow_project_path_does_not_block_other_requests(tmp_path, monkeypatch, operation):
    db = await open_core_app_db(tmp_path / "core.db")
    root = tmp_path / "workspace"
    try:
        project, _ = await db.project_store.create(root, name="Workspace")
        await db.project_store.write_agents_md(project.id, "old")
        catalog = OperationCatalog()
        _register_core_project_operations(catalog, project_store=db.project_store)
        target = tmp_path / "new-workspace" if operation == "project.create" else root
        entered = threading.Event()
        release = threading.Event()
        progressed = []
        original = Path.resolve

        def slow_resolve(path, *args, **kwargs):
            if path == target and not entered.is_set():
                entered.set()
                progressed.append(release.wait(2))
            return original(path, *args, **kwargs)

        monkeypatch.setattr(Path, "resolve", slow_resolve)
        payload = {"work_root": str(target), "project_id": project.id, "content": "new"}
        task = asyncio.create_task(catalog.execute(operation, payload))
        try:
            while not entered.is_set() and not task.done():
                await asyncio.sleep(.005)
            assert entered.is_set(), "test must exercise the directory access"
            other = await catalog.execute("project.get", {"project_id": project.id})
            assert other.status == "ok"
            release.set()
            result = await task
            assert result.status == "ok", result.payload
            assert progressed == [True], "slow filesystem operation blocked an independent project request"
            if operation == "project.create":
                assert target.is_dir()
                assert result.payload["project"]["work_root"] == str(target)
            elif operation == "project.resolve":
                assert result.payload["project"]["id"] == project.id
            elif operation == "project.agents_md.get":
                assert result.payload["agents_md"]["content"] == "old"
            else:
                assert (root / "AGENTS.md").read_text(encoding="utf8") == "new"
        finally:
            release.set()
            await asyncio.gather(task, return_exceptions=True)
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_instruction_write_drains_before_cancelled_caller_and_next_read(tmp_path, monkeypatch):
    from lamtools_core.app import project_store

    db = await open_core_app_db(tmp_path / "core.db")
    entered = threading.Event()
    release = threading.Event()
    original = project_store.write_workspace_agents_md

    def slow_write(root, content):
        entered.set()
        if not release.wait(3):
            raise TimeoutError("test gate not released")
        return original(root, content)

    tasks = []
    try:
        project, _ = await db.project_store.create(tmp_path / "workspace")
        await db.project_store.write_agents_md(project.id, "old")
        monkeypatch.setattr(project_store, "write_workspace_agents_md", slow_write)
        writer = asyncio.create_task(db.project_store.write_agents_md(project.id, "new"))
        tasks.append(writer)
        assert await asyncio.to_thread(entered.wait, 2)
        writer.cancel()
        await asyncio.sleep(0)
        reader = asyncio.create_task(db.project_store.read_agents_md(project.id))
        tasks.append(reader)
        await asyncio.sleep(.05)
        assert not writer.done()
        assert not reader.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await writer
        assert await reader == {"content": "new", "exists": True}
    finally:
        release.set()
        await asyncio.gather(*tasks, return_exceptions=True)
        await db.close()
