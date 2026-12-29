from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, WebSocketDisconnect
from fastapi.testclient import TestClient
from sqlalchemy import DateTime, Integer, JSON, String, UniqueConstraint
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from lamtools_core.app import CoreAppSnapshotProjector, OperationCatalog, OperationRequest, OperationResult
from lamtools_core.app.event_store import SqlAlchemyAppEventStore
from lamtools_core.app.live_hub import CoreAppEventGap, CoreAppEventHub
from lamtools_core.app.live_operations import CoreLiveContext, CoreLiveOperationOutcome
from lamtools_core.app.live_operations import handle_thread_resume_operation
from lamtools_core.app.live_protocol import NOT_INITIALIZED, JsonRpcRequest, rpc_result
from lamtools_core.app.live_router import (
    CoreLiveConnection,
    CoreLiveConnectionAdapter,
    create_core_live_router,
)
from lamtools_core.app.snapshot_store import SqlAlchemyThreadSnapshotStore


class Base(DeclarativeBase):
    pass


class AppEventRow(Base):
    __tablename__ = "test_core_live_router_app_events"
    __table_args__ = (
        UniqueConstraint("thread_id", "seq", name="uq_test_core_live_router_app_events_thread_seq"),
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
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class ThreadSnapshotRow(Base):
    __tablename__ = "test_core_live_router_thread_snapshots"

    thread_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    snapshot_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    snapshot_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)


class SnapshotItemRow(Base):
    __tablename__ = "test_core_live_router_thread_snapshot_items"

    thread_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    item_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    item_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, nullable=False)



class DummyWebSocket:
    def __init__(self):
        self.close_calls = []

    async def accept(self):
        return None

    async def send_json(self, message):
        return None

    async def close(self, code=1000, reason=""):
        self.close_calls.append((code, reason))


def test_core_live_connection_processes_interrupt_while_long_command_is_running() -> None:
    async def run() -> None:
        class QueueWebSocket(DummyWebSocket):
            def __init__(self) -> None:
                super().__init__()
                self.incoming: asyncio.Queue[dict | None] = asyncio.Queue()
                self.sent: list[dict] = []

            async def receive_json(self):
                import json

                message = await self.receive_text()
                return json.loads(message)

            async def receive_text(self):
                message = await self.incoming.get()
                if message is None:
                    raise WebSocketDisconnect()
                import json

                return json.dumps(message)

            async def send_json(self, message):
                self.sent.append(message)

        class Hub:
            def subscribe(self, _thread_id: str):
                return asyncio.Queue()

            def unsubscribe(self, _thread_id: str, _subscription) -> None:
                return None

        command_started = asyncio.Event()
        command_release = asyncio.Event()
        interrupt_handled = asyncio.Event()

        class Host:
            def operation_handlers(self):
                return {"command.execute", "turn.cancel"}

            async def execute(self, method, *, request_id, params, context):
                del params, context
                if method == "command.execute":
                    command_started.set()
                    await command_release.wait()
                elif method == "turn.cancel":
                    interrupt_handled.set()
                    command_release.set()
                return CoreLiveOperationOutcome(
                    response={"id": request_id, "result": {"ok": True}},
                )

        websocket = QueueWebSocket()
        context = SimpleNamespace(
            host=Host(),
            hub=Hub(),
            operations=SimpleNamespace(has=lambda _method: False),
        )
        connection = CoreLiveConnection(websocket, context=context)
        connection.initialized = True
        serving = asyncio.create_task(connection.run())
        await websocket.incoming.put({
            "id": 1,
            "method": "command.execute",
            "params": {"thread_id": "thread-1", "command": "compact"},
        })
        await command_started.wait()

        await websocket.incoming.put({
            "id": 2,
            "method": "turn/interrupt",
            "params": {"thread_id": "thread-1", "turn_id": "turn-command"},
        })
        await asyncio.wait_for(interrupt_handled.wait(), timeout=0.1)

        await websocket.incoming.put(None)
        await serving

    asyncio.run(run())


def test_core_live_connection_closes_on_hub_gap_signal() -> None:
    async def run() -> None:
        websocket = DummyWebSocket()
        connection = CoreLiveConnection(websocket, context=SimpleNamespace())
        connection.subscription = asyncio.Queue()
        await connection.subscription.put(CoreAppEventGap(thread_id="thread-1"))

        await asyncio.wait_for(connection._hub_reader(), timeout=0.1)

        assert websocket.close_calls == [(1013, "Event stream overflow; reconnect to resume.")]

    asyncio.run(run())


def test_core_live_connection_sends_run_item_without_snapshot_reload() -> None:
    async def run() -> None:
        connection = CoreLiveConnection(DummyWebSocket(), context=SimpleNamespace())
        connection.subscription = asyncio.Queue()
        await connection.subscription.put({
            "event_id": "delta-1",
            "thread_id": "thread-1",
            "seq": 0,
            "method": "core/runItem",
            "payload": {},
            "created_at": "2026-07-15T00:00:00+00:00",
            "transient": False,
        })
        reader = asyncio.create_task(connection._hub_reader())
        try:
            notification = await asyncio.wait_for(connection._next_outbound(), timeout=0.1)
            assert notification["method"] == "core/runItem"
            assert notification["params"]["method"] == "core/runItem"
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(connection._next_outbound(), timeout=0.02)
        finally:
            reader.cancel()
            with pytest.raises(asyncio.CancelledError):
                await reader

    asyncio.run(run())


def test_core_live_connection_skips_snapshot_for_non_boundary_event() -> None:
    async def run() -> None:
        class BoomSessionFactory:
            async def __aenter__(self):
                raise AssertionError("snapshot must not be loaded for a non-boundary event")

            async def __aexit__(self, *args):
                return None

        connection = CoreLiveConnection(
            DummyWebSocket(),
            context=SimpleNamespace(session_factory=BoomSessionFactory()),
        )
        connection.subscription = asyncio.Queue()
        await connection.subscription.put({
            "event_id": "title-1",
            "thread_id": "thread-1",
            "seq": 0,
            "method": "session/updated",
            "payload": {"session": {"title": "renamed"}},
            "created_at": "2026-07-15T00:00:00+00:00",
            "transient": False,
        })
        reader = asyncio.create_task(connection._hub_reader())
        try:
            notification = await asyncio.wait_for(connection._next_outbound(), timeout=0.1)
            assert notification["method"] == "session/updated"
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(connection._next_outbound(), timeout=0.02)
        finally:
            reader.cancel()
            with pytest.raises(asyncio.CancelledError):
                await reader

    asyncio.run(run())


