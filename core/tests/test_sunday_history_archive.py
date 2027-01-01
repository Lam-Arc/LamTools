import asyncio
from uuid import uuid4
from lamtools_core.llm import LLMResponse
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from sqlalchemy import select

from lamtools_core.app import open_core_app_db
from lamtools_core.app.core_db import CoreAppEvent, CoreSundayHistoryArchive
from lamtools_core.app.core_session_store import CoreDbSessionStore
from lamtools_core.app.delegations import register_delegation, delegation_request
from lamtools_core.app.event_store import AppEventInput
from lamtools_core.app.live.context import CoreLiveContext, CoreLiveOperationHost
from lamtools_core.app.operation_catalog import OperationCatalog
from lamtools_core.event import RunItemEvent
from lamtools_core.runtime import RuntimeState, RuntimeTaskRegistry


def live(db):
    host = CoreLiveOperationHost(
        session_factory=db.session_factory, persistence=db.persistence,
        hub=SimpleNamespace(publish=AsyncMock()), sync_journal=db.sync_journal,
        session_store=CoreDbSessionStore(lambda: db), session_actors=db.session_actors,
        runtime_task_registry=RuntimeTaskRegistry(), runtime_state_store=db.runtime_state_store,
    )
    return CoreLiveContext(operations=OperationCatalog(), host=host)


async def call(ctx, name, params):
    return (await ctx.host.execute(name, request_id=1, params=params, context=ctx)).response


async def turn(db, thread, name, status="completed"):
    await db.persistence.append_batch_atomic(
        app_events=[AppEventInput(thread_id=thread, method="turn/accepted", turn_id=name,
                                  payload={"turn_id": name, "input": "user message"})],
        run_item_events=[
            RunItemEvent(kind="message", thread_id=thread, turn_id=name, item_id=f"{name}:user",
                         status="completed", payload={"role": "user", "content": f"secret-{name}"}),
            RunItemEvent(kind="message", thread_id=thread, turn_id=name, item_id=f"{name}:assistant",
                         status="completed", payload={"role": "assistant", "content": f"answer-{name}"}),
            RunItemEvent(kind="status", thread_id=thread, turn_id=name, item_id=f"{name}:terminal",
                         status=status, payload={"status": status}),
        ])


