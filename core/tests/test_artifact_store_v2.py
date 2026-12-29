from __future__ import annotations

import json
from argparse import Namespace
from pathlib import Path

import pytest

from lamtools_core.app.core_db import open_core_app_db
from lamtools_core.checkpoint import CoreCheckpointCoordinator
from lamtools_core.cli import cmd_artifact_preview
from lamtools_core.event import RunItemEvent


@pytest.mark.asyncio
async def test_repeated_writes_keep_one_artifact_and_record_no_history(tmp_path: Path) -> None:
    """一份成果只记"当前是什么"：重复写入不产生历史版本，读到的永远是当前文件。"""
    work_root = tmp_path / "work"
    work_root.mkdir()
    db_path = tmp_path / "core.db"
    db = await open_core_app_db(db_path)
    project, _ = await db.project_store.create(work_root)
    target = work_root / "result.txt"

    ids = []
    item = None
    for index, content in enumerate(("one", "two", "three"), 1):
        target.write_text(content, encoding="utf-8")
        item = RunItemEvent(
            kind="tool_result",
            thread_id="thread-1",
            turn_id=f"turn-{index}",
            item_id=f"item-{index}",
            event_id=f"event-{index}",
            status="completed",
            payload={"tool_name": "write_file"},
            artifacts=[{"kind": "file_change", "uri": "result.txt", "content": "large diff"}],
        )
        await db.artifact_store.ingest_run_item(item, project_id=project.id, work_root=work_root)
        ids.append(item.artifacts[0]["artifact_id"])
        assert "content" not in item.artifacts[0]
        assert "revision_id" not in item.artifacts[0]

    assert len(set(ids)) == 1
    artifact = await db.artifact_store.get(ids[0])
    assert artifact is not None
    assert "latest_revision_id" not in artifact.to_dict()
    assert "revision_count" not in artifact.to_dict()
    # 内容就是磁盘上的当前文件，不是写入过程中的某一版
    assert (await db.artifact_store.content_path(ids[0])).read_text(encoding="utf-8") == "three"

    # 同一条事件重复投递仍然幂等（按路径收敛到同一份成果）。
    await db.artifact_store.ingest_run_item(item, project_id=project.id, work_root=work_root)
    assert len(await db.artifact_store.list(project.id)) == 1
    await db.close()

    reopened = await open_core_app_db(db_path)
    persisted = await reopened.artifact_store.get(ids[0])
    assert persisted is not None
    assert len(await reopened.artifact_store.list(project.id)) == 1
    await reopened.close()


@pytest.mark.asyncio
async def test_content_path_tracks_the_file_on_disk(tmp_path: Path) -> None:
    """文件被改写或删除后，成果读取如实跟随，不做任何历史兜底。"""
    work_root = tmp_path / "work"
    work_root.mkdir()
    db = await open_core_app_db(tmp_path / "core.db")
    project, _ = await db.project_store.create(work_root)
    target = work_root / "note.md"
    target.write_text("v1", encoding="utf-8")
    record = await db.artifact_store.register(
        project_id=project.id, work_root=work_root, path="note.md", kind="file_change",
    )
    assert record.availability == "available"

    target.write_text("v2", encoding="utf-8")
    assert (await db.artifact_store.content_path(record.artifact_id)).read_text(encoding="utf-8") == "v2"

    target.unlink()
    assert await db.artifact_store.content_path(record.artifact_id) is None
    assert (await db.artifact_store.get(record.artifact_id)).availability == "missing"
    await db.close()


