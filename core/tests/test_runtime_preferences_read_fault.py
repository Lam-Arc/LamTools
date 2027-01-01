from __future__ import annotations

import asyncio

import pytest

from lamtools_core.app.core_db import open_core_app_db
from lamtools_core.app.core_session_store import CoreDbSessionStore
from lamtools_core.app.live.context import CoreLiveContext
from lamtools_core.app.live.turn_options import _resolve_turn_approval_policy
from lamtools_core.app.live_operations import wait_live_background_tasks
from lamtools_core.app.live_hub import CoreAppEventHub
from lamtools_core.app.operation_catalog import OperationCatalog, OperationResult
from lamtools_core.runtime import RuntimeTaskRegistry
from lamtools_core.session import SessionRecord


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["turn.start", "queue.create"])
@pytest.mark.parametrize("fault", ["none", "once", "persistent"])
async def test_live_input_keeps_saved_session_preferences_on_read_fault(tmp_path, monkeypatch, method, fault):
    db = await open_core_app_db(tmp_path / "core.db")
    store = CoreDbSessionStore(lambda: db)
    registry = RuntimeTaskRegistry()
    operations = OperationCatalog()
    context = CoreLiveContext(
        session_factory=db.session_factory, persistence=db.persistence,
        operations=operations, hub=CoreAppEventHub(), runtime_task_registry=registry,
    )
    context.host.session_store = store
    root = tmp_path / "project"
    root.mkdir()
    record = SessionRecord(
        id="saved-ask", member_id="core", title="Saved", status="idle",
        metadata={"work_root": str(root), "runtime_preferences": {
            "base_tier": "read_only", "permission_preset": "ask",
            "base_allow_access_outside_workdir": False,
        }},
    )
    await store.create(record)

    async def settings(request):
        return OperationResult(name=request.name, payload={"value": {
            "permission_preset": "auto", "permission_mode": "full_edit",
            "allow_access_outside_workdir": False,
        }})

    release = asyncio.Event()

    async def runtime(request):
        await release.wait()
        return OperationResult(name=request.name)

    operations.register("settings.get", settings)
    operations.register("turn.start", runtime)
    original_get = store.get
    attempts = 0

    async def get(thread_id):
        nonlocal attempts
        attempts += 1
        if fault == "persistent" or (fault == "once" and attempts == 1):
            raise OSError("injected session read failure")
        return await original_get(thread_id)

    monkeypatch.setattr(store, "get", get)
    params = {"thread_id": record.id, "client_message_id": "same-input",
              "input": [{"type": "text", "text": "continue"}]}
    try:
        result = await context.host.execute(method, request_id=1, params=params, context=context)
        if fault == "persistent":
            assert "error" in result.response
            assert "conversation settings" in result.response["error"]["message"]
            assert registry.active_run_id(record.id) is None
            async with db.session_factory() as conn:
                events = await db.event_store.list_after(conn, thread_id=record.id, after_seq=0)
            assert not any(e.method in {"turn/accepted", "queue/itemAccepted"} for e in events)
            assert attempts == 2
            # Retry the exact input after datastore recovery, not a new ID.
            monkeypatch.setattr(store, "get", original_get)
            result = await context.host.execute(method, request_id=2, params=params, context=context)
        else:
            assert attempts >= (2 if fault == "once" else 1)

        assert "error" not in result.response, result.response
        accepted = result.response["result"]["events"][0]["payload"]
        assert accepted["work_root"] == str(root)
        assert accepted["runtime_snapshot"]["permission_preset"] == "ask"
        assert accepted["runtime_snapshot"]["active_tier"] == "read_only"
        assert accepted["runtime_snapshot"]["approval_policy"] == "require"
        assert (await original_get(record.id)).metadata["runtime_preferences"]["permission_preset"] == "ask"
    finally:
        release.set()
        await asyncio.wait_for(wait_live_background_tasks(), timeout=5)
        registry.clear()
        await db.close()


@pytest.mark.asyncio
async def test_read_cancellation_is_not_retried_or_converted(tmp_path, monkeypatch):
    db = await open_core_app_db(tmp_path / "core.db")
    store = CoreDbSessionStore(lambda: db)
    context = CoreLiveContext(
        session_factory=db.session_factory, persistence=db.persistence,
        operations=OperationCatalog(), hub=CoreAppEventHub(),
        runtime_task_registry=RuntimeTaskRegistry(),
    )
    context.host.session_store = store
    attempts = 0

    async def cancelled(_):
        nonlocal attempts
        attempts += 1
        raise asyncio.CancelledError

    monkeypatch.setattr(store, "get", cancelled)
    try:
        with pytest.raises(asyncio.CancelledError):
            await _resolve_turn_approval_policy(context=context, params={"thread_id": "saved"})
        assert attempts == 1
    finally:
        await db.close()

@pytest.mark.asyncio
async def test_approval_continuation_retries_saved_preferences_before_running(tmp_path, monkeypatch):
    from lamtools_core.runtime import InMemoryRuntimeStateStore, RuntimeState
    db = await open_core_app_db(tmp_path / "core.db")
    store = CoreDbSessionStore(lambda: db)
    states = InMemoryRuntimeStateStore()
    registry = RuntimeTaskRegistry()
    context = CoreLiveContext(
        session_factory=db.session_factory, persistence=db.persistence,
        operations=OperationCatalog(), hub=CoreAppEventHub(),
        runtime_task_registry=registry, runtime_state_store=states,
    )
    context.host.session_store = store
    await store.create(SessionRecord(
        id="waiting", member_id="core", title="Waiting", status="idle",
        metadata={"runtime_preferences": {
            "base_tier": "read_only", "permission_preset": "ask",
            "base_allow_access_outside_workdir": False,
        }},
    ))
    await states.save(RuntimeState(
        session_id="waiting", run_id="waiting:turn:1", status="waiting",
        metadata={"pending_approval": {"request_id": "approval", "status": "waiting"}},
    ))
    original = store.get
    attempts = 0

    async def once(thread_id):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OSError("injected session read failure")
        return await original(thread_id)

    async def settings(request):
        return OperationResult(name=request.name, payload={"value": {
            "permission_preset": "auto", "permission_mode": "full_edit",
            "allow_access_outside_workdir": False,
        }})

    from lamtools_core.app.live.continuations import _approval_continuation_params
    context.operations.register("settings.get", settings)
    monkeypatch.setattr(store, "get", once)
    try:
        result = await _approval_continuation_params(context=context, params={
            "thread_id": "waiting", "request_id": "approval", "decision": "approve",
        })
        assert result["approval_policy"] == "require"
        assert result["active_tier"] == "read_only"
        assert attempts == 2
    finally:
        registry.clear()
        await db.close()
