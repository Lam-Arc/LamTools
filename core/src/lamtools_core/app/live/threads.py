"""Threads responsibilities."""
from __future__ import annotations

# user:“拆分后依旧很大”+(按业务职责分组，保留兼容入口，避免大文件再次集中。)

import json
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession
from ..event_store import AppEventInput
from ..live_protocol import INVALID_REQUEST, int_param as _int_param, rpc_error, rpc_result
from ..thread_history import (
    _character_page_snapshot,
    _history_byte_budget,
    _history_char_limit,
    _history_cursor,
    _history_turn_limit,
    _page_item_byte_budget,
)
from ..thread_outline import build_thread_outline, normalize_thread_outline_char_limit
from .context import CoreLiveContext, CoreLiveOperationOutcome


async def handle_thread_write_receipts_operation(
    *, request_id: int | str | None, params: dict[str, Any], context: CoreLiveContext,
) -> CoreLiveOperationOutcome:
    from .params import _thread_id_from_params

    thread_id = _thread_id_from_params(params)
    ids = params.get("client_message_ids")
    if (not thread_id or not isinstance(ids, list) or not 1 <= len(ids) <= 100
        or any(not isinstance(value, str) or not value or len(value) > 128 for value in ids)):
        return CoreLiveOperationOutcome(response=rpc_error(
            request_id, code=INVALID_REQUEST, message="thread_id and 1–100 client_message_ids are required",
        ))
    session_store = context.host.session_store
    if not await _thread_is_reachable(session_store, thread_id):
        return CoreLiveOperationOutcome(response=rpc_error(request_id, code=INVALID_REQUEST, message="thread not found"))

    # user:“全修”+(断线后按原编号和会话查询已提交的接收事件，不会再次执行写请求)。
    events = []
    methods = {"turn/accepted", "turn/started", "turn/steered", "queue/itemAccepted"}
    async with context.session_factory() as db:
        for client_id in dict.fromkeys(ids):
            receipt = await context.persistence.find_client_event(
                db, thread_id=thread_id, client_message_id=client_id, methods=methods,
            )
            if receipt is not None:
                events.append(receipt.to_dict())
    return CoreLiveOperationOutcome(response=rpc_result(request_id, {"events": events}))


async def _try_rust_wire_page(
    *,
    context: CoreLiveContext,
    thread_id: str,
    params: dict[str, Any],
    before_item_id: str | None = None,
    before_seq: int | None = None,
    anchor_item_id: str | None = None,
) -> dict[str, Any] | None:
    from ..rust_db import get_rust_db
    from ..snapshot_store import SqlAlchemyThreadSnapshotStore

    rust_db = get_rust_db(context.session_factory)
    if rust_db is None or not rust_db.is_active:
        return None
    snap_store = getattr(context.persistence, "snapshot_store", None)
    if not isinstance(snap_store, SqlAlchemyThreadSnapshotStore):
        return None
    res = await rust_db.call(
        "load_wire_page",
        {
            "thread_id": thread_id,
            "before_item_id": before_item_id,
            "before_seq": before_seq,
            "char_limit": _history_char_limit(params),
            "turn_limit": _history_turn_limit(params),
            "byte_limit": _history_byte_budget(params),
            "anchor_item_id": anchor_item_id,
        },
    )
    if not isinstance(res, dict) or res.get("needs_usage_hydration"):
        return None
    return res


