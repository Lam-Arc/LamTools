"""Exercise the actual Core process panel RPCs against a real owned process."""
import asyncio
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from lamtools_core.app import open_core_app_db
from lamtools_core.app.core_session_store import CoreDbSessionStore
from lamtools_core.app.live.context import CoreLiveContext, CoreLiveOperationHost
from lamtools_core.app.operation_catalog import OperationCatalog
from lamtools_core.runtime import RuntimeTaskRegistry
from lamtools_core.runtime.background_processes import BackgroundProcessRegistry
from lamtools_core.runtime.persistent_process_store import PersistentProcessStore


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["process.list", "process.log", "process.forget"])
@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
async def test_process_panel_slow_io_does_not_block_another_project(tmp_path, monkeypatch, operation, newline):
    db = await open_core_app_db(tmp_path / "core.db")
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    entered, release = threading.Event(), threading.Event()
    progressed = []
    task = None
    try:
        _, thread, _ = await db.project_store.create_with_initial_session(tmp_path / "task")
        other, _, _ = await db.project_store.create_with_initial_session(tmp_path / "other")
        log = tmp_path / "out.log"
        log.write_text("old\n" * 200 + "last line\n", encoding="utf-8", newline=newline)
        store = PersistentProcessStore(tmp_path / "processes.json")
        registry = BackgroundProcessRegistry(store=store)
        registry.register(process, session_id=thread.id, run_id="run", work_root=tmp_path,
                          persistent=True, stdout_log=str(log))
        host = CoreLiveOperationHost(session_factory=db.session_factory, persistence=db.persistence,
            session_store=CoreDbSessionStore(lambda: db), session_actors=db.session_actors,
            hub=SimpleNamespace(publish=AsyncMock()),
            runtime_task_registry=RuntimeTaskRegistry(background_process_registry=registry))
        ctx = CoreLiveContext(operations=OperationCatalog(), host=host)

        def slow():
            entered.set()
            progressed.append(release.wait(1.5))

        if operation == "process.list":
            original = registry.list_status
            def list_status(*args, **kwargs):
                slow()
                return original(*args, **kwargs)
            monkeypatch.setattr(registry, "list_status", list_status)
        elif operation == "process.log":
            original = Path.open
            def open_log(path, *args, **kwargs):
                if path == log:
                    slow()
                return original(path, *args, **kwargs)
            monkeypatch.setattr(Path, "open", open_log)
        else:
            process.terminate()
            await asyncio.to_thread(process.wait, 5)
            original = store.save
            def save(records):
                slow()
                return original(records)
            monkeypatch.setattr(store, "save", save)

        task = asyncio.create_task(host.execute(operation, request_id=1,
            params={"thread_id": thread.id, "pid": process.pid, "max_bytes": 256}, context=ctx))
        while not entered.is_set() and not task.done():
            await asyncio.sleep(.005)
        assert entered.is_set()
        assert (await db.project_store.get(other.id)).id == other.id
        release.set()
        response = (await task).response
        assert "error" not in response, response
        assert progressed == [True], "process panel blocked another project's database query"
        result = response["result"]
        if operation == "process.list":
            assert [p["pid"] for p in result["processes"]] == [process.pid]
        elif operation == "process.log":
            assert result["truncated"] and result["content"].endswith("last line" + newline)
        else:
            assert result["removed"] and store.load() == []
    finally:
        release.set()
        if task:
            await asyncio.gather(task, return_exceptions=True)
        if process.poll() is None:
            process.terminate()
            await asyncio.to_thread(process.wait, 5)
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["remove", "truncate", "denied", "normal"])
@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
async def test_process_log_change_during_read(tmp_path, monkeypatch, change, newline):
    db = await open_core_app_db(tmp_path / "core.db")
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        _, thread, _ = await db.project_store.create_with_initial_session(tmp_path / "task")
        log = tmp_path / "output.log"
        log.write_text("old line\n" * 200 + "last line\n", encoding="utf-8", newline=newline)
        registry = BackgroundProcessRegistry()
        registry.register(process, session_id=thread.id, run_id="run", work_root=tmp_path,
                          stdout_log=str(log))
        host = CoreLiveOperationHost(session_factory=db.session_factory, persistence=db.persistence,
            session_store=CoreDbSessionStore(lambda: db), session_actors=db.session_actors,
            hub=SimpleNamespace(publish=AsyncMock()),
            runtime_task_registry=RuntimeTaskRegistry(background_process_registry=registry))
        ctx = CoreLiveContext(operations=OperationCatalog(), host=host)
        original = Path.open
        changed = False
        def rotate(path, *args, **kwargs):
            nonlocal changed
            if path == log and not changed:
                changed = True
                if change == "remove":
                    path.unlink()
                elif change == "truncate":
                    with original(path, "wb") as handle:
                        handle.write(b"new line\n")
                elif change == "denied":
                    raise PermissionError("fixture: log access denied")
            return original(path, *args, **kwargs)
        monkeypatch.setattr(Path, "open", rotate)
        response = (await host.execute("process.log", request_id=1, params={
            "thread_id": thread.id, "pid": process.pid, "max_bytes": 256}, context=ctx)).response
        assert changed
        if change == "denied":
            assert response["error"]["data"]["code"] == "PROCESS_LOG_READ_FAILED"
        else:
            result = response["result"]
            if change == "remove":
                assert result["missing"] and result["content"] == ""
            elif change == "truncate":
                assert not result["missing"] and not result["truncated"]
                assert result["content"] == "new line\n"
            else:
                assert result["truncated"] and result["content"].endswith("last line" + newline)
        # The process itself was not terminated or forgotten by reading its log.
        assert process.poll() is None
        assert registry.list(session_id=thread.id)[0].pid == process.pid
    finally:
        if process.poll() is None:
            process.terminate()
            await asyncio.to_thread(process.wait, 5)
        await db.close()