@pytest.mark.asyncio
@pytest.mark.parametrize("backend", ["python", "rust"])
async def test_archive_reset_retrieval_sync_no_delegation_loss(tmp_path, monkeypatch, backend):
    if backend == "python":
        monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    else:
        monkeypatch.delenv("LAMTOOLS_DISABLE_RUST_DB", raising=False)
    path = tmp_path / "core.db"
    db = await open_core_app_db(path)
    try:
        if backend == "rust" and not (db.rust_db and db.rust_db.is_active):
            pytest.skip("Native DB unavailable")
        assert bool(db.rust_db and db.rust_db.is_active) == (backend == "rust")
        _, home = await db.project_store.ensure_protagonist(tmp_path / "home")
        _, target, _ = await db.project_store.create_with_initial_session(tmp_path / "n")
        ctx = live(db)
        await turn(db, home.id, "old")
        await db.runtime_state_store.save_checkpoint(
            RuntimeState(session_id=home.id, status="completed",
                         metadata={"context_compaction": {"summary": "old-context"}}),
            [{"role": "user", "content": "old-model-context"}])
        delegation_id, _ = await register_delegation(ctx, source=home.id, target=target.id,
            target_title="N", text="keep task running", client_id="old-delegation")
        reset_id = uuid4().hex
        payload = {"thread_id": home.id, "client_message_id": reset_id}
        result = await call(ctx, "session.sunday.reset", payload)
        assert "error" not in result, result
        archive = result["result"]["archive"]
        assert archive["id"] == reset_id
        assert await db.runtime_state_store.get_history(home.id) == []
        state = await db.runtime_state_store.get(home.id)
        assert state.metadata == {}
        assert (await delegation_request(ctx, source=home.id, delegation_id=delegation_id))["summary"] == "keep task running"
        async with db.session_factory() as conn:
            active = await db.snapshot_store.load(conn, home.id)
            assert not active["core"]["items"], active
            assert active["sunday_history_started_at"] == archive["created_at"]
            assert active["session"]["title"] == "Sunday"
            saved = await conn.get(CoreSundayHistoryArchive, reset_id)
            assert "secret-old" in str(saved.snapshot_json)
            assert "old-model-context" in str(saved.history_json)
            assert "old-context" in str(saved.runtime_json)
            events = (await conn.scalars(select(CoreAppEvent).where(CoreAppEvent.thread_id == home.id))).all()
            assert any(r.method == "conversation/delegationRequested" for r in events)
            assert any(r.method == "session/rollback" and r.payload_json["snapshot_required"] for r in events)
            # A raw journal rebuild must not resurrect old messages.
            rebuilt = db.snapshot_store.projector.reduce(home.id, [db.event_store._to_envelope(e) for e in events])
            assert not rebuilt["core"]["items"]
        assert (await call(ctx, "session.sunday.reset", payload))["result"]["archive"] == archive
        listed = await call(ctx, "session.sunday.archives", {"thread_id": home.id})
        assert listed["result"]["archives"] == [archive]
        view = await call(ctx, "session.sunday.archive.read", {"thread_id": home.id, "archive_id": reset_id})
        assert "secret-old" in str(view["result"]["snapshot"])
        denied = await call(ctx, "session.sunday.archive.read", {"thread_id": target.id, "archive_id": reset_id})
        assert "error" in denied
        await turn(db, home.id, "new")
        async with db.session_factory() as conn:
            active = await db.snapshot_store.load(conn, home.id)
            assert "secret-new" in str(active)
            assert "secret-old" not in str(active)
    finally:
        await db.close()
    db = await open_core_app_db(path)
    try:
        ctx = live(db)
        listed = await call(ctx, "session.sunday.archives", {"thread_id": home.id})
        assert listed["result"]["archives"] == [archive]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_reset_rejects_live_personal_turn_and_non_personal_thread(tmp_path, monkeypatch):
    monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        _, home = await db.project_store.ensure_protagonist(tmp_path / "home")
        _, target, _ = await db.project_store.create_with_initial_session(tmp_path / "n")
        ctx = live(db)
        await turn(db, home.id, "running", status="running")
        rejected = await call(ctx, "session.sunday.reset", {"thread_id": home.id, "client_message_id": uuid4().hex})
        assert "busy" in rejected["error"]["message"]
        denied = await call(ctx, "session.sunday.reset", {"thread_id": target.id, "client_message_id": uuid4().hex})
        assert "error" in denied
        listed = await call(ctx, "session.sunday.archives", {"thread_id": home.id})
        assert not listed["result"]["archives"]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_empty_reset_retry_does_not_archive_new_message(tmp_path, monkeypatch):
    monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        _, home = await db.project_store.ensure_protagonist(tmp_path / "home")
        ctx = live(db)
        params = {"thread_id": home.id, "client_message_id": uuid4().hex}
        first = await call(ctx, "session.sunday.reset", params)
        assert first["result"] == {"archive": None, "reset": True}
        await turn(db, home.id, "after")
        assert (await call(ctx, "session.sunday.reset", params))["result"] == first["result"]
        async with db.session_factory() as conn:
            assert "secret-after" in str(await db.snapshot_store.load(conn, home.id))
        assert not (await call(ctx, "session.sunday.archives", {"thread_id": home.id}))["result"]["archives"]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_archive_byte_paging_keeps_split_turn_and_context_user(tmp_path, monkeypatch):
    monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        _, home = await db.project_store.ensure_protagonist(tmp_path / "home")
        ctx = live(db)
        thread_id, turn_id = home.id, "split"
        await db.persistence.append_batch_atomic(
            app_events=[AppEventInput(thread_id=thread_id, method="turn/accepted", turn_id=turn_id,
                payload={"turn_id": turn_id, "input": "context question"})],
            run_item_events=[
                RunItemEvent(kind="message", thread_id=thread_id, turn_id=turn_id, item_id="split-user",
                    status="completed", payload={"role": "user", "content": "context question"}),
                RunItemEvent(kind="message", thread_id=thread_id, turn_id=turn_id, item_id="split-first",
                    status="completed", payload={"role": "assistant", "content": "earlier:" + "a" * 1_120_000}),
                RunItemEvent(kind="message", thread_id=thread_id, turn_id=turn_id, item_id="split-last",
                    status="completed", payload={"role": "assistant", "content": "later:" + "b" * 1_120_000}),
                RunItemEvent(kind="status", thread_id=thread_id, turn_id=turn_id, item_id="split-terminal",
                    status="completed", payload={"status": "completed"}),
            ])
        reset_id = uuid4().hex
        reset = await call(ctx, "session.sunday.reset", {"thread_id": thread_id, "client_message_id": reset_id})
        assert "error" not in reset, reset
        params = {"thread_id": thread_id, "archive_id": reset_id}
        newest = (await call(ctx, "session.sunday.archive.read", params))["result"]["snapshot"]
        assert newest["history_page"]["has_more"]
        assert "split-last" in newest["core"]["items"]
        assert "split-first" not in newest["core"]["items"]
        cursor = newest["history_page"]
        older = (await call(ctx, "session.sunday.archive.read", {**params,
            "before_item_id": cursor["next_before_item_id"], "before_seq": cursor["next_before_seq"]}))["result"]["snapshot"]
        assert "split-first" in older["core"]["items"]
        assert "split-last" not in older["core"]["items"]
        all_items = set(newest["core"]["items"]) | set(older["core"]["items"])
        seen_cursors = set()
        page = older
        while page["history_page"]["has_more"]:
            cursor = page["history_page"]
            token = (cursor["next_before_item_id"], cursor["next_before_seq"])
            assert token not in seen_cursors
            seen_cursors.add(token)
            assert len(seen_cursors) <= 4
            page = (await call(ctx, "session.sunday.archive.read", {**params,
                "before_item_id": token[0], "before_seq": token[1]}))["result"]["snapshot"]
            all_items.update(page["core"]["items"])
        assert {"split-first", "split-last", "split-user"} <= all_items
        assert "earlier:" in str(older["core"]["items"]["split-first"])
        assert "later:" in str(newest["core"]["items"]["split-last"])
    finally:
        await db.close()

