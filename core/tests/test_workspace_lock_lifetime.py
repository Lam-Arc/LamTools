import asyncio

import pytest

from lamtools_core.file_library import workspace
from lamtools_core.tool import ToolCall


@pytest.fixture(autouse=True)
def isolated_locks(monkeypatch):
    monkeypatch.setattr(workspace, "_FILE_LOCKS", {})


@pytest.mark.asyncio
async def test_waiting_read_keeps_its_place_during_lock_table_churn(tmp_path):
    path = tmp_path / "note.txt"
    path.write_bytes(b"before")
    tools = workspace.WorkspaceReadOnlyTools(tmp_path)
    async with workspace.file_lock(path):
        pending = asyncio.create_task(tools.read_file(
            ToolCall(id="read-before-write", name="read_file", arguments={"path": "note.txt"})))
        await asyncio.sleep(0)
        assert not pending.done()
        # Fill the original table at its actual 512-entry threshold.
        for i in range(511):
            async with workspace.file_lock(tmp_path / f"other-{i}"):
                pass
    # The queued reader has been awakened but has not resumed. Churning the
    # table must not evict its lock just because locked() is temporarily false.
    async with workspace.file_lock(tmp_path / "overflow"):
        pass
    written = await workspace.write_file_tool(
        ToolCall(id="later-write", name="write_file", arguments={"path": "note.txt", "content": "after"}),
        work_root=tmp_path)
    read = await asyncio.wait_for(pending, 5)
    assert written.status == "ok"
    assert read.status == "ok"
    assert read.content == "before"
    assert path.read_bytes() == b"after"


@pytest.mark.asyncio
async def test_cancellation_and_idle_paths_release_lock_table(tmp_path):
    target = tmp_path / "held"
    async def waiter():
        async with workspace.file_lock(target):
            pytest.fail("cancelled waiter acquired")
    async with workspace.file_lock(target):
        waiting = asyncio.create_task(waiter())
        await asyncio.sleep(0)
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        assert len(workspace._FILE_LOCKS) == 1
    for i in range(600):
        async with workspace.file_lock(tmp_path / f"idle-{i}"):
            pass
    assert not workspace._FILE_LOCKS


@pytest.mark.asyncio
async def test_exception_releases_owner_without_losing_waiter(tmp_path):
    target = tmp_path / "held"
    async def waiter():
        async with workspace.file_lock(target):
            return "acquired"
    with pytest.raises(ValueError):
        async with workspace.file_lock(target):
            waiting = asyncio.create_task(waiter())
            await asyncio.sleep(0)
            raise ValueError("owner failed")
    assert await asyncio.wait_for(waiting, 5) == "acquired"
    assert not workspace._FILE_LOCKS


@pytest.mark.asyncio
async def test_distinct_paths_are_independent(tmp_path):
    target = tmp_path / "one"
    other = tmp_path / "two"
    entered = asyncio.Event()
    async def independent():
        async with workspace.file_lock(other):
            entered.set()
    async with workspace.file_lock(target):
        task = asyncio.create_task(independent())
        await asyncio.wait_for(entered.wait(), 5)
        await task


@pytest.mark.asyncio
async def test_resolved_alias_shares_lock(tmp_path):
    target = tmp_path / "one"
    nested = tmp_path / "nested"
    nested.mkdir()
    entered = asyncio.Event()
    async def alias():
        async with workspace.file_lock(nested / ".." / "one"):
            entered.set()
    async with workspace.file_lock(target):
        task = asyncio.create_task(alias())
        await asyncio.sleep(0)
        assert not entered.is_set()
    await asyncio.wait_for(task, 5)
    assert entered.is_set()
