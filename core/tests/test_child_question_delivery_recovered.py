"""A child may wait for a parent's answer only after its question is delivered."""
import asyncio
import os
import uuid

import pytest
from lamtools_core.app import open_core_app_db
from lamtools_core.sub_agent_supervisor import (
    find_sub_agent_supervisor, shutdown_parent_sub_agents, peek_wake_messages,
)
from tests.test_sub_agent_takeover import QuestionChildLLM, _catalog, _wait_for_child_status

@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["raise", "reject", "none"])
async def test_child_question_delivery_controls_wait(tmp_path, monkeypatch, fault):
    thread = "question-delivery-" + uuid.uuid4().hex
    child = thread + ":sub:worker"
    db = await open_core_app_db(tmp_path / "core.db")
    llm = QuestionChildLLM()
    try:
        catalog = _catalog(tmp_path, llm, db.runtime_state_store)
        result = await catalog.execute("turn.start", {
            "thread_id": thread, "message": "delegate the report", "approval_policy": "require",
        })
        assert result.status == "ok"
        worker = find_sub_agent_supervisor(thread)
        assert worker is not None
        if os.environ.get("SUNDAY_TEST_REQUIRE_NATIVE") == "1":
            assert worker._active_rust_db() is not None
        if fault == "raise":
            original = worker._mail
            def fail_question(name, direction, body, **kwargs):
                if kwargs.get("tags") == "question":
                    raise OSError("synthetic mailbox write failure")
                return original(name, direction, body, **kwargs)
            monkeypatch.setattr(worker, "_mail", fail_question)
        elif fault == "reject":
            monkeypatch.setattr(worker, "ask_parent", lambda questions: {"accepted": False})
        result = await catalog.execute("sub_agent.message", {
            "thread_id": thread, "type": "execute", "name": "worker", "prompt": "start the report",
        })
        assert result.status == "ok"
        await asyncio.wait_for(worker._tasks["worker"], timeout=5)
        items = [m for m in peek_wake_messages(worker.database_path, thread) if m["tags"] == "question"]
        state = await db.runtime_state_store.get(child)
        assert state is not None
        if fault == "none":
            assert len(items) == 1 and "Which color" in items[0]["body"]
            assert state.status == "paused"
            assert worker._load("worker").status == "suspended"
            assert llm.child_calls == 1
            reply = await catalog.execute("sub_agent.message", {
                "thread_id": thread, "type": "execute", "name": "worker", "prompt": "blue",
            })
            assert reply.status == "ok"
            assert await _wait_for_child_status(catalog, thread, "idle") == "idle"
            assert llm.child_calls == 2 and "blue" in llm.answer_seen
        else:
            assert not items
            assert (state.status, worker._load("worker").status, llm.child_calls) == ("completed", "idle", 2)
            assert "question" in llm.answer_seen.lower()
            assert "delivery failed" in llm.answer_seen.lower()
            assert "questions_shown" not in llm.answer_seen
    finally:
        await shutdown_parent_sub_agents(thread)
        await db.close()