@pytest.mark.asyncio
@pytest.mark.parametrize("backend", ["python", "rust"])
async def test_archive_summary_restore_and_delete_preserve_current_conversation(tmp_path, monkeypatch, backend):
    if backend == "python":
        monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    else:
        monkeypatch.delenv("LAMTOOLS_DISABLE_RUST_DB", raising=False)
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        if backend == "rust" and not (db.rust_db and db.rust_db.is_active):
            pytest.skip("Native DB unavailable")
        _, home = await db.project_store.ensure_protagonist(tmp_path / "home")
        _, other, _ = await db.project_store.create_with_initial_session(tmp_path / "other")
        ctx = live(db)
        await turn(db, home.id, "old")
        key = uuid4().hex
        reset = {"thread_id": home.id, "client_message_id":key}
        assert "error" not in await call(ctx, "session.sunday.reset", reset)
        await turn(db, home.id, "new")
        await db.runtime_state_store.save_checkpoint(RuntimeState(session_id=home.id, status="completed"),
            [{"role":"user","content":"current-model-context"}])
        p = {"thread_id":home.id, "archive_id":key}
        model = AsyncMock(return_value=LLMResponse(content="- Archived objective and outcome."))
        ctx.host.llm_client = SimpleNamespace(complete=model)
        ctx.host.default_model_id = "archive-test"
        pending = await call(ctx,"session.sunday.archive.summary",p)
        assert pending["result"]["status"] == "generating"
        for _ in range(100):
            await asyncio.sleep(.02)
            result = (await call(ctx,"session.sunday.archive.summary",p))["result"]
            if result["status"] == "ready":
                break
        assert result["status"] == "ready", result
        summary = result["summary"]
        source = model.call_args.args[0].messages[-1].content
        assert "secret-old" in source and "answer-old" in source and "secret-new" not in source
        assert summary == "- Archived objective and outcome."
        assert model.call_count == 1
        async with db.session_factory() as conn:
            before = await db.snapshot_store.load(conn,home.id)
        before_history = await db.runtime_state_store.get_history(home.id)
        first = await call(ctx,"session.sunday.archive.restore",p)
        assert first["result"] == {"restored":True,"inserted":True}, first
        assert (await call(ctx,"session.sunday.archive.restore",p))["result"]["inserted"] is False
        assert (await call(ctx,"session.sunday.archive.summary",p))["result"] == {"summary":summary,"restored":True,"status":"ready"}
        history = await db.runtime_state_store.get_history(home.id)
        assert [(m["role"],m["content"]) for m in history[:-1]] == [(m["role"],m["content"]) for m in before_history]
        assert summary in history[-1]["content"]
        assert history[-1]["metadata"]["sunday_archive_reference"] == key
        assert "error" in await call(ctx,"session.sunday.archive.delete",{**p,"thread_id":other.id})
        assert (await call(ctx,"session.sunday.archive.delete",p))["result"]["deleted"]
        assert "error" in await call(ctx,"session.sunday.archive.summary",p)
        assert "error" in await call(ctx,"session.sunday.archive.read",p)
        assert "error" in await call(ctx,"session.sunday.archive.restore",p)
        assert not (await call(ctx,"session.sunday.archives",{"thread_id":home.id}))["result"]["archives"]
        assert await db.runtime_state_store.get_history(home.id) == history
        assert (await call(ctx,"session.sunday.reset",reset))["result"]["archive"] is None
        async with db.session_factory() as conn:
            assert await db.snapshot_store.load(conn,home.id) == before
            tombstone = await conn.get(CoreSundayHistoryArchive,key)
            assert tombstone.item_count == 0 and not tombstone.snapshot_json and not tombstone.history_json
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_long_archive_fits_one_full_request_with_model_output_allowance(monkeypatch):
    from lamtools_core.app.live.sunday_history import _summarize_archive
    from lamtools_core.cli_commands import config
    monkeypatch.setattr(config, "load_llm_config", lambda **_: SimpleNamespace(
        context_window=131072, max_output_tokens=16384))
    complete_summary = "## Summary\n" + "A material fact, preserved. " * 500
    model = AsyncMock(return_value=LLMResponse(content=complete_summary))
    ctx = SimpleNamespace(host=SimpleNamespace(llm_client=SimpleNamespace(complete=model)))
    messages = [("user", "first"), ("assistant", "middle " + "z"*15000),
                ("user", "last" + "x"*1000), ("user", "repeat"), ("user", "repeat")]
    result = await _summarize_archive(ctx, messages, "test")
    assert model.call_count == 1
    request = model.call_args.args[0]
    assert request.messages[-1].content == "\n\n".join(f"{role}: {content}" for role, content in messages)
    assert request.max_tokens == 16384 and request.model == "test"
    assert request.temperature == 0 and request.metadata["reasoning_level"] == "off"
    assert not request.tools and "3-6" not in request.messages[0].content
    assert result == complete_summary.strip()


