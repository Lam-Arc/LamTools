from __future__ import annotations

import pytest

from lamtools_core.app.core_db import open_core_app_db
from lamtools_core.app.operation_catalog import OperationResult
from lamtools_core.runtime import RuntimeState
from lamtools_core.turn import Interaction
from test_core_live import _context, _wait_job_terminal


@pytest.mark.asyncio
@pytest.mark.parametrize("parent_status,target,legacy", [
    ("waiting", "child", False),
    ("waiting", "child", True),
    ("completed", "child", False),
    ("waiting", "parent", False),
    ("waiting", "stale-child", False),
])
async def test_concurrent_parent_child_approval_cards(tmp_path, parent_status, target, legacy):
    """The card displayed in the parent pool names the decision, not its owner."""
    engine, context = await _context(tmp_path)
    db = await open_core_app_db(tmp_path / "state.db")
    store = db.runtime_state_store
    context.host.runtime_state_store = store
    parent, child = "parent", "parent:sub:reader"
    ids = {"parent": "parent:run-parent:call-parent",
           "child": "parent:sub:reader:run-child:call-child",
           "stale-child": "parent:sub:reader:old-run:old-call"}
    owners = {"parent": parent, "child": child, "stale-child": child}
    calls = []

    async def respond(request):
        calls.append(request.payload["request_id"])
        owner = owners[target]
        state = await store.get(owner)
        state.metadata.pop("pending_approval")
        state.status = "completed"
        await store.save(state)
        return OperationResult(name=request.name, payload={"thread_id": owner})

    context.operations.register("approval.respond", respond)
    try:
        for label, status, run, call in [
            ("parent", parent_status, "run-parent", "call-parent"),
            ("child", "waiting", "run-child", "call-child"),
        ]:
            metadata = {"turn_id": run}
            if status == "waiting":
                metadata["pending_approval"] = {
                    "request_id": ids[label], "status": "waiting",
                    "tool_call": {"id": call, "name": "run_command", "arguments": {}},
                }
            await store.save(RuntimeState(session_id=owners[label], run_id=run,
                                          status=status, metadata=metadata))
        for label, run, call in [
            ("parent", "run-parent", "call-parent"),
            ("child", "run-child", "call-child"),
            ("stale-child", "old-run", "old-call"),
        ]:
            await context.turn_store.create_interaction(Interaction(
                interaction_id=ids[label], turn_id=run, thread_id=parent,
                run_id=run, kind="approval", status="open", tool_call_id=call,
                scope="main" if label == "parent" else f"agent:{child}",
                agent_session_id="" if label == "parent" else child,
            ))
        response = await context.host.execute(
            "approval.respond", request_id=1, context=context,
            params={"thread_id": parent, "request_id": "call-child" if legacy else ids[target], "decision": "approve"},
        )
        assert "result" in response.response, response.response
        if target == "stale-child":
            assert response.response["result"]["status"] == "superseded"
            assert calls == []
            assert (await context.turn_store.get_interaction(ids[target])).status == "cancelled"
            assert await context.turn_store.list_jobs(parent) == []
            assert await context.turn_store.list_jobs(child) == []
        else:
            assert calls == [ids[target]], response.response
            jobs = await _wait_job_terminal(context, owners[target])
            assert len(jobs) == 1 and jobs[0]["status"] == "completed"
            assert await context.turn_store.list_jobs(child if target == "parent" else parent) == []
        other = "child" if target == "parent" else "parent"
        assert (await context.turn_store.get_interaction(ids[other])).status == "open"
        if other == "child" or parent_status == "waiting":
            state = await store.get(owners[other])
            assert state.metadata["pending_approval"]["request_id"] == ids[other]
        if target == "stale-child":
            assert (await context.turn_store.get_interaction(ids["child"])).status == "open"
            assert (await store.get(child)).metadata["pending_approval"]["request_id"] == ids["child"]
    finally:
        await db.close()
        await engine.dispose()

