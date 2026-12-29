"""Persistent Core project records and their workspace instruction files."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
from pathlib import Path
from typing import Any, Awaitable, Callable
from uuid import uuid4

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.orm.attributes import flag_modified

from lamtools_core.async_tasks import finish_on_cancel
from lamtools_core.plugin_system.session_visibility import session_visibility_for_batch
from lamtools_core.runtime_owner import state_row_is_live
from lamtools_core.session import SessionRecord

from .core_db import CoreDbMetadata, CoreProject, CoreRuntimeSession, CoreThreadSnapshot
from .core_session_store import delete_session_records, session_record_from_snapshot, session_snapshot
from .snapshot_store import slim_registry_inline_images
from .project_visuals import (
    DEFAULT_PROJECT_COLOR_KEY,
    DEFAULT_PROJECT_ICON_KEY,
    validate_project_color_key,
    validate_project_icon_key,
)
from .sqlite_write import SQLiteWriteCoordinator
from .runtime_permissions import with_session_runtime_preferences
from .session_architecture import (PROTAGONIST_TITLE, is_protagonist_project, is_protagonist_session, protagonist_ids)


@dataclass(frozen=True)
class CoreProjectRecord:
    id: str
    name: str
    work_root: str
    created_at: datetime
    updated_at: datetime
    icon_key: str = DEFAULT_PROJECT_ICON_KEY
    color_key: str = DEFAULT_PROJECT_COLOR_KEY
    workspace_id: str = ""
    revision: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "work_root": self.work_root,
            "icon_key": self.icon_key,
            "color_key": self.color_key,
            "workspace_id": self.workspace_id,
            "revision": self.revision,
            "role": "protagonist" if is_protagonist_project(self.id) else "project",
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


class ActiveProjectSessionsError(RuntimeError):
    pass


class ProjectRevisionConflictError(ValueError):
    pass


def normalize_workspace_root(work_root: Path | str) -> Path:
    raw = str(work_root).strip()
    if not raw:
        raise ValueError("work_root is required")
    root = Path(raw).expanduser().resolve()
    if root.exists() and not root.is_dir():
        raise ValueError("work_root must point to a directory")
    return root


def ensure_workspace_root(work_root: Path | str) -> Path:
    root = normalize_workspace_root(work_root)
    root.mkdir(parents=True, exist_ok=True)
    return root


def workspace_name(work_root: Path | str) -> str:
    root = normalize_workspace_root(work_root)
    return root.name or root.anchor


def read_workspace_agents_md(work_root: Path | str) -> dict[str, str | bool]:
    path = normalize_workspace_root(work_root) / "AGENTS.md"
    if not path.exists():
        return {"content": "", "exists": False}
    return {"content": path.read_text(encoding="utf-8"), "exists": True}


def write_workspace_agents_md(work_root: Path | str, content: str) -> dict[str, str | bool]:
    path = ensure_workspace_root(work_root) / "AGENTS.md"
    path.write_text(content, encoding="utf-8")
    return {"content": content, "exists": True}


class CoreProjectStore:
    def __init__(
        self,
        session_factory: async_sessionmaker,
        write_coordinator: SQLiteWriteCoordinator,
        *,
        session_visible: Callable[[str, dict[str, Any]], bool] | None = None,
        project_roots: list[Path | str] | None = None,
        project_roots_file: Path | str | None = None,
        workspace_id: str = "",
        sync_journal: Any | None = None,
        sync_publisher: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.write_coordinator = write_coordinator
        self._session_visible = session_visible or (lambda _session_id, _metadata: True)
        self._project_roots_file = Path(project_roots_file).expanduser() if project_roots_file else None
        self._project_roots = self._load_project_roots(project_roots)
        self._fallback_workspace: Path | None = None
        self._agents_md_lock = asyncio.Lock()
        self.workspace_id = str(workspace_id or "").strip()
        self._sync_journal = sync_journal
        self._sync_publisher = sync_publisher

    def project_roots(self) -> list[str]:
        return [str(root) for root in self._project_roots]

    def set_project_roots(self, roots: list[Path | str]) -> list[str]:
        normalized: list[Path] = []
        for value in roots:
            root = normalize_workspace_root(value)
            if root not in normalized:
                normalized.append(root)
        self._project_roots = normalized
        if self._project_roots_file is not None:
            self._project_roots_file.parent.mkdir(parents=True, exist_ok=True)
            self._project_roots_file.write_text(
                json.dumps(self.project_roots(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        return self.project_roots()

    def _load_project_roots(self, configured: list[Path | str] | None) -> list[Path]:
        values: list[Path | str] | None = None
        if self._project_roots_file is not None and self._project_roots_file.is_file():
            try:
                raw = json.loads(self._project_roots_file.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    values = [item for item in raw if isinstance(item, str)]
            except (OSError, ValueError):
                values = None
        if values is None:
            values = configured
        normalized: list[Path] = []
        for value in values or []:
            try:
                root = normalize_workspace_root(value)
            except ValueError:
                continue
            if root not in normalized:
                normalized.append(root)
        return normalized

    def set_session_visibility(self, session_visible: Callable[[str, dict[str, Any]], bool]) -> None:
        """Attach the host's live plugin-session gate after database startup."""
        self._session_visible = session_visible

    def set_sync_publisher(self, publisher: Callable[[dict[str, Any]], Awaitable[None]] | None) -> None:
        """Attach the live global broadcaster after the app hub is created."""
        self._sync_publisher = publisher

    async def _publish_sync_changes(self, change_ids: list[str]) -> None:
        # user:“错误发生在宿主自己的写入/同步路径上”+(项目写入同样遵守提交与通知分离的边界)。
        from .sync_notifications import publish_committed_changes
        await publish_committed_changes(self._sync_journal, self._sync_publisher, change_ids)

    def _is_session_visible(self, session: SessionRecord) -> bool:
        try:
            return bool(self._session_visible(session.id, session.metadata))
        except Exception:  # noqa: BLE001 — keep unavailable plugin resources out of chat UI
            return not bool(str(session.metadata.get("owner_plugin") or "").strip())

    async def create(
        self,
        work_root: Path | str,
        name: str | None = None,
        *,
        icon_key: str = DEFAULT_PROJECT_ICON_KEY,
        color_key: str = DEFAULT_PROJECT_COLOR_KEY,
    ) -> tuple[CoreProjectRecord, bool]:
        name = _normalize_project_name(name)
        icon_key = validate_project_icon_key(icon_key)
        color_key = validate_project_color_key(color_key)
        root = await asyncio.to_thread(ensure_workspace_root, work_root)
        normalized_root = str(root)

        change_ids: list[str] = []

        async def write(db: Any) -> tuple[CoreProjectRecord, bool]:
            change_ids.clear()
            project, _, created = await _create_project_with_initial_session(
                db,
                root=root,
                normalized_root=normalized_root,
                name=name,
                icon_key=icon_key,
                color_key=color_key,
                sync_journal=self._sync_journal,
                change_ids=change_ids,
            )
            return project, created

        result = await self.write_coordinator.run(write)
        from .rust_db import get_rust_db

        rust_db = get_rust_db(self.session_factory)
        if rust_db is not None and result[1]:
            rust_db.invalidate_thread(None)
        await self._publish_sync_changes(change_ids)
        return result

    async def ensure_protagonist(self, work_root: Path | str) -> tuple[CoreProjectRecord, SessionRecord]:
        """Create the single protected home and session atomically; never migrate existing rows."""
        root = ensure_workspace_root(work_root)
        project_id, session_id = protagonist_ids(self.workspace_id)
        change_ids: list[str] = []
        async def write(db: Any):
            change_ids.clear()
            project = await db.get(CoreProject, project_id)
            if project is None:
                collision = await db.scalar(select(CoreProject).where(CoreProject.work_root == str(root)))
                home_root = root
                if collision is not None:
                    # Existing user workspaces are never reclassified or overwritten.
                    home_root = ensure_workspace_root(root / project_id.rsplit(":", 1)[1])
                    if await db.scalar(select(CoreProject).where(CoreProject.work_root == str(home_root))) is not None:
                        raise ValueError("Sunday home workspace is already owned by another project")
                project = CoreProject(id=project_id, workspace_id=self.workspace_id, name=PROTAGONIST_TITLE,
                    work_root=str(home_root), icon_key=DEFAULT_PROJECT_ICON_KEY, color_key=DEFAULT_PROJECT_COLOR_KEY)
                db.add(project)
                await db.flush()
                if self._sync_journal is not None:
                    change = self._sync_journal.append(db, entity_type="project", operation="upsert",
                        entity_id=project.id, revision=int(project.revision or 1), entity=_project_entity(project))
                    change_ids.append(change.change_id)
            row = await db.get(CoreThreadSnapshot, session_id)
            if row is None:
                session = await _create_project_session(db, project, title=PROTAGONIST_TITLE,
                    session_id=session_id, sync_journal=self._sync_journal, change_ids=change_ids)
            else:
                session = session_record_from_snapshot(row)
                if session.metadata.get("work_root") != project.work_root:
                    raise ValueError("Sunday session workspace does not match its home")
            return _record(project), session
        result = await self.write_coordinator.run(write)
        from .rust_db import get_rust_db
        rust_db = get_rust_db(self.session_factory)
        if rust_db is not None and change_ids:
            rust_db.invalidate_thread(session_id)
        await self._publish_sync_changes(change_ids)
        return result

    async def ensure_fallback_project(
        self,
        work_root: Path | str,
        *,
        name: str = "MyProject",
        reconcile_once: bool = False,
    ) -> tuple[CoreProjectRecord, int]:
        """Ensure the fallback project and bind every orphaned session to it."""
        root = await asyncio.to_thread(ensure_workspace_root, work_root)
        normalized_root = str(root)
        project_name = _normalize_project_name(name) or "MyProject"
        maintenance_key = (
            "fallback_project_v1:"
            + hashlib.sha256(normalized_root.casefold().encode("utf-8")).hexdigest()
        )
        change_ids: list[str] = []

        async def write(db: Any) -> tuple[CoreProjectRecord, int]:
            change_ids.clear()
            project = await db.scalar(select(CoreProject).where(CoreProject.work_root == normalized_root))
            if project is None:
                project = CoreProject(
                    id=uuid4().hex,
                    workspace_id=self.workspace_id,
                    name=project_name,
                    work_root=normalized_root,
                    icon_key=DEFAULT_PROJECT_ICON_KEY,
                    color_key=DEFAULT_PROJECT_COLOR_KEY,
                )
                db.add(project)
                await db.flush()
                if self._sync_journal is not None:
                    change = self._sync_journal.append(
                        db,
                        entity_type="project",
                        operation="upsert",
                        entity_id=project.id,
                        revision=int(getattr(project, "revision", 1) or 1),
                        entity=_project_entity(project),
                    )
                    change_ids.append(change.change_id)

            migrated = 0
            maintenance_done = (
                reconcile_once
                and await db.get(CoreDbMetadata, maintenance_key) is not None
            )
            if not maintenance_done:
                project_roots = set((await db.execute(select(CoreProject.work_root))).scalars().all())
                rows = (
                    await db.execute(select(CoreThreadSnapshot).order_by(CoreThreadSnapshot.updated_at.asc()))
                ).scalars().all()
                for row in rows:
                    session = session_record_from_snapshot(row)
                    if session.metadata.get("owner_plugin") and session.metadata.get("project_independent") is True:
                        continue
                    current_root = str(session.metadata.get("work_root") or "").strip()
                    if current_root in project_roots:
                        continue
                    session.metadata = with_session_runtime_preferences({
                        **session.metadata,
                        "work_root": normalized_root,
                    })
                    state = dict(row.snapshot_json or {})
                    session_state = dict(state.get("session") or {})
                    session_state["metadata"] = session.metadata
                    state["session"] = session_state
                    revision = int(getattr(row, "revision", 0) or state.get("revision") or 0) + 1
                    state["revision"] = revision
                    state = slim_registry_inline_images(state)
                    row.snapshot_json = state
                    flag_modified(row, "snapshot_json")
                    if hasattr(row, "revision"):
                        row.revision = revision
                    migrated += 1
                    if self._sync_journal is not None:
                        change = self._sync_journal.append(
                            db,
                            entity_type="thread",
                            operation="upsert",
                            entity_id=session.id,
                            thread_id=session.id,
                            revision=revision,
                            entity=_thread_entity(session, state, project.id),
                        )
                        change_ids.append(change.change_id)
                if reconcile_once:
                    db.add(CoreDbMetadata(
                        key=maintenance_key,
                        value="complete",
                        updated_at=datetime.now(),
                    ))
            await db.flush()
            return _record(project), migrated

        result = await self.write_coordinator.run(write)
        from .rust_db import get_rust_db

        rust_db = get_rust_db(self.session_factory)
        if rust_db is not None and result[1]:
            rust_db.invalidate_thread(None)
        await self._publish_sync_changes(change_ids)
        self._fallback_workspace = root
        return result

    def restore_fallback_workspace(self, work_root: Path | str) -> None:
        """Restore the app-owned workspace at its registered path."""
        # user:“最好修复一下这个 bug”+(使用兜底项目时补建目录，按登记路径识别，保留项目和会话记录。)
        fallback = self._fallback_workspace
        if fallback is not None and Path(work_root) == fallback and not fallback.is_dir():
            fallback.mkdir(parents=True, exist_ok=True)

    async def create_with_initial_session(
        self,
        work_root: Path | str,
        name: str | None = None,
        *,
        icon_key: str = DEFAULT_PROJECT_ICON_KEY,
        color_key: str = DEFAULT_PROJECT_COLOR_KEY,
    ) -> tuple[CoreProjectRecord, SessionRecord, bool]:
        name = _normalize_project_name(name)
        icon_key = validate_project_icon_key(icon_key)
        color_key = validate_project_color_key(color_key)
        root = await asyncio.to_thread(ensure_workspace_root, work_root)
        normalized_root = str(root)

        change_ids: list[str] = []

        async def write(db: Any) -> tuple[CoreProjectRecord, SessionRecord, bool]:
            change_ids.clear()
            return await _create_project_with_initial_session(
                db,
                root=root,
                normalized_root=normalized_root,
                name=name,
                icon_key=icon_key,
                color_key=color_key,
                sync_journal=self._sync_journal,
                change_ids=change_ids,
            )

        result = await self.write_coordinator.run(write)
        from .rust_db import get_rust_db

        rust_db = get_rust_db(self.session_factory)
        if rust_db is not None:
            rust_db.invalidate_thread(result[1].id)
        await self._publish_sync_changes(change_ids)
        return result

    async def list(self) -> list[CoreProjectRecord]:
        async with self.session_factory() as db:
            rows = (
                await db.execute(select(CoreProject).order_by(CoreProject.created_at.asc(), CoreProject.id.asc()))
            ).scalars().all()
        return [_record(row) for row in rows]

    async def get(self, project_id: str) -> CoreProjectRecord | None:
        async with self.session_factory() as db:
            project = await db.get(CoreProject, project_id)
        return _record(project) if project is not None else None

    async def resolve_by_path(self, work_root: Path | str) -> CoreProjectRecord | None:
        # user:“继续，自动值守，非必要不停歇，自己不断找下一步做”+(按原规范路径查已有记录，不创建目录或新项目)。
        root = str(await asyncio.to_thread(normalize_workspace_root, work_root))
        async with self.session_factory() as db:
            project = await db.scalar(select(CoreProject).where(CoreProject.work_root == root))
        return _record(project) if project is not None else None

    async def rename(
        self,
        project_id: str,
        name: str,
        *,
        expected_revision: int | None = None,
    ) -> CoreProjectRecord | None:
        return await self.update(
            project_id,
            name=name,
            expected_revision=expected_revision,
        )

    async def update(
        self,
        project_id: str,
        *,
        name: str | None = None,
        icon_key: str | None = None,
        color_key: str | None = None,
        expected_revision: int | None = None,
    ) -> CoreProjectRecord | None:
        if is_protagonist_project(project_id):
            raise ValueError("Sunday home is a fixed project")
        if name is None and icon_key is None and color_key is None:
            raise ValueError("At least one project field is required")
        normalized_name = _normalize_project_name(name, required=True) if name is not None else None
        normalized_icon_key = validate_project_icon_key(icon_key) if icon_key is not None else None
        normalized_color_key = validate_project_color_key(color_key) if color_key is not None else None

        change_ids: list[str] = []

        async def write(db: Any) -> CoreProjectRecord | None:
            change_ids.clear()
            project = await db.get(CoreProject, project_id)
            if project is None:
                return None
            current_revision = max(1, int(getattr(project, "revision", 1) or 1))
            if expected_revision is not None and int(expected_revision) != current_revision:
                raise ValueError(
                    f"REVISION_CONFLICT: expected {int(expected_revision)}, current {current_revision}"
                )
            if normalized_name is not None:
                project.name = normalized_name
            if normalized_icon_key is not None:
                project.icon_key = normalized_icon_key
            if normalized_color_key is not None:
                project.color_key = normalized_color_key
            project.revision = current_revision + 1
            await db.flush()
            if self._sync_journal is not None:
                change = self._sync_journal.append(
                    db,
                    entity_type="project",
                    operation="upsert",
                    entity_id=project.id,
                    revision=int(project.revision or 0),
                    entity=_project_entity(project),
                )
                change_ids.append(change.change_id)
            return _record(project)

        result = await self.write_coordinator.run(write)
        await self._publish_sync_changes(change_ids)
        return result

    async def create_session(self, project_id: str, *, title: str = "New Session") -> SessionRecord:
        """Create a session only after resolving its persisted project in the write transaction."""
        if is_protagonist_project(project_id):
            raise LookupError("Sunday home has exactly one conversation")
        session_title = str(title).strip() or "New Session"

        change_ids: list[str] = []

        async def write(db: Any) -> SessionRecord:
            change_ids.clear()
            project = await db.get(CoreProject, project_id)
            if project is None:
                raise LookupError("Project not found")
            self.restore_fallback_workspace(project.work_root)
            return await _create_project_session(
                db,
                project,
                title=session_title,
                sync_journal=self._sync_journal,
                change_ids=change_ids,
            )

        result = await self.write_coordinator.run(write)
        from .rust_db import get_rust_db

        rust_db = get_rust_db(self.session_factory)
        if rust_db is not None:
            rust_db.invalidate_thread(result.id)
        await self._publish_sync_changes(change_ids)
        return result

    async def ensure_session(
        self,
        work_root: Path | str,
        session_id: str,
        *,
        title: str,
        reject_live_owner: bool = False,
    ) -> tuple[CoreProjectRecord, SessionRecord, bool]:
        """Create or continue a session without implicitly moving it to another workspace.

        The last result flag means that a session (not just its project) was created.
        """
        root = normalize_workspace_root(work_root)
        session_title = str(title).strip() or session_id
        if is_protagonist_session(session_id) and session_id != protagonist_ids(self.workspace_id)[1]:
            raise ValueError("Unknown Sunday protagonist")
        change_ids: list[str] = []

        async def write(db: Any) -> tuple[CoreProjectRecord, SessionRecord, bool, bool]:
            change_ids.clear()
            row = await db.get(CoreThreadSnapshot, session_id)
            runtime = await db.get(CoreRuntimeSession, session_id)
            runtime_payload = getattr(runtime, "runtime_state_json", None)
            if reject_live_owner and state_row_is_live(runtime_payload):
                raise RuntimeError(f"会话 {session_id} 正被另一个进程运行，请等它结束或换一个 --thread-id。")
            session = session_record_from_snapshot(row) if row is not None else None
            previous_root = str(session.metadata.get("work_root") or "") if session is not None else ""
            if previous_root:
                if normalize_workspace_root(previous_root) != root:
                    raise ValueError(f"会话 {session_id} 已属于另一个工作区，不会自动迁移。")
                # Preserve the existing lookup key, even for legacy spellings of
                # the same path. Continuing must not rewrite title or revision.
                root_key = previous_root
            else:
                root_key = str(root)
                if runtime is not None or (row is not None and (
                    getattr(row, "active_turn_id", "")
                    or row.snapshot_seq
                    or await _session_revision(db, session_id)
                    or (session is not None and session.status != "idle")
                )):
                    raise ValueError(f"会话 {session_id} 已使用过但没有工作区绑定，不能自动归入项目。")

            project = await db.scalar(select(CoreProject).where(CoreProject.work_root == root_key))
            if is_protagonist_session(session_id) and (session is None or project is None or not is_protagonist_project(project.id)):
                raise ValueError("Sunday protagonist must belong to its fixed home")
            if project is not None and is_protagonist_project(project.id) and not is_protagonist_session(session_id):
                raise ValueError("Sunday home has exactly one conversation")
            # Nothing on a rejected continuation creates a project or its directory.
            root.mkdir(parents=True, exist_ok=True)
            if session is not None and previous_root and project is not None:
                return _record(project), session, False, False
            if project is None:
                project = CoreProject(
                    id=uuid4().hex,
                    workspace_id=self.workspace_id,
                    name=_default_project_name(root),
                    work_root=root_key,
                    icon_key=DEFAULT_PROJECT_ICON_KEY,
                    color_key=DEFAULT_PROJECT_COLOR_KEY,
                )
                db.add(project)
                await db.flush()
                if self._sync_journal is not None:
                    change = self._sync_journal.append(
                        db,
                        entity_type="project",
                        operation="upsert",
                        entity_id=project.id,
                        entity=_project_entity(project),
                    )
                    change_ids.append(change.change_id)
            session_created = session is None
            if session is None:
                session = SessionRecord(
                    id=session_id,
                    member_id="core",
                    title=session_title,
                    status="idle",
                    metadata=with_session_runtime_preferences({"work_root": project.work_root}),
                )
                state = session_snapshot(session)
                db.add(
                    CoreThreadSnapshot(
                        thread_id=session.id,
                        snapshot_seq=0,
                        revision=0,
                        snapshot_json=state,
                        updated_at=session.updated_at,
                    )
                )
            elif not previous_root:
                assert row is not None
                if session.title in {session.id, "New Session"}:
                    session.title = session_title
                session.metadata = with_session_runtime_preferences({**session.metadata, "work_root": project.work_root})
                state = dict(row.snapshot_json or {})
                state["session"] = {
                    "member_id": session.member_id, "title": session.title,
                    "metadata": session.metadata, "created_at": session.created_at.isoformat(),
                }
                state["revision"] = row.revision = 1
                row.snapshot_json = slim_registry_inline_images(state)
            else:
                # Recover a missing project row without changing the historical
                # session snapshot that already names this workspace.
                assert row is not None
                state = dict(row.snapshot_json or {})
            if self._sync_journal is not None:
                change = self._sync_journal.append(
                    db,
                    entity_type="thread",
                    operation="upsert",
                    entity_id=session.id,
                    thread_id=session.id,
                    entity=_thread_entity(session, state, project.id),
                )
                change_ids.append(change.change_id)
            await db.flush()
            return _record(project), session, session_created, True

        project, session, created, wrote = await self.write_coordinator.run(write)
        if wrote:
            from .rust_db import get_rust_db

            rust_db = get_rust_db(self.session_factory)
            if rust_db is not None:
                rust_db.invalidate_thread(session.id)
            await self._publish_sync_changes(change_ids)
        return project, session, created

    async def delete(self, project_id: str, *, expected_revision: int | None = None) -> bool:
        deleted = await self._delete_with_sessions(project_id, expected_revision=expected_revision)
        if deleted:
            from .rust_db import get_rust_db

            rust_db = get_rust_db(self.session_factory)
            if rust_db is not None:
                rust_db.invalidate_thread(None)
        return deleted

    async def list_sessions(
        self,
        project_id: str,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[SessionRecord]:
        from .rust_db import get_rust_db

        # user:“优化”+(项目会话列表复用本次查询的插件可见性判断)。
        is_visible = session_visibility_for_batch(self._session_visible)
        rust_db = get_rust_db(self.session_factory)
        async with self.session_factory() as db:
            project = await db.get(CoreProject, project_id)
            if project is None:
                return []
            if rust_db is not None:
                # user:“加载/切换/多会话多 agent 同时读写”+(项目会话列表复用 Rust 摘要缓存，不从 SQLite 拉取庞大 snapshot_json)。
                summaries = await rust_db.call("list_session_summaries")
                matched: list[tuple[tuple[int, int, str, str], SessionRecord]] = []
                for item in summaries:
                    meta = dict(item.get("metadata") or {})
                    if meta.get("work_root") != project.work_root:
                        continue
                    tid = str(item.get("id") or "")
                    updated_at = _parse_project_dt(item.get("updated_at"))
                    created_at = _parse_project_dt(item.get("created_at"), fallback=updated_at)
                    rec = SessionRecord(
                        id=tid,
                        member_id=str(item.get("member_id") or "core"),
                        title=str(item.get("title") or tid),
                        status=str(item.get("status") or "idle"),
                        metadata=meta,
                        created_at=created_at,
                        updated_at=updated_at,
                    )
                    if not is_visible(rec.id, rec.metadata):
                        continue
                    order_val = item.get("workspace_session_order")
                    sort_key = (
                        1 if order_val is None else 0,
                        int(order_val) if order_val is not None else 0,
                        str(item.get("created_at") or "").replace("T", " "),
                        tid,
                    )
                    matched.append((sort_key, rec))
                matched.sort(key=lambda pair: pair[0])
                ordered = [rec for _, rec in matched]
                if offset:
                    ordered = ordered[int(offset):]
                if limit is not None:
                    ordered = ordered[:max(1, int(limit))]
                return ordered
            sessions = await _project_sessions(
                db, project.work_root, limit=limit, offset=offset
            )
        return [session for session in sessions if is_visible(session.id, session.metadata)]

    async def get_session(self, project_id: str, session_id: str) -> SessionRecord | None:
        # user:“复用原宿主权威”+(按主键复核项目所属及原会话可见性，不扫描项目全部会话)。
        async with self.session_factory() as db:
            project = await db.get(CoreProject, project_id)
            row = await db.get(CoreThreadSnapshot, session_id) if project is not None else None
            if row is None:
                return None
            session = session_record_from_snapshot(row)
            if session.metadata.get("work_root") != project.work_root or not self._is_session_visible(session):
                return None
            return session

    async def pin_session(self, project_id: str, session_id: str) -> list[str] | None:
        if type(project_id) is not str or not project_id or type(session_id) is not str or not session_id:
            raise ValueError("project_id and session_id are required")

        async def write(db: Any) -> list[str] | None:
            project = await db.get(CoreProject, project_id)
            row = await db.get(CoreThreadSnapshot, session_id) if project is not None else None
            if row is None:
                return None
            session = session_record_from_snapshot(row)
            if session.metadata.get("work_root") != project.work_root or not self._is_session_visible(session):
                return None
            if row.workspace_pin_order is None:
                max_order = await db.scalar(
                    select(func.max(CoreThreadSnapshot.workspace_pin_order)).where(
                        func.json_extract(CoreThreadSnapshot.snapshot_json, "$.session.metadata.work_root")
                        == project.work_root,
                        CoreThreadSnapshot.workspace_pin_order.is_not(None),
                    )
                )
                row.workspace_pin_order = int(max_order or 0) + 1
                await db.flush()
            return await _project_pinned_session_ids(db, project, self._is_session_visible)

        pinned = await self.write_coordinator.run(write)
        from .rust_db import get_rust_db

        rust_db = get_rust_db(self.session_factory)
        if rust_db is not None:
            rust_db.invalidate_thread(session_id)
        return pinned

    async def unpin_session(self, project_id: str, session_id: str) -> list[str]:
        if type(project_id) is not str or not project_id or type(session_id) is not str or not session_id:
            raise ValueError("project_id and session_id are required")

        async def write(db: Any) -> list[str]:
            project = await db.get(CoreProject, project_id)
            row = await db.get(CoreThreadSnapshot, session_id) if project is not None else None
            if row is not None:
                session = session_record_from_snapshot(row)
                if session.metadata.get("work_root") == project.work_root and self._is_session_visible(session):
                    row.workspace_pin_order = None
                    await db.flush()
            return await _project_pinned_session_ids(db, project, self._is_session_visible) if project else []

        pinned = await self.write_coordinator.run(write)
        from .rust_db import get_rust_db

        rust_db = get_rust_db(self.session_factory)
        if rust_db is not None:
            rust_db.invalidate_thread(session_id)
        return pinned

    async def pinned_session_ids(self, project_id: str) -> list[str]:
        if type(project_id) is not str or not project_id:
            raise ValueError("project_id is required")
        from .rust_db import get_rust_db

        rust_db = get_rust_db(self.session_factory)
        async with self.session_factory() as db:
            project = await db.get(CoreProject, project_id)
            if project is None:
                return []
            if rust_db is not None:
                summaries = await rust_db.call("list_session_summaries")
                pinned_items: list[tuple[int, str]] = []
                for item in summaries:
                    pin_order = item.get("workspace_pin_order")
                    if pin_order is None:
                        continue
                    meta = dict(item.get("metadata") or {})
                    if meta.get("work_root") != project.work_root:
                        continue
                    tid = str(item.get("id") or "")
                    updated_at = _parse_project_dt(item.get("updated_at"))
                    rec = SessionRecord(
                        id=tid,
                        member_id=str(item.get("member_id") or "core"),
                        title=str(item.get("title") or tid),
                        status=str(item.get("status") or "idle"),
                        metadata=meta,
                        created_at=_parse_project_dt(item.get("created_at"), fallback=updated_at),
                        updated_at=updated_at,
                    )
                    if self._is_session_visible(rec):
                        pinned_items.append((int(pin_order), tid))
                pinned_items.sort(key=lambda pair: (-pair[0], pair[1]))
                return [tid for _, tid in pinned_items]
            return await _project_pinned_session_ids(db, project, self._is_session_visible)

    async def insert_session_before(
        self, project_id: str, session_id: str, before_session_id: str | None = None
    ) -> list[str] | None:
        if type(project_id) is not str or not project_id or type(session_id) is not str or not session_id:
            raise ValueError("project_id and session_id are required")
        if before_session_id is not None and (type(before_session_id) is not str or not before_session_id):
            raise ValueError("before_session_id must be a non-empty string")

        async def write(db: Any) -> list[str] | None:
            project = await db.get(CoreProject, project_id)
            if project is None:
                return None
            rows = (await db.execute(_project_session_statement(project.work_root))).scalars().all()
            sessions = {row.thread_id: session_record_from_snapshot(row) for row in rows}
            visible_ids = []
            for row in rows:
                session = sessions[row.thread_id]
                try:
                    visible = bool(self._is_session_visible(session))
                except Exception:  # noqa: BLE001 — fail closed when plugin session visibility is unavailable
                    visible = not bool(str(session.metadata.get("owner_plugin") or "").strip())
                if visible:
                    visible_ids.append(row.thread_id)
            if session_id not in visible_ids or (before_session_id is not None and before_session_id not in visible_ids):
                raise LookupError("Session or anchor is not visible in this project")
            if before_session_id == session_id:
                return visible_ids

            reordered = [value for value in visible_ids if value != session_id]
            index = len(reordered) if before_session_id is None else reordered.index(before_session_id)
            reordered.insert(index, session_id)
            if reordered == visible_ids:
                return visible_ids

            # Preserve hidden sessions in their existing slots while replacing only the visible ordering.
            visible_set = set(visible_ids)
            visible_slots = [index for index, row in enumerate(rows) if row.thread_id in visible_set]
            slot_ids = [row.thread_id for row in rows]
            for slot, value in zip(visible_slots, reordered, strict=True):
                slot_ids[slot] = value
            by_id = {row.thread_id: row for row in rows}
            for order, value in enumerate(slot_ids):
                by_id[value].workspace_session_order = order
            await db.flush()
            return reordered

        reordered = await self.write_coordinator.run(write)
        if reordered is not None:
            from .rust_db import get_rust_db

            rust_db = get_rust_db(self.session_factory)
            if rust_db is not None:
                rust_db.invalidate_thread(None)
        return reordered

    async def count_sessions(self, project_id: str) -> int:
        """Total sessions the project owns, for "N more" in the sidebar."""
        async with self.session_factory() as db:
            project = await db.get(CoreProject, project_id)
            if project is None:
                return 0
            return await _project_session_count(db, project.work_root)

    async def delete_with_sessions(self, project_id: str, *, expected_revision: int | None = None) -> bool:
        return await self._delete_with_sessions(project_id, expected_revision=expected_revision)

    async def _delete_with_sessions(self, project_id: str, *, expected_revision: int | None = None) -> bool:
        change_ids: list[str] = []

        async def write(db: Any) -> bool:
            change_ids.clear()
            return await _delete_project_with_sessions(
                db,
                project_id,
                expected_revision=expected_revision,
                sync_journal=self._sync_journal,
                change_ids=change_ids,
            )

        result = bool(await self.write_coordinator.run(write))
        await self._publish_sync_changes(change_ids)
        return result

    async def read_agents_md(self, project_id: str) -> dict[str, str | bool] | None:
        project = await self.get(project_id)
        if project is None:
            return None
        async with self._agents_md_lock:
            return await asyncio.to_thread(read_workspace_agents_md, project.work_root)

    async def write_agents_md(self, project_id: str, content: str) -> dict[str, str | bool] | None:
        project = await self.get(project_id)
        if project is None:
            return None
        # Preserve the previous read/write serialization even when filesystem
        # calls run in workers; cancellation cannot release an in-flight write.
        async with self._agents_md_lock:
            return await finish_on_cancel(
                asyncio.to_thread(write_workspace_agents_md, project.work_root, content),
                name="project-agents-md-write",
            )


def _default_project_name(work_root: Path) -> str:
    # Callers already hold a normalized absolute root. Do not repeat disk probing
    # inside the write transaction just to derive its display name.
    return work_root.name or work_root.anchor


def _normalize_project_name(name: str | None, *, required: bool = False) -> str | None:
    if name is None:
        if required:
            raise ValueError("Project name is required")
        return None
    normalized = str(name).strip()
    if not normalized:
        if required:
            raise ValueError("Project name is required")
        return None
    return normalized


def _record(project: CoreProject) -> CoreProjectRecord:
    return CoreProjectRecord(
        id=project.id,
        name=project.name,
        work_root=project.work_root,
        created_at=project.created_at,
        updated_at=project.updated_at,
        icon_key=validate_project_icon_key(
            getattr(project, "icon_key", DEFAULT_PROJECT_ICON_KEY) or DEFAULT_PROJECT_ICON_KEY
        ),
        color_key=validate_project_color_key(
            getattr(project, "color_key", DEFAULT_PROJECT_COLOR_KEY) or DEFAULT_PROJECT_COLOR_KEY
        ),
        workspace_id=str(getattr(project, "workspace_id", "") or ""),
        revision=max(1, int(getattr(project, "revision", 1) or 1)),
    )


async def _create_project_with_initial_session(
    db: Any,
    *,
    root: Path,
    normalized_root: str,
    name: str | None,
    icon_key: str,
    color_key: str,
    sync_journal: Any | None = None,
    change_ids: list[str] | None = None,
) -> tuple[CoreProjectRecord, SessionRecord, bool]:
    project = await db.scalar(select(CoreProject).where(CoreProject.work_root == normalized_root))
    created = project is None
    if project is not None and is_protagonist_project(project.id):
        raise ValueError("Sunday home is a fixed project")
    if project is None:
        project = CoreProject(
            id=uuid4().hex,
            workspace_id=str(getattr(sync_journal, "workspace_id", "") or ""),
            name=name or _default_project_name(root),
            work_root=normalized_root,
            icon_key=icon_key,
            color_key=color_key,
        )
        db.add(project)
        await db.flush()
        if sync_journal is not None:
            change = sync_journal.append(
                db,
                entity_type="project",
                operation="upsert",
                entity_id=project.id,
                revision=int(getattr(project, "revision", 1) or 1),
                entity=_project_entity(project),
            )
            if change_ids is not None:
                change_ids.append(change.change_id)

    sessions = await _project_sessions(db, project.work_root)
    if sessions:
        return _record(project), sessions[0], created

    session = await _create_project_session(
        db,
        project,
        title=project.name,
        sync_journal=sync_journal,
        change_ids=change_ids,
    )
    return _record(project), session, created


async def _create_project_session(
    db: Any,
    project: CoreProject,
    *,
    title: str,
    sync_journal: Any | None = None,
    change_ids: list[str] | None = None,
    session_id: str | None = None,
) -> SessionRecord:
    session = SessionRecord(
        id=session_id or uuid4().hex,
        member_id="core",
        title=title,
        status="idle",
        metadata=with_session_runtime_preferences({"work_root": project.work_root}),
    )
    state = session_snapshot(session)
    db.add(
            CoreThreadSnapshot(
                thread_id=session.id,
                snapshot_seq=0,
                revision=0,
                snapshot_json=state,
            updated_at=session.updated_at,
        )
    )
    if sync_journal is not None:
        change = sync_journal.append(
            db,
        entity_type="thread",
        operation="upsert",
        entity_id=session.id,
        thread_id=session.id,
        revision=int(state.get("revision") or 0),
        entity=_thread_entity(session, state, project.id),
        )
        if change_ids is not None:
            change_ids.append(change.change_id)
    await db.flush()
    return session


async def _delete_project_with_sessions(
    db: Any,
    project_id: str,
    *,
    expected_revision: int | None = None,
    sync_journal: Any | None = None,
    change_ids: list[str] | None = None,
) -> bool:
    if is_protagonist_project(project_id):
        raise ActiveProjectSessionsError("Sunday home cannot be deleted")
    project = await db.get(CoreProject, project_id)
    if project is None:
        return False
    current_project_revision = max(1, int(getattr(project, "revision", 1) or 1))
    if expected_revision is not None and int(expected_revision) != current_project_revision:
        raise ProjectRevisionConflictError(
            f"REVISION_CONFLICT: expected {int(expected_revision)}, current {current_project_revision}"
        )
    sessions = await _project_sessions(db, project.work_root)
    if any(session.status.lower() in {"running", "waiting", "interrupting"} for session in sessions):
        raise ActiveProjectSessionsError("Stop the active session before deleting the project")
    if sync_journal is not None:
        change = sync_journal.append(
            db,
        entity_type="project",
        operation="delete",
        entity_id=project.id,
        revision=int(getattr(project, "revision", 1) or 1) + 1,
        entity={"id": project.id, "deleted": True},
        )
        if change_ids is not None:
            change_ids.append(change.change_id)
        for session in sessions:
            change = sync_journal.append(
                db,
                entity_type="thread",
                operation="delete",
                entity_id=session.id,
                thread_id=session.id,
                revision=int((await _session_revision(db, session.id)) or 0) + 1,
                entity={"id": session.id, "deleted": True},
            )
            if change_ids is not None:
                change_ids.append(change.change_id)
    await delete_session_records(db, [session.id for session in sessions])
    await db.delete(project)
    return True


def _project_entity(project: CoreProject) -> dict[str, Any]:
    return {
        "id": project.id,
        "workspace_id": str(getattr(project, "workspace_id", "") or ""),
        "name": project.name,
        "path": project.work_root,
        "work_root": project.work_root,
        "icon_key": validate_project_icon_key(
            getattr(project, "icon_key", DEFAULT_PROJECT_ICON_KEY) or DEFAULT_PROJECT_ICON_KEY
        ),
        "color_key": validate_project_color_key(
            getattr(project, "color_key", DEFAULT_PROJECT_COLOR_KEY) or DEFAULT_PROJECT_COLOR_KEY
        ),
        "created_at": project.created_at.isoformat(),
        "updated_at": project.updated_at.isoformat(),
        "revision": max(1, int(getattr(project, "revision", 1) or 1)),
        "deleted": False,
    }


def _thread_entity(session: SessionRecord, state: dict[str, Any], project_id: str) -> dict[str, Any]:
    # user:“同步日志不存整份快照，只存版本/游标”+(会话正文按需拉取，
    # snapshot_required 标记告诉客户端该去取权威快照)。
    return {
        "id": session.id,
        "project_id": project_id,
        "title": session.title,
        "status": session.status,
        "created_at": session.created_at.isoformat(),
        "updated_at": session.updated_at.isoformat(),
        "metadata": dict(session.metadata),
        "revision": int(state.get("revision") or 0),
        "snapshot_required": True,
        "deleted": False,
    }


async def _project_sessions(
    db: Any,
    work_root: str,
    *,
    limit: int | None = None,
    offset: int = 0,
) -> list[SessionRecord]:
    """Sessions owned by one project.

    The project a session belongs to lives in its metadata (inside the snapshot
    JSON), and the snapshot JSON of a long session is tens of MB. Filtering in
    Python meant every project listing — including the sidebar refresh — loaded
    and parsed *every* session of *every* project before discarding most of
    them. SQLite's JSON extractor answers the same question without decoding
    anything in Python, so only the rows this project owns are materialized.

    ``limit``/``offset`` are optional: callers that page pass them, callers that
    need the whole project list (exists checks, first-session creation) do not.
    """
    stmt = _project_session_statement(work_root)
    if offset:
        stmt = stmt.offset(int(offset))
    if limit is not None:
        stmt = stmt.limit(max(1, int(limit)))
    rows = (await db.execute(stmt)).scalars().all()
    return [session_record_from_snapshot(row) for row in rows]


def _parse_project_dt(raw: Any, *, fallback: datetime | None = None) -> datetime:
    if isinstance(raw, datetime):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            return datetime.fromisoformat(raw.strip().replace(" ", "T"))
        except ValueError:
            pass
    return fallback or datetime.now()


def _project_session_statement(work_root: str):
    return (
        select(CoreThreadSnapshot)
        .where(
            func.json_extract(
                CoreThreadSnapshot.snapshot_json, "$.session.metadata.work_root"
            )
            == work_root
        )
        .order_by(
            case((CoreThreadSnapshot.workspace_session_order.is_(None), 1), else_=0),
            CoreThreadSnapshot.workspace_session_order.asc(),
            func.json_extract(CoreThreadSnapshot.snapshot_json, "$.session.created_at").asc(),
            CoreThreadSnapshot.thread_id.asc(),
        )
    )


async def _project_pinned_session_ids(
    db: Any,
    project: CoreProject,
    session_visible: Callable[[str, dict[str, Any]], bool],
) -> list[str]:
    rows = (await db.execute(
        select(CoreThreadSnapshot)
        .where(
            func.json_extract(CoreThreadSnapshot.snapshot_json, "$.session.metadata.work_root") == project.work_root,
            CoreThreadSnapshot.workspace_pin_order.is_not(None),
        )
        .order_by(CoreThreadSnapshot.workspace_pin_order.desc(), CoreThreadSnapshot.thread_id.asc())
    )).scalars().all()
    result = []
    for row in rows:
        session = session_record_from_snapshot(row)
        try:
            visible = bool(session_visible(session.id, session.metadata))
        except Exception:  # noqa: BLE001 — fail closed when plugin session visibility is unavailable
            visible = not bool(str(session.metadata.get("owner_plugin") or "").strip())
        if visible:
            result.append(session.id)
    return result


async def _project_session_count(db: Any, work_root: str) -> int:
    """How many sessions the project owns, without materializing any of them.

    The sidebar needs the number it has not loaded to say "还有 N 个会话"; a
    COUNT over the same extracted key costs one index-free scan of the small
    column read and no JSON decode in Python.
    """
    stmt = select(func.count()).select_from(CoreThreadSnapshot).where(
        func.json_extract(
            CoreThreadSnapshot.snapshot_json, "$.session.metadata.work_root"
        )
        == work_root
    )
    return int((await db.execute(stmt)).scalar_one() or 0)


async def _session_revision(db: Any, session_id: str) -> int:
    row = await db.get(CoreThreadSnapshot, session_id)
    if row is None:
        return 0
    value = getattr(row, "revision", None)
    if value is None:
        state = row.snapshot_json if isinstance(getattr(row, "snapshot_json", None), dict) else {}
        value = state.get("revision", 0)
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


__all__ = [
    "ActiveProjectSessionsError",
    "CoreProjectRecord",
    "CoreProjectStore",
    "ensure_workspace_root",
    "normalize_workspace_root",
    "read_workspace_agents_md",
    "workspace_name",
    "write_workspace_agents_md",
]
