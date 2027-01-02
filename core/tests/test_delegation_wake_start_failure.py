"""An accepted turn isn't proof that a mailbox delivery started."""
import asyncio
import os
from types import SimpleNamespace

import pytest
from lamtools_core.app import open_core_app_db
from lamtools_core.app.conversation_api import execute_conversation
from lamtools_core.app.delegations import register_delegation
from lamtools_core.app import memory_resume_supervisor as supervisor
from lamtools_core.app.memory_resume_supervisor import MemoryResumeSupervisor
from lamtools_core.app.operation_catalog import OperationResult
from lamtools_core.runtime import RuntimeState
from lamtools_core.sub_agent_supervisor import peek_wake_messages
from tests.test_sunday_history_archive import live


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["runtime", "missing", "unrelated"])
async def test_delegation_report_survives_failed_runtime_start(tmp_path, monkeypatch, failure):
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        if os.environ.get("SUNDAY_TEST_REQUIRE_NATIVE") == "1":
            assert db.rust_db and db.rust_db.is_active
        _, home = await db.project_store.ensure_protagonist(tmp_path / "home")
        _, project, _ = await db.project_store.create_with_initial_session(tmp_path / "project")
        ctx = live(db)
        await db.runtime_state_store.save(RuntimeState(session_id=home.id, status="completed"))
        task_id, _ = await register_delegation(ctx, source=home.id, target=project.id,
            target_title="Project", text="Produce verified artifact", client_id="task")
        mailbox = tmp_path / "sub_agents.sqlite3"
        body = {"thread_id": home.id, "sender_thread_id": project.id,
                "delegation_id": task_id, "text": "Verified artifact QA-123", "client_message_id": "report"}
        receipt = await execute_conversation(ctx, "conversation.mail", body, mailbox)
        original = peek_wake_messages(mailbox, home.id)
        assert len(original) == 1 and original[0]["id"] == receipt["message_id"]
        watchdog = MemoryResumeSupervisor(context=ctx, sub_agent_data_dir=tmp_path)
        # Real live turn admission commits acceptance, then fails because the
        # turn.start operation is unavailable; no model runtime ever begins.
        assert not ctx.operations.has("turn.start")
        if failure == "runtime":
            result = await watchdog._wake_member_thread(home.id)
        else:
            # Simulate a damaged/missing RPC response without starting a turn.
            events = [] if failure == "missing" else [{"method": "core/runItem"}]
            async def invalid_receipt(**kwargs):
                return SimpleNamespace(response={"result": {"events": events}})
            with monkeypatch.context() as m:
                m.setattr(supervisor, "handle_turn_start_operation", invalid_receipt)
                result = await watchdog._wake_member_thread(home.id)
        pending = peek_wake_messages(mailbox, home.id)
        assert (result, [m["id"] for m in pending]) == (False, [receipt["message_id"]])
        assert pending[0]["wake_count"] == 0

        # Enable the real registered operation and make a fresh live start.
        delivered = []
        async def run(request):
            delivered.append(request.payload["message"])
            return OperationResult(name=request.name, payload={"status":"completed"})
        ctx.operations.register("turn.start", run)
        assert await watchdog._wake_member_thread(home.id)
        worker = ctx.runtime_task_registry.task(home.id)
        if worker is not None:
            await asyncio.wait_for(worker, 5)
        assert len(delivered) == 1 and "QA-123" in delivered[0]
        assert not peek_wake_messages(mailbox, home.id)
        assert not await watchdog._wake_member_thread(home.id)
    finally:
        await db.close()
