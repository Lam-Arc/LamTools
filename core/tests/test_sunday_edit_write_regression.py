"""Regression coverage for edit/write disk and durable event amplification."""
import json

import pytest

from lamtools_core.app.base_agent import core_events_to_run_items
from lamtools_core.event import CoreEvent
from lamtools_core.file_library import workspace
from lamtools_core.tool import ToolCall


async def tool(root, name, **args):
    factory = workspace.make_write_file_handler if name == "write_file" else workspace.make_edit_file_handler
    return await factory(root)(ToolCall(id="call", name=name, arguments={"path": "sample.txt", **args}))


@pytest.mark.asyncio
async def test_unchanged_does_not_replace_or_index(tmp_path, monkeypatch):
    target = tmp_path / "sample.txt"
    contents = "some content\r\n"
    target.write_bytes(contents.encode())
    stamp = target.stat().st_mtime_ns
    original_hash = workspace.compute_sha256(contents.encode())

    def unexpected(*_):
        pytest.fail("An unchanged or rejected operation reached atomic write")

    monkeypatch.setattr(workspace, "atomic_write_bytes", unexpected)
    for name, args in [
        ("write_file", {"content": contents}),
        ("edit_file", {"old_string": "some", "new_string": "some"}),
    ]:
        r = await tool(tmp_path, name, **args, expected_file_hash=original_hash)
        assert r.status == "ok" and r.metadata["action"] == "unchanged"
        assert r.metadata["file_hash"] == original_hash and not r.artifacts
        assert target.stat().st_mtime_ns == stamp and target.read_bytes() == contents.encode()
        stale = await tool(tmp_path, name, **args, expected_file_hash="stale")
        assert stale.error_code == "file_version_changed"
    exists = await tool(tmp_path, "write_file", content=contents, must_not_exist=True)
    assert exists.error_code == "file_already_exists"


@pytest.mark.asyncio
async def test_create_empty_and_small_replacement_preserve_normal_contract(tmp_path):
    target = tmp_path / "sample.txt"
    empty = await tool(tmp_path, "write_file", content="")
    assert empty.status == "ok" and empty.metadata["action"] == "create"
    assert target.is_file() and target.stat().st_size == 0
    assert (await tool(tmp_path, "write_file", content="hello\n")).status == "ok"
    edited = await tool(tmp_path, "edit_file", old_string="hello", new_string="world")
    assert edited.status == "ok" and edited.metadata["action"] == "edit"
    assert "-hello\n+world\n" in edited.artifacts[0].content
    assert target.read_bytes() == b"world\n"
    assert sorted(tmp_path.iterdir()) == [target]


@pytest.mark.asyncio
async def test_large_unicode_write_and_edit_have_bounded_receipts(tmp_path):
    target = tmp_path / "sample.txt"
    body = "🌊" * (256 * 1024) + "old"
    written = await tool(tmp_path, "write_file", content=body)
    edited = await tool(tmp_path, "edit_file", old_string="old", new_string="new")
    assert target.read_bytes() == body[:-3].encode() + b"new"
    for r in (written, edited):
        assert r.status == "ok"
        assert len(r.content.encode()) <= 4096
        assert len(r.artifacts[0].content.encode()) <= 8192
        assert r.artifacts[0].metadata["diff_truncated"] is True
    assert sorted(tmp_path.iterdir()) == [target]


@pytest.mark.parametrize(("name", "body_fields"), [
    ("write_file", ("content",)),
    ("edit_file", ("old_string", "new_string", "before_context", "after_context")),
])
@pytest.mark.parametrize("phase", ["runtime.tool.started", "runtime.part"])
def test_display_projection_caps_large_body_without_mutating_tool_arguments(name, body_fields, phase):
    text = "🌊" * (256 * 1024)
    call = ToolCall(id="call", name=name, arguments={
        "path": "sample.txt", "expected_file_hash": "check-version",
        **{field: text for field in body_fields},
    })
    payload = {"tool_name": name, "status": "running", "part_id": "part-call", "part_type": "tool_call",
               "arguments" if phase == "runtime.tool.started" else "tool_args": call.arguments}
    events = core_events_to_run_items([CoreEvent(name=phase, category="tool", payload=payload)], thread_id="t")
    assert len(events) == 1
    result = events[0].payload
    assert result["arguments"]["path"] == "sample.txt"
    assert result["arguments"]["expected_file_hash"] == "check-version"
    assert len(json.dumps(result, ensure_ascii=False).encode()) < 4096
    assert result["input_preview"]["chars"] == len(text)
    assert result["input_preview"]["truncated"]
    assert all(call.arguments[field] == text for field in body_fields)



@pytest.mark.asyncio
async def test_default_database_does_not_duplicate_the_full_write_payload(tmp_path, monkeypatch):
    import sqlite3
    from types import SimpleNamespace

    from lamtools_core.app.core_db import open_core_app_db
    from lamtools_core.app.default_agent import _persist_core_event_live
    from lamtools_core.kernel.loop import CoreLoopKernel

    # Python fallback is deterministic without needing a local native DLL.
    monkeypatch.setenv("LAMTOOLS_DISABLE_RUST_DB", "1")
    root = tmp_path / "project"
    root.mkdir()
    db_path = tmp_path / "core.db"
    app = await open_core_app_db(db_path, workspace_id="isolated", project_roots=[root],
                                 project_roots_file=tmp_path / "roots.json")
    state = SimpleNamespace(session_id="synthetic", run_id="r1")

    class EventSink:
        async def emit(self, event):
            await _persist_core_event_live(
                event, thread_id=state.session_id, db_session_factory=app.session_factory,
                app_event_store=app.event_store, thread_snapshot_store=app.snapshot_store,
                app_event_hub=None, work_root=root, artifact_store=app.artifact_store,
                write_coordinator=app.persistence.write_coordinator,
            )

    kernel = SimpleNamespace(event_sink=EventSink(), kit=None)
    body = "Q" * 1_048_575 + "z"
    call = ToolCall(id="call", name="write_file", arguments={"path": "sample.txt", "content": body})
    try:
        await CoreLoopKernel._emit_tool_started(kernel, state, call)
        result = await workspace.make_write_file_handler(root)(call)
        await CoreLoopKernel._emit_tool_finished(kernel, state, call, result)
        assert result.status == "ok" and (root / "sample.txt").read_bytes() == body.encode()
        assert call.arguments["content"] == body
        reader = sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True)
        try:
            count, stored = reader.execute(
                "SELECT count(*), sum(length(CAST(payload_json AS BLOB))) FROM core_app_events"
                " WHERE thread_id = 'synthetic'"
            ).fetchone()
        finally:
            reader.close()
        assert count >= 2 and stored < 64 * 1024
    finally:
        await app.close()