@pytest.mark.asyncio
async def test_tool_artifact_absolute_path_preserves_reference_and_relative_escape_is_skipped(tmp_path: Path) -> None:
    """An approved absolute file is a global Library reference, not a workspace copy.

    Relative paths that escape the project remain unregistered, and neither
    form may cause the producing turn to fail.
    """
    work_root = tmp_path / "work"
    work_root.mkdir()
    outside = tmp_path / "elsewhere" / "note.txt"
    outside.parent.mkdir()
    outside.write_text("hello", encoding="utf-8")
    db = await open_core_app_db(tmp_path / "core.db")
    project, _ = await db.project_store.create(work_root)

    item = RunItemEvent(
        kind="tool_result",
        thread_id="thread-1",
        turn_id="turn-1",
        item_id="item-outside",
        event_id="event-outside",
        status="completed",
        payload={"tool_name": "write_file"},
        artifacts=[{"kind": "file_change", "uri": outside.as_posix(), "content": "diff"}],
    )
    await db.artifact_store.ingest_run_item(item, project_id=project.id, work_root=work_root)

    assert item.artifacts[0]["uri"] == outside.as_posix()
    assert item.artifacts[0]["artifact_id"]
    assert item.artifacts[0]["path"] == outside.resolve().as_posix()
    assert [record.path for record in await db.artifact_store.list(project.id)] == [outside.resolve().as_posix()]

    escape = RunItemEvent(
        kind="tool_result", thread_id="thread-1", turn_id="turn-1",
        item_id="item-escape", event_id="event-escape", status="completed",
        payload={"tool_name": "write_file"},
        artifacts=[{"kind": "file_change", "uri": "../elsewhere/note.txt"}],
    )
    await db.artifact_store.ingest_run_item(escape, project_id=project.id, work_root=work_root)
    assert "artifact_id" not in escape.artifacts[0]
    assert len(await db.artifact_store.list(project.id)) == 1

    # Absolute paths inside the workspace normalize to workspace references.
    inside = work_root / "inside.txt"
    inside.write_text("ok", encoding="utf-8")
    inside_item = RunItemEvent(
        kind="tool_result",
        thread_id="thread-1",
        turn_id="turn-2",
        item_id="item-inside",
        event_id="event-inside",
        status="completed",
        payload={"tool_name": "write_file"},
        artifacts=[{"kind": "file_change", "uri": inside.as_posix(), "content": "diff"}],
    )
    await db.artifact_store.ingest_run_item(inside_item, project_id=project.id, work_root=work_root)

    assert inside_item.artifacts[0]["artifact_id"]
    assert {record.path for record in await db.artifact_store.list(project.id)} == {
        "workspace://inside.txt", outside.resolve().as_posix()
    }
    await db.close()


@pytest.mark.asyncio
async def test_legacy_manifest_migration_soft_remove_and_exclusions(tmp_path: Path) -> None:
    work_root = tmp_path / "work"
    legacy_root = work_root / ".lam" / "artifact"
    legacy_root.mkdir(parents=True)
    (work_root / "legacy.txt").write_text("legacy", encoding="utf-8")
    (legacy_root / "old-id.json").write_text(json.dumps({
        "kind": "document", "mime_type": "text/plain", "name": "legacy.txt",
        "path": "workspace://legacy.txt", "source": "agent_generated",
    }), encoding="utf-8")
    db = await open_core_app_db(tmp_path / "core.db")
    project, _ = await db.project_store.create(work_root)
    assert await db.artifact_store.migrate_legacy(project_id=project.id, work_root=work_root) == 1
    legacy = await db.artifact_store.get("old-id")
    assert legacy is not None and legacy.path == "workspace://legacy.txt"

    excluded = RunItemEvent(
        kind="tool_result", thread_id="t", event_id="read-event",
        payload={"tool_name": "read_file"}, artifacts=[{"kind": "file_read", "uri": "legacy.txt"}],
    )
    await db.artifact_store.ingest_run_item(excluded, project_id=project.id, work_root=work_root)
    assert len(await db.artifact_store.list(project.id)) == 1

    # 移出资料库只改状态，磁盘文件与内容都不动。
    assert await db.artifact_store.soft_remove([legacy.artifact_id]) == 1
    assert (work_root / "legacy.txt").is_file()
    assert (await db.artifact_store.content_path(legacy.artifact_id)).read_text(encoding="utf-8") == "legacy"
    await db.artifact_store.migrate_legacy(project_id=project.id, work_root=work_root)
    assert (await db.artifact_store.get(legacy.artifact_id)).deleted is True
    assert await db.artifact_store.soft_remove([legacy.artifact_id], deleted=False) == 1

    # 内容仍是磁盘上的当前文件：文件改了，读出来就是新的。
    (work_root / "legacy.txt").write_text("changed", encoding="utf-8")
    assert (await db.artifact_store.content_path(legacy.artifact_id)).read_text(encoding="utf-8") == "changed"
    await db.close()


