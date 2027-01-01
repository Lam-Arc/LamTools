"""A text-only compaction must never commit an incomplete non-text answer."""
from __future__ import annotations

import pytest

from lamtools_core.app import open_core_app_db
from lamtools_core.app.command_execution import compact_runtime_history, _load_effective_compaction_history
from lamtools_core.llm import ChatMessage, LLMStreamEvent, LLMToolCall
from lamtools_core.llm.helpers import normalize_stream_chunk, normalize_openai_response
from lamtools_core.runtime import RuntimeState


class Provider:
    def __init__(self, case):
        self.case = case
        self.calls = 0
        self.closed = False

    async def stream(self, request):
        if self.case.startswith("complete"):
            raise NotImplementedError
        self.calls += 1
        try:
            yield normalize_stream_chunk({"choices": [{"delta": {"content": "Partial summary."}}]})
            if self.case == "refusal":
                yield normalize_stream_chunk({"choices": [{"delta": {"refusal": "Cannot summarize the remaining history."}}]})
            elif self.case == "tool_delta":
                yield normalize_stream_chunk({"choices": [{"delta": {"tool_calls": [
                    {"index": 0, "id": "unexpected", "function": {"name": "lookup", "arguments": "{}"}}
                ]}}]})
            elif self.case == "tool_calls":
                yield LLMStreamEvent(kind="tool_calls", tool_calls=[
                    LLMToolCall(id="unexpected", name="lookup", arguments={})])
            yield normalize_stream_chunk({"choices": [{"delta": {}, "finish_reason": "stop"}]})
            yield LLMStreamEvent(kind="done")
        finally:
            self.closed = True

    async def complete(self, request):
        self.calls += 1
        assert self.case.startswith("complete"), "a refused or tool-call stream must not fall back"
        message = {"content": "Complete summary."}
        if self.case == "complete_tool":
            message["tool_calls"] = [
                {"id": "unexpected", "function": {"name": "lookup", "arguments": "{}"}}
            ]
        return normalize_openai_response({"choices": [{"message": message, "finish_reason": "stop"}]})


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["refusal", "tool_delta", "tool_calls", "complete_tool",
                                  "stream_ok", "complete_ok"])
async def test_manual_compaction_preserves_effective_history_when_provider_did_not_complete_text(
    tmp_path, monkeypatch, case,
):
    monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    path = tmp_path / "runtime.db"
    rows = [ChatMessage(role=role, content=f"{role} {i} " + "x" * 1000).to_dict()
            for i in range(20) for role in ("user", "assistant")]
    provider = Provider(case)
    good = case.endswith("_ok")
    progress = []
    db = await open_core_app_db(path)
    try:
        await db.runtime_state_store.save_checkpoint(RuntimeState(session_id="session", metadata={
            "runtime_context_metrics": {"model_id": "mock-model", "context_window_tokens": 50000,
                                        "total_context_window_tokens": 50000,
                                        "context_usage_prompt_tokens": 45000}}), rows)
        before = await db.runtime_state_store.get("session")
        original_view = await _load_effective_compaction_history(
            db.runtime_state_store, "session", before.metadata)
        result = await compact_runtime_history(
            runtime_state_store=db.runtime_state_store, thread_id="session",
            llm_client=provider, model="mock-model", on_event=progress.append)
        assert result["status"] == ("compacted" if good else "failed"), result
        if good:
            assert provider.calls >= 1
        else:
            assert provider.calls == 1
            assert ("refused to summarize" if case == "refusal" else "unexpected tool calls") in progress[-1]["message"]
        if not case.startswith("complete"):
            assert provider.closed
        assert progress[-1]["status"] == ("compacted" if good else "failed")
    finally:
        await db.close()
    reopened = await open_core_app_db(path)
    try:
        store = reopened.runtime_state_store
        saved = await store.get("session")
        assert await store.get_history("session") == rows
        view = await _load_effective_compaction_history(store, "session", saved.metadata)
        if good:
            assert saved.metadata["context_compaction"]["summary"] == result["summary"]
            assert len(view) < len(rows)
        else:
            assert "context_compaction" not in saved.metadata
            assert [m.to_dict() for m in view] == [m.to_dict() for m in original_view]
    finally:
        await reopened.close()