@pytest.mark.asyncio
async def test_input_fits_when_full_output_reserve_would_not(monkeypatch):
    from lamtools_core.app.live.sunday_history import _summarize_archive
    from lamtools_core.cli_commands import config
    monkeypatch.setattr(config, "load_llm_config", lambda **_: SimpleNamespace(
        context_window=16384, max_output_tokens=12000))
    complete = AsyncMock(return_value=LLMResponse(content="Complete markdown"))
    ctx = SimpleNamespace(host=SimpleNamespace(llm_client=SimpleNamespace(complete=complete)))
    messages = [("user", "begin " + "a" * 13000 + " end")]
    assert await _summarize_archive(ctx, messages, "medium") == "Complete markdown"
    assert complete.call_count == 1
    req = complete.call_args.args[0]
    assert req.messages[-1].content.endswith(" end")
    assert 256 <= req.max_tokens < 12000


@pytest.mark.asyncio
async def test_context_overflow_uses_existing_compactor_then_one_final_markdown(monkeypatch):
    from lamtools_core.app.live.sunday_history import _summarize_archive
    from lamtools_core.cli_commands import config
    from lamtools_core.llm import LLMStreamEvent
    monkeypatch.setattr(config, "load_llm_config", lambda **_: SimpleNamespace(
        context_window=8192, max_output_tokens=1024))
    stream_calls = []
    markers = [f"FACT_{i}_" for i in range(8)]
    async def stream(request):
        stream_calls.append(request)
        source = " ".join(str(m.content) for m in request.messages)
        covered = " ".join(marker for marker in markers if marker in source)
        yield LLMStreamEvent(kind="content_delta", content=covered or "summary")
        yield LLMStreamEvent(kind="done", finish_reason="stop")
    complete = AsyncMock(return_value=LLMResponse(content="## Complete archive Markdown"))
    ctx = SimpleNamespace(host=SimpleNamespace(llm_client=SimpleNamespace(complete=complete, stream=stream)))
    messages = [("user", marker + "a"*1900) for marker in markers]
    result = await _summarize_archive(ctx, messages, "small")
    assert len(stream_calls) > 1  # real shared compactor, not archive-specific chunks
    source = " ".join(str(m.content) for req in stream_calls for m in req.messages)
    assert all(marker in source for marker in markers)
    assert complete.call_count == 1
    final = complete.call_args.args[0]
    assert final.max_tokens == 1024 and final.model == "small"
    assert final.metadata["thinking_enabled"] is False
    assert all(marker in final.messages[-1].content for marker in markers)
    assert result == "## Complete archive Markdown"


