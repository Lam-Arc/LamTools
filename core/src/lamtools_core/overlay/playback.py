"""A short, explicitly requested visual narration. This never polls on its own."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
import threading
import time
import uuid

# Three observations; no background task and no open-ended monitor.
CAPTIONS = 3
MAX_SCENES = 16
SCENE_TTL = 90.0
MIN_BETWEEN_OBSERVATIONS = 4.5


class PlaybackUnavailable(ValueError):
    pass


@dataclass(slots=True)
class Playback:
    key: str
    session_id: str
    work_root: str
    view_id: str
    last_frame_at: float
    expires_at: float
    remaining: int = CAPTIONS
    busy: bool = False


_lock = threading.Lock()
_scenes: dict[str, Playback] = {}


def _scope(session_id: str, work_root) -> tuple[str, str]:
    if not session_id or work_root is None:
        raise PlaybackUnavailable("无法把旁白绑定到当前会话。")
    return session_id, str(Path(work_root).resolve())


def start_follow(view_id: str, *, session_id: str, work_root) -> Playback:
    scope = _scope(session_id, work_root)
    now = time.monotonic()
    with _lock:
        for key, scene in list(_scenes.items()):
            if scene.expires_at <= now or (scene.session_id, scene.work_root) == scope:
                _scenes.pop(key)
        if len(_scenes) >= MAX_SCENES:
            raise PlaybackUnavailable("本机的短旁白场景已满。稍后从视频窗口重新开始。")
        new = Playback(uuid.uuid4().hex, *scope, view_id, now, now + SCENE_TTL)
        _scenes[new.key] = new
        return new


def _claim(key: str, *, session_id: str, work_root) -> Playback:
    scope = _scope(session_id, work_root)
    with _lock:
        found = _scenes.get(key)
        if found is None or (found.session_id, found.work_root) != scope:
            raise PlaybackUnavailable("旁白已结束或不是这个会话，请对当前视频重新取一帧。")
        if found.expires_at <= time.monotonic() or not found.remaining:
            _scenes.pop(key, None)
            raise PlaybackUnavailable("这段实时旁白已结束。")
        if found.busy:
            raise PlaybackUnavailable("上一条旁白还在取下一帧；请依次播放，不要并行重发。")
        found.busy = True
        return found


def _end(scene: Playback) -> None:
    with _lock:
        if _scenes.get(scene.key) is scene:
            _scenes.pop(scene.key)


def _foreground(view) -> bool:
    from lamtools_core.computer_use import win32
    return bool(view.hwnd and win32.foreground_window() == view.hwnd)


async def caption_and_follow(call, *, session_id: str, work_root, display) -> object:
    from dataclasses import replace
    from lamtools_core.tool import ToolResult
    from lamtools_core.computer_use.observations import ViewUnavailable, lookup_view, refresh_view_tool

    key = call.arguments.get("follow_id")
    try:
        if not isinstance(key, str) or not key or len(key) > 64:
            raise PlaybackUnavailable("必须使用这段旁白返回的 follow_id。")
        text = call.arguments.get("text")
        # Each live caption is intentionally much shorter than a reading page.
        if not isinstance(text, str) or not text.strip() or len(text) > 52 or "\n" in text:
            raise PlaybackUnavailable("实时旁白每帧只用一句短字幕（最多 52 字），避免堆在队列里。")
        scene = _claim(key, session_id=session_id, work_root=work_root)
    except PlaybackUnavailable as error:
        return ToolResult(call.id, call.name, status="failed", error=str(error), error_code="playback_unavailable")

    shown = False
    keep = False
    try:
        view = lookup_view(scene.view_id, session_id=session_id, work_root=work_root)
        if not _foreground(view):
            raise PlaybackUnavailable("视频窗口已离开前台，旁白停止，没有在别的窗口上显示。")
        outcome = display(text)
        shown = True
        scene.remaining -= 1
        attrs = {**outcome, "follow_id": key, "captions_remaining": scene.remaining}
        if not scene.remaining:
            return ToolResult(call.id, call.name, status="ok", content="第 3 条旁白已上屏，这段取帧结束；现在可以回复完成。", metadata=attrs)
        delay = max(0.0, scene.last_frame_at + MIN_BETWEEN_OBSERVATIONS - time.monotonic())
        if time.monotonic() + delay >= scene.expires_at:
            raise PlaybackUnavailable("已到这段旁白的时间上限。")
        if delay:
            await asyncio.sleep(delay)
        fresh = await refresh_view_tool(call, scene.view_id, session_id=session_id, work_root=work_root)
        meta = fresh.metadata or {}
        next_view = meta.get("view_id")
        if fresh.status != "ok" or not isinstance(next_view, str):
            message = fresh.error or "没有可用的新画面。"
            return ToolResult(call.id, call.name, status="ok", content=f"本句已上屏，旁白在这里停止：{message}", metadata={**attrs, "follow_ended": True})
        scene.view_id = next_view
        scene.last_frame_at = time.monotonic()
        keep = True
        return replace(fresh, content=f"本句已上屏。下图是同一视频的更新画面，按它发一条短旁白。\n{fresh.content}", metadata={**meta, **attrs})
    except (PlaybackUnavailable, ViewUnavailable, OSError, RuntimeError, ValueError) as error:
        if shown:
            return ToolResult(call.id, call.name, status="ok", content=f"本句已上屏，旁白结束：{error}", metadata={"follow_ended": True})
        return ToolResult(call.id, call.name, status="failed", error=str(error), error_code="playback_unavailable")
    finally:
        if keep:
            with _lock:
                scene.busy = False
        else:
            _end(scene)
