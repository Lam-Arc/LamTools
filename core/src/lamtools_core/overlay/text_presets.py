"""Two desktop text presets. Timing, lanes and rendering style are host-owned."""
from __future__ import annotations

import asyncio
from collections import OrderedDict, deque
from dataclasses import dataclass
from hashlib import sha256
from itertools import islice
import logging
import os
import re
import struct
import threading
import time
import uuid

from .canvas import MAX_SVG, parse_svg
from .view_projection import ViewProjection

_logger = logging.getLogger(__name__)

SUBTITLE_TOOL = "desktop_subtitle"
DANMAKU_TOOL = "desktop_danmaku"
CANVAS_TOOL = "desktop_canvas"
MAX_TEXT = 560
MAX_LINES = 12
MAX_LINE = 88
MAX_LAYER_BYTES = 2_500_000
PAGE_LENGTH = 54
SUBTITLE_QUEUE_PAGES = 24
SUBTITLE_QUEUE_SECONDS = 150
SUBTITLE_ENTER_SECONDS = .52
SUBTITLE_FADE_SECONDS = .23
SUBTITLE_GLYPHS_PER_SEC = 35
PLAYBACK_ID = re.compile(r"[A-Za-z0-9_-]{1,96}")
SETTLED_PLAYBACKS = 32
LISTEN_FINISH_SECONDS = 1.55
LISTEN_CANCEL_SECONDS = .24
LISTEN_IDLE_SECONDS = 4.5
LISTEN_SUBMISSION_NOTICE_SECONDS = 1.1
SUBTITLE_VOICE_LEASE_SECONDS = 4.5
LATIN_RUN = re.compile(r"[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*")
LANES = 6
TRAVEL = 7.4
INVALID = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
SENTENCE_BREAKS = "。！？；!?;"

TOOL_DEFINITIONS = (
    (SUBTITLE_TOOL, "在 Windows 桌面下方显示一段给用户看的字幕。适合简短进度、解释或提示；只传正文，工具自动分页、逐字显示和收起。无需截图、坐标、字号或动画。正常只传 text；只有该视频已显式开始有限跟播时才带回 follow_id，工具发字幕的同时取下一帧。", {
        "type": "object", "properties": {"text": {"type": "string", "minLength": 1, "maxLength": MAX_TEXT,
            "description": "字幕正文，可包含换行；不要传 HTML 或样式。"},
          "follow_id": {"type": "string", "maxLength": 64, "description": "只用于显式跟播场景，从上一个真实视频帧回执取，不要自己编；普通字幕留空。"}}, "required": ["text"], "additionalProperties": False,
    }),
    (DANMAKU_TOOL, "在 Windows 桌面上方滚动显示一组短文字。只传 lines；工具负责排车道、速度和离场。无需截图、坐标、字号或动画。", {
        "type": "object", "properties": {"lines": {"type": "array", "minItems": 1, "maxItems": MAX_LINES,
            "items": {"type": "string", "minLength": 1, "maxLength": MAX_LINE},
            "description": "每个字符串是一条弹幕。"}}, "required": ["lines"], "additionalProperties": False,
    }),
    (CANVAS_TOOL, "在 Windows 透明、鼠标穿透画布上自绘。给 svg；标注某个窗口时同时传 desktop_view 返回的 view_id，直接在这张图的像素坐标画，宿主对齐原窗口。"
     "不传 view_id 时使用 1000×600 自由画布。支持 g/path/rect/circle/ellipse/line/polyline/polygon/text 与基本填充描边。"
     "无需量屏幕、模拟鼠标、用 OCR 或写网页。绑定窗口后自动附原截图与完整标注的合成图，单次窗口标注随后只作文字收尾。"
     "需要先做其他动作时先做完，再用 finish=true 画最后一笔；还需继续其他动作则用 finish=false。不要重复截同一画面。"
     "若用户确实想在桌面上玩落块游戏，用 interactive 代替 svg：提供网格、速度与各方块形状；"
     "由本机负责按键、下落、旋转和消行，不调用鼠标工具或逐键问模型。不接受脚本或外链。",
     {"type": "object", "properties": {"svg": {"type": "string", "minLength": 1, "maxLength": MAX_SVG,
         "description": "受控 SVG 图形片段。标注用 desktop_view 返回的像素坐标；不用手填 viewBox。自由绘制示例：<circle cx='500' cy='300' r='60' fill='none' stroke='white'/> <text x='570' y='300' fill='white' font-size='22' font-weight='bold'>重点</text>"},
      "view_id": {"type": "string", "maxLength": 96, "description": "标注时填同一会话中最近一次 desktop_view 的 view_id；自由绘制留空。"},
      "finish": {"type": "boolean", "description": "仅绑定 view_id 时使用。true 表示这是本回合最后一个工具动作；false 表示完成后仍需其他工具。单独的看窗并标注可留空。"},
      "interactive": {"type": "object", "additionalProperties": False,
          "description": "定义一个桌面落块游戏，和 svg/view_id 互斥。标准俄罗斯方块用 10×20、tick_ms=650，提供 I/O/T/S/Z/J/L 七种形状（由每种相连坐标与色值组成）。",
          "properties": {
              "title": {"type": "string", "minLength": 1, "maxLength": 48},
              "cols": {"type": "integer", "minimum": 6, "maximum": 16},
              "rows": {"type": "integer", "minimum": 12, "maximum": 24},
              "tick_ms": {"type": "integer", "minimum": 120, "maximum": 1200},
              "pieces": {"type": "array", "minItems": 1, "maxItems": 12,
                  "items": {"type": "object", "additionalProperties": False,
                      "properties": {"color": {"type": "string", "pattern": "^#[0-9A-Fa-f]{6}$"},
                          "cells": {"type": "array", "minItems": 1, "maxItems": 8,
                              "description": "从零起算的连通方格。例如直条 [[0,0],[1,0],[2,0],[3,0]]。",
                              "items": {"type": "array", "minItems": 2, "maxItems": 2,
                                  "items": {"type": "integer", "minimum": 0, "maximum": 4}}}},
                      "required": ["color", "cells"]}}},
          "required": ["title", "cols", "rows", "tick_ms", "pieces"]}},
      "required": [], "additionalProperties": False}),
)


