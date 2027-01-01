"""Core-owned SQLite storage for standalone Core Agent hosts."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
import json
import logging
import re
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING, Any, Awaitable, Callable
import uuid

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, JSON, LargeBinary, String, Text, UniqueConstraint, delete, event, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, defer, mapped_column


from lamtools_core.event import RunItemEvent
from lamtools_core.runtime import RuntimeState, RuntimeStateConflictError
from lamtools_core.runtime_owner import read_owner, refresh_owner, state_row_is_live
from lamtools_core.runtime.arrange import (
    ArrangeJob,
    ArrangeOccurrence,
    ArrangeStatus,
    ArrangeStore,
    SignalEmission,
    next_arrange_run,
)
from lamtools_core.runtime.arrange_history import (
    ARRANGE_ARCHIVE_DELETE_TRIGGER, LegacyArrangeResult, unpack_legacy_result,
)
from lamtools_core.runtime.goal import Goal, GoalStatus, GoalStore

from .db_pool import (
    DEFAULT_MAX_OVERFLOW,
    DEFAULT_POOL_SIZE,
    DEFAULT_POOL_TIMEOUT,
    WRITE_MAX_OVERFLOW,
    WRITE_POOL_SIZE,
    WRITE_POOL_TIMEOUT,
    InstrumentedAsyncQueuePool,
    PoolTelemetry,
    attach_pool_telemetry,
)
from .event_store import SqlAlchemyAppEventStore
from .persistence_host import AppPersistenceHost
from .project_visuals import DEFAULT_PROJECT_COLOR_KEY, DEFAULT_PROJECT_ICON_KEY
from .rust_db import RustCoreDb, RustDbError, register_rust_db
from .snapshot_store import CoreAppSnapshotProjector, SqlAlchemyThreadSnapshotStore
from .session_actor import SessionActorRegistry
from ..superagent.store import SqlAlchemySuperagentStore
from .sqlite_write import SQLiteWriteCoordinator, configure_sqlite_engine, wal_maintenance_once

if TYPE_CHECKING:
    from .project_store import CoreProjectStore


_logger = logging.getLogger(__name__)


@asynccontextmanager
async def _database_startup_phase(name: str) -> AsyncIterator[None]:
    """Log startup phase timing without including SQL text or parameters."""
    started = perf_counter()
    _logger.info("[startup:database] %s started", name)
    try:
        yield
    except BaseException as exc:
        original = getattr(exc, "orig", exc)
        sqlite_errorname = getattr(original, "sqlite_errorname", None)
        error_label = type(exc).__name__
        if isinstance(sqlite_errorname, str) and sqlite_errorname.isascii():
            error_label = f"{error_label}/{sqlite_errorname}"
        _logger.error(
            "[startup:database] %s failed after %.3fs (%s)",
            name,
            perf_counter() - started,
            error_label,
        )
        raise
    else:
        _logger.info(
            "[startup:database] %s ready in %.3fs",
            name,
            perf_counter() - started,
        )


class CoreDbBase(DeclarativeBase):
    pass


CORE_SCHEMA_VERSION = 3


class CoreDbMetadata(CoreDbBase):
    """Small version/maintenance markers that keep startup work one-shot."""

    __tablename__ = "core_db_metadata"

    key: Mapped[str] = mapped_column(String(256), primary_key=True)
    value: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreWorkspaceIdentity(CoreDbBase):
    """Stable identity for this local Workspace Host.

    It lives in the Core database so moving ``/data`` to another machine does
    not silently create a new Workspace for the same stored work data.
    """

    __tablename__ = "core_workspace_identity"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreAppEvent(CoreDbBase):
    __tablename__ = "core_app_events"
    __table_args__ = (
        UniqueConstraint("thread_id", "seq", name="uq_core_app_events_thread_seq"),
        Index("idx_core_events_client_message", "thread_id", "client_message_id", "seq",
              sqlite_where=text("client_message_id IS NOT NULL")),
        Index("idx_core_events_thread_item_seq", "thread_id", "item_id", "seq",
              sqlite_where=text("item_id IS NOT NULL")),
        # user:“分叉/编辑 稳定性/速度 找优化点进行优化”+(按会话和回合定位首尾事件，无需解码历史)。
        Index("idx_core_events_thread_turn_seq", "thread_id", "turn_id", "seq",
              sqlite_where=text("turn_id IS NOT NULL")),
    )

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    thread_id: Mapped[str] = mapped_column(String(64), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    turn_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    item_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    parent_item_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    client_message_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    method: Mapped[str] = mapped_column(String(100), nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # Canonical event-log fields.  ``seq``/``method`` remain as compatibility
    # aliases for the original Core live protocol; the fields below are the
    # stable sync contract shared by desktop and mobile clients.
    workspace_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False, default="thread.event")
    entity_id: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    event_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    event_type: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreThreadSnapshot(CoreDbBase):
    __tablename__ = "core_thread_snapshots"

    thread_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    snapshot_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    active_turn_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    # user:“宿主能力补齐和接口完善与文档更新”+(桌面本地置顶顺序归原会话行持久化，不写回大型快照JSON)。
    workspace_pin_order: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # user:“复用原宿主权威”+(项目内会话手动顺序保存在Core原会话行，隐藏会话槽位也一并保留)。
    workspace_session_order: Mapped[int | None] = mapped_column(Integer, nullable=True)
    snapshot_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


@event.listens_for(CoreThreadSnapshot, "before_insert")
@event.listens_for(CoreThreadSnapshot, "before_update")
def _sync_snapshot_active_turn_index(_mapper: Any, _connection: Any, target: CoreThreadSnapshot) -> None:
    """Keep crash-recovery lookup data correct for every snapshot write path."""
    from .queue_state import latest_active_turn_id

    payload = target.snapshot_json if isinstance(target.snapshot_json, dict) else {}
    target.active_turn_id = latest_active_turn_id(payload)


class CoreThreadSnapshotItem(CoreDbBase):
    """One row per snapshot item (incremental projection).

    The thread snapshot's items live here instead of inside
    ``CoreThreadSnapshot.snapshot_json`` so a streaming part event only
    upserts the changed item row instead of rewriting the whole thread
    JSON (1.3-2.3s on 55MB threads). ``seq`` is the first-event seq anchor
    that keeps item_order equal to production order.
    """

    __tablename__ = "core_thread_snapshot_items"

    thread_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    item_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # user:“规划并实现”+(记录条目类型供大纲索引直查，避免全量读大JSON文本)
    item_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    item_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)

    __table_args__ = (
        Index("idx_core_snapshot_items_thread_seq", "thread_id", "seq"),
        Index("idx_core_snapshot_items_thread_type_seq", "thread_id", "item_type", "seq"),
    )


class CoreThreadOutline(CoreDbBase):
    """Derived outline cache shared with the native DB implementation.

    Register it in metadata so startup repairs a missing table even when
    the recorded schema version is already current. Match the native schema.
    """

    __tablename__ = "core_thread_outlines"

    thread_id: Mapped[str] = mapped_column(Text, primary_key=True)
    char_limit: Mapped[int] = mapped_column(Integer, primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot_seq: Mapped[int] = mapped_column(Integer, nullable=False)
    outline_json: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[float] = mapped_column(Float, nullable=False)


class CoreThreadSnapshotArtifact(CoreDbBase):
    # user:“嗯”+(拆出 core.artifacts 登记表独立增量存盘，避免流式写入反复重写整块十多 MB 的 snapshot_json)

    __tablename__ = "core_thread_snapshot_artifacts"

    thread_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    artifact_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    artifact_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreThreadSnapshotTurn(CoreDbBase):
    # user:“嗯”+(拆出 turns 元数据独立按回合增量存盘，仅更新当前活动回合，免重写全量历史回合)

    __tablename__ = "core_thread_snapshot_turns"

    thread_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    turn_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    core_turn_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    app_turn_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)

    __table_args__ = (
        Index("idx_core_snapshot_turns_status", "thread_id", "status"),
        Index(
            "idx_core_snapshot_turns_latest_completed", "thread_id", "seq", "turn_id",
            sqlite_where=text("status IN ('completed', 'done')"),
        ),
    )


class CoreRuntimeSession(CoreDbBase):
    __tablename__ = "core_runtime_sessions"

    thread_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    runtime_state_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    history_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    pending_approval_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    last_event_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreTurnControl(CoreDbBase):
    """Authoritative read model for one logical turn.

    The event log remains the immutable truth; this row is the indexed,
    compare-and-set friendly projection the turn coordinator reads before it
    applies a control intent.
    """

    __tablename__ = "core_turn_control"
    __table_args__ = (Index("idx_core_turn_control_thread", "thread_id", "updated_seq"),)

    turn_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    thread_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    epoch: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    active_run_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    waiting_reason: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    waiting_on_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreTurnRun(CoreDbBase):
    """One execution attempt of a logical turn."""

    __tablename__ = "core_turn_runs"
    __table_args__ = (
        Index("idx_core_turn_runs_turn", "turn_id", "attempt"),
        UniqueConstraint("turn_id", "attempt", name="uq_core_turn_runs_attempt"),
    )

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    turn_id: Mapped[str] = mapped_column(String(128), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    epoch: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="created")
    started_at_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ended_at_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    payload_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreTurnInteraction(CoreDbBase):
    """One user-facing decision: approval, question, clarification or plan."""

    __tablename__ = "core_turn_interactions"
    __table_args__ = (
        Index("idx_core_interactions_turn", "turn_id", "status"),
        Index("idx_core_interactions_thread", "thread_id", "status"),
        Index("idx_core_interactions_legacy", "legacy_request_id"),
        Index("idx_core_interactions_expiry", "status", "expires_at_ms"),
    )

    interaction_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    thread_id: Mapped[str] = mapped_column(String(64), nullable=False)
    turn_id: Mapped[str] = mapped_column(String(128), nullable=False)
    run_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    scope: Mapped[str] = mapped_column(String(128), nullable=False, default="main")
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="approval")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="open")
    tool_call_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    legacy_request_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    title: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    body: Mapped[str] = mapped_column(String(8192), nullable=False, default="")
    context_text: Mapped[str] = mapped_column(String(8192), nullable=False, default="")
    facts_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    options_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    default_answer_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    answer_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    expires_at_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    claim_token: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    resolved_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class CoreTurnIntent(CoreDbBase):
    """A durable request to change a turn's control state."""

    __tablename__ = "core_turn_intents"
    __table_args__ = (
        Index("idx_core_turn_intents_turn", "turn_id", "created_at_ms"),
        Index("idx_core_turn_intents_status", "status", "created_at_ms"),
    )

    intent_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    thread_id: Mapped[str] = mapped_column(String(64), nullable=False)
    turn_id: Mapped[str] = mapped_column(String(128), nullable=False)
    expected_epoch: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    payload_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    applied_at_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreTurnJob(CoreDbBase):
    """A durable continuation job consumed by the per-session turn worker."""

    __tablename__ = "core_turn_jobs"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_core_turn_jobs_idempotency"),
        Index("idx_core_turn_jobs_pending", "status", "available_at_ms"),
        Index("idx_core_turn_jobs_turn", "turn_id", "created_at_ms"),
    )

    job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    thread_id: Mapped[str] = mapped_column(String(64), nullable=False)
    turn_id: Mapped[str] = mapped_column(String(128), nullable=False)
    run_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    idempotency_key: Mapped[str] = mapped_column(String(256), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    available_at_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    created_at_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreAgentRun(CoreDbBase):
    """One delegated member execution."""

    __tablename__ = "core_agent_runs"
    __table_args__ = (
        Index("idx_core_agent_runs_parent", "parent_turn_id", "name"),
        Index("idx_core_agent_runs_live", "status", "lease_until_ms"),
    )

    agent_run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    parent_thread_id: Mapped[str] = mapped_column(String(64), nullable=False)
    parent_turn_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    parent_run_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    type: Mapped[str] = mapped_column(String(32), nullable=False, default="execute")
    model_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    reasoning_level: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="idle")
    lease_until_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sub_session_id: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    source_call_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    source_run_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    source_turn_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    summary: Mapped[str] = mapped_column(String(8192), nullable=False, default="")
    started_at_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed_at_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    elapsed_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    payload_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreHandoffContext(CoreDbBase):
    """Latest provider-neutral context captured at the model boundary.

    This is separate from ``core_runtime_sessions`` so the runtime state
    schema remains stable and the handoff payload can never be mistaken for
    resumable process state.  Only the latest context per thread is needed;
    the full historical transcript remains in the fact tables.
    """

    __tablename__ = "core_handoff_contexts"

    thread_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    context_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreHistoryEntry(CoreDbBase):
    """Incremental conversation history — one row per message (append-only).

    Replaces the monolithic ``history_json`` blob on ``CoreRuntimeSession``.
    Old sessions are migrated lazily: ``get_history`` falls back to the blob
    when no rows exist yet, and ``append_history`` migrates the blob on first
    append.
    """

    __tablename__ = "core_history_entries"
    __table_args__ = (
        UniqueConstraint("thread_id", "seq", name="uq_core_history_thread_seq"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    thread_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    # Per-message revision used by Local-First snapshots. History rows are
    # append-only, so the stable sequence is also a safe migration fallback.
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    message_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreSundayHistoryArchive(CoreDbBase):
    """Durable, read-only previous Sunday conversations; independent of live projection."""
    __tablename__ = "core_sunday_history_archives"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    thread_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    item_count: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    history_json: Mapped[list] = mapped_column(JSON, nullable=False)
    runtime_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    handoff_json: Mapped[dict] = mapped_column(JSON, nullable=False)


class CoreDialogueRecord(CoreDbBase):
    """Append-only control records for one thread's dialogue log.

    Compaction and rollback change which slice of a thread's history the model
    sees.  Both currently do that by rewriting the history rows in place, which
    leaves no durable trace of *what* was folded or *which* suffix was detached.
    These rows record that trace: one per compaction and one per rollback.

    The table is append-only and is never rewritten by compaction, rollback or
    checkpoint pruning.  ``seq`` is monotonic per thread, so the records replay
    in the order they were produced.  ``branch_epoch`` is the branch generation
    the record belongs to (a rollback's record carries the *new* epoch).
    """

    __tablename__ = "core_dialogue_records"
    __table_args__ = (
        UniqueConstraint("thread_id", "seq", name="uq_core_dialogue_records_thread_seq"),
        Index("idx_core_dialogue_records_thread_seq", "thread_id", "seq"),
        Index("idx_core_dialogue_records_kind", "thread_id", "kind"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    thread_id: Mapped[str] = mapped_column(String(64), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    branch_epoch: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    watermark: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    record_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


async def append_dialogue_record_in_session(
    db: Any,
    session_id: str,
    *,
    kind: str,
    record: dict[str, Any],
    branch_epoch: int = 0,
    watermark: int = 0,
) -> int:
    """Append a control record inside an existing session/transaction.

    Used by the rollback path, which must land its marker atomically with the
    truncation it describes.  The runtime-state store's
    :meth:`SqlAlchemyRuntimeStateStore.append_dialogue_record` is the
    standalone-session equivalent for the compaction path.
    """
    max_seq = int(
        (
            await db.execute(
                select(func.coalesce(func.max(CoreDialogueRecord.seq), 0)).where(
                    CoreDialogueRecord.thread_id == session_id
                )
            )
        ).scalar_one()
    )
    next_seq = max_seq + 1
    db.add(
        CoreDialogueRecord(
            id=uuid.uuid4().hex,
            thread_id=session_id,
            seq=next_seq,
            kind=str(kind or ""),
            branch_epoch=max(0, int(branch_epoch)),
            watermark=max(0, int(watermark)),
            record_json=_json_safe(dict(record or {})),
            created_at=datetime.now(),
        )
    )
    return next_seq


class CoreGoal(CoreDbBase):
    __tablename__ = "core_goals"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    thread_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    objective: Mapped[str] = mapped_column(String, nullable=False)
    completion_criteria_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    status_reason: Mapped[str] = mapped_column(String, nullable=False, default="")
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CorePlan(CoreDbBase):
    """A retired plan package row (方案), kept so old data stays on disk.

    Plans moved to markdown files in the project's 「方案/」 folder on
    2026-09-30; nothing writes here any more and nothing reads it in product.
    """

    __tablename__ = "core_plans"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False, default="")
    title: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False, default="draft")
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    package_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CorePlanRevision(CoreDbBase):
    """A retired plan revision row — kept alongside `core_plans` for old data."""

    __tablename__ = "core_plan_revisions"

    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    plan_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    package_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CoreArrangeJob(CoreDbBase):
    __tablename__ = "core_arrange_jobs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    thread_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    source_thread_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False, default="")
    work_root: Mapped[str] = mapped_column(String(2048), index=True, nullable=False, default="")
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    operation: Mapped[str] = mapped_column(String(128), nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    trigger_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    title: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    session_strategy: Mapped[str] = mapped_column(String(16), nullable=False, default="new")
    model_id: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    observer_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True, nullable=True)
    run_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_runs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    occurrence_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    lease_owner: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fencing_token: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # user:“租约 fencing 与旧执行隔离”+(每次领取一个随机执行标识，
    # 旧执行凭它被拒，审计也能按它串起一次具体执行)。
    execution_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    checkpoint_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    last_error: Mapped[str] = mapped_column(String, nullable=False, default="")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CoreSuperagentRecord(CoreDbBase):
    """Super-agent 的通用记录表。

    user:“实现 Source、Policy、Eval、Ticket、Assignment、独立 Worktree 和可靠结果交付”
    +(inbox / ticket / assignment / effect / audit 都用 (kind, id) 一张表承载，
    这样去重与幂等直接用主键表达，不必给每类对象单独改既有表结构)。
    """

    __tablename__ = "core_superagent_records"

    kind: Mapped[str] = mapped_column(String(32), primary_key=True)
    id: Mapped[str] = mapped_column(String(256), primary_key=True)
    payload_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CoreObserverLifecycle(CoreDbBase):
    """观察器生命周期。

    user:“Observer 正常退出与失败重启策略”+(正常退出必须落成持久终态，
    否则宿主重启后 reconcile 会把它当 desired 又拉起来，形成热循环)。
    """

    __tablename__ = "core_observer_lifecycle"

    observer_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    desired_state: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    restart_policy: Mapped[str] = mapped_column(String(16), nullable=False, default="always")
    last_exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_exit_reason: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    restart_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_retry_at: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    last_started_at: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    last_stopped_at: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    last_pid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False, default="")


class CoreArrangeSignal(CoreDbBase):
    __tablename__ = "core_arrange_signals"

    event_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(256), index=True, nullable=False)
    envelope_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CoreArrangeOccurrence(CoreDbBase):
    __tablename__ = "core_arrange_occurrences"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    signal_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False, default="")
    signal_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str] = mapped_column(String, nullable=False, default="")
    result_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CoreArrangeResultArchive(CoreDbBase):
    """Lossless legacy result, created only by explicit offline maintenance."""

    __tablename__ = "core_arrange_result_archive"
    occurrence_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("core_arrange_occurrences.id", ondelete="CASCADE"), primary_key=True
    )
    compressed: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    original_size: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256_hex: Mapped[str] = mapped_column(String(64), nullable=False)


