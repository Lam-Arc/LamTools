"""Generic app-event storage for Core Agent hosts."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lamtools_core.event import RunItemEvent

CORE_RUN_ITEM_METHOD = "core/runItem"
MAX_SEQ_ALLOCATE_ATTEMPTS = 5


def _new_event_id() -> str:
    return uuid.uuid4().hex[:16]


@dataclass(frozen=True)
class AppEventInput:
    thread_id: str
    method: str
    payload: dict[str, Any] = field(default_factory=dict)
    event_id: str | None = None
    turn_id: str | None = None
    item_id: str | None = None
    parent_item_id: str | None = None
    client_message_id: str | None = None
    workspace_id: str | None = None
    entity_type: str = "thread.event"
    entity_id: str | None = None
    event_type: str | None = None
    revision: int | None = None


@dataclass(frozen=True)
class AppEventEnvelope:
    event_id: str
    protocol_version: str
    seq: int
    thread_id: str
    method: str
    payload: dict[str, Any]
    created_at: datetime
    turn_id: str | None = None
    item_id: str | None = None
    parent_item_id: str | None = None
    client_message_id: str | None = None
    workspace_id: str = ""
    entity_type: str = "thread.event"
    entity_id: str = ""
    event_seq: int = 0
    revision: int = 0
    event_type: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = {
            "event_id": self.event_id,
            "protocol_version": self.protocol_version,
            "thread_id": self.thread_id,
            "method": self.method,
            "payload": dict(self.payload or {}),
            "created_at": self.created_at.isoformat(),
            "turn_id": self.turn_id,
            "item_id": self.item_id,
            "parent_item_id": self.parent_item_id,
            "client_message_id": self.client_message_id,
            "workspace_id": self.workspace_id,
            "entity_type": self.entity_type,
            "entity_id": self.entity_id or self.thread_id,
            "event_seq": self.event_seq or self.seq,
            "revision": self.revision,
            "event_type": self.event_type or self.method,
        }
        # seq=0 means "no persisted anchor" (transient stream deltas published
        # with a placeholder seq). Omitting it keeps clients from treating 0
        # as a real ordering anchor — they must fall back to the item's
        # existing seq (or leave it unset) until a real event lands.
        if self.seq:
            data["seq"] = self.seq
        return data


class SqlAlchemyAppEventStore:
    def __init__(
        self,
        event_model: type[Any],
        *,
        protocol_version: str = "core.agent.v1",
        max_seq_allocate_attempts: int = MAX_SEQ_ALLOCATE_ATTEMPTS,
        sync_change_model: type[Any] | None = None,
        workspace_id: str = "",
        rust_db: Any | None = None,
    ) -> None:
        self.event_model = event_model
        self.protocol_version = protocol_version
        self.max_seq_allocate_attempts = max_seq_allocate_attempts
        self.sync_change_model = sync_change_model
        self.workspace_id = str(workspace_id or "").strip()
        self._rust_db = rust_db

    def _can_use_rust(self, db: Any) -> Any | None:
        if (
            self._rust_db is not None
            and self._rust_db.is_active
            and not db.in_transaction()
            and not getattr(db, "new", None)
            and not getattr(db, "dirty", None)
            and not getattr(db, "deleted", None)
        ):
            return self._rust_db
        return None

    def _envelope_from_dict(self, row: dict[str, Any]) -> AppEventEnvelope:
        raw_dt = str(row.get("created_at") or "").strip()
        try:
            created_at = datetime.fromisoformat(raw_dt.replace(" ", "T")) if raw_dt else datetime.now()
        except ValueError:
            created_at = datetime.now()
        seq = int(row.get("seq") or 0)
        return AppEventEnvelope(
            event_id=str(row.get("event_id") or ""),
            protocol_version=self.protocol_version,
            seq=seq,
            thread_id=str(row.get("thread_id") or ""),
            method=str(row.get("method") or ""),
            payload=dict(row.get("payload") or {}),
            created_at=created_at,
            turn_id=row.get("turn_id"),
            item_id=row.get("item_id"),
            parent_item_id=row.get("parent_item_id"),
            client_message_id=row.get("client_message_id"),
            workspace_id=str(row.get("workspace_id") or ""),
            entity_type=str(row.get("entity_type") or "thread.event"),
            entity_id=str(row.get("entity_id") or row.get("thread_id") or ""),
            event_seq=int(row.get("event_seq") or seq),
            revision=int(row.get("revision") or 0),
            event_type=str(row.get("event_type") or row.get("method") or ""),
        )

    async def append(self, db: AsyncSession, event: AppEventInput) -> AppEventEnvelope:
        event_id = event.event_id or _new_event_id()
        return await self._append_once(db, event, event_id=event_id)

    async def _append_once(self, db: AsyncSession, event: AppEventInput, *, event_id: str) -> AppEventEnvelope:
        existing = await db.get(self.event_model, event_id)
        if existing is not None:
            # user:“调查并检修 constant 内 sunday 出现过的所有报错，整理并给出方案，然后修复，不要出错”+(去重只能返回本会话事件，禁止把其他会话的终态当作写入成功)。
            if existing.thread_id != event.thread_id:
                raise ValueError("Event identity belongs to another thread")
            return self._to_envelope(existing)

        last_error: IntegrityError | None = None
        for attempt in range(self.max_seq_allocate_attempts):
            result = await db.execute(
                select(func.coalesce(func.max(self.event_model.seq), 0)).where(
                    self.event_model.thread_id == event.thread_id
                )
            )
            next_seq = int(result.scalar_one()) + 1
            row = self.event_model(
                **self._row_kwargs(
                    event,
                    event_id=event_id,
                    seq=next_seq,
                )
            )
            try:
                async with db.begin_nested():
                    db.add(row)
                    await db.flush()
            except IntegrityError as exc:
                last_error = exc
                existing = await db.get(self.event_model, event_id)
                if existing is not None:
                    if existing.thread_id != event.thread_id:
                        raise ValueError("Event identity belongs to another thread")
                    return self._to_envelope(existing)
                if attempt < self.max_seq_allocate_attempts - 1:
                    continue
                raise
            envelope = self._to_envelope(row)
            if self.sync_change_model is not None:
                # Event retention can remove an event row while its sync
                # journal row survives. Re-publishing the same deterministic
                # event id (member status recovery does this) must update that
                # row instead of inserting a duplicate primary key.
                existing_change = await db.scalar(
                    select(self.sync_change_model).where(
                        self.sync_change_model.change_id == envelope.event_id
                    )
                )
                if existing_change is None:
                    db.add(self.sync_change_model(
                        change_id=envelope.event_id,
                        workspace_id=self.workspace_id,
                        entity_type=envelope.entity_type,
                        event_type=envelope.event_type or envelope.method,
                        operation="upsert",
                        entity_id=envelope.thread_id,
                        thread_id=envelope.thread_id,
                        revision=envelope.revision,
                        entity_json={"event": envelope.to_dict()},
                    ))
                else:
                    if hasattr(existing_change, "entity_json"):
                        existing_change.entity_json = {"event": envelope.to_dict()}
                    if hasattr(existing_change, "revision"):
                        existing_change.revision = envelope.revision
                    if hasattr(existing_change, "event_type"):
                        existing_change.event_type = (
                            envelope.event_type or envelope.method
                        )
            return envelope

        if last_error is not None:
            raise last_error
        raise RuntimeError("Failed to allocate app event sequence")

    async def append_run_item_event(self, db: AsyncSession, event: RunItemEvent) -> AppEventEnvelope:
        return await self.append(
            db,
            AppEventInput(
                event_id=event.event_id,
                thread_id=event.thread_id,
                method=CORE_RUN_ITEM_METHOD,
                turn_id=event.turn_id or None,
                item_id=event.item_id or None,
                parent_item_id=event.parent_item_id or None,
                payload=event.to_dict(),
            ),
        )

    async def list_after(
        self,
        db: AsyncSession,
        *,
        thread_id: str,
        after_seq: int = 0,
        limit: int = 500,
        replay_page_bytes: int | None = None,
    ) -> list[AppEventEnvelope]:
        rust_db = self._can_use_rust(db)
        if rust_db is not None:
            payload = {"thread_id": thread_id, "after_seq": int(after_seq), "limit": int(limit)}
            if replay_page_bytes is not None:
                # Optional advisory bound: older native builds simply ignore it.
                # Python replay still applies the exact wire-byte/sequence rule.
                payload["replay_page_bytes"] = int(replay_page_bytes)
            rows = await rust_db.call("events_list_after", payload)
            return [self._envelope_from_dict(r) for r in rows]
        result = await db.execute(
            select(self.event_model)
            .where(self.event_model.thread_id == thread_id, self.event_model.seq > after_seq)
            .order_by(self.event_model.seq.asc())
            .limit(limit)
        )
        return [self._to_envelope(row) for row in result.scalars().all()]

    async def list_thread(
        self,
        db: AsyncSession,
        *,
        thread_id: str,
        limit: int | None = None,
        through_seq: int | None = None,
    ) -> list[AppEventEnvelope]:
        rust_db = self._can_use_rust(db)
        if rust_db is not None and through_seq is None:
            rows = await rust_db.call(
                "events_list_thread",
                {"thread_id": thread_id, "limit": int(limit) if limit is not None else None},
            )
            return [self._envelope_from_dict(r) for r in rows]
        query = (
            select(self.event_model)
            .where(self.event_model.thread_id == thread_id)
            .order_by(self.event_model.seq.asc())
        )
        # user:“分叉/编辑 稳定性/速度 找优化点进行优化”+(只解码所选历史边界内的事件)。
        if through_seq is not None:
            query = query.where(self.event_model.seq <= through_seq)
        if limit is not None:
            query = query.limit(limit)
        result = await db.execute(query)
        return [self._to_envelope(row) for row in result.scalars().all()]

    # user:“该修修，相关插件也要修”+(按回合查询最后事件或真实终态，不受会话历史分页上限影响)。
    async def find_turn_event(
        self, db: AsyncSession, *, thread_id: str, turn_id: str,
        terminal_only: bool = False, run_id: str | None = None, method: str | None = None,
    ) -> AppEventEnvelope | None:
        rust_db = self._can_use_rust(db)
        if rust_db is not None:
            row = await rust_db.call(
                "events_find_turn_event",
                {"thread_id": thread_id, "turn_id": turn_id, "terminal_only": bool(terminal_only),
                 "run_id": run_id, "method": method},
            )
            return self._envelope_from_dict(row) if isinstance(row, dict) else None
        model = self.event_model
        query = select(model).where(model.thread_id == thread_id, model.turn_id == turn_id)
        if method:
            query = query.where(model.method == method)
        if run_id:
            query = query.where(model.payload_json["run_id"].as_string() == run_id)
        if terminal_only:
            from lamtools_core.turn.model import TERMINAL_TURN_STATUSES

            query = query.where(
                model.method == CORE_RUN_ITEM_METHOD,
                model.payload_json["kind"].as_string() == "status",
                model.payload_json["status"].as_string().in_(TERMINAL_TURN_STATUSES | {"error", "interrupted"}),
                model.payload_json["payload"]["type"].as_string() == "turn",
            )
        row = await db.scalar(query.order_by(model.seq.desc()).limit(1))
        return self._to_envelope(row) if row is not None else None

    async def first_accepted_mode(self, db: AsyncSession, thread_id: str) -> str | None:
        """The first real acceptance, not a draft session preference, owns its mode."""
        from .composer_state import COMPOSER_ACTIVE_MODES

        model = self.event_model
        payload = model.payload_json
        chosen = payload["session_active_mode"].as_string()
        legacy = payload["runtime_snapshot"]["active_mode"].as_string()
        origin = func.coalesce(payload["origin"].as_string(), "")
        modes = tuple(COMPOSER_ACTIVE_MODES) + ("consider", "execute")
        row = (await db.execute(
            select(chosen, legacy).where(
                model.thread_id == thread_id,
                model.method == "turn/accepted",
                origin == "",
                chosen.in_(modes) | legacy.in_(modes),
            ).order_by(model.seq.asc()).limit(1)
        )).first()
        if row is None:
            return None
        return row[0] if row[0] in modes else row[1]

    async def find_client_event(
        self,
        db: AsyncSession,
        *,
        thread_id: str,
        client_message_id: str,
        methods: set[str],
    ) -> AppEventEnvelope | None:
        rust_db = self._can_use_rust(db)
        if rust_db is not None:
            row = await rust_db.call(
                "events_find_client_event",
                {
                    "thread_id": thread_id,
                    "client_message_id": client_message_id,
                    "methods": sorted(str(m) for m in methods),
                },
            )
            return self._envelope_from_dict(row) if isinstance(row, dict) else None
        result = await db.execute(
            select(self.event_model)
            .where(
                self.event_model.thread_id == thread_id,
                self.event_model.client_message_id == client_message_id,
                self.event_model.method.in_(methods),
            )
            .order_by(self.event_model.seq.asc())
            .limit(1)
        )
        row = result.scalar_one_or_none()
        return self._to_envelope(row) if row is not None else None

    def _to_envelope(self, row: Any) -> AppEventEnvelope:
        event_seq = int(getattr(row, "event_seq", 0) or row.seq or 0)
        return AppEventEnvelope(
            event_id=str(row.event_id),
            protocol_version=self.protocol_version,
            seq=int(row.seq),
            thread_id=str(row.thread_id),
            method=str(row.method),
            payload=dict(row.payload_json or {}),
            created_at=row.created_at,
            turn_id=getattr(row, "turn_id", None),
            item_id=getattr(row, "item_id", None),
            parent_item_id=getattr(row, "parent_item_id", None),
            client_message_id=getattr(row, "client_message_id", None),
            workspace_id=str(getattr(row, "workspace_id", "") or ""),
            entity_type=str(getattr(row, "entity_type", "thread.event") or "thread.event"),
            entity_id=str(getattr(row, "entity_id", None) or row.thread_id),
            event_seq=event_seq,
            revision=int(getattr(row, "revision", 0) or 0),
            event_type=str(getattr(row, "event_type", None) or row.method),
        )

    def _row_kwargs(self, event: AppEventInput, *, event_id: str, seq: int) -> dict[str, Any]:
        # 延迟导入：core_db 在模块级导入本模块，模块级反向导入会成环
        from .core_db import _json_safe

        values = {
            "event_id": event_id,
            "thread_id": event.thread_id,
            "seq": seq,
            "turn_id": event.turn_id,
            "item_id": event.item_id,
            "parent_item_id": event.parent_item_id,
            "client_message_id": event.client_message_id,
            "method": event.method,
            # 其余列都走 _json_safe；payload 里混入不可序列化对象时，
            # 写入会在 SQLite 绑定阶段炸掉整批事件（2026-09-25 审计 P3）。
            "payload_json": _json_safe(dict(event.payload or {})),
            "workspace_id": str(event.workspace_id or self.workspace_id),
            "entity_type": str(event.entity_type or "thread.event"),
            "entity_id": str(event.entity_id or event.thread_id),
            "event_seq": seq,
            "revision": max(0, int(event.revision or 0)),
            "event_type": str(event.event_type or event.method),
        }
        columns = set(self.event_model.__table__.columns.keys())
        return {key: value for key, value in values.items() if key in columns}

    async def refresh_envelopes(
        self, db: AsyncSession, envelopes: list[AppEventEnvelope]
    ) -> list[AppEventEnvelope]:
        """Reload canonical revision fields after snapshot projection."""

        refreshed: list[AppEventEnvelope] = []
        for envelope in envelopes:
            row = await db.get(self.event_model, envelope.event_id)
            if row is None:
                refreshed.append(envelope)
                continue
            refreshed_envelope = self._to_envelope(row)
            # The snapshot projector assigns the revision after the event row
            # is inserted.  Keep the Local-First journal row and its embedded
            # canonical envelope in lock-step with that update.
            if self.sync_change_model is not None:
                # CoreSyncChange is keyed by its workspace cursor ``seq``;
                # the event id is the unique change_id, not the primary key.
                change = await db.scalar(
                    select(self.sync_change_model).where(
                        self.sync_change_model.change_id == envelope.event_id
                    )
                )
                if change is not None:
                    if hasattr(change, "revision"):
                        change.revision = refreshed_envelope.revision
                    if hasattr(change, "entity_json"):
                        entity = dict(change.entity_json or {})
                        raw_event = entity.get("event")
                        if isinstance(raw_event, dict):
                            entity["event"] = refreshed_envelope.to_dict()
                            change.entity_json = entity
                    if hasattr(change, "event_type") and not getattr(change, "event_type", None):
                        change.event_type = refreshed_envelope.event_type
            refreshed.append(refreshed_envelope)
        return refreshed


__all__ = [
    "AppEventEnvelope",
    "AppEventInput",
    "CORE_RUN_ITEM_METHOD",
    "SqlAlchemyAppEventStore",
]