def _plain_text(value: str) -> str:
    return INVALID.sub("", value.replace("\r\n", "\n").replace("\r", "\n")).strip()


def _clean(value: object, limit: int) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"请输入 1 到 {limit} 个字符的普通文字。")
    normalized = _plain_text(value)
    if not normalized:
        raise ValueError("请输入非空文字。")
    return normalized


def subtitle_pages(text: str) -> list[str]:
    chunks = []
    for paragraph in text.splitlines():
        remaining = " ".join(paragraph.split())
        while len(remaining) > PAGE_LENGTH:
            head = remaining[:PAGE_LENGTH]
            cut = max([head.rfind(c) + 1 for c in SENTENCE_BREAKS] or [0])
            if cut < PAGE_LENGTH // 2:
                cut = head.rfind(" ")
            if cut < PAGE_LENGTH // 2:
                cut = PAGE_LENGTH
            chunks.append(remaining[:cut].strip())
            remaining = remaining[cut:].lstrip()
        if remaining:
            chunks.append(remaining)
    return chunks


def subtitle_read_seconds(text: str) -> float:
    latin = LATIN_RUN.findall(text)
    remainder = LATIN_RUN.sub("", text)
    other_letters = sum(c.isalnum() for c in remainder)
    return min(13.0, max(3.6, 2.2 + .15 * other_letters + .36 * len(latin)))


@dataclass(frozen=True)
class _SubtitlePage:
    text: str
    entrance: bool
    typing: float
    reading: float
    playback_id: str | None
    utterance_id: str | None = None
    realtime: bool = False

    @property
    def duration(self) -> float:
        return self.typing + self.reading + SUBTITLE_FADE_SECONDS


@dataclass
class _SubtitlePlayback:
    text_digest: bytes
    bound_at: float
    pages: int
    queued: bool
    ended_at: float | None = None
    voice_client: str | None = None
    speak_text: str | None = None

    def receipt(self) -> dict:
        return {"pages": self.pages, "queued": self.queued}


@dataclass
class _SubtitleListening:
    session: str
    started_at: float
    last_seen: float
    playback_id: str | None
    realtime: bool = False
    levels: tuple[float, ...] = ()
    text: str = ""
    ended_at: float | None = None
    reason: str | None = None
    submitted: tuple[tuple[int, float, str], ...] = ()
    submission_id: int = 0

    @property
    def release_at(self) -> float | None:
        if self.ended_at is None:
            return None
        return self.ended_at + (LISTEN_FINISH_SECONDS if self.reason == "completed" else LISTEN_CANCEL_SECONDS)

    def snapshot(self, now: float) -> dict:
        notices = [{"id": number, "text": text} for number, at, text in self.submitted
                   if now - at <= LISTEN_SUBMISSION_NOTICE_SECONDS]
        return {
            "session": self.session, "started_at": self.started_at, "frozen_at": self.started_at,
            "levels": self.levels, "text": self.text,
            **({"realtime": True, "submitted": notices} if self.realtime else {}),
            **({"ended_at": self.ended_at, "reason": self.reason} if self.ended_at is not None else {}),
        }


def _validate_playback_id(playback_id: str) -> None:
    if not isinstance(playback_id, str) or not PLAYBACK_ID.fullmatch(playback_id):
        raise ValueError("需要本机播放的关联编号。")