async def handle_thread_resume_operation(
    *,
    request_id: int | str | None,
    params: dict[str, Any],
    context: CoreLiveContext,
) -> CoreLiveOperationOutcome:
    thread_id = str(params.get("thread_id") or params.get("threadId") or "")
    if not thread_id:
        return CoreLiveOperationOutcome(
            response=rpc_error(request_id, code=INVALID_REQUEST, message="thread_id is required")
        )
    after_seq = _int_param(params.get("last_seen_seq") or params.get("lastSeenSeq"), default=0)
    host = getattr(context, "host", None)
    session_store = getattr(host, "session_store", None)
    if not await _thread_is_reachable(session_store, thread_id):
        return CoreLiveOperationOutcome(
            response=rpc_error(request_id, code=INVALID_REQUEST, message="thread not found")
        )
    include_snapshot = params.get("include_snapshot") is not False
    full_journal = params.get("full_journal") is True
    page_limit = max(1, min(_int_param(params.get("limit"), default=500), 500))
    # user:“手机端进度到 3 了，中间没有收到 4，电脑更新 5，这时候需要把 45 都传过来”+
    # (远程补漏只读事件日志，按连续序号和字节分页；不为了读取游标加载整份会话。)
    if not include_snapshot and "replay_page_bytes" in params:
        byte_budget = max(64 * 1024, min(_int_param(params["replay_page_bytes"], default=256 * 1024), 256 * 1024))
        page_limit = min(page_limit, 32)
        async with context.session_factory() as db:
            candidates = await context.persistence.list_after(
                db, thread_id=thread_id, after_seq=after_seq, limit=page_limit + 1,
                replay_page_bytes=byte_budget,
            )
        events = []
        used = 0
        next_seq = after_seq
        snapshot_required = False
        for event in candidates[:page_limit]:
            serialized = event.to_dict()
            size = len(json.dumps(serialized, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 1
            if event.seq != next_seq + 1 or size > byte_budget:
                snapshot_required = not events
                break
            if used + size > byte_budget:
                break
            events.append(serialized)
            used += size
            next_seq = event.seq
        return CoreLiveOperationOutcome(response=rpc_result(request_id, {
            "thread": {"id": thread_id},
            "events": events,
            "has_more": len(candidates) > len(events) and not snapshot_required,
            "next_after_seq": next_seq,
            "snapshot_required": snapshot_required,
        }))
    before_item_id, before_seq = _history_cursor(params)
    rust_wire = (
        await _try_rust_wire_page(
            context=context,
            thread_id=thread_id,
            params=params,
            before_item_id=before_item_id,
            before_seq=before_seq,
        )
        if include_snapshot
        else None
    )
    if rust_wire is not None:
        snapshot = rust_wire["snapshot"] or {}
        journal_after_seq = after_seq
        if include_snapshot and not full_journal:
            projected_seq = _int_param(rust_wire.get("snapshot_seq"), default=0)
            journal_after_seq = max(after_seq, projected_seq)
        async with context.session_factory() as db:
            events = await context.persistence.list_after(
                db, thread_id=thread_id, after_seq=journal_after_seq, limit=page_limit
            )
    else:
        async with context.session_factory() as db:
            # The snapshot is the durable authority for everything up to its
            # snapshot_seq.  Journal paging therefore starts after that seq unless
            # the client opts out of the snapshot or explicitly asks for the raw
            # journal (replay-style clients that rebuild state from events).
            # Re-delivering events the snapshot already covers made every session
            # switch fetch and serialize up to 500 stale events (~8.5MB on long
            # threads) that snapshot-hydrating clients immediately discard.
            snapshot = await _load_thread_page(
                context=context,
                db=db,
                thread_id=thread_id,
                params=params,
                page_bytes=_history_byte_budget(params),
            )
            journal_after_seq = after_seq
            if include_snapshot and not full_journal:
                projected_seq = _int_param(
                    snapshot.get("snapshot_seq") if isinstance(snapshot, dict) else None,
                    default=0,
                )
                journal_after_seq = max(after_seq, projected_seq)
            events = await context.persistence.list_after(
                db, thread_id=thread_id, after_seq=journal_after_seq, limit=page_limit
            )
    last_event_seq = max((event.seq for event in events), default=journal_after_seq)
    snapshot_seq = _int_param(snapshot.get("snapshot_seq") if isinstance(snapshot, dict) else None, default=last_event_seq)
    if include_snapshot and not full_journal:
        # Projection writes share the event's transaction, so the journal tail
        # past the snapshot is normally empty.  A full page is the only honest
        # "more may exist" signal that does not depend on that invariant.
        has_more = bool(events) and len(events) >= page_limit
    else:
        has_more = bool(events) and last_event_seq < snapshot_seq
    result: dict[str, Any] = {
        "thread": {"id": thread_id},
        "events": [event.to_dict() for event in events],
        "has_more": has_more,
        "next_after_seq": last_event_seq,
    }
    if include_snapshot:
        result["snapshot"] = (
            snapshot
            if rust_wire is not None
            else _character_page_snapshot(
                snapshot,
                before_item_id=before_item_id,
                before_seq=before_seq,
                char_limit=_history_char_limit(params),
                turn_limit=_history_turn_limit(params),
                byte_limit=_history_byte_budget(params),
            )
        )
    return CoreLiveOperationOutcome(
        response=rpc_result(request_id, result)
    )


async def handle_sync_start_operation(
    *,
    request_id: int | str | None,
    params: dict[str, Any],
    context: "CoreLiveContext",
) -> "CoreLiveOperationOutcome":
    """Return one atomic Local-First snapshot or a bounded journal delta."""
    journal = getattr(getattr(context, "host", None), "sync_journal", None)
    if journal is None:
        return CoreLiveOperationOutcome(
            response=rpc_error(request_id, code=INVALID_REQUEST, message="sync journal is unavailable")
        )
    raw_cursor = params.get("cursor")
    cursor: int | None
    if raw_cursor is None or raw_cursor == "":
        cursor = None
    else:
        try:
            cursor = int(raw_cursor)
        except (TypeError, ValueError):
            return CoreLiveOperationOutcome(
                response=rpc_error(request_id, code=INVALID_REQUEST, message="cursor must be an integer or null")
            )
        if cursor < 0:
            return CoreLiveOperationOutcome(
                response=rpc_error(request_id, code=INVALID_REQUEST, message="cursor must be non-negative")
            )
    result = await journal.sync(cursor=cursor, limit=int(params.get("limit") or 500))
    # Cursor expiry is a protocol result, rather than a transport failure. It
    # lets the mobile client atomically replace its local database with the
    # next snapshot and keeps the long-lived tunnel alive.
    return CoreLiveOperationOutcome(response=rpc_result(request_id, result))


async def handle_thread_read_operation(
    *,
    request_id: int | str | None,
    params: dict[str, Any],
    context: CoreLiveContext,
) -> CoreLiveOperationOutcome:
    thread_id = str(params.get("thread_id") or params.get("threadId") or "")
    if not thread_id:
        return CoreLiveOperationOutcome(
            response=rpc_error(request_id, code=INVALID_REQUEST, message="thread_id is required")
        )
    session_store = getattr(getattr(context, "host", None), "session_store", None)
    if not await _thread_is_reachable(session_store, thread_id):
        return CoreLiveOperationOutcome(
            response=rpc_error(request_id, code=INVALID_REQUEST, message="thread not found")
        )
    before_item_id, before_seq = _history_cursor(params)
    rust_wire = await _try_rust_wire_page(
        context=context,
        thread_id=thread_id,
        params=params,
        before_item_id=before_item_id,
        before_seq=before_seq,
    )
    if rust_wire is not None:
        from ..live_member import DefaultCoreLiveMemberHooks

        wire_snapshot = rust_wire["snapshot"] or {}
        if type(context.host.member_hooks).augment_thread_read is DefaultCoreLiveMemberHooks.augment_thread_read:
            member_payload = {}
        else:
            async with context.session_factory() as db:
                member_payload = await context.host.member_hooks.augment_thread_read(
                    db=db,
                    thread_id=thread_id,
                    result={"snapshot": wire_snapshot, "events": []},
                )
        return CoreLiveOperationOutcome(
            response=rpc_result(
                request_id,
                {
                    "thread": {"id": thread_id},
                    "events": [],
                    "snapshot": wire_snapshot,
                    **member_payload,
                },
            )
        )
    async with context.session_factory() as db:
        snapshot = await _load_thread_page(
            context=context,
            db=db,
            thread_id=thread_id,
            params=params,
            page_bytes=_history_byte_budget(params),
        )
        events = []
        member_payload = await context.host.member_hooks.augment_thread_read(
            db=db,
            thread_id=thread_id,
            result={"snapshot": snapshot, "events": events},
        )
    return CoreLiveOperationOutcome(
        response=rpc_result(
            request_id,
            {
                "thread": {"id": thread_id},
                "events": [event.to_dict() for event in events],
                "snapshot": _character_page_snapshot(
                    snapshot,
                    before_item_id=before_item_id,
                    before_seq=before_seq,
                    char_limit=_history_char_limit(params),
                    turn_limit=_history_turn_limit(params),
                    byte_limit=_history_byte_budget(params),
                ),
                **member_payload,
            },
        )
    )


async def handle_thread_history_operation(
    *,
    request_id: int | str | None,
    params: dict[str, Any],
    context: CoreLiveContext,
) -> CoreLiveOperationOutcome:
    """Return one older complete-turn page for an already opened thread."""
    thread_id = str(params.get("thread_id") or params.get("threadId") or "").strip()
    before_item_id = str(params.get("before_item_id") or params.get("beforeItemId") or "").strip()
    before_seq = _int_param(params.get("before_seq") or params.get("beforeSeq"), default=0)
    if not thread_id or (not before_item_id and before_seq <= 0):
        return CoreLiveOperationOutcome(
            response=rpc_error(
                request_id,
                code=INVALID_REQUEST,
                message="thread_id and a history cursor are required",
            )
        )
    session_store = getattr(getattr(context, "host", None), "session_store", None)
    if not await _thread_is_reachable(session_store, thread_id):
        return CoreLiveOperationOutcome(
            response=rpc_error(request_id, code=INVALID_REQUEST, message="thread not found")
        )
    rust_wire = await _try_rust_wire_page(
        context=context,
        thread_id=thread_id,
        params=params,
        before_item_id=before_item_id or None,
        # user:“规划并实现”+(只传 before_item_id 未传 before_seq 时应交由 Rust 解析锚点 seq，不能把默认 0 当作 seq<0 过滤)
        before_seq=before_seq if before_seq > 0 else None,
    )
    if rust_wire is not None:
        return CoreLiveOperationOutcome(
            response=rpc_result(
                request_id,
                {
                    "thread": {"id": thread_id},
                    "snapshot_page": rust_wire["snapshot"],
                },
            )
        )
    async with context.session_factory() as db:
        snapshot = await _load_thread_page(
            context=context,
            db=db,
            thread_id=thread_id,
            params=params,
            page_bytes=_history_byte_budget(params),
        )
    return CoreLiveOperationOutcome(
        response=rpc_result(
            request_id,
            {
                "thread": {"id": thread_id},
                "snapshot_page": _character_page_snapshot(
                    snapshot,
                    before_item_id=before_item_id or None,
                    before_seq=before_seq if before_seq > 0 else None,
                    char_limit=_history_char_limit(params),
                    turn_limit=_history_turn_limit(params),
                    byte_limit=_history_byte_budget(params),
                ),
            },
        )
    )


async def _thread_is_reachable(session_store: Any, thread_id: str) -> bool:
    """Existence check behind "thread not found", without loading the thread.

    ``session_store.exists`` answers it from SQLite's JSON extractor; hosts that
    do not implement it keep the full record read.
    """
    if session_store is None:
        return True
    exists = getattr(session_store, "exists", None)
    if callable(exists):
        return bool(await exists(thread_id))
    return (await session_store.get(thread_id)) is not None


async def handle_thread_page_around_operation(
    *,
    request_id: int | str | None,
    params: dict[str, Any],
    context: CoreLiveContext,
) -> CoreLiveOperationOutcome:
    """Return the one history window that contains ``item_id``.

    user:“高效搜索跳转：根据消息索引直接定位目标窗口，避免循环扩大历史窗口”
    The client used to walk ``thread.history`` page by page until the searched
    message landed in the DOM, which is one round trip per page and loads every
    page in between. The store can resolve the message's thread-global seq, so
    the page that ends at it is a single bounded read.
    """
    thread_id = str(params.get("thread_id") or params.get("threadId") or "").strip()
    item_id = str(params.get("item_id") or params.get("itemId") or "").strip()
    if not thread_id or not item_id:
        return CoreLiveOperationOutcome(
            response=rpc_error(
                request_id,
                code=INVALID_REQUEST,
                message="thread_id and item_id are required",
            )
        )
    session_store = getattr(getattr(context, "host", None), "session_store", None)
    if not await _thread_is_reachable(session_store, thread_id):
        return CoreLiveOperationOutcome(
            response=rpc_error(request_id, code=INVALID_REQUEST, message="thread not found")
        )
    loader = getattr(context.persistence, "load_page_around", None)
    if not callable(loader):
        return CoreLiveOperationOutcome(
            response=rpc_error(
                request_id,
                code=INVALID_REQUEST,
                message="direct history locate is unavailable",
            )
        )
    rust_wire = await _try_rust_wire_page(
        context=context,
        thread_id=thread_id,
        params=params,
        anchor_item_id=item_id,
    )
    if rust_wire is not None:
        if not rust_wire.get("found"):
            return CoreLiveOperationOutcome(
                response=rpc_result(
                    request_id,
                    {"thread": {"id": thread_id}, "found": False, "snapshot_page": None},
                )
            )
        return CoreLiveOperationOutcome(
            response=rpc_result(
                request_id,
                {"thread": {"id": thread_id}, "found": True, "snapshot_page": rust_wire["snapshot"]},
            )
        )
    page_bytes = _history_byte_budget(params)
    async with context.session_factory() as db:
        anchor_seq, snapshot = await loader(
            db,
            thread_id,
            item_id=item_id,
            item_byte_budget=_page_item_byte_budget(page_bytes),
        )
    if anchor_seq is None:
        # Not in this thread: an honest "not found" beats an empty page the
        # client would mistake for "the message is at the very beginning".
        return CoreLiveOperationOutcome(
            response=rpc_result(
                request_id,
                {"thread": {"id": thread_id}, "found": False, "snapshot_page": None},
            )
        )
    page = _character_page_snapshot(
        snapshot,
        before_item_id=None,
        # Exclusive upper bound: end the page at the target item itself.
        before_seq=anchor_seq + 1,
        char_limit=_history_char_limit(params),
        turn_limit=_history_turn_limit(params),
        byte_limit=page_bytes,
        anchor_item_id=item_id,
        anchor_seq=anchor_seq,
    )
    return CoreLiveOperationOutcome(
        response=rpc_result(
            request_id,
            {"thread": {"id": thread_id}, "found": True, "snapshot_page": page},
        )
    )


async def handle_thread_outline_operation(
    *,
    request_id: int | str | None,
    params: dict[str, Any],
    context: CoreLiveContext,
) -> CoreLiveOperationOutcome:
    """Return a bounded conversation outline without exposing transcript bodies."""

    thread_id = str(params.get("thread_id") or params.get("threadId") or "").strip()
    if not thread_id:
        return CoreLiveOperationOutcome(
            response=rpc_error(request_id, code=INVALID_REQUEST, message="thread_id is required")
        )
    # Keep existence and access behavior identical to thread.history/read.  In
    # the production host the session store is the authoritative thread
    # namespace; focused operation tests may construct a host without one.
    session_store = getattr(getattr(context, "host", None), "session_store", None)
    if not await _thread_is_reachable(session_store, thread_id):
        return CoreLiveOperationOutcome(
            response=rpc_error(request_id, code=INVALID_REQUEST, message="thread not found")
        )
    limit = normalize_thread_outline_char_limit(
        params.get("char_limit") or params.get("charLimit")
    )
    from ..rust_db import get_rust_db
    from ..snapshot_store import SqlAlchemyThreadSnapshotStore

    rust_db = get_rust_db(context.session_factory)
    if (
        rust_db is not None
        and rust_db.is_active
        and isinstance(getattr(context.persistence, "snapshot_store", None), SqlAlchemyThreadSnapshotStore)
    ):
        outline_res = await rust_db.call(
            "build_thread_outline",
            {"thread_id": thread_id, "char_limit": limit},
        )
        if isinstance(outline_res, dict) and not outline_res.get("needs_usage_hydration"):
            return CoreLiveOperationOutcome(response=rpc_result(request_id, outline_res["outline"]))
    async with context.session_factory() as db:
        # The outline needs each turn's own closing assistant body, which can sit
        # arbitrarily deep inside a turn that ends with child output (measured:
        # 200 items deep on the longest development thread), so every assistant
        # message of the thread has to be considered — but nothing else does.
        # Reading the whole thread here meant JSON-decoding every tool result:
        # 561MB / 4.2s on the 48k-item benchmark thread. The store can return the
        # metadata row plus only the rows whose JSON mentions an agent message,
        # which is the same answer for a fraction of the bytes.
        loader = getattr(context.persistence, "load_items_by_kind", None)
        if callable(loader):
            snapshot = await loader(db, thread_id, text_marker="agentMessage")
        else:
            snapshot = await context.persistence.load(db, thread_id)
    outline = build_thread_outline(
        snapshot,
        thread_id=thread_id,
        char_limit=limit,
    )
    return CoreLiveOperationOutcome(response=rpc_result(request_id, outline))


async def _load_thread_page(
    *,
    context: CoreLiveContext,
    db: Any,
    thread_id: str,
    params: dict[str, Any],
    page_bytes: int,
) -> dict[str, Any]:
    """Load one conversation page instead of the whole thread.

    Every transcript read (open, read, history) serves at most one page, so
    materializing every item row first made the first screen of a long thread
    cost as much as reading all of it. Hosts without the bounded read keep the
    full assembly so the operation stays usable everywhere.
    """
    before_item_id, before_seq = _history_cursor(params)
    loader = getattr(context.persistence, "load_page", None)
    if not callable(loader):
        return await context.persistence.load(db, thread_id)
    return await loader(
        db,
        thread_id,
        before_item_id=before_item_id,
        before_seq=before_seq,
        item_byte_budget=_page_item_byte_budget(page_bytes),
    )


async def handle_thread_start_operation(
    *,
    request_id: int | str | None,
    params: dict[str, Any],
    context: CoreLiveContext,
) -> CoreLiveOperationOutcome:
    from .events import _app_event_input, _append_app_event
    from .params import _expected_revision, _thread_id_from_params
    from ..live_member import DefaultCoreLiveMemberHooks
    thread_id = _thread_id_from_params(params)
    if not thread_id:
        return CoreLiveOperationOutcome(
            response=rpc_error(request_id, code=INVALID_REQUEST, message="thread_id is required")
        )
    from ..session_architecture import is_protagonist_session, validate_live_role
    if is_protagonist_session(thread_id):
        return CoreLiveOperationOutcome(response=rpc_error(request_id, code=INVALID_REQUEST, message="Sunday protagonist is already provisioned"))
    try:
        await validate_live_role(context, thread_id, params)
    except ValueError as exc:
        return CoreLiveOperationOutcome(response=rpc_error(request_id, code=INVALID_REQUEST, message=str(exc)))
    try:
        expected_revision = _expected_revision(params)
    except ValueError as exc:
        return CoreLiveOperationOutcome(response=rpc_error(request_id, code=INVALID_REQUEST, message=str(exc)))

    can_rust = getattr(context.persistence, "can_use_rust_write", False) and isinstance(
        context.host.member_hooks, DefaultCoreLiveMemberHooks
    )
    if can_rust:
        member_payload = await context.host.member_hooks.materialize_thread(
            db=None,  # type: ignore[arg-type]
            thread_id=thread_id,
            params=params,
        )
        ev_input = _app_event_input(
            AppEventInput(
                thread_id=thread_id,
                method="thread/started",
                payload={"type": "thread", "status": "idle", **params, **member_payload},
            )
        )
        envelopes, snapshot = await context.persistence.append_batch_atomic(
            app_events=[ev_input],
            return_state=True,
            expected_revision=expected_revision,
            revision_thread_id=thread_id,
            require_new=(params.get("require_new") is True),
        )
        event = envelopes[0] if envelopes else None
    else:
        async def write(db: AsyncSession):
            # user:“宿主能力补齐和接口完善与文档更新”+(插件创建新会话必须在事务内排除已有实体，不能覆盖 revision=0 的项目空白会话)。
            if params.get("require_new") is True:
                row = await db.get(context.persistence.snapshot_store.snapshot_model, thread_id)
                if row is not None:
                    return None, None
            await context.persistence.assert_revision(db, thread_id, expected_revision)
            member_payload = await context.host.member_hooks.materialize_thread(
                db=db,
                thread_id=thread_id,
                params=params,
            )
            event = await _append_app_event(
                db,
                context=context,
                event=AppEventInput(
                    thread_id=thread_id,
                    method="thread/started",
                    payload={"type": "thread", "status": "idle", **params, **member_payload},
                ),
            )
            return event, await context.persistence.load(db, thread_id)

        event, snapshot = await context.persistence.write(write)
    if event is None:
        return CoreLiveOperationOutcome(response=rpc_error(
            request_id, code=INVALID_REQUEST, message="session already exists",
            data={"code": "SESSION_ALREADY_EXISTS"},
        ))
    await context.hub.publish(event)
    # user:“如果在电脑的库里面，那我没看见，很有可能的原因就是电脑这边没有前端更新”+
    # (thread/started 只发给订阅了这条会话的连接；别的客户端开着另一个会话，就收不到
    #  任何通知，会话列表要手动刷新才出现。这里补一条全局通知，所有连接都会刷新列表)。
    await context.hub.broadcast({
        "method": "session/created",
        "thread_id": thread_id,
        "payload": {
            "session_id": thread_id,
            "title": str(params.get("title") or ""),
            "work_root": str(params.get("work_root") or ""),
        },
    })
    return CoreLiveOperationOutcome(
        response=rpc_result(
            request_id,
            {"thread": {"id": thread_id}, "event": event.to_dict(), "snapshot": snapshot},
        ),
        publish_events=[event],
    )