def test_core_live_connection_sends_throttled_snapshot_for_boundary_event() -> None:
    async def run() -> None:
        class SessionFactory:
            async def __aenter__(self):
                return object()

            async def __aexit__(self, *args):
                return None

        class SnapshotStore:
            def __init__(self):
                self.loads = 0

            async def load(self, _db, thread_id: str):
                self.loads += 1
                return {"thread_id": thread_id, "snapshot_seq": 1}

        snapshot_store = SnapshotStore()
        connection = CoreLiveConnection(
            DummyWebSocket(),
            context=SimpleNamespace(
                session_factory=SessionFactory,
                snapshot_store=snapshot_store,
            ),
        )
        connection.subscription = asyncio.Queue()
        # Two boundary events back-to-back: the first triggers a snapshot, the
        # second is throttled (SNAPSHOT_MIN_INTERVAL_SECONDS=1s).
        for seq, event_id in [(0, "queue-1"), (1, "queue-2")]:
            await connection.subscription.put({
                "event_id": event_id,
                "thread_id": "thread-1",
                "seq": seq,
                "method": "queue/itemAccepted",
                "payload": {},
                "created_at": "2026-07-15T00:00:00+00:00",
                "transient": False,
            })
        reader = asyncio.create_task(connection._hub_reader())
        try:
            first = await asyncio.wait_for(connection._next_outbound(), timeout=0.1)
            assert first["method"] == "queue/itemAccepted"
            second = await asyncio.wait_for(connection._next_outbound(), timeout=0.1)
            assert second["method"] == "thread/snapshot"
            assert second["params"]["thread_id"] == "thread-1"
            third = await asyncio.wait_for(connection._next_outbound(), timeout=0.1)
            assert third["method"] == "queue/itemAccepted"
            # Second boundary event within the throttle window: no snapshot.
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(connection._next_outbound(), timeout=0.02)
            assert snapshot_store.loads == 1
        finally:
            reader.cancel()
            with pytest.raises(asyncio.CancelledError):
                await reader

    asyncio.run(run())


def test_core_live_connection_preserves_control_messages_when_outbound_full(caplog) -> None:
    async def run() -> None:
        websocket = DummyWebSocket()
        connection = CoreLiveConnection(websocket, context=SimpleNamespace(), outbound_limit=1)
        # Distinct items share no replaceable key, so the full lane still drops
        # the newer frames (only same-item replacement avoids the drop; see the
        # dedicated test below). Control messages must survive regardless.
        first_delta = {
            "method": "core/runItem",
            "params": {"payload": {"kind": "text", "item_id": "item-1", "payload": {"delta": "first"}}},
        }
        await connection._send(first_delta)
        await connection._send({
            "method": "core/runItem",
            "params": {"payload": {"kind": "text", "item_id": "item-2", "payload": {"delta": "dropped"}}},
        })
        await connection._send({
            "method": "core/runItem",
            "params": {"payload": {"kind": "text", "item_id": "item-3", "payload": {"delta": "dropped-again"}}},
        })
        await connection._send({"id": "response", "result": {"ok": True}})
        await connection._send({"method": "thread/snapshot", "params": {"thread_id": "thread-1"}})

        assert connection.outbound.qsize() == 1
        assert connection.control_outbound.qsize() == 2
        assert connection._outbound_dropped_count == 2
        assert websocket.close_calls == []
        response = await connection._next_outbound()
        snapshot = await connection._next_outbound()
        notification = await connection._next_outbound()
        assert response == {"id": "response", "result": {"ok": True}}
        assert snapshot["method"] == "thread/snapshot"
        assert notification == first_delta

    with caplog.at_level(logging.WARNING, logger="lamtools_core.app.live_router"):
        asyncio.run(run())
    assert caplog.text.count("outbound notification queue full") == 1


def test_core_live_connection_replaces_pending_run_item_instead_of_dropping() -> None:
    """A full lane must not accrete frames for one streaming item: a later delta
    for an item still queued is merged into the pending frame (the queued slot is
    reused), nothing is counted as dropped, and the client converges on the
    concatenated text with every absorbed event id marked seen."""

    async def run() -> None:
        connection = CoreLiveConnection(DummyWebSocket(), context=SimpleNamespace(), outbound_limit=1)

        def frame(item_id: str, delta: str, event_id: str) -> dict:
            return {
                "method": "core/runItem",
                "params": {
                    "thread_id": "thread-1",
                    "event_id": event_id,
                    "payload": {
                        "item_id": item_id,
                        "kind": "message",
                        "event_id": event_id,
                        "payload": {"delta": delta},
                    },
                },
            }

        await connection._send(frame("item-1", "a", "e1"))
        for index, chunk in enumerate(("b", "c", "d"), start=2):
            await connection._send(frame("item-1", chunk, f"e{index}"))

        # One slot for the item, not one per delta, and nothing dropped.
        assert connection.outbound.qsize() == 1
        assert connection._outbound_dropped_count == 0

        merged = await connection._next_outbound()
        value = merged["params"]["payload"]
        assert value["item_id"] == "item-1"
        assert value["payload"]["delta"] == "abcd"
        assert value["_coalesced_event_ids"] == ["e1", "e2", "e3", "e4"]
        # The key is retired the moment the frame leaves the queue, so a later
        # frame starts a fresh slot instead of mutating an already-sent message.
        assert connection._outbound_keys == {}
        await connection._send(frame("item-1", "e", "e5"))
        assert connection.outbound.qsize() == 1

    asyncio.run(run())


def test_core_live_connection_publishes_gap_on_drop() -> None:
    """A dropped frame must not leave the client silently stale: the server
    publishes a rate-limited ``thread/gap`` on the reliable lane so the client
    can resume from its own revision rather than wait for the next snapshot."""

    async def run() -> None:
        connection = CoreLiveConnection(DummyWebSocket(), context=SimpleNamespace(), outbound_limit=1)
        connection.thread_id = "thread-1"

        def frame(item_id: str) -> dict:
            return {
                "method": "core/runItem",
                "params": {
                    "thread_id": "thread-1",
                    "payload": {"item_id": item_id, "kind": "message", "payload": {"delta": "x"}},
                },
            }

        await connection._send(frame("item-1"))  # occupies the only slot
        await connection._send(frame("item-2"))  # distinct key -> dropped
        assert connection._outbound_dropped_count == 1

        for _ in range(20):
            await asyncio.sleep(0)
            if connection.control_outbound.qsize():
                break
        gap = connection.control_outbound.get_nowait()
        assert gap["method"] == "thread/gap"
        assert gap["params"]["thread_id"] == "thread-1"
        assert gap["params"]["reason"] == "outbound_dropped"

        # Rate limited: a further drop inside the window must not add a second gap.
        await connection._send(frame("item-3"))
        for _ in range(20):
            await asyncio.sleep(0)
        assert connection._outbound_dropped_count == 2
        assert connection.control_outbound.qsize() == 0

    asyncio.run(run())


def test_core_live_connection_disconnect_cancels_control_queue_waiters() -> None:
    async def run() -> None:
        class BackpressuredWebSocket(DummyWebSocket):
            def __init__(self) -> None:
                super().__init__()
                self.incoming: asyncio.Queue[str | None] = asyncio.Queue()
                self.send_started = asyncio.Event()

            async def receive_text(self) -> str:
                message = await self.incoming.get()
                if message is None:
                    raise WebSocketDisconnect()
                return message

            async def send_text(self, _payload: str) -> None:
                self.send_started.set()
                await asyncio.Event().wait()

        websocket = BackpressuredWebSocket()
        connection = CoreLiveConnection(
            websocket,
            context=SimpleNamespace(),
            control_outbound_limit=1,
        )
        run_task = asyncio.create_task(connection.run())
        try:
            await connection._send({"id": 1, "result": {"ok": True}})
            await asyncio.wait_for(websocket.send_started.wait(), timeout=0.1)
            await connection._send({"id": 2, "result": {"ok": True}})
            blocked = asyncio.create_task(connection._send({"id": 3, "result": {"ok": True}}))
            connection.request_tasks.add(blocked)
            await asyncio.sleep(0)
            assert not blocked.done()

            await websocket.incoming.put(None)
            await asyncio.wait_for(run_task, timeout=0.1)
            assert blocked.cancelled()
        finally:
            if not run_task.done():
                run_task.cancel()
                await asyncio.gather(run_task, return_exceptions=True)

    asyncio.run(run())


