"""Reconciliation owns a short-lived read/projection supervisor, never an execution owner."""
from __future__ import annotations

import asyncio
import os
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from lamtools_core.app import rust_db
from lamtools_core.app.core_db import CoreAppEvent, open_core_app_db
from lamtools_core.app.live_hub import CoreAppEventHub
from lamtools_core.app.live_operations import CoreLiveContext
from lamtools_core.app.operation_catalog import OperationCatalog
from lamtools_core.app import sub_agent_recovery as recovery
from lamtools_core.runtime import InMemoryRuntimeStateStore
from lamtools_core.sub_agent_supervisor import (
    SubAgentRecord, SubAgentSupervisor, find_sub_agent_supervisor,
    get_sub_agent_supervisor,
)


def refs(path):
    entry = rust_db._PATH_REGISTRY.get(rust_db._canonical_path_key(path))
    return entry[1] if entry else 0


def seed(path, parent):
    supervisor = SubAgentSupervisor(
        parent_thread_id=parent, database_path=path, runner=SimpleNamespace(),
    )
    try:
        if os.environ.get("SUNDAY_TEST_REQUIRE_NATIVE") == "1":
            assert supervisor._active_rust_db() is not None
        supervisor._save(SubAgentRecord(
            parent_thread_id=parent, type="execute", name="worker",
            model_id="fixture", reasoning_level="high", status="idle",
            started_at=1, completed_at=2, sub_session_id=f"{parent}:sub:worker",
            source_turn_id=f"{parent}:turn:1", source_run_id=f"{parent}:turn:1",
        ))
    finally:
        supervisor.release_db()


async def setup(tmp_path, monkeypatch):
    path = tmp_path / "sub_agents.sqlite3"
    db = await open_core_app_db(tmp_path / "core.db", workspace_id="lease-test")
    store = InMemoryRuntimeStateStore()
    context = CoreLiveContext(operations=OperationCatalog(),
                              session_factory=db.session_factory, persistence=db.persistence,
                              runtime_state_store=store, hub=CoreAppEventHub())
    # Observe real construction and release, including the Python-only fallback.
    temporary = []
    def construct(**kwargs):
        supervisor = SubAgentSupervisor(**kwargs)
        original = supervisor.release_db
        supervisor.release_count = 0
        def release():
            supervisor.release_count += 1
            original()
        supervisor.release_db = release
        temporary.append(supervisor)
        return supervisor
    monkeypatch.setattr(recovery, "SubAgentSupervisor", construct)
    return path, db, context, temporary


def verify_released(temporary):
    assert all(s.release_count == 1 and s._rust_db is None for s in temporary)


async def cleanup(db, temporary):
    # Also clean up the predecessor's leaked references after a red test.
    for supervisor in temporary:
        if supervisor.release_count == 0:
            supervisor.release_db()
    await db.close()


@pytest.mark.asyncio
async def test_repeated_cold_reconciliation_releases_every_reference(tmp_path, monkeypatch):
    path, db, context, temporary = await setup(tmp_path, monkeypatch)
    try:
        for i in range(3):
            seed(path, f"cold-{i}")
        counts = []
        for i in range(5):
            assert await recovery.reconcile_sub_agent_state(context=context, data_dir=tmp_path) == 0
            counts.append(refs(path))
        print("cold reference counts:", counts)
        assert len(temporary) == 15
        assert counts == [0] * 5
        verify_released(temporary)
        for i in range(3):
            assert find_sub_agent_supervisor(f"cold-{i}", data_dir=tmp_path) is None
        async with db.session_factory() as session:
            assert await session.scalar(select(func.count()).select_from(CoreAppEvent)) == 3
    finally:
        await cleanup(db, temporary)


@pytest.mark.asyncio
async def test_cold_reconciliation_keeps_live_owner_reference(tmp_path, monkeypatch):
    path, db, context, temporary = await setup(tmp_path, monkeypatch)
    owner = await get_sub_agent_supervisor(
        parent_thread_id="live", runner=SimpleNamespace(run=lambda: None,
                                                        state_store=context.runtime_state_store),
        data_dir=tmp_path,
    )
    try:
        owner._save(SubAgentRecord(parent_thread_id="live", type="execute", name="worker",
                                   model_id="fixture", reasoning_level="high", status="idle"))
        for i in range(4):
            seed(path, f"cold-{i}")
        engine = owner._active_rust_db()
        base = refs(path)
        assert await recovery.reconcile_sub_agent_state(context=context, data_dir=tmp_path) == 0
        print("live reference counts:", base, refs(path))
        assert refs(path) == base
        assert len(temporary) == 4
        verify_released(temporary)
        assert find_sub_agent_supervisor("live", data_dir=tmp_path) is owner
        assert owner._active_rust_db() is engine
        assert (await owner.list())[0]["name"] == "worker"
    finally:
        await cleanup(db, temporary)
        await owner.shutdown()
    assert refs(path) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["recover", "list"])
