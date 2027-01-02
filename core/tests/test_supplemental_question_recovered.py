"""Actual live user question cards must keep their own answer across turns."""
import asyncio
import os

import pytest
from lamtools_core.app import open_core_app_db
from lamtools_core.app import live_operations as live
from lamtools_core.app.rust_db import get_rust_db
from lamtools_core.llm import LLMStreamEvent, LLMToolCall
from tests.test_same_turn_resume import context_for


class Model:
    def __init__(self):
        self.requests = []
        self.questions = ["选择甲？", "选择乙？"]

    async def complete(self, request):
        raise AssertionError("no network")

    async def stream(self, request):
        self.requests.append(request)
        if self.questions:
            title = self.questions.pop(0)
            yield LLMStreamEvent(kind="done", tool_calls=[LLMToolCall(
                id=f"ask-{len(self.requests)}", name="question",
                arguments={"question": title, "options": ["甲", "乙"]})])
        else:
            yield LLMStreamEvent(kind="content_delta", content="finished")
            yield LLMStreamEvent(kind="done")


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["resume_answer", "resume_skip", "new_supplement", "explicit_same_title", "control"])
async def test_actual_question_group_lifecycle(tmp_path, monkeypatch, route):
    monkeypatch.setenv("LAMTOOLS_HOME", str(tmp_path / "home"))
    models = tmp_path / ".lam" / "config" / "models"
    models.mkdir(parents=True)
    (models / "fixture.jsonc").write_text('{"model_id":"fixture","capability":"text"}')
    model = Model()
    if route == "explicit_same_title":
        model.questions = ["选择甲？", "选择甲？"]
    elif route != "new_supplement":
        model.questions = model.questions[:1]
    db = await open_core_app_db(tmp_path / "core.db")
    ctx = await context_for(db, tmp_path, model)
    async def settle():
        task = ctx.runtime_task_registry.task("thread")
        if task:
            await asyncio.wait_for(task, 15)
        await live.wait_live_background_tasks()
    async def start(text, client, answers=None):
        out = await live.handle_turn_start_operation(request_id=1, params={
            "thread_id":"thread", "input":[{"type":"text","text":text}],
            "model_id":"fixture", "permission_preset":"full_access",
            "include_snapshot":False, "client_message_id":client,
            **({"question_answers":answers} if answers is not None else {}),
        }, context=ctx)
        assert "error" not in out.response, out.response
        await settle()
        return out.runtime_start["turn_id"]
    async def groups():
        state = await db.runtime_state_store.get("thread")
        return state.metadata["question_groups"]
    async def closure_events():
        async with db.session_factory() as session:
            events = await db.persistence.list_after(session, thread_id="thread", after_seq=0)
        return [e for e in events if e.method=="core/runItem"
                and e.payload.get("payload",{}).get("type")=="questionGroup"
                and e.payload.get("payload",{}).get("closed_reason")]
    try:
        if os.environ.get("SUNDAY_TEST_REQUIRE_NATIVE"):
            assert get_rust_db(db.session_factory).is_active
        turn = await start("ask me", "initial")
        initial = (await groups())[0]
        assert initial["status"]=="pending", initial
        if route.startswith("resume"):
            params = {"thread_id":"thread","turn_id":turn,"client_message_id":"resume"}
            if route=="resume_skip":
                params["skip_questions"]=True
            else:
                params["input"]=[{"type":"text","text":"Q1 选择甲？：选甲"}]
            out=await live.handle_turn_resume_operation(request_id=2,params=params,context=ctx)
            assert "error" not in out.response, out.response
            await settle()
            current=(await groups())[0]
            assert current["status"]=="done", current
            assert current["closed_reason"]==("skipped" if route=="resume_skip" else "user_message")
            if route=="resume_answer":
                assert current["questions"][0]["answer"]=="选甲"
            else:
                assert "answer" not in current["questions"][0]
            ev=await closure_events()
            assert len(ev)==1
            assert ev[0].payload["payload"]["question_group_id"]==initial["group_id"]
            async with db.session_factory() as session:
                snap=await db.persistence.load(session,"thread")
            cards=[x for x in snap["core"]["items"].values()
                   if x.get("payload",{}).get("question_group_id")==initial["group_id"]]
            assert len(cards)==1
            assert cards[0]["status"]=="completed"
            assert cards[0]["payload"]["closed_reason"]==current["closed_reason"]
        else:
            # A genuine skip closes the first group, then the model may ask again.
            for i in range(2 if route in {"new_supplement", "explicit_same_title"} else 1):
                out=await live.handle_turn_resume_operation(request_id=10+i,params={
                    "thread_id":"thread","turn_id":turn,"client_message_id":f"skip-{i}",
                    "skip_questions":True},context=ctx)
                assert "error" not in out.response, out.response
                await settle()
            first=(await groups())[0]
            assert first["status"]=="done"
            if route=="control":
                await start("普通聊天", "normal")
                assert "answer" not in (await groups())[0]["questions"][0]
                return
            assert len(await groups())==2
            prior=len(await closure_events())
            if route == "explicit_same_title":
                _, second_group = await groups()
                await start("Q1 选择甲？：选乙", "second",
                            {second_group["group_id"]:{"q1":"选乙"}})
            else:
                await start("Q1 选择乙？：选乙", "second")
            a,b=await groups()
            assert "answer" not in a["questions"][0]
            assert b["questions"][0]["answer"]=="选乙"
            # A supplement targets the now-closed card, even after its run retired.
            await start("Q1 选择甲？：补答", "supplement",
                        {initial["group_id"]: {"q1":"补答"}} if route == "explicit_same_title" else None)
            a,b=await groups()
            assert a["questions"][0]["answer"]=="补答"
            assert b["questions"][0]["answer"]=="选乙"
            assert a["closed_at_ms"]==first["closed_at_ms"]
            assert len(await closure_events())==prior+2
            async with db.session_factory() as session:
                snap=await db.persistence.load(session,"thread")
            cards=[x for x in snap["core"]["items"].values()
                   if x.get("payload",{}).get("question_group_id")==initial["group_id"]]
            assert len(cards)==1
            assert cards[0]["payload"]["questions"][0]["answer"]=="补答"
            assert cards[0]["turn_id"]==turn
            # Keep the retired-run protection for unrelated or mismatched facts.
            from lamtools_core.event import RunItemEvent
            final=[e for e in await closure_events()
                   if e.payload["payload"]["question_group_id"]==initial["group_id"]][-1]
            assert final.payload["run_id"] in snap["core"]["turns"][turn]["retired_run_ids"]
            before=snap["core"]["turns"][turn].copy()
            payload=final.payload
            stale=RunItemEvent.from_dict({**payload, "event_id":"stale-model-card",
                 "status":"waiting", "payload":{**payload["payload"], "questions":[],
                        "closed_reason":""}})
            wrong=RunItemEvent.from_dict({**payload,"event_id":"wrong-group",
                 "payload":{**payload["payload"],"question_group_id":"wrong","questions":[]}})
            unknown=RunItemEvent.from_dict({**payload,"event_id":"unknown-card",
                "item_id":"unknown-card"})
            await db.persistence.append_batch_atomic(run_item_events=[stale,wrong,unknown])
            async with db.session_factory() as session:
                guarded=await db.persistence.load(session,"thread")
            assert guarded["core"]["turns"][turn]==before
            assert guarded["core"]["items"][cards[0]["item_id"]]["payload"]==cards[0]["payload"]
            assert "unknown-card" not in guarded["core"]["items"]
            before_repeat=len(await closure_events())
            await start("Q1 选择甲？：补答", "repeat",
                        {initial["group_id"]: {"q1":"补答"}} if route == "explicit_same_title" else None)
            assert len(await closure_events())==before_repeat
    finally:
        await ctx.runtime_task_registry.shutdown()
        await live.wait_live_background_tasks()
        await db.close()

