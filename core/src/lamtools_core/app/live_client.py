from __future__ import annotations

import asyncio
import inspect
import json
import logging
from collections import OrderedDict
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from .live_protocol import THREAD_GAP_METHOD


WebSocketConnect = Callable[[str], Awaitable[Any]]

logger = logging.getLogger(__name__)

# The app-server delivers a snapshot page as one WebSocket text message, and a
# page is delimited by complete turns — on a long thread one page can be tens of
# MB.  aiohttp's default single-message cap (4 MiB) aborted the CLI turn on
# exactly that (it closes 1009 while receiving), so the built-in client raises
# the cap.  A finite ceiling is kept rather than "no limit" so one hostile frame
# cannot exhaust memory.
CLI_WEBSOCKET_MAX_MESSAGE_BYTES = 256 * 1024 * 1024
CLI_REQUEST_TIMEOUT_SECONDS = 120
CLI_EVENT_BACKLOG = 4096
CLI_EVENT_DEDUPE_SIZE = 8192


class CoreAppServerClient:
    def __init__(
        self,
        base_url: str = "http://localhost:6173",
        *,
        path: str = "/api/core/app-server",
        token: str | None = None,
        client_info: dict[str, Any] | None = None,
        websocket_connect: WebSocketConnect | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.path = path
        self.token = str(token or "").strip()
        self.client_info = client_info or {"name": "core_cli", "version": "0.1.0"}
        self.websocket_connect = websocket_connect
        self._session: Any | None = None
        self._ws: Any | None = None
        self._next_id = 1
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        # Reserve one slot for a terminal signal even with a full data backlog.
        self._events: asyncio.Queue[dict[str, Any] | RuntimeError | None] = asyncio.Queue(CLI_EVENT_BACKLOG + 1)
        self._events_finished = False
        self._seen_event_ids: OrderedDict[str, None] = OrderedDict()
        self._connecting: asyncio.Task[Any] | None = None
        self._closing = False
        self._reader: asyncio.Task[None] | None = None
        # Resync anchor for the server's ``thread/gap`` signal: the thread we are
        # attached to and the highest journal seq we have applied. A gap resumes
        # from this revision instead of waiting for the next full snapshot.
        self._thread_id: str | None = None
        self._last_seq: int = 0
        self._resync_task: asyncio.Task[None] | None = None

    async def connect(self, *, thread_id: str | None = None, last_seen_seq: int = 0) -> None:
        if self._connecting is not None or self._closing or self._ws is not None:
            raise RuntimeError("App-server client already connected or changing connection")
        self._connecting = asyncio.current_task()
        try:
            if self._events_finished:
                self._events = asyncio.Queue(CLI_EVENT_BACKLOG + 1)
                self._events_finished = False
            self._seen_event_ids.clear()
            self._thread_id, self._last_seq = thread_id, _int_value(last_seen_seq, default=0)
            ws = await self._connect_websocket()
            self._ws = ws
            self._reader = asyncio.create_task(self._read_loop(ws))
            await self.request(
                "initialize",
                {
                    "clientInfo": dict(self.client_info),
                    "threadId": thread_id,
                    "lastSeenSeq": last_seen_seq,
                },
            )
            await self.request("initialized", {})
            if thread_id:
                await self._resume_thread(thread_id=thread_id, last_seen_seq=last_seen_seq)
        except BaseException:
            await self.close()
            raise
        finally:
            self._connecting = None

    async def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        result = await self._request_result(method, params)
        command_result = result.get("result")
        return command_result if isinstance(command_result, dict) else result

    async def _request_result(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        ws = self._ws
        if ws is None:
            raise RuntimeError("App-server client is not connected")
        request_id = self._next_id
        self._next_id += 1
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        try:
            async with asyncio.timeout(CLI_REQUEST_TIMEOUT_SECONDS):
                await ws.send_json({"id": request_id, "method": method, "params": params or {}})
                response = await future
        except TimeoutError as exc:
            # A dispatched write may already have executed; never resubmit it.
            raise RuntimeError(f"App-server request timed out; result unknown: {method}") from exc
        finally:
            self._pending.pop(request_id, None)
            if not future.done():
                future.cancel()
            elif not future.cancelled():
                future.exception()
        if "error" in response:
            error = response["error"]
            message = error.get("message") if isinstance(error, dict) else str(error)
            raise RuntimeError(str(message or "app-server request failed"))
        result = response.get("result")
        return result if isinstance(result, dict) else {}

    async def start_turn(
        self,
        *,
        thread_id: str,
        input_items: list[dict[str, Any]],
        work_root: str = "",
        mode: str = "",
        model_id: str | None = None,
        reasoning_level: str | None = None,
        thinking_enabled: bool | None = None,
        thinking_budget: int | None = None,
        reasoning_effort: str | None = None,
        shallow_thinking_enabled: bool | None = None,
        context_window_tokens: int | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        compact_trigger_tokens: int | None = None,
        compact_limit_tokens: int | None = None,
        approval_policy: str | None = None,
        permission_preset: str | None = None,
        allow_access_outside_workdir: bool | None = None,
        client_message_id: str | None = None,
        goal_id: str | None = None,
    ) -> dict[str, Any]:
        import uuid

        params: dict[str, Any] = {
            "thread_id": thread_id,
            "client_message_id": client_message_id or str(uuid.uuid4()),
            "input": input_items,
            "work_root": work_root,
            "mode": mode,
        }
        if goal_id:
            params["goal_id"] = goal_id
        if model_id:
            params["model_id"] = model_id
        if reasoning_level is not None:
            params["reasoning_level"] = reasoning_level
        if thinking_enabled is not None:
            params["thinking_enabled"] = thinking_enabled
        if thinking_budget is not None:
            params["thinking_budget"] = thinking_budget
        if reasoning_effort is not None:
            params["reasoning_effort"] = reasoning_effort
        if shallow_thinking_enabled is not None:
            params["shallow_thinking_enabled"] = shallow_thinking_enabled
        if context_window_tokens is not None:
            params["context_window_tokens"] = context_window_tokens
        if max_tokens is not None:
            params["max_tokens"] = max_tokens
        if temperature is not None:
            params["temperature"] = temperature
        if compact_trigger_tokens is not None:
            params["compact_trigger_tokens"] = compact_trigger_tokens
        if compact_limit_tokens is not None:
            params["compact_limit_tokens"] = compact_limit_tokens
        if approval_policy:
            params["approval_policy"] = approval_policy
        if permission_preset:
            params["permission_preset"] = permission_preset
        if allow_access_outside_workdir is not None:
            params["allow_access_outside_workdir"] = allow_access_outside_workdir
        response = await self.request("turn.start", params)
        for event in response.get("events") or []:
            await self.put_app_server_event(event)
        return response

    async def steer_turn(self, *, thread_id: str, turn_id: str, input_items: list[dict[str, Any]]) -> dict[str, Any]:
        import uuid

        response = await self.request(
            "turn/steer",
            {
                "thread_id": thread_id,
                "turn_id": turn_id,
                "client_message_id": str(uuid.uuid4()),
                "input": input_items,
            },
        )
        for event in response.get("events") or []:
            await self.put_app_server_event(event)
        return response

    async def guide_queue_input(
        self,
        *,
        thread_id: str,
        turn_id: str,
        queue_item_id: str,
        text: str | None = None,
    ) -> dict[str, Any]:
        response = await self.request(
            "queue/guide",
            {
                "thread_id": thread_id,
                "turn_id": turn_id,
                "queue_item_id": queue_item_id,
                "client_message_id": f"queue-guide:{queue_item_id}",
                **({"text": text.strip()} if text and text.strip() else {}),
            },
        )
        for event in response.get("events") or []:
            await self.put_app_server_event(event)
        return {
            "applied": response.get("applied") is True,
            "reason": str(response.get("reason") or ""),
        }

    async def create_queue_input(
        self,
        *,
        thread_id: str,
        input_items: list[dict[str, Any]],
        queue_item_id: str | None = None,
        client_message_id: str | None = None,
        mode: str = "next_turn",
        permission_preset: str | None = None,
        approval_policy: str | None = None,
        allow_access_outside_workdir: bool | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "thread_id": thread_id,
            "input": input_items,
            "mode": mode,
        }
        if queue_item_id:
            params["queue_item_id"] = queue_item_id
        if client_message_id:
            params["client_message_id"] = client_message_id
        if permission_preset:
            params["permission_preset"] = permission_preset
        if approval_policy:
            params["approval_policy"] = approval_policy
        if allow_access_outside_workdir is not None:
            params["allow_access_outside_workdir"] = allow_access_outside_workdir
        return await self._request_with_events("queue/create", params)

    async def update_queue_input(
        self,
        *,
        thread_id: str,
        queue_item_id: str,
        text: str,
    ) -> dict[str, Any]:
        return await self._request_with_events(
            "queue/update",
            {"thread_id": thread_id, "queue_item_id": queue_item_id, "text": text},
        )

    async def delete_queue_input(self, *, thread_id: str, queue_item_id: str) -> dict[str, Any]:
        return await self._request_with_events(
            "queue/delete",
            {"thread_id": thread_id, "queue_item_id": queue_item_id},
        )

    async def reorder_queue_inputs(
        self,
        *,
        thread_id: str,
        order: list[str],
        client_message_id: str | None = None,
    ) -> dict[str, Any]:
        """拖拽重排：order 是排队条目的完整 id 顺序（GUI 与 CLI 同一条 RPC）。"""
        import uuid

        return await self._request_with_events(
            "queue/reorder",
            {
                "thread_id": thread_id,
                "order": order,
                "client_message_id": client_message_id or str(uuid.uuid4()),
            },
        )

    async def respond_approval(self, *, thread_id: str, request_id: str, decision: str, guidance: str = "") -> dict[str, Any]:
        response = await self.request(
            "approval.respond",
            {
                # thread_id is required: the backend only answers approvals
                # for the subscribed thread (audit 03 S1).
                "thread_id": thread_id,
                "request_id": request_id,
                "decision": decision,
                "guidance": guidance,
            },
        )
        event = response.get("event")
        if isinstance(event, dict):
            await self.put_app_server_event(event)
        return response

    async def resume_turn(self, *, thread_id: str, turn_id: str = "") -> dict[str, Any]:
        return await self.request("turn.resume", {"thread_id": thread_id, "turn_id": turn_id})

    async def pause_turn(self, *, thread_id: str, turn_id: str = "") -> dict[str, Any]:
        return await self.request(
            "turn.pause",
            {"thread_id": thread_id, "turn_id": turn_id, "include_snapshot": False},
        )

    async def terminate_turn(self, *, thread_id: str, turn_id: str = "") -> dict[str, Any]:
        return await self.request(
            "turn.terminate",
            {"thread_id": thread_id, "turn_id": turn_id, "include_snapshot": False},
        )

    async def cancel_turn(self, *, thread_id: str, turn_id: str = "") -> dict[str, Any]:
        return await self.request(
            "turn.cancel",
            {"thread_id": thread_id, "turn_id": turn_id, "include_snapshot": False},
        )

    async def read_thread(self, *, thread_id: str) -> dict[str, Any]:
        return await self.request("thread.read", {"thread_id": thread_id})

    async def execute_command(
        self,
        *,
        thread_id: str,
        command: str,
        work_root: str = "",
        arguments: str = "",
        client_command_id: str = "",
    ) -> dict[str, Any]:
        response = await self._request_result(
            "command.execute",
            {
                "thread_id": thread_id,
                "command": command,
                "arguments": arguments,
                "work_root": work_root,
                "include_snapshot": False,
                **({"client_command_id": client_command_id} if client_command_id else {}),
            },
        )
        for event in response.get("events") or []:
            if isinstance(event, dict):
                await self.put_app_server_event(event)
        result = response.get("result")
        return result if isinstance(result, dict) else {}

    async def _request_with_events(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        response = await self.request(method, params)
        for event in response.get("events") or []:
            await self.put_app_server_event(event)
        return response

    async def events(self) -> AsyncIterator[dict[str, Any]]:
        events = self._events
        while True:
            event = await events.get()
            if not isinstance(event, dict):
                # Keep the terminal condition visible to another iterator.
                events.put_nowait(event)
                if event is not None:
                    raise event
                break
            yield event

    def _finish_connection(self, ws: Any, event_error: RuntimeError | None = None) -> None:
        if ws is not self._ws or self._events_finished:
            return
        self._ws = None
        pending, self._pending = self._pending, {}
        for future in pending.values():
            if not future.done():
                future.set_exception(RuntimeError("App-server connection closed; result unknown"))
        self._events_finished = True
        self._events.put_nowait(event_error)
        resync, self._resync_task = self._resync_task, None
        if resync is not None and resync is not asyncio.current_task():
            resync.cancel()

    async def close(self) -> None:
        if self._closing:
            return
        self._closing = True
        ws = self._ws
        reader, self._reader = self._reader, None
        session, self._session = self._session, None
        connecting = self._connecting
        current = asyncio.current_task()
        try:
            self._finish_connection(ws)
            if connecting is not None and connecting is not current:
                connecting.cancel()
            if reader is not None and reader is not current:
                reader.cancel()
                await asyncio.gather(reader, return_exceptions=True)
            if ws is not None and not bool(getattr(ws, "closed", False)):
                try:
                    async with asyncio.timeout(10):
                        await ws.close()
                except Exception:
                    logger.warning("Failed to close app-server websocket", exc_info=True)
        finally:
            try:
                if session is not None and not bool(getattr(session, "closed", False)):
                    await session.close()
            except Exception:
                logger.warning("Failed to close app-server HTTP session", exc_info=True)
            finally:
                self._closing = False

    async def __aenter__(self) -> "CoreAppServerClient":
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.close()

    async def put_app_server_event(self, event: dict[str, Any]) -> None:
        key = app_server_event_dedupe_key(event)
        if key and key in self._seen_event_ids:
            return
        if self._events_finished:
            return
        if self._events.qsize() >= CLI_EVENT_BACKLOG:
            error = RuntimeError("App-server event consumer fell behind; reconnect to resume from the last processed event")
            ws = self._ws
            self._finish_connection(ws, error)
            if ws is not None:
                try:
                    async with asyncio.timeout(10):
                        await ws.close()
                except Exception:
                    logger.warning("Failed to close overloaded app-server websocket", exc_info=True)
            raise error
        if key:
            self._seen_event_ids[key] = None
            if len(self._seen_event_ids) > CLI_EVENT_DEDUPE_SIZE:
                self._seen_event_ids.popitem(last=False)
        seq = event.get("seq")
        if seq is not None:
            try:
                self._last_seq = max(self._last_seq, int(seq))
            except (TypeError, ValueError):
                pass
        self._events.put_nowait(app_server_event(event))

    def _schedule_resync(self) -> None:
        """React to a server ``thread/gap`` by resuming from our own revision."""
        if not self._thread_id:
            return
        if self._resync_task is not None and not self._resync_task.done():
            return
        self._resync_task = asyncio.create_task(self._resync_thread())

    async def _resync_thread(self) -> None:
        thread_id = self._thread_id
        if not thread_id:
            return
        try:
            await self._resume_thread(thread_id=thread_id, last_seen_seq=self._last_seq)
        except Exception:
            logger.warning("app-server gap resync failed", exc_info=True)

    async def _connect_websocket(self) -> Any:
        url = self._websocket_url()
        if self.websocket_connect is not None:
            if self.token and _accepts_headers(self.websocket_connect):
                return await self.websocket_connect(url, headers={"Authorization": f"Bearer {self.token}"})
            return await self.websocket_connect(url)
        import aiohttp

        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, connect=10))
        return await self._session.ws_connect(
            url,
            headers=self._headers() or None,
            max_msg_size=CLI_WEBSOCKET_MAX_MESSAGE_BYTES,
        )

    async def _resume_thread(self, *, thread_id: str, last_seen_seq: int) -> None:
        after_seq = last_seen_seq
        while True:
            # Replay-style consumer: this client rebuilds state purely from the
            # ordered event journal (the snapshot is not surfaced to callers),
            # so it must opt back into the full journal despite the snapshot.
            response = await self.request(
                "thread/resume",
                {"thread_id": thread_id, "last_seen_seq": after_seq, "full_journal": True},
            )
            events = [event for event in response.get("events") or [] if isinstance(event, dict)]
            for event in events:
                await self.put_app_server_event(event)
            event_seq = max((int(event.get("seq") or 0) for event in events), default=after_seq)
            next_after_seq = _int_value(response.get("next_after_seq"), default=event_seq)
            snapshot = response.get("snapshot")
            snapshot_seq = _int_value(snapshot.get("snapshot_seq") if isinstance(snapshot, dict) else None, default=event_seq)
            has_more = response.get("has_more") is True
            if not has_more and snapshot_seq <= event_seq:
                return
            if next_after_seq <= after_seq:
                return
            after_seq = next_after_seq

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    async def _read_loop(self, ws: Any) -> None:
        try:
            async for message in ws:
                if self._ws is not ws:
                    return
                raw = self._message_payload(message)
                if raw is None:
                    break
                if isinstance(raw.get("id"), int):
                    future = self._pending.pop(raw["id"], None)
                    if future and not future.done():
                        future.set_result(raw)
                    continue
                if raw.get("method") and isinstance(raw.get("params"), dict):
                    if raw["method"] == THREAD_GAP_METHOD:
                        self._schedule_resync()
                        continue
                    await self.put_app_server_event(raw["params"])
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("App-server websocket reader ended", exc_info=True)
            self._finish_connection(ws, RuntimeError("App-server event connection ended unexpectedly"))
        finally:
            self._finish_connection(ws)
            if not bool(getattr(ws, "closed", False)):
                try:
                    async with asyncio.timeout(10):
                        await ws.close()
                except Exception:
                    logger.warning("Failed to close app-server websocket", exc_info=True)

    def _message_payload(self, message: Any) -> dict[str, Any] | None:
        if isinstance(message, dict):
            return message
        data = getattr(message, "data", None)
        if isinstance(data, str):
            decoded = json.loads(data)
            return decoded if isinstance(decoded, dict) else None
        return None

    def _websocket_url(self) -> str:
        return self.base_url.replace("http://", "ws://").replace("https://", "wss://") + self.path


def app_server_event(event: dict[str, Any]) -> dict[str, Any]:
    return {"event": "app_server_event", "data": event}


def app_server_event_dedupe_key(event: dict[str, Any]) -> str:
    event_id = str(event.get("event_id") or "").strip()
    if event_id:
        return f"event:{event_id}"
    thread_id = str(event.get("thread_id") or "").strip()
    seq = event.get("seq")
    if thread_id and seq is not None:
        return f"seq:{thread_id}:{seq}"
    return ""


def _accepts_headers(connect: WebSocketConnect) -> bool:
    try:
        signature = inspect.signature(connect)
    except (TypeError, ValueError):
        return False
    return "headers" in signature.parameters or any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD
        for parameter in signature.parameters.values()
    )


def _int_value(value: Any, *, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


__all__ = ["CoreAppServerClient", "app_server_event", "app_server_event_dedupe_key"]
