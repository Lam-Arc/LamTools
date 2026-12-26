"""Sunday's local realtime media endpoint; all requests use the standard agent."""
from __future__ import annotations

from collections.abc import Callable

import asyncio
import base64
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import re
import secrets
import time
from dataclasses import dataclass, field
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from PIL import Image, UnidentifiedImageError

from lamtools_voice.conversation_speech import valid_short_pause

from ..overlay.text_presets import TEXT_PRESETS
from . import realtime_capture as screen
from . import realtime_desktop as desktop
from .binding import LiveEndpoint, LocalModelUnavailableError, local_key
from .realtime_model import RealtimeSelectedModel
from .tide_compact import MODEL_ID

_MAX_BODY = 580_000
_MAX_JPEG = 400_000
_HEARTBEAT_SECONDS = 12
_logger = logging.getLogger(__name__)


def _trace(kind: str, **fields: object) -> None:
    """Opt-in lab timings only. Never include media, prompts, IDs or text."""
    folder = os.environ.get("LAMTOOLS_HOME")
    if os.environ.get("SUNDAY_REALTIME_TELEMETRY") != "1" or not folder:
        return
    try:
        path = Path(folder).resolve(strict=True) / "realtime-metrics.jsonl"
        if path.is_symlink():
            return
        with path.open("a", encoding="utf-8") as log:
            log.write(json.dumps({"event": kind, "at": _ms(), **fields}) + "\n")
    except (ValueError, OSError):
        _logger.debug("Could not append opted-in realtime timing")


# user:“原生停顿是指 STT 发出的停顿信号”+(只重发已接收的同一份原生发言回执，不保存第二份原文或执行两次)
def _input_fingerprint(body: dict) -> bytes:
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8", errors="surrogatepass")).digest()


def _ms() -> int:
    return time.time_ns() // 1_000_000


@dataclass(frozen=True)
class Frame:
    """Browser fallback and old uploads: pixels only, never Windows input coordinates."""
    captured_at: int
    jpeg: str


@dataclass
class Conversation:
    id: str
    endpoint: LiveEndpoint | RealtimeSelectedModel
    seq: int = -1
    frame_seq: int = -1
    acknowledged: float = field(default_factory=time.monotonic)
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    frame: Frame | None = None
    aligned_seen: set[int] = field(default_factory=set)
    aligned_turn: int = -1
    aligned_offset: int = 0
    aligned_ended: bool = False
    native_receipt: tuple[bytes, int, int] | None = None
    reply: str | None = None
    reply_seq: int = 0
    telemetry: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    task: asyncio.Task | None = None
    guard: asyncio.Task | None = None
    capture_task: asyncio.Task | None = None
    monitor: screen.Bounds | None = None
    screen: screen.NativeScreen | None = None
    main_agent: Any = None
    subtitle_divider_ready: bool = False
    release_display: Callable[[], None] | None = None

    def stop_holding_display(self) -> None:
        if self.release_display is not None:
            release, self.release_display = self.release_display, None
            release()