@pytest.mark.asyncio
async def test_provider_overflow_uses_compactor_with_known_context_only(monkeypatch):
    from lamtools_core.app.live import sunday_history
    from lamtools_core.cli_commands import config
    from lamtools_core.kernel.errors import TokenOverflowError
    from lamtools_core.llm import LLMStreamEvent
    monkeypatch.setattr(config, "load_llm_config", lambda **_: SimpleNamespace(
        context_window=32768, max_output_tokens=2048))
    stream_calls = []
    async def stream(request):
        stream_calls.append(request)
        source = " ".join(str(m.content) for m in request.messages)
        yield LLMStreamEvent(kind="content_delta", content=" ".join(
            marker for marker in ["alpha marker", "omega marker"] if marker in source) or "summary")
        yield LLMStreamEvent(kind="done", finish_reason="stop")
    complete = AsyncMock(side_effect=[TokenOverflowError("provider context window exceeded"),
                                     LLMResponse(content="Complete Markdown")])
    ctx = SimpleNamespace(host=SimpleNamespace(llm_client=SimpleNamespace(complete=complete, stream=stream)))
    messages = [("user", "alpha marker " + "a" * 1000), ("assistant", "omega marker " + "b"*1000)]
    assert await sunday_history._summarize_archive(ctx, messages, "known") == "Complete Markdown"
    assert complete.call_count == 2
    assert "alpha marker" in complete.call_args_list[0].args[0].messages[-1].content
    assert stream_calls and all(x in " ".join(str(m.content) for req in stream_calls for m in req.messages)
                                for x in ("alpha marker","omega marker"))
    assert "alpha marker" in complete.call_args_list[1].args[0].messages[-1].content
    monkeypatch.setattr(config, "load_llm_config", lambda **_: SimpleNamespace(context_window=0, max_output_tokens=2048))
    complete.reset_mock()
    stream_calls.clear()
    complete.side_effect = TokenOverflowError("secret provider body")
    with pytest.raises(sunday_history.ArchiveSummaryLimitError, match="configure its context window") as error:
        await sunday_history._summarize_archive(ctx, messages, "unknown")
    assert "secret provider body" not in str(error.value)
    assert "Original history is retained" in str(error.value)
    assert complete.call_count == 1 and not stream_calls


@pytest.mark.asyncio
async def test_full_archive_api_long_history_output_failure_preserves_original(tmp_path, monkeypatch):
    from lamtools_core.cli_commands import config
    monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    monkeypatch.setattr(config, "load_llm_config", lambda **_: SimpleNamespace(
        context_window=131072, max_output_tokens=16384))
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        _, home = await db.project_store.ensure_protagonist(tmp_path / "home")
        ctx = live(db)
        user = "long-start " + "a" * 21000 + " long-end"
        await db.persistence.append_batch_atomic(
            app_events=[AppEventInput(thread_id=home.id, method="turn/accepted", turn_id="long",
                                      payload={"type": "turn", "input": [{"type":"text","text":user}]}),
                        AppEventInput(thread_id=home.id, method="item/started", turn_id="long", item_id="long:user",
                                     payload={"type":"userMessage","status":"completed","content":[{"type":"text","text":user}]})],
            run_item_events=[
                RunItemEvent(kind="message", thread_id=home.id, turn_id="long", item_id="long:reply",
                             status="completed", payload={"type":"agentMessage","content":"the answer"}),
                RunItemEvent(kind="status", thread_id=home.id, turn_id="long", item_id="long:terminal",
                             status="completed", payload={"type":"turn","status":"completed"}),
            ])
        key = uuid4().hex
        assert "error" not in await call(ctx, "session.sunday.reset", {"thread_id": home.id, "client_message_id": key})
        p = {"thread_id":home.id, "archive_id":key}
        ctx.host.default_model_id = "archive-test"
        model = AsyncMock(side_effect=[
            LLMResponse(content="truncated partial", finish_reason="length"),
            LLMResponse(content="## Full markdown\n" + "verified facts " * 600),
        ])
        ctx.host.llm_client = SimpleNamespace(complete=model)
        async def wait_status(status):
            for _ in range(100):
                result = (await call(ctx, "session.sunday.archive.summary", p))["result"]
                if result["status"] == status:
                    return result
                await asyncio.sleep(.02)
            pytest.fail("summary did not reach " + status)
        await call(ctx, "session.sunday.archive.summary", p)
        fail = await wait_status("failed")
        assert "output limit" in fail["error"] and "Original history is retained" in fail["error"]
        assert "summary" not in fail
        old = await call(ctx, "session.sunday.archive.read", p)
        assert "long-start" in str(old) and "long-end" in str(old) and "the answer" in str(old)
        assert model.call_count == 1
        assert user in model.call_args.args[0].messages[-1].content
        await call(ctx, "session.sunday.archive.summary", {**p, "retry":True})
        ready = await wait_status("ready")
        assert ready["summary"].startswith("## Full markdown")
        assert len(ready["summary"]) > 8000
        assert model.call_count == 2  # one full request for each explicit attempt
        assert model.call_args.args[0].max_tokens == 16384
        old_after = await call(ctx, "session.sunday.archive.read", p)
        assert old_after == old
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_summary_failure_is_retriable_and_delete_cancels_generation(tmp_path, monkeypatch):
    monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        _, home = await db.project_store.ensure_protagonist(tmp_path / "home")
        ctx = live(db)
        await turn(db, home.id, "old")
        key = uuid4().hex
        await call(ctx, "session.sunday.reset", {"thread_id": home.id, "client_message_id":key})
        p = {"thread_id":home.id, "archive_id":key}
        async def wait_status(status):
            for _ in range(100):
                result = (await call(ctx, "session.sunday.archive.summary", p))["result"]
                if result["status"] == status:
                    return result
                await asyncio.sleep(.02)
            pytest.fail("summary did not reach " + status)
        ctx.host.default_model_id = "archive-test"
        model = AsyncMock(side_effect=RuntimeError("SENSITIVE_PROVIDER_DETAIL"))
        ctx.host.llm_client = SimpleNamespace(complete=model)
        await call(ctx, "session.sunday.archive.summary", p)
        failed = await wait_status("failed")
        assert "SENSITIVE_PROVIDER_DETAIL" not in str(failed)
        assert "summary" not in failed
        assert "error" in await call(ctx, "session.sunday.archive.restore", p)
        assert model.call_count == 1
        started = asyncio.Event()
        stopped = asyncio.Event()
        async def slow(_):
            started.set()
            try:
                await asyncio.sleep(60)
            finally:
                stopped.set()
        model.side_effect = slow
        await call(ctx, "session.sunday.archive.summary", {**p, "retry":True})
        await asyncio.wait_for(started.wait(), 2)
        assert (await call(ctx, "session.sunday.archive.summary", p))["result"]["status"] == "generating"
        assert model.call_count == 2
        await call(ctx, "session.sunday.archive.delete", p)
        await asyncio.wait_for(stopped.wait(), 2)
        assert "error" in await call(ctx, "session.sunday.archive.summary", p)
        async with db.session_factory() as conn:
            archive = await conn.get(CoreSundayHistoryArchive, key)
            assert not archive.runtime_json and archive.item_count == 0
    finally:
        await db.close()

