from types import SimpleNamespace
from contextlib import asynccontextmanager

import pytest

from lamtools_core.app.live.threads import handle_thread_resume_operation


@pytest.mark.asyncio
async def test_remote_replay_applies_byte_budget_without_loading_snapshot():
    @asynccontextmanager
    async def session():
        yield None

    class Event:
        def __init__(self, seq):
            self.seq = seq

        def to_dict(self):
            return {"seq": self.seq, "payload": "x" * 45_000}

    async def list_after(db, *, thread_id, after_seq, limit):
        return [Event(seq) for seq in range(after_seq + 1, 6)][:limit]

    context = SimpleNamespace(host=None, session_factory=session, persistence=SimpleNamespace(list_after=list_after))
    params = {"thread_id": "thread-1", "include_snapshot": False, "replay_page_bytes": 65_536}
    first = await handle_thread_resume_operation(request_id=1, params={**params, "last_seen_seq": 3}, context=context)
    second = await handle_thread_resume_operation(request_id=2, params={**params, "last_seen_seq": 4}, context=context)
    assert [row["seq"] for row in first.response["result"]["events"]] == [4]
    assert first.response["result"]["has_more"] is True
    assert [row["seq"] for row in second.response["result"]["events"]] == [5]
    assert second.response["result"]["has_more"] is False

    async def after_prune(db, *, thread_id, after_seq, limit):
        return [Event(5)]

    context.persistence.list_after = after_prune
    pruned = await handle_thread_resume_operation(request_id=3, params={**params, "last_seen_seq": 3}, context=context)
    assert pruned.response["result"]["snapshot_required"] is True
    assert pruned.response["result"]["events"] == []
    assert pruned.response["result"]["next_after_seq"] == 3
