"""Task-scoped conversation and workspace checkpoints.

The public coordinator deliberately hides storage details.  Callers create a
checkpoint before a main- or sub-agent turn, then restore or undo through the
same interface.  Workspace content is stored outside the workspace in a small
content-addressed store, so this module never commits, resets, or touches a
user's Git index.
"""

from __future__ import annotations

import asyncio
import copy
import inspect
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
import os
from pathlib import Path
import re
from typing import Any, Literal, Protocol
import uuid
from weakref import WeakValueDictionary

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from lamtools_core.app.core_db import (
    CoreAppEvent,
    CoreCheckpoint,
    CoreCheckpointAttachmentRef,
    CoreCheckpointBlob,
    CoreCheckpointBlobRef,
    CoreCheckpointV2,
    CoreCheckpointV2Materialized,
    CoreCheckpointV2SessionHistory,
    CoreCheckpointV2SessionMessages,
    CoreDialogueRecord,
    CoreHistoryEntry,
    CoreDbBase,
    CoreRestoreOperation,
    CoreRuntimeSession,
    CoreThreadSnapshot,
    CoreThreadSnapshotItem,
    CoreWorkspaceManifest,
    append_dialogue_record_in_session,
)
from lamtools_core.app.event_store import AppEventInput, AppEventEnvelope, SqlAlchemyAppEventStore
from lamtools_core.app.session_autotitle import MAX_TITLE_LEN, is_default_title
from lamtools_core.app.snapshot_store import CoreAppSnapshotProjector, SqlAlchemyThreadSnapshotStore
from lamtools_core.app.sqlite_write import SQLiteWriteCoordinator
from lamtools_core.app.operation_catalog import OperationCatalog, OperationRequest, OperationResult
from lamtools_core.dialogue_records import ROLLBACK_RECORD, build_rollback_record
from lamtools_core.context_compaction.state import rebase_compaction_history


_logger = logging.getLogger(__name__)

ActorKind = Literal["main", "sub_agent", "tool", "hook", "restore", "fork"]
CheckpointEdgeKind = Literal["checkpoint", "hook", "rollback", "session_fork"]
RestoreScope = Literal["conversation", "workspace", "all"]
#: 恢复只作用于对话上下文；workspace/all 是旧调用方的历史取值，按对话处理。
_RESTORE_SCOPES = frozenset({"conversation", "workspace", "all"})
_FORK_TITLE_SUFFIX = re.compile(r"^(?P<base>.+)（(?P<number>[1-9]\d*)）$")


@dataclass(frozen=True)
class CheckpointRef:
    id: str
    graph_id: str
    root_session_id: str
    session_id: str
    parent_checkpoint_id: str
    edge_kind: str
    turn_id: str
    actor_kind: str
    reason: str
    label: str
    work_root: str
    manifest_hash: str
    created_at: datetime
    session_payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RestoreResult:
    operation_id: str
    checkpoint_id: str
    undo_checkpoint_id: str
    derived_checkpoint_id: str
    scope: RestoreScope
    status: str
    restored_paths: tuple[str, ...]
    rollback_event: AppEventEnvelope | None = None


@dataclass(frozen=True)
class CheckpointEdge:
    parent_checkpoint_id: str
    checkpoint_id: str
    kind: str


@dataclass(frozen=True)
class CheckpointGraph:
    graph_id: str
    nodes: tuple[CheckpointRef, ...]
    edges: tuple[CheckpointEdge, ...]
    heads: dict[str, str]


class TurnCheckpointCoordinator(Protocol):
    async def begin_turn(
        self,
        *,
        session_id: str,
        turn_id: str,
        actor_kind: str = "main",
    ) -> CheckpointRef: ...

    async def save(
        self,
        *,
        session_id: str,
        turn_id: str,
        actor_kind: str = "main",
        reason: str = "manual",
        label: str = "",
        edge_kind: str = "checkpoint",
    ) -> CheckpointRef: ...


@dataclass(frozen=True)
class ForkConversationResult:
    conversation: dict[str, Any]
    session_payload: dict[str, Any] = field(default_factory=dict)


class CheckpointConversationBackend(Protocol):
    """Member seam for capturing and restoring conversation-owned state."""

    async def capture(self, session_id: str, *, exclude_turn_id: str = "") -> dict[str, Any]: ...

    async def restore(self, db: Any, session_id: str, payload: dict[str, Any]) -> None: ...

    async def require_inactive(self, session_id: str) -> None: ...

    async def append_rollback_event(
        self,
        db: Any,
        *,
        session_id: str,
        target_checkpoint_id: str,
        target_turn_id: str,
        target_event_seq: int,
        target_revision: int,
        scope: str,
        operation_id: str = "",
    ) -> AppEventEnvelope: ...

    async def fork(
        self,
        db: Any,
        *,
        source_session_id: str,
        new_session_id: str,
        payload: dict[str, Any],
        title: str,
        options: dict[str, Any],
    ) -> ForkConversationResult: ...

_WORKSPACE_LOCKS: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()
# Each session keeps only this many most-recent TURNS on its main line
# (nodes with actor_kind == "main"). Restore bookkeeping (undo/derived) and
# fork markers never consume the window, so the pool of rollback targets is
# always MAX_CHECKPOINTS_PER_SESSION — rolling back can't shrink it.
# Checkpoints created by branching (rolling back then continuing) fall off
# the main line and are pruned together with older turns — a branch cannot be
# revisited once a newer turn has been accepted.
MAX_CHECKPOINTS_PER_SESSION = 6
CHECKPOINT_OPERATION_NAMES = (
    "session.checkpoints.create",
    "session.checkpoints.graph",
    "session.checkpoints.list",
    "session.checkpoints.restore",
    "session.rollback",
    "session.fork",
)


