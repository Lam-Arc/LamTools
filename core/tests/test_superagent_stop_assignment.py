"""Cancellation receipts must reflect actual Arrange job termination."""
import asyncio

import pytest

from lamtools_core.app.operation_catalog import OperationCatalog
from lamtools_core.app.superagent_operations import register_superagent_operations
from lamtools_core.runtime.arrange import ArrangeManager, ArrangeRunner, InMemoryArrangeStore
from lamtools_core.superagent import InMemorySuperagentStore, PolicyConfig, PolicyGate, SuperagentService


@pytest.mark.asyncio
@pytest.mark.parametrize("action,stage", [("stop", "blocked"), ("close", "closed")])
@pytest.mark.parametrize("active", [False, True])
async def test_cancelled_execution_receipt(tmp_path, action, stage, active):
    store = InMemoryArrangeStore()
    manager = ArrangeManager(store)
    started = asyncio.Event()
    ended = asyncio.Event()

    async def execute(job):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            ended.set()

    runner = ArrangeRunner(store, execute, new_thread_factory=lambda job: "test-thread-" + job.occurrence_id)
    service = SuperagentService(store=InMemorySuperagentStore(), policy=PolicyGate(PolicyConfig()),
                                job_canceller=runner.cancel)

    async def schedule(ticket):
        plan = await service.begin_execution(ticket.ticket_id)
        job_id = "test-" + plan.assignment_id
        await service.bind_scheduled_job(ticket.ticket_id, assignment_id=plan.assignment_id, job_id=job_id)
        return (await manager.create(job_id=job_id, thread_id=plan.thread_id, work_root=plan.work_root,
                    kind="focus", operation="turn.start", payload={"message": plan.prompt},
                    trigger={"type": "once"})).id

    service.scheduler = schedule
    catalog = OperationCatalog()
    register_superagent_operations(catalog, service=service)
    result = await service.submit_goal("test", repo_root=str(tmp_path))
    ticket = await service.get_ticket(result.ticket_id)
    assert ticket and ticket.job_id and ticket.assignment_id
    try:
        if active:
            assert await runner.run_due_once() == 1
            await asyncio.wait_for(started.wait(), 3)
        result = await catalog.execute("superagent.ticket." + action, {"ticket_id": ticket.ticket_id})
        assert result.status == "ok", result.payload
        assert (await manager.get(ticket.job_id)).status == "cancelled"
        if active:
            assert ended.is_set()
        current = await service.get_ticket(ticket.ticket_id)
        assert current.stage == stage
        assignment, = await service.list_assignments(ticket.ticket_id)
        assert assignment.status == "stopped"
        assert assignment.report["job_id"] == ticket.job_id
        assert assignment.ended_at
        if action == "stop":
            retried = await catalog.execute("superagent.ticket.retry", {"ticket_id": ticket.ticket_id})
            assert retried.status == "ok"
            assignments = await service.list_assignments(ticket.ticket_id)
            assert sorted(item.status for item in assignments) == ["running", "stopped"]
            new = await service.get_ticket(ticket.ticket_id)
            assert new.job_id != ticket.job_id
            assert await runner.cancel(new.job_id)
    finally:
        await runner.cancel(ticket.job_id)
