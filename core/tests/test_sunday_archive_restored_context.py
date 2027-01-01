import asyncio
from uuid import uuid4
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from lamtools_core.app import open_core_app_db
from lamtools_core.app.core_db import CoreSundayHistoryArchive
from lamtools_core.llm import LLMResponse

from test_sunday_history_archive import call, live, turn


async def summary(ctx, params):
    for _ in range(100):
        result = (await call(ctx, "session.sunday.archive.summary", params))["result"]
        if result["status"] == "ready":
            return result["summary"]
        assert result["status"] != "failed", result
        await asyncio.sleep(.02)
    pytest.fail("archive summary did not finish")


@pytest.mark.asyncio
@pytest.mark.parametrize("visible_turn", [True, False])
async def test_restore_then_reset_keeps_restored_context_in_next_summary(tmp_path, monkeypatch, visible_turn):
    monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        _, home = await db.project_store.ensure_protagonist(tmp_path / "home")
        ctx = live(db)
        model = AsyncMock(side_effect=[
            LLMResponse(content="Prior decision: retain the original design."),
            LLMResponse(content="New summary"),
        ])
        ctx.host.llm_client = SimpleNamespace(complete=model)
        ctx.host.default_model_id = "archive-test"
        first_id = uuid4().hex
        await turn(db, home.id, "first")
        assert "error" not in await call(ctx, "session.sunday.reset", {
            "thread_id": home.id, "client_message_id": first_id})
        first = {"thread_id": home.id, "archive_id": first_id}
        old_summary = await summary(ctx, first)
        # The user restores as context, not as a visible chat message.
        assert (await call(ctx, "session.sunday.archive.restore", first))["result"]["inserted"]
        assert not (await call(ctx, "session.sunday.archive.restore", first))["result"]["inserted"]
        if visible_turn:
            await turn(db, home.id, "second")
            async def append_hidden(conn):
                await db.runtime_state_store._append_history_rows(conn, home.id, [
                    {"role": "system", "content": "hidden-system"},
                    {"role": "tool", "content": "hidden-tool"},
                    {"role": "assistant", "content": "hidden-runtime"},
                ])
            await db.persistence.write(append_hidden)
        second_id = uuid4().hex
        assert "error" not in await call(ctx, "session.sunday.reset", {
            "thread_id": home.id, "client_message_id": second_id})
        async with db.session_factory() as conn:
            saved = await conn.get(CoreSundayHistoryArchive, second_id)
            assert old_summary in str(saved.history_json)
            assert old_summary not in str(saved.snapshot_json)
        assert await summary(ctx, {"thread_id": home.id, "archive_id": second_id}) == "New summary"
        assert model.call_count == 2
        source = model.call_args.args[0].messages[-1].content
        assert source.count(old_summary) == 1
        assert "Historical reference only" in source
        if visible_turn:
            assert "secret-second" in source and "answer-second" in source
            assert "secret-first" not in source
            assert "hidden-system" not in source
            assert "hidden-tool" not in source
            assert "hidden-runtime" not in source
        assert await db.runtime_state_store.get_history(home.id) == []
    finally:
        await db.close()