class CoreCheckpointCoordinator:
    """Deep module that owns checkpoint capture, restore, and restore undo."""

    def __init__(
        self,
        work_root: str | Path,
        session_factory: async_sessionmaker,
        write_coordinator: SQLiteWriteCoordinator | None = None,
        conversation_backend: CheckpointConversationBackend | None = None,
    ) -> None:
        self.work_root = Path(work_root).resolve()
        self.session_factory = session_factory
        self.write_coordinator = write_coordinator or SQLiteWriteCoordinator(session_factory)
        self.database_path = _database_path(session_factory)
        self.conversation_backend = conversation_backend or CoreCheckpointConversationBackend(session_factory)
        self._schema_ready = False
        self._schema_lock = asyncio.Lock()
        key = os.path.normcase(str(self.work_root))
        lock = _WORKSPACE_LOCKS.get(key)
        if lock is None:
            lock = asyncio.Lock()
            _WORKSPACE_LOCKS[key] = lock
        self._workspace_lock = lock

    async def begin_turn(
        self,
        *,
        session_id: str,
        turn_id: str,
        actor_kind: str = "main",
    ) -> CheckpointRef:
        return await self.save(
            session_id=session_id,
            turn_id=turn_id,
            actor_kind=actor_kind,
            reason="before_user_prompt",
            label="用户指令前自动存档",
        )

    async def save(
        self,
        *,
        session_id: str,
        turn_id: str,
        actor_kind: str = "main",
        reason: str = "manual",
        label: str = "",
        edge_kind: str = "checkpoint",
        parent_checkpoint_id: str | None = None,
    ) -> CheckpointRef:
        await self._ensure_schema()
        normalized_session_id = str(session_id or "").strip()
        if not normalized_session_id:
            raise ValueError("session_id is required")
        async with self._workspace_lock:
            return await self._capture(
                session_id=normalized_session_id,
                turn_id=str(turn_id or "manual").strip() or "manual",
                actor_kind=str(actor_kind or "main"),
                reason=str(reason or "manual"),
                label=str(label or ""),
                edge_kind=str(edge_kind or "checkpoint"),
                parent_checkpoint_id=parent_checkpoint_id,
            )

    async def list(self, session_id: str) -> list[CheckpointRef]:
        await self._ensure_schema()
        graph = await self.graph(session_id)
        return list(reversed(graph.nodes))

    async def graph(self, session_id: str) -> CheckpointGraph:
        await self._ensure_schema()
        normalized_session_id = str(session_id or "").strip()
        if not normalized_session_id:
            raise ValueError("session_id is required")
        root_session_id = _root_session_id(normalized_session_id)
        async with self.session_factory() as db:
            head = (await db.execute(
                select(CoreCheckpoint)
                .where(CoreCheckpoint.session_id == normalized_session_id)
                .where(CoreCheckpoint.status == "ready")
                .order_by(CoreCheckpoint.created_at.desc())
                .limit(1)
            )).scalar_one_or_none()
            if head is None and normalized_session_id != root_session_id:
                head = (await db.execute(
                    select(CoreCheckpoint)
                    .where(CoreCheckpoint.session_id == root_session_id)
                    .where(CoreCheckpoint.status == "ready")
                    .order_by(CoreCheckpoint.created_at.desc())
                    .limit(1)
                )).scalar_one_or_none()
            graph_id = str(head.graph_id or head.root_session_id) if head is not None else root_session_id
            rows = list((await db.execute(
                select(CoreCheckpoint)
                .where(CoreCheckpoint.graph_id == graph_id)
                .where(CoreCheckpoint.status == "ready")
                .order_by(CoreCheckpoint.created_at.asc(), CoreCheckpoint.id.asc())
            )).scalars())
        refs = tuple(_checkpoint_ref(row) for row in rows)
        heads: dict[str, str] = {}
        for row in refs:
            heads[row.session_id] = row.id
        return CheckpointGraph(
            graph_id=graph_id,
            nodes=refs,
            edges=tuple(
                CheckpointEdge(
                    parent_checkpoint_id=row.parent_checkpoint_id,
                    checkpoint_id=row.id,
                    kind=row.edge_kind,
                )
                for row in refs
                if row.parent_checkpoint_id
            ),
            heads=heads,
        )

    async def load(
        self,
        checkpoint_id: str,
        *,
        scope: RestoreScope | str = "all",
        requesting_session_id: str = "",
    ) -> RestoreResult:
        await self._ensure_schema()
        restore_scope = _normalize_restore_scope(scope)
        async with self._workspace_lock:
            target = await self._checkpoint(checkpoint_id)
            if requesting_session_id and target.root_session_id != _root_session_id(requesting_session_id):
                raise ValueError("Checkpoint does not belong to this session family")
            if Path(target.work_root).resolve() != self.work_root:
                raise ValueError("Checkpoint belongs to a different workspace")
            await self.conversation_backend.require_inactive(target.session_id)
            undo = await self._capture(
                session_id=target.session_id,
                turn_id=f"restore:{checkpoint_id}",
                actor_kind="restore",
                reason="before_rollback",
                label="回滚前自动存档",
                edge_kind="checkpoint",
                # Attach the pre-rollback snapshot to the target node: the
                # mainline prune keeps only the newest 6 nodes per session, and
                # a tail-attached undo would push the rollback target out of
                # the window before the derived node can link to it.
                parent_checkpoint_id=target.id,
            )
            operation_id = uuid.uuid4().hex
            await self._create_operation(operation_id, target, undo.id, restore_scope)
            undo_row = await self._checkpoint(undo.id)
            conversation_touched = False
            rollback_event: AppEventEnvelope | None = None
            try:
                # 恢复只作用于上下文：文件与成果不参与，也不再记录内容历史。
                conversation_touched = True
                append_rollback_event = getattr(self.conversation_backend, "append_rollback_event", None)
                target_event_seq = 0
                target_history_seq = 0
                detached: dict[str, Any] = {}
                if callable(append_rollback_event):
                    # Read the boundary and the range about to be detached
                    # *before* the restore truncates it, so the rollback record
                    # can describe what was detached.
                    target_event_seq = await self._checkpoint_event_seq(target)
                    async with self.session_factory() as boundary_db:
                        v2_row = await boundary_db.get(CoreCheckpointV2, target.id)
                    if v2_row is not None:
                        target_history_seq = max(0, int(v2_row.history_seq or 0))
                    detached = await self._rollback_detached_stats(
                        session_id=target.session_id,
                        target_event_seq=target_event_seq,
                        target_history_seq=target_history_seq,
                    )
                await self._restore_conversation(target, operation_id)
                if callable(append_rollback_event):
                    rollback_event = await self.write_coordinator.run(
                        lambda db: append_rollback_event(
                            db,
                            session_id=target.session_id,
                            target_checkpoint_id=target.id,
                            target_turn_id=str(target.turn_id or ""),
                            target_event_seq=target_event_seq,
                            target_revision=0,
                            scope=restore_scope,
                            operation_id=operation_id,
                            target_history_seq=target_history_seq,
                            detached=detached,
                        )
                    )
                derived = await self._capture(
                    session_id=target.session_id,
                    turn_id=f"rollback:{operation_id}",
                    actor_kind="restore",
                    reason=f"rollback_{restore_scope}",
                    label=_restore_label(restore_scope),
                    edge_kind="rollback",
                    # Link the post-rollback node under the pre-rollback undo
                    # node so the mainline chain reads derived -> undo -> target.
                    # (A sibling link straight to target would let the prune
                    # drop the undo node, along with the restore operation that
                    # references it.)
                    parent_checkpoint_id=undo.id,
                )
                await self._complete_operation(operation_id, derived.id)
            except BaseException as exc:
                try:
                    if conversation_touched:
                        await self._restore_conversation(undo_row, operation_id)
                finally:
                    await self._fail_operation(operation_id, str(exc))
                raise
            return RestoreResult(
                operation_id=operation_id,
                checkpoint_id=target.id,
                undo_checkpoint_id=undo.id,
                derived_checkpoint_id=derived.id,
                scope=restore_scope,
                status="committed",
                restored_paths=(),
                rollback_event=rollback_event,
            )

    async def restore(
        self,
        checkpoint_id: str,
        *,
        scope: RestoreScope | str = "all",
        requesting_session_id: str = "",
    ) -> RestoreResult:
        return await self.load(
            checkpoint_id,
            scope=scope,
            requesting_session_id=requesting_session_id,
        )

    async def fork(
        self,
        checkpoint_id: str,
        *,
        new_session_id: str | None = None,
        title: str = "",
        options: dict[str, Any] | None = None,
    ) -> CheckpointRef:
        """Branch stored conversation history into a new session.

        Like Codex thread/fork, this does not mutate the source session or the
        shared workspace.  The graph node keeps the source workspace manifest,
        and the new session's next automatic checkpoint captures its live
        workspace state.
        """
        await self._ensure_schema()
        async with self._workspace_lock:
            target = await self._checkpoint(checkpoint_id)
            if target.session_id != target.root_session_id:
                raise ValueError("Only a main-session checkpoint can be forked")
            fork_session_id = str(new_session_id or uuid.uuid4().hex).strip()
            if not fork_session_id or _root_session_id(fork_session_id) != fork_session_id:
                raise ValueError("new_session_id must identify a main session")
            conversation = await self._conversation_payload_for_fork(target)
            now = datetime.now()
            fork_checkpoint_id = uuid.uuid4().hex
            source_session_id = target.session_id

            async def write(db: Any) -> CheckpointRef:
                forked = await self.conversation_backend.fork(
                    db,
                    source_session_id=source_session_id,
                    new_session_id=fork_session_id,
                    payload=conversation,
                    title=title,
                    options={**dict(options or {}), "checkpoint_id": target.id},
                )
                row = CoreCheckpoint(
                    id=fork_checkpoint_id,
                    graph_id=str(target.graph_id or target.root_session_id),
                    root_session_id=fork_session_id,
                    session_id=fork_session_id,
                    parent_checkpoint_id=target.id,
                    edge_kind="session_fork",
                    turn_id=f"fork:{target.id}",
                    actor_kind="fork",
                    reason="session_fork",
                    label="分叉到新会话",
                    work_root=target.work_root,
                    manifest_hash=target.manifest_hash,
                    conversation_json={},
                    status="ready",
                    created_at=now,
                )
                db.add(row)
                await db.flush()
                fork_snapshot = await db.get(CoreThreadSnapshot, fork_session_id)
                fork_state = dict(fork_snapshot.snapshot_json or {}) if fork_snapshot is not None else {}
                db.add(CoreCheckpointV2SessionMessages(
                    checkpoint_id=fork_checkpoint_id,
                    messages_json=list(fork_state.get("messages") or []),
                    created_at=now,
                ))
                runtime = await db.get(CoreRuntimeSession, fork_session_id)
                # user:“修”+(分叉已直接写入权威历史表，随后的检查点也从同一来源捕获)。
                fork_history_rows = list((await db.execute(
                    select(CoreHistoryEntry).where(CoreHistoryEntry.thread_id == fork_session_id)
                    .order_by(CoreHistoryEntry.seq.asc())
                )).scalars())
                db.add(CoreCheckpointV2SessionHistory(
                    checkpoint_id=fork_checkpoint_id,
                    history_json=[copy.deepcopy(dict(item.message_json or {})) for item in fork_history_rows],
                    created_at=now,
                ))
                event_seq = int((await db.execute(
                    select(func.coalesce(func.max(CoreAppEvent.seq), 0)).where(
                        CoreAppEvent.thread_id == fork_session_id,
                    )
                )).scalar_one())
                history_seq = int((await db.execute(
                    select(func.coalesce(func.max(CoreHistoryEntry.seq), 0)).where(
                        CoreHistoryEntry.thread_id == fork_session_id,
                    )
                )).scalar_one())
                db.add(CoreCheckpointV2(
                    id=fork_checkpoint_id,
                    root_session_id=fork_session_id,
                    session_id=fork_session_id,
                    parent_checkpoint_id=target.id,
                    turn_id=f"fork:{target.id}",
                    actor_kind="fork",
                    reason="session_fork",
                    status="ready",
                    event_seq=event_seq,
                    history_seq=history_seq,
                    runtime_state_json=dict(runtime.runtime_state_json or {}) if runtime is not None else {},
                    workspace_manifest_id=target.manifest_hash,
                    metadata_json={"v2_only": True},
                    created_at=now,
                ))
                return replace(_checkpoint_ref(row), session_payload=dict(forked.session_payload))

            return await self.write_coordinator.run(write)

    async def _conversation_payload_for_fork(self, target: CoreCheckpoint) -> dict[str, Any]:
        """Build the temporary fork input without persisting a legacy blob."""
        if target.conversation_json:
            return copy.deepcopy(dict(target.conversation_json))
        async with self.session_factory() as db:
            checkpoint = await db.get(CoreCheckpointV2, target.id)
            if checkpoint is None:
                raise LookupError("V2 checkpoint not found")
            materialized = await db.get(CoreCheckpointV2Materialized, target.id)
            if materialized is not None:
                runtime_payload = copy.deepcopy(dict(materialized.runtime_json or {})) if materialized.runtime_present else None
                projection_payload = copy.deepcopy(dict(materialized.projection_json or {})) if materialized.projection_present else None
                if materialized.events_json is not None:
                    events_payload = copy.deepcopy(list(materialized.events_json or []))
                else:
                    events_payload = await self._event_payloads_until(db, target.session_id, checkpoint.event_seq)
                session_messages = await db.get(CoreCheckpointV2SessionMessages, target.id)
                if session_messages is not None:
                    if projection_payload is None:
                        projection_payload = {
                            "snapshot_seq": 0,
                            "snapshot_json": CoreAppSnapshotProjector().empty(target.session_id),
                        }
                    projection_state = dict(projection_payload.get("snapshot_json") or {})
                    projection_state["messages"] = copy.deepcopy(list(session_messages.messages_json or []))
                    projection_payload["snapshot_json"] = projection_state
                history_payload = list(materialized.history_json or [])
                if isinstance(runtime_payload, dict):
                    runtime_payload["history_json"] = copy.deepcopy(history_payload)
                return {
                    "session_id": target.session_id,
                    "runtime": runtime_payload,
                    "projection": projection_payload,
                    "events": events_payload,
                }

            runtime = await db.get(CoreRuntimeSession, target.session_id)
            runtime_payload = _runtime_payload(runtime)
            # user:“修”+(按检查点分叉时，摘要必须来自该检查点，不能继承当前分支的未来内容)。
            if isinstance(runtime_payload, dict):
                runtime_payload["runtime_state_json"] = copy.deepcopy(dict(checkpoint.runtime_state_json or {}))
            boundary_history = await db.get(CoreCheckpointV2SessionHistory, target.id)
            if boundary_history is not None:
                history_payload = [dict(item) for item in list(boundary_history.history_json or []) if isinstance(item, dict)]
            else:
                history_rows = list((await db.execute(
                    select(CoreHistoryEntry).where(
                        CoreHistoryEntry.thread_id == target.session_id,
                        CoreHistoryEntry.seq <= checkpoint.history_seq,
                    ).order_by(CoreHistoryEntry.seq.asc())
                )).scalars())
                history_payload = [dict(row.message_json or {}) for row in history_rows]
            if isinstance(runtime_payload, dict):
                runtime_payload["history_json"] = history_payload
            snapshot = await SqlAlchemyThreadSnapshotStore(
                CoreThreadSnapshot,
                item_model=CoreThreadSnapshotItem,
            ).load(db, target.session_id)
            session_messages = await db.get(CoreCheckpointV2SessionMessages, target.id)
            projection_payload = _projection_payload(snapshot)
            if session_messages is not None:
                projection_state = dict(projection_payload.get("snapshot_json") or {})
                projection_state["messages"] = copy.deepcopy(list(session_messages.messages_json or []))
                projection_payload["snapshot_json"] = projection_state
            return {
                "session_id": target.session_id,
                "runtime": runtime_payload,
                "projection": projection_payload,
                "events": await self._event_payloads_until(db, target.session_id, checkpoint.event_seq),
            }

    @staticmethod
    async def _event_payloads_until(db: Any, session_id: str, event_seq: int) -> list[dict[str, Any]]:
        rows = list((await db.execute(
            select(CoreAppEvent).where(
                CoreAppEvent.thread_id == session_id,
                CoreAppEvent.seq <= int(event_seq or 0),
            ).order_by(CoreAppEvent.seq.asc())
        )).scalars())
        store = SqlAlchemyAppEventStore(CoreAppEvent)
        return [store._to_envelope(row).to_dict() for row in rows]

    async def _capture(
        self,
        *,
        session_id: str,
        turn_id: str,
        actor_kind: str,
        reason: str,
        label: str,
        edge_kind: str,
        parent_checkpoint_id: str | None = None,
    ) -> CheckpointRef:
        # 检查点只保存对话上下文（历史、事件边界、运行时状态），不再扫描或备份
        # 工作区文件：文件内容不保留历史版本，撤回/编辑也不回退文件。
        manifest_hash = ""
        root_session_id = _root_session_id(session_id)
        checkpoint_id = uuid.uuid4().hex
        created_at = datetime.now()

        async def write(db: Any) -> CheckpointRef:
            parent = await self._resolve_parent(
                db,
                session_id=session_id,
                root_session_id=root_session_id,
                parent_checkpoint_id=parent_checkpoint_id,
            )
            graph_id = str(parent.graph_id or parent.root_session_id) if parent is not None else root_session_id
            row = CoreCheckpoint(
                id=checkpoint_id,
                graph_id=graph_id,
                root_session_id=root_session_id,
                session_id=session_id,
                parent_checkpoint_id=parent.id if parent is not None else "",
                edge_kind=edge_kind,
                turn_id=turn_id,
                actor_kind=actor_kind,
                reason=reason,
                label=label,
                work_root=str(self.work_root),
                manifest_hash=manifest_hash,
                conversation_json={},
                status="ready",
                created_at=created_at,
            )
            db.add(row)
            # V2 checkpoints are metadata-only.  Exclude the turn currently
            # being opened, matching the old capture semantics without ever
            # materializing the conversation/event/snapshot payload.
            event_seq = int((await db.execute(
                select(func.coalesce(func.max(CoreAppEvent.seq), 0)).where(
                    CoreAppEvent.thread_id == session_id,
                    or_(CoreAppEvent.turn_id.is_(None), CoreAppEvent.turn_id != turn_id),
                )
            )).scalar_one())
            runtime = await db.get(CoreRuntimeSession, session_id)
            history_rows = list((await db.execute(
                select(CoreHistoryEntry).where(
                    CoreHistoryEntry.thread_id == session_id,
                ).order_by(CoreHistoryEntry.seq.asc())
            )).scalars())
            history_seq = max((int(item.seq or 0) for item in history_rows), default=0)
            if history_rows:
                history_payload = [dict(item.message_json or {}) for item in history_rows]
            else:
                history_payload = [
                    copy.deepcopy(message)
                    for message in list(runtime.history_json or [])
                    if isinstance(message, dict)
                ] if runtime is not None and isinstance(runtime.history_json, list) else []
            db.add(CoreCheckpointV2SessionHistory(
                checkpoint_id=checkpoint_id,
                history_json=history_payload,
                created_at=created_at,
            ))
            if session_id == root_session_id:
                snapshot_row = await db.get(CoreThreadSnapshot, session_id)
                snapshot_state = dict(snapshot_row.snapshot_json or {}) if snapshot_row is not None else {}
                db.add(CoreCheckpointV2SessionMessages(
                    checkpoint_id=checkpoint_id,
                    messages_json=list(snapshot_state.get("messages") or []),
                    created_at=created_at,
                ))
            db.add(CoreCheckpointV2(
                id=checkpoint_id,
                root_session_id=root_session_id,
                session_id=session_id,
                parent_checkpoint_id=parent.id if parent is not None else "",
                turn_id=turn_id,
                actor_kind=actor_kind,
                reason=reason,
                status="ready",
                event_seq=event_seq,
                history_seq=history_seq,
                runtime_state_json=dict(runtime.runtime_state_json or {}) if runtime is not None else {},
                workspace_manifest_id=manifest_hash,
                metadata_json={"v2_only": True},
                created_at=created_at,
            ))
            await db.flush()
            await self._prune_mainline(db, root_session_id=root_session_id, latest_id=checkpoint_id)
            return _checkpoint_ref(row)

        return await self.write_coordinator.run(write)

    async def _prune_mainline(
        self,
        db: Any,
        *,
        root_session_id: str,
        latest_id: str,
    ) -> None:
        """Keep only the most recent ``MAX_CHECKPOINTS_PER_SESSION`` turns.

        Only real conversation turns consume the window — nodes whose
        ``actor_kind == "main"`` (the automatic ``before_user_prompt`` saves
        plus manual main-line saves). Restore bookkeeping (the ``undo`` /
        ``derived`` nodes each rollback creates) never counts against it, so
        rolling back cannot shrink the pool of rollback targets: 6 turns in
        the window means 6 rollbacks available, guaranteed.

        The main line is the chain ``latest -> parent -> ...``. Everything
        below the 6th turn checkpoint (older turns and their bookkeeping) is
        deleted; surviving nodes whose parent was pruned are re-linked to the
        nearest surviving ancestor. Restore operations referencing pruned
        checkpoints are deleted too.
        """
        rows = list((await db.execute(
            select(CoreCheckpoint).where(CoreCheckpoint.root_session_id == root_session_id)
        )).scalars())
        if not rows:
            return
        by_id = {row.id: row for row in rows}

        # Walk the main line from the newest node backwards, counting turns.
        chain: list[str] = []
        seen: set[str] = set()
        node_id = latest_id
        turn_count = 0
        while node_id and node_id not in seen:
            row = by_id.get(node_id)
            if row is None:
                break
            seen.add(node_id)
            chain.append(node_id)
            if row.actor_kind == "main":
                turn_count += 1
                if turn_count == MAX_CHECKPOINTS_PER_SESSION:
                    break  # everything below the 6th turn is pruned
            node_id = row.parent_checkpoint_id
        keep = set(chain)
        deleted = {row.id for row in rows if row.id not in keep}
        if not deleted:
            return
        deleted_sorted = sorted(deleted)

        # Re-link surviving nodes (in this group or referencing pruned nodes
        # across groups, e.g. a fork whose parent got pruned) to the nearest
        # surviving ancestor on their parent chain.
        def nearest_surviving_ancestor(from_id: str) -> str:
            guard = 0
            cursor = from_id
            while cursor and guard < 1024:
                guard += 1
                if cursor in keep:
                    return cursor
                cursor = by_id[cursor].parent_checkpoint_id if cursor in by_id else ""
            return ""

        orphans = list((await db.execute(
            select(CoreCheckpoint).where(CoreCheckpoint.parent_checkpoint_id.in_(deleted_sorted))
        )).scalars())
        for row in orphans:
            row.parent_checkpoint_id = nearest_surviving_ancestor(row.parent_checkpoint_id)

        await db.execute(
            delete(CoreCheckpoint).where(CoreCheckpoint.id.in_(deleted_sorted))
        )
        await db.execute(
            delete(CoreCheckpointV2).where(CoreCheckpointV2.id.in_(deleted_sorted))
        )
        await db.execute(
            delete(CoreCheckpointV2SessionMessages).where(
                CoreCheckpointV2SessionMessages.checkpoint_id.in_(deleted_sorted)
            )
        )
        await db.execute(
            delete(CoreCheckpointV2SessionHistory).where(
                CoreCheckpointV2SessionHistory.checkpoint_id.in_(deleted_sorted)
            )
        )
        # 被裁掉的只是对话检查点本身。旧的文件备份行与 blob（若有）原样留在库里：
        # 内容不再记录历史版本，也就没有任何东西会在背后回收它们。
        # Drop restore operations that reference pruned checkpoints (their
        # undo/redo targets no longer exist).
        await db.execute(
            delete(CoreRestoreOperation).where(
                CoreRestoreOperation.target_checkpoint_id.in_(deleted_sorted)
                | CoreRestoreOperation.undo_checkpoint_id.in_(deleted_sorted)
                | CoreRestoreOperation.derived_checkpoint_id.in_(deleted_sorted)
            )
        )

    async def _resolve_parent(
        self,
        db: Any,
        *,
        session_id: str,
        root_session_id: str,
        parent_checkpoint_id: str | None,
    ) -> CoreCheckpoint | None:
        if parent_checkpoint_id:
            parent = await db.get(CoreCheckpoint, parent_checkpoint_id)
            if parent is None or parent.status != "ready":
                raise LookupError("Parent checkpoint not found")
            return parent
        parent = (await db.execute(
            select(CoreCheckpoint)
            .where(CoreCheckpoint.session_id == session_id)
            .where(CoreCheckpoint.status == "ready")
            .order_by(CoreCheckpoint.created_at.desc(), CoreCheckpoint.id.desc())
            .limit(1)
        )).scalar_one_or_none()
        if parent is None and session_id != root_session_id:
            parent = (await db.execute(
                select(CoreCheckpoint)
                .where(CoreCheckpoint.session_id == root_session_id)
                .where(CoreCheckpoint.status == "ready")
                .order_by(CoreCheckpoint.created_at.desc(), CoreCheckpoint.id.desc())
                .limit(1)
            )).scalar_one_or_none()
        return parent

    async def _checkpoint(self, checkpoint_id: str) -> CoreCheckpoint:
        async with self.session_factory() as db:
            row = await db.get(CoreCheckpoint, checkpoint_id)
            if row is None or row.status != "ready":
                raise LookupError("Checkpoint not found")
            db.expunge(row)
            return row

    async def _checkpoint_event_seq(self, checkpoint: CoreCheckpoint) -> int:
        """Resolve the event boundary for both V2 and legacy checkpoints."""

        async with self.session_factory() as db:
            v2 = await db.get(CoreCheckpointV2, checkpoint.id)
        if v2 is not None:
            return max(0, int(v2.event_seq or 0))
        conversation = checkpoint.conversation_json if isinstance(checkpoint.conversation_json, dict) else {}
        projection = conversation.get("projection") if isinstance(conversation.get("projection"), dict) else {}
        snapshot_seq = projection.get("snapshot_seq")
        if snapshot_seq is not None:
            try:
                return max(0, int(snapshot_seq))
            except (TypeError, ValueError):
                pass
        events = conversation.get("events")
        if isinstance(events, list):
            return max(
                (int(item.get("seq") or 0) for item in events if isinstance(item, dict)),
                default=0,
            )
        return 0

    async def _rollback_detached_stats(
        self,
        *,
        session_id: str,
        target_event_seq: int,
        target_history_seq: int,
    ) -> dict[str, Any]:
        """Row ranges a rollback is about to detach (best-effort, read-only)."""
        async with self.session_factory() as db:
            event = (
                await db.execute(
                    select(
                        func.min(CoreAppEvent.seq),
                        func.max(CoreAppEvent.seq),
                        func.count(),
                    ).where(
                        CoreAppEvent.thread_id == session_id,
                        CoreAppEvent.seq > int(target_event_seq or 0),
                    )
                )
            ).one()
            history = (
                await db.execute(
                    select(
                        func.min(CoreHistoryEntry.seq),
                        func.max(CoreHistoryEntry.seq),
                        func.count(),
                    ).where(
                        CoreHistoryEntry.thread_id == session_id,
                        CoreHistoryEntry.seq > int(target_history_seq or 0),
                    )
                )
            ).one()
        return {
            "events": {
                "count": int(event[2] or 0),
                "min": int(event[0] or 0),
                "max": int(event[1] or 0),
            },
            "history": {
                "count": int(history[2] or 0),
                "min": int(history[0] or 0),
                "max": int(history[1] or 0),
            },
        }

    async def _create_operation(
        self,
        operation_id: str,
        target: CoreCheckpoint,
        undo_id: str,
        scope: RestoreScope,
    ) -> None:
        async def write(db: Any) -> None:
            db.add(CoreRestoreOperation(
                id=operation_id,
                root_session_id=target.root_session_id,
                target_checkpoint_id=target.id,
                undo_checkpoint_id=undo_id,
                scope=scope,
                status="prepared",
            ))
        await self.write_coordinator.run(write)

    async def _restore_conversation(self, target: CoreCheckpoint, operation_id: str) -> None:
        async with self.session_factory() as db:
            v2 = await db.get(CoreCheckpointV2, target.id)
        # During compatibility, prefer the legacy payload while it exists:
        # it still carries session-store messages that have not yet been
        # promoted to the event/history fact streams.  V2 becomes authoritative
        # automatically after the migration removes that payload.
        if v2 is not None and not target.conversation_json:
            async def write_v2(db: Any) -> None:
                restore_v2 = getattr(self.conversation_backend, "restore_v2", None)
                if restore_v2 is None:
                    raise RuntimeError("Checkpoint V2 restore backend is not available")
                await restore_v2(db, target.session_id, v2)
                operation = await db.get(CoreRestoreOperation, operation_id)
                if operation is None:
                    raise LookupError("Restore operation disappeared")
                operation.updated_at = datetime.now()
            await self.write_coordinator.run(write_v2)
            return
        conversation = dict(target.conversation_json or {})
        conversation_session_id = str(conversation.get("session_id") or target.session_id)
        if conversation_session_id != target.session_id:
            raise ValueError("Checkpoint conversation belongs to a different session")

        async def write(db: Any) -> None:
            await self.conversation_backend.restore(db, target.session_id, conversation)

            operation = await db.get(CoreRestoreOperation, operation_id)
            if operation is None:
                raise LookupError("Restore operation disappeared")
            operation.updated_at = datetime.now()

        await self.write_coordinator.run(write)

    async def _ensure_schema(self) -> None:
        if self._schema_ready:
            return
        async with self._schema_lock:
            if self._schema_ready:
                return
            bind = getattr(self.session_factory, "kw", {}).get("bind")
            if bind is None:
                raise RuntimeError("Checkpoint storage requires a bound async session factory")
            tables = [
                CoreCheckpoint.__table__,
                CoreCheckpointV2.__table__,
                CoreCheckpointV2Materialized.__table__,
                CoreCheckpointV2SessionHistory.__table__,
                CoreCheckpointV2SessionMessages.__table__,
                CoreCheckpointAttachmentRef.__table__,
                CoreCheckpointBlobRef.__table__,
                CoreWorkspaceManifest.__table__,
                CoreCheckpointBlob.__table__,
                CoreRestoreOperation.__table__,
            ]
            async with bind.begin() as connection:
                await connection.run_sync(
                    lambda sync_connection: CoreDbBase.metadata.create_all(
                        sync_connection,
                        tables=tables,
                        checkfirst=True,
                    )
                )
            self._schema_ready = True

    async def _complete_operation(self, operation_id: str, derived_checkpoint_id: str) -> None:
        async def write(db: Any) -> None:
            operation = await db.get(CoreRestoreOperation, operation_id)
            if operation is None:
                raise LookupError("Restore operation disappeared")
            operation.derived_checkpoint_id = derived_checkpoint_id
            operation.status = "committed"
            operation.updated_at = datetime.now()
        await self.write_coordinator.run(write)

    async def _fail_operation(self, operation_id: str, error: str) -> None:
        async def write(db: Any) -> None:
            operation = await db.get(CoreRestoreOperation, operation_id)
            if operation is not None:
                operation.status = "failed"
                operation.error = error[:2048]
                operation.updated_at = datetime.now()
        await self.write_coordinator.run(write)