@pytest.mark.parametrize("fault", ["exception", "cancellation"])
async def test_temporary_supervisor_released_on_failed_or_cancelled_recovery(tmp_path, monkeypatch,
                                                                  operation, fault):
    path, db, context, temporary = await setup(tmp_path, monkeypatch)
    entered = asyncio.Event()
    async def fail(self):
        entered.set()
        if fault == "exception":
            raise OSError("injected reconciliation error")
        await asyncio.Event().wait()
    try:
        seed(path, "cold")
        if operation == "list":
            async def no_projection(self):
                return 0
            monkeypatch.setattr(SubAgentSupervisor, "sync_agent_runs", no_projection)
        monkeypatch.setattr(SubAgentSupervisor, operation, fail)
        task = asyncio.create_task(recovery.reconcile_sub_agent_state(context=context, data_dir=tmp_path))
        if fault == "cancellation":
            await asyncio.wait_for(entered.wait(), 2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            with pytest.raises(OSError, match="injected reconciliation error"):
                await task
        assert len(temporary) == 1
        assert refs(path) == 0
        verify_released(temporary)
    finally:
        await cleanup(db, temporary)


@pytest.mark.asyncio
async def test_cancellation_during_projection_is_not_swallowed(tmp_path, monkeypatch):
    path, db, context, temporary = await setup(tmp_path, monkeypatch)
    entered = asyncio.Event()
    async def block(self):
        entered.set()
        await asyncio.Event().wait()
    try:
        seed(path, "cold")
        monkeypatch.setattr(SubAgentSupervisor, "sync_agent_runs", block)
        task = asyncio.create_task(recovery.reconcile_sub_agent_state(context=context, data_dir=tmp_path))
        await asyncio.wait_for(entered.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert refs(path) == 0
        verify_released(temporary)
    finally:
        await cleanup(db, temporary)


@pytest.mark.asyncio
async def test_new_execution_owner_survives_inflight_cold_reconciliation(tmp_path, monkeypatch):
    path, db, context, temporary = await setup(tmp_path, monkeypatch)
    entered, resume = asyncio.Event(), asyncio.Event()
    owner = None
    original = SubAgentSupervisor.sync_agent_runs
    async def gate(self):
        entered.set()
        await resume.wait()
        return await original(self)
    try:
        seed(path, "cold")
        monkeypatch.setattr(SubAgentSupervisor, "sync_agent_runs", gate)
        task = asyncio.create_task(recovery.reconcile_sub_agent_state(context=context, data_dir=tmp_path))
        await asyncio.wait_for(entered.wait(), 2)
        owner = await get_sub_agent_supervisor(
            parent_thread_id="cold", runner=SimpleNamespace(run=lambda: None,
                                                             state_store=context.runtime_state_store),
            data_dir=tmp_path,
        )
        assert owner is not temporary[0]
        engine = owner._active_rust_db()
        resume.set()
        assert await asyncio.wait_for(task, 2) == 0
        verify_released(temporary)
        assert find_sub_agent_supervisor("cold", data_dir=tmp_path) is owner
        assert owner._active_rust_db() is engine
        assert refs(path) == (1 if engine else 0)
        assert (await owner.list())[0]["name"] == "worker"
    finally:
        resume.set()
        if "task" in locals():
            await asyncio.gather(task, return_exceptions=True)
        await cleanup(db, temporary)
        if owner is not None:
            await owner.shutdown()
    assert refs(path) == 0


@pytest.mark.asyncio
async def test_projection_failure_does_not_block_registry_reconciliation(tmp_path, monkeypatch):
    path, db, context, temporary = await setup(tmp_path, monkeypatch)
    async def fail(self):
        raise OSError("read model unavailable")
    try:
        seed(path, "cold")
        monkeypatch.setattr(SubAgentSupervisor, "sync_agent_runs", fail)
        assert await recovery.reconcile_sub_agent_state(context=context, data_dir=tmp_path) == 0
        assert refs(path) == 0
        verify_released(temporary)
        async with db.session_factory() as session:
            assert await session.scalar(select(func.count()).select_from(CoreAppEvent)) == 1
    finally:
        await cleanup(db, temporary)
