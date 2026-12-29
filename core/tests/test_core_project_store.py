from __future__ import annotations

import asyncio
from pathlib import Path
import sqlite3

import pytest

from lamtools_core.app import open_core_app_db
from lamtools_core.app.core_db import CoreAppEvent, CoreRuntimeSession, CoreThreadSnapshot
from lamtools_core.app.core_session_store import CoreDbSessionStore
from lamtools_core.app.project_store import (
    ActiveProjectSessionsError,
    ensure_workspace_root,
    normalize_workspace_root,
    read_workspace_agents_md,
    write_workspace_agents_md,
)
from lamtools_core.app.project_visuals import PROJECT_COLOR_KEYS, PROJECT_ICON_KEYS
from lamtools_core.session import SessionRecord
from lamtools_core.app import runtime_permissions


@pytest.fixture(autouse=True)
def installation_runtime_controls(monkeypatch):
    # Independent of the developer workstation's current approval setting.
    controls = {}
    monkeypatch.setattr(
        runtime_permissions, "load_global_runtime_controls",
        lambda **kwargs: runtime_permissions.read_global_runtime_controls(controls, **kwargs),
    )
    return controls


def test_workspace_helpers_normalize_create_and_round_trip_utf8_agents(tmp_path: Path) -> None:
    root = tmp_path / "nested" / "workspace" / ".." / "workspace"

    assert normalize_workspace_root(root) == root.resolve()
    assert ensure_workspace_root(root) == root.resolve()
    assert root.resolve().is_dir()
    assert read_workspace_agents_md(root) == {"content": "", "exists": False}

    content = "# 项目规则\n\n请使用 UTF-8。\n"
    assert write_workspace_agents_md(root, content) == {"content": content, "exists": True}
    assert read_workspace_agents_md(root) == {"content": content, "exists": True}


