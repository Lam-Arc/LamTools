from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path

import pytest

from lamtools_core.app.core_db import open_core_app_db


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["get", "list", "list_all", "list_page", "content_path", "stats", "stats_all"])
async def test_artifact_read_keeps_slow_disk_off_the_event_loop(tmp_path, monkeypatch, operation):
    root = tmp_path / "work"
    root.mkdir()
    target = root / "report.txt"
    target.write_bytes(b"report")
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        project, _ = await db.project_store.create(root)
        store = db.artifact_store
        record = await store.register(project_id=project.id, work_root=root, path=target.name, kind="file_change")
        original = Path.is_file
        loop_thread = threading.get_ident()
        probe_threads = []

        def slow_file_probe(path):
            if path == target:
                probe_threads.append(threading.get_ident())
                time.sleep(0.035)
            return original(path)

        monkeypatch.setattr(Path, "is_file", slow_file_probe)
        if operation == "get":
            assert (await store.get(record.artifact_id)).availability == "available"
        elif operation in ("list", "list_all"):
            records = await (store.list(project.id) if operation == "list" else store.list_all())
            assert [row.artifact_id for row in records] == [record.artifact_id]
            assert records[0].availability == "available"
        elif operation == "list_page":
            page = await store.list_page(project.id)
            assert page["artifacts"][0]["artifact_id"] == record.artifact_id
            assert page["artifacts"][0]["availability"] == "available"
        elif operation == "content_path":
            assert await store.content_path(record.artifact_id) == target
        else:
            result = await (store.stats(project.id) if operation == "stats" else store.stats_all())
            assert result == {"count": 1, "bytes": 6}
        assert probe_threads
        assert loop_thread not in probe_threads
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_artifact_page_does_not_pause_other_tasks_during_disk_probe(tmp_path, monkeypatch):
    root = tmp_path / "work"
    root.mkdir()
    target = root / "report.txt"
    target.write_bytes(b"report")
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        project, _ = await db.project_store.create(root)
        store = db.artifact_store
        await store.register(project_id=project.id, work_root=root, path=target.name, kind="file_change")
        original = Path.is_file
        loop = asyncio.get_running_loop()
        probe_started = asyncio.Event()
        release = threading.Event()
        other_task_ran_during_probe = False

        def blocked_probe(path):
            if path == target:
                loop.call_soon_threadsafe(probe_started.set)
                release.wait(0.5)
            return original(path)

        monkeypatch.setattr(Path, "is_file", blocked_probe)
        listing = asyncio.create_task(store.list_page(project.id))
        try:
            await asyncio.wait_for(probe_started.wait(), 2)
            # A real other Core database operation should be serviced while
            # the availability check is waiting on a slow filesystem.
            assert await db.project_store.get(project.id) is not None
            other_task_ran_during_probe = not listing.done()
        finally:
            release.set()
            assert (await listing)["artifacts"]
        assert other_task_ran_during_probe
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_stats_preserve_legacy_reference_count_and_probe_files_once(tmp_path, monkeypatch):
    from lamtools_core.app.core_db import CoreAttachment

    root = tmp_path / "work"
    root.mkdir()
    ordinary = root / "report.txt"
    ordinary.write_bytes(b"report")
    uploaded = tmp_path / "old-upload.bin"
    uploaded.write_bytes(b"legacy")
    deleted = root / "deleted.txt"
    deleted.write_bytes(b"deleted")
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        project, _ = await db.project_store.create(root)
        store = db.artifact_store
        async with store.session_factory() as session:
            session.add(CoreAttachment(
                id="old-upload", session_id="old-session", filename=uploaded.name,
                mime_type="application/octet-stream", size=6, storage_path=str(uploaded),
                preview_type="file",
            ))
            await session.commit()
        async def register(path):
            return await store.register(project_id=project.id, work_root=root, path=path, kind="file")
        await register(ordinary.name)
        old = await register("attachment://old-upload")
        assert await store.content_path(old.artifact_id) == uploaded
        await register("attachment://missing-upload")
        await register("missing.txt")
        await register("https://example.invalid/report")
        removed = await register(deleted.name)
        await store.soft_remove([removed.artifact_id], project_id=project.id)
        original = Path.is_file
        checked = []

        def counted(path):
            if path in (ordinary, uploaded, deleted):
                checked.append(path)
            return original(path)

        monkeypatch.setattr(Path, "is_file", counted)
        assert await store.stats(project.id) == {"count": 5, "bytes": 12}
        assert checked.count(ordinary) == checked.count(uploaded) == 1
        assert deleted not in checked
        uploaded.unlink()
        assert await store.stats_all() == {"count": 5, "bytes": 6}
    finally:
        await db.close()