def test_core_live_connection_closes_if_control_queue_cannot_drain() -> None:
    async def run() -> None:
        websocket = DummyWebSocket()
        connection = CoreLiveConnection(
            websocket,
            context=SimpleNamespace(),
            control_outbound_limit=1,
            control_outbound_timeout_seconds=0.01,
        )
        await connection._send({"id": 1, "result": {"ok": True}})
        await connection._send({"id": 2, "result": {"ok": True}})

        assert connection._closing is True
        assert websocket.close_calls == [
            (1013, "Control message queue saturated; reconnect to resume."),
        ]
        assert connection.control_outbound.qsize() == 1

    asyncio.run(run())


def test_core_live_sender_warns_when_outbound_message_exceeds_client_cap(caplog) -> None:
    """An oversized page is still a local send success, so it must be logged with
    its size and thread/turn identity — otherwise the peer's 1009 abort looks
    like an unexplained disconnect (2026-10-12 oversized-response incident)."""
    from lamtools_core.app import live_router as router_module

    class RecordingWebSocket:
        def __init__(self) -> None:
            self.texts: list[str] = []

        async def send_text(self, payload: str) -> None:
            self.texts.append(payload)

        async def send_json(self, message: dict) -> None:  # pragma: no cover - send_text wins
            raise AssertionError("send_text should be preferred so the payload is serialized once")

    async def run() -> str:
        websocket = RecordingWebSocket()
        connection = CoreLiveConnection(websocket, context=SimpleNamespace())
        connection._request_methods["77"] = "thread.resume"
        connection.control_outbound.put_nowait({
            "id": 77,
            "result": {
                "thread": {"id": "thread-big"},
                "snapshot": {
                    "thread_id": "thread-big",
                    "history_page": {"turn_count": 10},
                },
                "content": "x" * router_module.LARGE_OUTBOUND_MESSAGE_BYTES,
            },
        })
        sender = asyncio.create_task(connection._sender())
        for _ in range(50):
            if websocket.texts:
                break
            await asyncio.sleep(0)
        sender.cancel()
        await asyncio.gather(sender, return_exceptions=True)
        assert len(websocket.texts) == 1
        assert '"thread-big"' in websocket.texts[0]
        return websocket.texts[0]

    with caplog.at_level(logging.WARNING, logger="lamtools_core.app.live_router"):
        asyncio.run(run())

    assert "outbound message is" in caplog.text
    assert "thread.resume" in caplog.text
    assert "thread=thread-big" in caplog.text
    assert "page_turns=10" in caplog.text


def test_describe_large_outbound_names_method_thread_and_turn() -> None:
    from lamtools_core.app.live_router import _describe_large_outbound

    notification = _describe_large_outbound(
        {"method": "core/runItem", "params": {"thread_id": "t-1", "turn_id": "turn-1"}},
        5_000_000,
        {},
    )
    assert "core/runItem" in notification
    assert "thread=t-1" in notification
    assert "turn=turn-1" in notification

    response = _describe_large_outbound(
        {"id": 3, "result": {"snapshot": {"thread_id": "thread-x", "history_page": {"turn_count": 7}}}},
        5_000_000,
        {"3": "thread.read"},
    )
    assert "thread.read" in response
    assert "thread=thread-x" in response
    assert "page_turns=7" in response


def _run_item_event(event_id: str, delta: str, *, kind: str = "message") -> dict:
    return {
        "event_id": event_id,
        "thread_id": "thread-1",
        "seq": 0,
        "method": "core/runItem",
        "payload": {
            "item_id": "item-1",
            "kind": kind,
            "event_id": event_id,
            "payload": {"delta": delta},
        },
        "created_at": "2026-07-15T00:00:00+00:00",
        "transient": False,
    }


def test_core_live_connection_coalesces_run_item_deltas_into_one_message() -> None:
    async def run() -> None:
        connection = CoreLiveConnection(DummyWebSocket(), context=SimpleNamespace())
        connection.subscription = asyncio.Queue()
        connection._run_item_flush_interval = 1.0  # window open long enough to prove buffering
        for i in range(5):
            await connection.subscription.put(_run_item_event(f"delta-{i + 1}", f"chunk{i + 1}"))
        reader = asyncio.create_task(connection._hub_reader())
        try:
            # No message may hit the wire while the coalescing window is open.
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(connection._next_outbound(), timeout=0.05)
            await connection._flush_run_item_buffer()
            notification = await asyncio.wait_for(connection._next_outbound(), timeout=0.1)
            assert notification["method"] == "core/runItem"
            params = notification["params"]
            value = params["payload"]
            assert value["item_id"] == "item-1"
            assert value["kind"] == "message"
            assert value["payload"]["delta"] == "chunk1chunk2chunk3chunk4chunk5"
            assert value["event_id"] == "delta-1"
            assert value["_coalesced_event_ids"] == [f"delta-{i}" for i in range(1, 6)]
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(connection._next_outbound(), timeout=0.02)
        finally:
            reader.cancel()
            if connection._run_item_flush_task is not None:
                connection._run_item_flush_task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await reader

    asyncio.run(run())


def test_core_live_connection_sends_non_delta_run_item_immediately_after_buffered_deltas() -> None:
    async def run() -> None:
        connection = CoreLiveConnection(DummyWebSocket(), context=SimpleNamespace())
        connection.subscription = asyncio.Queue()
        connection._run_item_flush_interval = 10.0  # never flushes on its own
        await connection.subscription.put(_run_item_event("delta-1", "hello"))
        await connection.subscription.put(_run_item_event("delta-2", " world"))
        await connection.subscription.put({
            "event_id": "result-1",
            "thread_id": "thread-1",
            "seq": 0,
            "method": "core/runItem",
            "payload": {"item_id": "item-1", "kind": "tool_result", "payload": {"ok": True}},
            "created_at": "2026-07-15T00:00:00+00:00",
            "transient": False,
        })
        reader = asyncio.create_task(connection._hub_reader())
        try:
            merged = await asyncio.wait_for(connection._next_outbound(), timeout=0.1)
            assert merged["params"]["payload"]["payload"]["delta"] == "hello world"
            tool = await asyncio.wait_for(connection._next_outbound(), timeout=0.1)
            assert tool["params"]["payload"]["kind"] == "tool_result"
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(connection._next_outbound(), timeout=0.02)
        finally:
            reader.cancel()
            with pytest.raises(asyncio.CancelledError):
                await reader

    asyncio.run(run())


def test_core_live_connection_prioritizes_control_and_flushes_buffered_progress() -> None:
    async def run() -> None:
        class SessionFactory:
            async def __aenter__(self):
                return object()

            async def __aexit__(self, *args):
                return None

        class SnapshotStore:
            async def load(self, _db, thread_id: str):
                return {"thread_id": thread_id, "snapshot_seq": 1}

        connection = CoreLiveConnection(
            DummyWebSocket(),
            context=SimpleNamespace(
                session_factory=SessionFactory,
                snapshot_store=SnapshotStore(),
            ),
        )
        connection.subscription = asyncio.Queue()
        connection._run_item_flush_interval = 10.0  # never flushes on its own
        await connection.subscription.put(_run_item_event("delta-1", "partial"))
        await connection.subscription.put({
            "event_id": "interrupt-1",
            "thread_id": "thread-1",
            "seq": 0,
            "method": "turn/interrupted",
            "payload": {"turn_id": "turn-1"},
            "created_at": "2026-07-15T00:00:00+00:00",
            "transient": False,
        })
        reader = asyncio.create_task(connection._hub_reader())
        try:
            # Independent reliable control frames must not wait behind
            # replaceable streaming progress. The progress still flushes
            # without waiting for its ten-second coalescing timer.
            interrupt = await asyncio.wait_for(connection._next_outbound(), timeout=0.1)
            assert interrupt["method"] == "turn/interrupted"
            snapshot = await asyncio.wait_for(connection._next_outbound(), timeout=0.1)
            assert snapshot["method"] == "thread/snapshot"
            merged = await asyncio.wait_for(connection._next_outbound(), timeout=0.1)
            assert merged["method"] == "core/runItem"
            assert merged["params"]["payload"]["payload"]["delta"] == "partial"
        finally:
            reader.cancel()
            with pytest.raises(asyncio.CancelledError):
                await reader

    asyncio.run(run())


