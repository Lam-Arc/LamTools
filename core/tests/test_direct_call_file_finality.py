import asyncio
import sys

import pytest

from test_direct_call_lifecycle_finality import build, submit


def temporarily_lock_record(store, monkeypatch, action):
    if action == "direct.cancel":
        real_save = store.save
        def fail_first_terminal_save(record):
            if record.status == "cancelled":
                monkeypatch.setattr(store, "save", real_save)
                raise PermissionError("test: record write locked once")
            return real_save(record)
        monkeypatch.setattr(store, "save", fail_first_terminal_save)
    else:
        real_delete = store.delete
        def fail_first_unlink(call_id):
            monkeypatch.setattr(store, "delete", real_delete)
            raise PermissionError("test: record delete locked once")
        monkeypatch.setattr(store, "delete", fail_first_unlink)


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["direct.cancel", "direct.delete"])
async def test_operation_can_retry_after_a_temporary_record_lock(build, monkeypatch, action):
    rpc, service, executor = build(late_success=True)
    call = await submit(rpc)
    await asyncio.wait_for(executor.started.wait(), 3)
    temporarily_lock_record(service.store, monkeypatch, action)

    failed = await rpc.execute(action, {"call_id": call})
    assert failed.status == "error"
    await asyncio.sleep(0)
    current = (await rpc.execute("direct.get", {"call_id": call})).payload["call"]
    assert current["status"] == "running"
    assert current["results"][1]["text"] == "visible partial"
    assert executor.prompts == ["saved", "active"]

    assert (await rpc.execute(action, {"call_id": call})).status == "ok"
    final = await asyncio.wait_for(service.wait(call), 3)
    assert executor.prompts == ["saved", "active"]
    if action == "direct.cancel":
        assert final.status == "cancelled"
        assert [item.status for item in final.results] == ["ok", "cancelled", "cancelled"]
        assert final.results[1].text == "visible partial"
    else:
        assert final is None
        assert (await rpc.execute("direct.list", {})).payload["calls"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["direct.cancel", "direct.delete"])
async def test_failed_operation_allows_worker_to_finish_and_persist_without_retry(build, monkeypatch, action):
    rpc, service, executor = build()
    release = asyncio.Event()

    async def finish_when_released(*, prompt, on_delta, **kwargs):
        if prompt == "active":
            await on_delta("visible partial")
            executor.started.set()
            await release.wait()
        return {"status": "ok", "text": prompt}

    monkeypatch.setattr(executor, "run_one", finish_when_released)
    call = await submit(rpc)
    await asyncio.wait_for(executor.started.wait(), 3)
    temporarily_lock_record(service.store, monkeypatch, action)

    try:
        assert (await rpc.execute(action, {"call_id": call})).status == "error"
    finally:
        release.set()
    final = await asyncio.wait_for(service.wait(call), 3)
    assert final.status == "completed"
    assert [item.text for item in final.results] == ["saved", "active", "next"]


@pytest.mark.skipif(sys.platform != "win32", reason="exercises Windows file-sharing semantics")
@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["direct.cancel", "direct.delete"])
async def test_with_a_real_windows_file_handle_and_retry(build, action):
    from ctypes import WinDLL, get_last_error
    from ctypes import wintypes

    kernel = WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = (wintypes.HANDLE,)
    close.restype = wintypes.BOOL

    rpc, service, executor = build(late_success=True)
    call = await submit(rpc)
    await asyncio.wait_for(executor.started.wait(), 3)
    # A reader that shares read access but denies delete, as an actual Windows file lock.
    path = service.store.root / (call + ".json")
    handle = create(str(path), 0x80000000, 0x00000001, None, 3, 0x00000080, None)
    assert handle not in (None, wintypes.HANDLE(-1).value), get_last_error()
    try:
        for _ in range(3):
            result = await rpc.execute(action, {"call_id": call})
            assert result.status == "error" and "请重试" in result.payload["error"]
            current = (await rpc.execute("direct.get", {"call_id": call})).payload["call"]
            assert current["status"] == "running"
            assert current["results"][1]["text"] == "visible partial"
    finally:
        close(handle)

    assert (await rpc.execute(action, {"call_id": call})).status == "ok"
    final = await asyncio.wait_for(service.wait(call), 3)
    assert executor.prompts == ["saved", "active"]
    assert (final is None if action == "direct.delete" else final.status == "cancelled")
