"""Regression for the shutdown boundary, using the actual ASGI lifespan and DB."""
from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import text

from lamtools_core.app import sqlite_write
from lamtools_core.app.core_db import CoreAppDb
from lamtools_core.turn.store import TurnStore
from lamtools_core.turn.worker import TurnWorker
from lamtools_core.app import http_agent_app
from lamtools_core.runtime import power


def _fast_boot(monkeypatch):
    monkeypatch.setattr(http_agent_app, "warm_command_shell", lambda: None)
    monkeypatch.setattr(power, "apply_keep_awake", lambda: None)


def _build_app(tmp_path):
    return http_agent_app.create_core_agent_http_app(
        core_db=tmp_path / "core.db", data_dir=tmp_path / "core-data",
        work_root=tmp_path / "workspace",
    )


@pytest.mark.parametrize("kind", ["wal", "continuation"])
async def test_shutdown_drains_database_using_background_tasks_before_close(tmp_path, monkeypatch, kind):
    _fast_boot(monkeypatch)
    started = asyncio.Event()
    released = asyncio.Event()
    database_closing = asyncio.Event()
    at_close = []
    original_close = CoreAppDb.close

    async def slow_cleanup(session_factory):
        async with session_factory() as db:
            assert (await db.execute(text("SELECT 1"))).scalar_one() == 1
            started.set()
            try:
                await asyncio.Future()
            finally:
                # Simulate a real checked-out connection requiring an async
                # rollback/cleanup. Old shutdown enters CoreAppDb.close first.
                try:
                    await asyncio.wait_for(database_closing.wait(), timeout=2.0)
                except TimeoutError:
                    pass
        # Context exit above returns the checked-out connection to the pool.

    async def task_body(session_factory):
        try:
            await slow_cleanup(session_factory)
        finally:
            released.set()

    async def tracked_close(self):
        at_close.append((released.is_set(), self.engine.pool.checkedout()))
        database_closing.set()
        await original_close(self)

    monkeypatch.setattr(CoreAppDb, "close", tracked_close)
    if kind == "wal":
        async def wal(session_factory, **kwargs):
            await task_body(session_factory)
        monkeypatch.setattr(sqlite_write, "wal_maintenance_loop", wal)
    else:
        async def list_jobs(self):
            return [{"job_id": "shutdown-regression"}]
        async def startup_job(self, job):
            await task_body(self.store.session_factory)
            return True
        monkeypatch.setattr(TurnStore, "list_unfinished_jobs", list_jobs)
        monkeypatch.setattr(TurnWorker, "run_startup_job", startup_job)

    app = _build_app(tmp_path)
    async with app.router.lifespan_context(app):
        await asyncio.wait_for(started.wait(), timeout=10.0)
        state = app.state.core_agent_app_state
        await asyncio.wait_for(state["startup_recovery_task"], timeout=10.0)
        assert not released.is_set()
    await asyncio.wait_for(released.wait(), timeout=5.0)
    assert at_close == [(True, 0)], f"DB closed before {kind} drained: {at_close}"


async def test_shutdown_persists_cancelled_continuation_before_db_close(tmp_path, monkeypatch):
    """Use the real lease worker and durable row, not just task completion."""
    from lamtools_core.app.core_db import open_core_app_db
    from lamtools_core.app.live import continuations

    _fast_boot(monkeypatch)
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        store = TurnStore(db.session_factory, db.persistence.write_coordinator)
        job = await store.enqueue_job(
            thread_id="shutdown-thread", turn_id="shutdown-turn", run_id="shutdown-run",
            kind="approval.respond", payload={}, idempotency_key="shutdown-job",
        )
    finally:
        await db.close()
    job_id = job["job_id"]
    entered = asyncio.Event()
    closing = asyncio.Event()
    status_at_close = []
    original_close = CoreAppDb.close
    original_finish = TurnStore.finish_job

    async def interruptible_handler(*, context, job):
        entered.set()
        await asyncio.Future()

    async def slow_finish(self, job_id_arg, **kwargs):
        if job_id_arg == job_id and kwargs.get("status") == "pending":
            try:
                await asyncio.wait_for(closing.wait(), timeout=1.0)
            except TimeoutError:
                pass
        return await original_finish(self, job_id_arg, **kwargs)

    async def tracked_close(self):
        current = await TurnStore(self.session_factory, self.persistence.write_coordinator).get_job(job_id)
        status_at_close.append(current["status"])
        closing.set()
        await original_close(self)

    monkeypatch.setattr(continuations, "_execute_continuation_job", interruptible_handler)
    monkeypatch.setattr(TurnStore, "finish_job", slow_finish)
    monkeypatch.setattr(CoreAppDb, "close", tracked_close)
    app = _build_app(tmp_path)
    async with app.router.lifespan_context(app):
        await asyncio.wait_for(entered.wait(), timeout=10.0)
        await asyncio.wait_for(app.state.core_agent_app_state["startup_recovery_task"], timeout=10.0)
    assert status_at_close == ["pending"]
    # Verify the row is actually durable on a fresh connection.
    monkeypatch.setattr(CoreAppDb, "close", original_close)
    reopened = await open_core_app_db(tmp_path / "core.db")
    try:
        row = await TurnStore(reopened.session_factory, reopened.persistence.write_coordinator).get_job(job_id)
        assert row["status"] == "pending"
        assert row["last_error"] == "worker cancelled"
    finally:
        await reopened.close()
