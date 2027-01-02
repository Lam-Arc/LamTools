"""Two clients, real paused turn and durable question groups."""
import asyncio
import os
import pytest

from lamtools_core.app import open_core_app_db
from lamtools_core.app import live_operations as live
from lamtools_core.app.rust_db import get_rust_db
from tests.test_same_turn_resume import context_for
from tests.test_supplemental_question_recovered import Model


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["stale_answered", "stale_skipped", "unknown", "wrong_turn", "legacy", "scoped_replay"])
async def test_scoped_question_skip(tmp_path, monkeypatch, route):
    monkeypatch.setenv("LAMTOOLS_HOME", str(tmp_path / "home"))
    models = tmp_path / ".lam" / "config" / "models"
    models.mkdir(parents=True)
    (models / "fixture.jsonc").write_text('{"model_id":"fixture","capability":"text"}')
    model = Model()
    model.questions = ["同名问题？", "同名问题？"]
    db = await open_core_app_db(tmp_path / "core.db")
    ctx = await context_for(db, tmp_path, model)
    thread = "thread"
    async def settle():
        for _ in range(8):
            task = ctx.runtime_task_registry.task(thread)
            if task:
                await asyncio.wait_for(task, 15)
            await live.wait_live_background_tasks()
            if not ctx.runtime_task_registry.task(thread):
                return
        raise AssertionError("runtime did not settle")
    async def groups():
        return (await db.runtime_state_store.get(thread)).metadata["question_groups"]
    async def snapshot():
        async with db.session_factory() as s:
            return await db.persistence.load(s, thread)
    async def resume(client, **options):
        return await live.handle_turn_resume_operation(request_id=2, params={
            "thread_id":thread, "turn_id":turn, "client_message_id":client,
            **options,
        }, context=ctx)
    try:
        if os.environ.get("SUNDAY_TEST_REQUIRE_NATIVE"):
            assert get_rust_db(db.session_factory).is_active
        initial = await live.handle_turn_start_operation(request_id=1, params={
            "thread_id":thread, "input":[{"type":"text","text":"ask me"}],
            "permission_preset":"full_access","model_id":"fixture",
            "client_message_id":"initial","include_snapshot":False,
        },context=ctx)
        assert "error" not in initial.response, initial.response
        turn = initial.runtime_start["turn_id"]
        await settle()
        first = (await groups())[0]
        assert first["status"] == "pending"
        old_id = first["group_id"]
        # Client B has newer state; client A never submitted the stale card.
        if route == "stale_answered":
            b = await resume("other-answer", input=[{"type":"text","text":"Q1 同名问题？：甲"}],
                question_answers={old_id:{"q1":"甲"}})
        else:
            b = await resume("other-skip", skip_questions=True)
        assert "error" not in b.response, b.response
        await settle()
        first, second = await groups()
        assert first["status"] == "done"
        assert second["status"] == "pending"
        assert first["group_id"] != second["group_id"]
        assert (await snapshot())["turns"][turn]["status"] == "paused"
        before = await groups()
        history = await db.runtime_state_store.get_history(thread)
        before_calls = len(model.requests)
        before_snapshot = await snapshot()
        if route in {"stale_answered", "stale_skipped", "unknown", "wrong_turn"}:
            target = "nonexistent" if route == "unknown" else old_id
            if route == "wrong_turn":
                # A valid current question ID does not authorize a different turn.
                result = await live.handle_turn_resume_operation(request_id=3,params={
                    "thread_id":thread,"turn_id":"wrong-turn","client_message_id":"a-wrong",
                    "skip_questions":True,"skip_question_group_id":second["group_id"],
                },context=ctx)
            else:
                result = await resume("question-skip:"+target, skip_questions=True,
                                      skip_question_group_id=target)
            await settle()
            assert "error" in result.response, result.response
            assert await groups() == before
            assert await db.runtime_state_store.get_history(thread) == history
            assert len(model.requests) == before_calls
            assert await snapshot() == before_snapshot
        # Fresh valid click still continues; legacy clients also still work.
        target = second["group_id"]
        options = {"skip_questions":True}
        if route != "legacy":
            options["skip_question_group_id"] = target
        if route == "scoped_replay":
            # Malformed scope and scope attached to an ordinary continuation
            # must never admit a run or change the pending card.
            for index, bad in enumerate((
                {"skip_questions":True,"skip_question_group_id":""},
                {"skip_questions":True,"skip_question_group_id":42},
                {"skip_question_group_id":target},
                {"skip_questions":True,"skip_question_group_id":target,
                 "input":[{"type":"text","text":"not a skip"}]},
            )):
                invalid = await resume(f"invalid-{index}", **bad)
                assert "error" in invalid.response
                assert await groups() == before
                assert len(model.requests) == before_calls
        result = await resume("question-skip:"+target, **options)
        assert "error" not in result.response, result.response
        await settle()
        after = await groups()
        final_history = await db.runtime_state_store.get_history(thread)
        assert after[0] == first
        assert after[1]["closed_reason"] == "skipped"
        assert "answer" not in after[1]["questions"][0]
        assert len(model.requests) == before_calls+1
        duplicate = await resume("question-skip:"+target, **options)
        assert "error" not in duplicate.response, duplicate.response
        await settle()
        assert await groups() == after
        assert await db.runtime_state_store.get_history(thread) == final_history
        assert len(model.requests) == before_calls+1
        if route == "scoped_replay":
            conflict = await resume("question-skip:"+target, skip_questions=True,
                                    skip_question_group_id=old_id)
            assert "error" in conflict.response
            await settle()
            assert await groups() == after
            assert await db.runtime_state_store.get_history(thread) == final_history
            assert len(model.requests) == before_calls+1
    finally:
        await ctx.runtime_task_registry.shutdown()
        await live.wait_live_background_tasks()
        await db.close()
