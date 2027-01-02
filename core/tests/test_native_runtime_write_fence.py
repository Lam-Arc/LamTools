"""Exercise native write entry while the Python transaction owner holds its fence."""
import asyncio
import threading

import pytest
from sqlalchemy import text

from lamtools_core.app import open_core_app_db
from lamtools_core.app.rust_db import get_rust_db
from lamtools_core.runtime import RuntimeState

@pytest.mark.asyncio
@pytest.mark.parametrize("op", ["runtime_save","runtime_cas_patch","runtime_append_history",
    "runtime_replace_history","runtime_append_dialogue_record","agent_run_upsert"])
async def test_native_mutation_waits_for_python_writer(tmp_path, monkeypatch, op):
    db = await open_core_app_db(tmp_path / "core.db")
    entered, release = asyncio.Event(), asyncio.Event()
    ffi_entered = threading.Event()
    owner = contender = None
    try:
        rust = get_rust_db(db.session_factory)
        if rust is None:
            pytest.skip("native FFI required")
        assert rust.is_active
        await db.runtime_state_store.save(RuntimeState(session_id="thread"))
        original = rust.call_sync
        def observed(name, payload=None):
            if name == op:
                ffi_entered.set()
            return original(name,payload)
        monkeypatch.setattr(rust,"call_sync",observed)
        async def write(session):
            await session.execute(text("UPDATE core_runtime_sessions SET last_event_seq=9 WHERE thread_id='thread'"))
            entered.set()
            await release.wait()
        owner = asyncio.create_task(db.persistence.write_coordinator.run(write))
        await asyncio.wait_for(entered.wait(), 5)
        req={"session_id":"thread","expected_revision":1,"state_payload":{"status":"completed"},
             "pending_payload":{}, "last_event_seq":9, "now_str":"2027-01-02 00:00:00",
             "messages":[{"role":"user","content":"hello"}],
             "id":"record","kind":"control","record":{},"agent_run_id":"agent"}
        contender = asyncio.create_task(rust.call(op,req))
        # Give the actual worker the chance to enter; no SQLite mutation may
        # reach the FFI while the other driver's BEGIN IMMEDIATE is open.
        escaped = await asyncio.to_thread(ffi_entered.wait, .15)
        release.set()
        await asyncio.wait_for(owner,5)
        await asyncio.wait_for(contender,10)
        assert not escaped, f"{op} bypassed Python transaction ownership"
    finally:
        release.set()
        if owner or contender:
            await asyncio.gather(*(t for t in (owner,contender) if t),return_exceptions=True)
        await db.close()

@pytest.mark.asyncio
async def test_cancelled_native_write_retains_fence_until_worker_finishes(tmp_path,monkeypatch):
    db=await open_core_app_db(tmp_path / "cancel.db")
    entered, release=threading.Event(),threading.Event()
    python_entered=asyncio.Event()
    owner=contender=None
    try:
        rust=get_rust_db(db.session_factory)
        if rust is None: pytest.skip("native FFI required")
        assert rust.is_active
        original=rust.call_sync
        def gated(op,payload=None):
            if op=="runtime_save":
                entered.set()
                if not release.wait(10): raise TimeoutError("test gate")
            return original(op,payload)
        monkeypatch.setattr(rust,"call_sync",gated)
        owner=asyncio.create_task(db.runtime_state_store.save(RuntimeState(session_id="thread")))
        assert await asyncio.to_thread(entered.wait,5)
        owner.cancel()
        await asyncio.sleep(0)
        owner.cancel()
        async def write(session):
            python_entered.set()
        contender=asyncio.create_task(db.persistence.write_coordinator.run(write))
        await asyncio.sleep(.15)
        escaped=python_entered.is_set()
        release.set()
        with pytest.raises(asyncio.CancelledError): await asyncio.wait_for(owner,5)
        await asyncio.wait_for(contender,5)
        assert not escaped
        assert await db.runtime_state_store.get("thread") is not None
    finally:
        release.set()
        await asyncio.gather(*(t for t in (owner,contender) if t),return_exceptions=True)
        await db.close()
