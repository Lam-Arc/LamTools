"""Question groups replaced the five-minute timer. Old settings and pending
rows must never turn elapsed time into a user response or an approval.
"""

from __future__ import annotations

import asyncio
import time
from unittest.mock import AsyncMock

import pytest
from lamtools_core.app import OperationCatalog, live_operations, open_core_app_db
from lamtools_core.app import memory_resume_supervisor as supervisor
from lamtools_core.app.live.question_groups import close_pending_question_groups
from lamtools_core.app.live_hub import CoreAppEventHub
from lamtools_core.app.live_operations import CoreLiveContext
from lamtools_core.config import automation
from lamtools_core.runtime import RuntimeState


def _legacy_state(
    thread,
    *,
    kind="question",
    status="waiting",
    loop="wait",
    pending="waiting",
    asked_at=1_000,
):
    return RuntimeState(
        session_id=thread,
        run_id="turn-" + thread,
        status=status,
        loop_state=loop,
        metadata={
            "pending_approval": {
                "request_id": "request-" + thread,
                "status": pending,
                "asked_at_ms": asked_at,
                "tool_call": {"id": "call-" + thread, "name": kind},
            },
            "pending_waiting_request": {
                "request_kind": "question" if kind == "question" else "permission"
            },
        },
    )


# user:“优化现有的，但是不加新功能”+(提问组重构已撤销超时跳过，旧设置不能替用户作答)。
@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
async def test_watchdog_preserves_unanswered_questions_and_approvals(
    tmp_path, monkeypatch, enabled
):
    monkeypatch.setattr(
        automation, "get_setting", lambda namespace: {"enabled": enabled}
    )
    assert automation.ask_auto_continue_enabled() is enabled
    monkeypatch.setattr(supervisor, "memory_resume_enabled", lambda: True)
    respond, start = AsyncMock(), AsyncMock()
    monkeypatch.setattr(live_operations, "handle_approval_respond_operation", respond)
    monkeypatch.setattr(supervisor, "handle_turn_start_operation", start)

    legacy = [
        _legacy_state("overdue"),
        _legacy_state("fresh", asked_at=int(time.time() * 1000)),
        _legacy_state("undated", asked_at=0),
        _legacy_state("approval", kind="run_command"),
        _legacy_state("paused", status="paused"),
        _legacy_state("continuing", loop="continue"),
        _legacy_state("executing", pending="executing"),
    ]
    group = {
        "group_id": "g1",
        "status": "pending",
        "created_at_ms": 1_000,
        "questions": [
            {"id": "q1", "required": True, "status": "pending", "title": "继续吗？"}
        ],
    }
    current = RuntimeState(
        session_id="current",
        run_id="turn",
        status="paused",
        metadata={"question_groups": [group], "question_group": group},
    )
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        store = db.runtime_state_store
        for state in [*legacy, current]:
            await store.save(state)
        assert {s.session_id for s in await store.list_pending_approvals()} == {
            s.session_id for s in legacy
        }
        before = {
            s.session_id: (await store.get(s.session_id)).to_dict()
            for s in [*legacy, current]
        }
        context = CoreLiveContext(
            operations=OperationCatalog(),
            session_factory=db.session_factory,
            persistence=db.persistence,
            runtime_state_store=store,
            hub=CoreAppEventHub(),
        )
        runner = supervisor.MemoryResumeSupervisor(context=context)
        for _ in range(2):
            assert await runner.tick() == 0
            await asyncio.sleep(0)
            respond.assert_not_called()
            start.assert_not_called()
            for thread, saved in before.items():
                assert (await store.get(thread)).to_dict() == saved

        # An explicit user message still closes the group exactly once.
        state = await store.get("current")
        assert (
            close_pending_question_groups(
                state, reason="user_message", answers={"g1": {"q1": "继续"}}
            )
            == 1
        )
        assert close_pending_question_groups(state, reason="skipped") == 0
        assert state.metadata["question_groups"][0]["questions"][0]["answer"] == "继续"
    finally:
        await db.close()