@pytest.mark.asyncio
async def test_checkpoints_capture_conversation_only(tmp_path: Path) -> None:
    """检查点只保存对话上下文：不再记录文件清单、备份 blob 或成果版本指针。"""
    from sqlalchemy import func as sa_func
    from sqlalchemy import select as sa_select

    from lamtools_core.app.core_db import (
        CoreCheckpointArtifactRef,
        CoreCheckpointBlob,
        CoreWorkspaceManifest,
    )

    work_root = tmp_path / "work"
    work_root.mkdir()
    db = await open_core_app_db(tmp_path / "core.db")
    project, _ = await db.project_store.create(work_root)
    target = work_root / "checkpoint.txt"
    target.write_text("before", encoding="utf-8")
    await db.artifact_store.register(
        project_id=project.id, work_root=work_root, path="checkpoint.txt",
        kind="file_change", provenance={"event_id": "before-event"},
    )
    coordinator = CoreCheckpointCoordinator(
        work_root, db.session_factory, db.persistence.write_coordinator,
    )
    await coordinator.save(session_id="thread", turn_id="turn")

    async with db.session_factory() as session:
        for model in (CoreCheckpointArtifactRef, CoreWorkspaceManifest, CoreCheckpointBlob):
            total = (await session.execute(
                sa_select(sa_func.count()).select_from(model)
            )).scalar_one()
            assert total == 0, model.__tablename__
    await db.close()


@pytest.mark.asyncio
async def test_project_scoped_mutations_reject_artifacts_from_another_project(tmp_path: Path) -> None:
    first_root = tmp_path / "first"
    second_root = tmp_path / "second"
    first_root.mkdir()
    second_root.mkdir()
    db = await open_core_app_db(tmp_path / "core.db")
    first, _ = await db.project_store.create(first_root)
    second, _ = await db.project_store.create(second_root)
    target = first_root / "private.txt"
    target.write_text("private", encoding="utf-8")
    artifact = await db.artifact_store.register(
        project_id=first.id,
        work_root=first_root,
        path="private.txt",
        kind="file_change",
    )

    assert await db.artifact_store.soft_remove(
        [artifact.artifact_id],
        project_id=second.id,
    ) == 0
    assert (await db.artifact_store.get(artifact.artifact_id)).deleted is False
    await db.close()


@pytest.mark.asyncio
async def test_upload_is_input_and_generated_image_is_durable_output(tmp_path: Path) -> None:
    work_root = tmp_path / "work"
    work_root.mkdir()
    db = await open_core_app_db(tmp_path / "core.db")
    project, _ = await db.project_store.create(work_root)
    upload = await db.artifact_store.register(
        project_id=project.id,
        work_root=work_root,
        path="attachment://upload-1",
        kind="image",
        mime_type="image/png",
        name="reference.png",
        source="user_upload",
        role="input",
        preferred_id="upload-1",
    )
    assert upload.role == "input"

    image_path = work_root / "generated.png"
    image_path.write_bytes(b"generated-image")
    item = RunItemEvent(
        kind="tool_result", thread_id="thread-image", turn_id="turn-image",
        item_id="item-image", event_id="event-image", payload={"tool_name": "generate_image"},
        artifacts=[{"kind": "image", "uri": "generated.png", "metadata": {"mime_type": "image/png"}}],
    )
    await db.artifact_store.ingest_run_item(item, project_id=project.id, work_root=work_root)
    generated = await db.artifact_store.get(item.artifacts[0]["artifact_id"])
    assert generated is not None and generated.kind == "image" and generated.role == "deliverable"
    assert (await db.artifact_store.content_path(generated.artifact_id)) == image_path
    await db.close()


