"""Real queue admission, durable projection and model dispatch of question answers."""
import asyncio
import os

import pytest
from lamtools_core.app import open_core_app_db
from lamtools_core.app import live_operations as live
from lamtools_core.app.live.queue import handle_queue_create_operation, handle_queue_guidance_operation
from lamtools_core.app.live.queue_dispatch import _dispatch_next_queue_item
from lamtools_core.app.rust_db import get_rust_db
from lamtools_core.app.event_store import AppEventInput
from tests.test_same_turn_resume import context_for
from tests.test_supplemental_question_recovered import Model
from lamtools_core.llm import LLMStreamEvent, LLMToolCall


class GatedModel(Model):
    def __init__(self):
        super().__init__()
        self.questions = ["同名问题？", "同名问题？"]
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.block_next = False
        self.tail = False

    async def stream(self, request):
        if self.block_next:
            self.block_next = False
            self.entered.set()
            await self.release.wait()
            if not self.tail:
                self.requests.append(request)
                yield LLMStreamEvent(kind="done",tool_calls=[
                    LLMToolCall(id="one-step",name="list_dir",arguments={"path":"."})])
                return
        async for event in super().stream(request):
            yield event


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["direct", "direct_tail", "fallback", "queue", "queue_tail", "same_edit", "changed_edit", "plain", "restored", "restored_new"])
async def test_active_guidance_question_card_identity(tmp_path, monkeypatch, route):
    monkeypatch.setenv("LAMTOOLS_HOME", str(tmp_path / "home"))
    models = tmp_path / ".lam" / "config" / "models"
    models.mkdir(parents=True)
    (models / "fixture.jsonc").write_text('{"model_id":"fixture","capability":"text"}')
    model = GatedModel()
    db = await open_core_app_db(tmp_path / "core.db")
    ctx = await context_for(db, tmp_path, model)

    async def settle():
        async def wait():
            for _ in range(8):
                task = ctx.runtime_task_registry.task("thread")
                if task:
                    await asyncio.shield(task)
                await live.wait_live_background_tasks()
                if not ctx.runtime_task_registry.task("thread"):
                    return
            raise AssertionError("runtime did not settle")
        await asyncio.wait_for(wait(), 15)

    async def start(text, client, *, wait=True):
        out = await live.handle_turn_start_operation(request_id=1, params={
            "thread_id":"thread", "input":[{"type":"text","text":text}],
            "model_id":"fixture", "permission_preset":"full_access",
            "include_snapshot":False, "client_message_id":client,
        }, context=ctx)
        assert "error" not in out.response, out.response
        if wait:
            await settle()
        return out.runtime_start["turn_id"]

    async def groups():
        return (await db.runtime_state_store.get("thread")).metadata["question_groups"]

    async def metadata():
        async with db.session_factory() as session:
            return await db.persistence.load_metadata(session, "thread")

    try:
        if os.environ.get("SUNDAY_TEST_REQUIRE_NATIVE"):
            assert get_rust_db(db.session_factory).is_active
        original_turn = await start("ask me", "initial")
        for i in range(2):
            out=await live.handle_turn_resume_operation(request_id=2,params={
                "thread_id":"thread","turn_id":original_turn,
                "client_message_id":f"skip-{i}","skip_questions":True},context=ctx)
            assert "error" not in out.response, out.response
            await settle()
        a,b=await groups()
        assert len(await groups())==2 and a["status"]==b["status"]=="done"
        assert "answer" not in a["questions"][0] and "answer" not in b["questions"][0]
        working_turn=original_turn
        if route not in {"fallback","restored_new"}:
            model.block_next=True
            model.tail=route.endswith("_tail")
            working_turn=await start("keep working", "working", wait=False)
            await asyncio.wait_for(model.entered.wait(), 10)
        text="Q1 同名问题？：第一行\n第二行"
        answers={b["group_id"]:{"q1":"第一行\n第二行"}}
        params={"thread_id":"thread","input":[{"type":"text","text":text}],
                "turn_id":working_turn,"client_message_id":"guided","model_id":"fixture",
                "include_snapshot":False}
        if route != "plain":
            params["question_answers"]=answers
        if route in {"restored","restored_new"}:
            if route=="restored":
                task=ctx.runtime_task_registry.task("thread")
                await live.handle_turn_pause_operation(request_id=2,params={
                    "thread_id":"thread","turn_id":working_turn},context=ctx)
                await asyncio.gather(task, return_exceptions=True)
                await live.wait_live_background_tasks()
            async def seed(session):
                await db.persistence.append(session,AppEventInput(
                    thread_id="thread",turn_id=working_turn,method="turn/steered",
                    client_message_id="guided",payload={
                        "type":"turn","guidance_id":"guided","input":params["input"],
                        "runtime_input":params["input"],"question_answers":answers}))
            await db.persistence.write(seed)
            await ctx.runtime_task_registry.shutdown()
            await db.close()
            db=await open_core_app_db(tmp_path/"core.db")
            ctx=await context_for(db,tmp_path,model)
            if os.environ.get("SUNDAY_TEST_REQUIRE_NATIVE"):
                assert get_rust_db(db.session_factory).is_active
            assert await groups()==[a,b]
            if route=="restored":
                out=await live.handle_turn_resume_operation(request_id=6,params={
                    "thread_id":"thread","turn_id":working_turn,"client_message_id":"resume-restored"},context=ctx)
                assert "error" not in out.response, out.response
            else:
                await start("ordinary new input","current",wait=False)
        elif route in {"direct","direct_tail","fallback","plain"}:
            out=await live.handle_turn_steer_operation(request_id=3,params=params,context=ctx)
            assert "error" not in out.response, out.response
            result=out.response["result"]
            assert result["applied"] if route!="fallback" else (result["submitted"] or result["queued"])
            retry=await live.handle_turn_steer_operation(request_id=4,params=params,context=ctx)
            assert "error" not in retry.response, retry.response
        else:
            accepted=await handle_queue_create_operation(request_id=3,params=params,context=ctx)
            assert "error" not in accepted.response, accepted.response
            queue_id=accepted.response["result"]["queue_item"]["queue_item_id"]
            guide_params={"thread_id":"thread","turn_id":working_turn,"queue_item_id":queue_id,
                          "client_message_id":"queue-guided","include_snapshot":False}
            if route in {"same_edit","changed_edit"}:
                guide_params["text"]=text if route=="same_edit" else "ordinary changed instruction"
            out=await handle_queue_guidance_operation(request_id=4,params=guide_params,context=ctx)
            assert "error" not in out.response, out.response
            assert out.response["result"]["applied"], out.response
            retry=await handle_queue_guidance_operation(request_id=5,params=guide_params,context=ctx)
            assert "error" not in retry.response, retry.response
        if route not in {"fallback","restored","restored_new"}:
            assert await groups()==[a,b]
        model.release.set()
        await settle()
        final_a,final_b=await groups()
        assert "answer" not in final_a["questions"][0]
        if route in {"plain","changed_edit"}:
            assert "answer" not in final_b["questions"][0]
        else:
            assert final_b["questions"][0].get("answer")=="第一行\n第二行"
        assert (await metadata()).get("queue",[])==[]
        async with db.session_factory() as session:
            events=await db.persistence.list_after(session,thread_id="thread",after_seq=0)
            snapshot=await db.persistence.load(session,"thread")
        if route != "fallback":
            if not model.tail and route not in {"restored","restored_new"}:
                assert not any(e.method=="turn/accepted" and e.client_message_id in {"guided","queue-guided"} for e in events)
            assert sum(e.method=="turn/steered" and e.client_message_id in {"guided","queue-guided"} for e in events)==1
        if route not in {"plain","changed_edit"}:
            cards=[x for x in snapshot["core"]["items"].values()
                   if x.get("payload",{}).get("question_group_id")==b["group_id"]]
            assert len(cards)==1
            assert cards[0]["payload"]["questions"][0]["answer"]=="第一行\n第二行"
        history=await db.runtime_state_store.get_history("thread")
        assert sum(1 for row in history if row.get("role")=="user" and
                   (text if route!="changed_edit" else "ordinary changed instruction") in str(row.get("content","")).replace("\\n","\n"))==1
    finally:
        model.release.set()
        await ctx.runtime_task_registry.shutdown()
        await live.wait_live_background_tasks()
        await db.close()
