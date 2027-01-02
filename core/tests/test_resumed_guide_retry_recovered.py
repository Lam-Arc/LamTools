"""A durable accepted guidance receipt must not resurrect consumed instructions."""
import asyncio
import os

import pytest

from lamtools_core.app import open_core_app_db
from lamtools_core.app.rust_db import get_rust_db
from lamtools_core.app.steering import pending_steering, record_consumed_guidance
from tests.test_sunday_history_archive import live, turn, call


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["turn.steer", "queue.guide"])
@pytest.mark.parametrize("state", ["durable", "legacy", "pending", "foreign"])
async def test_rebuilt_registry_guidance_receipt(tmp_path, route, state):
    db = await open_core_app_db(tmp_path / "core.db")
    tasks = []
    try:
        if os.environ.get("SUNDAY_TEST_REQUIRE_NATIVE"):
            assert get_rust_db(db.session_factory).is_active
        _, thread, _ = await db.project_store.create_with_initial_session(tmp_path / "project")
        thread_id = thread.id
        ctx = live(db)
        await turn(db, thread_id, "run", status="running")
        registry = ctx.host.runtime_task_registry
        def register(run):
            task = asyncio.create_task(asyncio.sleep(60))
            tasks.append(task)
            assert registry.register(thread_id, task, run_id=run, turn_id=run)
        register("run")
        params = dict(thread_id=thread_id, turn_id="run", client_message_id="request",
                      include_snapshot=False)
        text = "original guidance"
        if route == "turn.steer":
            params["input"] = [{"type":"text","text":text}]
        else:
            queued = await call(ctx, "queue.create", {"thread_id":thread_id,
                      "input":[{"type":"text","text":text}]})
            params["queue_item_id"] = queued["result"]["queue_item"]["queue_item_id"]
        accepted = await call(ctx, route, params)
        assert accepted["result"]["applied"]
        if state in {"durable","legacy"}:
            assert registry.consume_guidance(thread_id, run_id="run") == [text]
            if state == "durable":
                await record_consumed_guidance(db.session_factory, thread_id=thread_id,
                    turn_id="run", guidance_ids=["request"], event_store=db.event_store,
                    write_coordinator=db.persistence.write_coordinator)
                await db.runtime_state_store.replace_history(thread_id, [])
            else:
                await db.runtime_state_store.append_history(thread_id, [
                   {"role":"user","content":text,"metadata":{"guidance_ids":["request"]}}])
        assert [x["id"] for x in await pending_steering(db.session_factory,thread_id)] == (
            ["request"] if state in {"pending","foreign"} else [])
        # The old run is no longer registered. The replacement task represents
        # the same persisted turn resumed after pause, or a different owner.
        registry.release_run(thread_id,run_id="run")
        tasks[0].cancel()
        await asyncio.gather(tasks[0],return_exceptions=True)
        active = "other" if state == "foreign" else "run"
        register(active)
        replay = await call(ctx,route,params)
        assert replay["result"]["reason"] == "already_applied"
        assert replay["result"]["events"] == accepted["result"]["events"]
        assert registry.consume_guidance(thread_id,run_id=active) == (
            [text] if state == "pending" else [])
        replay2 = await call(ctx,route,params)
        assert replay2["result"]["events"] == accepted["result"]["events"]
        assert registry.consume_guidance(thread_id,run_id=active) == []
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["turn.steer", "queue.guide"])
async def test_real_pause_resume_retried_consumed_instruction(tmp_path, monkeypatch, route):
    from tests.test_guidance_consumption_durable import context_for, _model_dir
    from lamtools_core.app.live_operations import (
        handle_turn_start_operation, handle_turn_pause_operation,
        handle_turn_resume_operation, wait_live_background_tasks)
    from lamtools_core.kernel import CoreLoopKernel
    from lamtools_core.llm import LLMStreamEvent, LLMToolCall
    from lamtools_core.tool import ToolResult

    _model_dir(tmp_path)
    class Model:
        def __init__(self):
            self.requests = []
            self.entered = [asyncio.Event() for _ in range(4)]
            self.release = [asyncio.Event() for _ in range(4)]
        async def complete(self, request):
            raise AssertionError("no paid calls")
        async def stream(self, request):
            index = len(self.requests)
            self.requests.append(request)
            assert index < 4
            self.entered[index].set()
            await self.release[index].wait()
            if index in {0, 2}:
                yield LLMStreamEvent(kind="done",tool_calls=[
                    LLMToolCall(id=f"step-{index}",name="list_dir",arguments={"path":"."})])
            else:
                yield LLMStreamEvent(kind="content_delta",content="finished")
                yield LLMStreamEvent(kind="done")
    model = Model()
    async def tool(self,state,call,**kwargs):
        return ToolResult(call_id=call.id,name=call.name,status="ok",content="ok")
    monkeypatch.setattr(CoreLoopKernel,"_execute_tool",tool)
    db = await open_core_app_db(tmp_path/"core.db")
    ctx = await context_for(db,tmp_path,model)
    thread = "real-resumed"
    marker = "CONSUMED_GUIDE_MUST_NOT_REPEAT"
    async def entered(i):
        await asyncio.wait_for(model.entered[i].wait(),10)
    def count(i):
        return sum(str(m.content).count(marker) for m in model.requests[i].messages)
    try:
        if os.environ.get("SUNDAY_TEST_REQUIRE_NATIVE"):
            assert get_rust_db(db.session_factory).is_active
        started = await handle_turn_start_operation(request_id=1,params={
            "thread_id":thread,"input":[{"type":"text","text":"task"}],
            "model_id":"fixture","permission_preset":"full_access","include_snapshot":False}, context=ctx)
        run=started.runtime_start["turn_id"]
        await entered(0)
        params = dict(thread_id=thread,turn_id=run,client_message_id="guide-id",include_snapshot=False)
        if route=="turn.steer":
            params["input"]=[{"type":"text","text":marker}]
        else:
            queued=await call(ctx,"queue.create",{"thread_id":thread,
                "input":[{"type":"text","text":marker}]})
            params["queue_item_id"]=queued["result"]["queue_item"]["queue_item_id"]
        first=await call(ctx,route,params)
        assert first["result"]["applied"]
        model.release[0].set()
        await entered(1)
        assert count(1)==1
        assert await pending_steering(db.session_factory,thread)==[]
        task=ctx.runtime_task_registry.task(thread)
        await handle_turn_pause_operation(request_id=3,params={"thread_id":thread,"turn_id":run},context=ctx)
        await asyncio.gather(task,return_exceptions=True)
        await wait_live_background_tasks()
        assert ctx.runtime_task_registry.task(thread) is None
        # Simulate compaction view writeback: remove the consumed message,
        # retaining actual tool history and the durable guidance ACK.
        history=await db.runtime_state_store.get_history(thread)
        assert any(marker in str(m.get("content")) for m in history)
        await db.runtime_state_store.replace_history(thread,[
            m for m in history if marker not in str(m.get("content"))])
        resumed=await handle_turn_resume_operation(request_id=4,
            params={"thread_id":thread,"turn_id":run},context=ctx)
        assert "error" not in resumed.response,resumed.response
        await entered(2)
        assert count(2)==0
        replay=await call(ctx,route,params)
        assert replay["result"]["events"]==first["result"]["events"]
        model.release[2].set()
        await entered(3)
        assert count(3)==0
        model.release[3].set()
        task=ctx.runtime_task_registry.task(thread)
        if task:
            await asyncio.wait_for(task,10)
        await wait_live_background_tasks()
        assert len(model.requests)==4
    finally:
        for event in model.release:
            event.set()
        task=ctx.runtime_task_registry.task(thread)
        if task:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
        ctx.runtime_task_registry.clear()
        await wait_live_background_tasks()
        await db.close()