class Realtime:
    def __init__(self, models: Any, *, subtitle=TEXT_PRESETS.enqueue_realtime_reply, desktop_factory=desktop.NativeDesktop,
                 main_agent_factory=None, selected_model_factory=None,
                 speech_control=TEXT_PRESETS.control_realtime_voice,
                 speech_stopped=TEXT_PRESETS.realtime_voice_stopped) -> None:
        self.models = models
        self.desktop_factory = desktop_factory
        self.main_agent_factory = main_agent_factory
        self.selected_model_factory = selected_model_factory
        self.subtitle = subtitle
        self.speech_control = speech_control
        self.speech_stopped = speech_stopped
        self.session: Conversation | None = None
        self.stopping = False
        self.hold_display: Callable[[], Callable[[], None]] | None = None

    def endpoint(self) -> LiveEndpoint:
        endpoint, status = self.models.endpoint, self.models.active or {}
        if (endpoint is None or status.get("tide") is not True
                or status.get("capability") != "multimodal"
                or endpoint.engine != "strata" or endpoint.model != MODEL_ID):
            raise HTTPException(409, "请先启动支持图像的本地 Tide 模型。实时模式不会改用云模型。")
        try:
            local_key(endpoint.base_url, {"local_runtime": "strata", "local_ref": endpoint.ref}, endpoint.model)
        except LocalModelUnavailableError:
            raise HTTPException(409, "本地 Tide 已停止。请启动后再进入实时模式。") from None
        return endpoint

    def emit(self, session: Conversation, text: str) -> None:
        if self.session is not session:
            return
        self.subtitle(text)
        session.reply = text
        session.reply_seq += 1
        session.telemetry.setdefault("firstReplyAt", _ms())
        session.telemetry["lastReplyAt"] = _ms()
        _trace("reply", source="agent", speaking=session.telemetry.get("speaking"))

    def _accepted_frame(self, s: Conversation, frame: Frame | screen.Sample) -> None:
        if self.session is s and "firstFrameReceivedAt" not in s.telemetry:
            s.telemetry["firstFrameReceivedAt"] = _ms()
            _trace("first_screen_frame", captured_at=frame.captured_at)

    async def watchdog(self, session: Conversation) -> None:
        while self.session is session:
            await asyncio.sleep(1)
            if self.session is not session:
                return
            tools = getattr(session.main_agent, "tools", None)
            if tools is not None:
                tools.watch_input_authority(list(session.main_agent.pending.values()))
            if time.monotonic() - session.acknowledged > _HEARTBEAT_SECONDS:
                await self.close(session)
                return
            if not session.error and session.screen is not None and session.screen.disconnected:
                session.error = "原共享显示器已变化或断开，请重新进入实时模式。"
                session.stop_holding_display()

    async def close(self, expected: Conversation | None = None) -> None:
        session = self.session
        if session is None or (expected is not None and session is not expected):
            return
        self.session = None
        session.stop_holding_display()
        self.stopping = True
        _trace("stop")
        session.frame = None
        if session.screen is not None:
            session.screen.stop()
        tasks = [t for t in (session.task, session.guard, session.capture_task)
                 if t is not None and t is not asyncio.current_task()]
        try:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            self.stopping = False

    def snapshot(self, session: Conversation) -> dict[str, Any]:
        selected = session.endpoint if isinstance(session.endpoint, RealtimeSelectedModel) else None
        return {"ok": session.error is None, "state": "error" if session.error else "active",
                "source": "opencode-go" if selected is not None and selected.external else "local",
                **({"modelRecord": selected.record_id, "modelLabel": selected.label} if selected else {}),
                "reply": session.reply, "replySeq": session.reply_seq, "error": session.error,
                "supportsShortPauses": True, "supportsIndependentFrames": True,
                "speechStopped": self.speech_stopped(),
                **{k: v for k, v in session.telemetry.items() if not k.startswith("_")}}

    @staticmethod
    def _bounds(value: object) -> screen.Bounds:
        if (not isinstance(value, list) or len(value) != 4
                or any(type(v) is not int for v in value)
                or any(abs(v) > 32768 for v in value[:2])
                or any(not 1 <= v <= 16384 for v in value[2:])):
            raise HTTPException(400, "实时共享显示器坐标无效。")
        return tuple(value)

    async def _start(self, body: dict, *, native: bool) -> Conversation:
        source = body.get("source", "local")
        if source == "opencode-go":
            raise HTTPException(409, "请在普通模型选择器中选择已配置的视觉模型。")
        if source != "local":
            raise HTTPException(400, "实时模型来源无效。")
        record = body.get("modelRecord")
        if ("modelRecord" in body and (not isinstance(record, str)
                or not 1 <= len(record) <= 180 or record != record.strip() or "source" in body)):
            raise HTTPException(400, "无效的普通模型选择。")
        display = None
        raw = body.get("nativeDisplay")
        if native:
            if (not isinstance(raw, dict) or set(raw) != {"name", "bounds"} or "monitor" in body
                    or not isinstance(raw["name"], str) or not 1 <= len(raw["name"]) <= 64
                    or not screen.win32.IS_WINDOWS):
                raise HTTPException(400, "Windows 原生显示器选择无效。")
            display = screen.Display(raw["name"], self._bounds(raw["bounds"]))
        elif "nativeDisplay" in body:
            raise HTTPException(403, "原生共享仅由桌面主窗口开启。")
        elif body.get("monitor") is not None:
            # Compatibility for earlier local clients: their JPEG uploads can
            # still be observed, but geometry alone cannot start a native capture.
            self._bounds(body["monitor"])
        if self.stopping or (self.session is not None and self.session.id != body["id"]):
            raise HTTPException(409, "已有实时会话。请先退出该会话。")
        if s := self.session:
            if (display != (s.screen.display if s.screen is not None else None)
                    or record != (s.endpoint.record_id if isinstance(s.endpoint, RealtimeSelectedModel) else None)):
                raise HTTPException(409, "请重新进入实时模式以更换显示器或模型。")
            return s
        if self.main_agent_factory is None or (record is not None and self.selected_model_factory is None):
            raise HTTPException(409, "主助手尚未就绪。")
        endpoint = self.selected_model_factory(record) if record is not None else self.endpoint()
        if isinstance(endpoint, RealtimeSelectedModel) and endpoint.external and display is None:
            raise HTTPException(400, "此模型需要 Windows 应用共享的完整显示器。")
        # Resolve physical identity before creating any sampling work. The same
        # bounds and the same device name must keep matching until this run ends.
        if display is not None:
            try:
                await asyncio.to_thread(display.resolve)
            except screen.win32.Win32Error:
                raise HTTPException(409, "原共享显示器已变化或断开。") from None
            if self.session is not None or self.stopping:
                raise HTTPException(409, "已有实时会话。请先退出该会话。")
        session = Conversation(body["id"], endpoint, monitor=display.bounds if display else None)
        if display:
            session.screen = screen.NativeScreen(display, lambda: self.session is session and not session.error,
                                                 lambda sample: self._accepted_frame(session, sample))
        session.main_agent = self.main_agent_factory(self, session)
        self.session = session
        _trace("start", source="opencode-go" if getattr(endpoint, "external", False) else "local")
        if session.screen is not None:
            session.capture_task = asyncio.create_task(session.screen.pump())
        session.task = asyncio.create_task(session.main_agent.run())
        session.guard = asyncio.create_task(self.watchdog(session))
        if self.hold_display is not None:
            session.release_display = self.hold_display()
            session.task.add_done_callback(lambda _: session.stop_holding_display())
            session.guard.add_done_callback(lambda _: session.stop_holding_display())
        return session

    async def _upload(self, session: Conversation, seq: int, jpeg: object, captured_at: object) -> None:
        if session.screen is not None:
            raise HTTPException(409, "Windows 共享画面由本机原生采集。")
        if type(captured_at) is not int or not 0 <= captured_at <= _ms() + 5000:
            raise HTTPException(400, "Invalid realtime capture time")
        if seq <= session.frame_seq:
            return
        await asyncio.to_thread(_check_jpeg, jpeg)
        if self.session is not session or session.error:
            raise HTTPException(409, "Sharing stopped while decoding the frame")
        if seq > session.frame_seq:
            session.frame_seq = seq
            session.frame = Frame(captured_at, jpeg)
            self._accepted_frame(session, session.frame)

    async def dispatch(self, body: object, *, native: bool = False) -> dict[str, Any]:
        if (not isinstance(body, dict) or not isinstance(body.get("id"), str)
                or not re.fullmatch(r"[a-f0-9]{32}", body["id"])):
            raise HTTPException(400, "实时会话 ID 无效。")
        id_, action = body["id"], body.get("action")
        fields = {"id", "action"}
        if action == "input":
            fields |= {"seq", "frame", "text", "capturedAt", "speaking", "shortPauses", "speechNode"}
        elif action == "frame":
            fields |= {"seq", "frame", "capturedAt"}
        elif action == "start":
            fields |= {"source", "monitor", "modelRecord", "nativeDisplay"}
        elif action == "model_options":
            fields.add("modelRecords")
        elif action == "speech":
            fields.add("command")
        elif action not in ("stop", "status"):
            raise HTTPException(400, "实时模式请求无效。")
        if set(body) - fields:
            raise HTTPException(400, "实时模式请求包含未知字段。")
        if action == "model_options":
            ids = body.get("modelRecords")
            if not isinstance(ids, list) or len(ids) > 100 or any(
                not isinstance(x, str) or not 1 <= len(x) <= 180 or x != x.strip() for x in ids
            ):
                raise HTTPException(400, "Invalid realtime model records")
            choices = []
            if self.selected_model_factory is not None and self.main_agent_factory is not None:
                for record in dict.fromkeys(ids):
                    try:
                        model = self.selected_model_factory(record)
                    except HTTPException as exc:
                        if exc.status_code != 409:
                            raise
                        continue
                    choices.append({"id": model.record_id, "label": model.label, "external": model.external})
            return {"models": choices}
        session = await self._start(body, native=native) if action == "start" else self.session
        if session is None or session.id != id_:
            if action == "stop":
                return {"ok": True, "state": "stopped"}
            raise HTTPException(409, "实时会话已结束。请重新进入。")
        if action == "stop":
            await self.close(session)
            return {"ok": True, "state": "stopped"}
        session.acknowledged = time.monotonic()
        if action == "speech" and not session.error:
            command = body.get("command")
            if command not in ("skip", "stop", "resume"):
                raise HTTPException(400, "Invalid realtime speech command")
            self.speech_control(command)
        if session.error or action not in ("frame", "input"):
            return self.snapshot(session)
        seq = body.get("seq")
        if type(seq) is not int or not 0 <= seq <= 2**53 - 1:
            raise HTTPException(400, "实时媒体序号无效。")
        if action == "frame":
            await self._upload(session, seq, body.get("frame"), body.get("capturedAt"))
            return self.snapshot(session)
        if seq <= session.seq:
            result = self.snapshot(session)
            cached = getattr(session, "native_receipt", None)
            if seq == session.seq and cached and cached[0] == _input_fingerprint(body):
                result["speechReceipt"] = {"turn": cached[1], "offset": cached[2]}
            return result

        text = body.get("text", "")
        node = body.get("speechNode")
        has_hearing = isinstance(node, dict) and node.get("hearing") is not None
        if not isinstance(text, str) or len(text) > (16000 if has_hearing else 1600):
            raise HTTPException(400, "实时语音片段过长或无效。")
        if "speaking" in body and type(body["speaking"]) is not bool:
            raise HTTPException(400, "实时语音状态无效。")
        pauses = body.get("shortPauses", [])
        if not isinstance(pauses, list) or len(pauses) > 32 or not all(map(valid_short_pause, pauses)):
            raise HTTPException(400, "实时语音短停顿无效。")
        speech_receipt = None
        if node is not None:
            if (not isinstance(node, dict) or set(node) - {"turn", "offset", "reason", "audio_ms", "hearing"}
                    or type(node.get("turn")) is not int or not 0 <= node["turn"] <= 2**53 - 1
                    or type(node.get("offset")) is not int or not 1 <= node["offset"] <= 16000
                    or not any(c.isalnum() for c in text)):
                raise HTTPException(400, "Invalid stable speech node")
            turn, offset, reason = node["turn"], node["offset"], node.get("reason")
            marker_ms, speaking = node.get("audio_ms"), body.get("speaking")
            if reason in ("native_punctuation", "aligned_pause"):
                if (type(marker_ms) is not int or not 0 <= marker_ms <= 2**53 - 1 or speaking is not True
                        or (pauses and (reason != "aligned_pause" or len(pauses) != 1 or pauses[0]["turn"] != turn
                                        or pauses[0]["audio_ms"] != marker_ms))):
                    raise HTTPException(400, "Invalid speech boundary marker")
            elif reason != "turn_end" or marker_ms is not None or speaking is not False or pauses:
                raise HTTPException(400, "Invalid stable speech ending")
            # user:“准确识别目标对象语音”+(检查身份描述与原文对应，避免跨轮错配，回执仍按原始文本计数)
            hearing = node.get("hearing")
            if hearing is not None:
                from lamtools_voice.hearing import valid_hearing
                if (reason != "turn_end" or not valid_hearing(hearing, text)
                        or hearing["boundary"] != "native_endpoint" or offset != len(text)):
                    raise HTTPException(400, "Invalid hearing metadata")
            if turn > session.aligned_turn:
                session.aligned_turn, session.aligned_offset, session.aligned_ended = turn, 0, False
                session.aligned_seen.clear()
            if (turn == session.aligned_turn and not session.aligned_ended and offset > session.aligned_offset
                    and (reason != "aligned_pause" or marker_ms not in session.aligned_seen)):
                if reason == "aligned_pause":
                    session.aligned_seen.add(marker_ms)
                elif reason == "turn_end":
                    session.aligned_ended = True
                whole_turn = reason == "turn_end" and session.aligned_offset == 0
                session.aligned_offset = offset
                # STT only publishes speech. The standard agent consumes it on
                # its own schedule; no video decode is on this path.
                session.main_agent.accept(f"speech:{turn}:{reason}:{marker_ms}:{offset}", text,
                                          whole_turn=whole_turn, turn=turn, reason=reason,
                                          offset=offset, audio_ms=marker_ms, hearing=hearing)
                speech_receipt = {"turn": turn, "offset": offset}
                session.telemetry.setdefault("firstStableAt", _ms())
                _trace("aligned_speech_accepted", turn=turn, reason=reason, boundary_audio_ms=marker_ms, offset=offset,
                       delta_chars=len(text), speaking=speaking, input_seq=seq)
        elif text.strip():
            session.main_agent.accept(f"legacy:{seq}", text)
            session.telemetry.setdefault("firstStableAt", _ms())
        if "speaking" in body:
            session.telemetry["speaking"] = body["speaking"]
        session.native_receipt = (
            (_input_fingerprint(body), speech_receipt["turn"], speech_receipt["offset"])
            if has_hearing and speech_receipt is not None else None
        )
        session.seq = seq
        if session.screen is None and (jpeg := body.get("frame")) is not None:
            # For older browser clients carrying both in one request, a bad
            # JPEG still cannot lose text. A valid first JPEG is available when
            # their input acknowledgement returns.
            try:
                await self._upload(session, seq, jpeg, body.get("capturedAt", _ms()))
            except HTTPException:
                _trace("combined_frame_rejected", input_seq=seq)
        result = self.snapshot(session)
        if speech_receipt is not None:
            result["speechReceipt"] = speech_receipt
        return result