@pytest.mark.asyncio
async def test_create_makes_normalized_workspace_without_initializing_git(tmp_path: Path) -> None:
    db = await open_core_app_db(tmp_path / "core.db")
    requested_root = tmp_path / "nested" / "workspace" / ".." / "workspace"
    try:
        project, created = await db.project_store.create(requested_root)

        assert created is True
        assert project.work_root == str(requested_root.resolve())
        assert project.name == "workspace"
        assert project.icon_key == "folder"
        assert project.color_key == "gray"
        assert requested_root.resolve().is_dir()
        assert not (requested_root.resolve() / ".git").exists()
        assert [session.metadata for session in await db.project_store.list_sessions(project.id)] == [
            {
                "work_root": str(requested_root.resolve()),
                "runtime_preferences": {
                    "base_tier": "full_edit",
                    "base_allow_access_outside_workdir": False,
                    "permission_preset": "auto",
                },
            }
        ]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_create_same_normalized_workspace_keeps_original_project_name(tmp_path: Path) -> None:
    db = await open_core_app_db(tmp_path / "core.db")
    root = tmp_path / "workspace"
    try:
        first, first_created = await db.project_store.create(root, name="First name")
        duplicate, duplicate_created = await db.project_store.create(root / ".", name="Second name")

        assert first_created is True
        assert duplicate_created is False
        assert duplicate.id == first.id
        assert duplicate.name == "First name"
        assert await db.project_store.list() == [first]
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_project_visual_metadata_is_controlled_updated_and_synced(tmp_path: Path) -> None:
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        project, _, created = await db.project_store.create_with_initial_session(
            tmp_path / "workspace",
            name="Brand",
            icon_key="idea",
            color_key="aurora",
        )
        assert created is True
        assert project.to_dict()["icon_key"] == "idea"
        assert project.to_dict()["color_key"] == "aurora"

        snapshot = await db.sync_journal.sync(cursor=None)
        assert snapshot["projects"][0]["icon_key"] == "idea"
        assert snapshot["projects"][0]["color_key"] == "aurora"
        cursor = await db.sync_journal.current_cursor()
        updated = await db.project_store.update(
            project.id,
            name="Sunday",
            icon_key="sparkles",
            color_key="prism",
        )
        assert updated is not None
        assert (updated.name, updated.icon_key, updated.color_key) == ("Sunday", "sparkles", "prism")

        delta = await db.sync_journal.sync(cursor=cursor)
        assert {
            "icon_key": "sparkles",
            "color_key": "prism",
        }.items() <= delta["changes"][0]["entity"].items()

        with pytest.raises(ValueError, match="Unsupported project icon_key"):
            await db.project_store.update(project.id, icon_key="terminal")
        with pytest.raises(ValueError, match="Unsupported project color_key"):
            await db.project_store.update(project.id, color_key="rainbow")
        with pytest.raises(ValueError, match="At least one project field"):
            await db.project_store.update(project.id)

        assert set(PROJECT_ICON_KEYS) == {
            "folder", "code", "idea", "design", "docs", "work", "rocket", "sparkles",
        }
        assert set(PROJECT_COLOR_KEYS) == {
            "gray", "blue", "violet", "pink", "red", "orange", "green", "cyan",
            "sunrise", "aurora", "ocean", "violet-sky", "berry", "ember", "forest", "prism",
        }
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_project_schema_migration_backfills_visual_defaults(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy-project.db"
    work_root = tmp_path / "legacy-workspace"
    work_root.mkdir()
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            """
            CREATE TABLE core_projects (
                id VARCHAR(64) PRIMARY KEY,
                name VARCHAR(255) NOT NULL,
                work_root VARCHAR(2048) NOT NULL UNIQUE,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL
            )
            """
        )
        connection.execute(
            "INSERT INTO core_projects (id, name, work_root, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            ("legacy", "Legacy", str(work_root), "2026-09-12 00:00:00", "2026-09-12 00:00:00"),
        )

    db = await open_core_app_db(db_path)
    try:
        project = await db.project_store.get("legacy")
        assert project is not None
        assert project.icon_key == "folder"
        assert project.color_key == "gray"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_fallback_project_backfills_orphaned_sessions_without_changing_valid_ones(tmp_path: Path) -> None:
    db = await open_core_app_db(tmp_path / "core.db")
    store = CoreDbSessionStore(lambda: db)
    valid_root = tmp_path / "valid"
    fallback_root = tmp_path / "MyProject"
    try:
        valid_project, _ = await db.project_store.create(valid_root)
        valid_session = (await db.project_store.list_sessions(valid_project.id))[0]
        await store.create(SessionRecord(id="missing-root", member_id="core", title="Missing", status="idle"))
        await store.create(SessionRecord(
            id="dangling-root",
            member_id="core",
            title="Dangling",
            status="idle",
            metadata={"work_root": str(tmp_path / "not-a-project")},
        ))

        fallback, migrated = await db.project_store.ensure_fallback_project(fallback_root)
        repeated, repeated_count = await db.project_store.ensure_fallback_project(fallback_root)

        assert fallback.name == "MyProject"
        assert fallback.work_root == str(fallback_root.resolve())
        assert fallback_root.is_dir()
        assert migrated == 2
        assert repeated.id == fallback.id
        assert repeated_count == 0
        assert (await store.get("missing-root")).metadata["work_root"] == str(fallback_root.resolve())
        assert (await store.get("dangling-root")).metadata["work_root"] == str(fallback_root.resolve())
        assert (await store.get(valid_session.id)).metadata["work_root"] == str(valid_root.resolve())
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_fallback_project_backfill_slims_legacy_registry_image(tmp_path: Path) -> None:
    """The orphan backfill rewrites the metadata row; a legacy fat registry is
    slimmed on that natural write while the inferred ownership is applied."""
    db = await open_core_app_db(tmp_path / "core.db")
    store = CoreDbSessionStore(lambda: db)
    fallback_root = tmp_path / "MyProject"
    try:
        await store.create(SessionRecord(id="orphan", member_id="core", title="Orphan", status="idle"))
        data_url = "data:image/png;base64,LEGACY" + "B" * 64
        async with db.session_factory() as connection:
            row = await connection.get(CoreThreadSnapshot, "orphan")
            state = dict(row.snapshot_json or {})
            core = dict(state.get("core") or {})
            core["artifacts"] = {
                "artifact-1": {
                    "artifact_id": "artifact-1",
                    "kind": "file_read",
                    "content": "legacy body",
                    "metadata": {"image_data_url": data_url, "path": "a.png"},
                }
            }
            state["core"] = core
            row.snapshot_json = state
            await connection.commit()

        fallback, migrated = await db.project_store.ensure_fallback_project(fallback_root)
        assert migrated == 1
        assert fallback.work_root == str(fallback_root.resolve())
        assert (await store.get("orphan")).metadata["work_root"] == str(fallback_root.resolve())

        async with db.session_factory() as connection:
            row = await connection.get(CoreThreadSnapshot, "orphan")
            entry = row.snapshot_json["core"]["artifacts"]["artifact-1"]
            assert "image_data_url" not in entry["metadata"]
            assert entry["metadata"]["path"] == "a.png"
            assert entry["content"] == "legacy body"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_configured_session_store_routes_direct_creates_to_fallback_project(tmp_path: Path) -> None:
    fallback_root = tmp_path / "MyProject"
    db = await open_core_app_db(tmp_path / "core.db", project_roots=[fallback_root])
    store = CoreDbSessionStore(lambda: db, fallback_work_root=fallback_root)
    try:
        created = SessionRecord(
            id="direct-create",
            member_id="core",
            title="Direct",
            status="idle",
            metadata={"work_root": str(tmp_path / "unknown")},
        )

        await store.create(created)

        projects = await db.project_store.list()
        assert [(project.name, project.work_root) for project in projects] == [
            ("MyProject", str(fallback_root.resolve())),
        ]
        assert (await store.get(created.id)).metadata["work_root"] == str(fallback_root.resolve())
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_configured_project_roots_do_not_restrict_project_creation(tmp_path: Path) -> None:
    fallback_root = tmp_path / "MyProject"
    arbitrary_root = tmp_path / "anywhere" / "project"
    db = await open_core_app_db(tmp_path / "core.db", project_roots=[fallback_root])
    try:
        project, created = await db.project_store.create(arbitrary_root, name="Anywhere")

        assert created is True
        assert project.name == "Anywhere"
        assert project.work_root == str(arbitrary_root.resolve())
        assert arbitrary_root.is_dir()
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_public_delete_cleans_linked_session_records_without_deleting_workspace(tmp_path: Path) -> None:
    db = await open_core_app_db(tmp_path / "core.db")
    root = tmp_path / "workspace"
    try:
        project, _ = await db.project_store.create(root)

        renamed = await db.project_store.rename(project.id, "Renamed workspace")
        assert renamed is not None
        assert renamed.name == "Renamed workspace"
        assert await db.project_store.get(project.id) == renamed
        assert await db.project_store.list() == [renamed]

        [session] = await db.project_store.list_sessions(project.id)

        async def add_related_records(connection) -> None:
            connection.add(
                CoreAppEvent(
                    event_id="public-delete-event",
                    thread_id=session.id,
                    seq=1,
                    method="thread/started",
                    payload_json={},
                )
            )
            connection.add(CoreRuntimeSession(thread_id=session.id))

        await db.persistence.write(add_related_records)

        assert await db.project_store.delete(project.id) is True
        assert await db.project_store.get(project.id) is None
        assert await db.project_store.list_sessions(project.id) == []
        async with db.session_factory() as connection:
            assert await connection.get(CoreAppEvent, "public-delete-event") is None
            assert await connection.get(CoreRuntimeSession, session.id) is None
        assert root.is_dir()
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_agents_md_is_utf8_and_survives_project_record_deletion(tmp_path: Path) -> None:
    db = await open_core_app_db(tmp_path / "core.db")
    root = tmp_path / "workspace"
    try:
        project, _ = await db.project_store.create(root)

        assert await db.project_store.read_agents_md(project.id) == {"content": "", "exists": False}

        content = "# 项目规则\n\n使用 UTF-8。\n"
        assert await db.project_store.write_agents_md(project.id, content) == {"content": content, "exists": True}
        assert await db.project_store.read_agents_md(project.id) == {"content": content, "exists": True}

        assert await db.project_store.delete(project.id) is True
        assert (root / "AGENTS.md").read_text(encoding="utf-8") == content
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_create_with_initial_session_returns_the_public_initial_session(tmp_path: Path) -> None:
    db = await open_core_app_db(tmp_path / "core.db")
    root = tmp_path / "workspace"
    try:
        project, initial_session, created = await db.project_store.create_with_initial_session(root, name="Docs")

        assert created is True
        assert initial_session.metadata == {
            "work_root": str(root.resolve()),
            "runtime_preferences": {
                "base_tier": "full_edit",
                "base_allow_access_outside_workdir": False,
                "permission_preset": "auto",
            },
        }
        assert await db.project_store.list_sessions(project.id) == [initial_session]

    finally:
        await db.close()