@pytest.mark.asyncio
@pytest.mark.parametrize("backend", ["python", "rust"])
async def test_each_archive_summarizes_its_visible_transcript_in_order(tmp_path, monkeypatch, backend):
    if backend == "python":
        monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    else:
        monkeypatch.delenv("LAMTOOLS_DISABLE_RUST_DB", raising=False)
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        if backend == "rust" and not (db.rust_db and db.rust_db.is_active):
            pytest.skip("Native DB unavailable")
        _, home = await db.project_store.ensure_protagonist(tmp_path / "home")
        ctx = live(db)
        async def real_turn(name):
            await db.persistence.append_batch_atomic(
                app_events=[
                    AppEventInput(thread_id=home.id, method="turn/accepted", turn_id=name,
                                  payload={"type": "turn", "input": [{"type": "text", "text": f"question-{name}"}]}),
                    AppEventInput(thread_id=home.id, method="item/started", turn_id=name,
                                  item_id=f"{name}:user",
                                  payload={"type": "userMessage", "status": "completed",
                                           "content": [{"type": "text", "text": f"question-{name}"}]}),
                ],
                run_item_events=[
                    RunItemEvent(kind="message", thread_id=home.id, turn_id=name, item_id=f"{name}:reply",
                                 status="completed", payload={"type": "agentMessage", "content": f"answer-{name}"}),
                    RunItemEvent(kind="message", thread_id=home.id, turn_id=name, item_id=f"{name}:worker",
                                 status="completed", payload={"type": "agentMessage", "content": f"hidden-worker-{name}",
                                                              "sub_agent": {"id": "child"}}),
                    RunItemEvent(kind="status", thread_id=home.id, turn_id=name, item_id=f"{name}:terminal",
                                 status="completed", payload={"type": "turn", "status": "completed"}),
                ])
        async def reset():
            key = uuid4().hex
            response = await call(ctx, "session.sunday.reset", {"thread_id": home.id, "client_message_id": key})
            assert "error" not in response, response
            return key
        await real_turn("first")
        await real_turn("second")
        first_id = await reset()
        await real_turn("third")
        second_id = await reset()
        await real_turn("current")
        model = AsyncMock(side_effect=[LLMResponse(content="- First archive summary."),
                                       LLMResponse(content="- Second archive summary.")])
        ctx.host.llm_client = SimpleNamespace(complete=model)
        ctx.host.default_model_id = "archive-test"
        async def summary(key):
            p = {"thread_id": home.id, "archive_id": key}
            for _ in range(100):
                result = (await call(ctx, "session.sunday.archive.summary", p))["result"]
                if result["status"] == "ready":
                    return result["summary"]
                await asyncio.sleep(.02)
            pytest.fail("summary did not become ready")
        assert await summary(first_id) == "- First archive summary."
        assert await summary(second_id) == "- Second archive summary."
        assert await summary(first_id) == "- First archive summary."
        assert model.call_count == 2
        first, second = [c.args[0].messages[-1].content for c in model.call_args_list]
        ordered = ["question-first", "answer-first", "question-second", "answer-second"]
        assert all(x in first for x in ordered), first
        assert [first.index(x) for x in ordered] == sorted(first.index(x) for x in ordered)
        assert "question-third" in second and "answer-third" in second, second
        assert "hidden-worker" not in first + second
        assert "question-third" not in first and "question-first" not in second
        assert "question-current" not in first + second
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_slow_archive_read_does_not_block_fresh_sunday_reset(tmp_path, monkeypatch):
    import threading
    from lamtools_core.app.live import sunday_history
    monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    db = await open_core_app_db(tmp_path / "core.db")
    entered = threading.Event()
    release = threading.Event()
    read_task = None
    original_page = sunday_history._character_page_snapshot
    def slow_page(*args, **kwargs):
        entered.set()
        release.wait(4)
        return original_page(*args, **kwargs)
    try:
        _, home = await db.project_store.ensure_protagonist(tmp_path / "home")
        ctx = live(db)
        await turn(db, home.id, "old")
        archive_id = uuid4().hex
        params = {"thread_id": home.id, "client_message_id": archive_id}
        assert "error" not in await call(ctx, "session.sunday.reset", params)
        await turn(db, home.id, "new")
        monkeypatch.setattr(sunday_history, "_character_page_snapshot", slow_page)
        read_task = asyncio.create_task(call(ctx, "session.sunday.archive.read",
            {"thread_id": home.id, "archive_id": archive_id}))
        assert await asyncio.to_thread(entered.wait, 2), "archive pagination did not enter"
        assert not read_task.done(), "archive pagination blocked the event loop"
        # The old archive is immutable. A reset on the same assistant must not
        # wait for its historical page to finish rendering.
        reset = await asyncio.wait_for(call(ctx, "session.sunday.reset",
            {"thread_id": home.id, "client_message_id": uuid4().hex}), timeout=2)
        assert "error" not in reset, reset
        assert not read_task.done(), "new reset waited for archive pagination"
        release.set()
        result = await asyncio.wait_for(read_task, 2)
        assert "secret-old" in str(result["result"]["snapshot"])
        assert "secret-new" not in str(result["result"]["snapshot"])
        listing = (await call(ctx, "session.sunday.archives", {"thread_id": home.id}))["result"]["archives"]
        assert len(listing) == 2
    finally:
        release.set()
        if read_task is not None:
            await asyncio.gather(read_task, return_exceptions=True)
        await db.close()