def _check_jpeg(value: object) -> None:
    try:
        if not isinstance(value, str) or len(value) > (_MAX_JPEG * 4 // 3 + 8):
            raise ValueError
        raw = base64.b64decode(value, validate=True)
        if not raw or len(raw) > _MAX_JPEG or not raw.startswith(b"\xff\xd8") or not raw.endswith(b"\xff\xd9"):
            raise ValueError
        with Image.open(io.BytesIO(raw)) as image:
            if image.format != "JPEG" or not 16 <= image.width <= 1920 or not 16 <= image.height <= 1440:
                raise ValueError
            image.load()  # Verify the bytes, not just the JPEG header.
    except (ValueError, OSError, UnidentifiedImageError, Image.DecompressionBombError):
        raise HTTPException(400, "共享画面格式或尺寸无效。") from None


def create_realtime_router(service: Realtime, *, native_token: str = "") -> APIRouter:
    router = APIRouter()

    @router.post("/realtime")
    async def desktop_realtime(request: Request) -> dict[str, Any]:
        # Browser-origin eligibility is sufficient to upload the pixels it
        # already has, but cannot ask the backend to take a Windows capture.
        # The existing launcher-owned model bridge authenticates that one
        # operation, without exposing its token in a WebView or model message.
        origin = request.headers.get("origin", "").lower()
        browser = origin in ("http://tauri.localhost", "https://tauri.localhost", "tauri://localhost")
        native = bool(native_token and secrets.compare_digest(
            native_token.encode(), request.headers.get("X-Sunday-Models", "").encode()))
        if request.client is None or request.client.host not in ("127.0.0.1", "::1") or not (browser or native):
            raise HTTPException(403, "实时模式仅供本机 Sunday 桌面应用使用。")
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise HTTPException(415, "实时模式要求 JSON。")
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > _MAX_BODY:
                raise HTTPException(413, "共享画面过大。")
            raw.extend(chunk)
        try:
            payload = json.loads(raw)
        except (ValueError, UnicodeError, RecursionError):
            raise HTTPException(400, "实时模式请求无效。") from None
        if not browser and (not isinstance(payload, dict) or payload.get("action") != "start"):
            raise HTTPException(403, "本机原生调用仅用于进入实时模式。")
        return await service.dispatch(payload, native=native and isinstance(payload, dict)
                                      and payload.get("action") == "start")

    return router
