from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from lamtools_core.app.core_db import CoreProject, CoreThreadSnapshot, open_core_app_db
from lamtools_core.app.core_session_store import session_snapshot
from lamtools_core.config.migrate_projects import migrate_projects
from lamtools_core.session import SessionRecord


async def add_project(db, name, root):
    async with db.session_factory() as session:
        session.add(CoreProject(id=name, name=name, work_root=str(root)))
        record = SessionRecord(id=f"session-{name}", member_id="core", title=name,
                               status="idle", metadata={"work_root": str(root)})
        session.add(CoreThreadSnapshot(thread_id=record.id, snapshot_seq=0,
                    snapshot_json=session_snapshot(record), updated_at=record.updated_at))
        await session.commit()


async def read_state(db):
    async with db.session_factory() as session:
        projects = (await session.execute(select(CoreProject))).scalars().all()
        snapshots = (await session.execute(select(CoreThreadSnapshot))).scalars().all()
        return ({p.id: p.work_root for p in projects},
                {s.thread_id: s.snapshot_json["session"]["metadata"]["work_root"] for s in snapshots})


@pytest.mark.parametrize("child", [False, True])
@pytest.mark.parametrize("late", [False, True])
async def test_destination_reserved_by_missing_project(tmp_path, monkeypatch, child, late):
    import lamtools_core.config.migrate_projects as migration

    root = tmp_path / "projects"
    root.mkdir()
    monkeypatch.setenv("LAMTOOLS_PROJECTS_ROOT", str(root))
    source = tmp_path / "source"
    source.mkdir()
    (source / "keep").write_text("source", encoding="utf-8")
    reserved = root / "Alpha"
    other = reserved / "child" if child else reserved
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        await add_project(db, "Alpha", source)
        if not late:
            await add_project(db, "other", other)
        async with db.session_factory() as session:
            action = (await migration.plan_project_migration(session))[0]
        assert action.action == "moved"
        if late:
            await add_project(db, "other", other)
        async with db.session_factory() as session:
            result = await migration._apply_action(session, action, root, tmp_path / "journal")
        expected = source if late else root / "Alpha_2"
        assert result.action == ("unchanged" if late else "moved")
        projects, snapshots = await read_state(db)
        assert projects == {"Alpha": str(expected), "other": str(other)}
        assert snapshots == {"session-" + k: v for k, v in projects.items()}
        assert (expected / "keep").read_text(encoding="utf-8") == "source"
        assert not reserved.exists()
    finally:
        await db.close()


@pytest.mark.parametrize("parent_first", [True, False])
@pytest.mark.parametrize("temporary", [True, False])
async def test_nested_projects_are_preserved_on_repeated_apply(tmp_path, monkeypatch, parent_first, temporary):
    import lamtools_core.config.migrate_projects as migration

    source_base = tmp_path / "source"
    monkeypatch.setattr(migration.tempfile, "gettempdir",
                        lambda: str(source_base if temporary else tmp_path / "fake-temp"))
    monkeypatch.setenv("LAMTOOLS_PROJECTS_ROOT", str(tmp_path / "dest"))
    parent = source_base / "parent"
    child = parent / "child"
    child.mkdir(parents=True)
    (parent / "parent.txt").write_text("parent data", encoding="utf-8")
    (child / "child.txt").write_text("child data", encoding="utf-8")
    independent = tmp_path / "independent"
    independent.mkdir()
    (independent / "keep.txt").write_text("independent data", encoding="utf-8")
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        entries = [("parent", parent), ("child", child)]
        for name, root in entries if parent_first else reversed(entries):
            await add_project(db, name, root)
        await add_project(db, "independent", independent)
        expected = {"parent": str(parent), "child": str(child)}
        dry = await migrate_projects(db)
        assert {a.project_id: a.action for a in dry.actions} == {
            "parent": "unchanged", "child": "unchanged", "independent": "moved"}
        for _ in range(2):
            report = await migrate_projects(db, apply=True)
            assert all(a.action == "unchanged" for a in report.actions if a.project_id in expected)
            projects, snapshots = await read_state(db)
            for name, root in expected.items():
                assert projects[name] == root
                assert snapshots[f"session-{name}"] == root
            assert (parent / "parent.txt").read_text(encoding="utf-8") == "parent data"
            assert (child / "child.txt").read_text(encoding="utf-8") == "child data"
            assert (Path(projects["independent"]) / "keep.txt").read_text(encoding="utf-8") == "independent data"
            assert snapshots["session-independent"] == projects["independent"]
    finally:
        await db.close()