@pytest.mark.asyncio
async def test_project_session_creation_uses_canonical_project_and_rejects_missing_projects(tmp_path: Path) -> None:
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        project, _ = await db.project_store.create(tmp_path / "workspace")
        session = await db.project_store.create_session(project.id, title="Follow-up")

        assert session.metadata == {
            "work_root": project.work_root,
            "runtime_preferences": {
                "base_tier": "full_edit",
                "base_allow_access_outside_workdir": False,
                "permission_preset": "auto",
            },
        }
        assert session.title == "Follow-up"
        with pytest.raises(LookupError, match="Project not found"):
            await db.project_store.create_session("missing-project")
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_project_delete_and_create_session_race_cannot_leave_an_orphan(tmp_path: Path) -> None:
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        project, _ = await db.project_store.create(tmp_path / "workspace")
        deleted, created = await asyncio.gather(
            db.project_store.delete(project.id),
            db.project_store.create_session(project.id),
            return_exceptions=True,
        )

        assert deleted is True
        assert await db.project_store.get(project.id) is None
        assert await db.project_store.list_sessions(project.id) == []
        assert isinstance(created, (LookupError, type(None))) or created.id
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_project_store_defaults_blank_create_names_but_rejects_blank_renames(tmp_path: Path) -> None:
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        with pytest.raises(ValueError, match="work_root is required"):
            await db.project_store.create("   ")
        project, _ = await db.project_store.create(tmp_path / "workspace", name="   ")
        assert project.name == "workspace"
        with pytest.raises(ValueError, match="Project name is required"):
            await db.project_store.rename(project.id, "   ")
    finally:
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["running", "waiting", "interrupting"])
async def test_public_delete_rejects_active_linked_sessions(tmp_path: Path, status: str) -> None:
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        project, _ = await db.project_store.create(tmp_path / "workspace")
        [session] = await db.project_store.list_sessions(project.id)
        await CoreDbSessionStore(lambda: db).patch(session.id, status=status)

        with pytest.raises(ActiveProjectSessionsError, match="active session"):
            await db.project_store.delete(project.id)
        assert await db.project_store.get(project.id) is not None
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_session_store_enforces_project_metadata_without_http_guards(tmp_path: Path) -> None:
    db = await open_core_app_db(tmp_path / "core.db")
    store = CoreDbSessionStore(lambda: db)
    try:
        unassigned = SessionRecord(
            id="unassigned",
            member_id="core",
            title="Unassigned",
            status="idle",
            metadata={"source": "test"},
        )
        await store.create(unassigned)
        with pytest.raises(ValueError, match="project session endpoint"):
            await store.patch("unassigned", metadata={"work_root": "E:\\forged"})

        project, _ = await db.project_store.create(tmp_path / "workspace")
        [owned] = await db.project_store.list_sessions(project.id)
        owned.metadata = {"source": "updated"}
        await store.update(owned)

        persisted = await store.get(owned.id)
        assert persisted is not None
        assert persisted.metadata == {
            "source": "updated",
            "work_root": project.work_root,
            "runtime_preferences": {
                "base_tier": "full_edit",
                "base_allow_access_outside_workdir": False,
                "permission_preset": "auto",
            },
        }
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_duplicate_project_create_returns_original_session(tmp_path: Path) -> None:
    db = await open_core_app_db(tmp_path / "core.db")
    try:
        project, original, created = await db.project_store.create_with_initial_session(tmp_path / "workspace")
        assert created is True
        await db.project_store.create_session(project.id, title="Later")

        same_project, same_session, created = await db.project_store.create_with_initial_session(
            tmp_path / "workspace"
        )

        assert created is False
        assert same_project.id == project.id
        assert same_session.id == original.id
    finally:
        await db.close()

@pytest.mark.asyncio
async def test_explicit_project_approval_choice_survives_default_change(tmp_path, installation_runtime_controls):
    db = await open_core_app_db(tmp_path / "core.db")
    store = CoreDbSessionStore(lambda: db)
    try:
        installation_runtime_controls["permission_preset"] = "ask"
        project, existing, _ = await db.project_store.create_with_initial_session(tmp_path / "workspace")
        assert existing.metadata["runtime_preferences"]["permission_preset"] == "ask"
        installation_runtime_controls.clear()
        new = await db.project_store.create_session(project.id, title="New")
        assert new.metadata["runtime_preferences"]["permission_preset"] == "auto"
        await store.patch(existing.id, metadata={"source": "edited"})
        assert (await store.get(existing.id)).metadata["runtime_preferences"]["permission_preset"] == "ask"
    finally:
        await db.close()