def test_exact_title_matching_and_explicit_card_identity():
    from lamtools_core.app.live.question_groups import resolve_question_answers
    def group(gid,title):
        return {"group_id":gid,"status":"done","questions":[{"id":"q1","title":title}]}
    groups=[group("old","路径:甲"),group("new","路径:乙")]
    assert resolve_question_answers(groups,"Q1 路径:乙：答:案")=={"new":{"q1":"答:案"}}
    assert resolve_question_answers(groups,"Q1 路径:乙：答:案",{})=={"new":{"q1":"答:案"}}
    assert resolve_question_answers(groups,"Q1 路径：误答")=={}
    groups.append(group("duplicate","路径:乙"))
    assert resolve_question_answers(groups,"Q1 路径:乙：答")=={}
    assert resolve_question_answers(groups,"Q1 路径:乙：答",{"new":{"q1":"指定"}})=={"new":{"q1":"指定"}}

@pytest.mark.asyncio
@pytest.mark.parametrize("long_card", [False, True])
async def test_retired_question_projection_keeps_execution_fence(tmp_path, long_card):
    from lamtools_core.app.event_store import AppEventInput
    from lamtools_core.event import RunItemEvent
    db = await open_core_app_db(tmp_path / "projection.db")
    try:
        if os.environ.get("SUNDAY_TEST_REQUIRE_NATIVE"):
            assert get_rust_db(db.session_factory).is_active
        thread, turn, run = "thread", "turn", "run-old"
        raw = dict(thread_id=thread, turn_id=turn, run_id=run,
                   item_id="question", kind="message",
                   metadata={"runtime_phase":"runtime.question_group"})
        title = "甲？" + ("请确认内容。" * 400 if long_card else "")
        payload = {"type":"questionGroup","question_group_id":"group",
                   "questions":[{"id":"q1","title":title}]}
        await db.persistence.append_batch_atomic(run_item_events=[
            RunItemEvent(event_id="ask", status="waiting", payload=payload, **raw)])
        await db.persistence.append_batch_atomic(app_events=[
            AppEventInput(event_id="resume", thread_id=thread, turn_id=turn,
                          method="turn/started",payload={"resumed":True,"run_id":"run-new"})])
        async with db.session_factory() as session:
            snap = await db.persistence.load(session, thread)
        before = snap["core"]["turns"][turn].copy()
        assert run in before["retired_run_ids"], before
        assert before["active_run_id"] == "run-new"
        close = {**payload,"closed_reason":"user_message",
                 "questions":[{"id":"q1","title":title,"answer":"答"}]}
        await db.persistence.append_batch_atomic(run_item_events=[
            RunItemEvent(event_id="answer",status="completed",payload=close,**raw),
            RunItemEvent(event_id="stale",status="waiting",payload=payload,**raw),
            RunItemEvent(event_id="wrong",status="completed",payload={**close,"question_group_id":"wrong"},**raw),
            RunItemEvent(event_id="unknown",status="completed",payload=close,
                         **{**raw,"item_id":"unknown"})])
        if long_card:
            # A later slim item must not enlarge the replay bound for a card
            # and accidentally resurrect facts rejected by the execution fence.
            await db.persistence.append_batch_atomic(run_item_events=[
                RunItemEvent(event_id="unrelated", thread_id=thread, turn_id="other-turn",
                             run_id="other-run", item_id="other-item", kind="message",
                             status="completed", payload={"type":"agentMessage","text":"后"*2000})])
        async with db.session_factory() as session:
            guarded = await db.persistence.load(session, thread)
            store = db.persistence.snapshot_store
            row = await session.get(store.snapshot_model, thread)
            fallback = await store._assemble(session, row, thread)
        assert fallback["core"]["items"]["question"]["payload"] == close
        assert fallback["core"]["turns"][turn] == before
        assert guarded["core"]["turns"][turn] == before
        assert guarded["core"]["items"]["question"]["payload"] == close
        assert guarded["core"]["items"]["question"]["status"] == "completed"
        assert "unknown" not in guarded["core"]["items"]
    finally:
        await db.close()
