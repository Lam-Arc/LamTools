"""Session resource adapter backed by the Core thread snapshot directory."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

from sqlalchemy import and_, delete, func, or_, select, text

from lamtools_core.plugin_system.session_visibility import PluginSessionVisibility, session_visibility_for_batch
from lamtools_core.runtime_owner import state_row_is_live
from lamtools_core.session import MessageRecord, SessionRecord

from .core_db import (
    CoreAppDb, CoreAppEvent, CoreAttachment, CoreArrangeJob, CoreArrangeOccurrence,
    CoreArtifact, CoreArtifactRevision,
    CoreCheckpoint, CoreCheckpointAttachmentRef, CoreCheckpointBlobRef, CoreCheckpointV2,
    CoreCheckpointV2Materialized,
    CoreCheckpointV2SessionMessages,
    CoreCheckpointV2SessionHistory,
    CoreGoal, CoreHandoffContext, CoreHistoryEntry, CoreRestoreOperation, CoreRuntimeSession,
    CoreProject, CoreThreadSnapshot, CoreThreadSnapshotArtifact, CoreThreadSnapshotItem,
    CoreThreadSnapshotTurn, CoreThreadOutline, CoreWorkspaceManifest,
)
from .persistence_host import RevisionConflictError
from .queue_state import effective_thread_status
from .rust_db import RustDbError
from .session_autotitle import is_default_title
from .session_architecture import PROTAGONIST_TITLE, is_protagonist_session, is_protagonist_project
from .snapshot_store import CoreAppSnapshotProjector, prune_orphan_turns, slim_registry_inline_images
from .runtime_permissions import (
    load_global_runtime_controls,
    merge_session_runtime_preferences,
    session_runtime_preferences,
    with_session_runtime_preferences,
)


def _translate_rust_session_error(
    exc: RustDbError, *, session_id: str, expected_revision: int | None
) -> None:
    if exc.code == "conflict":
        import json as _json

        try:
            info = _json.loads(str(exc))
        except ValueError:
            info = {}
        raise RevisionConflictError(
            thread_id=str(info.get("thread_id") or session_id),
            expected_revision=int(info.get("expected_revision") or (expected_revision or 0)),
            current_revision=int(info.get("current_revision") or 0),
        ) from exc
    if exc.code == "invalid":
        raise ValueError(str(exc)) from exc
    raise exc


class CoreDbSessionStore:
    def __init__(
        self,
        db_provider: Callable[[], CoreAppDb],
        *,
        session_visible: Callable[[str, dict[str, Any]], bool] | None = None,
        sync_publisher: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        fallback_work_root: Path | str | None = None,
    ) -> None:
        self._db_provider = db_provider
        self._default_visibility = session_visible is None
        self._owner_projection_visibility = self._default_visibility or type(session_visible) is PluginSessionVisibility
        self._session_visible = session_visible or (lambda _session_id, _metadata: True)
        self._sync_journal: Any = None
        self._sync_publisher = sync_publisher
        self._runtime_preferences_by_session: dict[str, dict[str, Any]] = {}
        self._fallback_work_root = (
            str(Path(fallback_work_root).expanduser().resolve())
            if fallback_work_root is not None
            else ""
        )

    def set_sync_journal(self, sync_journal: Any) -> None:
        self._sync_journal = sync_journal

    def set_sync_publisher(self, publisher: Callable[[dict[str, Any]], Awaitable[None]] | None) -> None:
        self._sync_publisher = publisher

    def runtime_preferences(self, session_id: str) -> dict[str, Any] | None:
        """Return the latest cached session permission state synchronously.

        Running toolboxes use this read path before each tool decision.  The
        cache is refreshed by every session-store read/write, while the
        durable session metadata remains the source of truth.
        """
        value = self._runtime_preferences_by_session.get(session_id)
        return dict(value) if value is not None else None

    def _remember_runtime_preferences(self, session: SessionRecord) -> None:
        self._runtime_preferences_by_session[session.id] = session_runtime_preferences(
            session.metadata, global_controls={"permission_preset": "ask"}
        )

    async def _publish_sync_changes(self, change_ids: list[str]) -> None:
        # user:“错误发生在宿主自己的写入/同步路径上”+(通知失败不能覆盖已经提交的会话写入结果)。
        from .sync_notifications import publish_committed_changes
        await publish_committed_changes(self._sync_journal, self._sync_publisher, change_ids)

    async def _after_session_save(self, db, session: SessionRecord, change_ids: list[str]) -> None:
        # Both writers return only after commit. Invalidate snapshots in their
        # owner, then publish hints; failed delivery is not a failed write.
        db.snapshot_store.invalidate_metadata_cache(session.id)
        self._remember_runtime_preferences(session)
        await self._publish_sync_changes(change_ids)

    def _is_visible(self, session_id: str, metadata: dict[str, Any]) -> bool:
        try:
            return bool(self._session_visible(session_id, metadata))
        except Exception:  # noqa: BLE001 — unavailable plugin sessions stay isolated
            # A broken visibility resolver must not leak a plugin-owned
            # resource into the generic chat surface. Regular sessions remain
            # usable so a plugin discovery failure cannot hide Core itself.
            return not bool(str(metadata.get("owner_plugin") or "").strip())

    def _row_is_visible(self, row: CoreThreadSnapshot) -> bool:
        return self._is_visible(str(row.thread_id), _session_metadata(row.snapshot_json))

    async def create(self, session: SessionRecord) -> SessionRecord:
        # user:“做成真正的“主聊天助手””+(来源项目和只读权限在创建时绑定，切换主区项目不会串到辅助会话)。
        from .auxiliary_chat import bind_auxiliary_session
        await bind_auxiliary_session(self, session)
        if is_protagonist_session(session.id):
            raise ValueError("Sunday protagonist is created by Core")
        db = self._db_provider()
        if not self._is_visible(session.id, session.metadata):
            raise ValueError("Session owner plugin is disabled or unavailable")
        # Trusted plugin resources may explicitly own a global conversation.
        # Ordinary Agent sessions retain the existing fallback-project rule.
        project_independent = bool(session.metadata.get("owner_plugin")) and session.metadata.get("project_independent") is True
        if self._fallback_work_root and not project_independent:
            requested_root = str(session.metadata.get("work_root") or "").strip()
            project_exists = False
            if requested_root:
                async with db.session_factory() as connection:
                    project_id = await connection.scalar(
                        select(CoreProject.id).where(CoreProject.work_root == requested_root)
                    )
                    if project_id and is_protagonist_project(project_id):
                        raise ValueError("Sunday home has exactly one conversation")
                    project_exists = project_id is not None
            if not project_exists:
                await db.project_store.ensure_fallback_project(
                    self._fallback_work_root,
                    name="MyProject",
                )
                session.metadata = {**session.metadata, "work_root": self._fallback_work_root}
        session.metadata = with_session_runtime_preferences(session.metadata)

        change_ids: list[str] = []
        rust_db = getattr(db, "rust_db", None)
        if rust_db is not None and rust_db.is_active:
            try:
                res = await rust_db.call(
                    "session_create",
                    {
                        "session_id": session.id,
                        "member_id": session.member_id,
                        "title": session.title,
                        "status": session.status,
                        "metadata": dict(session.metadata),
                        "created_at_iso": session.created_at.isoformat(),
                        "updated_at_str": session.updated_at.strftime("%Y-%m-%d %H:%M:%S.%f"),
                        "now_str": datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f"),
                        "emit_sync": self._sync_journal is not None,
                        "workspace_id": str(getattr(self._sync_journal, "workspace_id", "") or "")
                        if self._sync_journal is not None
                        else "",
                    },
                )
            except RustDbError as exc:
                if exc.code == "invalid":
                    raise ValueError(str(exc)) from exc
                raise
            change_ids = list((res or {}).get("change_ids") or [])
            await self._after_session_save(db, session, change_ids)
            return session

        async def write(connection):
            change_ids.clear()
            if await connection.get(CoreThreadSnapshot, session.id) is not None:
                raise ValueError(f"Session '{session.id}' already exists")
            state = session_snapshot(session, projector=db.snapshot_store.projector)
            connection.add(
                CoreThreadSnapshot(
                    thread_id=session.id,
                    snapshot_seq=0,
                    snapshot_json=state,
                    updated_at=session.updated_at,
                )
            )
            if self._sync_journal is not None:
                change = self._sync_journal.append(
                    connection,
                    entity_type="thread",
                    operation="upsert",
                    entity_id=session.id,
                    thread_id=session.id,
                    revision=int(state.get("revision") or 0),
                    entity=_thread_entity(session, state),
                )
                change_ids.append(change.change_id)
            await connection.flush()

        await db.persistence.write(write)
        await self._after_session_save(db, session, change_ids)
        return session

    async def exists(self, session_id: str) -> bool:
        """Whether this session is reachable, without materializing it.

        Every thread RPC starts with an existence check, and ``get`` answers it
        by loading the row's whole ``snapshot_json`` (24MB / 120k events on the
        longest test thread) and running the read-time turn repair — measured
        at ~320ms per call, dwarfing the page read it guards.

        Only the built-in resolver is known to use the owner field plus the
        thread id. A caller-provided rule gets the complete, read-only record.
        """
        if not self._owner_projection_visibility:
            return (await self.get_readonly(session_id)) is not None
        db = self._db_provider()
        rust_db = getattr(db, "rust_db", None)
        if rust_db is not None and rust_db.is_active:
            meta = await rust_db.call("session_exists_meta", {"thread_id": session_id})
            if not meta or not meta.get("exists"):
                return False
            return self._is_visible(session_id, {"owner_plugin": str(meta.get("owner_plugin") or "")})
        model = CoreThreadSnapshot
        async with db.session_factory() as connection:
            result = await connection.execute(
                select(
                    func.json_extract(
                        model.snapshot_json, "$.session.metadata.owner_plugin"
                    )
                ).where(model.thread_id == session_id)
            )
            row = result.first()
        if row is None:
            return False
        return self._is_visible(session_id, {"owner_plugin": str(row[0] or "")})

    async def get(self, session_id: str) -> SessionRecord | None:
        record = await self.get_readonly(session_id)
        if record is None:
            return None
        # Future legacy imports remain readable until explicit maintenance;
        # settings changes must not silently alter their established base.
        if "runtime_preferences" not in record.metadata:
            record.metadata = with_session_runtime_preferences(record.metadata, global_controls={"permission_preset": "ask"})
        self._remember_runtime_preferences(record)
        return record

    async def get_readonly(self, session_id: str) -> SessionRecord | None:
        result = await self.get_readonly_revision(session_id)
        return result[0] if result is not None else None

    async def get_readonly_revision(self, session_id: str) -> tuple[SessionRecord, int] | None:
        # user:“宿主能力补齐和接口完善与文档更新”+(插件只读查询沿用会话可见性，不补写旧权限偏好，不刷新运行权限缓存)。
        # user:“继续，把 2 阶段都做完”+(元数据和修订必须来自同一行读取，禁止拿旧元数据配新修订覆盖并发修改)。
        db = self._db_provider()
        async with db.session_factory() as connection:
            row = await connection.get(CoreThreadSnapshot, session_id)
            if row is None:
                return None
            if not self._row_is_visible(row):
                return None
            record = session_record_from_snapshot(row)
            revision = _snapshot_revision(row)
        return record, revision

    async def scan_readonly(self, *, after_id: str = "", scan_limit: int = 1000):
        # user:“继续，把 2 阶段都做完”+(分页查询限制数据库扫描，隐藏行只供宿主推进内部游标，不能公开元数据或触发旧数据写回)。
        if type(scan_limit) is not int or not 1 <= scan_limit <= 1000:
            raise ValueError("scan_limit must be within [1, 1000]")
        db = self._db_provider()
        async with db.session_factory() as connection:
            rows = (await connection.execute(select(CoreThreadSnapshot)
                .where(CoreThreadSnapshot.thread_id > after_id)
                .order_by(CoreThreadSnapshot.thread_id).limit(scan_limit + 1))).scalars().all()
            result = [(str(row.thread_id), session_record_from_snapshot(row) if self._row_is_visible(row) else None)
                      for row in rows[:scan_limit]]
        return result, len(rows) > scan_limit

    async def list(self, member_id: str | None = None) -> list[SessionRecord]:
        # user:“优化”+(一次会话列表刷新共用同一份插件可见性判断)。
        is_visible = session_visibility_for_batch(self._session_visible)
        db = self._db_provider()
        rust_db = getattr(db, "rust_db", None)
        if rust_db is not None and rust_db.is_active:
            # user:“加载/切换/多会话多 agent 同时读写”+(会话列表仅从 Rust 缓存读取轻量摘要，避免把整库 snapshot_json 拖进 Python)。
            summaries = await rust_db.call("list_session_summaries")
            records = []
            for item in summaries:
                tid = str(item.get("id") or "")
                meta = dict(item.get("metadata") or {})
                if not is_visible(tid, meta):
                    continue
                updated_at = _datetime(item.get("updated_at"), fallback=datetime.now())
                created_at = _datetime(item.get("created_at"), fallback=updated_at)
                records.append(
                    SessionRecord(
                        id=tid,
                        member_id=str(item.get("member_id") or "core"),
                        title=str(item.get("title") or tid),
                        status=str(item.get("status") or "idle"),
                        metadata=meta,
                        created_at=created_at,
                        updated_at=updated_at,
                    )
                )
        else:
            async with db.session_factory() as connection:
                rows = (
                    await connection.execute(
                        select(CoreThreadSnapshot).order_by(CoreThreadSnapshot.updated_at.desc())
                    )
                ).scalars().all()
            records = [
                session_record_from_snapshot(row)
                for row in rows
                if is_visible(str(row.thread_id), _session_metadata(row.snapshot_json))
            ]
        for record in records:
            if "runtime_preferences" not in record.metadata:
                record.metadata = with_session_runtime_preferences(record.metadata, global_controls={"permission_preset": "ask"})
            self._remember_runtime_preferences(record)
        return [record for record in records if member_id is None or record.member_id == member_id]


    async def list_completion_ids(self, session_ids: list[str]) -> dict[str, str]:
        """Stable display-only identity; session edits are not completions."""
        if not session_ids:
            return {}
        db = self._db_provider()
        turn = CoreThreadSnapshotTurn
        thread = CoreThreadSnapshot
        latest = (
            select(turn.turn_id)
            # Fixed literals deliberately match the partial index predicate;
            # SQLite cannot infer it from bound status parameters.
            .where(
                turn.thread_id == thread.thread_id,
                text("core_thread_snapshot_turns.status IN ('completed', 'done')"),
            )
            .order_by(turn.seq.desc(), turn.turn_id.desc())
            .limit(1)
            .correlate(thread)
            .scalar_subquery()
        )
        result: dict[str, str] = {}
        async with db.session_factory() as connection:
            for start in range(0, len(session_ids), 400):
                ids = session_ids[start : start + 400]
                rows = (await connection.execute(
                    select(thread.thread_id, latest).where(thread.thread_id.in_(ids))
                )).all()
                for thread_id, turn_id in rows:
                    if turn_id:
                        result[thread_id] = turn_id
                # Older databases keep their terminal turns inline rather than
                # in the indexed projection. Read only those legacy turn fields.
                legacy = [thread_id for thread_id, turn_id in rows if not turn_id]
                if not legacy:
                    continue
                inline = (await connection.execute(
                    select(
                        thread.thread_id,
                        func.json_extract(thread.snapshot_json, "$.turns"),
                        func.json_extract(thread.snapshot_json, "$.core.turns"),
                    ).where(thread.thread_id.in_(legacy))
                )).all()
                for thread_id, app, core in inline:
                    best = _last_inline_completed_turn(app, core)
                    if best:
                        result[thread_id] = best
        return result


    async def migrate_legacy_metadata(self) -> int:
        """Explicit startup repair, never invoked by a history or list read."""
        db = self._db_provider()
        global_controls = load_global_runtime_controls(default_preset="ask")
        is_visible = session_visibility_for_batch(self._session_visible)
        model = CoreThreadSnapshot
        root = func.coalesce(func.json_extract(model.snapshot_json, "$.session.metadata.work_root"), "")
        parent = func.coalesce(func.json_extract(model.snapshot_json, "$.session.metadata.forked_from_session_id"), "")
        prefs_absent = func.json_type(model.snapshot_json, "$.session.metadata.runtime_preferences").is_(None)
        needs_inheritance = (root == "") & (parent != "")

        async def write(connection):
            migrated_ids: list[str] = []
            change_ids: list[str] = []
            orphan = (await connection.execute(
                select(model.thread_id).where(needs_inheritance).limit(1)
            )).first()
            inherited: dict[str, SessionRecord] = {}
            if orphan is not None:
                # Compute names/ancestry from metadata only, under the same
                # serialized transaction as the writes. Do not hydrate histories.
                records = []
                for tid, title, metadata_json, updated in (await connection.execute(
                    select(
                        model.thread_id,
                        func.json_extract(model.snapshot_json, "$.session.title"),
                        func.json_extract(model.snapshot_json, "$.session.metadata"),
                        model.updated_at,
                    ).order_by(model.thread_id)
                )):
                    try:
                        value = json.loads(metadata_json) if isinstance(metadata_json, str) else metadata_json
                    except ValueError:
                        value = None
                    metadata = value if isinstance(value, dict) else {}
                    if is_visible(tid, metadata):
                        records.append(SessionRecord(
                            id=tid, member_id="core", title=str(title or tid), status="idle",
                            metadata=metadata, updated_at=updated,
                        ))
                inherited = {record.id: record for record in _inherit_legacy_fork_project_metadata(records)}

            after = ""
            while True:
                ids = list((await connection.execute(
                    select(model.thread_id)
                    .where(model.thread_id > after, prefs_absent | needs_inheritance)
                    .order_by(model.thread_id).limit(128)
                )).scalars())
                if not ids:
                    break
                after = ids[-1]
                for tid in ids:
                    row = await connection.get(model, tid)
                    if row is None:
                        continue
                    state = dict(row.snapshot_json or {})
                    metadata = _session_metadata(state)
                    if not is_visible(tid, metadata):
                        continue
                    known_parent = inherited.get(tid)
                    if "runtime_preferences" in metadata and known_parent is None:
                        continue
                    runtime = await connection.get(CoreRuntimeSession, tid)
                    if state_row_is_live(getattr(runtime, "runtime_state_json", None)):
                        continue
                    record = session_record_from_snapshot(row)
                    if known_parent is not None:
                        for key in ("work_root", "project_id", "fork_title_base"):
                            if key in known_parent.metadata:
                                metadata[key] = known_parent.metadata[key]
                        record.title = known_parent.title
                    if "runtime_preferences" not in metadata:
                        metadata = with_session_runtime_preferences(metadata, global_controls=global_controls)
                    record.metadata = metadata
                    # Metadata correction is a real, synchronized revision,
                    # not conversation activity: leave row.updated_at untouched.
                    revision = _snapshot_revision(row) + 1
                    session_state = dict(state.get("session") or {})
                    session_state.update(title=record.title, metadata=metadata)
                    state.update(session=session_state, revision=revision)
                    row.snapshot_json = slim_registry_inline_images(state)
                    row.revision = revision
                    migrated_ids.append(tid)
                    if self._sync_journal is not None:
                        change = self._sync_journal.append(
                            connection, entity_type="thread", operation="upsert", entity_id=tid,
                            thread_id=tid, revision=revision, entity=_thread_entity(record, state),
                        )
                        change_ids.append(change.change_id)
                await connection.flush()
            return migrated_ids, change_ids

        migrated_ids, change_ids = await db.persistence.write(write)
        for thread_id in migrated_ids:
            db.snapshot_store.invalidate_metadata_cache(thread_id)
        await self._publish_sync_changes(change_ids)
        return len(migrated_ids)

    async def update(self, session: SessionRecord, *, expected_revision: int | None = None) -> SessionRecord:
        db = self._db_provider()
        if not self._is_visible(session.id, session.metadata):
            raise KeyError(session.id)
        if is_protagonist_session(session.id):
            existing = await self.get_readonly(session.id)
            if existing is None:
                raise KeyError(session.id)
            session.title = PROTAGONIST_TITLE
            session.metadata = {**session.metadata, "work_root": existing.metadata["work_root"]}
        session.updated_at = datetime.now()

        change_ids: list[str] = []
        rust_db = getattr(db, "rust_db", None)
        if rust_db is not None and rust_db.is_active and self._default_visibility:
            try:
                res = await rust_db.call(
                    "session_update",
                    {
                        "session_id": session.id,
                        "member_id": session.member_id,
                        "title": session.title,
                        "status": session.status,
                        "metadata": dict(session.metadata),
                        "created_at_iso": session.created_at.isoformat(),
                        "expected_revision": expected_revision,
                        "now_str": session.updated_at.strftime("%Y-%m-%d %H:%M:%S.%f"),
                        "emit_sync": self._sync_journal is not None,
                        "workspace_id": str(getattr(self._sync_journal, "workspace_id", "") or "")
                        if self._sync_journal is not None
                        else "",
                    },
                )
            except RustDbError as exc:
                _translate_rust_session_error(
                    exc, session_id=session.id, expected_revision=expected_revision
                )
            if not (res or {}).get("found"):
                raise KeyError(session.id)
            if isinstance(res.get("metadata"), dict):
                session.metadata = dict(res["metadata"])
            await self._after_session_save(db, session, list((res or {}).get("change_ids") or []))
            return session

        async def write(connection):
            change_ids.clear()
            row = await connection.get(CoreThreadSnapshot, session.id)
            if row is None:
                raise KeyError(session.id)
            if not self._row_is_visible(row):
                raise KeyError(session.id)
            existing = session_record_from_snapshot(row)
            current_revision = _snapshot_revision(row)
            await db.persistence.assert_revision(connection, session.id, expected_revision)
            session.metadata = _canonicalize_project_metadata(existing.metadata, session.metadata)
            session.metadata = merge_session_runtime_preferences(existing.metadata, session.metadata)
            state = dict(row.snapshot_json or {})
            state.update(_session_state(session, messages=state.get("messages")))
            state["revision"] = current_revision + 1
            state = slim_registry_inline_images(state)
            row.snapshot_json = state
            if hasattr(row, "revision"):
                row.revision = current_revision + 1
            row.updated_at = session.updated_at
            if self._sync_journal is not None:
                change = self._sync_journal.append(
                    connection,
                    entity_type="thread",
                    operation="upsert",
                    entity_id=session.id,
                    thread_id=session.id,
                    revision=current_revision + 1,
                    entity=_thread_entity(session, state),
                )
                change_ids.append(change.change_id)
            await connection.flush()

        await db.persistence.write(write)
        await self._after_session_save(db, session, change_ids)
        return session

    async def patch(
        self,
        session_id: str,
        *,
        title: str | None = None,
        status: str | None = None,
        metadata: dict | None = None,
        only_if_title_default: bool = False,
        expected_revision: int | None = None,
    ) -> SessionRecord | None:
        if is_protagonist_session(session_id):
            if title is not None and title != PROTAGONIST_TITLE:
                raise ValueError("Sunday protagonist has a fixed title")
            if metadata is not None and "work_root" in metadata:
                existing = await self.get_readonly(session_id)
                if existing and metadata["work_root"] != existing.metadata.get("work_root"):
                    raise ValueError("Sunday protagonist has a fixed workspace")
        db = self._db_provider()
        change_ids: list[str] = []
        rust_db = getattr(db, "rust_db", None)
        if rust_db is not None and rust_db.is_active and self._default_visibility:
            now_dt = datetime.now()
            try:
                res = await rust_db.call(
                    "session_patch",
                    {
                        "session_id": session_id,
                        "title": title,
                        "status": status,
                        "metadata": dict(metadata) if metadata is not None else None,
                        "only_if_title_default": bool(only_if_title_default),
                        "expected_revision": expected_revision,
                        "now_str": now_dt.strftime("%Y-%m-%d %H:%M:%S.%f"),
                        "emit_sync": self._sync_journal is not None,
                        "workspace_id": str(getattr(self._sync_journal, "workspace_id", "") or "")
                        if self._sync_journal is not None
                        else "",
                    },
                )
            except RustDbError as exc:
                _translate_rust_session_error(
                    exc, session_id=session_id, expected_revision=expected_revision
                )
            if not (res or {}).get("updated") or not isinstance((res or {}).get("record"), dict):
                await self._publish_sync_changes(list((res or {}).get("change_ids") or []))
                return None
            rec = res["record"]
            patched = SessionRecord(
                id=str(rec.get("id") or session_id),
                member_id=str(rec.get("member_id") or "core"),
                title=str(rec.get("title") or session_id),
                status=str(rec.get("status") or "idle"),
                metadata=dict(rec.get("metadata") or {}),
                created_at=_datetime(rec.get("created_at"), fallback=now_dt),
                updated_at=_datetime(rec.get("updated_at"), fallback=now_dt),
            )
            await self._after_session_save(db, patched, list((res or {}).get("change_ids") or []))
            return patched

        async def write(connection):
            change_ids.clear()
            row = await connection.get(CoreThreadSnapshot, session_id)
            if row is None:
                return None
            if not self._row_is_visible(row):
                return None
            record = session_record_from_snapshot(row)
            current_revision = _snapshot_revision(row)
            if (
                only_if_title_default
                and title is not None
                and not is_default_title(record.title, session_id=session_id)
            ):
                # The title was set (e.g. renamed manually) since the caller's
                # earlier guard check — skip the write instead of clobbering it.
                # Returning None is indistinguishable from a missing row, which
                # is exactly what callers need: nothing was updated.
                return None
            await db.persistence.assert_revision(connection, session_id, expected_revision)
            if title is not None:
                record.title = title
            if status is not None:
                record.status = status
            if metadata is not None:
                requested_metadata = _canonicalize_project_metadata(record.metadata, metadata)
                record.metadata = merge_session_runtime_preferences(record.metadata, requested_metadata)
            record.updated_at = datetime.now()
            state = dict(row.snapshot_json or {})
            state.update(_session_state(record, messages=state.get("messages")))
            state["revision"] = current_revision + 1
            state = slim_registry_inline_images(state)
            row.snapshot_json = state
            if hasattr(row, "revision"):
                row.revision = current_revision + 1
            row.updated_at = record.updated_at
            if self._sync_journal is not None:
                change = self._sync_journal.append(
                    connection,
                    entity_type="thread",
                    operation="upsert",
                    entity_id=session_id,
                    thread_id=session_id,
                    revision=current_revision + 1,
                    entity=_thread_entity(record, state),
                )
                change_ids.append(change.change_id)
            await connection.flush()
            return record

        result = await db.persistence.write(write)
        if result is not None:
            await self._after_session_save(db, result, change_ids)
        else:
            await self._publish_sync_changes(change_ids)
        return result

    async def delete(self, session_id: str, *, expected_revision: int | None = None) -> bool:
        if is_protagonist_session(session_id):
            return False
        db = self._db_provider()
        change_ids: list[str] = []
        rust_db = getattr(db, "rust_db", None)
        if rust_db is not None and rust_db.is_active and self._default_visibility:
            try:
                res = await rust_db.call(
                    "session_delete",
                    {
                        "session_id": session_id,
                        "expected_revision": expected_revision,
                        "now_str": datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f"),
                        "emit_sync": self._sync_journal is not None,
                        "workspace_id": str(getattr(self._sync_journal, "workspace_id", "") or "")
                        if self._sync_journal is not None
                        else "",
                    },
                )
            except RustDbError as exc:
                _translate_rust_session_error(
                    exc, session_id=session_id, expected_revision=expected_revision
                )
            deleted = bool((res or {}).get("deleted"))
            if deleted:
                # Old Rust binaries may still return unlink_paths. They are
                # not ownership receipts; never delete from a session result.
                for oid in (res or {}).get("owned_ids") or [session_id]:
                    db.snapshot_store.invalidate_metadata_cache(oid)
                self._runtime_preferences_by_session.pop(session_id, None)
            await self._publish_sync_changes(list((res or {}).get("change_ids") or []))
            return deleted

        async def write(connection):
            change_ids.clear()
            row = await connection.get(CoreThreadSnapshot, session_id)
            if row is None:
                return False
            if not self._row_is_visible(row):
                return False
            current_revision = _snapshot_revision(row)
            await db.persistence.assert_revision(connection, session_id, expected_revision)
            if self._sync_journal is not None:
                change = self._sync_journal.append(
                    connection,
                    entity_type="thread",
                    operation="delete",
                    entity_id=session_id,
                    thread_id=session_id,
                    revision=current_revision + 1,
                    entity={"id": session_id, "deleted": True},
                )
                change_ids.append(change.change_id)
            await delete_session_records(connection, [session_id])
            return True

        result = bool(await db.persistence.write(write))
        if result:
            if getattr(db, "rust_db", None) is not None:
                db.rust_db.invalidate_thread(session_id)
            self._runtime_preferences_by_session.pop(session_id, None)
        await self._publish_sync_changes(change_ids)
        return result

    async def add_message(self, message: MessageRecord, *, expected_revision: int | None = None) -> MessageRecord:
        db = self._db_provider()
        change_ids: list[str] = []

        async def write(connection):
            change_ids.clear()
            row = await connection.get(CoreThreadSnapshot, message.session_id)
            if row is None:
                raise KeyError(message.session_id)
            if not self._row_is_visible(row):
                raise KeyError(message.session_id)
            current_revision = _snapshot_revision(row)
            await db.persistence.assert_revision(connection, message.session_id, expected_revision)
            state = dict(row.snapshot_json or {})
            messages = list(state.get("messages") or [])
            messages.append(message.to_dict())
            state["messages"] = messages
            state["revision"] = current_revision + 1
            state = slim_registry_inline_images(state)
            row.snapshot_json = state
            if hasattr(row, "revision"):
                row.revision = current_revision + 1
            row.updated_at = datetime.now()
            if self._sync_journal is not None:
                change = self._sync_journal.append(
                    connection,
                    entity_type="message",
                    operation="upsert",
                    entity_id=message.id,
                    thread_id=message.session_id,
                    entity={
                        "id": message.id,
                        "thread_id": message.session_id,
                        "seq": int(message.metadata.get("history_seq") or 0),
                        "message": message.to_dict(),
                        "deleted": False,
                    },
                    revision=current_revision + 1,
                )
                change_ids.append(change.change_id)
            await connection.flush()

        await db.persistence.write(write)
        await self._publish_sync_changes(change_ids)
        return message

    async def list_messages(self, session_id: str) -> list[MessageRecord]:
        db = self._db_provider()
        async with db.session_factory() as connection:
            row = await connection.get(CoreThreadSnapshot, session_id)
        if row is None:
            return []
        if not self._row_is_visible(row):
            return []
        raw_messages = (row.snapshot_json or {}).get("messages") or []
        records = [_message_from_dict(item) for item in raw_messages if isinstance(item, dict)]
        return sorted(records, key=lambda item: item.created_at)


def _session_state(session: SessionRecord, *, messages=None) -> dict:
    state = {
        "thread_id": session.id,
        "status": session.status,
        "session": {
            "member_id": session.member_id,
            "title": session.title,
            "metadata": session.metadata,
            "created_at": session.created_at.isoformat(),
        },
    }
    if messages is not None:
        state["messages"] = messages
    return state


def _thread_entity(session: SessionRecord, state: dict[str, Any]) -> dict[str, Any]:
    # user:“同步日志不存整份快照，只存版本/游标”+(会话正文按需通过
    # thread.resume / thread.history 拉取；客户端只用 revision 推进 CAS，
    # snapshot_required 告诉它需要时去取一份权威快照)。
    return {
        "id": session.id,
        "title": session.title,
        "status": session.status,
        "created_at": session.created_at.isoformat(),
        "updated_at": session.updated_at.isoformat(),
        "metadata": dict(session.metadata),
        "project_id": session.metadata.get("project_id"),
        "revision": int(state.get("revision") or 0),
        "snapshot_required": True,
        "deleted": False,
    }


def _session_metadata(snapshot: object) -> dict[str, Any]:
    """Extract metadata without materializing the session resource.

    Plugin-owned sessions must be gated before runtime-preference migration or
    any other normal session hydration is attempted.
    """
    state = snapshot if isinstance(snapshot, dict) else {}
    session = state.get("session") if isinstance(state.get("session"), dict) else {}
    metadata = session.get("metadata") if isinstance(session.get("metadata"), dict) else {}
    return dict(metadata)


def _inherit_legacy_fork_project_metadata(records: list[SessionRecord]) -> list[SessionRecord]:
    """Resolve ownership and default titles for pre-inheritance forks."""
    records_by_id = {record.id: record for record in records}
    repaired: list[SessionRecord] = []
    unresolved = [
        record for record in records
        if not str(record.metadata.get("work_root") or "")
        and str(record.metadata.get("forked_from_session_id") or "")
        and not (record.metadata.get("owner_plugin") and record.metadata.get("project_independent") is True)
    ]
    for _ in range(len(unresolved)):
        changed = False
        for record in list(unresolved):
            parent_id = str(record.metadata.get("forked_from_session_id") or "")
            parent = records_by_id.get(parent_id)
            work_root = str(parent.metadata.get("work_root") or "") if parent else ""
            if not work_root:
                continue
            record.metadata = {**record.metadata, "work_root": work_root}
            project_id = parent.metadata.get("project_id") if parent else None
            if project_id:
                record.metadata["project_id"] = project_id
            legacy_titles = {f"{parent_id} fork", f"{parent.title} fork"}
            if record.title in legacy_titles:
                base = str(parent.metadata.get("fork_title_base") or parent.title).strip()
                used_numbers: set[int] = set()
                prefix = f"{base}（"
                for candidate in records:
                    candidate_root = str(candidate.metadata.get("work_root") or "")
                    candidate_title = str(candidate.title or "")
                    if candidate_root != work_root or not candidate_title.startswith(prefix):
                        continue
                    suffix = candidate_title[len(prefix):]
                    if suffix.endswith("）") and suffix[:-1].isdigit():
                        used_numbers.add(int(suffix[:-1]))
                record.title = f"{base}（{max(used_numbers, default=0) + 1}）"
                record.metadata["fork_title_base"] = base
            repaired.append(record)
            unresolved.remove(record)
            changed = True
        if not changed:
            break
    return repaired


def _canonicalize_project_metadata(existing: dict, requested: dict) -> dict:
    work_root = existing.get("work_root")
    if not isinstance(work_root, str) or not work_root:
        if "work_root" in requested:
            raise ValueError("Use the project session endpoint for project-owned sessions")
        return dict(requested)
    metadata = dict(requested)
    metadata["work_root"] = str(work_root)
    return metadata


def session_snapshot(
    session: SessionRecord,
    *,
    projector: CoreAppSnapshotProjector | None = None,
) -> dict:
    session.metadata = with_session_runtime_preferences(session.metadata)
    state = (projector or CoreAppSnapshotProjector()).empty(session.id)
    state.update(_session_state(session))
    state.setdefault("revision", 0)
    return state


async def delete_session_records(connection, session_ids: list[str]) -> None:
    if not session_ids:
        return
    # Session ids own their sub-agent descendants as well.  This keeps the
    # deletion operation closed over the session family even though the legacy
    # schema has no foreign keys.
    root_ids = {str(item) for item in session_ids if str(item)}
    owned_ids = set(root_ids)
    # Older runs can leave history/snapshot rows after their runtime row has
    # already disappeared.  Discover the complete family from every table
    # carrying a session id so deletion is closed even without runtime rows.
    family_columns = (
        CoreRuntimeSession.thread_id,
        CoreAppEvent.thread_id,
        CoreHistoryEntry.thread_id,
        CoreThreadSnapshotItem.thread_id,
        CoreThreadSnapshotArtifact.thread_id,
        CoreThreadSnapshotTurn.thread_id,
        CoreThreadOutline.thread_id,
        CoreThreadSnapshot.thread_id,
        CoreAttachment.session_id,
        CoreGoal.thread_id,
        CoreHandoffContext.thread_id,
    )
    # IDs use binary SQLite collation. [root + ":sub:", root + ":sub;")
    # is exactly the descendant prefix range, including nested children,
    # without LIKE wildcards or case folding. Root IDs are already owned.
    # Bound OR expression size for project deletions with many sessions.
    roots = sorted(root_ids)
    for column in family_columns:
        for offset in range(0, len(roots), 100):
            ranges = [
                and_(column >= root + ":sub:", column < root + ":sub;")
                for root in roots[offset:offset + 100]
            ]
            result = await connection.scalars(select(column).distinct().where(or_(*ranges)))
            owned_ids.update(result.all())
    # 资料库可能还引用着某些附件（用户把这些上传归入了资料库）：删会话是删
    # 对话，不该带走已经入册的东西——被在册条目引用的附件行与文件都留下。
    referenced_attachment_ids = {
        str(value)[len("attachment://"):]
        for (value,) in (await connection.execute(
            select(CoreArtifact.path).where(
                CoreArtifact.deleted.is_(False),
                CoreArtifact.path.like("attachment://%"),
            )
        )).all()
        if value
    }
    attachment_ids = [
        str(value) for value in (await connection.scalars(
            select(CoreAttachment.id).where(CoreAttachment.session_id.in_(owned_ids))
        )).all() if str(value) not in referenced_attachment_ids
    ]
    await connection.execute(delete(CoreAppEvent).where(CoreAppEvent.thread_id.in_(owned_ids)))
    await connection.execute(delete(CoreHistoryEntry).where(CoreHistoryEntry.thread_id.in_(owned_ids)))
    await connection.execute(delete(CoreHandoffContext).where(CoreHandoffContext.thread_id.in_(owned_ids)))
    await connection.execute(delete(CoreRuntimeSession).where(CoreRuntimeSession.thread_id.in_(owned_ids)))
    await connection.execute(delete(CoreThreadSnapshotItem).where(CoreThreadSnapshotItem.thread_id.in_(owned_ids)))
    await connection.execute(delete(CoreThreadSnapshotArtifact).where(CoreThreadSnapshotArtifact.thread_id.in_(owned_ids)))
    await connection.execute(delete(CoreThreadSnapshotTurn).where(CoreThreadSnapshotTurn.thread_id.in_(owned_ids)))
    await connection.execute(delete(CoreThreadOutline).where(CoreThreadOutline.thread_id.in_(owned_ids)))
    await connection.execute(delete(CoreThreadSnapshot).where(CoreThreadSnapshot.thread_id.in_(owned_ids)))
    checkpoint_ids = select(CoreCheckpoint.id).where(CoreCheckpoint.root_session_id.in_(owned_ids))
    await connection.execute(delete(CoreCheckpointAttachmentRef).where(CoreCheckpointAttachmentRef.checkpoint_id.in_(checkpoint_ids)))
    await connection.execute(delete(CoreCheckpointBlobRef).where(CoreCheckpointBlobRef.checkpoint_id.in_(checkpoint_ids)))
    await connection.execute(delete(CoreCheckpointV2SessionMessages).where(
        CoreCheckpointV2SessionMessages.checkpoint_id.in_(checkpoint_ids)
    ))
    await connection.execute(delete(CoreCheckpointV2SessionHistory).where(
        CoreCheckpointV2SessionHistory.checkpoint_id.in_(checkpoint_ids)
    ))
    await connection.execute(delete(CoreCheckpointV2Materialized).where(
        CoreCheckpointV2Materialized.checkpoint_id.in_(checkpoint_ids)
    ))
    await connection.execute(delete(CoreCheckpointV2).where(CoreCheckpointV2.root_session_id.in_(owned_ids)))
    await connection.execute(delete(CoreCheckpoint).where(CoreCheckpoint.root_session_id.in_(owned_ids)))
    await connection.execute(delete(CoreRestoreOperation).where(CoreRestoreOperation.root_session_id.in_(owned_ids)))
    if attachment_ids:
        await connection.execute(delete(CoreAttachment).where(CoreAttachment.id.in_(attachment_ids)))
    await connection.execute(delete(CoreGoal).where(CoreGoal.thread_id.in_(owned_ids)))
    await connection.execute(delete(CoreArrangeOccurrence).where(CoreArrangeOccurrence.job_id.in_(select(CoreArrangeJob.id).where(CoreArrangeJob.thread_id.in_(owned_ids)))))
    await connection.execute(delete(CoreArrangeJob).where(CoreArrangeJob.thread_id.in_(owned_ids)))
    # Managed blobs may be shared by different attachment IDs, and reference
    # records may point at user-owned files. This transaction deletes rows only.


def _last_inline_completed_turn(*sources: object) -> str:
    candidates: list[tuple[int, str]] = []
    for value in sources:
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                continue
        if not isinstance(value, dict):
            continue
        for turn_id, turn in value.items():
            if not turn_id or not isinstance(turn, dict) or turn.get("status") not in ("completed", "done"):
                continue
            seq = turn.get("last_seq") or turn.get("seq") or 0
            candidates.append((seq if isinstance(seq, int) else 0, turn_id))
    return max(candidates, default=(0, ""))[1]


def session_record_from_snapshot(row: CoreThreadSnapshot) -> SessionRecord:
    # The session list reads its status straight off the stored snapshot, so the
    # read-time repair has to run here too. Without it a session whose snapshot
    # carried an invented turn kept showing as running in the sidebar long after
    # the thread itself read completed (2026-10-14).
    #
    # The repair is skipped when it provably cannot change anything: no open turn
    # (``active_turn_id`` is derived on every write) and a settled status. It
    # walks every turn of the thread, and the session list converts every row, so
    # an idle long session used to pay tens of milliseconds per sidebar refresh.
    raw = dict(row.snapshot_json or {})
    if _session_needs_repair(raw, getattr(row, "active_turn_id", "") or ""):
        raw = prune_orphan_turns(raw)
    state = raw
    session = state.get("session") if isinstance(state.get("session"), dict) else {}
    updated_at = row.updated_at or datetime.now()
    return SessionRecord(
        id=str(row.thread_id),
        member_id=str(session.get("member_id") or "core"),
        title=str(session.get("title") or row.thread_id),
        # The runtime's own view wins: a pause written by an older build only
        # updated the core container, and the sidebar must still read it.
        status=effective_thread_status(state),
        metadata=dict(session.get("metadata") or {}),
        created_at=_datetime(session.get("created_at"), fallback=updated_at),
        updated_at=updated_at,
    )


_REPAIR_STATUSES = frozenset({"running", "waiting", "interrupting", "paused"})


def _session_needs_repair(state: dict[str, Any], active_turn_id: str) -> bool:
    """Mirror of the snapshot store's repair gate for the session list.

    A row with no open turn and a settled thread status has nothing to repair;
    running the turn-table walk for it is pure cost on every list refresh.
    """
    if active_turn_id:
        return True
    core = state.get("core") if isinstance(state.get("core"), dict) else {}
    core_status = core.get("status") if isinstance(core, dict) else None
    status = str(core_status or "") if core_status and core_status != "idle" else str(state.get("status") or "")
    return status in _REPAIR_STATUSES


def _snapshot_revision(row: CoreThreadSnapshot) -> int:
    value = getattr(row, "revision", None)
    if value is None:
        state = row.snapshot_json if isinstance(getattr(row, "snapshot_json", None), dict) else {}
        value = state.get("revision", 0)
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _message_from_dict(value: dict) -> MessageRecord:
    return MessageRecord(
        id=str(value.get("id") or ""),
        session_id=str(value.get("session_id") or ""),
        role=str(value.get("role") or ""),
        content=str(value.get("content") or ""),
        parts=list(value.get("parts") or []),
        metadata=dict(value.get("metadata") or {}),
        created_at=_datetime(value.get("created_at"), fallback=datetime.now()),
    )


def _datetime(value, *, fallback: datetime) -> datetime:
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    return fallback


__all__ = [
    "CoreDbSessionStore",
    "delete_session_records",
    "session_record_from_snapshot",
    "session_snapshot",
]
