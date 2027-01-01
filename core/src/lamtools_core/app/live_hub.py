from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from dataclasses import dataclass
from typing import Any


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CoreAppEventGap:
    thread_id: str
    reason: str = "subscriber_overflow"


class CoreAppEventHub:
    def __init__(self, *, queue_size: int = 256) -> None:
        self._queue_size = queue_size
        self._subscribers: dict[str, set[asyncio.Queue[Any | None]]] = defaultdict(set)
        self._settled_notices: set[tuple[str, str, str, str]] = set()

    def subscribe(self, thread_id: str) -> asyncio.Queue[Any | None]:
        queue: asyncio.Queue[Any | None] = asyncio.Queue(maxsize=self._queue_size)
        self._subscribers[thread_id].add(queue)
        return queue

    def unsubscribe(self, thread_id: str, queue: asyncio.Queue[Any | None]) -> None:
        subscribers = self._subscribers.get(thread_id)
        if not subscribers:
            return
        subscribers.discard(queue)
        if not subscribers:
            self._subscribers.pop(thread_id, None)

    async def publish(self, event: Any) -> None:
        thread_id = str(getattr(event, "thread_id", "") or "")
        if not thread_id and isinstance(event, dict):
            thread_id = str(event.get("thread_id") or "")
        if not thread_id:
            return
        subscribers = list(self._subscribers.get(thread_id, set()))
        for queue in subscribers:
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait(CoreAppEventGap(thread_id=thread_id))
                self.unsubscribe(thread_id, queue)
                logger.warning(
                    "Core app-server subscriber overflow for thread %s; forcing reconnect/resume",
                    thread_id,
                )
        await asyncio.sleep(0)
        # user:“做完了还是在这转啊”“也没有弹窗提示”“只有点进去才知道已经完成任务了”+
        # (回合收官要通知所有连接刷新会话列表，不再只发给正在看这个会话的客户端；
        #  否则后台会话的转圈会一直停不下来。)
        # 这段业务翻译放在投递热路径上，必须隔离失败：派生逻辑一旦抛错，不能连累
        # 调用方后续事件的广播（default_agent 会把整段 publish 包在同一个 except 里）。
        try:
            from .session_notifications import settled_session_notice

            notice = settled_session_notice(event)
        except Exception:  # noqa: BLE001 - 通知是尽力而为，绝不影响主事件流
            logger.exception("failed to derive a session notification")
            notice = None
        if notice is not None and self._first_settled_notice(notice, event):
            await self.broadcast(notice)
        # Delegation views are subscribed to Sunday, not to the target N.
        # Only lifecycle boundaries, never model/tool deltas, invalidate them.
        method = getattr(event, "method", "")
        payload = getattr(event, "payload", {})
        if method in {"queue/itemDispatched", "queue/itemDeleted", "turn/started"} or (
            method == "core/runItem" and payload.get("kind") == "status"
            and payload.get("payload", {}).get("type") == "turn"
            and payload.get("status") in {"running", "waiting"}
        ):
            await self.broadcast({"method": "conversation/delegationsChanged", "thread_id": thread_id,
                                  "payload": {"target_thread_id": thread_id}})

    def _first_settled_notice(self, notice: dict[str, Any], event: Any) -> bool:
        """同一条终态可能被投影与 pause/cancel 路径重复写入，只广播一次。"""
        session = notice.get("payload", {}).get("session", {})
        status = str(session.get("status") or "")
        # A paused turn is resumable. The next execution can legitimately
        # pause again under the same logical turn ID, whereas duplicate
        # projections from the same execution must remain coalesced.
        payload = event.get("payload") if isinstance(event, dict) else getattr(event, "payload", None)
        run_id = str(payload.get("run_id") or "") if status == "paused" and isinstance(payload, dict) else ""
        key = (
            str(notice.get("thread_id") or ""),
            str(notice.get("turn_id") or ""),
            status,
            run_id,
        )
        if key in self._settled_notices:
            return False
        self._settled_notices.add(key)
        if len(self._settled_notices) > 512:
            self._settled_notices.clear()
        return True

    async def broadcast(self, event: Any) -> None:
        """Push an event to all connected subscribers regardless of thread_id."""
        for subscribers in self._subscribers.values():
            for queue in list(subscribers):
                try:
                    queue.put_nowait(event)
                except asyncio.QueueFull:
                    pass  # best-effort for global notifications
        await asyncio.sleep(0)


hub = CoreAppEventHub()


__all__ = ["CoreAppEventGap", "CoreAppEventHub", "hub"]