@pytest.mark.asyncio
@pytest.mark.parametrize("delete_during_prepare", [False, True])
async def test_summary_preparation_is_single_flight_and_delete_cancels(tmp_path, monkeypatch, delete_during_prepare):
    from threading import Event, Lock
    from lamtools_core.app.live import sunday_history as history
    from lamtools_core.config import model_selection
    monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    monkeypatch.setattr(model_selection, "resolve_scene_model", lambda *_: SimpleNamespace(model_id="archive-test"))
    monkeypatch.setattr(history, "_archive_summary_budget", lambda *_: (None, 1024))
    entered, release = Event(), Event()
    prepare_count = 0
    count_guard = Lock()
    original = history._archive_messages
    def paused_first(archive):
        nonlocal prepare_count
        with count_guard:
            prepare_count += 1
            first = prepare_count == 1
        if first:
            entered.set()
            assert release.wait(5)
        return original(archive)
    monkeypatch.setattr(history, "_archive_messages", paused_first)
    db = await open_core_app_db(tmp_path / "core.db")
    first = None
    try:
        _, home = await db.project_store.ensure_protagonist(tmp_path / "home")
        ctx = live(db)
        await turn(db, home.id, "old")
        key = uuid4().hex
        await call(ctx, "session.sunday.reset", {"thread_id": home.id, "client_message_id": key})
        params = {"thread_id": home.id, "archive_id": key}
        ctx.host.default_model_id = "archive-test"
        model = AsyncMock(return_value=LLMResponse(content="Complete Markdown"))
        ctx.host.llm_client = SimpleNamespace(complete=model)
        first = asyncio.create_task(call(ctx, "session.sunday.archive.summary", params))
        assert await asyncio.to_thread(entered.wait, 3)
        if delete_during_prepare:
            assert (await call(ctx, "session.sunday.archive.delete", params))["result"]["deleted"]
        else:
            # A second client polls during preparation; it must join the same job.
            assert (await call(ctx, "session.sunday.archive.summary", params))["result"]["status"] == "generating"
            await asyncio.sleep(.35)
        release.set()
        await first
        for _ in range(100):
            if (id(ctx.persistence), key) not in history._summary_jobs:
                break
            await asyncio.sleep(.02)
        assert (id(ctx.persistence), key) not in history._summary_jobs
        if delete_during_prepare:
            assert model.call_count == 0
            assert "error" in await call(ctx, "session.sunday.archive.summary", params)
        else:
            assert prepare_count == 1
            assert model.call_count == 1
            assert (await call(ctx, "session.sunday.archive.summary", params))["result"]["status"] == "ready"
    finally:
        release.set()
        if first is not None:
            await asyncio.gather(first, return_exceptions=True)
        await db.close()