class CoreCheckpointConversationBackend:
    """Standalone Core conversation persistence behind the shared checkpoint graph."""

    def __init__(
        self,
        session_factory: async_sessionmaker,
        *,
        event_store: SqlAlchemyAppEventStore | None = None,
        snapshot_store: SqlAlchemyThreadSnapshotStore | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.event_store = event_store or SqlAlchemyAppEventStore(CoreAppEvent)
        self.snapshot_store = snapshot_store or SqlAlchemyThreadSnapshotStore(
            CoreThreadSnapshot,
            item_model=CoreThreadSnapshotItem,
            event_model=CoreAppEvent,
        )

    async def capture(self, session_id: str, *, exclude_turn_id: str = "") -> dict[str, Any]:
        root_session_id = _root_session_id(session_id)
        is_root_session = session_id == root_session_id
        async with self.session_factory() as db:
            runtime = await db.get(CoreRuntimeSession, session_id)
            snapshot = (
                await self.snapshot_store.load(db, session_id)
                if is_root_session
                else None
            )
            events = (
                await self.event_store.list_thread(db, thread_id=session_id)
                if is_root_session
                else []
            )
        kept_events = [
            event
            for event in events
            if not exclude_turn_id or str(event.turn_id or "") != exclude_turn_id
        ]
        return {
            "session_id": session_id,
            "runtime": _runtime_payload(runtime),
            "projection": _projection_payload_without_turn(
                snapshot,
                excluded_turn_id=exclude_turn_id,
                kept_events=kept_events,
            ),
            "events": [event.to_dict() for event in kept_events],
        }

    async def conversation_payload_through_turn(
        self,
        db: Any,
        *,
        session_id: str,
        turn_id: str,
    ) -> tuple[dict[str, Any], int]:
        """Build the durable conversation prefix ending with ``turn_id``.

        Fork includes the selected user/assistant turn.  Rollback has the
        deliberately different ``conversation_payload_before_turn`` boundary.
        """
        return await self._conversation_payload_at_turn_boundary(
            db,
            session_id=session_id,
            turn_id=turn_id,
            include_turn=True,
        )

    async def conversation_payload_before_turn(
        self,
        db: Any,
        *,
        session_id: str,
        turn_id: str,
    ) -> tuple[dict[str, Any], int]:
        """Build the durable conversation prefix before ``turn_id``.

        Rollback removes the selected complete turn (its user message and all
        assistant segments) and every later turn.  This must not share fork's
        inclusive boundary.
        """
        return await self._conversation_payload_at_turn_boundary(
            db,
            session_id=session_id,
            turn_id=turn_id,
            include_turn=False,
        )

    async def _conversation_payload_at_turn_boundary(
        self,
        db: Any,
        *,
        session_id: str,
        turn_id: str,
        include_turn: bool,
    ) -> tuple[dict[str, Any], int]:
        if session_id != _root_session_id(session_id):
            raise ValueError("Turn-based fork and rollback support main sessions only")
        normalized_turn_id = str(turn_id or "").strip()
        if not normalized_turn_id:
            raise ValueError("turn_id is required")
        # user:“分叉/编辑 稳定性/速度 找优化点进行优化”+(在库内定位边界，避免读入尾部；后到的旧回合事件不得带进之后的回合)。
        model = self.event_store.event_model
        in_session = model.thread_id == session_id
        in_turn = model.turn_id == normalized_turn_id
        first, last = (await db.execute(select(func.min(model.seq), func.max(model.seq)).where(in_session, in_turn))).one()
        if first is None:
            raise LookupError(f"Turn not found: {normalized_turn_id}")
        if include_turn:
            boundary = int(last)
            if last > first:
                next_turn = await db.scalar(select(model.seq).where(
                    in_session, model.seq > first, model.seq < last, model.turn_id != normalized_turn_id,
                    model.method.in_(("turn/accepted", "turn/started")),
                ).order_by(model.seq).limit(1))
                if next_turn is not None:
                    boundary = int(await db.scalar(select(func.max(model.seq)).where(
                        in_session, in_turn, model.seq < next_turn,
                    )) or 0)
        else:
            boundary = int(await db.scalar(select(func.max(model.seq)).where(in_session, model.seq < first)) or 0)
        kept_events = await self.event_store.list_thread(db, thread_id=session_id, through_seq=boundary) if boundary else []
        boundary_seq = int(kept_events[-1].seq) if kept_events else 0
        last_event_seq = int(await db.scalar(select(func.max(model.seq)).where(in_session)) or 0) if include_turn else 0
        projection = CoreAppSnapshotProjector().reduce(session_id, kept_events)
        # Event replay reconstructs conversation items, but project ownership
        # and the user-facing title live only in the canonical session header.
        # Carry that header into the bounded projection so a turn-based fork
        # stays in the source project instead of becoming an orphan session.
        source_snapshot = await self.snapshot_store.load_metadata(db, session_id)
        source_session = (
            source_snapshot.get("session")
            if isinstance(source_snapshot.get("session"), dict)
            else None
        )
        if source_session is not None:
            projection["session"] = copy.deepcopy(source_session)
        runtime = await db.get(CoreRuntimeSession, session_id)
        history, context_state = await self._context_at_boundary(
            db,
            session_id=session_id,
            boundary_seq=boundary_seq,
            include_turn=include_turn,
            last_event_seq=last_event_seq,
            turn_id=normalized_turn_id,
        )
        return {
            "session_id": session_id,
            "runtime": _conversation_runtime_payload(
                runtime,
                session_id=session_id,
                history=history,
                boundary_seq=boundary_seq,
                turn_id=normalized_turn_id,
                context_state=context_state,
            ),
            "projection": {
                "snapshot_seq": boundary_seq,
                "snapshot_json": projection,
            },
            "events": [event.to_dict() for event in kept_events],
        }, boundary_seq

    async def _history_cutoff_for_turn(
        self,
        db: Any,
        *,
        session_id: str,
        turn_id: str,
        include_turn: bool,
    ) -> int | None:
        """History seq that ends the transcript before/inside ``turn_id``.

        user:“我不是很早之前就决策说要把它取消掉 删掉了吗，没有任何必要保存完整历史”
        +(检查点不再需要自带历史副本：每条用户消息的 metadata.turn_id 就是锚点，
        分叉/回退/编辑按它从权威历史表截断；返回 None 表示这是没有 turn_id 的旧数据。)
        """
        start = await db.scalar(
            select(func.min(CoreHistoryEntry.seq)).where(
                CoreHistoryEntry.thread_id == session_id,
                func.json_extract(CoreHistoryEntry.message_json, "$.metadata.turn_id") == turn_id,
            )
        )
        if start is None:
            return None
        first = int(start)
        if not include_turn:
            return first - 1
        # The whole turn: everything up to the next turn's user message.
        next_start = await db.scalar(
            select(func.min(CoreHistoryEntry.seq)).where(
                CoreHistoryEntry.thread_id == session_id,
                CoreHistoryEntry.seq > first,
                func.json_extract(CoreHistoryEntry.message_json, "$.role") == "user",
                func.json_extract(CoreHistoryEntry.message_json, "$.metadata.turn_id") != turn_id,
            )
        )
        if next_start is not None:
            return int(next_start) - 1
        latest = await db.scalar(
            select(func.max(CoreHistoryEntry.seq)).where(
                CoreHistoryEntry.thread_id == session_id
            )
        )
        return int(latest or first)

    async def _context_at_boundary(
        self,
        db: Any,
        *,
        session_id: str,
        boundary_seq: int,
        include_turn: bool,
        last_event_seq: int,
        turn_id: str = "",
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Return the model-visible transcript as it stood at ``boundary_seq``.

        The transcript is read back from the checkpoint captured at that exact
        event boundary, the same fact ``restore_v2`` restores from.  It is
        deliberately not re-derived from the event stream: events record what
        the UI showed, not what the model saw, so tool calls, their arguments
        and their results only exist in the stored history.  An earlier version
        re-derived them, matched no production payload shape, and therefore
        returned an empty transcript — every rollback and turn-fork started the
        model from nothing.
        """
        if turn_id:
            # Authoritative source first: the transcript rows themselves.
            cutoff = await self._history_cutoff_for_turn(
                db, session_id=session_id, turn_id=turn_id, include_turn=include_turn
            )
            if cutoff is not None:
                if cutoff <= 0:
                    history: list[dict[str, Any]] = []
                else:
                    rows = (await db.scalars(
                        select(CoreHistoryEntry.message_json).where(
                            CoreHistoryEntry.thread_id == session_id,
                            CoreHistoryEntry.seq <= cutoff,
                        ).order_by(CoreHistoryEntry.seq.asc())
                    )).all()
                    history = [dict(row or {}) for row in rows]
                # user:“分叉/编辑 稳定性/速度 找优化点进行优化”+(摘要只取边界对应状态，没有旧摘要时直接使用保留的原始历史)。
                if include_turn and boundary_seq == last_event_seq:
                    runtime = await db.get(CoreRuntimeSession, session_id)
                    state = dict(runtime.runtime_state_json or {}) if runtime is not None else {}
                elif boundary_seq > 0:
                    captured = await self._captured_context(
                        db, session_id=session_id, boundary_seq=boundary_seq, include_history=False,
                    )
                    state = captured[1] if captured is not None else {}
                else:
                    state = {}
                return history, state
        if boundary_seq <= 0:
            # Nothing precedes the removed turn, and "before the first turn"
            # cannot have a boundary checkpoint.
            return [], {}
        captured = await self._captured_context(db, session_id=session_id, boundary_seq=boundary_seq)
        if captured is not None:
            return captured
        if include_turn and boundary_seq == last_event_seq:
            # The selected turn is the newest one and nothing was appended
            # after it, so the live transcript ends exactly at this boundary.
            runtime = await db.get(CoreRuntimeSession, session_id)
            return await self._live_history(db, session_id), copy.deepcopy(
                dict(runtime.runtime_state_json or {}) if runtime is not None else {}
            )
        # Refuse instead of guessing: an unlocatable boundary must never be
        # answered with a silently empty (or partial) transcript.
        raise LookupError(
            f"找不到该轮的边界记录（每个会话只保留最近 {MAX_CHECKPOINTS_PER_SESSION} 条），"
            "为避免清空对话，本次操作已中止"
        )

    async def _captured_context(
        self,
        db: Any,
        *,
        session_id: str,
        boundary_seq: int,
        include_history: bool = True,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]] | None:
        """The history captured by the checkpoint sitting on ``boundary_seq``."""
        # user:“修”+(一次读取同一边界的历史和摘要状态，禁止混用当前运行状态)。
        query = select(CoreCheckpointV2.runtime_state_json).join(CoreCheckpoint, CoreCheckpoint.id == CoreCheckpointV2.id)
        if include_history:
            query = query.add_columns(CoreCheckpointV2SessionHistory.history_json).join(
                CoreCheckpointV2SessionHistory,
                CoreCheckpointV2.id == CoreCheckpointV2SessionHistory.checkpoint_id,
            )
        row = (await db.execute(
            query
            .where(
                CoreCheckpoint.session_id == session_id,
                CoreCheckpoint.status == "ready",
                CoreCheckpointV2.status == "ready",
                CoreCheckpointV2.event_seq == int(boundary_seq),
            )
            .order_by(CoreCheckpoint.created_at.desc())
            .limit(1)
        )).first()
        if row is None or (include_history and not isinstance(row[1], list)):
            return None
        return (
            [copy.deepcopy(item) for item in row[1] if isinstance(item, dict)] if include_history else [],
            copy.deepcopy(dict(row[0] or {})),
        )

    async def _replace_context_history(
        self, db: Any, session_id: str, runtime_state: dict[str, Any],
        history: list[dict[str, Any]],
    ) -> dict[str, Any]:
        # user:“修”+(所有恢复和分叉共用历史写入：同一事务内映射编号、压缩标记并替换权威历史表)。
        restored_state = rebase_compaction_history(runtime_state, history)
        await db.execute(delete(CoreHistoryEntry).where(CoreHistoryEntry.thread_id == session_id))
        for seq, message in enumerate(history, 1):
            db.add(CoreHistoryEntry(thread_id=session_id, seq=seq, revision=seq, message_json=message))
        return restored_state

    async def _live_history(self, db: Any, session_id: str) -> list[dict[str, Any]]:
        """The session's current durable transcript (rows, else legacy blob)."""
        rows = list((await db.execute(
            select(CoreHistoryEntry)
            .where(CoreHistoryEntry.thread_id == session_id)
            .order_by(CoreHistoryEntry.seq.asc())
        )).scalars())
        if rows:
            return [copy.deepcopy(dict(row.message_json or {})) for row in rows]
        runtime = await db.get(CoreRuntimeSession, session_id)
        if runtime is None or not isinstance(runtime.history_json, list):
            return []
        return [copy.deepcopy(item) for item in runtime.history_json if isinstance(item, dict)]

    async def append_rollback_event(
        self,
        db: Any,
        *,
        session_id: str,
        target_checkpoint_id: str,
        target_turn_id: str,
        target_event_seq: int,
        target_revision: int,
        scope: str,
        operation_id: str = "",
        target_history_seq: int = 0,
        detached: dict[str, Any] | None = None,
    ) -> AppEventEnvelope:
        """Append the durable control event that announces a rollback.

        The event is intentionally small.  Clients must not try to reverse
        their local projection from the control event itself: restoring a
        checkpoint can delete an arbitrary tail or replace a branch.  The
        ``snapshot_required`` marker tells Local-First clients to fetch one
        authoritative snapshot before applying later deltas.
        """

        snapshot = await self.snapshot_store.load_metadata(db, session_id)
        resolved_revision = int(target_revision or snapshot.get("revision") or 0)
        payload = {
            "type": "session",
            "operation": "rollback",
            "target_checkpoint_id": str(target_checkpoint_id or ""),
            "target_turn_id": str(target_turn_id or ""),
            "target_event_seq": max(0, int(target_event_seq or 0)),
            "target_revision": max(0, resolved_revision),
            "scope": str(scope or "all"),
            "snapshot_required": True,
        }
        if operation_id:
            payload["operation_id"] = str(operation_id)
        event = await self.event_store.append(
            db,
            AppEventInput(
                thread_id=session_id,
                method="session/rollback",
                payload=payload,
                entity_type="thread.event",
                entity_id=session_id,
                event_type="session.rollback",
            ),
        )
        await self.snapshot_store.apply(db, event)
        refreshed = (await self.event_store.refresh_envelopes(db, [event]))[0]

        # The event store creates the journal row atomically with the event.
        # Add the marker at the journal envelope level too, so a sync client
        # can decide to recover without decoding the nested Core event.
        sync_change_model = getattr(self.event_store, "sync_change_model", None)
        if sync_change_model is not None:
            change = await db.scalar(
                select(sync_change_model).where(
                    sync_change_model.change_id == refreshed.event_id
                )
            )
            if change is not None and hasattr(change, "entity_json"):
                entity = dict(change.entity_json or {})
                entity["snapshot_required"] = True
                entity["rollback"] = dict(payload)
                change.entity_json = entity
        await db.flush()
        # Double-write: append the rollback marker to the append-only dialogue
        # log.  This does not change the truncation above; it makes the
        # detached range and the new branch epoch durable and replayable.
        await self._append_rollback_dialogue_record(
            db,
            session_id=session_id,
            scope=str(scope or "all"),
            target_event_seq=target_event_seq,
            target_history_seq=target_history_seq,
            detached=detached or {},
            operation_id=operation_id,
        )
        return refreshed

    async def _append_rollback_dialogue_record(
        self,
        db: Any,
        *,
        session_id: str,
        scope: str,
        target_event_seq: int,
        target_history_seq: int,
        detached: dict[str, Any],
        operation_id: str,
    ) -> None:
        """Append one rollback control record (best effort, never fatal)."""
        events = detached.get("events") if isinstance(detached, dict) else None
        history = detached.get("history") if isinstance(detached, dict) else None
        events = events if isinstance(events, dict) else {}
        history = history if isinstance(history, dict) else {}
        try:
            previous_epoch = int(
                (
                    await db.execute(
                        select(
                            func.coalesce(func.max(CoreDialogueRecord.branch_epoch), 0)
                        ).where(CoreDialogueRecord.thread_id == session_id)
                    )
                ).scalar_one()
            )
            branch_epoch = previous_epoch + 1
            record = build_rollback_record(
                scope=scope,
                target_event_seq=target_event_seq,
                target_history_seq=target_history_seq,
                detached_event_count=int(events.get("count") or 0),
                detached_event_min=int(events.get("min") or 0),
                detached_event_max=int(events.get("max") or 0),
                detached_history_count=int(history.get("count") or 0),
                detached_history_min=int(history.get("min") or 0),
                detached_history_max=int(history.get("max") or 0),
                branch_epoch=branch_epoch,
                operation_id=operation_id,
            )
            await append_dialogue_record_in_session(
                db,
                session_id,
                kind=ROLLBACK_RECORD,
                record=record,
                branch_epoch=branch_epoch,
                watermark=max(target_event_seq, target_history_seq),
            )
        except Exception:  # noqa: BLE001 — bookkeeping must never break a rollback
            _logger.warning(
                "[checkpoint:_append_rollback_dialogue_record] failed sid=%s",
                session_id,
                exc_info=True,
            )

    async def rollback_conversation_before_turn(
        self,
        db: Any,
        *,
        session_id: str,
        turn_id: str,
        event_sink: list[AppEventEnvelope] | None = None,
    ) -> int:
        """Discard ``turn_id`` and later events, then rewrite the projection.

        This intentionally does not touch workspace files, tool side effects,
        or external systems.  The caller must have checked that the runtime is
        inactive before entering this transaction.
        """
        payload, boundary_seq = await self.conversation_payload_before_turn(
            db,
            session_id=session_id,
            turn_id=turn_id,
        )
        # Describe the range about to be detached *before* the deletes below.
        event_range = (
            await db.execute(
                select(func.min(CoreAppEvent.seq), func.max(CoreAppEvent.seq), func.count()).where(
                    CoreAppEvent.thread_id == session_id,
                    CoreAppEvent.seq > boundary_seq,
                )
            )
        ).one()
        current_history_count = int(
            (
                await db.execute(
                    select(func.count()).select_from(CoreHistoryEntry).where(
                        CoreHistoryEntry.thread_id == session_id
                    )
                )
            ).scalar_one()
        )
        kept_history_count = len(
            [
                message
                for message in list((payload.get("runtime") or {}).get("history_json") or [])
                if isinstance(message, dict)
            ]
        )
        detached = {
            "events": {
                "count": int(event_range[2] or 0),
                "min": int(event_range[0] or 0),
                "max": int(event_range[1] or 0),
            },
            "history": {
                "count": max(0, current_history_count - kept_history_count),
                "min": kept_history_count + 1,
                "max": current_history_count,
            },
        }
        await db.execute(delete(CoreAppEvent).where(
            CoreAppEvent.thread_id == session_id,
            CoreAppEvent.seq > boundary_seq,
        ))
        runtime_payload = dict(payload["runtime"])
        # Cut the durable transcript at the boundary instead of rebuilding it.
        # The messages are the model-visible record (tool calls, arguments and
        # results included) and are rewritten with the same fresh sequential
        # numbering ``replace_history`` uses, so compaction anchors stay valid.
        history = [
            dict(message)
            for message in list(runtime_payload["history_json"] or [])
            if isinstance(message, dict)
        ]
        # user:“修”+(回退对话与压缩视图在同一事务中采用同一套新编号)。
        runtime_payload["runtime_state_json"] = await self._replace_context_history(
            db, session_id, dict(runtime_payload["runtime_state_json"]), history,
        )
        runtime = await db.get(CoreRuntimeSession, session_id)
        if runtime is None:
            runtime = CoreRuntimeSession(thread_id=session_id)
            db.add(runtime)
        runtime.revision = max(int(runtime.revision or 0) + 1, int(runtime_payload["revision"] or 0))
        runtime.runtime_state_json = dict(runtime_payload["runtime_state_json"])
        # The rows above are authoritative again; clear the legacy blob so no
        # stale copy can be read back through the pre-migration fallback.
        runtime.history_json = []
        runtime.pending_approval_json = {}
        runtime.last_event_seq = boundary_seq
        runtime.updated_at = datetime.now()
        projection = payload.get("projection")
        if isinstance(projection, dict) and isinstance(projection.get("snapshot_json"), dict):
            # Write the bounded projection as captured: replayed events alone
            # cannot rebuild the session header, so a rebuild here would drop
            # the session's title and project ownership.
            # user:“全修”+(历史回退可以降低消息游标，会话版本必须继续递增，旧编辑不能碰巧命中新分支)。
            row = await db.get(CoreThreadSnapshot, session_id)
            bounded_state = dict(projection["snapshot_json"])
            bounded_state["revision"] = max(int(bounded_state.get("revision") or 0), int(getattr(row, "revision", 0) or 0))
            await SqlAlchemyThreadSnapshotStore(
                CoreThreadSnapshot, item_model=CoreThreadSnapshotItem
            ).write_full_projection(db, session_id, {**projection, "snapshot_json": bounded_state})
        else:
            kept_events = [
                event for event in payload["events"]
                if isinstance(event, dict)
            ]
            envelopes = [
                self.event_store._to_envelope(_app_event_row(event, thread_id=session_id))
                for event in kept_events
            ]
            await self.snapshot_store.rebuild(db, session_id, envelopes)
        rollback_event = await self.append_rollback_event(
            db,
            session_id=session_id,
            target_checkpoint_id="",
            target_turn_id=turn_id,
            target_event_seq=boundary_seq,
            target_revision=0,
            scope="conversation_only",
            target_history_seq=kept_history_count,
            detached=detached,
        )
        if event_sink is not None:
            event_sink.append(rollback_event)
        return boundary_seq

    async def restore(self, db: Any, session_id: str, payload: dict[str, Any]) -> None:
        runtime_payload = payload.get("runtime")
        projection_payload = payload.get("projection")
        events_payload = payload.get("events")
        runtime = await db.get(CoreRuntimeSession, session_id)
        if isinstance(runtime_payload, dict):
            if runtime is None:
                runtime = CoreRuntimeSession(thread_id=session_id)
                db.add(runtime)
            runtime.revision = max(int(runtime.revision or 0) + 1, int(runtime_payload.get("revision") or 0) + 1)
            history = copy.deepcopy(list(runtime_payload.get("history_json") or []))
            runtime.runtime_state_json = await self._replace_context_history(
                db, session_id, dict(runtime_payload.get("runtime_state_json") or {}), history,
            )
            runtime.history_json = []
            runtime.pending_approval_json = dict(runtime_payload.get("pending_approval_json") or {})
            runtime.last_event_seq = int(runtime_payload.get("last_event_seq") or 0)
            runtime.updated_at = datetime.now()
        else:
            # user:“修”+(恢复到无运行状态的边界时，也清空遗留历史，不能留下可被重新读出的旧分支)。
            await db.execute(delete(CoreHistoryEntry).where(CoreHistoryEntry.thread_id == session_id))
            if runtime is not None:
                await db.delete(runtime)

        is_root_session = session_id == _root_session_id(session_id)
        projection = await db.get(CoreThreadSnapshot, session_id) if is_root_session else None
        if isinstance(projection_payload, dict):
            # Split the captured full snapshot back into item rows + metadata
            # row (the snapshot store's write_full_projection replaces the
            # thread's existing rows).
            await SqlAlchemyThreadSnapshotStore(
                CoreThreadSnapshot, item_model=CoreThreadSnapshotItem
            ).write_full_projection(db, session_id, projection_payload)
        elif projection is not None:
            await db.delete(projection)
            await db.execute(
                delete(CoreThreadSnapshotItem).where(CoreThreadSnapshotItem.thread_id == session_id)
            )

        if is_root_session and isinstance(events_payload, list):
            await db.execute(delete(CoreAppEvent).where(CoreAppEvent.thread_id == session_id))
            for event_payload in events_payload:
                if isinstance(event_payload, dict):
                    db.add(_app_event_row(event_payload, thread_id=session_id))

    async def restore_v2(self, db: Any, session_id: str, checkpoint: CoreCheckpointV2) -> None:
        """Restore a V2 checkpoint from facts or migrated base material."""
        if checkpoint.session_id != session_id:
            raise ValueError("Checkpoint belongs to a different session")

        # Legacy checkpoints were captured from mutable event/history tables.
        # A later fork, rollback, or compact can therefore make the current
        # rows at a given sequence belong to another branch.  The migration
        # stores the exact legacy branch only when needed (and stores the
        # captured projection as a base snapshot), so clearing the old blob
        # does not silently restore another conversation.
        materialized = await db.get(CoreCheckpointV2Materialized, checkpoint.id)
        if materialized is not None:
            await self._restore_materialized(
                db,
                session_id,
                materialized,
                event_seq=int(checkpoint.event_seq or 0),
            )
            return

        boundary_history = await db.get(CoreCheckpointV2SessionHistory, checkpoint.id)
        restored_state = dict(checkpoint.runtime_state_json or {})
        if boundary_history is not None:
            history = [dict(item) for item in list(boundary_history.history_json or []) if isinstance(item, dict)]
            # user:“修”+(检查点恢复同样重新编号，必须同步映射摘要覆盖的消息)。
            restored_state = await self._replace_context_history(db, session_id, restored_state, history)
        else:
            history_rows = list((await db.execute(
                select(CoreHistoryEntry).where(
                    CoreHistoryEntry.thread_id == session_id,
                    CoreHistoryEntry.seq <= checkpoint.history_seq,
                ).order_by(CoreHistoryEntry.seq.asc())
            )).scalars())
            history = [dict(row.message_json or {}) for row in history_rows]
            await db.execute(delete(CoreHistoryEntry).where(
                CoreHistoryEntry.thread_id == session_id,
                CoreHistoryEntry.seq > checkpoint.history_seq,
            ))
        runtime = await db.get(CoreRuntimeSession, session_id)
        if runtime is not None:
            runtime.runtime_state_json = restored_state
            runtime.history_json = []
            runtime.last_event_seq = checkpoint.event_seq
        await db.execute(delete(CoreAppEvent).where(
            CoreAppEvent.thread_id == session_id,
            CoreAppEvent.seq > checkpoint.event_seq,
        ))
        if session_id == _root_session_id(session_id):
            prior_snapshot = await self.snapshot_store.load(db, session_id)
            prior_session = (
                prior_snapshot.get("session")
                if isinstance(prior_snapshot.get("session"), dict)
                else None
            )
            events = list((await db.execute(
                select(CoreAppEvent).where(
                    CoreAppEvent.thread_id == session_id,
                    CoreAppEvent.seq <= checkpoint.event_seq,
                ).order_by(CoreAppEvent.seq.asc())
            )).scalars())
            event_store = SqlAlchemyAppEventStore(CoreAppEvent)
            envelopes = [event_store._to_envelope(row) for row in events]
            await SqlAlchemyThreadSnapshotStore(
                CoreThreadSnapshot, item_model=CoreThreadSnapshotItem
            ).rebuild(db, session_id, envelopes)
            # Replayed events rebuild the conversation items, but the session
            # header (title, project ownership) exists only in the snapshot, so
            # a rebuild alone would leave the session advertised as a bare id.
            if prior_session is not None:
                projection = await db.get(CoreThreadSnapshot, session_id)
                if projection is not None:
                    state = dict(projection.snapshot_json or {})
                    state["session"] = copy.deepcopy(prior_session)
                    projection.snapshot_json = state
                    projection.updated_at = datetime.now()
            session_messages = await db.get(CoreCheckpointV2SessionMessages, checkpoint.id)
            if session_messages is not None:
                projection = await db.get(CoreThreadSnapshot, session_id)
                if projection is None:
                    projection = CoreThreadSnapshot(thread_id=session_id)
                    db.add(projection)
                state = dict(projection.snapshot_json or {})
                state["messages"] = copy.deepcopy(list(session_messages.messages_json or []))
                projection.snapshot_json = state
                projection.updated_at = datetime.now()

    async def _restore_materialized(
        self,
        db: Any,
        session_id: str,
        materialized: CoreCheckpointV2Materialized,
        *,
        event_seq: int,
    ) -> None:
        history = [dict(item) for item in list(materialized.history_json or []) if isinstance(item, dict)]
        payload = dict(materialized.runtime_json or {}) if materialized.runtime_present else {}
        # user:“修”+(旧版完整快照恢复也共用编号映射，避免相同缺陷从兼容路径复发)。
        restored_state = await self._replace_context_history(
            db, session_id, dict(payload.get("runtime_state_json") or {}), history,
        )

        # The history table is the runtime state's durable source after the
        # lazy migration.  Replace it, rather than only trimming by a global
        # watermark, because an old checkpoint can point at a different
        # branch or at an explicitly empty history.
        runtime = await db.get(CoreRuntimeSession, session_id)
        if materialized.runtime_present:
            if runtime is None:
                runtime = CoreRuntimeSession(thread_id=session_id)
                db.add(runtime)
            runtime.revision = max(
                int(runtime.revision or 0) + 1,
                int(payload.get("revision") or 0) + 1,
            )
            runtime.runtime_state_json = restored_state
            runtime.history_json = []
            runtime.pending_approval_json = dict(payload.get("pending_approval_json") or {})
            runtime.last_event_seq = int(payload.get("last_event_seq") or 0)
            runtime.updated_at = datetime.now()
        elif runtime is not None:
            await db.delete(runtime)

        is_root_session = session_id == _root_session_id(session_id)
        if is_root_session and materialized.events_present:
            if materialized.events_json is None:
                # The current fact log was proven to be the same branch during
                # migration.  Keep its prefix and discard only later events.
                await db.execute(delete(CoreAppEvent).where(
                    CoreAppEvent.thread_id == session_id,
                    CoreAppEvent.seq > event_seq,
                ))
            else:
                await db.execute(delete(CoreAppEvent).where(CoreAppEvent.thread_id == session_id))
                for event_payload in list(materialized.events_json or []):
                    if isinstance(event_payload, dict):
                        db.add(_app_event_row(event_payload, thread_id=session_id))

        if not is_root_session:
            return
        projection_store = SqlAlchemyThreadSnapshotStore(
            CoreThreadSnapshot,
            item_model=CoreThreadSnapshotItem,
        )
        if materialized.projection_present and isinstance(materialized.projection_json, dict):
            await projection_store.write_full_projection(
                db,
                session_id,
                dict(materialized.projection_json),
            )
        else:
            projection = await db.get(CoreThreadSnapshot, session_id)
            if projection is not None:
                await db.delete(projection)
            await db.execute(
                delete(CoreThreadSnapshotItem).where(CoreThreadSnapshotItem.thread_id == session_id)
            )

    async def require_inactive(self, session_id: str) -> None:
        await _require_inactive_session(self.session_factory, session_id)

    async def fork(
        self,
        db: Any,
        *,
        source_session_id: str,
        new_session_id: str,
        payload: dict[str, Any],
        title: str,
        options: dict[str, Any],
    ) -> ForkConversationResult:
        if await db.get(CoreRuntimeSession, new_session_id) is not None:
            raise ValueError("Fork session already exists")
        if await db.get(CoreThreadSnapshot, new_session_id) is not None:
            raise ValueError("Fork session already exists")
        runtime_payload = payload.get("runtime")
        projection_payload = payload.get("projection")
        events_payload = payload.get("events")
        checkpoint_id = str(options.get("checkpoint_id") or "") if options else ""
        source_projection = (
            projection_payload.get("snapshot_json")
            if isinstance(projection_payload, dict)
            and isinstance(projection_payload.get("snapshot_json"), dict)
            else {}
        )
        resolved_title, fork_title_base = await _next_fork_title(
            db,
            source_projection,
            explicit_title=title,
            fallback_base=(
                ""
                if title.strip()
                else _fork_title_fallback(payload, str((options or {}).get("turn_id") or ""))
            ),
        )
        runtime = _fork_runtime_payload(
            runtime_payload if isinstance(runtime_payload, dict) else None,
            source_session_id=source_session_id,
            fork_session_id=new_session_id,
            checkpoint_id=checkpoint_id,
        )
        runtime["runtime_state_json"] = await self._replace_context_history(
            db, new_session_id, runtime["runtime_state_json"], runtime["history_json"],
        )
        db.add(CoreRuntimeSession(
            thread_id=new_session_id,
            revision=1,
            runtime_state_json=runtime["runtime_state_json"],
            history_json=[],
            pending_approval_json={},
            last_event_seq=runtime["last_event_seq"],
            updated_at=datetime.now(),
        ))
        projection = _fork_projection_payload(
            projection_payload if isinstance(projection_payload, dict) else None,
            source_session_id=source_session_id,
            fork_session_id=new_session_id,
            checkpoint_id=checkpoint_id,
            title=resolved_title,
            fork_title_base=fork_title_base,
        )
        # user:“全做”+(同一次分叉的重试读原分叉凭据，后续从分叉再分叉时不继承凭据)。
        metadata = projection["snapshot_json"]["session"]["metadata"]
        metadata.pop("fork_request", None)
        if options.get("fork_request"):
            metadata["fork_request"] = options["fork_request"]
        # Split the forked full projection into item rows + metadata row.
        await SqlAlchemyThreadSnapshotStore(
            CoreThreadSnapshot, item_model=CoreThreadSnapshotItem
        ).write_full_projection(db, new_session_id, projection)
        # Write captured events to the new session's event stream so the
        # projector can rebuild the projection correctly instead of relying
        # on a frozen inherited snapshot.  Session-id fields (turn_id etc.)
        # are remapped from source to fork session.
        forked_events: list[dict[str, Any]] = []
        if isinstance(events_payload, list):
            for event_payload in events_payload:
                if isinstance(event_payload, dict):
                    remapped = _replace_session_id(
                        dict(event_payload), source_session_id, new_session_id
                    )
                    # event_id is a GLOBAL primary key — the source session's
                    # rows already own these ids, so regenerate them for the
                    # forked stream or the insert violates the PK constraint.
                    remapped.pop("event_id", None)
                    row = _app_event_row(remapped, thread_id=new_session_id)
                    db.add(row)
        await db.flush()
        return ForkConversationResult(
            conversation={
                "session_id": new_session_id,
                "runtime": runtime,
                "projection": projection,
                "events": [],
            }
        )


def register_checkpoint_operations(
    catalog: OperationCatalog,
    *,
    session_factory: async_sessionmaker,
    default_work_root: str | Path,
    conversation_backend: CheckpointConversationBackend | None = None,
    work_root_resolver: Callable[[str], Awaitable[str | Path]] | None = None,
    app_event_store: SqlAlchemyAppEventStore | None = None,
    thread_snapshot_store: SqlAlchemyThreadSnapshotStore | None = None,
    app_event_hub: Any | None = None,
) -> None:
    """Register the one public operation surface used by RPC and CLI."""

    coordinators: dict[str, CoreCheckpointCoordinator] = {}
    effective_conversation_backend = conversation_backend or CoreCheckpointConversationBackend(
        session_factory,
        event_store=app_event_store,
        snapshot_store=thread_snapshot_store,
    )

    def coordinator(work_root: str | Path) -> CoreCheckpointCoordinator:
        normalized = str(Path(work_root).resolve())
        existing = coordinators.get(normalized)
        if existing is not None:
            return existing
        created = CoreCheckpointCoordinator(
            work_root=work_root,
            session_factory=session_factory,
            conversation_backend=effective_conversation_backend,
        )
        coordinators[normalized] = created
        return created

    async def session_work_root(session_id: str) -> str:
        if work_root_resolver is not None:
            return str(Path(await work_root_resolver(session_id)).resolve())
        return await _session_work_root(session_factory, session_id, default_work_root)

    async def publish_rollback_event(event: AppEventEnvelope | None) -> None:
        if event is None or app_event_hub is None:
            return
        publish = getattr(app_event_hub, "publish", None)
        if callable(publish):
            result = publish(event)
            if inspect.isawaitable(result):
                await result

    async def checkpoint_create(request: OperationRequest) -> OperationResult:
        session_id = str(request.payload.get("session_id") or request.payload.get("thread_id") or "").strip()
        if not session_id:
            return _operation_error(request, "session_id is required")
        reason = str(request.payload.get("reason") or "manual").strip() or "manual"
        label = str(request.payload.get("label") or "").strip()
        turn_id = str(request.payload.get("turn_id") or f"manual:{uuid.uuid4().hex}").strip()
        actor_kind = str(request.payload.get("actor_kind") or "tool").strip() or "tool"
        try:
            work_root = await session_work_root(session_id)
            row = await coordinator(work_root).save(
                session_id=session_id,
                turn_id=turn_id,
                actor_kind=actor_kind,
                reason=reason,
                label=label,
            )
        except (LookupError, ValueError, OSError) as exc:
            return _operation_error(request, str(exc))
        return OperationResult(name=request.name, payload={"checkpoint": _checkpoint_payload(row)})

    async def checkpoints_graph(request: OperationRequest) -> OperationResult:
        session_id = str(request.payload.get("session_id") or request.payload.get("thread_id") or "").strip()
        if not session_id:
            return _operation_error(request, "session_id is required")
        try:
            graph = await coordinator(default_work_root).graph(session_id)
        except (LookupError, ValueError, OSError) as exc:
            return _operation_error(request, str(exc))
        return OperationResult(name=request.name, payload=_graph_payload(graph))

    async def checkpoints_list(request: OperationRequest) -> OperationResult:
        session_id = str(request.payload.get("session_id") or request.payload.get("thread_id") or "").strip()
        if not session_id:
            return _operation_error(request, "session_id is required")
        try:
            rows = await coordinator(default_work_root).list(session_id)
        except (LookupError, ValueError, OSError) as exc:
            return _operation_error(request, str(exc))
        return OperationResult(
            name=request.name,
            payload={"checkpoints": [_checkpoint_payload(row) for row in rows]},
        )

    async def restore_checkpoint(request: OperationRequest) -> OperationResult:
        session_id = str(request.payload.get("session_id") or request.payload.get("thread_id") or "").strip()
        checkpoint_id = str(request.payload.get("checkpoint_id") or "").strip()
        if not session_id or not checkpoint_id:
            return _operation_error(request, "session_id and checkpoint_id are required")
        try:
            scope = _normalize_restore_scope(request.payload.get("scope"))
            schema_coordinator = coordinator(default_work_root)
            await schema_coordinator._ensure_schema()
            checkpoint = await _checkpoint_for_session(session_factory, session_id, checkpoint_id)
            result = await coordinator(checkpoint.work_root).load(
                checkpoint_id,
                scope=scope,
                requesting_session_id=session_id,
            )
            await publish_rollback_event(result.rollback_event)
        except (LookupError, ValueError, OSError) as exc:
            return _operation_error(request, str(exc))
        return OperationResult(name=request.name, payload=_restore_payload(result))

    async def rollback_to_turn(request: OperationRequest, *, session_id: str, turn_id: str) -> OperationResult:
        """删掉该轮及之后的对话上下文。文件、成果与外部操作一概不动。"""
        work_root = await session_work_root(session_id)
        turn_backend = CoreCheckpointConversationBackend(
            session_factory,
            event_store=app_event_store,
            snapshot_store=thread_snapshot_store,
        )
        rollback_events: list[AppEventEnvelope] = []
        try:
            await turn_backend.require_inactive(session_id)
            boundary_seq = await coordinator(work_root).write_coordinator.run(
                lambda db: turn_backend.rollback_conversation_before_turn(
                    db,
                    session_id=session_id,
                    turn_id=turn_id,
                    event_sink=rollback_events,
                )
            )
        except (LookupError, ValueError, OSError) as exc:
            return _operation_error(request, str(exc))
        for event in rollback_events:
            await publish_rollback_event(event)
        return OperationResult(name=request.name, payload={
            "mode": "conversation_only",
            "turn_id": turn_id,
            "event_seq": boundary_seq,
            "rollback_event_seq": rollback_events[0].seq if rollback_events else 0,
            "rollback_event": rollback_events[0].to_dict() if rollback_events else None,
            "restored": {
                "conversation": True,
                "runtime": True,
                "workspace": False,
                "external_effects": False,
            },
            "restored_paths": [],
        })

    async def fork_session(request: OperationRequest) -> OperationResult:
        session_id = str(request.payload.get("session_id") or request.payload.get("thread_id") or "").strip()
        checkpoint_id = str(request.payload.get("checkpoint_id") or "").strip()
        turn_id = str(request.payload.get("turn_id") or "").strip()
        new_session_id = str(request.payload.get("new_session_id") or "").strip() or None
        client_request_id = str(request.payload.get("client_request_id") or "").strip()
        title = str(request.payload.get("title") or "").strip()
        if not session_id:
            return _operation_error(request, "session_id is required")
        try:
            if turn_id:
                work_root = await session_work_root(session_id)
                turn_backend = CoreCheckpointConversationBackend(
                    session_factory,
                    event_store=app_event_store,
                    snapshot_store=thread_snapshot_store,
                )
                if client_request_id and not new_session_id:
                    identity = json.dumps([session_id, turn_id, client_request_id], ensure_ascii=False)
                    new_session_id = uuid.uuid5(uuid.NAMESPACE_URL, f"lamtools:turn-fork:{identity}").hex
                fork_session_id = new_session_id or uuid.uuid4().hex
                if not fork_session_id or _root_session_id(fork_session_id) != fork_session_id:
                    return _operation_error(request, "new_session_id must identify a main session")

                async def write_turn_fork(db: Any) -> tuple[dict[str, Any], int]:
                    if client_request_id:
                        existing = await db.get(CoreThreadSnapshot, fork_session_id)
                        if existing is not None:
                            metadata = ((existing.snapshot_json or {}).get("session") or {}).get("metadata") or {}
                            receipt = metadata.get("fork_request")
                            if (
                                not isinstance(receipt, dict)
                                or metadata.get("forked_from_session_id") != session_id
                                or receipt.get("id") != client_request_id
                                or receipt.get("turn_id") != turn_id
                            ):
                                raise ValueError("Fork session already exists")
                            return {}, int(receipt["event_seq"])
                    await _require_inactive_session_in_db(db, session_id)
                    payload, boundary_seq = await turn_backend.conversation_payload_through_turn(
                        db,
                        session_id=session_id,
                        turn_id=turn_id,
                    )
                    fork_options: dict[str, Any] = {"turn_id": turn_id, "mode": "conversation_only"}
                    if client_request_id:
                        fork_options["fork_request"] = {
                            "id": client_request_id, "turn_id": turn_id, "event_seq": boundary_seq,
                        }
                    forked = await turn_backend.fork(
                        db,
                        source_session_id=session_id,
                        new_session_id=fork_session_id,
                        payload=payload,
                        title=title,
                        options=fork_options,
                    )
                    return forked.session_payload, boundary_seq

                forked_session, boundary_seq = await coordinator(work_root).write_coordinator.run(write_turn_fork)
                return OperationResult(name=request.name, payload={
                    "session_id": fork_session_id,
                    "session": forked_session,
                    "mode": "conversation_only",
                    "turn_id": turn_id,
                    "event_seq": boundary_seq,
                    "restored": {
                        "conversation": True,
                        "runtime": False,
                        "workspace": False,
                        "external_effects": False,
                    },
                })
            if checkpoint_id:
                schema_coordinator = coordinator(default_work_root)
                await schema_coordinator._ensure_schema()
                checkpoint = await _checkpoint_for_session(session_factory, session_id, checkpoint_id)
                work_root = checkpoint.work_root
            else:
                work_root = await session_work_root(session_id)
                checkpoint = await coordinator(work_root).save(
                    session_id=session_id,
                    turn_id=f"fork:{uuid.uuid4().hex}",
                    actor_kind="fork",
                    reason="before_session_fork",
                    label="分叉前自动存档",
                )
                checkpoint_id = checkpoint.id
            row = await coordinator(work_root).fork(
                checkpoint_id,
                new_session_id=new_session_id,
                title=title,
                options=dict(request.payload),
            )
        except (LookupError, ValueError, OSError) as exc:
            return _operation_error(request, str(exc))
        return OperationResult(name=request.name, payload={
            "session_id": row.session_id,
            "checkpoint": _checkpoint_payload(row),
            **({"session": row.session_payload} if row.session_payload else {}),
        })

    async def rollback_session(request: OperationRequest) -> OperationResult:
        session_id = str(request.payload.get("session_id") or request.payload.get("thread_id") or "").strip()
        turn_id = str(request.payload.get("turn_id") or "").strip()
        if turn_id:
            if not session_id:
                return _operation_error(request, "session_id is required")
            return await rollback_to_turn(request, session_id=session_id, turn_id=turn_id)
        return await restore_checkpoint(request)

    # user:“我不是很早之前就决策说要把它取消掉 删掉了吗”+(检查点恢复/列表/创建不再
    # 对外暴露；回退与分叉只按消息/回合锚点工作。)
    catalog.register("session.rollback", rollback_session)
    catalog.register("session.fork", fork_session)


def _database_path(session_factory: async_sessionmaker) -> Path | None:
    bind = getattr(session_factory, "kw", {}).get("bind")
    database = getattr(getattr(bind, "url", None), "database", None)
    if not database or database == ":memory:":
        return None
    return Path(database).resolve()


def _root_session_id(session_id: str) -> str:
    return str(session_id).split(":sub:", 1)[0]


def _normalize_restore_scope(value: object) -> RestoreScope:
    """恢复只作用于对话上下文。

    ``workspace`` / ``all`` 是旧调用方留下的取值（当时还要求回退文件）；文件与成果
    不再保留历史版本，这两个值按"只恢复对话"处理，而不是让调用失败。
    """
    scope = str(value or "conversation").strip().lower()
    if scope not in _RESTORE_SCOPES:
        raise ValueError("scope must be one of: conversation, workspace, all")
    return "conversation"


def _restore_label(scope: RestoreScope) -> str:
    del scope  # 只存在一种恢复：对话上下文
    return "仅回退对话"


async def _require_inactive_session(session_factory: async_sessionmaker, session_id: str) -> None:
    async with session_factory() as db:
        await _require_inactive_session_in_db(db, session_id)


async def _require_inactive_session_in_db(db: Any, session_id: str) -> None:
    runtime = await db.get(CoreRuntimeSession, session_id)
    projection = await db.get(CoreThreadSnapshot, session_id)
    runtime_status = str((runtime.runtime_state_json or {}).get("status") or "") if runtime is not None else ""
    projection_status = str((projection.snapshot_json or {}).get("status") or "") if projection is not None else ""
    if runtime_status in {"running", "waiting"} or projection_status in {"running", "waiting"}:
        raise ValueError("Session has an active turn; cancel or finish it before rollback")


async def _session_work_root(
    session_factory: async_sessionmaker,
    session_id: str,
    default_work_root: str | Path,
) -> str:
    root_session_id = _root_session_id(session_id)
    async with session_factory() as db:
        snapshot = await db.get(CoreThreadSnapshot, root_session_id)
    if snapshot is None:
        return str(Path(default_work_root).resolve())
    state = dict(snapshot.snapshot_json or {})
    session = state.get("session") if isinstance(state.get("session"), dict) else {}
    metadata = session.get("metadata") if isinstance(session.get("metadata"), dict) else {}
    return str(Path(str(metadata.get("work_root") or default_work_root)).resolve())


async def _checkpoint_for_session(
    session_factory: async_sessionmaker,
    session_id: str,
    checkpoint_id: str,
) -> CoreCheckpoint:
    root_session_id = _root_session_id(session_id)
    async with session_factory() as db:
        row = await db.get(CoreCheckpoint, checkpoint_id)
        if row is None:
            raise LookupError("Checkpoint not found")
        if row.root_session_id != root_session_id:
            raise ValueError("Checkpoint does not belong to this session")
        db.expunge(row)
        return row


def _checkpoint_payload(row: CheckpointRef) -> dict[str, Any]:
    return {
        "id": row.id,
        "graph_id": row.graph_id,
        "root_session_id": row.root_session_id,
        "session_id": row.session_id,
        "parent_checkpoint_id": row.parent_checkpoint_id,
        "edge_kind": row.edge_kind,
        "turn_id": row.turn_id,
        "actor_kind": row.actor_kind,
        "reason": row.reason,
        "label": row.label,
        "work_root": row.work_root,
        "manifest_hash": row.manifest_hash,
        "status": "ready",
        "created_at": row.created_at.isoformat(),
    }


def _restore_payload(result: RestoreResult) -> dict[str, Any]:
    payload = {
        "operation_id": result.operation_id,
        "checkpoint_id": result.checkpoint_id,
        "undo_checkpoint_id": result.undo_checkpoint_id,
        "derived_checkpoint_id": result.derived_checkpoint_id,
        "scope": result.scope,
        "status": result.status,
        "restored_paths": list(result.restored_paths),
    }
    if result.rollback_event is not None:
        payload["rollback_event"] = result.rollback_event.to_dict()
        payload["rollback_event_seq"] = result.rollback_event.seq
    return payload


def _operation_error(request: OperationRequest, message: str) -> OperationResult:
    return OperationResult(name=request.name, status="error", payload={"error": message})


def _checkpoint_ref(row: CoreCheckpoint) -> CheckpointRef:
    return CheckpointRef(
        id=row.id,
        graph_id=str(row.graph_id or row.root_session_id),
        root_session_id=row.root_session_id,
        session_id=row.session_id,
        parent_checkpoint_id=str(row.parent_checkpoint_id or ""),
        edge_kind=str(row.edge_kind or "checkpoint"),
        turn_id=row.turn_id,
        actor_kind=row.actor_kind,
        reason=str(row.reason or ""),
        label=str(row.label or ""),
        work_root=row.work_root,
        manifest_hash=row.manifest_hash,
        created_at=row.created_at,
    )


def _graph_payload(graph: CheckpointGraph) -> dict[str, Any]:
    return {
        "graph_id": graph.graph_id,
        "nodes": [_checkpoint_payload(row) for row in graph.nodes],
        "edges": [
            {
                "parent_checkpoint_id": edge.parent_checkpoint_id,
                "checkpoint_id": edge.checkpoint_id,
                "kind": edge.kind,
            }
            for edge in graph.edges
        ],
        "heads": dict(graph.heads),
    }


def _fork_runtime_payload(
    payload: dict[str, Any] | None,
    *,
    source_session_id: str,
    fork_session_id: str,
    checkpoint_id: str,
) -> dict[str, Any]:
    source = copy.deepcopy(payload or {})
    state = _replace_session_id(
        dict(source.get("runtime_state_json") or {}),
        source_session_id,
        fork_session_id,
    )
    state["session_id"] = fork_session_id
    state["run_id"] = ""
    state["status"] = "idle"
    metadata = dict(state.get("metadata") or {})
    metadata["forked_from"] = {
        "session_id": source_session_id,
        "checkpoint_id": checkpoint_id,
    }
    state["metadata"] = metadata
    history = _replace_session_id(
        list(source.get("history_json") or []),
        source_session_id,
        fork_session_id,
    )
    return {
        "revision": 1,
        "runtime_state_json": state,
        "history_json": history,
        "pending_approval_json": {},
        "last_event_seq": int(source.get("last_event_seq") or 0),
    }


def _fork_projection_payload(
    payload: dict[str, Any] | None,
    *,
    source_session_id: str,
    fork_session_id: str,
    checkpoint_id: str,
    title: str,
    fork_title_base: str,
) -> dict[str, Any]:
    source_state = dict((payload or {}).get("snapshot_json") or {})
    if source_state:
        state = _replace_session_id(source_state, source_session_id, fork_session_id)
    else:
        state = CoreAppSnapshotProjector().empty(fork_session_id)
    state["thread_id"] = fork_session_id
    state["status"] = "idle"
    # Keep the original snapshot_seq and seen_event_ids — the checkpoint
    # capture already filtered them to the correct range (the excluded turn
    # is removed).  Resetting them to 0 / [] tells the projector that no
    # events have been applied, which causes items to be projected twice
    # and leads to duplicate / misordered messages in the forked session.
    session = dict(state.get("session") or {})
    session["title"] = str(title)
    metadata = dict(session.get("metadata") or {})
    metadata.update({
        "forked_from_session_id": source_session_id,
        "forked_from_checkpoint_id": checkpoint_id,
        "fork_title_base": fork_title_base,
    })
    session["metadata"] = metadata
    state["session"] = session
    return {"snapshot_seq": int(payload.get("snapshot_seq") or 0) if payload else 0, "snapshot_json": state}


def _fork_title_fallback(payload: dict[str, Any], turn_id: str) -> str:
    """Derive a readable base title from the fork's own conversation prefix.

    Only used when the source session's title is an untouched default (empty,
    ``New Session``, or the bare session id).  Without it a fork would inherit
    the id and surface as a hash-like title in the sidebar.  Prefer the user
    message at the fork point; fall back to the earliest one.
    """
    events = payload.get("events")
    wanted = str(turn_id or "").strip()
    earliest = ""
    for event in events if isinstance(events, list) else []:
        if not isinstance(event, dict):
            continue
        text = _event_user_text(event)
        if not text:
            continue
        if wanted and str(event.get("turn_id") or "") == wanted:
            return _clamp_fork_title(text)
        if not earliest:
            earliest = text
    return _clamp_fork_title(earliest)


def _event_user_text(event: dict[str, Any]) -> str:
    payload = event.get("payload")
    if not isinstance(payload, dict):
        return ""
    # ``core/runItem`` wraps the message payload one level deeper; live
    # ``item/started`` user messages carry it directly.
    inner = payload.get("payload")
    candidates = [payload, inner] if isinstance(inner, dict) else [payload]
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        part_type = str(candidate.get("type") or "")
        is_user = part_type in {"userMessage", "user_message"} or str(candidate.get("role") or "") == "user"
        if not is_user:
            continue
        text = _text_from_message_content(candidate.get("content"))
        if text:
            return text
    if str(event.get("method") or "") == "turn/accepted":
        return _text_from_message_content(payload.get("input"))
    return ""


def _text_from_message_content(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        chunks = [
            str(item.get("text") or "")
            for item in content
            if isinstance(item, dict) and str(item.get("type") or "") == "text"
        ]
        return " ".join(chunk for chunk in chunks if chunk).strip()
    return ""


def _clamp_fork_title(text: str) -> str:
    collapsed = " ".join(str(text or "").split())
    return collapsed[:MAX_TITLE_LEN].strip()


async def _next_fork_title(
    db: Any,
    source_state: dict[str, Any],
    *,
    explicit_title: str,
    fallback_base: str = "",
) -> tuple[str, str]:
    """Return a project-scoped ``原标题（N）`` title and its stable base."""
    source_session = (
        source_state.get("session") if isinstance(source_state.get("session"), dict) else {}
    )
    source_metadata = (
        source_session.get("metadata")
        if isinstance(source_session.get("metadata"), dict)
        else {}
    )
    source_title = str(source_session.get("title") or "").strip()
    source_session_id = str(source_state.get("thread_id") or "").strip()
    if explicit_title.strip():
        base = explicit_title.strip()
        return base, base

    base = str(source_metadata.get("fork_title_base") or "").strip()
    if not base:
        if is_default_title(source_title, session_id=source_session_id):
            # An untouched default title (empty, "New Session", or the bare id)
            # must not leak the session id into the fork's title.
            base = fallback_base.strip()
        else:
            match = _FORK_TITLE_SUFFIX.fullmatch(source_title)
            base = (
                match.group("base").rstrip()
                if match and source_metadata.get("forked_from_session_id")
                else source_title
            )
    if not base:
        base = fallback_base.strip() or "新会话"

    source_work_root = str(source_metadata.get("work_root") or "")
    # user:“分叉/编辑 稳定性/速度 找优化点进行优化”+(分叉标题编号只读项目里的标题字段)。
    header = CoreThreadSnapshot.snapshot_json["session"]
    title_query = select(header["title"].as_string())
    if source_work_root:
        title_query = title_query.where(header["metadata"]["work_root"].as_string() == source_work_root)
    titles = (await db.scalars(title_query)).all()
    used_numbers: set[int] = set()
    for title in titles:
        match = _FORK_TITLE_SUFFIX.fullmatch(str(title or "").strip())
        if match and match.group("base").rstrip() == base:
            used_numbers.add(int(match.group("number")))
    next_number = max(used_numbers, default=0) + 1
    return f"{base}（{next_number}）", base


# user:“分叉/编辑 稳定性/速度 找优化点进行优化”+(迁移对话结构的会话 ID 时保留用户正文、工具参数和其他原始内容)。
_FORK_LITERAL_FIELDS = frozenset({"arguments", "content", "delta", "input", "output", "result", "text", "title", "summary"})


def _replace_session_id(value: Any, source_session_id: str, fork_session_id: str) -> Any:
    if isinstance(value, dict):
        # Remap keys too — item ids live in dict keys (items / turns maps) as
        # well as in list values (item_order), and leaving keys stale breaks
        # the frontend lookup that joins the two.
        return {
            _replace_session_id(key, source_session_id, fork_session_id): (
                copy.deepcopy(item) if key in _FORK_LITERAL_FIELDS
                else _replace_session_id(item, source_session_id, fork_session_id)
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_replace_session_id(item, source_session_id, fork_session_id) for item in value]
    if isinstance(value, str):
        if value == source_session_id:
            return fork_session_id
        if value.startswith(f"{source_session_id}:"):
            return f"{fork_session_id}{value[len(source_session_id):]}"
    return value


def _runtime_payload(row: CoreRuntimeSession | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "revision": int(row.revision or 0),
        "runtime_state_json": dict(row.runtime_state_json or {}),
        "history_json": list(row.history_json or []),
        "pending_approval_json": dict(row.pending_approval_json or {}),
        "last_event_seq": int(row.last_event_seq or 0),
    }


def _conversation_runtime_payload(
    runtime: CoreRuntimeSession | None,
    *,
    session_id: str,
    history: list[dict[str, Any]],
    boundary_seq: int,
    turn_id: str,
    context_state: dict[str, Any],
) -> dict[str, Any]:
    """Return an idle runtime shell without claiming runtime restoration."""
    source_state = dict((runtime.runtime_state_json if runtime is not None else {}) or {})
    source_metadata = dict(source_state.get("metadata") or {})
    # user:“修”+(保留当前设置，但摘要及上下文计量只能来自选中回合的历史状态)。
    boundary_metadata = context_state.get("metadata") or {}
    for key in ("context_compaction", "context_usage_anchor", "runtime_context_metrics",
                "runtime_context_reported", "movable_system_context", "_context_compaction_run_id"):
        source_metadata.pop(key, None)
        if key in boundary_metadata:
            source_metadata[key] = copy.deepcopy(boundary_metadata[key])
    # These values describe an in-flight or already-completed execution, not
    # reusable conversation state.  Keeping them would falsely revive a tool
    # call, approval, or last-turn bookkeeping after a fallback rollback.
    for key in (
        "turn_id",
        "original_user_message",
        "original_user_turn_id",
        "pending_approval",
        "pending_waiting_request",
        "kernel_steps",
        "failure_diagnosis",
    ):
        source_metadata.pop(key, None)
    source_metadata["conversation_boundary"] = {
        "turn_id": turn_id,
        "mode": "conversation_only",
    }
    return {
        "revision": max(int(getattr(runtime, "revision", 0) or 0) + 1, 1),
        "runtime_state_json": {
            "session_id": session_id,
            "run_id": "",
            "status": "idle",
            "position": str(source_state.get("position") or "idle"),
            "loop_state": "idle",
            "turn_count": int(source_state.get("turn_count") or 0),
            "metadata": source_metadata,
        },
        "history_json": copy.deepcopy(history),
        "pending_approval_json": {},
        "last_event_seq": boundary_seq,
    }


async def _checkpoint_id_at_turn_boundary(
    session_factory: async_sessionmaker,
    *,
    session_id: str,
    turn_id: str,
    conversation_backend: CoreCheckpointConversationBackend,
) -> str:
    """Return a checkpoint immediately before the turn being removed.

    Automatic checkpoints are taken before a user turn.  That is precisely
    the safe full-recovery boundary for rollback, which removes the selected
    complete turn; the event sequence prevents a same-named but later node
    from being selected.
    """
    async with session_factory() as db:
        _, boundary_seq = await conversation_backend.conversation_payload_before_turn(
            db,
            session_id=session_id,
            turn_id=turn_id,
        )
        row = (await db.execute(
            select(CoreCheckpoint.id)
            .join(CoreCheckpointV2, CoreCheckpointV2.id == CoreCheckpoint.id)
            .where(
                CoreCheckpoint.session_id == session_id,
                CoreCheckpoint.status == "ready",
                CoreCheckpointV2.status == "ready",
                CoreCheckpointV2.event_seq == boundary_seq,
            )
            .order_by(CoreCheckpoint.created_at.desc())
            .limit(1)
        )).scalar_one_or_none()
    return str(row or "")


def _projection_payload(state: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(state, dict):
        return None
    return {
        "snapshot_seq": int(state.get("snapshot_seq") or 0),
        "snapshot_json": dict(state),
    }


def _projection_payload_without_turn(
    state: dict[str, Any] | None,
    *,
    excluded_turn_id: str,
    kept_events: list[Any],
) -> dict[str, Any] | None:
    payload = _projection_payload(state)
    if payload is None or not excluded_turn_id:
        return payload
    snapshot = copy.deepcopy(payload.get("snapshot_json") or {})
    CoreAppSnapshotProjector().remove_turns(snapshot, {excluded_turn_id})
    kept_event_ids = {str(event.event_id) for event in kept_events}
    snapshot["seen_event_ids"] = [
        event_id for event_id in list(snapshot.get("seen_event_ids") or []) if str(event_id) in kept_event_ids
    ]
    snapshot_seq = max((int(event.seq or 0) for event in kept_events), default=0)
    snapshot["snapshot_seq"] = snapshot_seq
    core = snapshot.get("core")
    if isinstance(core, dict):
        core["seen_event_ids"] = [
            event_id for event_id in list(core.get("seen_event_ids") or []) if str(event_id) in kept_event_ids
        ]
        core["snapshot_seq"] = snapshot_seq
    return {
        "snapshot_seq": snapshot_seq,
        "snapshot_json": snapshot,
    }


def _app_event_row(payload: dict[str, Any], *, thread_id: str) -> CoreAppEvent:
    created_at_value = payload.get("created_at")
    try:
        created_at = datetime.fromisoformat(str(created_at_value)) if created_at_value else datetime.now()
    except ValueError:
        created_at = datetime.now()
    return CoreAppEvent(
        event_id=str(payload.get("event_id") or uuid.uuid4().hex[:16]),
        thread_id=thread_id,
        seq=int(payload.get("seq") or 0),
        turn_id=str(payload.get("turn_id") or "") or None,
        item_id=str(payload.get("item_id") or "") or None,
        parent_item_id=str(payload.get("parent_item_id") or "") or None,
        client_message_id=str(payload.get("client_message_id") or "") or None,
        method=str(payload.get("method") or ""),
        payload_json=dict(payload.get("payload") or {}),
        workspace_id=str(payload.get("workspace_id") or ""),
        entity_type=str(payload.get("entity_type") or "thread.event"),
        entity_id=str(payload.get("entity_id") or thread_id),
        event_seq=int(payload.get("event_seq") or payload.get("seq") or 0),
        revision=max(0, int(payload.get("revision") or 0)),
        event_type=str(payload.get("event_type") or payload.get("method") or ""),
        created_at=created_at,
    )


def _safe_workspace_path(work_root: Path, relative: str) -> Path:
    candidate = (work_root / relative).resolve()
    if not _is_within(candidate, work_root):
        raise ValueError(f"Checkpoint path escapes workspace: {relative}")
    return candidate


def _is_within(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


__all__ = [
    "CheckpointEdge",
    "CheckpointGraph",
    "CheckpointRef",
    "CheckpointConversationBackend",
    "CHECKPOINT_OPERATION_NAMES",
    "CoreCheckpointCoordinator",
    "CoreCheckpointConversationBackend",
    "ForkConversationResult",
    "RestoreResult",
    "TurnCheckpointCoordinator",
    "register_checkpoint_operations",
]