@pytest.mark.asyncio
async def test_completed_agent_message_links_existing_workspace_paths_without_registering(tmp_path: Path) -> None:
    work_root = tmp_path / "work"
    output = work_root / "gui-run-01" / "financial-model.xlsx"
    output.parent.mkdir(parents=True)
    output.write_bytes(b"xlsx")
    outside = tmp_path / "outside.txt"
    outside.write_text("private", encoding="utf-8")
    db = await open_core_app_db(tmp_path / "core.db")
    project, _ = await db.project_store.create(work_root)
    item = RunItemEvent(
        kind="message",
        thread_id="thread-final",
        turn_id="turn-final",
        item_id="turn-final:model_text",
        event_id="event-final",
        status="completed",
        payload={
            "type": "agentMessage",
            "content": (
                "交付：`gui-run-01/financial-model.xlsx`，重复链接 "
                "[模型](gui-run-01/financial-model.xlsx)。\n"
                "拒绝越出工作区的相对路径 `../outside.txt` 和不存在的 `missing.pdf`。"
            ),
        },
    )

    await db.artifact_store.ingest_run_item(item, project_id=project.id, work_root=work_root)

    assert len(item.artifacts) == 1
    assert item.artifacts[0]["uri"] == "gui-run-01/financial-model.xlsx"
    assert item.artifacts[0]["role"] == "reference"
    assert item.artifacts[0]["path"] == "workspace://gui-run-01/financial-model.xlsx"
    assert "artifact_id" not in item.artifacts[0]
    assert await db.artifact_store.list(project.id) == []
    await db.close()


@pytest.mark.asyncio
async def test_completed_agent_message_quoted_absolute_deliverable_is_downloadable_reference(tmp_path: Path) -> None:
    work_root = tmp_path / "work"
    work_root.mkdir()
    output = tmp_path / "exports" / "report 成果.zip"
    output.parent.mkdir()
    output.write_bytes(b"zip fixture")
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        project, _ = await db.project_store.create(work_root)
        content = "File ready: @" + json.dumps(output.as_posix(), ensure_ascii=False)
        item = RunItemEvent(
            kind="message", thread_id="thread-final", turn_id="turn-final",
            item_id="answer", event_id="quoted-file", status="completed",
            payload={"type": "agentMessage", "content": content},
        )
        await db.artifact_store.ingest_run_item(item, project_id=project.id, work_root=work_root)
        assert len(item.artifacts) == 1
        assert item.artifacts[0]["path"] == output.resolve().as_posix()
        assert item.artifacts[0]["name"] == output.name
        assert item.artifacts[0]["role"] == "reference"
        assert await db.artifact_store.list(project.id) == []
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_final_message_cannot_revive_or_relabel_artifacts(tmp_path: Path) -> None:
    work_root = tmp_path / "work"
    work_root.mkdir()
    for name in ("hidden.txt", "original.txt"):
        (work_root / name).write_text("old", encoding="utf-8")
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        project, _ = await db.project_store.create(work_root)
        hidden = await db.artifact_store.register(
            project_id=project.id, work_root=work_root, path="hidden.txt", kind="document",
            provenance={"thread_id": "original", "turn_id": "original-turn"},
        )
        original = await db.artifact_store.register(
            project_id=project.id, work_root=work_root, path="original.txt", kind="document",
            provenance={"thread_id": "original", "turn_id": "original-turn"},
        )
        await db.artifact_store.soft_remove([hidden.artifact_id], project_id=project.id)
        item = RunItemEvent(
            kind="message", thread_id="new", turn_id="new-turn", item_id="answer",
            status="completed", payload={"type": "agentMessage", "content": "See `hidden.txt` and `original.txt`."},
        )
        await db.artifact_store.ingest_run_item(item, project_id=project.id, work_root=work_root)
        assert [entry["name"] for entry in item.artifacts] == ["original.txt"]
        assert "artifact_id" not in item.artifacts[0]
        assert (await db.artifact_store.get(hidden.artifact_id)).deleted is True
        assert (await db.artifact_store.get(original.artifact_id)).turn_id == "original-turn"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_incomplete_or_child_agent_message_does_not_discover_paths(tmp_path: Path) -> None:
    work_root = tmp_path / "work"
    work_root.mkdir()
    (work_root / "draft.txt").write_text("draft", encoding="utf-8")
    db = await open_core_app_db(tmp_path / "core.db")
    project, _ = await db.project_store.create(work_root)
    for item in (
        RunItemEvent(
            kind="message", thread_id="t", event_id="running", status="running",
            payload={"type": "agentMessage", "content": "`draft.txt`"},
        ),
        RunItemEvent(
            kind="message", thread_id="t", event_id="child", status="completed",
            payload={"type": "agentMessage", "content": "`draft.txt`", "sub_agent_terminal": True},
        ),
    ):
        await db.artifact_store.ingest_run_item(item, project_id=project.id, work_root=work_root)
        assert item.artifacts == []
    assert await db.artifact_store.list(project.id) == []
    await db.close()


