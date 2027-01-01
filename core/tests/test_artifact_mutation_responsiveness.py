import asyncio
import threading
from pathlib import Path

import pytest

from lamtools_core.app.core_db import open_core_app_db


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["register", "favorite", "tags", "usage", "use", "rating", "folder"])
async def test_artifact_mutations_release_writer_before_disk_probe(tmp_path, monkeypatch, operation):
    root = tmp_path / "work"
    db = await open_core_app_db(tmp_path / "core.db")
    entered = threading.Event()
    release = threading.Event()
    progressed = []
    task = None
    try:
        project, _ = await db.project_store.create(root)
        target = root / "report.txt"
        target.write_bytes(b"report")
        store = db.artifact_store

        async def register():
            return await store.register(project_id=project.id, work_root=root, path=target.name, kind="file")
        record = await register()
        original = Path.is_file

        def blocked(path):
            if path == target and not entered.is_set():
                entered.set()
                progressed.append(release.wait(2))
            return original(path)

        monkeypatch.setattr(Path, "is_file", blocked)
        calls = {
            "register": register,
            "favorite": lambda: store.set_favorite(record.artifact_id, True),
            "tags": lambda: store.set_tags(record.artifact_id, ["tag"]),
            "usage": lambda: store.set_usage(record.artifact_id, {"entry": "test"}),
            "use": lambda: store.record_use([record.artifact_id], used_in="test"),
            "rating": lambda: store.set_rating(record.artifact_id, 4),
            "folder": lambda: store.set_folder(record.artifact_id, "folder"),
        }
        task = asyncio.create_task(calls[operation]())
        while not entered.is_set() and not task.done():
            await asyncio.sleep(.005)
        assert entered.is_set()
        # A real, independent write shares the SQLite writer coordinator.
        # It must complete even while the artifact availability check waits.
        other, _ = await db.project_store.create(tmp_path / "other")
        assert other.id != project.id
        release.set()
        result = await task
        result = result[0] if operation == "use" else result
        assert result.artifact_id == record.artifact_id
        assert result.availability == "available"
        assert progressed == [True], "read-only disk probe blocked unrelated Core writes"
        assert (await store.get(record.artifact_id)).to_dict() == result.to_dict()
    finally:
        release.set()
        if task:
            await asyncio.gather(task, return_exceptions=True)
        await db.close()


@pytest.mark.asyncio
async def test_favorite_rpc_preserves_saved_change_when_file_disappears_during_response(tmp_path, monkeypatch):
    from lamtools_core.app.http_agent_app import _register_core_artifact_operations
    from lamtools_core.app.operation_catalog import OperationCatalog

    db = await open_core_app_db(tmp_path / "core.db")
    root = tmp_path / "work"
    entered = threading.Event()
    release = threading.Event()
    progressed = []
    task = None
    try:
        project, _ = await db.project_store.create(root)
        target = root / "report.txt"
        target.write_bytes(b"report")
        store = db.artifact_store
        record = await store.register(project_id=project.id, work_root=root, path=target.name, kind="file")
        catalog = OperationCatalog()
        _register_core_artifact_operations(catalog, project_store=db.project_store, artifact_store=store)
        original = Path.is_file
        probes = 0

        def blocked(path):
            nonlocal probes
            if path == target:
                probes += 1
                if probes == 2:  # first is the RPC ownership lookup
                    entered.set()
                    progressed.append(release.wait(2))
            return original(path)

        monkeypatch.setattr(Path, "is_file", blocked)
        task = asyncio.create_task(catalog.execute("artifact.favorite", {
            "project_id": project.id, "artifact_id": record.artifact_id, "favorite": True,
        }))
        while not entered.is_set() and not task.done():
            await asyncio.sleep(.005)
        assert entered.is_set()
        # A separate writer can commit while the reply waits for disk.
        await db.project_store.create(tmp_path / "other")
        target.unlink()
        release.set()
        reply = await task
        assert reply.status == "ok", reply.payload
        assert reply.payload["artifact"]["favorite"] is True
        assert reply.payload["artifact"]["availability"] == "missing"
        assert progressed == [True]
        persisted = await store.get(record.artifact_id)
        assert persisted.favorite and persisted.availability == "missing"
    finally:
        release.set()
        if task:
            await asyncio.gather(task, return_exceptions=True)
        await db.close()