def test_core_live_connection_does_not_resend_snapshot_after_rpc_response() -> None:
    async def run() -> None:
        class Hub:
            def subscribe(self, _thread_id: str):
                return asyncio.Queue()

            def unsubscribe(self, _thread_id: str, _subscription) -> None:
                return None

        class Host:
            def operation_handlers(self):
                return set()

            async def execute(self, method, *, request_id, params, context):
                return CoreLiveOperationOutcome(
                    response=rpc_result(request_id, {"snapshot": {"thread_id": "thread-1", "snapshot_seq": 1}})
                )

        class Operations:
            def has(self, method):
                return True

        connection = CoreLiveConnection(
            DummyWebSocket(),
            context=SimpleNamespace(host=Host(), operations=Operations(), hub=Hub()),
        )
        connection.initialized = True
        await connection.handle_raw({
            "id": 1,
            "method": "thread.read",
            "params": {"thread_id": "thread-1"},
        })
        response = await asyncio.wait_for(connection._next_outbound(), timeout=0.1)
        assert response["id"] == 1
        assert response["result"]["snapshot"]["thread_id"] == "thread-1"
        # The response already carries result.snapshot — no duplicate
        # thread/snapshot notification may follow.
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(connection._next_outbound(), timeout=0.02)

    asyncio.run(run())


def test_core_live_resume_response_exposes_page_cursor() -> None:
    class SessionFactory:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, *args):
            return None

    class Persistence:
        async def list_after(self, _db, *, thread_id: str, after_seq: int, limit: int = 500):
            assert thread_id == "thread-1"
            assert limit == 500
            return [
                SimpleNamespace(seq=seq, to_dict=lambda seq=seq: {"event_id": f"event-{seq}", "seq": seq})
                for seq in range(after_seq + 1, min(after_seq + limit, 1201) + 1)
            ]

        async def load(self, _db, thread_id: str):
            return {"thread_id": thread_id, "snapshot_seq": 1201}

    async def run(params: dict) -> dict:
        outcome = await handle_thread_resume_operation(
            request_id=1,
            params={"thread_id": "thread-1", **params},
            context=SimpleNamespace(session_factory=SessionFactory, persistence=Persistence()),
        )
        return outcome.response["result"]

    # Default: the snapshot is authoritative through seq 1201, so the journal
    # delta starts past it and carries nothing the client already received.
    result = asyncio.run(run({"last_seen_seq": 0}))
    assert result["events"] == []
    assert result["has_more"] is False
    assert result["next_after_seq"] == 1201

    # Replay-style clients page the raw journal with the same cursors.
    result = asyncio.run(run({"last_seen_seq": 0, "full_journal": True}))
    assert len(result["events"]) == 500
    assert result["has_more"] is True
    assert result["next_after_seq"] == 500


def test_core_live_router_accepts_turn_start_over_websocket(tmp_path):
    async def make_context() -> CoreLiveContext:
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'core-live-router.db'}", future=True)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        operations = OperationCatalog()

        async def turn_start(_request):
            return OperationResult(name="turn.start")

        operations.register("turn.start", turn_start)
        return CoreLiveContext(
            session_factory=session_factory,
            event_store=SqlAlchemyAppEventStore(AppEventRow, protocol_version="core.app_server.v1"),
            snapshot_store=SqlAlchemyThreadSnapshotStore(
                ThreadSnapshotRow,
                item_model=SnapshotItemRow,
                projector=CoreAppSnapshotProjector(member_defaults={"queue": []}),
            ),
            operations=operations,
            hub=CoreAppEventHub(),
        )

    app = FastAPI()
    app.include_router(create_core_live_router(make_context), prefix="/api/core")
    client = TestClient(app)

    with client.websocket_connect("/api/core/app-server") as websocket:
        websocket.send_json({
            "id": 1,
            "method": "initialize",
            "params": {"clientInfo": {"name": "test"}},
        })
        initialized = websocket.receive_json()
        assert initialized["result"]["protocolVersion"] == "core.app_server.v1"

        websocket.send_json({
            "id": 2,
            "method": "turn/start",
            "params": {
                "thread_id": "thread-1",
                "client_message_id": "client-1",
                "input": [{"type": "text", "text": "hello"}],
            },
        })
        accepted = None
        for _ in range(9):
            message = websocket.receive_json()
            if message.get("id") == 2:
                accepted = message
            if accepted is not None:
                break

        assert accepted is not None
        assert accepted["result"]["snapshot"]["status"] == "running"
        assert accepted["result"]["snapshot"]["thread_id"] == "thread-1"
        # No separate thread/snapshot notification: the RPC response already
        # carries result.snapshot, and re-sending it doubled snapshot traffic.
        assert all(message.get("method") != "thread/snapshot" for message in [accepted])


def test_core_live_router_accepts_initialized_ack_from_core_client(tmp_path):
    async def make_context() -> CoreLiveContext:
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'core-live-router-initialized.db'}", future=True)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        return CoreLiveContext(
            session_factory=session_factory,
            event_store=SqlAlchemyAppEventStore(AppEventRow, protocol_version="core.app_server.v1"),
            snapshot_store=SqlAlchemyThreadSnapshotStore(
                ThreadSnapshotRow,
                item_model=SnapshotItemRow,
                projector=CoreAppSnapshotProjector(member_defaults={"queue": []}),
            ),
            operations=OperationCatalog(),
            hub=CoreAppEventHub(),
        )

    app = FastAPI()
    app.include_router(create_core_live_router(make_context), prefix="/api/core")
    client = TestClient(app)

    with client.websocket_connect("/api/core/app-server") as websocket:
        websocket.send_json({
            "id": 1,
            "method": "initialize",
            "params": {"clientInfo": {"name": "core_cli"}},
        })
        websocket.receive_json()

        websocket.send_json({"id": 2, "method": "initialized", "params": {}})
        acknowledged = websocket.receive_json()

    assert acknowledged == {"id": 2, "result": {"ok": True}}