@pytest.mark.asyncio
async def test_artifact_preview_cli_prints_plain_text(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    work_root = tmp_path / "work"
    work_root.mkdir()
    target = work_root / "report.py"
    target.write_text("print('hello')\n", encoding="utf-8")
    db_path = tmp_path / "core.db"
    db = await open_core_app_db(db_path)
    project, _ = await db.project_store.create(work_root)
    artifact = await db.artifact_store.register(
        project_id=project.id,
        work_root=work_root,
        path="report.py",
        kind="file_change",
        mime_type="text/x-python",
    )
    await db.close()

    result = await cmd_artifact_preview(Namespace(
        artifact_id=artifact.artifact_id,
        work_root=str(work_root),
        core_db=str(db_path),
        max_chars=200000,
    ))

    assert result == 0
    assert capsys.readouterr().out == "print('hello')\n"

@pytest.mark.asyncio
async def test_library_lists_and_counts_across_projects(tmp_path: Path) -> None:
    """库是全局的：all_projects 一次给出所有项目的资料，项目只是归属。"""
    root_a = tmp_path / "a"
    root_b = tmp_path / "b"
    root_a.mkdir()
    root_b.mkdir()
    db = await open_core_app_db(tmp_path / "core.db")
    project_a, _ = await db.project_store.create(root_a)
    project_b, _ = await db.project_store.create(root_b)
    (root_a / "a.txt").write_text("aaa", encoding="utf-8")
    (root_b / "b.txt").write_text("bbbb", encoding="utf-8")
    await db.artifact_store.register(project_id=project_a.id, work_root=root_a, path="a.txt", kind="file_change")
    await db.artifact_store.register(project_id=project_b.id, work_root=root_b, path="b.txt", kind="file_change")

    # 单项目仍然只看自己的；全库一次给出两边，项目归属随条目一起返回。
    assert len(await db.artifact_store.list(project_a.id)) == 1
    all_records = await db.artifact_store.list_all()
    assert {record.project_id for record in all_records} == {project_a.id, project_b.id}
    stats = await db.artifact_store.stats_all()
    assert stats["count"] == 2
    assert stats["bytes"] == 7
    await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("payload,limit,expected,truncated,binary", [
    ("\u4e2d\u6587\r\n".encode("utf-8") + b"x" * 5_000_000, 4, "\u4e2d\u6587\nx\n", True, False),
    ("\u4e2d\u6587\r\n".encode("utf-8"), 3, "\u4e2d\u6587\n", False, False),
    (b"abc\xffdef", 4, "abc\ufffd\n", True, False),
    (b"abc\0" + b"x" * 5_000_000, 1, "", False, True),
], ids=["large-unicode", "exact-limit", "invalid-utf8", "binary"])
async def test_artifact_preview_cli_reads_only_requested_prefix(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch,
    payload: bytes, limit: int, expected: str, truncated: bool, binary: bool,
) -> None:
    root = tmp_path / "work"
    root.mkdir()
    target = root / "report.txt"
    target.write_bytes(payload)
    db_path = tmp_path / "core.db"
    db = await open_core_app_db(db_path)
    project, _ = await db.project_store.create(root)
    artifact = await db.artifact_store.register(
        project_id=project.id, work_root=root, path="report.txt", kind="file_change",
    )
    await db.close()
    original_bytes, original_text = Path.read_bytes, Path.read_text

    def no_full_bytes(path, *args, **kwargs):
        assert path != target, "preview must not read entire artifact"
        return original_bytes(path, *args, **kwargs)

    def no_full_text(path, *args, **kwargs):
        assert path != target, "preview must not decode entire artifact"
        return original_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_bytes", no_full_bytes)
    monkeypatch.setattr(Path, "read_text", no_full_text)
    result = await cmd_artifact_preview(Namespace(
        artifact_id=artifact.artifact_id, work_root=str(root), core_db=str(db_path), max_chars=limit,
    ))
    output = capsys.readouterr()
    assert result == (1 if binary else 0)
    assert output.out == expected
    assert ("preview truncated" in output.err) is truncated
    assert ("not a plain-text artifact" in output.err) is binary
