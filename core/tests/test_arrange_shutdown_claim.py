from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from lamtools_core.app.core_db import open_core_app_db
from lamtools_core.runtime.arrange import ArrangeManager, ArrangeRunner, InMemoryArrangeStore


NOW = datetime(2026, 7, 16, 8, 0, tzinfo=timezone.utc)


@pytest.mark.asyncio
@pytest.mark.parametrize("durable", [False, True])
@pytest.mark.parametrize("background", [False, True])
async def test_stop_during_claim_does_not_start_an_execution(tmp_path, monkeypatch, durable, background):
    db = await open_core_app_db(tmp_path / "core.db") if durable else None
    store = db.arrange_store if db is not None else InMemoryArrangeStore()
    manager = ArrangeManager(store)
    claimed = asyncio.Event()
    release = asyncio.Event()
    executed = asyncio.Event()
    release_executor = asyncio.Event()
    clock = [NOW]
    seen = []
    claims = []
    original_claim = store.claim_due

    async def gated_claim(**kwargs):
        claims.append(kwargs)
        jobs = await original_claim(**kwargs)
        if jobs:
            claimed.set()
            await release.wait()
        return jobs

    async def executor(job):
        seen.append(job.id)
        executed.set()
        await release_executor.wait()
        return {"status": "ok"}

    monkeypatch.setattr(store, "claim_due", gated_claim)
    runner = ArrangeRunner(
        store, executor, clock=lambda: clock[0], lease_seconds=5,
        poll_interval=0.01, new_thread_factory=lambda job: f"test-{job.occurrence_id}",
    )
    stop = None
    poll = None
    late_poll = None
    try:
        job = await manager.create(
            thread_id="thread-1", work_root="test-proj", kind="routine",
            operation="turn.start", payload={"message": "scheduled"},
            trigger={"type": "once", "run_at": NOW.isoformat()}, now=NOW,
        )
        if background:
            await runner.start()
        else:
            poll = asyncio.create_task(runner.run_due_once())
        await asyncio.wait_for(claimed.wait(), timeout=3)
        stop = asyncio.create_task(runner.stop())
        await asyncio.wait_for(runner._stopping.wait(), timeout=3)
        late_poll = asyncio.create_task(runner.run_due_once())
        await asyncio.sleep(0)
        assert not stop.done(), "store must not close before claim settles"
        release.set()
        await asyncio.wait_for(stop, timeout=3)
        assert await asyncio.wait_for(late_poll, timeout=3) == 0
        # Before the fix, the late claim creates an orphan executor after stop
        # has taken its snapshot of active handles.
        assert not runner.active_executions
        assert not seen
        if poll is not None:
            assert await asyncio.wait_for(poll, timeout=3) == 0
        assert len(claims) == 1
        saved = await manager.get(job.id)
        assert saved.status == "running"
        assert saved.run_count == 0

        # The existing lease-expiration recovery must retry the same occurrence,
        # not lose it or run the effect twice.
        clock[0] += timedelta(seconds=6)
        monkeypatch.setattr(store, "claim_due", original_claim)
        await runner.start()
        await asyncio.wait_for(executed.wait(), timeout=3)
        release_executor.set()
        for _ in range(300):
            if not runner.active_executions:
                break
            await asyncio.sleep(0.01)
        finished = await manager.get(job.id)
        assert finished.status == "completed"
        assert finished.run_count == 1
        assert finished.occurrence_id == saved.occurrence_id
        assert seen == [job.id]
    finally:
        release.set()
        release_executor.set()
        if stop is not None:
            await asyncio.gather(stop, return_exceptions=True)
        if poll is not None:
            await asyncio.gather(poll, return_exceptions=True)
        if late_poll is not None:
            await asyncio.gather(late_poll, return_exceptions=True)
        await runner.stop()
        if db is not None:
            await db.close()