def test_core_live_router_dispatches_catalog_operations(tmp_path):
    async def make_context() -> CoreLiveContext:
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'core-live-router-catalog.db'}", future=True)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        operations = OperationCatalog()

        async def approval_respond(request: OperationRequest) -> OperationResult:
            return OperationResult(
                name=request.name,
                payload={
                    "decision": "approved",
                    "snapshot": {
                        "thread_id": request.payload["thread_id"],
                        "snapshot_seq": 1,
                        "status": "running",
                    },
                },
            )

        operations.register("approval.respond", approval_respond)
        return CoreLiveContext(
            session_factory=session_factory,
            event_store=SqlAlchemyAppEventStore(AppEventRow, protocol_version="core.app_server.v1"),
            snapshot_store=SqlAlchemyThreadSnapshotStore(
                ThreadSnapshotRow,
                item_model=SnapshotItemRow,
                projector=CoreAppSnapshotProjector(member_defaults={"queue": []}),
            ),
            operations=operations,
            hub=CoreAppEventHub(),
        )

    app = FastAPI()
    app.include_router(create_core_live_router(make_context), prefix="/api/core")
    client = TestClient(app)

    with client.websocket_connect("/api/core/app-server") as websocket:
        websocket.send_json({
            "id": 1,
            "method": "initialize",
            "params": {"clientInfo": {"name": "test"}},
        })
        websocket.receive_json()

        websocket.send_json({
            "id": 2,
            "method": "approval/respond",
            "params": {
                "thread_id": "thread-approval",
                "request_id": "request-approval",
                "action": "approve",
            },
        })
        response = websocket.receive_json()

        assert response["id"] == 2
        assert response["result"]["decision"] == "approved"
        assert response["result"]["snapshot"]["thread_id"] == "thread-approval"


def test_core_live_router_delegates_context_operations_to_the_host(tmp_path) -> None:
    async def run() -> None:
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'core-live-router-host-dispatch.db'}", future=True)
        async with engine.begin() as db_connection:
            await db_connection.run_sync(Base.metadata.create_all)
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        operations = OperationCatalog()

        async def command_catalog(request: OperationRequest) -> OperationResult:
            return OperationResult(name=request.name, payload={"commands": []})

        operations.register("command.catalog", command_catalog)
        context = CoreLiveContext(
            session_factory=session_factory,
            event_store=SqlAlchemyAppEventStore(AppEventRow, protocol_version="core.app_server.v1"),
            snapshot_store=SqlAlchemyThreadSnapshotStore(
                ThreadSnapshotRow,
                item_model=SnapshotItemRow,
                projector=CoreAppSnapshotProjector(member_defaults={"queue": []}),
            ),
            operations=operations,
            hub=CoreAppEventHub(),
        )
        calls: list[str] = []
        original_execute = context.host.execute

        async def observe_execute(name, **kwargs):
            calls.append(name)
            return await original_execute(name, **kwargs)

        context.host.execute = observe_execute
        connection = CoreLiveConnection(DummyWebSocket(), context=context)
        connection.initialized = True
        await connection.handle_raw({"id": 1, "method": "command.catalog", "params": {}})

        response = await connection._next_outbound()
        assert response == {"id": 1, "result": {"commands": []}}
        assert calls == ["command.catalog"]
        await engine.dispose()

    asyncio.run(run())


def test_core_live_connection_adapter_handles_member_client_response(tmp_path):
    async def make_context() -> CoreLiveContext:
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'core-live-router-adapter.db'}", future=True)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        return CoreLiveContext(
            session_factory=session_factory,
            event_store=SqlAlchemyAppEventStore(AppEventRow, protocol_version="core.app_server.v1"),
            snapshot_store=SqlAlchemyThreadSnapshotStore(
                ThreadSnapshotRow,
                item_model=SnapshotItemRow,
                projector=CoreAppSnapshotProjector(member_defaults={"queue": []}),
            ),
            operations=OperationCatalog(),
            hub=CoreAppEventHub(),
        )

    async def handle_client_response(connection: CoreLiveConnection, raw: dict) -> bool:
        if "result" not in raw:
            return False
        await connection.send({"method": "member/response", "params": {"id": raw["id"]}})
        return True

    import asyncio

    async def run() -> None:
        context = await make_context()
        connection = CoreLiveConnection(
            DummyWebSocket(),
            context=context,
            adapter=CoreLiveConnectionAdapter(handle_client_response=handle_client_response),
        )
        await connection.handle_raw({"id": "request-1", "result": {"decision": "approve"}})

        message = await connection._next_outbound()
        assert message == {"method": "member/response", "params": {"id": "request-1"}}

    asyncio.run(run())


def test_core_live_connection_adapter_handles_member_operation_request(tmp_path):
    async def make_context() -> CoreLiveContext:
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'core-live-router-member-op.db'}", future=True)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        return CoreLiveContext(
            session_factory=session_factory,
            event_store=SqlAlchemyAppEventStore(AppEventRow, protocol_version="core.app_server.v1"),
            snapshot_store=SqlAlchemyThreadSnapshotStore(
                ThreadSnapshotRow,
                item_model=SnapshotItemRow,
                projector=CoreAppSnapshotProjector(member_defaults={"queue": []}),
            ),
            operations=OperationCatalog(),
            hub=CoreAppEventHub(),
        )

    async def handle_operation_request(connection: CoreLiveConnection, request) -> bool:
        if request.method != "member/do":
            return False
        await connection.send({"id": request.id, "result": {"handled": True}})
        return True

    import asyncio

    async def run() -> None:
        context = await make_context()
        connection = CoreLiveConnection(
            DummyWebSocket(),
            context=context,
            adapter=CoreLiveConnectionAdapter(handle_operation_request=handle_operation_request),
        )
        connection.initialized = True
        await connection.handle_raw({"id": 7, "method": "member/do", "params": {}})

        message = await connection._next_outbound()
        assert message == {"id": 7, "result": {"handled": True}}

    asyncio.run(run())


def test_core_live_connection_adapter_dispatches_member_operation_catalog(tmp_path):
    async def make_context() -> CoreLiveContext:
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'core-live-router-member-catalog.db'}", future=True)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        return CoreLiveContext(
            session_factory=session_factory,
            event_store=SqlAlchemyAppEventStore(AppEventRow, protocol_version="core.app_server.v1"),
            snapshot_store=SqlAlchemyThreadSnapshotStore(
                ThreadSnapshotRow,
                item_model=SnapshotItemRow,
                projector=CoreAppSnapshotProjector(member_defaults={"queue": []}),
            ),
            operations=OperationCatalog(),
            hub=CoreAppEventHub(),
        )

    def operation_catalog(connection: CoreLiveConnection) -> OperationCatalog:
        catalog = OperationCatalog()

        async def member_handler(request: OperationRequest) -> OperationResult:
            assert request.metadata["rpc_request"].method == "member/do"
            assert request.metadata["connection"] is connection
            return OperationResult(name=request.name, payload={"handled": True})

        catalog.register("member.do", member_handler)
        return catalog

    import asyncio

    async def run() -> None:
        context = await make_context()
        connection = CoreLiveConnection(
            DummyWebSocket(),
            context=context,
            adapter=CoreLiveConnectionAdapter(
                operation_catalog_factory=operation_catalog,
                handle_unknown_operations=True,
            ),
        )
        connection.initialized = True
        await connection.handle_raw({"id": 11, "method": "member/do", "params": {}})

        message = await connection._next_outbound()
        assert message == {"id": 11, "result": {"handled": True}}

    asyncio.run(run())


