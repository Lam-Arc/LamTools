from datetime import datetime, timedelta, timezone

import pytest

from lamtools_core.app.core_db import open_core_app_db
from lamtools_core.app.durable_operations import register_durable_operations
from lamtools_core.app.operation_catalog import OperationCatalog
from lamtools_core.runtime.arrange import ArrangeManager, InMemoryArrangeStore
from lamtools_core.runtime.goal import GoalManager, InMemoryGoalStore

NOW = datetime(2026, 7, 16, 8, 0, tzinfo=timezone.utc)


@pytest.mark.asyncio
@pytest.mark.parametrize("backend", ["memory", "sqlite"])
@pytest.mark.parametrize("ending", ["scheduled", "paused", "running", "direct_running", "max_runs"])
async def test_terminal_job_settles_queued_occurrences(tmp_path, backend, ending):
    path = tmp_path / "core.db"
    db = await open_core_app_db(path) if backend == "sqlite" else None
    try:
        store = db.arrange_store if db else InMemoryArrangeStore()
        manager = ArrangeManager(store)
        catalog = OperationCatalog()
        register_durable_operations(
            catalog,
            goal_manager=GoalManager(InMemoryGoalStore()),
            arrange_manager=manager,
        )
        options = dict(
            thread_id="thread-1", work_root="test-proj", kind="focus",
            operation="turn.start", payload={"message": "watch"},
            trigger={"type": "event", "event_type": "source.changed"}, now=NOW,
        )
        job = await manager.create(**options, max_runs=1 if ending == "max_runs" else None)
        other = await manager.create(**options)

        async def signal(target, n):
            now = NOW + timedelta(seconds=n)
            return await manager.emit_signal(
                {"event_id": f"{target.id}-{n}", "event_type": "source.changed",
                 "occurred_at": now.isoformat(), "data": {"number": n}},
                job_id=target.id, now=now,
            )

        async def claim(n):
            return (await store.claim_due(
                now=NOW + timedelta(seconds=n), worker_id="worker",
                lease_seconds=30, limit=1,
            ))[0]

        async def complete(running, n):
            return await store.complete_run(
                job_id=running.id, worker_id="worker", now=NOW + timedelta(seconds=n),
                result={"saved": True}, fencing_token=running.fencing_token,
                execution_id=running.execution_id,
            )

        await signal(job, 0)
        first = await claim(0)
        if ending != "max_runs":
            await complete(first, 0)
        await signal(job, 1)
        await signal(job, 2)
        active = None
        if ending in {"running", "direct_running"}:
            active = await claim(2)
        elif ending == "paused":
            paused = await catalog.execute("arrange.pause", {"job_id": job.id})
            assert paused.status == "ok"
            assert sum(x.status == "pending" for x in await manager.list_occurrences(job_id=job.id)) == 2
        if ending == "max_runs":
            terminal = (await complete(first, 2)).to_dict()
            assert terminal["status"] == "completed"
        elif ending == "direct_running":
            terminal = (await manager.update_status(job.id, "cancelled", now=NOW + timedelta(seconds=2))).to_dict()
            assert terminal["status"] == "cancelled"
        else:
            cancelled = await catalog.execute("arrange.cancel", {"job_id": job.id})
            assert cancelled.status == "ok"
            terminal = cancelled.payload["job"]
            assert terminal["status"] == "cancelled"
        await signal(other, 3)

        async def check():
            response = await catalog.execute("arrange.occurrence.list", {"job_id": job.id})
            rows = response.payload["occurrences"]
            assert sorted(row["status"] for row in rows) == ["cancelled", "cancelled", "completed"]
            assert all(row["completed_at"] for row in rows)
            assert next(row for row in rows if row["status"] == "completed")["result"] == {"saved": True}
            assert all(row["result"] == {} for row in rows if row["status"] == "cancelled")
            assert terminal["next_run_at"] is None
            assert not terminal["execution_id"]
            assert [row.status for row in await manager.list_occurrences(job_id=other.id)] == ["pending"]

        await check()
        assert not (await signal(job, 4)).occurrences
        if active:
            with pytest.raises(RuntimeError, match="lease lost"):
                await complete(active, 4)
        if ending != "max_runs":
            again = await catalog.execute("arrange.cancel", {"job_id": job.id})
            assert again.status == "ok"
        assert (await claim(4)).id == other.id
        if db:
            await db.close()
            db = await open_core_app_db(path)
            manager = ArrangeManager(db.arrange_store)
            catalog = OperationCatalog()
            register_durable_operations(catalog, goal_manager=GoalManager(InMemoryGoalStore()), arrange_manager=manager)
            assert sorted(row.status for row in await manager.list_occurrences(job_id=job.id)) == ["cancelled", "cancelled", "completed"]
            saved = await manager.get(job.id)
            assert saved and saved.next_run_at is None and not saved.execution_id
    finally:
        if db:
            await db.close()
