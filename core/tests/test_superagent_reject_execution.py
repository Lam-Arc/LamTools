import asyncio
import tempfile
import unittest

from lamtools_core.app.operation_catalog import OperationCatalog
from lamtools_core.app.superagent_operations import register_superagent_operations
from lamtools_core.superagent import InMemorySuperagentStore, PolicyConfig, PolicyGate, SuperagentService


class RejectExecutionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cancelled = []
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.worker = None
        self.service = SuperagentService(
            store=InMemorySuperagentStore(), policy=PolicyGate(PolicyConfig()),
            job_canceller=self.cancel, scheduler=self.schedule,
        )
        self.catalog = OperationCatalog()
        register_superagent_operations(self.catalog, service=self.service)

    async def asyncTearDown(self):
        if self.worker:
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)

    async def schedule(self, ticket):
        plan = await self.service.begin_execution(ticket.ticket_id)
        await self.service.bind_scheduled_job(ticket.ticket_id, assignment_id=plan.assignment_id, job_id="job-1")
        async def run():
            await self.release.wait()
            self.started.set()
            await asyncio.Event().wait()
        self.worker = asyncio.create_task(run())
        return "job-1"

    async def cancel(self, job_id):
        self.cancelled.append(job_id)
        self.worker.cancel()
        await asyncio.gather(self.worker, return_exceptions=True)
        return self.worker.done()

    async def submit(self, **kwargs):
        result = await self.service.submit_goal("test goal", repo_root=self.tmp.name, **kwargs)
        return await self.service.get_ticket(result.ticket_id)

    async def reject(self, ticket):
        return await self.catalog.execute("superagent.ticket.reject", {"ticket_id": ticket.ticket_id, "reason": "test"})

    async def test_pending_job_is_cancelled(self):
        ticket = await self.submit()
        result = await self.reject(ticket)
        self.assertEqual(result.status, "ok")
        self.assertEqual(self.cancelled, ["job-1"])
        self.assertTrue(self.worker.done())
        self.assertEqual((await self.service.get_ticket(ticket.ticket_id)).stage, "closed")
        assignment, = await self.service.list_assignments(ticket.ticket_id)
        self.assertEqual(assignment.status, "stopped")

    async def test_active_job_is_cancelled(self):
        ticket = await self.submit()
        self.release.set()
        await asyncio.wait_for(self.started.wait(), 1)
        result = await self.reject(ticket)
        self.assertEqual(result.status, "ok")
        self.assertTrue(self.worker.done())
        self.assertEqual((await self.service.list_assignments(ticket.ticket_id))[0].status, "stopped")

    async def test_unconfirmed_stop_does_not_close(self):
        ticket = await self.submit()
        self.service.job_canceller = lambda job: False
        result = await self.reject(ticket)
        self.assertEqual(result.status, "error")
        self.assertEqual((await self.service.get_ticket(ticket.ticket_id)).stage, "running")
        self.assertEqual((await self.service.list_assignments(ticket.ticket_id))[0].status, "running")

    async def test_missing_job_binding_does_not_close(self):
        ticket = await self.submit()
        ticket = await self.service._patch_ticket(ticket.ticket_id, job_id="")
        result = await self.reject(ticket)
        self.assertEqual(result.status, "error")
        self.assertEqual((await self.service.get_ticket(ticket.ticket_id)).stage, "running")

    async def test_new_attempt_not_closed(self):
        ticket = await self.submit()
        async def cancel_and_replace(job_id):
            await self.cancel(job_id)
            await self.service._patch_ticket(ticket.ticket_id, job_id="job-new", assignment_id="assignment-new")
            return True
        self.service.job_canceller = cancel_and_replace
        result = await self.reject(ticket)
        self.assertEqual(result.status, "error")
        current = await self.service.get_ticket(ticket.ticket_id)
        self.assertEqual((current.stage, current.job_id, current.assignment_id), ("running", "job-new", "assignment-new"))

    async def test_pending_approval_rejects_without_cancellation(self):
        ticket = await self.submit(require_approval=True)
        self.assertEqual(ticket.stage, "blocked")
        self.assertEqual((await self.reject(ticket)).status, "ok")
        self.assertEqual((await self.service.get_ticket(ticket.ticket_id)).stage, "closed")
        self.assertEqual(self.cancelled, [])

    async def test_review_receipt_retained(self):
        ticket = await self.submit()
        await self.service.record_execution_result(ticket.ticket_id, assignment_id=ticket.assignment_id,
            job_id=ticket.job_id, occurrence_id="occ", status="completed", summary="done")
        self.assertEqual((await self.reject(ticket)).status, "ok")
        current = await self.service.get_ticket(ticket.ticket_id)
        self.assertEqual(current.stage, "closed")
        self.assertEqual(current.result["summary"], "done")
        self.assertEqual((await self.service.list_assignments(ticket.ticket_id))[0].status,"completed")
        self.assertEqual(self.cancelled, [])

    async def test_repeat_reject_does_not_recancel(self):
        ticket = await self.submit()
        self.assertEqual((await self.reject(ticket)).status, "ok")
        self.assertEqual((await self.reject(ticket)).status, "ok")
        self.assertEqual(self.cancelled, ["job-1"])

if __name__ == "__main__":
    unittest.main()
