from __future__ import annotations

import asyncio
import threading
from pathlib import Path

import pytest

from lamtools_core.app.core_db import open_core_app_db
from lamtools_core.artifact.store import UPLOAD_DIRNAME


@pytest.mark.asyncio
async def test_upload_does_not_block_other_core_operations(tmp_path, monkeypatch):
    root = tmp_path / "work"
    root.mkdir()
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        project, _ = await db.project_store.create(root)
        target = root / UPLOAD_DIRNAME / "report.bin"
        original = Path.open
        loop = asyncio.get_running_loop()
        entered = asyncio.Event()
        release = threading.Event()
        writer_finished_waiting = threading.Event()
        def slow_write(path, mode="r", *args, **kwargs):
            if path == target and mode in ("wb", "xb"):
                loop.call_soon_threadsafe(entered.set)
                release.wait(1)
                writer_finished_waiting.set()
            return original(path, mode, *args, **kwargs)

        monkeypatch.setattr(Path, "open", slow_write)
        upload = asyncio.create_task(db.artifact_store.upload(
            project_id=project.id, work_root=root, name=target.name, content=b"report",
        ))
        try:
            await asyncio.wait_for(entered.wait(), 3)
            assert await db.project_store.get(project.id) is not None
            assert not writer_finished_waiting.is_set()
        finally:
            release.set()
            record = await upload
        assert record.availability == "available"
        assert target.read_bytes() == b"report"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_upload_never_overwrites_file_created_after_name_selection(tmp_path, monkeypatch):
    root = tmp_path / "work"
    root.mkdir()
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        project, _ = await db.project_store.create(root)
        target = root / UPLOAD_DIRNAME / "report.bin"
        original = Path.open
        raced = False
        def race(path, mode="r", *args, **kwargs):
            nonlocal raced
            if path == target and mode in ("wb", "xb") and not raced:
                raced = True
                with original(path, "wb") as other_writer:
                    other_writer.write(b"external file")
            return original(path, mode, *args, **kwargs)

        monkeypatch.setattr(Path, "open", race)
        record = await db.artifact_store.upload(
            project_id=project.id, work_root=root, name=target.name, content=b"upload",
        )
        assert raced
        assert target.read_bytes() == b"external file"
        assert record.name == "report (2).bin"
        assert (target.parent / record.name).read_bytes() == b"upload"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_concurrent_same_name_uploads_preserve_every_file_and_record(tmp_path):
    root = tmp_path / "work"
    root.mkdir()
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        project, _ = await db.project_store.create(root)
        data = [f"payload-{i}".encode() for i in range(8)]
        records = await asyncio.gather(*(db.artifact_store.upload(
            project_id=project.id, work_root=root, name="report.bin", content=content,
        ) for content in data))
        assert len({r.artifact_id for r in records}) == len(data)
        assert len({r.name for r in records}) == len(data)
        for record, content in zip(records, data):
            assert (root / UPLOAD_DIRNAME / record.name).read_bytes() == content
        assert (await db.artifact_store.stats(project.id))["count"] == len(data)
    finally:
        await db.close()