@pytest.mark.parametrize("folder_already_moved", [False, True])
async def test_overlapping_legacy_journal_is_preserved_for_reconciliation(tmp_path, monkeypatch, folder_already_moved):
    import lamtools_core.config.migrate_projects as migration

    root = tmp_path / "dest"
    root.mkdir()
    monkeypatch.setenv("LAMTOOLS_PROJECTS_ROOT", str(root))
    parent = tmp_path / "source" / "parent"
    child = parent / "child"
    child.mkdir(parents=True)
    (child / "data.txt").write_text("important", encoding="utf-8")
    db = await open_core_app_db(tmp_path / "core.db")
    journal = tmp_path / ".core.db.project-migration.json"
    try:
        await add_project(db, "parent", parent)
        await add_project(db, "child", child)
        action = migration.MigrationAction("parent", "parent", "moved", str(parent), str(root / "parent"))
        move = migration._record_move(journal, action, root)
        if folder_already_moved:
            migration._finish_folder_move(action, tuple(move["identity"]))
        original_journal = journal.read_bytes()
        with pytest.raises(RuntimeError, match="overlaps another project"):
            await migrate_projects(db, apply=True)
        projects, snapshots = await read_state(db)
        assert projects == {"parent": str(parent), "child": str(child)}
        assert snapshots == {"session-parent": str(parent), "session-child": str(child)}
        assert journal.read_bytes() == original_journal
        actual_child = root / "parent" / "child" if folder_already_moved else child
        assert (actual_child / "data.txt").read_text(encoding="utf-8") == "important"
    finally:
        await db.close()


async def test_project_added_after_plan_prevents_move(tmp_path, monkeypatch):
    import lamtools_core.config.migrate_projects as migration

    root = tmp_path / "dest"
    root.mkdir()
    monkeypatch.setenv("LAMTOOLS_PROJECTS_ROOT", str(root))
    parent = tmp_path / "source" / "parent"
    child = parent / "child"
    child.mkdir(parents=True)
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        await add_project(db, "parent", parent)
        async with db.session_factory() as session:
            action = (await migration.plan_project_migration(session))[0]
        assert action.action == "moved"
        await add_project(db, "child", child)
        async with db.session_factory() as session:
            result = await migration._apply_action(session, action, root, tmp_path / "journal")
        assert result.action == "unchanged"
        assert parent.is_dir() and child.is_dir()
        projects, snapshots = await read_state(db)
        assert projects == {"parent": str(parent), "child": str(child)}
        assert snapshots == {"session-parent": str(parent), "session-child": str(child)}
    finally:
        await db.close()


async def test_missing_nested_temp_project_is_not_deleted(tmp_path, monkeypatch):
    import lamtools_core.config.migrate_projects as migration

    source = tmp_path / "fake-temp"
    parent = source / "parent"
    parent.mkdir(parents=True)
    child = parent / "missing"
    monkeypatch.setattr(migration.tempfile, "gettempdir", lambda: str(source))
    monkeypatch.setenv("LAMTOOLS_PROJECTS_ROOT", str(tmp_path / "dest"))
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        await add_project(db, "parent", parent)
        await add_project(db, "child", child)
        for _ in range(2):
            report = await migrate_projects(db, apply=True)
            assert all(a.action == "unchanged" for a in report.actions)
            projects, snapshots = await read_state(db)
            assert projects == {"parent": str(parent), "child": str(child)}
            assert snapshots == {"session-parent": str(parent), "session-child": str(child)}
    finally:
        await db.close()
