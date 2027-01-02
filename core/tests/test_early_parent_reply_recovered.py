"""An accepted, early parent answer must not strand a child's question."""
import asyncio
import os
import uuid

import pytest
from lamtools_core.app import open_core_app_db
from lamtools_core.kernel.loop import CoreLoopKernel
from lamtools_core.tool.sub_agent_runner import KernelSubAgentRunner
from lamtools_core.sub_agent_supervisor import (
    find_sub_agent_supervisor, shutdown_parent_sub_agents, peek_wake_messages,
)
from tests.test_sub_agent_takeover import QuestionChildLLM, _catalog, _wait_for_child_status


@pytest.mark.asyncio
@pytest.mark.parametrize("timing", ["writeback", "return", "late", "manual_pause"])
async def test_parent_answer_at_question_boundary(tmp_path, monkeypatch, timing):
    thread = "early-answer-" + uuid.uuid4().hex
    child = thread + ":sub:worker"
    db = await open_core_app_db(tmp_path / "core.db")
    llm = QuestionChildLLM()
    reached = asyncio.Event()
    release = asyncio.Event()
    original_writeback = CoreLoopKernel._execute_call_and_writeback
    original_run = KernelSubAgentRunner.run

    async def gated_writeback(self, state, call, **kwargs):
        if timing in ("writeback", "manual_pause") and call.id == "call-child-question":
            reached.set()
            await release.wait()
        return await original_writeback(self, state, call, **kwargs)

    async def gated_run(self, **kwargs):
        result = await original_run(self, **kwargs)
        if timing == "return" and result.session_id == child and llm.child_calls == 1:
            reached.set()
            await release.wait()
        return result

    monkeypatch.setattr(CoreLoopKernel, "_execute_call_and_writeback", gated_writeback)
    monkeypatch.setattr(KernelSubAgentRunner, "run", gated_run)
    try:
        catalog = _catalog(tmp_path, llm, db.runtime_state_store)
        started = await catalog.execute("turn.start", {
            "thread_id": thread, "message": "delegate the report", "approval_policy": "require",
        })
        assert started.status == "ok"
        worker = find_sub_agent_supervisor(thread)
        assert worker is not None
        if os.environ.get("SUNDAY_TEST_REQUIRE_NATIVE") == "1":
            assert worker._active_rust_db() is not None
        first = await catalog.execute("sub_agent.message", {
            "thread_id": thread, "type": "execute", "name": "worker", "prompt": "start the report",
        })
        assert first.status == "ok"
        if timing == "late":
            await asyncio.wait_for(worker._tasks["worker"], timeout=5)
            assert worker._load("worker").status == "suspended"
        else:
            await asyncio.wait_for(reached.wait(), timeout=5)
            assert worker._load("worker").status == "running"
        questions = [m for m in peek_wake_messages(worker.database_path, thread) if m["tags"] == "question"]
        assert len(questions) == 1
        reply = await catalog.execute("sub_agent.message", {
            "thread_id": thread, "type": "execute", "name": "worker", "prompt": "blue",
        })
        assert reply.status == "ok"
        assert reply.payload["accepted"] is True
        assert reply.payload["delivery_mode"] == ("new_turn" if timing == "late" else "next_boundary")
        if timing == "manual_pause":
            paused = await catalog.execute("sub_agent.pause", {"thread_id": thread})
            assert paused.status == "ok"
            release.set()
            assert worker._load("worker").status == "suspended"
            assert llm.child_calls == 1
            assert any(row["body"] == "blue" for row in worker.pending_guidance("worker"))
            return
        task = worker._tasks["worker"]
        release.set()
        await asyncio.wait_for(task, timeout=5)
        state = await db.runtime_state_store.get(child)
        assert state is not None
        assert (worker._load("worker").status, state.status, llm.child_calls) == ("idle", "completed", 2)
        history = await db.runtime_state_store.get_history(child)
        assert sum(m.get("role") == "user" and m.get("content") == "blue" for m in history) == 1
        assert not worker.pending_guidance("worker")
    finally:
        release.set()
        await shutdown_parent_sub_agents(thread)
        await db.close()
