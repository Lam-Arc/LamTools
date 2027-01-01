"""A failed node's configured fallback routes are complete, not missing inputs."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from lamtools_core.plugins.bundled.workflow.backend.runner_graph import SKIP_SENTINEL
from lamtools_core.plugins.bundled.workflow.backend.runtime import (
    WorkflowDef, WorkflowEdge, WorkflowNode, WorkflowPort, WorkflowRunner,
)
from lamtools_core.plugins.bundled.workflow.backend.snapshots import WorkflowSnapshotStore
from lamtools_core.plugins.bundled.workflow.backend.durable import WorkflowRunEventStore


def _workflow(strategy: str, value: str | None) -> WorkflowDef:
    policy = {"strategy": strategy, "fallback_port": "alternate", "error_value": value}
    return WorkflowDef(
        id="fallback-test", name="fallback-test", revision=1,
        nodes=[
            WorkflowNode(id="source", kind="agent", config={"instruction": "source", "on_error": policy}, ports=[
                WorkflowPort(name="normal", direction="out"),
                WorkflowPort(name="alternate", direction="out"),
            ]),
            WorkflowNode(id="normal", kind="agent", config={"instruction": "normal"}, ports=[
                WorkflowPort(name="input", direction="in"), WorkflowPort(name="result", direction="out"),
            ]),
            WorkflowNode(id="alternate", kind="agent", config={"instruction": "alternate"}, ports=[
                WorkflowPort(name="input", direction="in"), WorkflowPort(name="result", direction="out"),
            ]),
        ],
        edges=[
            WorkflowEdge(id=name, source="source", source_port=name, target=name, target_port="input")
            for name in ("normal", "alternate")
        ],
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("strategy,value,fail,expected", [
    ("fallback", "cached", True, ["skipped", "done"]),
    ("fallback", None, True, ["skipped", "skipped"]),
    ("skip", None, True, ["skipped", "skipped"]),
    ("fallback", "cached", False, ["done", "done"]),
])
async def test_fallback_routes(tmp_path, strategy, value, fail, expected):
    calls = []

    class Agent:
        async def run(self, **kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                if fail:
                    raise RuntimeError("provider unavailable")
                return SimpleNamespace(message='{"normal":"primary","alternate":"secondary"}')
            return SimpleNamespace(message='{"result":"handled"}')

    workflow = _workflow(strategy, value)
    result = await WorkflowRunner(sub_agent_runner=Agent()).run(workflow, work_root=str(tmp_path))
    assert result.status == "completed", result.error
    assert result.steps_remaining == 0
    assert [result.node_states[name].status for name in ("normal", "alternate")] == expected
    assert len(calls) == 1 + expected.count("done")
    if fail:
        assert result.values["source.normal"] == SKIP_SENTINEL
        assert result.values["source.alternate"] == (value if strategy == "fallback" and value is not None else SKIP_SENTINEL)
        assert result.node_states["source"].error == "provider unavailable"


@pytest.mark.asyncio
async def test_fallback_survives_pause_and_recovery(tmp_path):
    calls = []

    class Agent:
        async def run(self, **kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                raise RuntimeError("provider unavailable")
            return SimpleNamespace(message='{"result":"handled"}')

    kwargs = {"sub_agent_runner": Agent(), "snapshot_store": WorkflowSnapshotStore(root=tmp_path),
              "event_store": WorkflowRunEventStore(root=tmp_path)}
    workflow = _workflow("fallback", "cached")
    run_options = {"thread_id": "thread-fallback", "run_id": "run-fallback", "work_root": str(tmp_path)}
    first = await WorkflowRunner(**kwargs).run(workflow, max_steps=1, **run_options)
    assert first.status == "paused"
    second = await WorkflowRunner(**kwargs).run(workflow, **run_options)
    assert second.status == "completed", second.error
    assert second.node_states["normal"].status == "skipped"
    assert second.node_states["alternate"].status == "done"
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_invalid_fallback_port_fails_without_running_downstream(tmp_path):
    calls = []

    class Agent:
        async def run(self, **kwargs):
            calls.append(kwargs)
            raise RuntimeError("provider unavailable")

    workflow = _workflow("fallback", "cached")
    workflow.nodes[0].config["on_error"]["fallback_port"] = "typo"
    result = await WorkflowRunner(sub_agent_runner=Agent()).run(workflow, work_root=str(tmp_path))
    assert result.status == "failed"
    assert "Invalid fallback output port 'typo'" in result.error
    assert result.node_states["source"].status == "error"
    assert len(calls) == 1