class CoreCheckpoint(CoreDbBase):
    __tablename__ = "core_checkpoints"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    root_session_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    graph_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    parent_checkpoint_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    edge_kind: Mapped[str] = mapped_column(String(32), nullable=False, default="checkpoint")
    reason: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    label: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    session_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    turn_id: Mapped[str] = mapped_column(String(128), nullable=False)
    actor_kind: Mapped[str] = mapped_column(String(32), nullable=False, default="main")
    work_root: Mapped[str] = mapped_column(String(2048), nullable=False)
    manifest_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    conversation_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ready")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreSyncChange(CoreDbBase):
    """Global, append-only cursor used by Local-First mobile clients.

    ``core_app_events`` intentionally has a sequence per thread because the
    desktop live protocol orders a conversation that way. Mobile sync needs a
    single cursor across projects, threads and runtime changes, so it gets a
    separate journal. Rows are never updated in place; deletions are recorded
    as tombstones in ``entity_json``.
    """

    __tablename__ = "core_sync_changes"
    __table_args__ = (
        # user:“在这一次的更新中，自动把之前的数据库进行一遍去重和缩小”+(运行时状态是
        # 状态而不是历史：写入侧按 entity 覆盖时需要一个索引才能 O(log n) 找到旧行，
        # 否则每次保存都要扫全表。旧库由 maintenance compact-sync-journal 建这个索引。)
        Index("idx_core_sync_changes_entity", "entity_type", "entity_id", "seq"),
    )

    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    change_id: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    workspace_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False, default="")
    entity_type: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    event_type: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    operation: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(256), index=True, nullable=False)
    thread_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False, default="")
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    entity_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreCheckpointV2(CoreDbBase):
    """Metadata-only checkpoint index.

    Unlike ``core_checkpoints``, this table never contains a serialized
    conversation, event list, snapshot, or history blob.  The sequence
    numbers point back to the append-only fact tables and are sufficient to
    reconstruct a conversation at restore/export time.
    """

    __tablename__ = "core_checkpoints_v2"
    __table_args__ = (
        Index("idx_core_checkpoints_v2_root_created", "root_session_id", "created_at"),
        Index("idx_core_checkpoints_v2_session_created", "session_id", "created_at"),
        Index("idx_core_checkpoints_v2_parent", "parent_checkpoint_id"),
        Index("idx_core_checkpoints_v2_turn", "turn_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    root_session_id: Mapped[str] = mapped_column(String(128), nullable=False)
    session_id: Mapped[str] = mapped_column(String(128), nullable=False)
    parent_checkpoint_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    turn_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    actor_kind: Mapped[str] = mapped_column(String(32), nullable=False, default="main")
    reason: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ready")
    event_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    history_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    runtime_state_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    base_checkpoint_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    is_base_snapshot: Mapped[bool] = mapped_column(nullable=False, default=False)
    workspace_manifest_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreCheckpointV2Materialized(CoreDbBase):
    """Checkpoint-local recovery material for migrated legacy branches.

    The append-only fact tables are authoritative for new checkpoints, but
    old checkpoints were captured while those tables were mutable (rollback,
    fork, and compaction could replace the rows at the same sequence).  This
    small, explicit base snapshot keeps only the data needed to recover such a
    historical branch after ``CoreCheckpoint.conversation_json`` is cleared.
    It is deliberately separate from the legacy row and is never read as a
    fallback once the V2 row has been materialized.
    """

    __tablename__ = "core_checkpoint_v2_materialized"

    checkpoint_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    runtime_present: Mapped[bool] = mapped_column(nullable=False, default=False)
    runtime_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    history_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    projection_present: Mapped[bool] = mapped_column(nullable=False, default=False)
    projection_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    events_present: Mapped[bool] = mapped_column(nullable=False, default=False)
    events_json: Mapped[list | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreCheckpointV2SessionMessages(CoreDbBase):
    """Checkpoint-local copy of the small session-store message list.

    These records are separate from the event projection because the legacy
    session adapter allowed UI messages to be written directly into the
    snapshot.  Keeping this list here preserves that API without copying the
    large event-derived projection into every new V2 checkpoint.
    """

    __tablename__ = "core_checkpoint_v2_session_messages"

    checkpoint_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    messages_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreCheckpointV2SessionHistory(CoreDbBase):
    """Exact LLM history captured at a V2 checkpoint boundary.

    Normally history can be read from ``core_history_entries`` by watermark.
    This compact boundary record also covers older/runtime-only sessions whose
    history had not yet been promoted to that table when the checkpoint was
    created.
    """

    __tablename__ = "core_checkpoint_v2_session_history"

    checkpoint_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    history_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreCheckpointAttachmentRef(CoreDbBase):
    __tablename__ = "core_checkpoint_attachment_refs"
    checkpoint_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    attachment_id: Mapped[str] = mapped_column(String(64), primary_key=True)


class CoreCheckpointBlobRef(CoreDbBase):
    """旧：检查点备份的 blob 引用。备份不再记录，这里只留历史数据。"""

    __tablename__ = "core_checkpoint_blob_refs"
    checkpoint_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    blob_hash: Mapped[str] = mapped_column(String(64), primary_key=True)


class CoreWorkspaceManifest(CoreDbBase):
    """旧：检查点的文件清单。文件不再做回档备份，这里只留历史数据。"""

    __tablename__ = "core_workspace_manifests"

    hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    entries_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreCheckpointBlob(CoreDbBase):
    """旧：内容寻址的备份 blob。文件与成果都不再记历史版本，这里只留历史数据。"""

    __tablename__ = "core_checkpoint_blobs"

    hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_path: Mapped[str] = mapped_column(String(2048), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreRestoreOperation(CoreDbBase):
    __tablename__ = "core_restore_operations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    root_session_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    target_checkpoint_id: Mapped[str] = mapped_column(String(64), nullable=False)
    undo_checkpoint_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="prepared")
    error: Mapped[str] = mapped_column(String(2048), nullable=False, default="")
    scope: Mapped[str] = mapped_column(String(32), nullable=False, default="all")
    derived_checkpoint_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreProject(CoreDbBase):
    __tablename__ = "core_projects"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    work_root: Mapped[str] = mapped_column(String(2048), unique=True, nullable=False)
    icon_key: Mapped[str] = mapped_column(
        String(32), nullable=False, default=DEFAULT_PROJECT_ICON_KEY
    )
    color_key: Mapped[str] = mapped_column(
        String(32), nullable=False, default=DEFAULT_PROJECT_COLOR_KEY
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=datetime.now,
        onupdate=datetime.now,
        nullable=False,
    )


class CoreAttachment(CoreDbBase):
    __tablename__ = "core_attachments"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(255), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    storage_path: Mapped[str] = mapped_column(String(2048), nullable=False)
    preview_type: Mapped[str] = mapped_column(String(32), nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreArtifact(CoreDbBase):
    """一份成果的当前身份与出处；内容就是路径上的那个文件（或上传原件）。"""

    __tablename__ = "core_artifacts"
    __table_args__ = (
        UniqueConstraint("project_id", "normalized_path", name="uq_core_artifact_project_path"),
        Index("idx_core_artifacts_project_created", "project_id", "created_at"),
        Index("idx_core_artifacts_turn_receipts", "project_id", "thread_id", "turn_id", "deleted", "created_at", "id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False, default="")
    work_root: Mapped[str] = mapped_column(String(2048), nullable=False, default="")
    normalized_path: Mapped[str] = mapped_column(String(2048), nullable=False)
    kind: Mapped[str] = mapped_column(String(64), nullable=False, default="file")
    mime_type: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    name: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    path: Mapped[str] = mapped_column(String(2048), nullable=False)
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="agent_generated")
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="deliverable")
    prompt: Mapped[str] = mapped_column(String, nullable=False, default="")
    parent_ids_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    children_ids_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    latest_revision_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    revision_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    thread_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False, default="")
    turn_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    item_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    provenance_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    # 资料库的用户状态：收藏，以及归档到哪一层（空串 = 未归档）。
    favorite: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    folder: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    # 检索键与质量评价：标签是自由字符串，评分 0 到 5，0 表示未评。
    tags_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    rating: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # user:“素材必须自带用法”“用完没有痕迹”+(取用要能直接落地，用过要留痕：
    # 用法三行存在 usage_json；次数、最后使用时间、使用位置分开存，排序与展示都要用)。
    usage_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    usage_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    used_in_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    deleted: Mapped[bool] = mapped_column(nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreArtifactRevision(CoreDbBase):
    """旧：成果的历史版本。成果不再记版本，这里只留历史数据。"""

    __tablename__ = "core_artifact_revisions"
    __table_args__ = (
        UniqueConstraint("artifact_id", "source_event_id", name="uq_core_artifact_revision_event"),
        Index("idx_core_artifact_revisions_artifact_created", "artifact_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    artifact_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    blob_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    mime_type: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    metadata_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    project_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False, default="")
    thread_id: Mapped[str] = mapped_column(String(128), index=True, nullable=False, default="")
    turn_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    item_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    source_event_id: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    restored_from_revision_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreArtifactAlias(CoreDbBase):
    __tablename__ = "core_artifact_aliases"
    alias: Mapped[str] = mapped_column(String(2048), primary_key=True)
    artifact_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreFileAsset(CoreDbBase):
    """Library 为本机文件附加的管理信息。

    user:“任何被索引的文件，都可以在 Library 中搜索和浏览；用户对某个文件
    执行收藏、评分、添加标签等操作后，Library 为其建立管理记录。不需要复制
    原文件，也不需要改变原文件的位置”+(全盘搜索命中不落库，只有用户真正
    管理过的文件才有这一行；身份优先用卷序列号 + 文件 ID，移动/重命名后
    仍然指向同一份文件，取不到句柄时才退回路径指纹)。
    """

    __tablename__ = "core_file_assets"
    __table_args__ = (
        UniqueConstraint("identity_key", name="uq_core_file_assets_identity"),
        Index("idx_core_file_assets_path_key", "path_key"),
        Index("idx_core_file_assets_missing", "missing"),
        Index("idx_core_file_assets_updated", "updated_at"),
    )

    asset_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # 文件身份：NTFS 上是 "<卷序列号>:<文件ID>"；弱身份时是 "path:<路径哈希>"。
    identity_key: Mapped[str] = mapped_column(String(160), nullable=False)
    identity_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="fileid")
    volume_serial: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    file_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    # 当前位置：路径只表示"现在在哪"，不是身份。
    path: Mapped[str] = mapped_column(String(2048), nullable=False, default="")
    path_key: Mapped[str] = mapped_column(String(2048), nullable=False, default="")
    name: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    extension: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    mtime_ns: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_dir: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Library 的用户状态。
    display_name: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    favorite: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    rating: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tags_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    note: Mapped[str] = mapped_column(String(4096), nullable=False, default="")
    # 离线/缺失：保留记录与元数据，不因为磁盘拔掉就删资产。
    missing: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    missing_since: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreFileCollection(CoreDbBase):
    """普通集合与智能集合共用一张表；智能集合的查询条件存在 query_json。"""

    __tablename__ = "core_file_collections"
    __table_args__ = (
        UniqueConstraint("name", name="uq_core_file_collections_name"),
    )

    collection_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")
    query_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreFileCollectionItem(CoreDbBase):
    __tablename__ = "core_file_collection_items"
    __table_args__ = (
        UniqueConstraint("collection_id", "asset_id", name="uq_core_file_collection_item"),
        Index("idx_core_file_collection_items_asset", "asset_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    collection_id: Mapped[str] = mapped_column(String(64), nullable=False)
    asset_id: Mapped[str] = mapped_column(String(64), nullable=False)
    added_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class CoreCheckpointArtifactRef(CoreDbBase):
    """旧：检查点指向成果版本的指针。成果不再记版本，这里只留历史数据。"""

    __tablename__ = "core_checkpoint_artifact_refs"
    checkpoint_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    artifact_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    revision_id: Mapped[str] = mapped_column(String(64), nullable=False)


def _has_pending_decision(payload: Any, pending_payload: Any) -> bool:
    """Whether a session is parked on something only the user can answer."""
    sources = [payload.get("metadata") if isinstance(payload, dict) else None, pending_payload]
    for source in sources:
        if not isinstance(source, dict):
            continue
        if source.get("pending_approval"):
            return True
        if source.get("pending_waiting_request"):
            return True
    return False


class SqlAlchemyRuntimeStateStore:
    def __init__(
        self,
        session_factory: async_sessionmaker,
        write_coordinator: SQLiteWriteCoordinator,
        *,
        sync_journal: Any | None = None,
        sync_publisher: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        rust_db: RustCoreDb | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.write_coordinator = write_coordinator
        self._sync_journal = sync_journal
        self._sync_publisher = sync_publisher
        self._rust_db = rust_db
        self._patch_locks: dict[str, asyncio.Lock] = {}
        # 旧库可能还没有 idx_core_sync_changes_entity；没有索引时退回追加式写入，
        # 不拿每次保存扫全表去换“一定合并”。
        self._runtime_journal_index_ready: bool | None = None

    def _active_rust_db(self) -> RustCoreDb | None:
        if self._rust_db is not None and self._rust_db.is_active:
            return self._rust_db
        return None

    def _patch_lock(self, session_id: str) -> asyncio.Lock:
        lock = self._patch_locks.get(session_id)
        if lock is None:
            lock = asyncio.Lock()
            self._patch_locks[session_id] = lock
        return lock

    def set_sync_publisher(self, publisher: Callable[[dict[str, Any]], Awaitable[None]] | None) -> None:
        self._sync_publisher = publisher

    async def _publish_sync_change(self, change_id: str | None) -> None:
        # user:“失败点是读取 sync 变更”+(运行状态提交后，通知读取失败不能让执行路径报写入失败)。
        from .sync_notifications import publish_committed_changes
        await publish_committed_changes(self._sync_journal, self._sync_publisher, [change_id] if change_id else [])

    async def get(self, session_id: str) -> RuntimeState | None:
        rust_db = self._active_rust_db()
        if rust_db is not None:
            # user:“加载/切换/多会话多 agent 同时读写”+(运行时状态读取走 Rust 原生读连接池，避免 SQLAlchemy 连接池竞争)。
            row = await rust_db.call("runtime_get", {"session_id": session_id})
            if not row or not row.get("found"):
                return None
            return _state_from_payload_dict(
                session_id,
                int(row.get("revision") or 0),
                row.get("runtime_state_json"),
                row.get("pending_approval_json"),
            )
        async with self.session_factory() as db:
            row = await db.get(CoreRuntimeSession, session_id)
        if row is None:
            return None
        return _state_from_row(row)

    async def patch(
        self,
        session_id: str,
        mutate: Callable[[RuntimeState], None | bool],
    ) -> RuntimeState | None:
        """Load-mutate-save one state row inside the write transaction.

        The ordinary ``get`` + ``save`` pair is optimistic: a second writer can
        land between them, and a stale state can then be *adopted* over the
        newer one when the row is no longer live.  Pause/cancel settle paths
        need a read-modify-write that cannot interleave, so this method does the
        whole cycle under the SQLite write coordinator.
        """
        rust_db = self._active_rust_db()
        if rust_db is not None:
            async with self._patch_lock(session_id):
                row = await rust_db.call("runtime_get", {"session_id": session_id})
                if not row or not row.get("found"):
                    return None
                expected_revision = int(row.get("revision") or 0)
                state = _state_from_payload_dict(
                    session_id,
                    expected_revision,
                    row.get("runtime_state_json"),
                    row.get("pending_approval_json"),
                )
                if mutate(state) is False:
                    return None
                refresh_owner(state.metadata)
                state_payload, pending_payload = _runtime_state_payloads(state)
                now = datetime.now()
                now_str = now.strftime("%Y-%m-%d %H:%M:%S.%f")
                try:
                    res = await rust_db.call(
                        "runtime_cas_patch",
                        {
                            "session_id": session_id,
                            "expected_revision": expected_revision,
                            "state_payload": state_payload,
                            "pending_payload": pending_payload,
                            "last_event_seq": _last_event_seq(state),
                            "emit_sync": self._sync_journal is not None,
                            "workspace_id": getattr(self._sync_journal, "workspace_id", "") if self._sync_journal is not None else "",
                            "change_id": f"sync_{uuid.uuid4().hex}",
                            "now_str": now_str,
                            "updated_iso": now.isoformat(),
                        },
                    )
                except RustDbError as exc:
                    if exc.code == "conflict":
                        raise RuntimeStateConflictError(str(exc)) from exc
                    raise
                setattr(state, "_runtime_store_revision", int(res.get("revision") or expected_revision + 1))
                return state

        def write(db: Any):
            async def action() -> RuntimeState | None:
                row = await db.get(CoreRuntimeSession, session_id)
                if row is None:
                    return None
                state = _state_from_row(row)
                if mutate(state) is False:
                    return None
                refresh_owner(state.metadata)
                state_payload, pending_payload = _runtime_state_payloads(state)
                next_revision = int(row.revision or 0) + 1
                now = datetime.now()
                result = await db.execute(
                    update(CoreRuntimeSession)
                    .where(
                        CoreRuntimeSession.thread_id == session_id,
                        CoreRuntimeSession.revision == int(row.revision or 0),
                    )
                    .values(
                        revision=next_revision,
                        runtime_state_json=state_payload,
                        pending_approval_json=pending_payload,
                        last_event_seq=_last_event_seq(state),
                        updated_at=now,
                    )
                )
                if result.rowcount != 1:
                    raise RuntimeStateConflictError(
                        f"Runtime state revision conflict for {session_id}"
                    )
                await self._append_runtime_change(db, state, state_payload, pending_payload, now)
                setattr(state, "_runtime_store_revision", next_revision)
                return state

            return action()

        return await self.write_coordinator.run(write)

    async def save(self, state: RuntimeState) -> None:
        change_id = await self._save(state, history=None)
        await self._publish_sync_change(change_id)

    async def get_history(self, session_id: str, *, after_seq: int = 0) -> list[dict[str, Any]]:
        rust_db = self._active_rust_db()
        if rust_db is not None:
            return await rust_db.call(
                "runtime_get_history",
                {"session_id": session_id, "after_seq": int(after_seq)},
            )
        async with self.session_factory() as db:
            stmt = (
                select(CoreHistoryEntry)
                .where(CoreHistoryEntry.thread_id == session_id)
                .order_by(CoreHistoryEntry.seq.asc())
            )
            if after_seq > 0:
                stmt = stmt.where(CoreHistoryEntry.seq > after_seq)
            rows = (await db.execute(stmt)).scalars().all()
            if rows:
                return [dict(row.message_json) for row in rows]
            # Fallback: old monolithic blob (pre-migration)
            row = await db.get(CoreRuntimeSession, session_id)
        if row is None or not isinstance(row.history_json, list):
            return []
        return _json_safe(row.history_json)

    async def read_history_page(self, session_id: str, *, after_seq: int = 0, limit: int = 200) -> list[dict[str, Any]]:
        # user:“上下文应当能够被精确召回”+(使用会话与序号索引限制读取数量，召回被压缩视图隐藏的原文)。
        if type(after_seq) is not int or after_seq < 0 or type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("Invalid history page bounds")
        rust_db = self._active_rust_db()
        if rust_db is not None:
            return await rust_db.call(
                "runtime_read_history_page",
                {"session_id": session_id, "after_seq": after_seq, "limit": limit},
            )
        async with self.session_factory() as db:
            rows = (await db.execute(
                select(CoreHistoryEntry).where(
                    CoreHistoryEntry.thread_id == session_id, CoreHistoryEntry.seq > after_seq,
                ).order_by(CoreHistoryEntry.seq.asc()).limit(limit)
            )).scalars().all()
            if rows:
                return [{**row.message_json, "metadata": {**(row.message_json.get("metadata") or {}), "history_seq": row.seq}} for row in rows]
            # An exhausted modern archive must not fall back to an old blob.
            existing = await db.scalar(select(CoreHistoryEntry.seq).where(CoreHistoryEntry.thread_id == session_id).limit(1))
            if existing is not None:
                return []
            # Legacy blobs are also projected in SQLite, so one recall does
            # not materialize a whole old conversation in Python memory.
            legacy_rows = (await db.execute(text(
                "SELECT CAST(j.key AS INTEGER) + 1 AS seq, j.value AS message "
                "FROM core_runtime_sessions AS s, json_each(s.history_json) AS j "
                "WHERE s.thread_id = :sid AND CAST(j.key AS INTEGER) >= :after_seq "
                "ORDER BY CAST(j.key AS INTEGER) LIMIT :page_limit"
            ), {"sid": session_id, "after_seq": after_seq, "page_limit": limit})).all()
            result = []
            for seq, value in legacy_rows:
                row = json.loads(value) if isinstance(value, str) else value
                if isinstance(row, dict):
                    result.append({**row, "metadata": {**(row.get("metadata") or {}), "history_seq": seq}})
            return result

    async def save_checkpoint(self, state: RuntimeState, history: list[dict[str, Any]]) -> None:
        change_id = await self._save(state, history=history)
        await self._publish_sync_change(change_id)

    async def history_max_seq(self, session_id: str) -> int:
        rust_db = self._active_rust_db()
        if rust_db is not None:
            res = await rust_db.call("runtime_history_max_seq", {"session_id": session_id})
            return int(res.get("max_seq") or 0)
        async with self.session_factory() as db:
            result = await db.execute(
                select(func.coalesce(func.max(CoreHistoryEntry.seq), 0)).where(
                    CoreHistoryEntry.thread_id == session_id
                )
            )
            return int(result.scalar_one())

    async def append_dialogue_record(
        self,
        session_id: str,
        *,
        kind: str,
        record: dict[str, Any],
        branch_epoch: int = 0,
        watermark: int = 0,
    ) -> int:
        """Append one control record to a thread's dialogue log.

        ``seq`` is allocated per thread inside the same write transaction as the
        insert, so concurrent appends cannot collide or reorder.  This is a pure
        addition: it never rewrites history rows, events or snapshots, which is
        what lets it be written alongside the existing compaction/rollback
        behaviour without changing it.
        """
        rust_db = self._active_rust_db()
        if rust_db is not None:
            res = await rust_db.call(
                "runtime_append_dialogue_record",
                {
                    "session_id": session_id,
                    "id": uuid.uuid4().hex,
                    "kind": str(kind or ""),
                    "branch_epoch": max(0, int(branch_epoch)),
                    "watermark": max(0, int(watermark)),
                    "record": _json_safe(dict(record or {})),
                    "now_str": datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f"),
                },
            )
            return int(res.get("seq") or 0)

        async def write(db: Any) -> int:
            max_seq = int(
                (
                    await db.execute(
                        select(func.coalesce(func.max(CoreDialogueRecord.seq), 0)).where(
                            CoreDialogueRecord.thread_id == session_id
                        )
                    )
                ).scalar_one()
            )
            next_seq = max_seq + 1
            db.add(
                CoreDialogueRecord(
                    id=uuid.uuid4().hex,
                    thread_id=session_id,
                    seq=next_seq,
                    kind=str(kind or ""),
                    branch_epoch=max(0, int(branch_epoch)),
                    watermark=max(0, int(watermark)),
                    record_json=_json_safe(dict(record or {})),
                    created_at=datetime.now(),
                )
            )
            return next_seq

        return await self.write_coordinator.run(write)

    async def list_dialogue_records(self, session_id: str) -> list[dict[str, Any]]:
        """Read a thread's control records in append order."""
        rust_db = self._active_rust_db()
        if rust_db is not None:
            rows = await rust_db.call(
                "runtime_list_dialogue_records",
                {"session_id": session_id},
            )
            return [
                {
                    "seq": int(r.get("seq") or 0),
                    "kind": str(r.get("kind") or ""),
                    "branch_epoch": int(r.get("branch_epoch") or 0),
                    "watermark": int(r.get("watermark") or 0),
                    "record": dict(r.get("record") or {}),
                    "created_at": _parse_sqlite_datetime(r.get("created_at")),
                }
                for r in rows
            ]
        async with self.session_factory() as db:
            rows = (
                await db.execute(
                    select(CoreDialogueRecord)
                    .where(CoreDialogueRecord.thread_id == session_id)
                    .order_by(CoreDialogueRecord.seq.asc())
                )
            ).scalars().all()
        return [
            {
                "seq": int(row.seq or 0),
                "kind": str(row.kind or ""),
                "branch_epoch": int(row.branch_epoch or 0),
                "watermark": int(row.watermark or 0),
                "record": dict(row.record_json or {}),
                "created_at": row.created_at,
            }
            for row in rows
        ]

    async def dialogue_record_epoch(self, session_id: str) -> int:
        """Highest branch epoch recorded for the thread (0 when none)."""
        rust_db = self._active_rust_db()
        if rust_db is not None:
            res = await rust_db.call(
                "runtime_dialogue_record_epoch",
                {"session_id": session_id},
            )
            return int(res.get("epoch") or 0)
        async with self.session_factory() as db:
            result = await db.execute(
                select(func.coalesce(func.max(CoreDialogueRecord.branch_epoch), 0)).where(
                    CoreDialogueRecord.thread_id == session_id
                )
            )
            return int(result.scalar_one())

    async def append_history(self, session_id: str, messages: list[dict[str, Any]]) -> None:
        """Append messages incrementally to the ``core_history_entries`` table.

        On first call for a session that still has data in the legacy
        ``history_json`` blob, the blob is migrated to rows first (lazy
        migration), then the new messages are appended.

        Routed through the :class:`SQLiteWriteCoordinator` so the ``max_seq``
        read and the inserts share a single ``BEGIN IMMEDIATE`` transaction.
        This both closes a TOCTOU gap (seq could otherwise change between the
        read and the insert) and serialises the write against concurrent
        ``replace_history`` / sub-agent ``append_history`` calls — the
        historical cause of ``database is locked`` deadlocks.
        """
        if not messages:
            return
        rust_db = self._active_rust_db()
        if rust_db is not None:
            res = await rust_db.call(
                "runtime_append_history",
                {
                    "session_id": session_id,
                    "messages": [_json_safe(m) for m in messages],
                    "now_str": datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f"),
                },
            )
            seqs = res.get("assigned_seqs") or []
            for msg, seq in zip(messages, seqs):
                if isinstance(msg, dict):
                    if not isinstance(msg.get("metadata"), dict):
                        msg["metadata"] = {}
                    msg["metadata"]["history_seq"] = int(seq)
            return

        await self.write_coordinator.run(
            lambda db: self._append_history_rows(db, session_id, messages)
        )

    async def _append_history_rows(self, db: Any, session_id: str, messages: list[dict[str, Any]]) -> None:
        # user:“去重构吧”+(普通消息与压缩快照共用追加实现，摘要提交时加入同一事务)。
        max_seq = int(
            (
                await db.execute(
                    select(func.coalesce(func.max(CoreHistoryEntry.seq), 0)).where(
                        CoreHistoryEntry.thread_id == session_id
                    )
                )
            ).scalar_one()
        )
        # Lazy migration: if incremental table is empty but blob has data,
        # migrate the blob first.
        if max_seq == 0:
            row = await db.get(CoreRuntimeSession, session_id)
            if row is not None and isinstance(row.history_json, list) and row.history_json:
                for i, msg in enumerate(row.history_json, 1):
                    if isinstance(msg, dict):
                        if not isinstance(msg.get("metadata"), dict):
                            msg["metadata"] = {}
                        msg["metadata"]["history_seq"] = i
                    db.add(
                        CoreHistoryEntry(
                            thread_id=session_id,
                            seq=i,
                            revision=i,
                            message_json=_json_safe(msg),
                        )
                    )
                max_seq = len(row.history_json)
                # user:“去重构吧”+(旧记录已完整迁入追加表，空尾部不能再回退到旧副本)。
                row.history_json = []
        for msg in messages:
            max_seq += 1
            # Tag each row with its own seq so context compaction can anchor
            # the resume boundary at the first retained message.
            # user:“去重构吧”+(实际分配的序号返回调用者，派生视图不猜测消息位置)。
            if isinstance(msg, dict):
                if not isinstance(msg.get("metadata"), dict):
                    msg["metadata"] = {}
                msg.setdefault("metadata", {})["history_seq"] = max_seq
            db.add(
                CoreHistoryEntry(
                    thread_id=session_id,
                    seq=max_seq,
                    revision=max_seq,
                    message_json=_json_safe(msg),
                )
            )


    async def save_approval_checkpoint(
        self, state: RuntimeState, messages: list[dict[str, Any]],
    ) -> None:
        """Commit only to the observed approval session, with its result."""
        change_id = await self._save(
            state, history=None, append_messages=messages, require_current_revision=True,
        )
        await self._publish_sync_change(change_id)

    async def save_terminal_checkpoint(
        self, state: RuntimeState, messages: list[dict[str, Any]], *,
        expected_run_id: str, expected_turn_id: str, expected_history_seq: int | None,
    ) -> None:
        """Commit a detached terminal run and its suffix against the same stored owner."""
        change_id = await self._save(
            state, history=None, append_messages=messages, require_current_revision=True,
            expected_execution=(expected_run_id, expected_turn_id),
            expected_history_seq=expected_history_seq,
        )
        await self._publish_sync_change(change_id)

    async def save_compaction(self, state: RuntimeState, messages: list[dict[str, Any]]) -> None:
        """Commit a context view and its new baseline in one transaction."""
        change_id = await self._save(state, history=None, append_messages=messages)
        await self._publish_sync_change(change_id)

    async def replace_history(self, session_id: str, messages: list[dict[str, Any]]) -> None:
        """Replace the entire history (used after compaction / truncation).

        Deletes all existing rows for the session and re-inserts the given
        messages with fresh sequential numbering. Also clears the legacy
        ``history_json`` blob so subsequent ``get_history`` calls read only
        from the incremental table.

        Routed through the :class:`SQLiteWriteCoordinator` (single
        ``BEGIN IMMEDIATE``) to avoid ``database is locked`` when a concurrent
        sub-agent ``append_history`` is in flight — the deadlock root cause.
        """
        rust_db = self._active_rust_db()
        if rust_db is not None:
            for i, msg in enumerate(messages, 1):
                if isinstance(msg, dict) and isinstance(msg.get("metadata"), dict):
                    msg["metadata"]["history_seq"] = i
            await rust_db.call(
                "runtime_replace_history",
                {
                    "session_id": session_id,
                    "messages": [_json_safe(m) for m in messages],
                    "now_str": datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f"),
                },
            )
            return

        async def write(db) -> None:
            await db.execute(
                delete(CoreHistoryEntry).where(CoreHistoryEntry.thread_id == session_id)
            )
            for i, msg in enumerate(messages, 1):
                # Keep row seqs in sync on every rewrite so compaction anchors
                # stay valid after truncation / loop-exit replaces renumber.
                if isinstance(msg, dict) and isinstance(msg.get("metadata"), dict):
                    msg["metadata"]["history_seq"] = i
                db.add(
                    CoreHistoryEntry(
                        thread_id=session_id,
                        seq=i,
                        revision=i,
                        message_json=_json_safe(msg),
                    )
                )
            # Clear legacy blob to avoid stale fallback reads.
            row = await db.get(CoreRuntimeSession, session_id)
            if row is not None:
                row.history_json = []

        await self.write_coordinator.run(write)

    async def live_owner(self, session_id: str) -> dict[str, Any] | None:
        """Owner token of a run still in flight, or ``None`` when free.

        Used as a cheap pre-flight check before adopting a session: a row left
        behind by a crashed process is not live, while a row being written by a
        running process is.
        """
        rust_db = self._active_rust_db()
        if rust_db is not None:
            row = await rust_db.call("runtime_get", {"session_id": session_id})
            if not row or not row.get("found"):
                return None
            payload = row.get("runtime_state_json") if isinstance(row.get("runtime_state_json"), dict) else {}
            if not state_row_is_live(payload):
                return None
            metadata = payload.get("metadata")
            return read_owner(metadata if isinstance(metadata, dict) else {})
        async with self.session_factory() as db:
            row = await db.get(CoreRuntimeSession, session_id)
        if row is None:
            return None
        payload = row.runtime_state_json if isinstance(row.runtime_state_json, dict) else {}
        if not state_row_is_live(payload):
            return None
        metadata = payload.get("metadata")
        return read_owner(metadata if isinstance(metadata, dict) else {})

    async def list_thread_ids(self) -> list[str]:
        """Every thread with a runtime state row (cheap id-only read)."""
        rust_db = self._active_rust_db()
        if rust_db is not None:
            return [str(x) for x in await rust_db.call("runtime_list_thread_ids")]
        async with self.session_factory() as db:
            rows = (await db.execute(select(CoreRuntimeSession.thread_id))).scalars().all()
        return [str(row) for row in rows]

    async def find_threads_with_metadata_key(self, key: str) -> list[str]:
        """Thread ids whose runtime-state metadata carries ``key``.

        For watchers that look for a rare marker (the armed memory-resume
        descriptor, for instance) and must not deserialise every state row on
        each poll. ``json_extract`` is sqlite-native, the only backend this
        store targets, and lets the filter run in SQLite instead of Python.
        """
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key or ""):
            return []
        rust_db = self._active_rust_db()
        if rust_db is not None:
            return [
                str(x)
                for x in await rust_db.call(
                    "runtime_find_threads_with_metadata_key",
                    {"key": key},
                )
            ]
        async with self.session_factory() as db:
            rows = (
                await db.execute(
                    select(CoreRuntimeSession.thread_id).where(
                        func.json_extract(
                            CoreRuntimeSession.runtime_state_json,
                            f"$.metadata.{key}",
                        ).isnot(None)
                    )
                )
            ).scalars().all()
        return [str(row) for row in rows]

    async def list_pending_approvals(self) -> list[RuntimeState]:
        """Every session carrying a durable pending decision.

        Used by the backend question-expiry scheduler.  The SQL filter keeps
        the scan to sessions that actually have a pending payload; the Python
        filter then applies the semantic rules (question only, waiting, not
        paused).
        """
        rust_db = self._active_rust_db()
        if rust_db is not None:
            raw_rows = await rust_db.call("runtime_list_pending_approvals")
            states: list[RuntimeState] = []
            for row in raw_rows:
                pending_root = row.get("pending_approval_json") if isinstance(row.get("pending_approval_json"), dict) else {}
                pending = pending_root.get("pending_approval") if isinstance(pending_root, dict) else None
                if not isinstance(pending, dict):
                    continue
                states.append(
                    _state_from_payload_dict(
                        str(row.get("thread_id") or ""),
                        int(row.get("revision") or 0),
                        row.get("runtime_state_json"),
                        pending_root,
                    )
                )
            return states
        async with self.session_factory() as db:
            rows = (
                await db.execute(
                    select(CoreRuntimeSession).where(
                        func.json_extract(
                            CoreRuntimeSession.pending_approval_json,
                            "$.pending_approval",
                        ).isnot(None)
                    )
                )
            ).scalars().all()
        states: list[RuntimeState] = []
        for row in rows:
            pending_root = row.pending_approval_json if isinstance(row.pending_approval_json, dict) else {}
            pending = pending_root.get("pending_approval") if isinstance(pending_root, dict) else None
            if not isinstance(pending, dict):
                continue
            states.append(_state_from_row(row))
        return states

    async def find_pending_approval(self, request_id: str) -> RuntimeState | None:
        rust_db = self._active_rust_db()
        if rust_db is not None:
            raw_rows = await rust_db.call("runtime_list_pending_approvals")
            for row in raw_rows:
                pending_root = row.get("pending_approval_json") if isinstance(row.get("pending_approval_json"), dict) else {}
                pending = pending_root.get("pending_approval") if isinstance(pending_root, dict) else None
                tool_call = pending.get("tool_call") if isinstance(pending, dict) else None
                pending_request_id = pending.get("request_id") if isinstance(pending, dict) else None
                tool_call_id = tool_call.get("id") if isinstance(tool_call, dict) else None
                if request_id in {str(pending_request_id or ""), str(tool_call_id or "")}:
                    return await self.get(str(row.get("thread_id") or ""))
            return None
        async with self.session_factory() as db:
            # Filter at the SQL layer to only sessions that actually carry a
            # pending_approval payload. Most sessions have an empty
            # pending_approval_json, so this avoids deserialising the whole
            # table on every approval lookup. json_extract is sqlite-native
            # (the only backend this store targets).
            rows = (
                await db.execute(
                    select(CoreRuntimeSession).where(
                        func.json_extract(
                            CoreRuntimeSession.pending_approval_json,
                            "$.pending_approval",
                        ).isnot(None)
                    )
                )
            ).scalars().all()
        for row in rows:
            pending_root = row.pending_approval_json if isinstance(row.pending_approval_json, dict) else {}
            pending = pending_root.get("pending_approval") if isinstance(pending_root, dict) else None
            tool_call = pending.get("tool_call") if isinstance(pending, dict) else None
            pending_request_id = pending.get("request_id") if isinstance(pending, dict) else None
            tool_call_id = tool_call.get("id") if isinstance(tool_call, dict) else None
            if request_id in {str(pending_request_id or ""), str(tool_call_id or "")}:
                return await self.get(row.thread_id)
        return None

    async def release_orphaned_owners(self, *, reason: str = "owner_gone") -> int:
        """Release sessions whose persisted state still claims an in-flight run.

        user:“服务器重启后，应能够识别已死亡的执行进程，安全释放旧任务占用，使用户可以
        继续或重试”“优先复用现有 revision、fencing 和任务生命周期机制，通过原子状态
        转移回收失效所有权”“绝不放宽旧 revision 写入限制”
        +(启动时把「看着还在跑、但跑它的进程已经没了」的会话原子地转成终止态。不清掉它，
        后续任何写入都会被并发守卫当成「别的进程在写」而拒绝，用户点重试也起不来。
        整个读改写复用 store.patch 的事务与 revision 条件更新，没有为落后写入开口子；
        别的进程还活着时一律不动它)。
        """
        from lamtools_core.runtime_owner import LIVE_RUN_STATES, owner_is_live, read_owner

        rust_db = self._active_rust_db()
        if rust_db is not None:
            raw_rows = await rust_db.call("runtime_list_live_status_rows")
            candidates = [
                (str(row.get("thread_id") or ""), row.get("revision"),
                 row.get("runtime_state_json"), row.get("pending_approval_json"))
                for row in raw_rows
            ]
        else:
            async with self.session_factory() as db:
                rows = (
                    await db.execute(
                        select(CoreRuntimeSession).where(
                            func.json_extract(
                                CoreRuntimeSession.runtime_state_json, "$.status"
                            ).in_(sorted(LIVE_RUN_STATES))
                        )
                    )
                ).scalars().all()
            candidates = [
                (row.thread_id, row.revision, row.runtime_state_json, row.pending_approval_json)
                for row in rows
            ]

        released = 0
        for thread_id, revision, payload, pending in candidates:
            if not thread_id or not isinstance(payload, dict) or _has_pending_decision(payload, pending):
                continue
            metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
            owner = read_owner(metadata)
            status = str(payload.get("status") or "")
            run_id = str(payload.get("run_id") or "")
            turn_id = str(metadata.get("turn_id") or "")
            if status not in LIVE_RUN_STATES or owner_is_live(owner):
                continue
            if revision is None and not run_id:
                # An older Rust host may omit the revision; a missing run
                # identity then provides no evidence for a destructive repair.
                continue

            def _release(state: RuntimeState) -> bool:
                if revision is not None and getattr(state, "_runtime_store_revision", None) != int(revision):
                    return False
                current = state.metadata
                if (
                    str(state.run_id or "") != run_id or str(state.status or "") != status
                    or str(current.get("turn_id") or "") != turn_id
                    or read_owner(current) != owner
                    or _has_pending_decision({"metadata": current}, None)
                    or owner_is_live(read_owner(current))
                ):
                    return False
                state.status = "cancelled"
                state.loop_state = "failed"
                current["cancellation_reason"] = reason
                return True

            try:
                result = await self.patch(thread_id, _release)
            except RuntimeStateConflictError:
                continue  # A new writer won against the observed revision.
            except Exception:
                _logger.exception(
                    "[runtime-state] failed to release orphaned session=%s", thread_id
                )
                continue
            released += result is not None
        if released:
            _logger.warning(
                "[runtime-state] released %d orphaned run(s) reason=%s", released, reason
            )
        return released

    async def _save(
        self, state: RuntimeState, *, history: list[dict[str, Any]] | None,
        append_messages: list[dict[str, Any]] | None = None,
        require_current_revision: bool = False,
        expected_execution: tuple[str, str] | None = None,
        expected_history_seq: int | None = None,
    ) -> str | None:
        # Claim this run as the session's owner (and refresh the heartbeat) so a
        # concurrent process can tell a live writer from a crashed one.
        if isinstance(state.metadata, dict):
            refresh_owner(state.metadata)
        state_payload, pending_payload = _runtime_state_payloads(state)
        expected_revision = getattr(state, "_runtime_store_revision", None)
        now = datetime.now()
        # The legacy Rust runtime_save deliberately adopts stale terminal rows.
        # Use the same SQLite transaction path for strict checkpoints until
        # an independently versioned Rust ABI can enforce the same invariant.
        rust_db = None if require_current_revision else self._active_rust_db()
        if rust_db is not None:
            now_str = now.strftime("%Y-%m-%d %H:%M:%S.%f")
            change_uuid = f"sync_{uuid.uuid4().hex}"
            req_payload: dict[str, Any] = {
                "session_id": state.session_id,
                "expected_revision": int(expected_revision) if expected_revision is not None else None,
                "state_payload": state_payload,
                "pending_payload": pending_payload,
                "last_event_seq": _last_event_seq(state),
                "history": _json_safe(history) if history is not None else None,
                "append_messages": [_json_safe(m) for m in append_messages] if append_messages else [],
                "emit_sync": self._sync_journal is not None,
                "workspace_id": getattr(self._sync_journal, "workspace_id", "") if self._sync_journal is not None else "",
                "change_id": change_uuid,
                "now_str": now_str,
                "updated_iso": now.isoformat(),
            }
            try:
                res = await rust_db.call("runtime_save", req_payload)
            except RustDbError as exc:
                if exc.code == "conflict":
                    raise RuntimeStateConflictError(str(exc)) from exc
                raise
            if res.get("status") == "check_owner":
                existing_payload = res.get("existing_payload")
                current_revision = int(res.get("current_revision") or 0)
                if state_row_is_live(existing_payload if isinstance(existing_payload, dict) else {}):
                    _logger.error(
                        "[runtime-state] session %s is owned by a live run (expected=%s current=%s)",
                        state.session_id,
                        expected_revision,
                        current_revision,
                    )
                    raise RuntimeStateConflictError(
                        f"Session '{state.session_id}' is being written by another running process"
                    )
                _logger.warning(
                    "[runtime-state] adopting session %s (stale stamp): expected_revision=%s current=%s",
                    state.session_id,
                    expected_revision,
                    current_revision,
                )
                req_payload["adopt_revision"] = current_revision
                try:
                    res = await rust_db.call("runtime_save", req_payload)
                except RustDbError as exc:
                    if exc.code == "conflict":
                        raise RuntimeStateConflictError(str(exc)) from exc
                    raise
            if append_messages:
                seqs = res.get("assigned_seqs") or []
                for msg, seq in zip(append_messages, seqs):
                    if isinstance(msg, dict):
                        if not isinstance(msg.get("metadata"), dict):
                            msg["metadata"] = {}
                        msg["metadata"]["history_seq"] = int(seq)
            setattr(state, "_runtime_store_revision", int(res.get("revision") or 1))
            return res.get("change_id")

        def blocked_by_live_owner(row: Any) -> bool:
            """Whether the row belongs to a run that is still in flight.

            user:“监控、处理异常、恢复任务、验证成果并完成交付”+(这里保持严格：只要
            这一行看起来还活着，落后 revision 的写入就一律拒绝，不让两个运行时交叉写同
            一行。强杀之后重试会因此失败一次，那属于运行时的恢复缺口，工单会带原因落到
            blocked，不拿数据安全去换可用性)。
            """
            payload = row.runtime_state_json if isinstance(row.runtime_state_json, dict) else {}
            return state_row_is_live(payload)

        def adopt(reason: str, current_revision: int) -> None:
            _logger.warning(
                "[runtime-state] adopting session %s (%s): expected_revision=%s current=%s",
                state.session_id,
                reason,
                expected_revision,
                current_revision,
            )

        async def write(db):
            row = await db.get(CoreRuntimeSession, state.session_id)
            if require_current_revision and (
                row is None or expected_revision is None
                or int(row.revision or 0) != int(expected_revision)
            ):
                raise RuntimeStateConflictError(f"Session revision conflict for {state.session_id}")
            if expected_execution is not None:
                before = row.runtime_state_json or {}
                actual = (str(before.get("run_id") or ""), str((before.get("metadata") or {}).get("turn_id") or ""))
                if actual != expected_execution:
                    raise RuntimeStateConflictError(f"Terminal run identity changed for {state.session_id}")
            if expected_history_seq is not None:
                current_seq = (await db.execute(select(func.coalesce(func.max(CoreHistoryEntry.seq), 0)).where(
                    CoreHistoryEntry.thread_id == state.session_id,
                ))).scalar_one()
                if int(current_seq) != expected_history_seq:
                    raise RuntimeStateConflictError(f"Terminal history anchor changed for {state.session_id}")
            if append_messages:
                await self._append_history_rows(db, state.session_id, append_messages)
            if row is None:
                if expected_revision not in {None, 0}:
                    # The row disappeared under us (session deleted or rolled
                    # back by another actor).  Nothing is live to protect, so
                    # recreate instead of failing the run.
                    _logger.warning(
                        "[runtime-state] recreating missing session row %s (expected_revision=%s)",
                        state.session_id,
                        expected_revision,
                    )
                db.add(
                    CoreRuntimeSession(
                        thread_id=state.session_id,
                        revision=1,
                        runtime_state_json=state_payload,
                        history_json=_json_safe(history or []),
                        pending_approval_json=pending_payload,
                        last_event_seq=_last_event_seq(state),
                        updated_at=now,
                    )
                )
                await db.flush()
                change = await self._append_runtime_change(db, state, state_payload, pending_payload, now)
                return 1, change.change_id if change is not None else None

            current_revision = int(row.revision or 0)
            baseline = current_revision
            stale_stamp = expected_revision is None or int(expected_revision) != current_revision
            if stale_stamp and blocked_by_live_owner(row):
                # Another process is running this session right now: refuse
                # rather than interleave two runtimes into one state row.
                _logger.error(
                    "[runtime-state] session %s is owned by a live run (expected=%s current=%s)",
                    state.session_id,
                    expected_revision,
                    current_revision,
                )
                raise RuntimeStateConflictError(
                    f"Session '{state.session_id}' is being written by another running process"
                )
            if stale_stamp:
                adopt("stale stamp", current_revision)
            # ``baseline`` is the revision the compare-and-set below expects:
            # either the one this state object loaded, or the current row after
            # adopting a run that is no longer alive.
            next_revision = baseline + 1
            values: dict[str, Any] = {
                "revision": next_revision,
                "runtime_state_json": state_payload,
                "pending_approval_json": pending_payload,
                "last_event_seq": _last_event_seq(state),
                "updated_at": now,
            }
            if history is not None:
                values["history_json"] = _json_safe(history)
            result = await db.execute(
                update(CoreRuntimeSession)
                .where(
                    CoreRuntimeSession.thread_id == state.session_id,
                    CoreRuntimeSession.revision == baseline,
                )
                .values(**values)
            )
            if result.rowcount != 1:
                raise RuntimeStateConflictError(f"Runtime state revision conflict for {state.session_id}")
            change = await self._append_runtime_change(db, state, state_payload, pending_payload, now)
            return next_revision, change.change_id if change is not None else None

        try:
            next_revision, change_id = await self.write_coordinator.run(write)
        except IntegrityError as exc:
            raise RuntimeStateConflictError(f"Runtime state revision conflict for {state.session_id}") from exc
        setattr(state, "_runtime_store_revision", next_revision)
        return change_id

    async def _runtime_journal_can_coalesce(self, db: Any) -> bool:
        """Whether the journal has the entity index needed to replace old rows.

        Without it a delete would scan the whole journal on every save, which is
        worse than the growth it prevents; such a database keeps the legacy
        append-only behaviour until ``maintenance compact-sync-journal`` creates
        the index (or a fresh ``create_all`` does).
        """
        if self._runtime_journal_index_ready is None:
            self._runtime_journal_index_ready = (
                await db.scalar(
                    text(
                        "SELECT 1 FROM sqlite_master WHERE type='index' "
                        "AND name='idx_core_sync_changes_entity'"
                    )
                )
            ) is not None
        return self._runtime_journal_index_ready

    async def _append_runtime_change(
        self,
        db: Any,
        state: RuntimeState,
        state_payload: dict[str, Any],
        pending_payload: dict[str, Any],
        now: datetime,
    ) -> Any | None:
        if self._sync_journal is None:
            return None
        if await self._runtime_journal_can_coalesce(db):
            # user:“也不是完全发不出去 反正卡住了好久”+(同一会话的运行时快照只有最新
            # 一份有意义：先删旧行再追加，日志不再随每一步膨胀，客户端的游标仍然只增。
            await db.execute(
                delete(CoreSyncChange).where(
                    CoreSyncChange.entity_type == "runtime",
                    CoreSyncChange.entity_id == state.session_id,
                )
            )
        entity = {
            "thread_id": state.session_id,
            **dict(state_payload),
            **dict(pending_payload),
            "updated_at": now.isoformat(),
        }
        return self._sync_journal.append(
            db,
            entity_type="runtime",
            operation="upsert",
            entity_id=state.session_id,
            thread_id=state.session_id,
            entity=entity,
        )


class SqlAlchemyHandoffContextStore:
    """Durable store for the last captured semantic model context."""

    def __init__(self, session_factory: async_sessionmaker, write_coordinator: SQLiteWriteCoordinator) -> None:
        self.session_factory = session_factory
        self.write_coordinator = write_coordinator

    async def get(self, thread_id: str) -> dict[str, Any] | None:
        async with self.session_factory() as db:
            row = await db.get(CoreHandoffContext, thread_id)
        if row is None or not isinstance(row.context_json, dict):
            return None
        return _json_safe(row.context_json)

    async def save(self, thread_id: str, context: dict[str, Any]) -> None:
        if not thread_id:
            return
        payload = _json_safe(context)
        now = datetime.now()

        async def write(db: Any) -> None:
            row = await db.get(CoreHandoffContext, thread_id)
            if row is None:
                db.add(CoreHandoffContext(thread_id=thread_id, context_json=payload, updated_at=now))
            else:
                row.context_json = payload
                row.updated_at = now

        await self.write_coordinator.run(write)


class SqlAlchemyGoalStore:
    def __init__(self, session_factory: async_sessionmaker, write_coordinator: SQLiteWriteCoordinator) -> None:
        self.session_factory = session_factory
        self.write_coordinator = write_coordinator

    async def insert(self, goal: Goal) -> Goal:
        async def write(db):
            if await db.get(CoreGoal, goal.id) is not None:
                raise ValueError(f"Goal already exists: {goal.id}")
            existing = await db.scalar(select(CoreGoal.id).where(
                CoreGoal.thread_id == goal.thread_id, CoreGoal.status != "archived",
            ).limit(1))
            if existing is not None:
                raise ValueError("A goal is already saved for this thread")
            db.add(_goal_row(goal))
            await db.flush()
            return goal

        return await self.write_coordinator.run(write)

    async def get(self, goal_id: str) -> Goal | None:
        async with self.session_factory() as db:
            row = await db.get(CoreGoal, goal_id)
        return _goal_from_row(row) if row is not None else None

    async def list(
        self, *, thread_id: str | None = None, status: GoalStatus | None = None
    ) -> list[Goal]:
        statement = select(CoreGoal)
        if thread_id is not None:
            statement = statement.where(CoreGoal.thread_id == thread_id)
        if status is not None:
            statement = statement.where(CoreGoal.status == status)
        statement = statement.order_by(CoreGoal.created_at, CoreGoal.id)
        async with self.session_factory() as db:
            rows = (await db.execute(statement)).scalars().all()
        return [_goal_from_row(row) for row in rows]

    async def replace(self, goal: Goal, *, expected_revision: int) -> Goal:
        async def write(db):
            result = await db.execute(
                update(CoreGoal)
                .where(CoreGoal.id == goal.id, CoreGoal.revision == expected_revision)
                .values(**_goal_values(goal))
            )
            if result.rowcount != 1:
                existing = await db.get(CoreGoal, goal.id)
                if existing is None:
                    raise LookupError(f"Goal not found: {goal.id}")
                raise RuntimeError(f"Goal revision conflict: {goal.id}")
            return goal

        return await self.write_coordinator.run(write)


class SqlAlchemyArrangeStore:
    def __init__(self, session_factory: async_sessionmaker, write_coordinator: SQLiteWriteCoordinator) -> None:
        self.session_factory = session_factory
        self.write_coordinator = write_coordinator

    async def insert(self, job: ArrangeJob) -> ArrangeJob:
        async def write(db):
            if await db.get(CoreArrangeJob, job.id) is not None:
                raise ValueError(f"Arrange job already exists: {job.id}")
            db.add(_arrange_row(job))
            await db.flush()
            return job

        return await self.write_coordinator.run(write)

    async def get(self, job_id: str) -> ArrangeJob | None:
        async with self.session_factory() as db:
            row = await db.get(CoreArrangeJob, job_id)
        return _arrange_from_row(row) if row is not None else None

    async def list(
        self, *, thread_id: str | None = None, work_root: str | None = None, status: ArrangeStatus | None = None
    ) -> list[ArrangeJob]:
        statement = select(CoreArrangeJob)
        if thread_id is not None:
            statement = statement.where(CoreArrangeJob.thread_id == thread_id)
        if work_root is not None:
            statement = statement.where(CoreArrangeJob.work_root == work_root)
        if status is not None:
            statement = statement.where(CoreArrangeJob.status == status)
        statement = statement.order_by(CoreArrangeJob.created_at, CoreArrangeJob.id)
        async with self.session_factory() as db:
            rows = (await db.execute(statement)).scalars().all()
        return [_arrange_from_row(row) for row in rows]

    async def replace(self, job: ArrangeJob, *, expected_revision: int) -> ArrangeJob:
        async def write(db):
            current_row = await db.get(CoreArrangeJob, job.id)
            if (
                current_row is not None
                and current_row.revision == expected_revision
                and current_row.status == "running"
                and current_row.occurrence_id
                and job.status in {"paused", "cancelled"}
            ):
                occurrence_row = await db.get(CoreArrangeOccurrence, current_row.occurrence_id)
                if occurrence_row is not None and occurrence_row.status == "running":
                    occurrence = _occurrence_from_row(occurrence_row)
                    await db.execute(
                        update(CoreArrangeOccurrence)
                        .where(
                            CoreArrangeOccurrence.id == occurrence.id,
                            CoreArrangeOccurrence.status == "running",
                        )
                        .values(**_occurrence_values(replace(
                            occurrence,
                            status="pending" if job.status == "paused" else "cancelled",
                            started_at=None if job.status == "paused" else occurrence.started_at,
                            completed_at=job.updated_at if job.status == "cancelled" else None,
                            updated_at=job.updated_at,
                        )))
                    )
            result = await db.execute(
                update(CoreArrangeJob)
                .where(CoreArrangeJob.id == job.id, CoreArrangeJob.revision == expected_revision)
                .values(**_arrange_values(job))
            )
            if result.rowcount != 1:
                existing = await db.get(CoreArrangeJob, job.id)
                if existing is None:
                    raise LookupError(f"Arrange job not found: {job.id}")
                raise RuntimeError(f"Arrange job revision conflict: {job.id}")
            if job.status == "cancelled":
                await self._cancel_pending_occurrences(db, job.id, _utc_datetime(job.updated_at))
            return job

        return await self.write_coordinator.run(write)

    async def claim_due(
        self,
        *,
        now: datetime,
        worker_id: str,
        lease_seconds: float,
        limit: int,
    ) -> list[ArrangeJob]:
        claim_time = _utc_datetime(now)

        async def write(db):
            expired = (
                await db.execute(
                    select(CoreArrangeJob).where(
                        CoreArrangeJob.status == "running",
                        CoreArrangeJob.lease_expires_at.is_not(None),
                        CoreArrangeJob.lease_expires_at <= claim_time,
                    )
                )
            ).scalars().all()
            for row in expired:
                if row.occurrence_id:
                    await db.execute(
                        update(CoreArrangeOccurrence)
                        .where(
                            CoreArrangeOccurrence.id == row.occurrence_id,
                            CoreArrangeOccurrence.status == "running",
                        )
                        .values(status="pending", started_at=None, updated_at=claim_time)
                    )
            # Jobs whose lease just expired must not be re-claimed in this
            # same round — their previous owner may still be finishing
            # (audit 07 S2: same-round re-claim executed the job twice).
            expired_ids = {row.id for row in expired}
            await db.execute(
                update(CoreArrangeJob)
                .execution_options(synchronize_session=False)
                .where(
                    CoreArrangeJob.status == "running",
                    CoreArrangeJob.lease_expires_at.is_not(None),
                    CoreArrangeJob.lease_expires_at <= claim_time,
                )
                .values(
                    status="scheduled",
                    next_run_at=claim_time,
                    lease_owner="",
                    lease_expires_at=None,
                    execution_id="",
                    revision=CoreArrangeJob.revision + 1,
                    updated_at=claim_time,
                )
            )
            rows = (
                await db.execute(
                    select(CoreArrangeJob)
                    .where(
                        CoreArrangeJob.status == "scheduled",
                        CoreArrangeJob.next_run_at.is_not(None),
                        CoreArrangeJob.next_run_at <= claim_time,
                        CoreArrangeJob.id.not_in(expired_ids),
                    )
                    .order_by(CoreArrangeJob.next_run_at, CoreArrangeJob.created_at, CoreArrangeJob.id)
                    .limit(max(1, limit))
                )
            ).scalars().all()
            claimed: list[ArrangeJob] = []
            for row in rows:
                current = _arrange_from_row(row)
                occurrence_row = (
                    await db.execute(
                        select(CoreArrangeOccurrence)
                        .where(
                            CoreArrangeOccurrence.job_id == current.id,
                            CoreArrangeOccurrence.status == "pending",
                        )
                        .order_by(
                            CoreArrangeOccurrence.scheduled_at,
                            CoreArrangeOccurrence.created_at,
                            CoreArrangeOccurrence.id,
                        )
                        .limit(1)
                    )
                ).scalar_one_or_none()
                if occurrence_row is None:
                    if str(current.trigger.get("type") or "") == "event":
                        continue
                    occurrence = ArrangeOccurrence(
                        id=current.occurrence_id or f"occ_{uuid.uuid4().hex}",
                        job_id=current.id,
                        scheduled_at=current.next_run_at or claim_time,
                        created_at=claim_time,
                        updated_at=claim_time,
                    )
                    occurrence_row = _occurrence_row(occurrence)
                    db.add(occurrence_row)
                    await db.flush()
                occurrence = _occurrence_from_row(occurrence_row)
                running_occurrence = replace(
                    occurrence,
                    status="running",
                    started_at=claim_time,
                    attempt_count=occurrence.attempt_count + 1,
                    updated_at=claim_time,
                )
                await db.execute(
                    update(CoreArrangeOccurrence)
                    .where(
                        CoreArrangeOccurrence.id == occurrence.id,
                        CoreArrangeOccurrence.status == "pending",
                    )
                    .values(**_occurrence_values(running_occurrence))
                )
                claimed_job = replace(
                    current,
                    status="running",
                    occurrence_id=occurrence.id,
                    # Resume only this occurrence, never the previous scheduled run.
                    checkpoint=current.checkpoint if current.occurrence_id == occurrence.id else {},
                    signal=deepcopy(occurrence.signal),
                    lease_owner=worker_id,
                    lease_expires_at=claim_time + timedelta(seconds=lease_seconds),
                    fencing_token=current.fencing_token + 1,
                    execution_id=f"exec_{uuid.uuid4().hex}",
                    revision=current.revision + 1,
                    updated_at=claim_time,
                )
                claim_result = await db.execute(
                    update(CoreArrangeJob)
                    .where(
                        CoreArrangeJob.id == current.id,
                        CoreArrangeJob.revision == current.revision,
                        CoreArrangeJob.status == "scheduled",
                    )
                    .values(**_arrange_values(claimed_job))
                )
                if claim_result.rowcount == 1:
                    claimed.append(claimed_job)
            return claimed

        return await self.write_coordinator.run(write)

    async def renew_lease(
        self,
        *,
        job_id: str,
        worker_id: str,
        now: datetime,
        lease_seconds: float,
        fencing_token: int | None = None,
        execution_id: str | None = None,
    ) -> bool:
        when = _utc_datetime(now)

        async def write(db):
            row = await db.get(CoreArrangeJob, job_id)
            if (
                row is None
                or row.status != "running"
                or row.lease_owner != worker_id
                or (fencing_token is not None and row.fencing_token != fencing_token)
                or (execution_id is not None and row.execution_id != execution_id)
            ):
                return False
            statement = update(CoreArrangeJob).where(
                CoreArrangeJob.id == job_id,
                CoreArrangeJob.revision == row.revision,
                CoreArrangeJob.status == "running",
                CoreArrangeJob.lease_owner == worker_id,
            )
            if fencing_token is not None:
                statement = statement.where(CoreArrangeJob.fencing_token == fencing_token)
            if execution_id is not None:
                statement = statement.where(CoreArrangeJob.execution_id == execution_id)
            result = await db.execute(
                statement
                .values(
                    lease_expires_at=when + timedelta(seconds=lease_seconds),
                    revision=row.revision + 1,
                    updated_at=when,
                )
            )
            return result.rowcount == 1

        return await self.write_coordinator.run(write)

    async def checkpoint_run(
        self,
        *,
        job_id: str,
        worker_id: str,
        now: datetime,
        checkpoint: dict[str, Any],
        fencing_token: int | None = None,
        execution_id: str | None = None,
    ) -> ArrangeJob:
        if not isinstance(checkpoint, dict):
            raise ValueError("checkpoint must be an object")
        when = _utc_datetime(now)

        async def write(db):
            current = await self._owned_running(
                db,
                job_id,
                worker_id,
                fencing_token=fencing_token,
                execution_id=execution_id,
            )
            updated = replace(
                current,
                checkpoint=_json_safe(checkpoint),
                revision=current.revision + 1,
                updated_at=when,
            )
            statement = update(CoreArrangeJob).where(
                CoreArrangeJob.id == job_id,
                CoreArrangeJob.revision == current.revision,
                CoreArrangeJob.status == "running",
                CoreArrangeJob.lease_owner == worker_id,
            )
            if fencing_token is not None:
                statement = statement.where(CoreArrangeJob.fencing_token == fencing_token)
            if execution_id is not None:
                statement = statement.where(CoreArrangeJob.execution_id == execution_id)
            job_update = await db.execute(statement.values(**_arrange_values(updated)))
            if job_update.rowcount != 1:
                raise RuntimeError(f"Arrange job lease lost: {job_id}")
            return updated

        return await self.write_coordinator.run(write)

    async def complete_run(
        self,
        *,
        job_id: str,
        worker_id: str,
        now: datetime,
        result: dict[str, Any] | None = None,
        fencing_token: int | None = None,
        execution_id: str | None = None,
    ) -> ArrangeJob:
        when = _utc_datetime(now)

        async def write(db):
            current = await self._owned_running(
                db,
                job_id,
                worker_id,
                fencing_token=fencing_token,
                execution_id=execution_id,
            )
            occurrence_row = await db.get(CoreArrangeOccurrence, current.occurrence_id)
            if occurrence_row is not None:
                occurrence = _occurrence_from_row(occurrence_row)
                await db.execute(
                    update(CoreArrangeOccurrence)
                    .where(CoreArrangeOccurrence.id == occurrence.id)
                    .values(**_occurrence_values(replace(
                        occurrence,
                        status="completed",
                        completed_at=when,
                        last_error="",
                        result=_json_safe(result or {}),
                        updated_at=when,
                    )))
                )
            run_count = current.run_count + 1
            trigger_type = str(current.trigger.get("type") or "")
            repeat = trigger_type in {"interval", "calendar", "event"} and (
                current.max_runs is None or run_count < current.max_runs
            )
            pending_event = trigger_type == "event" and await self._has_pending_occurrence(db, job_id)
            next_status: ArrangeStatus = (
                "scheduled" if repeat and pending_event
                else "waiting" if repeat and trigger_type == "event"
                else "scheduled" if repeat
                else "completed"
            )
            updated = replace(
                current,
                status=next_status,
                next_run_at=(
                    when if repeat and pending_event
                    else next_arrange_run(current.trigger, when) if repeat
                    else None
                ),
                run_count=run_count,
                occurrence_id="" if repeat else current.occurrence_id,
                checkpoint={} if repeat else current.checkpoint,
                signal={},
                lease_owner="",
                lease_expires_at=None,
                execution_id="",
                last_error="",
                revision=current.revision + 1,
                updated_at=when,
            )
            statement = update(CoreArrangeJob).where(
                CoreArrangeJob.id == job_id,
                CoreArrangeJob.revision == current.revision,
                CoreArrangeJob.lease_owner == worker_id,
            )
            if fencing_token is not None:
                statement = statement.where(CoreArrangeJob.fencing_token == fencing_token)
            if execution_id is not None:
                statement = statement.where(CoreArrangeJob.execution_id == execution_id)
            job_update = await db.execute(statement.values(**_arrange_values(updated)))
            if job_update.rowcount != 1:
                raise RuntimeError(f"Arrange job lease lost: {job_id}")
            if next_status == "completed":
                await self._cancel_pending_occurrences(db, job_id, when)
            return updated

        return await self.write_coordinator.run(write)

    async def fail_run(
        self,
        *,
        job_id: str,
        worker_id: str,
        now: datetime,
        error: str,
        fencing_token: int | None = None,
        execution_id: str | None = None,
    ) -> ArrangeJob:
        when = _utc_datetime(now)

        async def write(db):
            current = await self._owned_running(
                db,
                job_id,
                worker_id,
                fencing_token=fencing_token,
                execution_id=execution_id,
            )
            occurrence_row = await db.get(CoreArrangeOccurrence, current.occurrence_id)
            retry = False
            if occurrence_row is not None:
                occurrence = _occurrence_from_row(occurrence_row)
                retry = occurrence.attempt_count < 3
                await db.execute(
                    update(CoreArrangeOccurrence)
                    .where(CoreArrangeOccurrence.id == occurrence.id)
                    .values(**_occurrence_values(replace(
                        occurrence,
                        status="pending" if retry else "failed",
                        started_at=None if retry else occurrence.started_at,
                        completed_at=None if retry else when,
                        last_error=str(error or "arranged operation failed"),
                        updated_at=when,
                    )))
                )
            updated = replace(
                current,
                status="scheduled" if retry else "failed",
                next_run_at=when if retry else None,
                signal={},
                lease_owner="",
                lease_expires_at=None,
                execution_id="",
                last_error=str(error or "arranged operation failed"),
                revision=current.revision + 1,
                updated_at=when,
            )
            statement = update(CoreArrangeJob).where(
                CoreArrangeJob.id == job_id,
                CoreArrangeJob.revision == current.revision,
                CoreArrangeJob.lease_owner == worker_id,
            )
            if fencing_token is not None:
                statement = statement.where(CoreArrangeJob.fencing_token == fencing_token)
            if execution_id is not None:
                statement = statement.where(CoreArrangeJob.execution_id == execution_id)
            result = await db.execute(statement.values(**_arrange_values(updated)))
            if result.rowcount != 1:
                raise RuntimeError(f"Arrange job lease lost: {job_id}")
            return updated

        return await self.write_coordinator.run(write)

    async def recover_running(self, *, now: datetime) -> int:
        # Only reclaim jobs whose lease has actually expired — resetting every
        # running job would steal live work from another worker instance
        # sharing the DB (audit 07 S2: instance B startup double-ran instance
        # A's in-flight jobs).
        when = _utc_datetime(now)

        async def write(db):
            running_rows = (
                await db.execute(
                    select(CoreArrangeJob).where(
                        CoreArrangeJob.status == "running",
                        CoreArrangeJob.lease_expires_at.is_not(None),
                        CoreArrangeJob.lease_expires_at <= when,
                    )
                )
            ).scalars().all()
            for row in running_rows:
                if row.occurrence_id:
                    await db.execute(
                        update(CoreArrangeOccurrence)
                        .where(
                            CoreArrangeOccurrence.id == row.occurrence_id,
                            CoreArrangeOccurrence.status == "running",
                        )
                        .values(status="pending", started_at=None, updated_at=when)
                    )
            result = await db.execute(
                update(CoreArrangeJob)
                .where(
                    CoreArrangeJob.status == "running",
                    CoreArrangeJob.lease_expires_at.is_not(None),
                    CoreArrangeJob.lease_expires_at <= when,
                )
                .values(
                    status="scheduled",
                    next_run_at=when,
                    lease_owner="",
                    lease_expires_at=None,
                    execution_id="",
                    revision=CoreArrangeJob.revision + 1,
                    updated_at=when,
                )
                # Skip ORM session synchronization: the WHERE would be
                # Python-evaluated against the naive SQLite-read lease column
                # vs the aware `when` (TypeError) once rows are loaded in this
                # session (e.g. a test seeding an expired lease).
                .execution_options(synchronize_session=False)
            )
            return int(result.rowcount or 0)

        return await self.write_coordinator.run(write)

    async def count_queued(self, *, now: datetime) -> int:
        when = _utc_datetime(now)
        async with self.session_factory() as db:
            row = (
                await db.execute(
                    select(func.count())
                    .select_from(CoreArrangeJob)
                    .where(
                        CoreArrangeJob.status == "scheduled",
                        CoreArrangeJob.next_run_at.is_not(None),
                        CoreArrangeJob.next_run_at <= when,
                    )
                )
            ).scalar_one()
        return int(row or 0)

    async def atomic_interrupt(
        self, job_id: str, *, target: Literal["paused", "cancelled"], now: datetime
    ) -> ArrangeJob:
        # user:“运行中任务暂停误变取消”+(目标状态、下一代 token 与执行作废
        # 必须在同一个 BEGIN IMMEDIATE 事务里完成，旧执行随后无法回写)。
        when = _utc_datetime(now)

        async def write(db):
            row = await db.get(CoreArrangeJob, job_id)
            if row is None:
                raise LookupError(f"Arrange job not found: {job_id}")
            if row.status == target:
                return _arrange_from_row(row)
            if row.status in {"completed", "failed", "cancelled"}:
                raise ValueError(f"Arrange job is terminal: {job_id}")
            current = _arrange_from_row(row)
            occurrence_row = (
                await db.get(CoreArrangeOccurrence, current.occurrence_id)
                if current.occurrence_id
                else None
            )
            if occurrence_row is not None:
                occurrence = _occurrence_from_row(occurrence_row)
                await db.execute(
                    update(CoreArrangeOccurrence)
                    .where(CoreArrangeOccurrence.id == occurrence.id)
                    .values(**_occurrence_values(replace(
                        occurrence,
                        status="pending" if target == "paused" else "cancelled",
                        started_at=None,
                        completed_at=None if target == "paused" else when,
                        updated_at=when,
                    )))
                )
            trigger = dict(current.trigger)
            if target == "paused":
                trigger["_paused_from"] = (
                    "waiting" if current.status == "waiting" else "scheduled"
                )
            updated = replace(
                current,
                status=target,  # type: ignore[arg-type]
                trigger=trigger,
                next_run_at=current.next_run_at if target == "paused" else None,
                lease_owner="",
                lease_expires_at=None,
                execution_id="",
                fencing_token=current.fencing_token + 1,
                revision=current.revision + 1,
                updated_at=when,
            )
            result = await db.execute(
                update(CoreArrangeJob)
                .where(
                    CoreArrangeJob.id == job_id,
                    CoreArrangeJob.revision == current.revision,
                )
                .values(**_arrange_values(updated))
            )
            if result.rowcount != 1:
                raise RuntimeError(f"Arrange job changed concurrently: {job_id}")
            if target == "cancelled":
                await self._cancel_pending_occurrences(db, job_id, when)
            return updated

        return await self.write_coordinator.run(write)

    async def emit_signal(
        self,
        signal: dict[str, Any],
        *,
        now: datetime,
        job_id: str | None = None,
    ) -> SignalEmission:
        when = _utc_datetime(now)

        async def write(db):
            event_id = str(signal.get("event_id") or "").strip()
            if not event_id:
                raise ValueError("arrange signal requires event_id")
            if not str(signal.get("occurred_at") or "").strip():
                # 之前直接 signal["occurred_at"]：KeyError 从写事务里冒出来，
                # 变成一条读不懂的错误；event_id 为空则会以主键 "" 入库
                # （2026-09-25 审计 P3）。
                raise ValueError("arrange signal requires occurred_at")
            existing = await db.get(CoreArrangeSignal, event_id)
            if existing is not None:
                return SignalEmission(signal=_json_safe(existing.envelope_json), created=False)
            db.add(CoreArrangeSignal(
                event_id=event_id,
                event_type=str(signal.get("event_type") or ""),
                envelope_json=_json_safe(signal),
                occurred_at=_utc_datetime(datetime.fromisoformat(str(signal["occurred_at"]))),
                received_at=when,
            ))
            jobs = select(CoreArrangeJob).where(
                CoreArrangeJob.status.not_in(("completed", "failed", "cancelled"))
            )
            if job_id is not None:
                jobs = jobs.where(CoreArrangeJob.id == job_id)
            rows = (await db.execute(jobs)).scalars().all()
            occurrences: list[ArrangeOccurrence] = []
            for row in rows:
                trigger = row.trigger_json if isinstance(row.trigger_json, dict) else {}
                if (
                    str(trigger.get("type") or "") != "event"
                    or str(trigger.get("event_type") or trigger.get("key") or "")
                    != str(signal.get("event_type") or "")
                ):
                    continue
                occurrence = ArrangeOccurrence(
                    id=f"occ_{uuid.uuid4().hex}",
                    job_id=row.id,
                    signal_id=event_id,
                    signal=_json_safe(signal),
                    scheduled_at=when,
                    created_at=when,
                    updated_at=when,
                )
                db.add(_occurrence_row(occurrence))
                occurrences.append(occurrence)
                if row.status == "waiting":
                    await db.execute(
                        update(CoreArrangeJob)
                        .where(CoreArrangeJob.id == row.id, CoreArrangeJob.revision == row.revision)
                        .values(
                            status="scheduled",
                            next_run_at=when,
                            revision=row.revision + 1,
                            updated_at=when,
                        )
                    )
            await db.flush()
            return SignalEmission(
                signal=_json_safe(signal),
                created=True,
                occurrences=tuple(occurrences),
            )

        return await self.write_coordinator.run(write)

    @staticmethod
    def _occurrences_with_archive():
        return select(CoreArrangeOccurrence, CoreArrangeResultArchive).outerjoin(
            CoreArrangeResultArchive, CoreArrangeResultArchive.occurrence_id == CoreArrangeOccurrence.id,
        )

    async def get_occurrence(self, occurrence_id: str) -> ArrangeOccurrence | None:
        statement = self._occurrences_with_archive().where(CoreArrangeOccurrence.id == occurrence_id)
        async with self.session_factory() as db:
            matched = (await db.execute(statement)).one_or_none()
        if matched is None:
            return None
        row, archive = matched
        if archive is None:
            return _occurrence_from_row(row)
        return await asyncio.to_thread(_occurrence_from_row, row, archive=archive)

    async def list_occurrences(self, *, job_id: str | None = None, include_result: bool = True) -> list[ArrangeOccurrence]:
        statement = self._occurrences_with_archive() if include_result else select(
            CoreArrangeOccurrence
        ).options(defer(CoreArrangeOccurrence.result_json, raiseload=True))
        if job_id is not None:
            statement = statement.where(CoreArrangeOccurrence.job_id == job_id)
        statement = statement.order_by(CoreArrangeOccurrence.created_at, CoreArrangeOccurrence.id)
        async with self.session_factory() as db:
            rows = (await db.execute(statement)).all()
        if not include_result:
            return [_occurrence_from_row(row[0], include_result=False) for row in rows]
        if any(archive is not None for _, archive in rows):
            return await asyncio.to_thread(
                lambda: [_occurrence_from_row(row, archive=archive) for row, archive in rows]
            )
        return [_occurrence_from_row(row) for row, _ in rows]

    @staticmethod
    async def _cancel_pending_occurrences(db: Any, job_id: str, when: datetime) -> None:
        await db.execute(
            update(CoreArrangeOccurrence)
            .where(
                CoreArrangeOccurrence.job_id == job_id,
                CoreArrangeOccurrence.status == "pending",
            )
            .values(status="cancelled", completed_at=when, updated_at=when)
        )

    @staticmethod
    async def _has_pending_occurrence(db: Any, job_id: str) -> bool:
        row = (
            await db.execute(
                select(CoreArrangeOccurrence.id)
                .where(
                    CoreArrangeOccurrence.job_id == job_id,
                    CoreArrangeOccurrence.status == "pending",
                )
                .limit(1)
            )
        ).first()
        return row is not None

    @staticmethod
    async def _owned_running(
        db: Any,
        job_id: str,
        worker_id: str,
        *,
        fencing_token: int | None = None,
        execution_id: str | None = None,
    ) -> ArrangeJob:
        row = await db.get(CoreArrangeJob, job_id)
        if row is None:
            raise LookupError(f"Arrange job not found: {job_id}")
        if (
            row.status != "running"
            or row.lease_owner != worker_id
            or (fencing_token is not None and row.fencing_token != fencing_token)
            or (execution_id is not None and row.execution_id != execution_id)
        ):
            raise RuntimeError(f"Arrange job lease lost: {job_id}")
        return _arrange_from_row(row)


class SqlAlchemyObserverLifecycleStore:
    """ObserverLifecycleStore 的 SQLite 实现（写路径走统一写协调器）。"""

    _FIELDS = (
        "desired_state",
        "restart_policy",
        "last_exit_code",
        "last_exit_reason",
        "restart_count",
        "next_retry_at",
        "last_started_at",
        "last_stopped_at",
        "last_pid",
    )

    def __init__(self, session_factory: Any, write_coordinator: Any) -> None:
        self.session_factory = session_factory
        self.write_coordinator = write_coordinator

    async def get(self, observer_id: str) -> dict[str, Any] | None:
        key = str(observer_id or "")
        async with self.session_factory() as db:
            row = await db.get(CoreObserverLifecycle, key)
        if row is None:
            return None
        payload = {"observer_id": row.observer_id, "updated_at": row.updated_at or ""}
        for name in self._FIELDS:
            payload[name] = getattr(row, name)
        return payload

    async def upsert(self, observer_id: str, **fields: Any) -> dict[str, Any]:
        key = str(observer_id or "")
        if not key:
            raise ValueError("observer_id is required")

        async def write(db):
            row = await db.get(CoreObserverLifecycle, key)
            if row is None:
                row = CoreObserverLifecycle(observer_id=key)
                db.add(row)
                await db.flush()
            for name, value in fields.items():
                if name in self._FIELDS:
                    setattr(row, name, value)
            row.updated_at = datetime.now(timezone.utc).isoformat()
            await db.flush()
            return row

        row = await self.write_coordinator.run(write)
        payload = {"observer_id": row.observer_id, "updated_at": row.updated_at or ""}
        for name in self._FIELDS:
            payload[name] = getattr(row, name)
        return payload


@dataclass(frozen=True)
class CoreAppDb:
    path: Path
    engine: AsyncEngine
    session_factory: async_sessionmaker
    event_store: SqlAlchemyAppEventStore
    snapshot_store: SqlAlchemyThreadSnapshotStore
    runtime_state_store: SqlAlchemyRuntimeStateStore
    handoff_context_store: SqlAlchemyHandoffContextStore
    goal_store: GoalStore
    arrange_store: ArrangeStore
    project_store: CoreProjectStore
    sync_journal: Any
    workspace_id: str
    persistence: AppPersistenceHost
    # user:“Observer 正常退出与失败重启策略”+(生命周期持久化，跨进程重启仍生效)。
    observer_lifecycle: Any = None
    superagent_store: Any = None
    member_defaults: dict = field(default_factory=dict)
    session_actors: SessionActorRegistry = field(default_factory=SessionActorRegistry)
    artifact_store: Any = None
    pool_telemetry: PoolTelemetry | None = None
    # 写与读分池，写池只在关闭时释放，见 open_core_app_db。
    write_engine: AsyncEngine | None = None
    write_pool_telemetry: PoolTelemetry | None = None
    rust_db: RustCoreDb | None = None

    async def close(self) -> None:
        if self.rust_db is not None:
            self.rust_db.close()
        register_rust_db(self.session_factory, None)
        # user:“覆盖异常中断、任务取消、超时、并发竞争、数据库断连及应用退出等场景”+(退出前先停观测并把池的最终占用写进日志，留下“连接有没有回落”的证据，再释放所有池内连接)。
        write_telemetry = self.write_pool_telemetry
        if write_telemetry is not None:
            await write_telemetry.stop()
            try:
                write_final = write_telemetry.snapshot()
            except Exception:  # noqa: BLE001 - shutdown must never fail on diagnostics
                write_final = None
            if write_final is not None:
                log = _logger.warning if write_final.checked_out else _logger.info
                log("[db:pool] write pool shutdown %s", write_final.as_dict())
        # user:“WAL 不允许持续无界增长”+(退出前收口一次：不让本轮留下的 WAL 跨会话累积)。
        try:
            await wal_maintenance_once(self.session_factory, aggressive=True)
        except Exception:  # noqa: BLE001 - shutdown must never fail on housekeeping
            _logger.warning("[db:pool] WAL truncate on shutdown failed", exc_info=True)
        if self.write_engine is not None:
            await self.write_engine.dispose()
        telemetry = self.pool_telemetry
        if telemetry is not None:
            await telemetry.stop()
            try:
                final = telemetry.snapshot()
            except Exception:  # noqa: BLE001 - shutdown must never fail on diagnostics
                final = None
            if final is not None:
                log = _logger.warning if final.checked_out else _logger.info
                log("[db:pool] shutdown %s", final.as_dict())
        await self.engine.dispose()


async def open_core_app_db(
    path: Path | str,
    *,
    member_defaults: dict | None = None,
    workspace_id: str | None = None,
    project_roots: list[Path | str] | None = None,
    project_roots_file: Path | str | None = None,
) -> CoreAppDb:
    open_started = perf_counter()
    async with _database_startup_phase("path and engine setup"):
        db_path = Path(path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        # user:“长回合 + 多子代理时数据库被锁死”+(复用有上限的连接，避免每次读写重复建连、设置 PRAGMA 和关闭最后连接时的检查点)。
        engine = create_async_engine(
            _sqlite_url(db_path),
            future=True,
            # user:“QueuePool limit of size 4 overflow 4 reached, connection timed out, timeout 30.00”+(用带等待统计的池，池满时能定位到占用者，而不是只在别的请求上抛超时)。
            poolclass=InstrumentedAsyncQueuePool,
            pool_size=DEFAULT_POOL_SIZE,
            max_overflow=DEFAULT_MAX_OVERFLOW,
            # 失败要快：30 秒检出超时会让每个轮询都堆成新积压，队列永远排不空（实测单请求等了 313 秒）。
            pool_timeout=DEFAULT_POOL_TIMEOUT,
        )
        configure_sqlite_engine(engine)
        pool_telemetry = attach_pool_telemetry(engine, checkout_timeout=DEFAULT_POOL_TIMEOUT).start()
        # user:“Unexpected error: QueuePool limit of size 8 overflow 8 reached”+(写是回合的关键路径，
        # 不能和并发的读抢同一个池：读占满时写拿不到连接，整轮对话会被判失败)。
        write_engine = create_async_engine(
            _sqlite_url(db_path),
            future=True,
            poolclass=InstrumentedAsyncQueuePool,
            pool_size=WRITE_POOL_SIZE,
            max_overflow=WRITE_MAX_OVERFLOW,
            pool_timeout=WRITE_POOL_TIMEOUT,
        )
        configure_sqlite_engine(write_engine)
        write_pool_telemetry = attach_pool_telemetry(
            write_engine, checkout_timeout=WRITE_POOL_TIMEOUT
        ).start()
        _logger.info(
            "[db:pool] write pool configured size=%d overflow=%d timeout=%.1fs",
            WRITE_POOL_SIZE,
            WRITE_MAX_OVERFLOW,
            WRITE_POOL_TIMEOUT,
        )
        _logger.info(
            "[db:pool] configured size=%d overflow=%d timeout=%.1fs capacity=%d",
            DEFAULT_POOL_SIZE,
            DEFAULT_MAX_OVERFLOW,
            DEFAULT_POOL_TIMEOUT,
            DEFAULT_POOL_SIZE + DEFAULT_MAX_OVERFLOW,
        )

    async with _database_startup_phase("connection and initial PRAGMAs"):
        # user:“覆盖异常中断、任务取消、超时、并发竞争、数据库断连及应用退出等场景”+(启动中途失败也要把引擎和它已建的连接放回去，否则一次失败的重启会留下孤儿池)。
        try:
            connection = await engine.connect()
        except BaseException:
            await pool_telemetry.stop()
            await write_pool_telemetry.stop()
            await engine.dispose()
            await write_engine.dispose()
            raise

    try:
        async with _database_startup_phase("schema transaction"):
            async with connection.begin():
                async with _database_startup_phase("table creation"):
                    await connection.run_sync(CoreDbBase.metadata.create_all)
                    await connection.execute(text(ARRANGE_ARCHIVE_DELETE_TRIGGER))
                async with _database_startup_phase("workspace identity check"):
                    resolved_workspace_id = await _ensure_workspace_identity(
                        connection,
                        workspace_id,
                    )
                async with _database_startup_phase("schema version check"):
                    schema_version = await _core_schema_version(connection)
                if schema_version < CORE_SCHEMA_VERSION:
                    async with _database_startup_phase("core schema migration"):
                        await _migrate_core_app_schema(
                            connection,
                            workspace_id=resolved_workspace_id,
                        )
                    async with _database_startup_phase("schema version update"):
                        await _set_core_schema_version(connection, CORE_SCHEMA_VERSION)
                # 版本号已经是当前值、但库来自旧代码或旧备份时，缺的列照样要补上。
                async with _database_startup_phase("late-column checks and repairs"):
                    await _ensure_late_columns(connection)
                    await connection.run_sync(lambda conn: next(
                        index for index in CoreArtifact.__table__.indexes
                        if index.name == "idx_core_artifacts_turn_receipts"
                    ).create(conn, checkfirst=True))
                # create_all does not add indexes to an already existing table.
                async with _database_startup_phase("client message lookup index"):
                    await connection.run_sync(lambda conn: next(
                        index for index in CoreAppEvent.__table__.indexes
                        if index.name == "idx_core_events_client_message"
                    ).create(conn, checkfirst=True))
                async with _database_startup_phase("sidebar completion lookup index"):
                    await connection.run_sync(lambda conn: next(
                        index for index in CoreThreadSnapshotTurn.__table__.indexes
                        if index.name == "idx_core_snapshot_turns_latest_completed"
                    ).create(conn, checkfirst=True))
    except BaseException:
        # user:“覆盖异常中断、任务取消、超时、并发竞争、数据库断连及应用退出等场景”+(迁移/建表失败同样必须释放池，不能留下半开的引擎)。
        await pool_telemetry.stop()
        await write_pool_telemetry.stop()
        await engine.dispose()
        await write_engine.dispose()
        raise
    finally:
        await connection.close()

    # user:“WAL 不允许持续无界增长”+(上次异常退出可能留下几百 MB 的 WAL；启动时还没有并发读，
    # 是唯一能安全截断的时刻，也让崩溃恢复不必从巨大的 WAL 重放)。
    try:
        await wal_maintenance_once(
            async_sessionmaker(engine, expire_on_commit=False), aggressive=True
        )
    except Exception:  # noqa: BLE001 - startup must not fail on WAL housekeeping
        _logger.warning("[startup:database] WAL truncate on startup failed", exc_info=True)

    async with _database_startup_phase("store assembly"):
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        # 写协调器只用自己的连接，读池再满也不影响事件落库。
        write_session_factory = async_sessionmaker(write_engine, expire_on_commit=False)
        write_coordinator = SQLiteWriteCoordinator(write_session_factory)
        rust_db = RustCoreDb.try_open(db_path)
        register_rust_db(session_factory, rust_db)
        register_rust_db(write_session_factory, rust_db)
        from .project_store import CoreProjectStore
        from .sync_store import CoreSyncJournal
        from lamtools_core.artifact.store import ArtifactStore

        sync_journal = CoreSyncJournal(
            session_factory,
            write_coordinator,
            workspace_id=resolved_workspace_id,
        )
        event_store = SqlAlchemyAppEventStore(
            CoreAppEvent,
            sync_change_model=CoreSyncChange,
            workspace_id=resolved_workspace_id,
            rust_db=rust_db,
        )
        snapshot_store = SqlAlchemyThreadSnapshotStore(
            CoreThreadSnapshot,
            item_model=CoreThreadSnapshotItem,
            projector=CoreAppSnapshotProjector(),
            event_model=CoreAppEvent,
            rust_db=rust_db,
        )
        persistence = AppPersistenceHost(
            event_store,
            snapshot_store,
            session_factory=session_factory,
            write_coordinator=write_coordinator,
        )
        session_actors = SessionActorRegistry()
        core_db = CoreAppDb(
            path=db_path,
            engine=engine,
            session_factory=session_factory,
            event_store=event_store,
            snapshot_store=snapshot_store,
            runtime_state_store=SqlAlchemyRuntimeStateStore(
                session_factory,
                write_coordinator,
                sync_journal=sync_journal,
                rust_db=rust_db,
            ),
            handoff_context_store=SqlAlchemyHandoffContextStore(
                session_factory,
                write_coordinator,
            ),
            goal_store=SqlAlchemyGoalStore(session_factory, write_coordinator),
            arrange_store=SqlAlchemyArrangeStore(session_factory, write_coordinator),
            observer_lifecycle=SqlAlchemyObserverLifecycleStore(
                session_factory, write_coordinator
            ),
            superagent_store=SqlAlchemySuperagentStore(
                session_factory, write_coordinator, CoreSuperagentRecord
            ),
            project_store=CoreProjectStore(
                session_factory,
                write_coordinator,
                project_roots=project_roots,
                project_roots_file=project_roots_file,
                workspace_id=resolved_workspace_id,
                sync_journal=sync_journal,
            ),
            sync_journal=sync_journal,
            workspace_id=resolved_workspace_id,
            persistence=persistence,
            member_defaults=dict(member_defaults or {}),
            session_actors=session_actors,
            pool_telemetry=pool_telemetry,
            write_engine=write_engine,
            write_pool_telemetry=write_pool_telemetry,
            rust_db=rust_db,
            artifact_store=ArtifactStore(
                session_factory,
                write_coordinator,
            ),
        )
    _logger.info(
        "[startup:database] open complete in %.3fs",
        perf_counter() - open_started,
    )
    return core_db


async def persist_core_run_items(db: CoreAppDb, run_items: list[RunItemEvent]) -> dict[str, Any] | None:
    if not run_items:
        return None
    if db.persistence.can_use_rust_write:
        # user:“实现，我需要最后可感觉到的体验优化”+(批量事件落库与快照增量投影直接走 Rust 单次事务，提交后立即刷新缓存)。
        _, snapshot = await db.persistence.append_batch_atomic(
            run_item_events=run_items,
            return_state=True,
        )
        return snapshot
    snapshot: dict[str, Any] | None = None
    async def write(session):
        snapshot: dict[str, Any] | None = None
        envelopes_by_thread: dict[str, list[Any]] = {}
        for item in run_items:
            envelope = await db.event_store.append_run_item_event(session, item)
            envelopes_by_thread.setdefault(envelope.thread_id, []).append(envelope)
        for envelopes in envelopes_by_thread.values():
            snapshot = await db.snapshot_store.apply_many(session, envelopes)
            await db.event_store.refresh_envelopes(session, envelopes)
        return snapshot

    return await db.persistence.write(write)


async def list_core_sessions(db: CoreAppDb) -> list[dict[str, Any]]:
    if db.rust_db is not None and db.rust_db.is_active:
        return list(await db.rust_db.call("list_core_sessions"))
    async with db.session_factory() as session:
        result = await session.execute(select(CoreThreadSnapshot).order_by(CoreThreadSnapshot.updated_at.desc()))
        rows = result.scalars().all()
    return [_snapshot_summary(row) for row in rows]


async def show_core_session(db: CoreAppDb, thread_id: str) -> dict[str, Any]:
    async with db.session_factory() as session:
        snapshot = await db.snapshot_store.load(session, thread_id)
        events = await db.event_store.list_thread(session, thread_id=thread_id)
    return {
        "thread_id": thread_id,
        "snapshot": snapshot,
        "events": [event.to_dict() for event in events],
    }


def _snapshot_summary(row: CoreThreadSnapshot) -> dict[str, Any]:
    snapshot = dict(row.snapshot_json or {})
    return {
        "thread_id": row.thread_id,
        "status": snapshot.get("status") or "",
        "snapshot_seq": int(row.snapshot_seq or 0),
        "updated_at": row.updated_at.isoformat() if row.updated_at else "",
    }


def _sqlite_url(path: Path) -> str:
    return f"sqlite+aiosqlite:///{path.resolve().as_posix()}"


async def _ensure_workspace_identity(connection: Any, requested: str | None) -> str:
    result = await connection.execute(
        text("SELECT workspace_id FROM core_workspace_identity WHERE id = 1")
    )
    row = result.first()
    if row is not None and str(row[0] or "").strip():
        return str(row[0]).strip()
    value = str(requested or "").strip() or f"workspace_{uuid.uuid4().hex}"
    await connection.execute(
        text(
            "INSERT INTO core_workspace_identity (id, workspace_id, created_at) "
            "VALUES (1, :workspace_id, :created_at)"
        ),
        {"workspace_id": value, "created_at": datetime.now(timezone.utc)},
    )
    return value


async def _core_schema_version(connection: Any) -> int:
    value = await connection.scalar(
        select(CoreDbMetadata.value).where(CoreDbMetadata.key == "schema_version")
    )
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


async def _set_core_schema_version(connection: Any, version: int) -> None:
    await connection.execute(
        text(
            "INSERT INTO core_db_metadata (key, value, updated_at) "
            "VALUES ('schema_version', :value, :updated_at) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at"
        ),
        {"value": str(version), "updated_at": datetime.now()},
    )


#: 模型里后加的列（表名 → 列名 → 列定义）。`create_all` 只建缺的表、从不补列，
#: 而增量迁移整体挂在 schema 版本号后面：一个版本号已经是当前值、内容却来自旧代码
#: 或旧备份的库，这些列就永远补不上（2026-10-03：本机开发库的
#: core_artifacts.favorite 缺失，资料库整个报 "no such column"）。
#: 补列本身幂等，所以每次打开都兜一遍，外加载荷只是一次 PRAGMA。
_LATE_COLUMNS: dict[str, dict[str, str]] = {
    "core_app_events": {
        "workspace_id": "VARCHAR(128) NOT NULL DEFAULT ''",
        "entity_type": "VARCHAR(64) NOT NULL DEFAULT 'thread.event'",
        "entity_id": "VARCHAR(256) NOT NULL DEFAULT ''",
        "event_seq": "INTEGER NOT NULL DEFAULT 0",
        "revision": "INTEGER NOT NULL DEFAULT 0",
        "event_type": "VARCHAR(128) NOT NULL DEFAULT ''",
    },
    "core_thread_snapshots": {
        "revision": "INTEGER NOT NULL DEFAULT 0",
        "active_turn_id": "VARCHAR(64)",
        "workspace_pin_order": "INTEGER",
        "workspace_session_order": "INTEGER",
    },
    # Snapshot item types were added without bumping schema_version. Older
    # v3 databases (and Python-only hosts) must be repaired before any ORM read.
    # Keep legacy rows nullable; the projection/outline code understands them.
    "core_thread_snapshot_items": {"item_type": "VARCHAR(64)"},
    "core_artifacts": {
        "favorite": "BOOLEAN NOT NULL DEFAULT 0",
        "folder": "VARCHAR(512) NOT NULL DEFAULT ''",
        "tags_json": "JSON NOT NULL DEFAULT '[]'",
        "rating": "INTEGER NOT NULL DEFAULT 0",
        # user:“素材必须自带用法”“用完没有痕迹”+(旧库补上用法与使用痕迹四列)。
        "usage_json": "JSON NOT NULL DEFAULT '{}'",
        "usage_count": "INTEGER NOT NULL DEFAULT 0",
        "last_used_at": "DATETIME",
        "used_in_json": "JSON NOT NULL DEFAULT '[]'",
    },
    "core_projects": {
        "workspace_id": "VARCHAR(128) NOT NULL DEFAULT ''",
        "revision": "INTEGER NOT NULL DEFAULT 1",
        "icon_key": "VARCHAR(32) NOT NULL DEFAULT 'folder'",
        "color_key": "VARCHAR(32) NOT NULL DEFAULT 'gray'",
    },
    "core_arrange_jobs": {
        # user:“新增数据库字段必须使用安全、可重复的迁移”+(走 PRAGMA 差集补列，
        # 不依赖 schema_version 门控，已升级的库再缺列也能补上)。
        "execution_id": "VARCHAR(64) NOT NULL DEFAULT ''",
    },
    "core_history_entries": {"revision": "INTEGER NOT NULL DEFAULT 0"},
    "core_sync_changes": {
        "workspace_id": "VARCHAR(128) NOT NULL DEFAULT ''",
        "event_type": "VARCHAR(128) NOT NULL DEFAULT ''",
        "revision": "INTEGER NOT NULL DEFAULT 0",
    },
}


async def _ensure_late_columns(connection: Any) -> None:
    """补齐模型里后加的列；表还不存在时跳过（`create_all` 会按当前模型建全）。"""
    snapshot_revision_added = False
    for table, columns in _LATE_COLUMNS.items():
        existing = {
            row["name"]
            for row in (await connection.execute(text(f"PRAGMA table_info({table})"))).mappings()
        }
        if not existing:
            continue
        added: set[str] = set()
        for column, definition in columns.items():
            if column not in existing:
                await connection.execute(text(
                    f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
                ))
                added.add(column)
        if table == "core_thread_snapshot_items":
            # create_all skips existing tables and their missing indexes. The
            # Rust hotpath creates the same index; this also repairs a partially
            # upgraded DB that already has the column but not the index.
            await connection.execute(text(
                "CREATE INDEX IF NOT EXISTS idx_core_snapshot_items_thread_type_seq "
                "ON core_thread_snapshot_items (thread_id, item_type, seq)"
            ))
        if table == "core_thread_snapshots" and "revision" in added:
            # 刚补的列全是默认 0，而快照 JSON / 事件锚点里可能已经有值。
            # 客户端见过的修订号不能高于服务端，所以补完立刻按手头的最可靠
            # 依据回填一次（只在这张表这一次；之后由写入侧维持单调）。
            snapshot_revision_added = True
            await connection.execute(text(
                "UPDATE core_thread_snapshots SET revision = MAX("
                "revision, snapshot_seq, "
                "COALESCE(json_extract(CASE WHEN json_valid(snapshot_json) "
                "THEN snapshot_json END, '$.revision'), 0)) "
                "WHERE revision = 0"
            ))
    await _repair_artifact_last_used_at(connection)
    await _ensure_thread_revision_repair(
        connection,
        column_added=snapshot_revision_added,
    )


#: 旧库把 core_artifacts.last_used_at 建成了 ``VARCHAR(64) NOT NULL DEFAULT ''``；
#: 模型后来改成可空的 DateTime，又没有数据迁移，于是 ORM 每次读这一列都会拿空串
#: 去 fromisoformat 并抛 ValueError。症状是资料库查询、成果登记和附件上传全部 500
#: （2026-11-12：本机 constant 库 2635 行成果、last_used_at 全是空串）。
_ARTIFACT_TIMESTAMP_REBUILD_TABLE = "core_artifacts_rebuild"
_ARTIFACT_TIMESTAMP_COLUMN = "last_used_at"


def _declared_type_is_temporal(declared: object) -> bool:
    upper = str(declared or "").upper()
    return "DATE" in upper or "TIME" in upper


async def _repair_artifact_last_used_at(connection: Any) -> None:
    """把历史遗留下来的 TEXT last_used_at 重建为可空 DateTime。

    user:“附件上传总是失败，排查”+(上传会在成果登记时读 core_artifacts，
    空串日期让这一步直接抛错；启动时必须先把这列修好，空串还原成 NULL)。
    只在列声明不是时间类型时动作，且整体幂等：修好之后每次启动都跳过。
    """
    info = {
        row["name"]: row
        for row in (await connection.execute(text("PRAGMA table_info(core_artifacts)"))).mappings()
    }
    column = info.get(_ARTIFACT_TIMESTAMP_COLUMN)
    if column is None or _declared_type_is_temporal(column["type"]):
        return
    model_columns = [item.name for item in CoreArtifact.__table__.columns]
    if any(name not in info for name in model_columns):
        # 列都不齐时交给 create_all / 补列，重建成新表只会丢掉未知的旧列。
        _logger.warning(
            "[startup:database] core_artifacts.last_used_at 仍是文本类型，但表结构不完整，跳过重建"
        )
        return
    from sqlalchemy.schema import CreateTable

    create_sql = str(
        CreateTable(CoreArtifact.__table__).compile(dialect=connection.dialect)
    )
    rebuild_sql = create_sql.replace(
        "CREATE TABLE core_artifacts", f"CREATE TABLE {_ARTIFACT_TIMESTAMP_REBUILD_TABLE}", 1
    )
    await connection.execute(text(f"DROP TABLE IF EXISTS {_ARTIFACT_TIMESTAMP_REBUILD_TABLE}"))
    await connection.execute(text(rebuild_sql))
    selecting = [
        f"NULLIF(TRIM({name}), '')"
        if name == _ARTIFACT_TIMESTAMP_COLUMN
        else f'"{name}"'
        for name in model_columns
    ]
    await connection.execute(text(
        f"INSERT INTO {_ARTIFACT_TIMESTAMP_REBUILD_TABLE} ({', '.join(model_columns)}) "
        f"SELECT {', '.join(selecting)} FROM core_artifacts"
    ))
    await connection.execute(text("DROP TABLE core_artifacts"))
    await connection.execute(text(
        f"ALTER TABLE {_ARTIFACT_TIMESTAMP_REBUILD_TABLE} RENAME TO core_artifacts"
    ))
    # 旧表带走了它的索引，重建后必须按模型补回来。
    def _create_indexes(conn: Any) -> None:
        for index in CoreArtifact.__table__.indexes:
            index.create(conn, checkfirst=True)
    await connection.run_sync(_create_indexes)
    _logger.info("[startup:database] core_artifacts.last_used_at 已从文本列重建为可空时间列")


#: Marker recording that the one-time thread-revision repair has been applied.
THREAD_REVISION_REPAIR_MARKER = "thread_revision_repair_v1"

#: user:“刚才启动 constant 的时候，后端启动失败了”+(一条快照的 revision 落后就会触发
#: 全量修补；大库上单条 SQL 跑了几十分钟，超过桌面端 90 秒的等待就报启动失败。)
#: 每次启动给修补留的预算；超出的快照留到下次启动，绝不让修补挡住应用可用。
THREAD_REVISION_REPAIR_BUDGET_SECONDS = 5.0


async def _metadata_flag(connection: Any, key: str) -> bool:
    value = await connection.scalar(
        select(CoreDbMetadata.value).where(CoreDbMetadata.key == key)
    )
    return value is not None and str(value) != ""


async def _set_metadata_flag(connection: Any, key: str) -> None:
    await connection.execute(
        text(
            "INSERT INTO core_db_metadata (key, value, updated_at) "
            "VALUES (:key, '1', :updated_at) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at"
        ),
        {"key": key, "updated_at": datetime.now()},
    )


async def _thread_revision_repair_is_needed(connection: Any) -> bool:
    """Cheap schema probe: does any snapshot row still carry the legacy signature?

    Reads only the small ``core_thread_snapshots`` table and never
    ``core_app_events``, so the decision cannot scale with the event count.
    The signature is the default-0 row that already has projected content, plus
    any row whose revision fell below its own snapshot_seq.
    """
    row = await connection.scalar(
        text(
            "SELECT 1 FROM core_thread_snapshots "
            "WHERE (revision = 0 AND snapshot_seq > 0) OR revision < snapshot_seq "
            "LIMIT 1"
        )
    )
    return row is not None


async def _ensure_thread_revision_repair(connection: Any, *, column_added: bool) -> None:
    """Repair legacy snapshot revisions within a bounded startup budget.

    Only stale snapshot rows are visited; healthy boots still skip the event
    log entirely. When the repair cannot finish inside
    ``THREAD_REVISION_REPAIR_BUDGET_SECONDS`` the marker is not written, so the
    remaining rows are retried on the next boot instead of blocking this one.
    """
    # Restored/imported rows can carry the legacy signature even after the
    # marker was written. Probe snapshots on every boot, never the event log.
    marked = await _metadata_flag(connection, THREAD_REVISION_REPAIR_MARKER)
    if not column_added and not await _thread_revision_repair_is_needed(connection):
        if not marked:
            await _set_metadata_flag(connection, THREAD_REVISION_REPAIR_MARKER)
        return
    complete = await _repair_thread_revisions(connection)
    if complete:
        await _set_metadata_flag(connection, THREAD_REVISION_REPAIR_MARKER)


async def _repair_thread_revisions(connection: Any) -> bool:
    """把会话的 CAS 修订号抬到"该会话事件里出现过的最高值"。

    修订号是客户端写入时的乐观锁期望值：客户端只要见过更高的值（快照与
    事件都在其中）本地就只增不减，而服务端是按快照行上的修订号做 CAS 的。
    行上的值一旦低于客户端见过的值，该会话的每次写入都会被判冲突；刷新
    回来的快照又因"不能回退"被客户端丢弃，会话从此改不动——压缩上下文、
    发消息、编辑全部失败（2026-10-04：本机开发库 d638…4b 的会话行上是 0、
    事件里已到 363，症状即"无法压缩，压缩失败"）。

    user:“刚才启动 constant 的时候，后端启动失败了”+(原实现对每条快照执行一次
    ``MAX(revision)`` 相关子查询；24GB 的库里一条 589 行的会话就要 5 秒，179 条
    快照直接把启动拖过 90 秒的健康检查。)
    修订号本应随 seq 单调，因此先只读该会话按 seq 最新的那一条事件（走
    ``UNIQUE(thread_id, seq)``，只回表一行）；只有它反而低于快照时，才退回全量
    聚合兜底。返回是否处理完所有快照。
    """
    started = perf_counter()
    rows = (
        await connection.execute(text(
            "SELECT thread_id, revision FROM core_thread_snapshots "
            "WHERE (revision = 0 AND snapshot_seq > 0) OR revision < snapshot_seq"
        ))
    ).mappings().all()
    deferred = 0
    for row in rows:
        if perf_counter() - started > THREAD_REVISION_REPAIR_BUDGET_SECONDS:
            deferred += 1
            continue
        thread_id = str(row["thread_id"])
        current = int(row["revision"] or 0)
        latest = await connection.scalar(
            text(
                "SELECT revision FROM core_app_events "
                "WHERE thread_id = :thread_id ORDER BY seq DESC LIMIT 1"
            ),
            {"thread_id": thread_id},
        )
        target = max(current, int(latest or 0))
        if target <= current:
            # 异常数据（最新事件反而更低）：退回一次索引聚合兜底。
            target = max(
                current,
                int(await connection.scalar(
                    text(
                        "SELECT MAX(revision) FROM core_app_events "
                        "WHERE thread_id = :thread_id"
                    ),
                    {"thread_id": thread_id},
                ) or 0),
            )
        if target > current:
            await connection.execute(
                text(
                    "UPDATE core_thread_snapshots SET revision = :revision "
                    "WHERE thread_id = :thread_id"
                ),
                {"revision": target, "thread_id": thread_id},
            )
    if deferred:
        _logger.warning(
            "[startup:database] thread revision repair deferred for %d snapshot(s) "
            "after %.1fs; the next boot will retry",
            deferred,
            THREAD_REVISION_REPAIR_BUDGET_SECONDS,
        )
    return deferred == 0


async def _migrate_core_app_schema(connection: Any, *, workspace_id: str = "") -> None:
    # v3: the structured memory store was replaced by a file-backed memory
    # library; drop the orphaned table from existing databases.
    await connection.execute(text("DROP TABLE IF EXISTS core_memories"))
    app_event_columns = {
        row["name"]
        for row in (await connection.execute(text("PRAGMA table_info(core_app_events)"))).mappings()
    }
    app_event_additions = {
        "workspace_id": "VARCHAR(128) NOT NULL DEFAULT ''",
        "entity_type": "VARCHAR(64) NOT NULL DEFAULT 'thread.event'",
        "entity_id": "VARCHAR(256) NOT NULL DEFAULT ''",
        "event_seq": "INTEGER NOT NULL DEFAULT 0",
        "revision": "INTEGER NOT NULL DEFAULT 0",
        "event_type": "VARCHAR(128) NOT NULL DEFAULT ''",
    }
    for column, definition in app_event_additions.items():
        if column not in app_event_columns:
            await connection.execute(text(
                f"ALTER TABLE core_app_events ADD COLUMN {column} {definition}"
            ))
    # Backfill compatibility rows created before the canonical envelope was
    # introduced.  The identity is already resolved before this migration so
    # old events cannot remain invisible to Local-First sync.
    if workspace_id:
        await connection.execute(text(
            "UPDATE core_app_events SET workspace_id = :workspace_id "
            "WHERE workspace_id = '' OR workspace_id IS NULL"
        ), {"workspace_id": workspace_id})
    await connection.execute(text(
        "UPDATE core_app_events SET entity_id = thread_id "
        "WHERE entity_id = '' OR entity_id IS NULL"
    ))
    await connection.execute(text(
        "UPDATE core_app_events SET event_seq = seq WHERE event_seq = 0 OR event_seq IS NULL"
    ))
    await connection.execute(text(
        "UPDATE core_app_events SET event_type = method "
        "WHERE event_type = '' OR event_type IS NULL"
    ))

    snapshot_columns = {
        row["name"]
        for row in (await connection.execute(text("PRAGMA table_info(core_thread_snapshots)"))).mappings()
    }
    if "revision" not in snapshot_columns:
        await connection.execute(text(
            "ALTER TABLE core_thread_snapshots ADD COLUMN revision INTEGER NOT NULL DEFAULT 0"
        ))
        # Existing snapshots already have a monotonic event anchor.  Using it
        # as the initial revision preserves optimistic-concurrency safety on
        # upgraded databases without inventing a lower revision than clients
        # may have cached.
        await connection.execute(text(
            "UPDATE core_thread_snapshots SET revision = snapshot_seq "
            "WHERE revision = 0 AND snapshot_seq > 0"
        ))
    active_turn_index_added = "active_turn_id" not in snapshot_columns
    if active_turn_index_added:
        await connection.execute(text(
            "ALTER TABLE core_thread_snapshots ADD COLUMN active_turn_id VARCHAR(64)"
        ))
    await connection.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_core_thread_snapshots_active_turn_id "
        "ON core_thread_snapshots (active_turn_id)"
    ))
    await connection.execute(text(
        "CREATE INDEX IF NOT EXISTS idx_core_events_thread_item_seq "
        "ON core_app_events (thread_id, item_id, seq) WHERE item_id IS NOT NULL"
    ))
    await connection.execute(text(
        "CREATE INDEX IF NOT EXISTS idx_core_events_thread_turn_seq "
        "ON core_app_events (thread_id, turn_id, seq) WHERE turn_id IS NOT NULL"
    ))
    await connection.execute(text(
        "CREATE TABLE IF NOT EXISTS core_thread_outlines ("
        "thread_id TEXT NOT NULL, "
        "char_limit INTEGER NOT NULL, "
        "revision INTEGER NOT NULL, "
        "snapshot_seq INTEGER NOT NULL, "
        "outline_json TEXT NOT NULL, "
        "updated_at REAL NOT NULL, "
        "PRIMARY KEY (thread_id, char_limit)"
        ")"
    ))
    await connection.execute(text(
        "CREATE TABLE IF NOT EXISTS core_thread_snapshot_artifacts ("
        "thread_id TEXT NOT NULL, "
        "artifact_id TEXT NOT NULL, "
        "artifact_json TEXT NOT NULL, "
        "updated_at TEXT NOT NULL, "
        "PRIMARY KEY (thread_id, artifact_id)"
        ")"
    ))
    await connection.execute(text(
        "CREATE TABLE IF NOT EXISTS core_thread_snapshot_turns ("
        "thread_id TEXT NOT NULL, "
        "turn_id TEXT NOT NULL, "
        "seq INTEGER NOT NULL DEFAULT 0, "
        "status TEXT NOT NULL DEFAULT '', "
        "core_turn_json TEXT, "
        "app_turn_json TEXT, "
        "updated_at TEXT NOT NULL, "
        "PRIMARY KEY (thread_id, turn_id)"
        ")"
    ))
    await connection.execute(text(
        "CREATE INDEX IF NOT EXISTS idx_core_snapshot_turns_status "
        "ON core_thread_snapshot_turns (thread_id, status)"
    ))
    if active_turn_index_added:
        # Upgrade-only compatibility pass. Runtime writes maintain this lookup
        # column incrementally; old databases pay the JSON scan exactly once.
        from .queue_state import latest_active_turn_id

        rows = (
            await connection.execute(text(
                "SELECT thread_id, snapshot_json FROM core_thread_snapshots"
            ))
        ).mappings().all()
        for row in rows:
            payload = row["snapshot_json"]
            if isinstance(payload, str):
                try:
                    payload = json.loads(payload)
                except (TypeError, ValueError):
                    payload = {}
            active_turn_id = latest_active_turn_id(payload if isinstance(payload, dict) else {})
            if active_turn_id:
                await connection.execute(
                    text(
                        "UPDATE core_thread_snapshots SET active_turn_id = :active_turn_id "
                        "WHERE thread_id = :thread_id"
                    ),
                    {"active_turn_id": active_turn_id, "thread_id": row["thread_id"]},
                )

    artifact_columns = {
        row["name"]
        for row in (await connection.execute(text("PRAGMA table_info(core_artifacts)"))).mappings()
    }
    if "favorite" not in artifact_columns:
        await connection.execute(text(
            "ALTER TABLE core_artifacts ADD COLUMN favorite BOOLEAN NOT NULL DEFAULT 0"
        ))
    if "folder" not in artifact_columns:
        await connection.execute(text(
            "ALTER TABLE core_artifacts ADD COLUMN folder VARCHAR(512) NOT NULL DEFAULT ''"
        ))

    project_columns = {
        row["name"]
        for row in (await connection.execute(text("PRAGMA table_info(core_projects)"))).mappings()
    }
    if "workspace_id" not in project_columns:
        await connection.execute(text(
            "ALTER TABLE core_projects ADD COLUMN workspace_id VARCHAR(128) NOT NULL DEFAULT ''"
        ))
    if "revision" not in project_columns:
        await connection.execute(text(
            "ALTER TABLE core_projects ADD COLUMN revision INTEGER NOT NULL DEFAULT 1"
        ))
    if "icon_key" not in project_columns:
        await connection.execute(text(
            "ALTER TABLE core_projects ADD COLUMN icon_key VARCHAR(32) NOT NULL DEFAULT 'folder'"
        ))
    if "color_key" not in project_columns:
        await connection.execute(text(
            "ALTER TABLE core_projects ADD COLUMN color_key VARCHAR(32) NOT NULL DEFAULT 'gray'"
        ))
    await connection.execute(text(
        "UPDATE core_projects SET icon_key = :icon_key WHERE icon_key = '' OR icon_key IS NULL"
    ), {"icon_key": DEFAULT_PROJECT_ICON_KEY})
    await connection.execute(text(
        "UPDATE core_projects SET color_key = :color_key WHERE color_key = '' OR color_key IS NULL"
    ), {"color_key": DEFAULT_PROJECT_COLOR_KEY})
    if workspace_id:
        await connection.execute(text(
            "UPDATE core_projects SET workspace_id = :workspace_id "
            "WHERE workspace_id = '' OR workspace_id IS NULL"
        ), {"workspace_id": workspace_id})

    history_columns = {
        row["name"]
        for row in (await connection.execute(text("PRAGMA table_info(core_history_entries)"))).mappings()
    }
    if "revision" not in history_columns:
        await connection.execute(text(
            "ALTER TABLE core_history_entries ADD COLUMN revision INTEGER NOT NULL DEFAULT 0"
        ))
    # History entries are append-only. Their sequence is a deterministic
    # revision for upgraded rows and for rows created by older checkpoint
    # restore code that did not know about the column yet.
    await connection.execute(text(
        "UPDATE core_history_entries SET revision = seq "
        "WHERE revision = 0 OR revision IS NULL"
    ))

    sync_columns = {
        row["name"]
        for row in (await connection.execute(text("PRAGMA table_info(core_sync_changes)"))).mappings()
    }
    if "workspace_id" not in sync_columns:
        await connection.execute(text(
            "ALTER TABLE core_sync_changes ADD COLUMN workspace_id VARCHAR(128) NOT NULL DEFAULT ''"
        ))
    if "event_type" not in sync_columns:
        await connection.execute(text(
            "ALTER TABLE core_sync_changes ADD COLUMN event_type VARCHAR(128) NOT NULL DEFAULT ''"
        ))
    if "revision" not in sync_columns:
        await connection.execute(text(
            "ALTER TABLE core_sync_changes ADD COLUMN revision INTEGER NOT NULL DEFAULT 0"
        ))
    if workspace_id:
        await connection.execute(text(
            "UPDATE core_sync_changes SET workspace_id = :workspace_id "
            "WHERE workspace_id = '' OR workspace_id IS NULL"
        ), {"workspace_id": workspace_id})
    checkpoint_columns = {
        row["name"]
        for row in (await connection.execute(text("PRAGMA table_info(core_checkpoints)"))).mappings()
    }
    if "work_root" not in checkpoint_columns:
        await connection.execute(text(
            "ALTER TABLE core_checkpoints "
            "ADD COLUMN work_root VARCHAR(2048) NOT NULL DEFAULT ''"
        ))
        # Legacy checkpoints did not record their workspace and cannot be restored safely.
        await connection.execute(text(
            "UPDATE core_checkpoints SET status = 'unavailable' WHERE work_root = ''"
        ))
    arrange_columns = {
        row["name"]
        for row in (await connection.execute(text("PRAGMA table_info(core_arrange_jobs)"))).mappings()
    }
    if "goal_id" in arrange_columns:
        await connection.execute(text("DROP INDEX IF EXISTS ix_core_arrange_jobs_goal_id"))
        await connection.execute(text(
            "ALTER TABLE core_arrange_jobs DROP COLUMN goal_id"
        ))
    if "project_id" in arrange_columns:
        # SQLite refuses to drop an indexed column — the historical model
        # declared project_id with index=True (audit 04 S2: old databases
        # failed to open after upgrade).
        await connection.execute(text("DROP INDEX IF EXISTS ix_core_arrange_jobs_project_id"))
        await connection.execute(text(
            "ALTER TABLE core_arrange_jobs DROP COLUMN project_id"
        ))
    if "source_thread_id" not in arrange_columns:
        await connection.execute(text(
            "ALTER TABLE core_arrange_jobs "
            "ADD COLUMN source_thread_id VARCHAR(64) NOT NULL DEFAULT ''"
        ))
        await connection.execute(text(
            "UPDATE core_arrange_jobs SET source_thread_id = thread_id WHERE source_thread_id = ''"
        ))
    if "observer_json" not in arrange_columns:
        await connection.execute(text(
            "ALTER TABLE core_arrange_jobs "
            "ADD COLUMN observer_json JSON NOT NULL DEFAULT '{}'"
        ))
    if "work_root" not in arrange_columns:
        await connection.execute(text(
            "ALTER TABLE core_arrange_jobs "
            "ADD COLUMN work_root VARCHAR(2048) NOT NULL DEFAULT ''"
        ))
    if "title" not in arrange_columns:
        await connection.execute(text(
            "ALTER TABLE core_arrange_jobs "
            "ADD COLUMN title VARCHAR(256) NOT NULL DEFAULT ''"
        ))
        # Backfill title from payload_json.message (first 80 chars)
        await connection.execute(text(
            "UPDATE core_arrange_jobs SET title = COALESCE("
            "  SUBSTR(json_extract(payload_json, '$.message'), 1, 80), ''"
            ") WHERE title = ''"
        ))
    if "session_strategy" not in arrange_columns:
        await connection.execute(text(
            "ALTER TABLE core_arrange_jobs "
            "ADD COLUMN session_strategy VARCHAR(16) NOT NULL DEFAULT 'new'"
        ))
    if "model_id" not in arrange_columns:
        await connection.execute(text(
            "ALTER TABLE core_arrange_jobs "
            "ADD COLUMN model_id VARCHAR(256) NOT NULL DEFAULT ''"
        ))
    if "fencing_token" not in arrange_columns:
        await connection.execute(text(
            "ALTER TABLE core_arrange_jobs "
            "ADD COLUMN fencing_token INTEGER NOT NULL DEFAULT 0"
        ))
    if "checkpoint_json" not in arrange_columns:
        await connection.execute(text(
            "ALTER TABLE core_arrange_jobs "
            "ADD COLUMN checkpoint_json JSON NOT NULL DEFAULT '{}'"
        ))
    restore_columns = {
        row["name"]
        for row in (await connection.execute(text("PRAGMA table_info(core_restore_operations)"))).mappings()
    }
    if "scope" not in restore_columns:
        await connection.execute(text(
            "ALTER TABLE core_restore_operations "
            "ADD COLUMN scope VARCHAR(32) NOT NULL DEFAULT 'all'"
        ))
    if "derived_checkpoint_id" not in restore_columns:
        await connection.execute(text(
            "ALTER TABLE core_restore_operations "
            "ADD COLUMN derived_checkpoint_id VARCHAR(64) NOT NULL DEFAULT ''"
        ))


def _parse_sqlite_datetime(raw: Any) -> datetime:
    if isinstance(raw, datetime):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            return datetime.fromisoformat(raw.strip().replace(" ", "T"))
        except ValueError:
            pass
    return datetime.now()


def _state_from_payload_dict(
    thread_id: str,
    revision: int,
    runtime_state_json: Any,
    pending_approval_json: Any,
) -> RuntimeState:
    payload = dict(runtime_state_json or {}) if isinstance(runtime_state_json, dict) else {}
    payload.setdefault("session_id", str(thread_id))
    metadata = dict(payload.get("metadata") or {})
    if isinstance(pending_approval_json, dict):
        metadata.update(pending_approval_json)
    payload["metadata"] = metadata
    allowed = {"session_id", "run_id", "status", "position", "loop_state", "turn_count", "metadata"}
    state = RuntimeState(**{key: value for key, value in payload.items() if key in allowed})
    setattr(state, "_runtime_store_revision", int(revision or 0))
    return state


def _state_from_row(row: CoreRuntimeSession) -> RuntimeState:
    payload = dict(row.runtime_state_json or {})
    # A state row belongs to the session whose id is its primary key, but rows
    # written by earlier builds can carry an empty payload. Trust the row key
    # instead of raising a TypeError out of a plain read — every caller of this
    # store treats "no row" as None, not as an exception.
    payload.setdefault("session_id", str(row.thread_id))
    metadata = dict(payload.get("metadata") or {})
    metadata.update(dict(row.pending_approval_json or {}))
    payload["metadata"] = metadata
    allowed = {"session_id", "run_id", "status", "position", "loop_state", "turn_count", "metadata"}
    state = RuntimeState(**{key: value for key, value in payload.items() if key in allowed})
    setattr(state, "_runtime_store_revision", int(row.revision or 0))
    return state


def _runtime_state_payloads(state: RuntimeState) -> tuple[dict[str, Any], dict[str, Any]]:
    payload = state.to_dict()
    metadata = dict(payload.get("metadata") or {})
    pending = {
        key: metadata.pop(key)
        for key in ("pending_approval", "pending_waiting_request")
        if key in metadata
    }
    if metadata:
        payload["metadata"] = metadata
    else:
        payload.pop("metadata", None)
    return _json_safe(payload), _json_safe(pending)


def _last_event_seq(state: RuntimeState) -> int:
    value = state.metadata.get("last_event_seq") if isinstance(state.metadata, dict) else 0
    return int(value) if isinstance(value, int) and not isinstance(value, bool) else 0


def _json_safe(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def _utc_datetime(value: datetime | None) -> datetime:
    current = value or datetime.now(timezone.utc)
    if current.tzinfo is None:
        return current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc)


def _goal_values(goal: Goal) -> dict[str, Any]:
    return {
        "thread_id": goal.thread_id,
        "objective": goal.objective,
        "completion_criteria_json": list(goal.completion_criteria),
        "status": goal.status,
        "status_reason": goal.status_reason,
        "metadata_json": _json_safe(goal.metadata),
        "revision": goal.revision,
        "created_at": _utc_datetime(goal.created_at),
        "updated_at": _utc_datetime(goal.updated_at),
        "completed_at": _utc_datetime(goal.completed_at) if goal.completed_at else None,
    }


def _goal_row(goal: Goal) -> CoreGoal:
    return CoreGoal(id=goal.id, **_goal_values(goal))


def _goal_from_row(row: CoreGoal) -> Goal:
    return Goal(
        id=row.id,
        thread_id=row.thread_id,
        objective=row.objective,
        completion_criteria=tuple(str(item) for item in (row.completion_criteria_json or [])),
        status=row.status,  # type: ignore[arg-type]
        status_reason=row.status_reason or "",
        metadata=_json_safe(row.metadata_json or {}),
        revision=int(row.revision or 1),
        created_at=_utc_datetime(row.created_at),
        updated_at=_utc_datetime(row.updated_at),
        completed_at=_utc_datetime(row.completed_at) if row.completed_at else None,
    )


def _arrange_values(job: ArrangeJob) -> dict[str, Any]:
    return {
        "thread_id": job.thread_id,
        "source_thread_id": job.source_thread_id,
        "work_root": job.work_root,
        "kind": job.kind,
        "operation": job.operation,
        "payload_json": _json_safe(job.payload),
        "trigger_json": _json_safe(job.trigger),
        "title": job.title,
        "session_strategy": job.session_strategy,
        "model_id": job.model_id,
        "observer_json": _json_safe(job.observer),
        "status": job.status,
        "next_run_at": _utc_datetime(job.next_run_at) if job.next_run_at else None,
        "run_count": job.run_count,
        "max_runs": job.max_runs,
        "occurrence_id": job.occurrence_id,
        "lease_owner": job.lease_owner,
        "lease_expires_at": _utc_datetime(job.lease_expires_at) if job.lease_expires_at else None,
        "fencing_token": int(job.fencing_token or 0),
        "execution_id": str(job.execution_id or ""),
        "checkpoint_json": _json_safe(job.checkpoint),
        "last_error": job.last_error,
        "revision": job.revision,
        "created_at": _utc_datetime(job.created_at),
        "updated_at": _utc_datetime(job.updated_at),
    }


def _arrange_row(job: ArrangeJob) -> CoreArrangeJob:
    return CoreArrangeJob(id=job.id, **_arrange_values(job))


def _arrange_from_row(row: CoreArrangeJob) -> ArrangeJob:
    return ArrangeJob(
        id=row.id,
        thread_id=row.thread_id,
        source_thread_id=row.source_thread_id or row.thread_id,
        work_root=row.work_root or "",
        kind=row.kind,  # type: ignore[arg-type]
        operation=row.operation,
        payload=_json_safe(row.payload_json or {}),
        trigger=_json_safe(row.trigger_json or {}),
        title=row.title or "",
        session_strategy=row.session_strategy or "new",  # type: ignore[arg-type]
        model_id=row.model_id or "",
        observer=_json_safe(row.observer_json or {}),
        status=row.status,  # type: ignore[arg-type]
        next_run_at=_utc_datetime(row.next_run_at) if row.next_run_at else None,
        run_count=int(row.run_count or 0),
        max_runs=int(row.max_runs) if row.max_runs is not None else None,
        occurrence_id=row.occurrence_id or "",
        lease_owner=row.lease_owner or "",
        lease_expires_at=_utc_datetime(row.lease_expires_at) if row.lease_expires_at else None,
        fencing_token=int(row.fencing_token or 0),
        execution_id=row.execution_id or "",
        checkpoint=_json_safe(row.checkpoint_json or {}),
        last_error=row.last_error or "",
        revision=int(row.revision or 1),
        created_at=_utc_datetime(row.created_at),
        updated_at=_utc_datetime(row.updated_at),
    )


def _occurrence_values(item: ArrangeOccurrence) -> dict[str, Any]:
    return {
        "job_id": item.job_id,
        "signal_id": item.signal_id,
        "signal_json": _json_safe(item.signal),
        "status": item.status,
        "scheduled_at": _utc_datetime(item.scheduled_at),
        "started_at": _utc_datetime(item.started_at) if item.started_at else None,
        "completed_at": _utc_datetime(item.completed_at) if item.completed_at else None,
        "attempt_count": item.attempt_count,
        "last_error": item.last_error,
        "result_json": _json_safe(item.result),
        "created_at": _utc_datetime(item.created_at),
        "updated_at": _utc_datetime(item.updated_at),
    }


def _occurrence_row(item: ArrangeOccurrence) -> CoreArrangeOccurrence:
    return CoreArrangeOccurrence(id=item.id, **_occurrence_values(item))


def _occurrence_from_row(
    row: CoreArrangeOccurrence, *, archive: CoreArrangeResultArchive | None = None,
    include_result: bool = True,
) -> ArrangeOccurrence:
    if archive is not None:
        result = json.loads(unpack_legacy_result(LegacyArrangeResult(
            archive.compressed, archive.original_size, archive.sha256_hex,
        )))
    else:
        result = _json_safe(row.result_json or {}) if include_result else {}
    return ArrangeOccurrence(
        id=row.id,
        job_id=row.job_id,
        signal_id=row.signal_id or "",
        signal=_json_safe(row.signal_json or {}),
        status=row.status,  # type: ignore[arg-type]
        scheduled_at=_utc_datetime(row.scheduled_at),
        started_at=_utc_datetime(row.started_at) if row.started_at else None,
        completed_at=_utc_datetime(row.completed_at) if row.completed_at else None,
        attempt_count=int(row.attempt_count or 0),
        last_error=row.last_error or "",
        result=result,
        created_at=_utc_datetime(row.created_at),
        updated_at=_utc_datetime(row.updated_at),
    )


__all__ = [
    "CoreAppDb",
    "CoreAppEvent",
    "CoreArrangeJob",
    "CoreArrangeOccurrence",
    "CoreArrangeSignal",
    "CoreArtifact",
    "CoreArtifactAlias",
    "CoreArtifactRevision",
    "CoreAttachment",
    "CoreCheckpoint",
    "CoreCheckpointArtifactRef",
    "CoreCheckpointBlob",
    "CoreGoal",
    "CoreHandoffContext",
    "CoreProject",
    "CoreSyncChange",
    "CoreWorkspaceIdentity",
    "CoreRestoreOperation",
    "CoreRuntimeSession",
    "CoreThreadSnapshot",
    "CoreThreadSnapshotItem",
    "CoreWorkspaceManifest",
    "RuntimeStateConflictError",
    "SqlAlchemyRuntimeStateStore",
    "SqlAlchemyHandoffContextStore",
    "SqlAlchemyArrangeStore",
    "SqlAlchemyGoalStore",
    "list_core_sessions",
    "open_core_app_db",
    "persist_core_run_items",
    "show_core_session",
]
