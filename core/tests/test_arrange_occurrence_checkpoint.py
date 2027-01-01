"""A recurring arrangement resumes only the same occurrence's progress."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from lamtools_core.app.core_db import open_core_app_db
from lamtools_core.runtime.arrange import ArrangeManager, ArrangeRunner, InMemoryArrangeStore

NOW = datetime(2026, 7, 16, 8, 0, tzinfo=timezone.utc)


@pytest.mark.asyncio
@pytest.mark.parametrize('backend', ['memory', 'sqlite'])
@pytest.mark.parametrize('trigger_type', ['interval', 'event'])
async def test_recurring_checkpoint_is_occurrence_local(tmp_path, backend, trigger_type):
    db = await open_core_app_db(tmp_path / 'core.db') if backend == 'sqlite' else None
    store = db.arrange_store if db else InMemoryArrangeStore()
    manager = ArrangeManager(store)
    now = NOW
    seen = []
    runner = None

    async def execute(claimed):
        seen.append((claimed.occurrence_id, claimed.checkpoint, claimed.thread_id))
        # Only a retry of the same interrupted occurrence should skip completed work.
        if not claimed.checkpoint:
            await runner.checkpoint(claimed.id, {'processed': claimed.occurrence_id})
        if len(seen) == 1:
            raise RuntimeError('transient test failure after checkpoint')
        return {'status': 'ok', 'data': claimed.occurrence_id}

    async def run_once():
        assert await runner.run_due_once() == 1
        async with asyncio.timeout(5):
            while runner._active_tasks:
                await asyncio.sleep(.01)

    def new_runner():
        return ArrangeRunner(store, execute, clock=lambda: now,
                             new_thread_factory=lambda job: f'test-{job.occurrence_id}')

    try:
        trigger = ({'type': 'interval', 'every_seconds': 60, 'start_at': NOW.isoformat()}
                   if trigger_type == 'interval' else {'type': 'event', 'event_type': 'source.changed'})
        job = await manager.create(thread_id='thread-1', work_root='proj', kind='routine',
                                   operation='turn.start', payload={'message': 'process new report'},
                                   trigger=trigger, max_runs=2, now=now)
        if trigger_type == 'event':
            await manager.emit_signal({'event_id': 'first', 'event_type': 'source.changed', 'occurred_at': now.isoformat()}, now=now)
        runner = new_runner()
        await run_once()
        assert (await manager.get(job.id)).status == 'scheduled'
        await run_once()
        assert seen[0][1] == {}
        assert seen[1] == (seen[0][0], {'processed': seen[0][0]}, seen[0][2])
        first_done = await manager.get(job.id)
        assert first_done.run_count == 1
        assert first_done.checkpoint == {}
        # Existing databases may have a stale checkpoint produced by the old code.
        await store.replace(replace(first_done, checkpoint={'processed': seen[0][0]},
                                    revision=first_done.revision + 1),
                            expected_revision=first_done.revision)
        # Restart the persistent store before the next occurrence, not just an in-memory check.
        await runner.stop()
        if db:
            await db.close()
            db = await open_core_app_db(tmp_path / 'core.db')
            store = db.arrange_store
            manager = ArrangeManager(store)
        now += timedelta(seconds=60)
        if trigger_type == 'event':
            await manager.emit_signal({'event_id': 'second', 'event_type': 'source.changed', 'occurred_at': now.isoformat()}, now=now)
        runner = new_runner()
        await run_once()
        assert seen[2][0] != seen[0][0]
        assert seen[2][2] != seen[0][2]
        assert seen[2][1] == {}, 'new occurrence inherited prior report checkpoint'
        saved = await manager.get(job.id)
        assert saved.status == 'completed' and saved.run_count == 2
        assert saved.checkpoint == {'processed': seen[2][0]}
        occurrences = await manager.list_occurrences(job_id=job.id)
        assert [(x.status, x.attempt_count) for x in occurrences] == [('completed', 2), ('completed', 1)]
    finally:
        if runner:
            await runner.stop()
        if db:
            await db.close()