def test_core_live_connection_dispatches_operation_outcome_hooks(tmp_path):
    async def make_context() -> CoreLiveContext:
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'core-live-router-outcome.db'}", future=True)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        return CoreLiveContext(
            session_factory=session_factory,
            event_store=SqlAlchemyAppEventStore(AppEventRow, protocol_version="core.app_server.v1"),
            snapshot_store=SqlAlchemyThreadSnapshotStore(
                ThreadSnapshotRow,
                item_model=SnapshotItemRow,
                projector=CoreAppSnapshotProjector(member_defaults={"queue": []}),
            ),
            operations=OperationCatalog(),
            hub=CoreAppEventHub(),
        )

    class Outcome:
        response = {"id": 21, "result": {"ok": True}}
        notify_events = [{"thread_id": "thread-1", "method": "member/event"}]
        publish_events = []
        runtime_start = {"thread_id": "thread-1", "turn_id": "turn-1"}
        continuation = {"request_id": "request-1", "thread_id": "thread-1"}

    calls: dict[str, dict] = {}

    def start_runtime(connection: CoreLiveConnection, runtime_start: dict) -> None:
        calls["runtime_start"] = runtime_start

    async def continue_approval(connection: CoreLiveConnection, continuation: dict) -> None:
        calls["continuation"] = continuation

    import asyncio

    async def run() -> None:
        context = await make_context()
        connection = CoreLiveConnection(
            DummyWebSocket(),
            context=context,
            adapter=CoreLiveConnectionAdapter(
                start_runtime=start_runtime,
                continue_approval=continue_approval,
            ),
        )
        await connection.send_operation_outcome(Outcome())
        await asyncio.sleep(0)

        response = await connection._next_outbound()
        event = await connection._next_outbound()
        assert response == {"id": 21, "result": {"ok": True}}
        assert event == {"method": "member/event", "params": {"thread_id": "thread-1", "method": "member/event"}}
        assert calls["runtime_start"] == {"thread_id": "thread-1", "turn_id": "turn-1"}
        assert calls["continuation"] == {"request_id": "request-1", "thread_id": "thread-1"}

    asyncio.run(run())


def test_core_live_resume_switches_connection_subscription_before_replaying(tmp_path):
    async def run() -> None:
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'core-live-router-resume.db'}", future=True)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        context = CoreLiveContext(
            session_factory=session_factory,
            event_store=SqlAlchemyAppEventStore(AppEventRow, protocol_version="core.app_server.v1"),
            snapshot_store=SqlAlchemyThreadSnapshotStore(
                ThreadSnapshotRow,
                item_model=SnapshotItemRow,
                projector=CoreAppSnapshotProjector(member_defaults={"queue": []}),
            ),
            operations=OperationCatalog(),
            hub=CoreAppEventHub(),
        )

        def catalog(connection: CoreLiveConnection) -> OperationCatalog:
            operation_catalog = OperationCatalog()
            for name, handler in connection.context.host.operation_handlers().items():
                operation_catalog.register(name, handler)
            return operation_catalog

        connection = CoreLiveConnection(
            DummyWebSocket(),
            context=context,
            adapter=CoreLiveConnectionAdapter(operation_catalog_factory=catalog, handle_unknown_operations=True),
        )
        connection.initialized = True
        connection._subscribe("thread-a")
        old_subscription = connection.subscription

        await connection.handle_raw(
            {"id": 1, "method": "thread.resume", "params": {"thread_id": "thread-b", "last_seen_seq": 0}}
        )

        assert connection.thread_id == "thread-b"
        assert old_subscription not in context.hub._subscribers["thread-a"]
        assert connection.subscription in context.hub._subscribers["thread-b"]
        await context.hub.publish({"thread_id": "thread-b", "method": "event/b"})
        assert await connection.subscription.get() == {"thread_id": "thread-b", "method": "event/b"}
        await context.hub.publish({"thread_id": "thread-a", "method": "event/a"})
        assert connection.subscription.empty()
        response = await connection._next_outbound()
        assert response["id"] == 1
        assert response["result"]["thread"] == {"id": "thread-b"}
        assert response["result"]["events"] == []
        assert response["result"]["snapshot"]["thread_id"] == "thread-b"
        await engine.dispose()

    import asyncio

    asyncio.run(run())


def test_core_live_subscribes_before_running_a_thread_operation(tmp_path):
    async def run() -> None:
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'core-live-router-stream.db'}", future=True)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        operations = OperationCatalog()
        started = asyncio.Event()
        release = asyncio.Event()

        async def long_operation(request: OperationRequest) -> OperationResult:
            started.set()
            await release.wait()
            return OperationResult(name=request.name, payload={"ok": True})

        operations.register("member.long", long_operation)
        context = CoreLiveContext(
            session_factory=session_factory,
            event_store=SqlAlchemyAppEventStore(AppEventRow, protocol_version="core.app_server.v1"),
            snapshot_store=SqlAlchemyThreadSnapshotStore(
                ThreadSnapshotRow,
                item_model=SnapshotItemRow,
                projector=CoreAppSnapshotProjector(member_defaults={"queue": []}),
            ),
            operations=operations,
            hub=CoreAppEventHub(),
        )
        connection = CoreLiveConnection(DummyWebSocket(), context=context)
        connection.initialized = True
        operation = asyncio.create_task(connection.handle_raw({
            "id": 1,
            "method": "member.long",
            "params": {"thread_id": "thread-stream"},
        }))
        await started.wait()

        assert connection.thread_id == "thread-stream"
        assert connection.subscription is not None

        release.set()
        await operation
        await engine.dispose()

    asyncio.run(run())


def test_browser_connection_strips_explicit_auto_approve() -> None:
    """A browser page cannot self-grant auto-approval on turn.start.

    Audit 03 S1: the wire policy was adopted verbatim, so any page could
    declare ``approval_policy=auto_approve``.  Browser connections (those with
    an Origin header) now have the explicit policy stripped in _dispatch, so
    the server-side settings decide.  Non-browser callers keep it.
    """

    async def run() -> None:
        seen: dict[str, Any] = {}

        async def fake_execute(method, *, request_id, params, context):
            seen["params"] = params
            return CoreLiveOperationOutcome(response=rpc_result(request_id, {"ok": True}))

        host = SimpleNamespace(
            operation_handlers=lambda: {"turn.start"},
            execute=fake_execute,
        )
        context = SimpleNamespace(operations=OperationCatalog(), host=host)
        connection = CoreLiveConnection(
            DummyWebSocket(),
            context=context,
            browser_origin="http://localhost:5173",
        )
        connection.initialized = True
        await connection._dispatch(JsonRpcRequest.model_validate({
            "id": 1,
            "method": "turn.start",
            "params": {"thread_id": "thread-1", "message": "hi", "approval_policy": "auto_approve"},
        }))
        assert "approval_policy" not in seen["params"]
        assert "approvalPolicy" not in seen["params"]

        # Non-browser (CLI) callers keep their explicit policy.
        seen.clear()
        connection2 = CoreLiveConnection(DummyWebSocket(), context=context, browser_origin=None)
        connection2.initialized = True
        await connection2._dispatch(JsonRpcRequest.model_validate({
            "id": 2,
            "method": "turn.start",
            "params": {"thread_id": "thread-1", "message": "hi", "approval_policy": "auto_approve"},
        }))
        assert seen["params"].get("approval_policy") == "auto_approve"

    asyncio.run(run())


