"""Startup/background recovery must not settle a freshly accepted execution."""
from __future__ import annotations

import asyncio

import pytest

from lamtools_core.app import AppEventInput, OperationCatalog, open_core_app_db
from lamtools_core.app.live_hub import CoreAppEventHub
from lamtools_core.app.live_operations import (
    CoreLiveContext, reconcile_terminal_turns, recover_stale_active_turns,
)
from lamtools_core.app.live.recovery import _turn_execution_id
from lamtools_core.event import RunItemEvent
from lamtools_core.runtime import RuntimeState, RuntimeTaskRegistry
from lamtools_core.runtime.memory_guard import HOST_MEMORY_EXHAUSTED, pending_memory_resume

THREAD = "recovery-race"
TURN = "logical-turn"
RUN = "new-execution"


async def seed(db, *, run=RUN, state_run=None, status="running"):
    async def write(session):
        await db.persistence.append(session, AppEventInput(
            thread_id=THREAD, turn_id=TURN, method="turn/accepted",
            payload={"status": "running", "run_id": run, "input": [{"type": "text", "text": "new task"}]},
        ))
        await db.persistence.append_run_item(session, RunItemEvent(
            kind="status", thread_id=THREAD, turn_id=TURN, run_id=run,
            item_id=f"{TURN}:running", status="running",
            payload={"type": "turn", "status": "running"},
        ))
    await db.persistence.write(write)
    if state_run is not None:
        await db.runtime_state_store.save(RuntimeState(
            session_id=THREAD, run_id=state_run, status=status, loop_state=status,
            metadata={"turn_id": TURN, **({"failure_code": HOST_MEMORY_EXHAUSTED}
                      if status == "failed" else {})},
        ))


def context_for(db, registry):
    return CoreLiveContext(
        operations=OperationCatalog(), session_factory=db.session_factory,
        persistence=db.persistence, runtime_state_store=db.runtime_state_store,
        runtime_task_registry=registry, hub=CoreAppEventHub(),
    )


async def snapshot(db):
    async with db.session_factory() as session:
        return await db.persistence.load(session, THREAD)


@pytest.mark.asyncio
@pytest.mark.parametrize("sweep", ["startup", "periodic"])
@pytest.mark.parametrize("registered", [False, True])
async def test_recovery_preserves_claim_before_runtime_checkpoint(tmp_path, sweep, registered):
    db = await open_core_app_db(tmp_path / "core.db")
    registry = RuntimeTaskRegistry()
    context = context_for(db, registry)
    task = None
    try:
        await seed(db, state_run="old-execution", status="failed")
        assert _turn_execution_id(await snapshot(db), TURN) == RUN
        assert registry.accept_run(THREAD, RUN, turn_id=TURN)
        if registered:
            task = asyncio.create_task(asyncio.Event().wait())
            assert registry.register(THREAD, task, run_id=RUN, turn_id=TURN)
        reconcile = recover_stale_active_turns if sweep == "startup" else reconcile_terminal_turns
        assert await reconcile(context=context) == 0
        assert (await snapshot(db))["core"]["turns"][TURN]["status"] == "running"
        assert pending_memory_resume(await db.runtime_state_store.get(THREAD)) is None
    finally:
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await db.close()


@pytest.mark.asyncio
async def test_periodic_recovery_ignores_terminal_record_from_older_execution(tmp_path):
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        await seed(db, state_run="old-execution", status="failed")
        assert _turn_execution_id(await snapshot(db), TURN) == RUN
        context = context_for(db, RuntimeTaskRegistry())
        assert await reconcile_terminal_turns(context=context) == 0
        assert (await snapshot(db))["core"]["turns"][TURN]["status"] == "running"
        assert pending_memory_resume(await db.runtime_state_store.get(THREAD)) is None
    finally:
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("sweep_type", ["startup", "periodic"])
@pytest.mark.parametrize("released", [False, True])
async def test_recovery_rechecks_claim_inside_actual_write(tmp_path, monkeypatch, sweep_type, released):
    db = await open_core_app_db(tmp_path / "core.db")
    registry = RuntimeTaskRegistry()
    context = context_for(db, registry)
    try:
        await seed(db, state_run=RUN, status="failed")
        entered, proceed = asyncio.Event(), asyncio.Event()
        original = db.persistence.write
        async def delayed_write(action):
            # Only coordinate the interleaving; the transaction and all state
            # reads/writes still use the real database.
            entered.set()
            await proceed.wait()
            return await original(action)
        monkeypatch.setattr(db.persistence, "write", delayed_write)
        reconcile = recover_stale_active_turns if sweep_type == "startup" else reconcile_terminal_turns
        sweep = asyncio.create_task(reconcile(context=context))
        try:
            await asyncio.wait_for(entered.wait(), 5)
            assert registry.accept_run(THREAD, RUN, turn_id=TURN)
            if released:
                registry.release_run(THREAD, run_id=RUN)
        finally:
            proceed.set()
        assert await asyncio.wait_for(sweep, 5) == 0
        assert (await snapshot(db))["core"]["turns"][TURN]["status"] == "running"
        assert pending_memory_resume(await db.runtime_state_store.get(THREAD)) is None
    finally:
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("sweep", ["startup", "periodic"])
async def test_recovery_still_settles_genuine_orphan(tmp_path, sweep):
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        await seed(db, state_run=RUN, status="failed")
        context = context_for(db, RuntimeTaskRegistry())
        reconcile = recover_stale_active_turns if sweep == "startup" else reconcile_terminal_turns
        assert await reconcile(context=context) == 1
        assert (await snapshot(db))["core"]["turns"][TURN]["status"] == "failed"
        assert pending_memory_resume(await db.runtime_state_store.get(THREAD)) is not None
        assert await reconcile(context=context) == 0
    finally:
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("sweep_type", ["startup", "periodic"])
async def test_recovery_rechecks_durable_state_inside_actual_write(tmp_path, monkeypatch, sweep_type):
    db = await open_core_app_db(tmp_path / "core.db")
    context = context_for(db, RuntimeTaskRegistry())
    try:
        await seed(db, state_run=RUN, status="failed")
        entered, proceed = asyncio.Event(), asyncio.Event()
        original = db.persistence.write

        async def delayed_write(action):
            entered.set()
            await proceed.wait()
            return await original(action)

        monkeypatch.setattr(db.persistence, "write", delayed_write)
        reconcile = recover_stale_active_turns if sweep_type == "startup" else reconcile_terminal_turns
        sweep = asyncio.create_task(reconcile(context=context))
        try:
            await asyncio.wait_for(entered.wait(), 5)
            await db.runtime_state_store.save(RuntimeState(
                session_id=THREAD, run_id="later-execution", status="running",
                metadata={"turn_id": TURN},
            ))
        finally:
            proceed.set()
        assert await asyncio.wait_for(sweep, 5) == 0
        assert (await snapshot(db))["core"]["turns"][TURN]["status"] == "running"
        state = await db.runtime_state_store.get(THREAD)
        assert state.run_id == "later-execution"
        assert state.status == "running"
        assert pending_memory_resume(state) is None
    finally:
        await db.close()