class DesktopText:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._subtitle_id = ""
        self._subtitle_start = 0.0
        self._subtitle_pages: deque[_SubtitlePage] = deque()
        self._playbacks: dict[str, _SubtitlePlayback] = {}
        self._settled: OrderedDict[str, _SubtitlePlayback] = OrderedDict()
        self._listening: _SubtitleListening | None = None
        self._settled_listens: OrderedDict[str, None] = OrderedDict()
        self._voice_client: str | None = None
        self._voice_renewed = 0.0
        self._realtime_voice_enabled = False
        self._realtime_voice_used = False
        self._realtime_voice_stopped = False
        self._realtime_voice_generation = 0
        self._realtime_replies: deque[tuple[str, str]] = deque()
        self._realtime_cue: tuple[str, str, float] | None = None
        self._realtime_caption: tuple[str, str, float] | None = None
        self._caption_revision = 0
        self._caption_watchers: set[tuple[asyncio.AbstractEventLoop, asyncio.Event]] = set()
        self._danmaku: dict | None = None
        self._canvas: dict | None = None
        self._projection: ViewProjection | None = None
        self._rendered: threading.Event | None = None
        self._layer: bytes | None = None
        self._realtime_intro: dict | None = None

    def realtime_intro(self, kind: object, session: object, locale: object = None) -> bool:
        if not isinstance(session, str) or re.fullmatch(r"[0-9a-f]{32}", session) is None:
            raise ValueError("Invalid realtime entrance session")
        if kind not in ("start", "ready", "cancel"):
            raise ValueError("Invalid realtime entrance stage")
        if kind != "cancel" and locale not in ("zh-CN", "zh-TW", "en", "ja"):
            raise ValueError("Invalid realtime entrance language")
        with self._lock:
            now = time.time()
            row = self._realtime_intro if self._realtime_intro and self._realtime_intro["expires_at"] > now else None
            if kind == "start":
                if not row or row["session"] != session:
                    self._realtime_intro = {"session": session, "locale": locale, "expires_at": now + 90}
                return True
            if not row or row["session"] != session:
                return False
            if kind == "cancel":
                self._realtime_intro = None
            elif "ready_at" not in row:
                self._realtime_intro = {**row, "locale": locale, "ready_at": now, "expires_at": now + 3.7}
            return True

    def subtitle(self, text: str, *, playback_id: str | None = None) -> dict:
        return self._enqueue_subtitle(_clean(text, MAX_TEXT), playback_id, bounded=True)

    def preview_realtime_reply(self, text: str, *, part_id: str) -> None:
        # Realtime text is independent of the ordered audio queue. Use one
        # caption identity per streamed response, and never enqueue partial audio.
        cleaned = _plain_text(text)
        if not cleaned:
            return
        caption_id = "realtime-stream-" + part_id
        with self._lock:
            old = self._realtime_caption
            at = old[2] if old is not None and old[0] == caption_id else time.time()
            self._set_realtime_caption((caption_id, cleaned, at))

    def enqueue_realtime_reply(self, text: str) -> dict:
        # user:「不截断、不丢弃、不导致实时模式退出」
        # +(完整回复立即进入同一个播报顺序；无实际播报时不启动计字字幕。)
        cleaned = _plain_text(text)
        if not cleaned:
            return {"pages": 0, "queued": False}
        with self._lock:
            # user:「下一句到了立马切」+(文字独立于语音，最新完整字幕立即替换旧字幕，不做长度或阅读时间限制。)
            self._set_realtime_caption(("realtime-text-" + uuid.uuid4().hex, cleaned, time.time()))
            if self._realtime_voice_enabled:
                self._realtime_voice_used = True
                self._realtime_replies.append(("realtime-" + uuid.uuid4().hex, cleaned))
            return {"pages": 1, "queued": False}

    def clear_realtime_caption(self) -> None:
        with self._lock:
            self._set_realtime_caption(None)

    def _set_realtime_caption(self, value: tuple[str, str, float] | None) -> None:
        # Called under the existing overlay lock. Signal the consumer at the
        # actual caption mutation, not on a timer or another model request.
        if self._realtime_caption == value:
            return
        self._realtime_caption = value
        self._caption_revision += 1
        for loop, changed in tuple(self._caption_watchers):
            if not loop.is_closed():
                loop.call_soon_threadsafe(changed.set)

    def _caption_event(self) -> dict:
        caption = self._realtime_caption
        page = None if caption is None else {
            "text": caption[1], "starts_at": caption[2], "full_at": caption[2],
            "fade_at": caption[2], "ends_at": caption[2], "entrance": False,
            "realtime_latest": True,
        }
        return {"revision": self._caption_revision, "page": page}

    async def realtime_caption_updates(self):
        loop, changed = asyncio.get_running_loop(), asyncio.Event()
        watcher = (loop, changed)
        with self._lock:
            self._caption_watchers.add(watcher)
        previous = -1
        try:
            while True:
                changed.clear()
                with self._lock:
                    event = self._caption_event()
                if event["revision"] != previous:
                    previous = event["revision"]
                    yield event
                    continue
                try:
                    await asyncio.wait_for(changed.wait(), timeout=15)
                except TimeoutError:
                    yield None  # SSE heartbeat; never clear or rewrite a caption.
        finally:
            with self._lock:
                self._caption_watchers.discard(watcher)

    def realtime_voice_stopped(self) -> bool:
        with self._lock:
            return self._realtime_voice_stopped

    def control_realtime_voice(self, action: str) -> bool:
        if action not in ("skip", "stop", "resume"):
            raise ValueError("Unknown realtime speech control")
        with self._lock:
            if action == "resume" and not self._realtime_voice_stopped:
                return False
            if action == "skip":
                if not self._realtime_voice_enabled or self._realtime_voice_stopped or not self._realtime_replies:
                    return self._skip_realtime_text_page()
                self._realtime_replies.popleft()
            else:
                self._realtime_voice_stopped = action == "stop"
            self._reset_realtime_voice()
            return True

    def _skip_realtime_text_page(self) -> bool:
        now = time.time()
        self._prune_subtitles(now)
        if (not self._subtitle_pages or self._subtitle_start > now
                or not self._subtitle_pages[0].realtime):
            return False
        self._subtitle_pages.popleft()
        self._subtitle_start = now
        return True

    def _reset_realtime_voice(self) -> None:
        self._realtime_voice_generation += 1
        self._realtime_cue = None

    def realtime_playback_event(self, client: str, generation: int, playback_id: str,
                                action: str, at_ms: int, *, text: str | None = None) -> bool:
        _validate_playback_id(client)
        _validate_playback_id(playback_id)
        if (type(generation) is not int or generation < 0 or type(at_ms) is not int or at_ms < 0
                or action not in ("cue", "completed", "detached") or (action == "cue") != isinstance(text, str)):
            raise ValueError("Invalid realtime speech event")
        with self._lock:
            now = time.time()
            self._prune_subtitles(now)
            if (client != self._voice_client or generation != self._realtime_voice_generation
                    or self._realtime_voice_stopped or not self._realtime_replies
                    or playback_id != self._realtime_replies[0][0]):
                return False
            at = min(now, at_ms / 1000)
            if action == "detached":
                # An interrupted player is not an audible completion. Clear
                # its overlay and fence late receipts, preserving all replies.
                self._reset_realtime_voice()
            elif action == "completed":
                self._realtime_replies.popleft()
                self._realtime_cue = None
                if os.environ.get("SUNDAY_REALTIME_TELEMETRY") == "1":
                    _logger.info("subtitle.playback_ended reason=completed source=ordered_realtime")
            elif self._realtime_cue is None or at >= self._realtime_cue[2]:
                self._realtime_cue = (playback_id, text, at)
            return True

    def _realtime_voice_window(self) -> dict:
        # Two entries are a look-ahead window, never an acceptance limit.
        entries = () if self._realtime_voice_stopped else islice(self._realtime_replies, 2)
        return {
            "generation": self._realtime_voice_generation,
            "stopped": self._realtime_voice_stopped,
            "items": [{"playbackId": id_, "text": text} for id_, text in entries],
        }

    def _enqueue_subtitle(self, cleaned: str, playback_id: str | None, *,
                          bounded: bool, realtime: bool = False) -> dict:
        parts = subtitle_pages(cleaned)
        if bounded and len(parts) > 14:
            raise ValueError("字幕分页太多，请缩短文字或减少换行。")
        if playback_id is not None:
            _validate_playback_id(playback_id)
        with self._lock:
            now = time.time()
            self._prune_subtitles(now)
            voice_client = self._voice_client if playback_id is None and not realtime else None
            if voice_client:
                playback_id = "caption-" + uuid.uuid4().hex
            text_digest = sha256(cleaned.encode("utf-8")).digest() if playback_id is not None else b""
            if playback_id is not None:
                prior = self._playbacks.get(playback_id) or self._settled.get(playback_id)
                if prior is not None:
                    if prior.text_digest != text_digest:
                        raise ValueError("这一播放编号已绑定另一条字幕。")
                    return prior.receipt()
            if bounded and len(self._subtitle_pages) + len(parts) > SUBTITLE_QUEUE_PAGES:
                raise ValueError("字幕队列已满，请稍后再试。")
            pages = []
            for index, part in enumerate(parts):
                entrance = index == 0
                typing = (SUBTITLE_ENTER_SECONDS if entrance else 0) + len(part) / SUBTITLE_GLYPHS_PER_SEC
                pages.append(_SubtitlePage(part, entrance, max(.24, typing), subtitle_read_seconds(part),
                                           playback_id if index == len(parts) - 1 else None, playback_id,
                                           realtime=realtime))
            queued = bool(self._subtitle_pages)
            subtitle_now = self._listening.started_at if self._listening and not self._listening.realtime else now
            if bounded:
                # Budget actual reading work. Unknown audio duration is not queued text.
                pending = iter(self._subtitle_pages)
                head = next(pending, None)
                remaining = (.85 if head is None else
                             max(0, self._subtitle_start + head.duration - subtitle_now)
                             + sum(page.duration for page in pending))
                if remaining + sum(page.duration for page in pages) > SUBTITLE_QUEUE_SECONDS:
                    raise ValueError("字幕等候时间已达上限，请稍后再试。")
            if not queued:
                self._subtitle_start = subtitle_now + .85
                self._subtitle_id = uuid.uuid4().hex
            self._subtitle_pages.extend(pages)
            binding = _SubtitlePlayback(text_digest, now, len(pages), queued, voice_client=voice_client,
                                        speak_text=cleaned if voice_client else None)
            if playback_id is not None:
                self._playbacks[playback_id] = binding
            return binding.receipt()

    # user:“TTS x Interact 对于字幕，TTS，TTS 完成后，字幕再关闭 time=max（音频，长度补偿时间）”
    # +(本机发声与文字共用一个播放编号，合成完成不等于播放完成；只有绑定尾页等实际播完)
    def subtitle_playback_ended(self, playback_id: str, reason: str, at_ms: int) -> bool:
        _validate_playback_id(playback_id)
        if reason not in ("completed", "cancelled") or type(at_ms) is not int or at_ms < 0:
            raise ValueError("需要实际播放结束或取消的时间。")
        with self._lock:
            now = time.time()
            playback = self._playbacks.get(playback_id)
            if playback is None:
                return playback_id in self._settled
            if playback.ended_at is not None:
                return True  # Duplicate terminal events must not retime the next subtitle.
            if not playback.bound_at * 1000 - 2_000 <= at_ms <= (now + 2.0) * 1000:
                raise ValueError("播放结束时间与本机字幕不匹配。")
            playback.ended_at = min(now, max(playback.bound_at, at_ms / 1000))
            elapsed_ms = round((playback.ended_at - playback.bound_at) * 1000)
        # user:合并 联调+(Record the first validated WebView terminal event for local QA.
        # Neither a synthesizer receipt nor lease expiry proves playback completed.)
        if os.environ.get("SUNDAY_REALTIME_TELEMETRY") == "1":
            _logger.info("subtitle.playback_ended reason=%s elapsed_ms=%d", reason, elapsed_ms)
        return True

    def subtitle_voice(self, client: str, enabled: bool) -> dict:
        """Tie automatic speech to one explicitly enabled, live desktop WebView."""
        if not isinstance(client, str) or not PLAYBACK_ID.fullmatch(client) or type(enabled) is not bool:
            raise ValueError("需要本机字幕朗读的关联编号和开关。")
        with self._lock:
            now = time.time()
            self._prune_subtitles(now)
            if not enabled:
                if self._voice_client == client:
                    self._realtime_voice_enabled = False
                    self._release_voice_client(now)
                return {"caption": None}
            if self._voice_client not in (None, client):
                return {"caption": None}
            self._voice_client = client
            self._realtime_voice_enabled = True
            self._voice_renewed = now
            if self._realtime_voice_used or self._realtime_voice_stopped:
                ordered = self._realtime_voice_window()
                if ordered["items"] or ordered["stopped"] or not self._subtitle_pages:
                    return {"caption": None, "realtime": ordered}
            if not self._subtitle_pages or now < self._subtitle_start:
                return {"caption": None}
            playback_id = self._subtitle_pages[0].utterance_id
            playback = self._playbacks.get(playback_id) if playback_id else None
            if not playback or playback.voice_client != client or playback.ended_at is not None:
                return {"caption": None}
            # Repeated polls may be retried after losing a response. The WebView
            # consumes each stable ID once; we do not drop an unacknowledged cue.
            return {"caption": {"playbackId": playback_id, "text": playback.speak_text}}

    def _release_voice_client(self, at: float) -> None:
        client = self._voice_client
        if client is None:
            return
        self._voice_client = None
        self._reset_realtime_voice()
        for playback in self._playbacks.values():
            if playback.voice_client == client and playback.ended_at is None:
                playback.ended_at = max(at, playback.bound_at)

    # user:“stt 期间，TTS 迅速淡弱（0.5s），字幕寿命也停滞”
    # +(字幕已可见才暂停时钟；结束/取消转场走独立时钟，并为页面意外结束保底)
    def subtitle_listening(self, payload: dict, *, allow_unbound: bool = False) -> dict:
        kind = payload.get("kind")
        session = payload.get("session")
        fields = {"kind", "session"}
        if not isinstance(session, str) or not PLAYBACK_ID.fullmatch(session):
            raise ValueError("需要本机听写的关联编号。")
        if kind == "frame":
            fields |= {"levels", "text"}
        elif kind == "submit":
            fields |= {"submitted", "text"}
        elif kind == "end":
            fields |= {"reason", "text"}
        elif kind != "start":
            raise ValueError("无法识别听写事件。")
        if not payload.keys() <= fields:
            raise ValueError("无法识别听写事件字段。")
        text = payload.get("text", "")
        if not isinstance(text, str):
            raise ValueError("听写文字必须为纯文本。")
        # Only the current visual tail, never persistence or history.
        text = " ".join(INVALID.sub("", text[-1200:]).split())[-180:]
        levels = payload.get("levels", [])
        if (not isinstance(levels, list) or len(levels) > 9 or
            any(type(v) not in (int, float) or not 0 <= v <= 1 for v in levels)):
            raise ValueError("听写音量应是最多 9 个 0 到 1 的数字。")
        sent = payload.get("submitted")
        if kind == "submit":
            if not isinstance(sent, str) or not sent.strip() or len(sent) > 480:
                raise ValueError("Invalid submitted speech preview")
            sent = " ".join(INVALID.sub("", sent).split())[-120:]
            if not sent:
                raise ValueError("Missing submitted speech preview")
        reason = payload.get("reason")
        if kind == "end" and reason not in ("completed", "cancelled"):
            raise ValueError("听写需要完成或取消原因。")
        with self._lock:
            now = time.time()
            self._prune_subtitles(now)
            current = self._listening
            if kind == "start":
                if session in self._settled_listens:
                    return {"accepted": False}
                if current:
                    if current.session == session and current.ended_at is None:
                        return {"accepted": True, "playbackId": current.playback_id}
                    if current.ended_at is None:
                        return {"accepted": False}
                    # A deliberate new mic session supersedes the finish animation,
                    # not the actual time already spent in the previous hold.
                    self._resume_listening(now)
                if allow_unbound:
                    # Live input presentation runs in parallel with reply pages.
                    self._listening = _SubtitleListening(session, now, now, None, realtime=True)
                    return {"accepted": True, "playbackId": None}
                if not self._subtitle_pages or now < self._subtitle_start:
                    return {"accepted": False}
                lead = self._subtitle_pages[0]
                if now >= self._subtitle_page(lead, self._subtitle_start, now)["fade_at"]:
                    return {"accepted": False}
                self._listening = _SubtitleListening(session, now, now, lead.utterance_id, realtime=allow_unbound)
                return {"accepted": True, "playbackId": lead.utterance_id}
            if not current or current.session != session:
                return {"accepted": kind == "end" and session in self._settled_listens}
            if kind == "submit":
                if not current.realtime or current.reason == "cancelled":
                    return {"accepted": False}
                current.text = text
                current.submission_id += 1
                current.submitted = (*current.submitted[-7:], (current.submission_id, now, sent))
                return {"accepted": True}
            if current.ended_at is not None:
                return {"accepted": kind == "end"}
            current.last_seen = now
            if kind == "frame":
                current.levels = tuple(levels)
                current.text = text
            else:
                current.ended_at = now
                current.reason = "completed" if reason == "completed" and (text or current.submission_id) else "cancelled"
                if current.reason == "completed":
                    current.text = text
            return {"accepted": True}

    def _resume_listening(self, release_at: float) -> None:
        listening = self._listening
        assert listening is not None
        if not listening.realtime:
            self._subtitle_start += max(0, release_at - listening.started_at)
        self._settled_listens[listening.session] = None
        if len(self._settled_listens) > SETTLED_PLAYBACKS:
            self._settled_listens.popitem(last=False)
        self._listening = None

    def _sync_listening(self, now: float) -> None:
        listening = self._listening
        if listening is None:
            return
        if listening.ended_at is None and now >= listening.last_seen + LISTEN_IDLE_SECONDS:
            listening.ended_at = listening.last_seen + LISTEN_IDLE_SECONDS
            listening.reason = "cancelled"
        release_at = listening.release_at
        if release_at is not None and now >= release_at:
            self._resume_listening(release_at)

    def _subtitle_page(self, page: _SubtitlePage, start: float, now: float) -> dict:
        full = start + page.typing
        fade = full + page.reading
        held = False
        if page.playback_id is not None:
            released = self._playbacks[page.playback_id].ended_at
            held = released is None
            if released is not None:
                fade = max(fade, released)
            else:
                # The renderer treats an explicit hold as open-ended until the next
                # native poll. Use a finite timestamp for ordinary state readers.
                fade = max(fade, now + 1.0)
        return {"text": page.text, "starts_at": start, "full_at": full, "fade_at": fade,
                "ends_at": fade + SUBTITLE_FADE_SECONDS, "entrance": page.entrance,
                **({"awaiting_playback": True} if held else {})}

    def _prune_subtitles(self, now: float) -> None:
        self._sync_listening(now)
        if self._voice_client is not None and now >= self._voice_renewed + SUBTITLE_VOICE_LEASE_SECONDS:
            self._release_voice_client(self._voice_renewed + SUBTITLE_VOICE_LEASE_SECONDS)
        if self._listening is not None and not self._listening.realtime:
            return
        while self._subtitle_pages:
            page = self._subtitle_pages[0]
            rendered = self._subtitle_page(page, self._subtitle_start, now)
            if rendered["ends_at"] > now:
                return
            self._subtitle_pages.popleft()
            self._subtitle_start = rendered["ends_at"]
            if page.playback_id is not None:
                self._settled[page.playback_id] = self._playbacks.pop(page.playback_id)
                if len(self._settled) > SETTLED_PLAYBACKS:
                    self._settled.popitem(last=False)

    def _subtitle_snapshot(self, now: float) -> dict | None:
        self._prune_subtitles(now)
        listening = self._listening
        start = self._subtitle_start
        if listening is not None and not listening.realtime:
            if not self._subtitle_pages or start > listening.started_at:
                return {"id": listening.session, "pages": [], "expires_at": now + 1,
                        "listening": listening.snapshot(now)}
            page = self._subtitle_page(self._subtitle_pages[0], start, listening.started_at)
            return {"id": self._subtitle_id, "pages": [page], "expires_at": max(now + 1, page["ends_at"]),
                    "listening": listening.snapshot(now)}
        caption = self._realtime_caption
        if caption is not None:
            caption_id, text, at = caption
            return {"id": caption_id, "pages": [{
                        "text": text, "starts_at": at, "full_at": at,
                        "fade_at": now + 1, "ends_at": now + 1, "entrance": False,
                        "realtime_latest": True,
                    }], "expires_at": now + 1,
                    **({"listening": listening.snapshot(now)} if listening else {})}
        rows = []
        # Keep the renderer looking only as far ahead as its existing window;
        # later replies stay queued and become visible as pages are consumed.
        for page in islice(self._subtitle_pages, SUBTITLE_QUEUE_PAGES):
            rendered = self._subtitle_page(page, start, now)
            rows.append(rendered)
            start = rendered["ends_at"]
            if rendered.get("awaiting_playback"):
                # Do not give later pages provisional times that could steal the
                # held page on a delayed foreground poll or after a sleep.
                break
        return ({"id": self._subtitle_id or (listening.session if listening else ""),
                 "pages": rows, "expires_at": max(start if rows else 0, now + 1 if listening else 0),
                 **({"listening": listening.snapshot(now)} if listening else {})}
                if rows or listening else None)

    def danmaku(self, lines: list[str]) -> dict:
        if not isinstance(lines, list) or not 1 <= len(lines) <= MAX_LINES:
            raise ValueError(f"lines 需要是 1 到 {MAX_LINES} 条纯文本。")
        cleaned = [" ".join(_clean(line, MAX_LINE).split()) for line in lines]
        with self._lock:
            start = time.time() + .85
            items = []
            for i, line in enumerate(cleaned):
                lane = i % LANES
                offset = (i // LANES) * (TRAVEL + .35) + lane * .22
                items.append({"text": line, "lane": lane, "starts_at": start + offset,
                              "ends_at": start + offset + TRAVEL})
            self._danmaku = {"id": uuid.uuid4().hex, "items": items, "expires_at": items[-1]["ends_at"]}
            return {"count": len(items)}

    def canvas(self, svg: str, *, projection: ViewProjection | None = None) -> dict:
        shapes = parse_svg(svg, image_size=projection.image if projection else None)
        with self._lock:
            self._canvas = {"id": uuid.uuid4().hex, "shapes": shapes, "expires_at": time.time() + 15.0}
            self._projection = projection
            if self._rendered:
                self._rendered.set()  # Wake proofs of a canvas that was superseded.
            self._rendered = threading.Event() if projection else None
            self._layer = None
            if projection:
                self._canvas["projection"] = projection.surface()
            return {"shapes": len(shapes), "aligned_to_view": projection is not None, "canvas_id": self._canvas["id"]}

    # user:“直接合成就行，不需要等待标注显示动画结束”+(同一画布只接收一次最终透明层，不把网页回调当作实拍)
    def current(self, canvas_id: str) -> bool:
        with self._lock:
            return bool(self._canvas and self._canvas["id"] == canvas_id and
                        self._canvas["expires_at"] > time.time() and self._projection and self._projection.visible())

    def note_layer(self, canvas_id: str, png: bytes) -> bool:
        if (not 33 <= len(png) <= MAX_LAYER_BYTES or not png.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
                or png[24:26] != b"\x08\x06"):  # expected 8-bit RGBA, full decode happens off the request loop
            return False
        with self._lock:
            if (not self.current(canvas_id) or not self._rendered or self._rendered.is_set()
                    or not self._projection or struct.unpack_from(">II", png, 16) != self._projection.image):
                return False
            self._layer = png
            self._rendered.set()
            return True

    def wait_layer(self, canvas_id: str, timeout: float) -> bytes | None:
        with self._lock:
            if not self._canvas or self._canvas["id"] != canvas_id:
                return None
            event = self._rendered
        if not event or not event.wait(timeout):
            return None
        with self._lock:
            return self._layer if self.current(canvas_id) else None

    def snapshot(self) -> dict:
        with self._lock:
            now = time.time()
            subtitle = self._subtitle_snapshot(now)
            if self._danmaku and now >= self._danmaku["expires_at"]:
                self._danmaku = None
            if self._canvas and (now >= self._canvas["expires_at"] or
                                 self._projection and not self._projection.visible()):
                self._canvas = None
                self._projection = None
                if self._rendered:
                    self._rendered.set()
                self._rendered = None
                self._layer = None
            # Trees are replaced atomically and never mutated after publication.
            result = {"subtitle": subtitle, "danmaku": self._danmaku, "canvas": self._canvas,
                      "realtime_caption_revision": self._caption_revision}
            if self._realtime_intro and self._realtime_intro["expires_at"] > now:
                result["realtime_intro"] = self._realtime_intro
            else:
                self._realtime_intro = None
            return result


TEXT_PRESETS = DesktopText()


async def handle_text_tool(call, *, session_id: str = "", work_root=None):
    from lamtools_core.tool import ToolResult

    args = call.arguments
    try:
        if call.name == SUBTITLE_TOOL and isinstance(args, dict) and "text" in args and args.keys() <= {"text", "follow_id"}:
            if args.get("follow_id") is not None:
                from .playback import caption_and_follow
                return await caption_and_follow(call, session_id=session_id, work_root=work_root,
                                                display=TEXT_PRESETS.subtitle)
            outcome = TEXT_PRESETS.subtitle(args["text"])
        elif call.name == DANMAKU_TOOL and isinstance(args, dict) and args.keys() == {"lines"}:
            outcome = TEXT_PRESETS.danmaku(args["lines"])
        elif call.name == CANVAS_TOOL and isinstance(args, dict) and args.keys() <= {"svg", "view_id", "interactive", "finish"}:
            finish = args.get("finish")
            if finish is not None and (not isinstance(finish, bool) or not args.get("view_id") or args.get("interactive") is not None):
                raise ValueError("finish 只用于绑定窗口的标注，须为布尔值。")
            if args.get("interactive") is not None:
                if args.get("svg") is not None or args.get("view_id") is not None:
                    raise ValueError("interactive 和 svg/view_id 只选一条路线。")
                from .interactive import publish
                outcome = publish(args["interactive"])
                return ToolResult(call_id=call.id, name=call.name, status="ok", metadata=outcome,
                                  content="可玩的落块画布已发到桌面。点画布取得键盘焦点：左右移动、上旋转、下加速、空格落底，Esc 收起。按键由本机处理，不必让模型逐键调用。")
            projection = None
            view_id = args.get("view_id")
            if view_id is not None:
                if not isinstance(view_id, str) or not view_id or not session_id or work_root is None:
                    raise ValueError("缺少可用的观察 ID 或会话。请从同一聊天重新看窗口。")
                from lamtools_core.computer_use.observations import ViewUnavailable, lookup_view
                try:
                    observed = lookup_view(view_id, session_id=session_id, work_root=work_root)
                except ViewUnavailable as error:
                    return ToolResult(call_id=call.id, name=call.name, status="failed",
                                      error=str(error), error_code=error.code)
                projection = ViewProjection.from_view(observed)
            outcome = TEXT_PRESETS.canvas(args.get("svg"), projection=projection)
            if projection and view_id:
                return await _composed_reply(call, view_id, outcome, session_id, work_root)
        else:
            raise ValueError("只接受字幕 text（普通字幕不带 follow_id）、弹幕 lines、画布 svg（标注可带 view_id）；不能指定额外样式或时序参数。")
    except ValueError as error:
        return ToolResult(call_id=call.id, name=call.name, status="failed", error=str(error))
    return ToolResult(call_id=call.id, name=call.name, status="ok",
                      content=("已将画布对齐到观测窗口；窗口移动或离开前台会收起。"
                               if outcome.get("aligned_to_view") else "已提交到本机桌面交互层，显示和收起由桌面端处理。"),
                      metadata=outcome)


async def _composed_reply(call, view_id: str, outcome: dict, session_id: str, work_root):
    from dataclasses import replace
    from lamtools_core.tool import ToolResult
    from lamtools_core.computer_use.observations import compose_drawn_view_tool

    canvas_id = outcome["canvas_id"]
    store = TEXT_PRESETS
    layer = await asyncio.to_thread(store.wait_layer, canvas_id, 4.5)
    if not layer:
        return ToolResult(call.id, call.name, status="failed", metadata=outcome,
                          error="未收到当前标注图层，可能切换了窗口。未附结果图，不要重复截图。",
                          error_code="canvas-layer-unavailable")
    result = await compose_drawn_view_tool(call, view_id, session_id=session_id, work_root=work_root,
                                           layer=layer, current=lambda: store.current(canvas_id))
    return replace(result, metadata={**(result.metadata or {}), **outcome})