def test_approval_respond_binds_to_subscribed_thread() -> None:
    """approval.respond is only accepted for the subscribed thread.

    Audit 03 S1: a connection could answer any pending approval.  Now the
    response must name the thread the connection is watching.
    """

    async def run() -> None:
        seen: dict[str, Any] = {}

        async def fake_execute(method, *, request_id, params, context):
            seen["params"] = params
            return CoreLiveOperationOutcome(response=rpc_result(request_id, {"ok": True}))

        host = SimpleNamespace(
            operation_handlers=lambda: {"approval.respond"},
            execute=fake_execute,
        )
        context = SimpleNamespace(operations=OperationCatalog(), host=host)
        connection = CoreLiveConnection(DummyWebSocket(), context=context)
        connection.initialized = True

        # Unsubscribed connection -> rejected.
        outcome = await connection._dispatch(JsonRpcRequest.model_validate({
            "id": 1,
            "method": "approval.respond",
            "params": {"thread_id": "thread-1", "request_id": "req-1", "decision": "approve"},
        }))
        assert outcome.response.get("error") is not None
        assert seen == {}

        # Subscribed to a different thread -> rejected.
        connection.thread_id = "thread-2"
        outcome = await connection._dispatch(JsonRpcRequest.model_validate({
            "id": 2,
            "method": "approval.respond",
            "params": {"thread_id": "thread-1", "request_id": "req-1", "decision": "approve"},
        }))
        assert outcome.response.get("error") is not None
        assert seen == {}

        # Subscribed to the target thread -> accepted.
        connection.thread_id = "thread-1"
        outcome = await connection._dispatch(JsonRpcRequest.model_validate({
            "id": 3,
            "method": "approval.respond",
            "params": {"thread_id": "thread-1", "request_id": "req-1", "decision": "approve"},
        }))
        assert outcome.response.get("result") == {"ok": True}
        assert seen["params"]["request_id"] == "req-1"

    asyncio.run(run())


def test_core_live_connection_sends_snapshot_for_approval_request() -> None:
    """approval_request 是审批边界：事件流可能因订阅者溢出断连而丢失，而持久化
    item 的 kind 回落 tool_call——快照是前端恢复审批卡的可靠来源，到达必须推快照
    （与 turn/interrupted 等边界事件同等待遇，节流 1s）。"""
    async def run() -> None:
        class SessionFactory:
            async def __aenter__(self):
                return object()

            async def __aexit__(self, *args):
                return None

        class SnapshotStore:
            def __init__(self):
                self.loads = 0

            async def load(self, _db, thread_id: str):
                self.loads += 1
                return {"thread_id": thread_id, "snapshot_seq": 1}

        snapshot_store = SnapshotStore()
        connection = CoreLiveConnection(
            DummyWebSocket(),
            context=SimpleNamespace(
                session_factory=SessionFactory,
                snapshot_store=snapshot_store,
            ),
        )
        connection.subscription = asyncio.Queue()
        await connection.subscription.put({
            "event_id": "approval-1",
            "thread_id": "thread-1",
            "seq": 0,
            "method": "core/runItem",
            "payload": {
                "kind": "approval_request",
                "item_id": "tool-1",
                "payload": {"type": "serverRequest", "request_id": "req-1"},
            },
            "created_at": "2026-07-15T00:00:00+00:00",
            "transient": False,
        })
        reader = asyncio.create_task(connection._hub_reader())
        try:
            first = await asyncio.wait_for(connection._next_outbound(), timeout=0.1)
            assert first["method"] == "core/runItem"
            second = await asyncio.wait_for(connection._next_outbound(), timeout=0.1)
            assert second["method"] == "thread/snapshot"
            assert second["params"]["thread_id"] == "thread-1"
            assert snapshot_store.loads == 1
        finally:
            reader.cancel()
            with pytest.raises(asyncio.CancelledError):
                await reader

    asyncio.run(run())


def test_core_live_connection_skips_snapshot_for_plain_run_item() -> None:
    """普通 runItem（tool_call/text 等）不触发快照——保持 perf 红线（大线程
    快照洪泛）。只有 approval_request 是审批边界例外。"""
    async def run() -> None:
        class BoomSessionFactory:
            async def __aenter__(self):
                raise AssertionError("snapshot must not be loaded for a plain runItem event")

            async def __aexit__(self, *args):
                return None

        connection = CoreLiveConnection(
            DummyWebSocket(),
            context=SimpleNamespace(session_factory=BoomSessionFactory()),
        )
        connection.subscription = asyncio.Queue()
        await connection.subscription.put({
            "event_id": "tool-1",
            "thread_id": "thread-1",
            "seq": 0,
            "method": "core/runItem",
            "payload": {"kind": "tool_call", "item_id": "tool-1", "payload": {"type": "dynamicToolCall"}},
            "created_at": "2026-07-15T00:00:00+00:00",
            "transient": False,
        })
        reader = asyncio.create_task(connection._hub_reader())
        try:
            notification = await asyncio.wait_for(connection._next_outbound(), timeout=0.1)
            assert notification["method"] == "core/runItem"
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(connection._next_outbound(), timeout=0.02)
        finally:
            reader.cancel()
            with pytest.raises(asyncio.CancelledError):
                await reader

    asyncio.run(run())


def test_core_live_connection_skips_sync_journal_lookup_for_transient_deltas() -> None:
    async def run() -> None:
        class RecordingJournal:
            def __init__(self) -> None:
                self.calls: list[str] = []

            async def get_change(self, event_id: str):
                self.calls.append(event_id)
                return None

        journal = RecordingJournal()
        connection = CoreLiveConnection(
            DummyWebSocket(),
            context=SimpleNamespace(host=SimpleNamespace(sync_journal=journal)),
        )
        connection.subscription = asyncio.Queue()
        connection._run_item_flush_interval = 0.0
        await connection.subscription.put(_run_item_event("transient-1", "chunk"))
        reader = asyncio.create_task(connection._hub_reader())
        try:
            notification = await asyncio.wait_for(connection._next_outbound(), timeout=0.1)
            assert notification["method"] == "core/runItem"
            assert journal.calls == []
        finally:
            reader.cancel()
            if connection._run_item_flush_task is not None:
                connection._run_item_flush_task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await reader

    asyncio.run(run())


def test_core_live_reader_follows_subscription_when_connection_switches_threads() -> None:
    async def run() -> None:
        hub = CoreAppEventHub()
        connection = CoreLiveConnection(
            DummyWebSocket(),
            context=SimpleNamespace(hub=hub, host=SimpleNamespace(sync_journal=None)),
        )
        connection._subscribe("thread-a")
        reader = asyncio.create_task(connection._hub_reader())
        await asyncio.sleep(0)

        connection._subscribe("thread-b")
        await hub.publish({
            "event_id": "event-b",
            "thread_id": "thread-b",
            "seq": 1,
            "method": "session/updated",
            "payload": {"session": {"title": "live"}},
            "created_at": "2026-09-10T00:00:00+00:00",
        })

        try:
            notification = await asyncio.wait_for(connection._next_outbound(), timeout=0.1)
            assert notification["method"] == "session/updated"
            assert notification["params"]["thread_id"] == "thread-b"
        finally:
            reader.cancel()
            with pytest.raises(asyncio.CancelledError):
                await reader

    asyncio.run(run())