@pytest.mark.asyncio
async def test_archive_summary_poll_does_not_reload_current_message_bodies(tmp_path, monkeypatch):
    """Polling a small archived summary must not scan a new long conversation."""
    from sqlalchemy import event
    from time import perf_counter
    from statistics import median
    from lamtools_core.app.live import sunday_history as history
    from lamtools_core.config import model_selection

    monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    monkeypatch.setattr(model_selection, "resolve_scene_model", lambda *_: SimpleNamespace(model_id="archive-test"))
    monkeypatch.setattr(history, "_archive_summary_budget", lambda *_: (None, 1024))
    db = await open_core_app_db(tmp_path / "core.db")
    entered, released = asyncio.Event(), asyncio.Event()
    queries = []
    recording = False

    def capture(conn, cursor, statement, parameters, context, executemany):
        if recording and statement.lstrip().upper().startswith("SELECT"):
            queries.append(statement.lower())

    def scans_messages():
        return [s for s in queries if "core_thread_snapshot_items" in s]

    async def complete(request):
        assert "secret-old" in request.messages[-1].content
        assert "new-only" not in request.messages[-1].content
        entered.set()
        await released.wait()
        return LLMResponse(content="Archived result")

    try:
        for engine in (db.engine, db.write_engine):
            event.listen(engine.sync_engine, "before_cursor_execute", capture)
        _, home = await db.project_store.ensure_protagonist(tmp_path / "home")
        ctx = live(db)
        await turn(db, home.id, "old")
        key = uuid4().hex
        assert "error" not in await call(ctx, "session.sunday.reset", {"thread_id": home.id, "client_message_id": key})
        await turn(db, home.id, "current")
        # Actual persisted messages in the current dialogue, not the archive.
        await db.persistence.append_batch_atomic(run_item_events=[
            RunItemEvent(kind="message", thread_id=home.id, turn_id="current",
                         item_id=f"long-current-{i}", status="completed",
                         payload={"role": "assistant", "content": "new-only:" + "x" * 16000})
            for i in range(128)
        ])
        ctx.host.default_model_id = "archive-test"
        ctx.host.llm_client = SimpleNamespace(complete=complete)
        params = {"thread_id": home.id, "archive_id": key}
        assert (await call(ctx, "session.sunday.archive.summary", params))["result"]["status"] == "generating"
        await asyncio.wait_for(entered.wait(), 3)
        # The worker is waiting at the model boundary, so these are only poll queries.
        recording = True
        durations = []
        for _ in range(7):
            start = perf_counter()
            result = (await call(ctx, "session.sunday.archive.summary", params))["result"]
            durations.append((perf_counter() - start) * 1000)
            assert result == {"status": "generating", "restored": False}
        recording = False
        print(f"archive_poll_median_ms={median(durations):.3f}; item_table_scans={len(scans_messages())}; polls=7")
        assert not scans_messages(), "archive polling unexpectedly loads current conversation bodies"
        released.set()
        for _ in range(100):
            if (id(ctx.persistence), key) not in history._summary_jobs:
                break
            await asyncio.sleep(.02)
        assert (await call(ctx, "session.sunday.archive.summary", params))["result"] == {
            "status": "ready", "summary": "Archived result", "restored": False,
        }
        assert (await call(ctx, "session.sunday.archive.restore", params))["result"]["inserted"]
        queries.clear()
        recording = True
        assert (await call(ctx, "session.sunday.archive.summary", params))["result"]["restored"] is True
        recording = False
        assert not scans_messages()
        assert "error" not in await call(ctx, "session.sunday.reset", {"thread_id": home.id, "client_message_id": uuid4().hex})
        assert (await call(ctx, "session.sunday.archive.summary", params))["result"]["restored"] is False
    finally:
        released.set()
        for _ in range(100):
            if not any(k[0] == id(db.persistence) for k in history._summary_jobs):
                break
            await asyncio.sleep(.02)
        for engine in (db.engine, db.write_engine):
            event.remove(engine.sync_engine, "before_cursor_execute", capture)
        await db.close()