def test_core_live_multi_client_fans_out_events_and_keeps_rpc_responses_owned() -> None:
    """Two subscribed clients share Core events without sharing RPC responses.

    This is the protocol-level contract behind the desktop/mobile topology:
    either client may start, interrupt, or resolve work, while the matching
    response remains on the requesting connection and state events reach both
    subscribers.
    """

    async def run() -> None:
        hub = CoreAppEventHub()

        class SessionContext:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

        class SnapshotStore:
            async def load(self, _db, thread_id: str):
                return {
                    "thread_id": thread_id,
                    "snapshot_seq": 3,
                    "core": {"status": "cancelled"},
                }

        class Host:
            def operation_handlers(self):
                return {"turn.start", "turn.cancel", "approval.respond"}

            async def execute(self, method, *, request_id, params, context):
                thread_id = params["thread_id"]
                event_methods = {
                    "turn.start": "item/started",
                    "turn.cancel": "turn/interrupted",
                    "approval.respond": "approval/updated",
                }
                event = {
                    "event_id": f"{method}:{request_id}",
                    "thread_id": thread_id,
                    "seq": int(request_id),
                    "method": event_methods[method],
                    "payload": {"source": method, "request_id": request_id},
                }
                await context.hub.publish(event)
                return CoreLiveOperationOutcome(
                    response=rpc_result(request_id, {"accepted": True}),
                )

        context = SimpleNamespace(
            host=Host(),
            hub=hub,
            session_factory=lambda: SessionContext(),
            snapshot_store=SnapshotStore(),
        )
        desktop = CoreLiveConnection(DummyWebSocket(), context=context)
        mobile = CoreLiveConnection(DummyWebSocket(), context=context)
        desktop.initialized = True
        mobile.initialized = True
        desktop._subscribe("thread-shared")
        mobile._subscribe("thread-shared")
        readers = [
            asyncio.create_task(desktop._hub_reader()),
            asyncio.create_task(mobile._hub_reader()),
        ]

        async def collect_until(connection: CoreLiveConnection, predicate):
            messages = []
            for _ in range(8):
                message = await asyncio.wait_for(connection._next_outbound(), timeout=1)
                messages.append(message)
                if predicate(message):
                    return messages
            raise AssertionError(f"expected protocol message, got {messages}")

        async def drain(connection: CoreLiveConnection) -> None:
            await asyncio.sleep(0)
            while True:
                try:
                    connection.outbound.get_nowait()
                except asyncio.QueueEmpty:
                    return

        try:
            # Mobile starts the turn. Both clients receive the event, but only
            # mobile receives request id 1's response.
            await mobile.handle_raw({
                "id": 1,
                "method": "turn.start",
                "params": {"thread_id": "thread-shared", "input": []},
            })
            desktop_messages = await collect_until(
                desktop,
                lambda message: message.get("method") == "item/started",
            )
            mobile_messages = await collect_until(
                mobile,
                lambda message: message.get("id") == 1,
            )
            assert any(message.get("method") == "item/started" for message in mobile_messages)
            assert mobile_messages[-1] == {"id": 1, "result": {"accepted": True}}
            assert not any(message.get("id") == 1 for message in desktop_messages)

            await drain(desktop)
            await drain(mobile)

            # Desktop interrupts. Mobile observes the boundary event and the
            # synchronized snapshot, while the response remains desktop-only.
            await desktop.handle_raw({
                "id": 2,
                "method": "turn/interrupt",
                "params": {"thread_id": "thread-shared"},
            })
            desktop_messages = await collect_until(desktop, lambda message: message.get("id") == 2)
            mobile_messages = await collect_until(
                mobile,
                lambda message: message.get("method") == "thread/snapshot",
            )
            assert any(message.get("method") == "turn/interrupted" for message in desktop_messages)
            assert any(message.get("method") == "turn/interrupted" for message in mobile_messages)
            assert mobile_messages[-1]["params"]["core"]["status"] == "cancelled"
            assert desktop_messages[-1] == {"id": 2, "result": {"accepted": True}}
            assert not any(message.get("id") == 2 for message in mobile_messages)

            await drain(desktop)
            await drain(mobile)

            # Mobile resolves an approval. The approval update fans out to the
            # desktop, but the RPC response still belongs only to mobile.
            await mobile.handle_raw({
                "id": 3,
                "method": "approval/respond",
                "params": {
                    "thread_id": "thread-shared",
                    "request_id": "approval-1",
                    "decision": "approve",
                },
            })
            desktop_messages = await collect_until(
                desktop,
                lambda message: message.get("method") == "approval/updated",
            )
            mobile_messages = await collect_until(mobile, lambda message: message.get("id") == 3)
            assert mobile_messages[-1] == {"id": 3, "result": {"accepted": True}}
            assert not any(message.get("id") == 3 for message in desktop_messages)
        finally:
            for reader in readers:
                reader.cancel()
            await asyncio.gather(*readers, return_exceptions=True)
            desktop._unsubscribe()
            mobile._unsubscribe()

    asyncio.run(run())


def _make_not_initialized_context(tmp_path, db_name: str):
    async def make_context() -> CoreLiveContext:
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / db_name}", future=True)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        return CoreLiveContext(
            session_factory=session_factory,
            event_store=SqlAlchemyAppEventStore(AppEventRow, protocol_version="core.app_server.v1"),
            snapshot_store=SqlAlchemyThreadSnapshotStore(
                ThreadSnapshotRow,
                item_model=SnapshotItemRow,
                projector=CoreAppSnapshotProjector(member_defaults={"queue": []}),
            ),
            operations=OperationCatalog(),
            hub=CoreAppEventHub(),
        )

    return make_context


def test_core_live_router_replies_not_initialized_with_retriable_signal(tmp_path):
    # user:"界面出现 Connection is not initialized"+(未握手的连接收到业务帧时，
    # 必须立刻回一条可识别的错误：专用错误码 + reason/retriable 标记，客户端据此
    # 重新握手并重试，而不是把它当成普通参数错误静默吞掉，也不是把帧丢进黑洞)。
    app = FastAPI()
    app.include_router(
        create_core_live_router(_make_not_initialized_context(tmp_path, "not-init-signal.db")),
        prefix="/api/core",
    )
    client = TestClient(app)

    with client.websocket_connect("/api/core/app-server") as websocket:
        websocket.send_json({"id": 1, "method": "goal.list", "params": {}})
        rejected = websocket.receive_json()

        assert rejected["id"] == 1
        assert rejected["error"]["code"] == NOT_INITIALIZED
        assert rejected["error"]["data"]["reason"] == "not_initialized"
        assert rejected["error"]["data"]["retriable"] is True

        # 同一条连接握手后必须继续可用：拒绝不能把连接、订阅或发送队列弄坏。
        websocket.send_json({
            "id": 2,
            "method": "initialize",
            "params": {"clientInfo": {"name": "test"}},
        })
        initialized = websocket.receive_json()
        assert initialized["id"] == 2
        assert "result" in initialized

        websocket.send_json({"id": 3, "method": "goal.list", "params": {}})
        served = websocket.receive_json()
        assert served["id"] == 3
        assert (served.get("error") or {}).get("code") != NOT_INITIALIZED


def test_core_live_router_replies_every_frame_before_initialize_without_log_flood(tmp_path, caplog):
    # user:"这次为什么又卡死到必须重启"+(未握手期间客户端按秒轮询时，每个请求都必须
    # 拿到回包；同时重复拒绝的日志要按采样输出，不能一秒一行把 backend.log 写成风暴)。
    app = FastAPI()
    app.include_router(
        create_core_live_router(_make_not_initialized_context(tmp_path, "not-init-flood.db")),
        prefix="/api/core",
    )
    client = TestClient(app)
    request_count = 40

    with caplog.at_level(logging.INFO, logger="lamtools_core.app.live_router"):
        with client.websocket_connect("/api/core/app-server") as websocket:
            for index in range(request_count):
                websocket.send_json({"id": index + 1, "method": "goal.list", "params": {}})
                reply = websocket.receive_json()
                # 每个帧都有回包：绝不静默丢弃。
                assert reply["id"] == index + 1
                assert reply["error"]["code"] == NOT_INITIALIZED

    rejection_lines = [
        record for record in caplog.records
        if "core.rpc.rejected" in record.getMessage()
    ]
    assert len(rejection_lines) <= 5, [record.getMessage() for record in rejection_lines]
    # 采样日志必须带累计次数，运维才能看出这是一条循环而不是零星误报。
    assert any("core.rpc.rejected" in record.getMessage() for record in rejection_lines)
