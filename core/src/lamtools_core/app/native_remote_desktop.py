"""Interactive Sunday-to-Sunday control for an authenticated paired peer."""

from __future__ import annotations

import asyncio
from collections import deque
from contextlib import ExitStack, closing, contextmanager
import ctypes
from ctypes import wintypes
import hmac
import io
import json
import logging
import os
from pathlib import Path
import queue
import re
import secrets
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Request, Response
from ipaddress import ip_address
from starlette.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .native_remote_audio import set_session_mute
from .crossdesk_pairing import CrossDeskJoinUnavailable, CrossDeskPairingAuthority
from .crossdesk_product_owner import ManagedProductOwner, ProductOwner
from . import crossdesk_viewer_log as crossdesk_log
from .native_frame_admission import VideoDeliveryObservation
from .native_remote_trace import (
    FRAME_KINDS, FRAME_TRACE_VERSION, TRACE_VERSION, DiagnosticRecorder, TraceRefused, TraceScope,
    ViewerDiagnosticWindow, ViewerTrace, core_build_metadata,
)
from .native_media_stage_trace import HostFrameTrace, host_us
from .native_media_lease import (
    MEDIA_TYPE, MAX_CLIPBOARD_UTF8, DisplaySelection, EncodedPicture,
    LiveVideoControl, NativeMediaHost, RtcCaptureMonitor, RtcPresentationMode, VideoLease,
)


MEDIA_LIFECYCLE_LOG = logging.getLogger(__name__)

_RECOVERY_STOP = "crossDeskRecoveryStopVersion"
_RECOVERY_STOP_VERSION = 1
# Iroh's idle timeout is 120s; the earlier 15s desktop expiry may already
# have retired this native grant. This bound remembers that fact, not access.
_RECOVERY_RECEIPT_SECONDS = 135
IDLE_SECONDS = 15
HARD_SECONDS = 1800
RENEWAL_WINDOW = 12
RENEWAL_PROOF_SECONDS = 6


def _interactive_desktop() -> None:
    if sys.platform != "win32":
        raise RuntimeError("remote desktop is unavailable")
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.OpenInputDesktop.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    user32.OpenInputDesktop.restype = ctypes.c_void_p
    user32.GetUserObjectInformationW.argtypes = (
        ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(ctypes.c_uint),
    )
    user32.CloseDesktop.argtypes = (ctypes.c_void_p,)
    desktop = user32.OpenInputDesktop(0, False, 1)
    if not desktop:
        raise RuntimeError("desktop is locked")
    try:
        name = ctypes.create_unicode_buffer(256)
        needed = ctypes.c_uint()
        if not user32.GetUserObjectInformationW(desktop, 2, name, ctypes.sizeof(name), ctypes.byref(needed)):
            raise RuntimeError("desktop is unavailable")
        if name.value.casefold() != "default":
            raise RuntimeError("desktop is locked")
    finally:
        user32.CloseDesktop(desktop)


# Keep pull-based JPEG with a single encode per frame; detail is opt-in.
# Bound the dimensions while keeping common 16:10 displays at full ratio.
PRESETS = {
    "data": (960, 540, 50),
    "balanced": (1280, 960, 65),
    "detail": (2304, 1440, 80),
}


def _encode_frame(image, preset: str) -> bytes:
    width, height, quality = PRESETS[preset]
    image.thumbnail((width, height))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()

def _monitors():
    from lamtools_core.computer_use import win32

    _interactive_desktop()
    return [
        {"id": index, "width": item.width, "height": item.height, "primary": item.primary}
        for index, item in enumerate(win32.monitors())
    ]


def _selected_monitor(monitor_index):
    from lamtools_core.computer_use import win32

    _interactive_desktop()
    monitors = win32.monitors()
    monitor = (monitors[monitor_index] if monitor_index is not None and 0 <= monitor_index < len(monitors)
               else next((item for item in monitors if monitor_index is None and item.primary), None))
    if monitor is None:
        raise RuntimeError("selected monitor is unavailable")
    return monitor


def _capture_bgra(monitor_index=None):
    from lamtools_core.computer_use import win32

    monitor = _selected_monitor(monitor_index)
    started = time.perf_counter()
    width, height, pixels = win32.capture_monitor(monitor)
    return width, height, pixels, (monitor.x, monitor.y, monitor.width, monitor.height), started


@contextmanager
def _open_bgra_capture(*, reuse=True, dxgi=None, trace_path=None, prefer_surface=False):
    from lamtools_core.computer_use import win32
    from .native_media_dxgi import DxgiCaptureError, DxgiProtectedSurface

    selected = grab = None
    gdi = None
    had_picture = False
    source_remaining = (2 if prefer_surface and getattr(dxgi, "wgc", False) else 1) if dxgi else 0
    with ExitStack() as resources:
        def capture(monitor_index):
            nonlocal selected, grab, gdi, source_remaining, had_picture
            monitor = _selected_monitor(monitor_index)
            bounds = (monitor.x, monitor.y, monitor.width, monitor.height)
            current = monitor.id, bounds
            if selected is None:
                selected = current
            if selected != current:
                raise RuntimeError("desktop geometry changed; refresh its generation")

            while gdi is None:
                if grab is None and source_remaining:
                    source_remaining -= 1
                    if prefer_surface:
                        source = dxgi.open(monitor, trace_path, prefer_surface=True)
                    else:
                        source = dxgi.open(monitor, trace_path) if trace_path is not None else dxgi.open(monitor)
                    grab = resources.enter_context(source)
                if grab is not None:
                    started = time.perf_counter()
                    try:
                        width, height, pixels = grab()
                    except DxgiProtectedSurface:
                        raise  # never treat a protected/denied source as an ordinary fallback
                    except DxgiCaptureError:
                        if had_picture:
                            raise  # any different physical source needs its own fresh proof
                        resources.close()
                        grab = None
                        _interactive_desktop()
                        if source_remaining:
                            continue  # locally test WGC before any initial picture was delivered
                    else:
                        had_picture = True
                        return width, height, pixels, bounds, started
                if reuse:
                    try:
                        grab = resources.enter_context(win32.open_monitor_capture(monitor))
                    except win32.Win32Error:
                        pass  # Display driver could not allocate the persistent bitmap.
                gdi = "gdi-reused-dib" if grab is not None else "gdi-per-frame-dib"

            started = time.perf_counter()
            if trace_path is not None:
                trace_path(gdi, reason="dxgi-fallback" if dxgi is not None else None)
            width, height, pixels = grab() if grab is not None else win32.capture_monitor(monitor)
            return width, height, pixels, bounds, started

        yield capture


def _capture_rgb(monitor_index=None):
    from lamtools_core.computer_use import capture

    width, height, pixels, bounds, started = _capture_bgra(monitor_index)
    image = capture.rgba_to_image(width, height, pixels).convert("RGB")
    return image, bounds, (time.perf_counter() - started) * 1000


def _capture(monitor_index=None, preset="balanced"):
    image, bounds, captured = _capture_rgb(monitor_index)
    started = time.perf_counter()
    body = _encode_frame(image, preset)
    encoded = time.perf_counter()
    _interactive_desktop()
    return body, bounds, (captured, (encoded - started) * 1000)


def _click(x: int, y: int):
    from lamtools_core.computer_use import win32

    _interactive_desktop()
    win32.mouse_click(x, y)


SystemAction = Literal["shutdown", "restart", "lock"]


def _system_action(action: SystemAction) -> None:
    if sys.platform != "win32":
        raise RuntimeError("Windows system actions are unavailable")
    if action == "lock":
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        if not user32.LockWorkStation():
            raise ctypes.WinError(ctypes.get_last_error())
        return
    shutdown = Path(os.environ["SystemRoot"]) / "System32" / "shutdown.exe"
    subprocess.run(
        [str(shutdown), "/s" if action == "shutdown" else "/r", "/t", "0"],
        check=True, timeout=4, creationflags=subprocess.CREATE_NO_WINDOW,
    )


@dataclass
class Session:
    id: str
    peer: str
    expires: float
    hard_expires: float
    state: str = "active"
    bounds: tuple[int, int, int, int] | None = None
    last_frame: float = float("-inf")
    monitor: int | None = None
    preset: str = "balanced"
    fps: int = 30
    target_bitrate_bps: int | None = None
    video: VideoLease | None = None
    device_type: Literal["phone", "computer"] | None = None
    diagnostics_id: str | None = None
    last_diagnostics: float = float("-inf")
    trace_scope: TraceScope | None = None
    saw_video: bool = False
    lock_on_exit: bool = False
    audio_before_mute: tuple[str, bool] | None = None
    restore_sound: bool = True
    effects_timer: threading.Timer | None = None
    renewal_probe: tuple[VideoLease, float] | None = None
    crossdesk_join_authorized: bool = False

    def view(self):
        return {"id": self.id, "state": self.state}


class Decision(BaseModel):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{16,32}$")
    allow: bool


class _CrossDeskFields(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CrossDeskEnroll(_CrossDeskFields):
    loginPublicKey: str = Field(strict=True, pattern=r"^[0-9a-f]{64}$")


class CrossDeskBind(_CrossDeskFields):
    nativeTrustPublicKey: str = Field(strict=True, pattern=r"^[0-9a-f]{64}$")


class CrossDeskNativeHost(_CrossDeskFields):
    hostAlias: str = Field(strict=True, pattern=r"^[A-Za-z0-9_-]{1,32}$")
    hostLoginPublicKey: str = Field(strict=True, pattern=r"^[0-9a-f]{64}$")


class CrossDeskNativeBound(CrossDeskBind):
    peer: str = Field(strict=True, pattern=r"^[0-9a-f]{64}$")
    sessionId: str = Field(strict=True, pattern=r"^[A-Za-z0-9_-]{22}$")
    controllerId: str = Field(strict=True, pattern=r"^[0-9]{3,20}$")


class CrossDeskManagedBind(CrossDeskBind):
    controllerId: str = Field(strict=True, pattern=r"^[0-9]{3,20}$")


class CrossDeskPairedJoin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intentHandle: str = Field(strict=True, pattern=r"^[a-f0-9]{32}$")


class RtcVideoGeneration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    generation: str = Field(pattern=r"^[A-Za-z0-9_-]{22}$")


class RtcPresentationScope(RtcVideoGeneration):
    presentationMode: RtcPresentationMode = "control"


class RtcPresented(RtcPresentationScope):
    challenge: str = Field(pattern=r"^[a-f0-9]{32}$")


class RtcPresentationHeartbeat(RtcVideoGeneration):
    viewGeneration: str = Field(pattern=r"^[A-Za-z0-9_-]{22}$")
    presentSeq: int = Field(strict=True, gt=0, le=(1 << 63) - 1)


class AcknowledgeVideo(BaseModel):
    generation: str = Field(pattern=r"^[A-Za-z0-9_-]{22}$")
    receipt: str = Field(pattern=r"^[a-f0-9]{32}$")


class Click(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def not_live_media_command(cls, data):
        # A malformed media command must never be reinterpreted by the union
        # as a raw pointer click just because bogus x/y fields were present.
        if isinstance(data, dict) and data.get("op") in ("video-adapt", "video-refresh", "viewer-diagnostics", "viewer-clock-probe"):
            raise ValueError("media command is not a click")
        return data

    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)


# 说明：(仅接收有界的性能数字与固定原因)。
class ViewerDiagnostics(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    reason: Literal["closed", "frame_lag", "failed", "remote_ended"] | None = None
    windows: list[ViewerDiagnosticWindow] = Field(default_factory=list, max_length=3)
    trace: ViewerTrace | None = None


# 说明：(只接受已授权会话内的有限阶段和耗时)。
class CrossDeskStartupEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    stage: crossdesk_log.StartupStage
    ms: int = Field(ge=0, le=86_400_000)


class CrossDeskStartupReport(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    stages: list[CrossDeskStartupEvent] = Field(min_length=1, max_length=32)


class ViewerDeliveryWindow(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    seq: int = Field(ge=1, le=2_147_483_647)
    windowMs: int = Field(ge=500, le=1_500)
    receivedBytes: int = Field(ge=0, le=32 * 1024 * 1024)
    latestPtsUs: int = Field(ge=0, le=9_007_199_254_740_991)
    pressureMs: int | None = Field(ge=0, le=60_000)


class RemoteCommand(BaseModel):
    op: Literal["move", "mouse", "scroll", "keys", "text", "windows", "desktop", "display", "displays",
                "clipboard-read", "clipboard-write", "system-action", "lock-on-exit", "session-audio", "control-source", "viewer-diagnostics", "video-adapt", "video-refresh", "viewer-clock-probe"]
    @model_validator(mode="before")
    @classmethod
    def validate_live_fields(cls, data):
        if isinstance(data, dict):
            allowed = {
                "video-adapt": {"op", "fps", "targetBitrateBps", "delivery"},
                "video-refresh": {"op"},
                "viewer-diagnostics": {"op", "diagnostics"},
                "viewer-clock-probe": {"op", "clockSeq"},
            }.get(data.get("op")) if isinstance(data.get("op"), str) else None
            if allowed is not None and set(data) - allowed:
                raise ValueError("unsupported field in media command")
        return data

    deviceType: Literal["phone", "computer"] | None = None
    diagnostics: ViewerDiagnostics | None = None
    clockSeq: int | None = Field(default=None, ge=1, le=2_147_483_647, strict=True)
    delivery: ViewerDeliveryWindow | None = None
    systemAction: SystemAction | None = None
    lockOnExit: bool | None = Field(default=None, strict=True)
    mute: bool | None = Field(default=None, strict=True)
    restoreSound: bool | None = Field(default=None, strict=True)
    point: Click | None = None
    button: Literal["left", "right", "middle"] = "left"
    delta: int = Field(default=0, ge=-12, le=12)
    keys: list[str] = Field(default_factory=list, max_length=4)
    text: str = Field(default="", max_length=1024)
    clipboardText: str | None = Field(default=None, max_length=MAX_CLIPBOARD_UTF8, strict=True)
    monitor: int | None = Field(default=None, ge=0, le=31)
    preset: Literal["data", "balanced", "detail"] = "balanced"
    fps: Literal[15, 30, 60] | None = None
    targetBitrateBps: int | None = Field(default=None, ge=1_000_000, le=16_000_000, strict=True)


KEYS = frozenset({
    "ctrl", "shift", "alt", "enter", "tab", "esc", "backspace", "delete", "space", "up", "down",
    "left", "right", "home", "end", "pageup", "pagedown",
    *"abcdefghijklmnopqrstuvwxyz0123456789", *(f"f{i}" for i in range(1, 13)),
})
POINT_OPERATIONS = ("move", "mouse", "scroll")


def _command(command: RemoteCommand, at: tuple[int, int] | None):
    from lamtools_core.computer_use import win32

    _interactive_desktop()
    # 说明：(触控板移动指针不点击，且与点击共用会话和交互桌面校验)。
    if command.op == "move" and at is not None:
        win32.move_mouse(*at)
    elif command.op == "mouse" and at is not None:
        win32.mouse_click(*at, button=command.button)
    elif command.op == "scroll" and at is not None:
        win32.mouse_scroll(*at, command.delta)
    elif command.op == "keys":
        win32.press_keys(command.keys)
    elif command.op == "text":
        win32.type_text(command.text)
    elif command.op in ("windows", "desktop"):
        win32.press_keys(["win", "tab" if command.op == "windows" else "d"])


# 说明：(复用已配对的传输身份，直接开始桌面会话)。
def create_router(local_secret: str, *, supported=lambda: sys.platform == "win32",
                  capture=_capture, click=_click, command=_command, monitors=_monitors, now=time.monotonic,
                  video_host: NativeMediaHost | None = None,
                  admit_video_before_frames: bool = False,
                  qa_local_metrics=None, system_action=_system_action, mute_audio=set_session_mute,
                  viewer_diagnostics: bool = False, viewer_trace_dir: Path | None = None,
                  viewer_frame_trace: bool = False, minirtc_reservations: bool = False,
                  rtc_monitor=_selected_monitor,
                  crossdesk_pairing: CrossDeskPairingAuthority | ManagedProductOwner | None = None,
                  crossdesk_owner: ProductOwner | ManagedProductOwner | None = None) -> APIRouter:
    managed_crossdesk = isinstance(crossdesk_owner, ManagedProductOwner)
    if crossdesk_owner is not None and crossdesk_owner.authority is not crossdesk_pairing:
        raise ValueError("Only the selected product owner can enroll the original backend")
    if crossdesk_pairing is not None and (video_host is None or minirtc_reservations):
        raise ValueError("CrossDesk requires the existing paired control gate and is the only media backend")
    router = APIRouter(prefix="/native-remote-desktop")
    sessions: dict[str, Session] = {}
    # One latest original lease, kept in memory only. All reads/writes under lock.
    recent_retirement: tuple[float, str, str] | None = None
    recent_diagnostic_sessions: deque[tuple[float, str, str, str]] = deque(maxlen=8)
    # A separate read/write-diagnostics receipt. It confers no session,
    # reconnect, desktop, or input authority and is usable only by this peer.
    recent_crossdesk_diagnostic_grants: deque[tuple[float, str, str]] = deque(maxlen=16)
    recorder = DiagnosticRecorder(MEDIA_LIFECYCLE_LOG, viewer_trace_dir / "core.jsonl" if viewer_trace_dir else None)

    crossdesk_observer = (crossdesk_log.ViewerLedger(
        viewer_trace_dir / "crossdesk-viewer.sqlite3" if viewer_trace_dir else None, MEDIA_LIFECYCLE_LOG,
    ) if viewer_diagnostics and crossdesk_pairing is not None else None)

    def recovery_begin() -> int | None:
        return time.perf_counter_ns() if viewer_diagnostics and crossdesk_pairing is not None else None

    def recovery_boundary(stage: str, started_ns: int | None, session_id: str,
                          *, current_generation: str | None = None) -> None:
        if started_ns is not None:
            at_ns = time.perf_counter_ns()
            # Fixed stages and hashing only, after successful matching authorization.
            values = (stage, at_ns // 1000, (at_ns - started_ns) // 1000,
                      crossdesk_log.lease_tag(session_id))
            if current_generation is None:
                MEDIA_LIFECYCLE_LOG.warning(
                    "crossdesk_recovery_phase stage=%s at_us=%d elapsed_us=%d leaseTag=%s", *values)
            else:
                MEDIA_LIFECYCLE_LOG.warning(
                    "crossdesk_recovery_phase stage=%s at_us=%d elapsed_us=%d leaseTag=%s coreMediaTag=%s",
                    *values, crossdesk_log.core_media_tag(current_generation))

    def host_trace(session: Session, kind: str, lease: VideoLease | None = None, **fields):
        recorder.host(session.trace_scope, now(), kind, stream=lease.trace_ordinal if lease else 0, **fields)

    def retire_video(session: Session, lease: VideoLease, reason: str):
        lease.retire()
        if lease.stage_trace is not None:
            lease.stage_trace.finish(reason)
        if lease.trace_ordinal and not lease.trace_closed:
            lease.trace_closed = True
            host_trace(session, "stream-close", lease, reason=reason)
    lock = threading.Lock()
    # Only one capture at a time, but control and local stop must not wait on the encoder.
    capture_lock = threading.Lock()
    clipboard_io = threading.Lock()

    def check_secret(secret: str):
        if not local_secret or not hmac.compare_digest(secret.encode(), local_secret.encode()):
            raise HTTPException(403, "未授权")

    def check_peer(secret: str, peer: str):
        check_secret(secret)
        if not re.fullmatch(r"[a-f0-9]{64}", peer):
            raise HTTPException(403, "请先配对设备")

    def may_control(peer: str) -> bool:
        if video_host is None:
            return True  # existing development-only JPEG path
        try:
            return video_host.authorize_control(peer) is True
        except (OSError, RuntimeError, ValueError):
            return False

    def write_viewer_diagnostics(run_id: str | None, report: ViewerDiagnostics):
        if run_id is None:
            return
        MEDIA_LIFECYCLE_LOG.warning(
            "native_media_viewer_diagnostics run=%s reason=%s windows=%s",
            run_id, report.reason or "checkpoint",
            json.dumps([window.model_dump(exclude_none=True) for window in report.windows], separators=(",", ":")),
        )

    def end_session(peer: str, reason: Literal[
        "idle_expired", "hard_lifetime", "control_grant_unavailable",
        "desktop_unavailable", "local_stop", "controller_stop", "system_action",
        "original_route_unavailable",
    ], *, recoverable_stop: bool = False) -> bool:
        nonlocal recent_retirement
        session = sessions.pop(peer, None)
        if session is None:
            return False
        recent_retirement = None
        if (crossdesk_observer is not None and session.state == "active"
                and reason != "control_grant_unavailable"):
            recent_crossdesk_diagnostic_grants.append((now() + 120, peer, session.id))
        retired = True
        if crossdesk_pairing is not None:
            retired = crossdesk_pairing.retire(peer, session.id)
            if crossdesk_owner is not None:
                crossdesk_owner.forget(peer,session.id)
        if session.video is not None:
            retire_video(session, session.video, reason)
        host_trace(session, "session-close", reason=reason)
        recorder.close(session.trace_scope, now(), revoke=reason == "control_grant_unavailable")
        if session.diagnostics_id is not None:
            MEDIA_LIFECYCLE_LOG.warning("native_media_viewer_diagnostics_end run=%s host_reason=%s", session.diagnostics_id, reason)
            if reason != "controller_stop":
                recent_diagnostic_sessions.append((now() + 30, session.peer, session.id, session.diagnostics_id))
        if session.effects_timer is not None:
            session.effects_timer.cancel()
        if session.audio_before_mute is not None and session.restore_sound:
            try:
                mute_audio(False, session.audio_before_mute)
            except (OSError, RuntimeError):
                MEDIA_LIFECYCLE_LOG.warning("native_remote_audio_restore_failed")
        if session.lock_on_exit:
            try:
                system_action("lock")
            except (OSError, RuntimeError, subprocess.SubprocessError):
                MEDIA_LIFECYCLE_LOG.warning("native_remote_lock_on_exit_failed")
        if video_host is not None:
            # A static cause once per ending session. Never log peers,
            # authentication material, media timestamps or screen content.
            MEDIA_LIFECYCLE_LOG.warning(
                "native_media_session_end reason=%s had_acked_picture=%s",
                reason, session.saw_video,
            )
        if (crossdesk_pairing is not None and retired is True
                and (reason == "idle_expired" or (reason == "controller_stop" and recoverable_stop))
                and session.crossdesk_join_authorized and not sessions
                and now() < session.hard_expires and may_control(peer)
                and interactive_desktop_ready()):
            # retire(True) only counts here after a real published native Join;
            # a UI-only lease has no original actor authorization to retire.
            elapsed_at = now()
            cutoff = min(elapsed_at + _RECOVERY_RECEIPT_SECONDS, session.hard_expires)
            if cutoff > elapsed_at:
                recent_retirement = (cutoff, session.peer, session.id)
        return retired

    def prune():
        nonlocal recent_retirement
        if recent_retirement is not None:
            expiry, peer, _ = recent_retirement
            if now() >= expiry or sessions or not may_control(peer):
                recent_retirement = None
        ended = []
        for peer, session in sessions.items():
            moment = now()
            if session.expires <= moment:
                ended.append((peer, "hard_lifetime" if session.hard_expires <= moment else "idle_expired"))
            elif not may_control(peer):
                ended.append((peer, "control_grant_unavailable"))
        for peer, reason in ended:
            end_session(peer, reason)

    def arm_session_effects(session: Session):
        def expire():
            with lock:
                if sessions.get(session.peer) is not session or session.effects_timer is not timer:
                    return
                prune()
                if sessions.get(session.peer) is session:
                    arm_session_effects(session)

        timer = threading.Timer(max(0.05, session.expires - now()), expire)
        timer.daemon = True
        session.effects_timer = timer
        timer.start()

    def update_effects_timer(session: Session):
        if session.effects_timer is not None:
            session.effects_timer.cancel()
            session.effects_timer = None
        if session.lock_on_exit or (session.audio_before_mute is not None and session.restore_sound):
            arm_session_effects(session)

    def active(peer: str, session_id: str) -> Session:
        prune()
        session = sessions.get(peer)
        if (session is None or session.state != "active"
                or not hmac.compare_digest(session.id, session_id)):
            raise HTTPException(403, "远控会话尚未连接或已经结束")
        return session

    def touch(session: Session):
        session.expires = min(now() + IDLE_SECONDS, session.hard_expires)

    def can_stage_renewal(session: Session, moment: float) -> bool:
        return bool(video_host is not None and video_host.ensure_desktop is not None
                    and session.saw_video and 0 < session.hard_expires - moment <= RENEWAL_WINDOW)

    def interactive_desktop_ready() -> bool:
        if video_host is not None and video_host.ensure_desktop is not None:
            try:
                video_host.ensure_desktop()
            except (OSError, RuntimeError, ValueError):
                return False
        return True

    def verify_interactive_desktop(session: Session) -> None:
        if not interactive_desktop_ready():
            # Do not allow an old media generation to recover through a lock.
            end_session(session.peer, "desktop_unavailable")
            raise HTTPException(409, "远程桌面当前已锁定或不可用") from None

    def clipboard_allowed(peer: str) -> bool:
        if video_host is None or video_host.clipboard is None:
            return False
        try:
            return video_host.clipboard.authorize(peer) is True
        except (OSError, RuntimeError, ValueError):
            return False

    def require_clipboard_text(value: str) -> str:
        if (any(ord(ch) < 32 and ch not in "\n\r\t" for ch in value)
                or len(value.encode("utf-8")) > MAX_CLIPBOARD_UTF8):
            raise ValueError("unsupported clipboard text")
        return value

    def explicit_clipboard(peer: str, session_id: str, generation: str, action: RemoteCommand):
        # Keep Win32 clipboard access outside the session mutex; delayed
        # rendering in another app must not block a stop or revocation.
        if video_host is None or video_host.clipboard is None:
            raise HTTPException(403, "当前远控未启用剪贴板")
        clip = video_host.clipboard
        with lock:
            session = active(peer, session_id)
            lease = session.video
            if lease is None or not lease.can_input(generation):
                raise HTTPException(409, "当前画面尚未确认")
            if not clipboard_allowed(peer):
                raise HTTPException(403, "该设备没有剪贴板权限")

        def permit() -> bool:
            try:
                clip.ensure_desktop()
            except (OSError, RuntimeError):
                with lock:
                    if sessions.get(peer) is session:
                        end_session(peer, "desktop_unavailable")
                return False
            with lock:
                prune()
                return (sessions.get(peer) is session and session.video is lease
                        and lease.can_input(generation) and clipboard_allowed(peer))

        if not clipboard_io.acquire(blocking=False):
            raise HTTPException(409, "剪贴板正在使用，请重试")
        try:
            if not permit():
                raise HTTPException(403, "剪贴板权限已失效")
            try:
                if action.op == "clipboard-read":
                    text = clip.read_text()
                    response = {"text": None if text is None else require_clipboard_text(text)}
                else:
                    text = action.clipboardText
                    if not text:
                        raise ValueError("clipboard write requires explicit nonempty text")
                    clip.write_text(require_clipboard_text(text), permit)
                    response = {"ok": True}
            except PermissionError:
                raise HTTPException(403, "剪贴板权限已失效") from None
            except (UnicodeError, ValueError):
                raise HTTPException(422, "剪贴板只支持不超过 1.5 KiB 的纯文本") from None
            except OSError:
                raise HTTPException(409, "剪贴板不可用，请重试") from None
            if not permit():
                raise HTTPException(403, "剪贴板权限已失效")
            with lock:
                if active(peer, session_id) is not session or session.video is not lease or not clipboard_allowed(peer):
                    raise HTTPException(403, "剪贴板权限已失效")
                touch(session)
            return response
        finally:
            clipboard_io.release()

    # Legacy producers and diagnostic-source overrides keep their original wire contract.
    live_video = video_host is not None and video_host.live_frames is not None and qa_local_metrics is None
    live_delivery = live_video and video_host.delivery_feedback

    def session_view(session: Session, *, diagnostic_capability: bool = False):
        view = session.view()
        if crossdesk_pairing is not None:
            if diagnostic_capability and crossdesk_observer is not None:
                view[crossdesk_log.VERSION] = 1
                view[crossdesk_log.LEASE_TAG] = crossdesk_log.lease_tag(session.id)
            if managed_crossdesk:
                view["crossDeskManagedRegistrationVersion"] = 1
            return view | {"engine": "crossdesk", "crossDeskParityVersion": 1}
        if session.diagnostics_id is not None:
            view["viewerDiagnostics"] = True
        if session.trace_scope is not None:
            view["viewerTraceVersion"] = TRACE_VERSION
            if session.trace_scope.frame_trace:
                view["viewerFrameTraceVersion"] = FRAME_TRACE_VERSION
        if video_host is not None:
            view |= {"mediaMode": "h264-v2", "fps": session.fps, "fpsOptions": list(video_host.fps_options)}
            if live_video:
                view["liveVideoRecovery"] = True
            if live_delivery:
                view["videoDeliveryFeedbackVersion"] = 1
            if video_host.clipboard is not None:
                view["clipboardAllowed"] = clipboard_allowed(session.peer)
        return view

    def display_plan(displays, selection: DisplaySelection, *, required: bool = True):
        chosen = next((row for row in displays
                       if (row.get("primary") if selection.monitor is None else row.get("id") == selection.monitor)), None)
        try:
            if chosen is None:
                raise ValueError("所选显示器已断开")
            if video_host is not None and video_host.plan_for is not None:
                return video_host.plan_for(chosen["width"], chosen["height"], selection)
        except ValueError as error:
            # A rejected mode does not change the current profile or its generation.
            if required:
                raise HTTPException(422, str(error)) from None
        return None

    @router.post("/request")
    def request(x_sunday_remote_bridge: str = Header(default=""), x_sunday_remote_peer: str = Header(default="")):
        nonlocal recent_retirement
        check_peer(x_sunday_remote_bridge, x_sunday_remote_peer)
        if not supported():
            raise HTTPException(503, "被控端目前仅支持 Windows")
        boundary_start = recovery_begin()
        with lock:
            prune()
            if not may_control(x_sunday_remote_peer):
                raise HTTPException(403, "这台已配对设备未获远控权限")
            current = sessions.get(x_sunday_remote_peer)
            is_new = current is None
            if current is None:
                if sessions:
                    raise HTTPException(409, "另一台设备正在控制这台电脑，请稍后重试")
                started = now()
                current = Session(secrets.token_urlsafe(16), x_sunday_remote_peer,
                                  expires=started + IDLE_SECONDS, hard_expires=started + HARD_SECONDS)
                if video_host is not None:
                    current.fps = video_host.default_fps
                if viewer_diagnostics:
                    current.diagnostics_id = secrets.token_hex(4)
                    if video_host is not None:
                        current.trace_scope = TraceScope(current.diagnostics_id, started)
                        current.trace_scope.frame_trace = viewer_frame_trace and video_host.stage_frames is not None
                        host_trace(current, "session-open", **core_build_metadata())
                recent_retirement = None  # Even a newer different-peer lease invalidates old recovery.
                sessions[x_sunday_remote_peer] = current
                if crossdesk_pairing is not None:
                    arm_session_effects(current)
            result = session_view(current, diagnostic_capability=True)
            if crossdesk_pairing is not None:
                recovery_boundary("request-new" if is_new else "request-current", boundary_start, current.id)
                return result | {_RECOVERY_STOP: _RECOVERY_STOP_VERSION}
            return result | {"engine": "sunday-native", "controlsVersion": 4}

    @router.get("/state")
    def status(x_sunday_remote_bridge: str = Header(default=""), x_sunday_remote_peer: str = Header(default=""),
               x_sunday_remote_session: str = Header(default="")):
        check_peer(x_sunday_remote_bridge, x_sunday_remote_peer)
        with lock:
            prune()
            current = sessions.get(x_sunday_remote_peer)
            if current is None or (video_host is not None and x_sunday_remote_session
                    and not hmac.compare_digest(current.id, x_sunday_remote_session)):
                return {"state": "ended"}
            exact = bool(x_sunday_remote_session and hmac.compare_digest(current.id, x_sunday_remote_session))
            if exact:
                if crossdesk_pairing is not None:
                    verify_interactive_desktop(current)
                touch(current)
            if not exact or crossdesk_pairing is None:
                return session_view(current)
            expiry = current.expires

        # The current generation and prior expiry are fenced in the pairing
        # authority. Waiting on WSS stdio must not hold the Core routes' lock.
        crossdesk_pairing.extend_current(current.peer, current.id, expiry)
        with lock:
            prune()
            if sessions.get(x_sunday_remote_peer) is current:
                # Fail closed only when the original owner has actually
                # become unavailable, not on a temporarily lost route.
                # A healthy owner still has to answer the viewer's strict
                # STOP during recovery; do not consume that path here.
                if (current.crossdesk_join_authorized and crossdesk_owner is not None
                        and not crossdesk_owner.signal_actor_available()):
                    end_session(current.peer, "original_route_unavailable")
                else:
                    return session_view(current, diagnostic_capability=True)
        return {"state": "ended"}


    if crossdesk_owner is not None:
        def private_bridge(request: Request):
            check_secret(request.headers.get("X-Sunday-Remote-Bridge",""))
            try:
                local = bool(request.client and ip_address(request.client.host).is_loopback)
            except ValueError:
                local = False
            if (not local or "x-sunday-remote-peer" in request.headers or
                    "x-sunday-remote-session" in request.headers):
                raise HTTPException(403,"Native broker only")

        def paired_current(request: Request):
            peer = request.headers.get("X-Sunday-Remote-Peer","")
            check_peer(request.headers.get("X-Sunday-Remote-Bridge",""),peer)
            current = active(peer,request.headers.get("X-Sunday-Remote-Session",""))
            verify_interactive_desktop(current)
            return current

        def owned_reply(fn,*args,timing: tuple[str, int | None, str] | None = None):
            try:
                answer=fn(*args)
            except CrossDeskJoinUnavailable:
                raise HTTPException(409,"Current native owner unavailable") from None
            if timing is not None:
                recovery_boundary(*timing)
            return JSONResponse(answer if answer is not None else {"accepted":True},
                                headers={"Cache-Control":"no-store"})

        @router.post("/crossdesk-native-host",include_in_schema=False)
        def crossdesk_native_host(body:CrossDeskNativeHost,request:Request):
            private_bridge(request)
            return owned_reply(crossdesk_owner.register_host,body.hostAlias,body.hostLoginPublicKey)

        @router.post("/crossdesk-native-enroll",include_in_schema=False)
        def crossdesk_native_enroll(body:CrossDeskEnroll,request:Request):
            started = recovery_begin()
            with lock:
                current=paired_current(request)
                return owned_reply(crossdesk_owner.enroll,current.peer,current.id,body.loginPublicKey,
                                   timing=("native-enroll", started, current.id))

        @router.post("/crossdesk-native-bind",include_in_schema=False)
        def crossdesk_native_bind(body:CrossDeskBind,request:Request):
            started = recovery_begin()
            with lock:
                current=paired_current(request)
                return owned_reply(crossdesk_owner.bind,current.peer,current.id,body.nativeTrustPublicKey,
                                   timing=("native-bind", started, current.id))

        if managed_crossdesk:
            @router.post("/crossdesk-managed-target", include_in_schema=False)
            def crossdesk_managed_target(body: _CrossDeskFields, request: Request):
                started = recovery_begin()
                with lock:
                    current = paired_current(request)
                    return owned_reply(crossdesk_owner.managed_target,
                                       timing=("managed-target", started, current.id))

            @router.post("/crossdesk-managed-bind", include_in_schema=False)
            def crossdesk_managed_bind(body: CrossDeskManagedBind, request: Request):
                started = recovery_begin()
                with lock:
                    current = paired_current(request)
                    return owned_reply(crossdesk_owner.managed_bind, current.peer, current.id,
                                       body.controllerId, body.nativeTrustPublicKey,
                                       timing=("managed-bind", started, current.id))

        @router.post("/crossdesk-native-pairs",include_in_schema=False)
        def crossdesk_native_pairs(body:_CrossDeskFields,request:Request):
            private_bridge(request)
            with lock:
                prune()
                active_rows=set()
                for row in tuple(sessions.values()):
                    if row.state != "active": continue
                    try: verify_interactive_desktop(row)
                    except HTTPException: continue
                    active_rows.add((row.peer,row.id))
                return JSONResponse({"pairs":crossdesk_owner.pairs(active_rows)},headers={"Cache-Control":"no-store"})

        @router.post("/crossdesk-native-bound",include_in_schema=False)
        def crossdesk_native_bound(body:CrossDeskNativeBound,request:Request):
            private_bridge(request)
            started = recovery_begin()
            with lock:
                current=active(body.peer,body.sessionId)
                verify_interactive_desktop(current)
                return owned_reply(crossdesk_owner.bound,body.peer,body.sessionId,body.controllerId,body.nativeTrustPublicKey,
                                   timing=("native-bound", started, current.id))

        @router.post("/crossdesk-verified-intent",include_in_schema=False)
        def crossdesk_native_intent(body:_CrossDeskFields,request:Request):
            started = recovery_begin()
            with lock:
                current=paired_current(request)
                return owned_reply(lambda:{"intentHandle":crossdesk_owner.intent(current.peer,current.id)},
                                   timing=("native-intent", started, current.id))

        @router.post("/crossdesk-native-input-scope",include_in_schema=False)
        def crossdesk_native_input_scope(body:_CrossDeskFields,request:Request):
            with lock:
                current=paired_current(request)
                return owned_reply(crossdesk_owner.input_scope,current.peer,current.id)

    if crossdesk_pairing is not None:
        @router.post("/crossdesk-paired-join", include_in_schema=False)
        def crossdesk_paired_join(body: CrossDeskPairedJoin,
                                  x_sunday_remote_bridge: str = Header(default=""),
                                  x_sunday_remote_peer: str = Header(default=""),
                                  x_sunday_remote_session: str = Header(default="")):
            check_peer(x_sunday_remote_bridge, x_sunday_remote_peer)
            boundary_start = recovery_begin()
            with lock:
                current = active(x_sunday_remote_peer, x_sunday_remote_session)
                try:
                    verify_interactive_desktop(current)
                    crossdesk_pairing.authorize_paired_join(
                        peer=current.peer, session_id=current.id,
                        intent_handle=body.intentHandle, core_expires_at=current.expires)
                except CrossDeskJoinUnavailable:
                    raise HTTPException(409, "Current native join unavailable") from None
                current.crossdesk_join_authorized = True
                # The owner may retire concurrently. An unavailable mapping must not
                # invent a tag or change the already successful Join response.
                generation = (crossdesk_pairing.current_generation(current.peer, current.id)
                              if boundary_start is not None else None)
                recovery_boundary("paired-join", boundary_start, current.id, current_generation=generation)
                return JSONResponse({"accepted": True}, headers={"Cache-Control": "no-store"})

    def receive_crossdesk_diagnostics(report: dict, peer: str, session_id: str) -> JSONResponse:
        if set(report) != {crossdesk_log.ENVELOPE}:
            raise HTTPException(422, "Invalid diagnostic envelope")
        if crossdesk_observer is None:
            raise HTTPException(409, "Viewer diagnostics unavailable")
        if not re.fullmatch(r"[A-Za-z0-9_-]{22}", session_id):
            raise HTTPException(403, "Invalid diagnostic session")
        try:
            batch = crossdesk_log.Batch.model_validate(report[crossdesk_log.ENVELOPE])
        except ValidationError:
            raise HTTPException(422, "Invalid diagnostic batch") from None
        with lock:
            prune()
            moment = now()
            current = sessions.get(peer)
            active_match = (
                current is not None and current.state == "active"
                and hmac.compare_digest(current.id, session_id)
            )
            recent_match = any(
                moment < expires and owner == peer and hmac.compare_digest(identity, session_id)
                for expires, owner, identity in recent_crossdesk_diagnostic_grants
            )
            if not (active_match or recent_match) or not may_control(peer):
                raise HTTPException(403, "Diagnostic session is no longer available")
            # No desktop accessibility or native SDK check here. This is an
            # idempotent append only, not a release, input or media operation.
        try:
            ack = crossdesk_observer.receive(peer, batch)
        except crossdesk_log.Refused as exc:
            raise HTTPException(exc.status, exc.reason) from None
        return JSONResponse(ack, headers={"Cache-Control": "no-store"})

    def receive_crossdesk_attempt(report: dict, peer: str) -> JSONResponse:
        if set(report) != {crossdesk_log.ATTEMPT_ENVELOPE}:
            raise HTTPException(422, "Invalid diagnostic envelope")
        if crossdesk_observer is None:
            raise HTTPException(409, "Viewer diagnostics unavailable")
        try:
            batch = crossdesk_log.AttemptBatch.model_validate(report[crossdesk_log.ATTEMPT_ENVELOPE])
        except ValidationError:
            raise HTTPException(422, "Invalid diagnostic batch") from None
        # A trusted messaging link alone is insufficient. Check the current
        # desktop capability, but never prune, renew or release any session.
        if not may_control(peer):
            raise HTTPException(403, "Diagnostic peer is no longer available")
        try:
            ack = crossdesk_observer.receive(peer, batch)
        except crossdesk_log.Refused as exc:
            raise HTTPException(exc.status, exc.reason) from None
        return JSONResponse(ack, headers={"Cache-Control": "no-store"})

    @router.post("/stop")
    def stop(http_request: Request, report: dict | None = None, x_sunday_remote_bridge: str = Header(default=""),
             x_sunday_remote_peer: str = Header(default=""), x_sunday_remote_session: str = Header(default="")):
        nonlocal recent_retirement
        check_peer(x_sunday_remote_bridge, x_sunday_remote_peer)
        # Keep the released client envelope compatible; dispatch never falls
        # through to STOP, even when diagnostics fail validation or admission.
        if report is not None and crossdesk_log.ATTEMPT_ENVELOPE in report:
            if "x-sunday-remote-session" in http_request.headers:
                raise HTTPException(403, "Unexpected diagnostic session")
            return receive_crossdesk_attempt(report, x_sunday_remote_peer)
        if report is not None and crossdesk_log.ENVELOPE in report:
            return receive_crossdesk_diagnostics(report, x_sunday_remote_peer, x_sunday_remote_session)
        # Opt-in only: the old stop intentionally accepts optional final diagnostics
        # even after a lease ended. That behavior must never authorize reconnect.
        if report is not None and _RECOVERY_STOP in report:
            if (len(report) != 1 or type(report[_RECOVERY_STOP]) is not int
                    or report[_RECOVERY_STOP] != _RECOVERY_STOP_VERSION):
                raise HTTPException(422, "Invalid recovery stop request")
            if crossdesk_pairing is None or managed_crossdesk:
                raise HTTPException(409, "Recovery stop unavailable for this engine")
            if not re.fullmatch(r"[A-Za-z0-9_-]{22}", x_sunday_remote_session):
                raise HTTPException(403, "Invalid remote session")
            boundary_start = recovery_begin()
            with lock:
                prune()
                session = sessions.get(x_sunday_remote_peer)
                if (session is None or session.state != "active"
                        or not hmac.compare_digest(session.id, x_sunday_remote_session)):
                    receipt = recent_retirement
                    if (sessions or receipt is None or now() >= receipt[0]
                            or receipt[1] != x_sunday_remote_peer
                            or not hmac.compare_digest(receipt[2], x_sunday_remote_session)):
                        raise HTTPException(403, "远控会话尚未连接或已经结束")
                    if not may_control(x_sunday_remote_peer):
                        recent_retirement = None
                        raise HTTPException(403, "远控会话尚未连接或已经结束")
                    recent_retirement = None  # Single use even if the desktop has since been locked.
                    if not interactive_desktop_ready():
                        raise HTTPException(409, "远程桌面当前已锁定或不可用")
                    recovery_boundary("retire-receipt", boundary_start, receipt[2])
                    return {"state": "ended", "id": receipt[2], _RECOVERY_STOP: _RECOVERY_STOP_VERSION}
                verify_interactive_desktop(session)
                # Fail-closed input denial is not proof the original actor
                # accepted withdrawal. This receipt requires that separate ack.
                if not end_session(session.peer, "controller_stop", recoverable_stop=True):
                    raise HTTPException(409, "Native authorization retirement pending")
                recovery_boundary("retire-active", boundary_start, session.id)
                return {"state": "ended", "id": session.id, _RECOVERY_STOP: _RECOVERY_STOP_VERSION}
        startup = None
        if crossdesk_pairing is not None and report is not None and set(report) == {"crossDeskStartup"}:
            try:
                startup = CrossDeskStartupReport.model_validate(report["crossDeskStartup"])
            except ValidationError:
                pass
        diagnostics = None
        if viewer_diagnostics and report is not None:
            try:
                candidate = ViewerDiagnostics.model_validate(report)
                if candidate.reason and candidate.trace is None:
                    diagnostics = candidate
            except ValidationError:
                pass  # A malformed optional report must not prevent the user from leaving.
        with lock:
            try:
                session = active(x_sunday_remote_peer, x_sunday_remote_session)
            except HTTPException:
                # The host may have stopped first. Accept one final summary for
                # that exact peer and grant, without touching any newer session.
                if diagnostics is None or not may_control(x_sunday_remote_peer):
                    raise
                recent = next((entry for entry in recent_diagnostic_sessions
                               if now() < entry[0] and entry[1] == x_sunday_remote_peer
                               and hmac.compare_digest(entry[2], x_sunday_remote_session)), None)
                if recent is None:
                    raise
                recent_diagnostic_sessions.remove(recent)
                write_viewer_diagnostics(recent[3], diagnostics)
                return {"state": "ended"}
            if diagnostics is not None:
                write_viewer_diagnostics(session.diagnostics_id, diagnostics)
            if startup is not None:
                MEDIA_LIFECYCLE_LOG.warning("crossdesk_viewer_startup %s", startup.model_dump_json())
            end_session(x_sunday_remote_peer, "controller_stop")
            return {"state": "ended"}

    if video_host is not None:
        # (The existing control grant owns
        # the same single lease; a native SDK reservation must not launch WMF.)
        # These routes are private broker adapters, never generic paired RPC.
        def selected_video(session: Session) -> DisplaySelection:
            return DisplaySelection(session.monitor, session.preset, session.fps, session.target_bitrate_bps)

        def resolve_rtc_monitor(selection: DisplaySelection) -> RtcCaptureMonitor:
            # Use the same capture monitor selector (primary if None), not the
            # UI list or any caller-supplied name or geometry.
            monitor = rtc_monitor(selection.monitor)
            if video_host.plan_for is None:
                raise ValueError("video geometry plan unavailable")
            plan = video_host.plan_for(monitor.width, monitor.height, selection)
            return RtcCaptureMonitor(
                monitor.id, monitor.x, monitor.y, monitor.width, monitor.height,
                plan["videoWidth"], plan["videoHeight"],
            )

        def issue_video_lease(session: Session, backend: Literal["encoded", "minirtc"]) -> VideoLease:
            # Caller holds the same lock that protects active() and revocation.
            verify_interactive_desktop(session)
            selection = selected_video(session)
            capture_monitor = None
            if backend == "minirtc":
                try:
                    capture_monitor = resolve_rtc_monitor(selection)
                except (AttributeError, KeyError, OSError, RuntimeError, TypeError, ValueError):
                    # An invalid candidate must not retire the current lease.
                    raise HTTPException(409, "Selected remote capture monitor unavailable") from None
            lease = VideoLease(selection, backend=backend, rtc_capture_monitor=capture_monitor)
            if session.video is not None:
                retire_video(session, session.video, "replaced")
            if backend == "encoded" and live_video:
                lease.live = LiveVideoControl(lease.selection, delivery_feedback=live_delivery)
            session.video = lease
            opened = now()
            if session.trace_scope is not None:
                session.trace_scope.stream += 1
                lease.trace_ordinal = session.trace_scope.stream
                if backend == "encoded" and session.trace_scope.frame_trace:
                    lease.stage_trace = HostFrameTrace(
                        lease.generation, lambda kind, **fields: host_trace(session, kind, lease, **fields),
                    )
                host_trace(session, "stream-open", lease, fps=lease.selection.fps,
                           targetBitrateBps=lease.selection.target_bitrate_bps,
                           **({"flowTag": lease.stage_trace.flow_tag} if lease.stage_trace is not None else {}))
            session.renewal_probe = (lease, opened) if can_stage_renewal(session, opened) else None
            return lease

        def current_rtc_lease(session: Session, generation: str) -> VideoLease | None:
            lease = session.video
            if (lease is None or lease.backend != "minirtc" or lease.stop.is_set()
                    or not hmac.compare_digest(lease.generation, generation)):
                return None
            verify_interactive_desktop(session)
            selection = selected_video(session)
            try:
                unchanged = (lease.selection == selection and lease.rtc_capture_monitor is not None
                             and lease.rtc_capture_monitor == resolve_rtc_monitor(selection))
            except (AttributeError, KeyError, OSError, RuntimeError, TypeError, ValueError):
                unchanged = False
            if not unchanged:
                retire_video(session, lease, "capture-geometry-changed")
                session.video = None
                if session.renewal_probe is not None and session.renewal_probe[0] is lease:
                    session.renewal_probe = None
                return None
            return lease

        if minirtc_reservations:
            @router.post("/video/rtc-reserve", include_in_schema=False)
            def rtc_reserve(x_sunday_remote_bridge: str = Header(default=""),
                            x_sunday_remote_peer: str = Header(default=""),
                            x_sunday_remote_session: str = Header(default="")):
                check_peer(x_sunday_remote_bridge, x_sunday_remote_peer)
                with lock:
                    session = active(x_sunday_remote_peer, x_sunday_remote_session)
                    lease = issue_video_lease(session, "minirtc")
                    monitor, preset, fps, bitrate = lease.selection
                    capture_monitor = lease.rtc_capture_monitor
                    assert capture_monitor is not None  # required before a native lease is issued
                    return JSONResponse(
                        {"generation": lease.generation, "monitor": monitor, "preset": preset,
                         "fps": fps, "targetBitrateBps": bitrate,
                         "captureMonitor": capture_monitor.broker_fields()},
                        headers={"Cache-Control": "no-store"},
                    )

            @router.post("/video/rtc-current", include_in_schema=False)
            def rtc_current(scope: RtcVideoGeneration,
                            x_sunday_remote_bridge: str = Header(default=""),
                            x_sunday_remote_peer: str = Header(default=""),
                            x_sunday_remote_session: str = Header(default="")):
                check_peer(x_sunday_remote_bridge, x_sunday_remote_peer)
                with lock:
                    session = active(x_sunday_remote_peer, x_sunday_remote_session)
                    # This check is not a heartbeat; it does not renew the grant.
                    return {"current": current_rtc_lease(session, scope.generation) is not None}

            def rtc_presentation_lease(session: Session, generation: str) -> VideoLease:
                if not may_control(session.peer):
                    end_session(session.peer, "control_grant_unavailable")
                    raise HTTPException(403, "RTC control grant unavailable")
                lease = current_rtc_lease(session, generation)
                if lease is None:
                    raise HTTPException(409, "RTC presentation lease is not current")
                return lease

            @router.post("/video/rtc-present-challenge", include_in_schema=False)
            def rtc_present_challenge(scope: RtcPresentationScope,
                                      x_sunday_remote_bridge: str = Header(default=""),
                                      x_sunday_remote_peer: str = Header(default=""),
                                      x_sunday_remote_session: str = Header(default="")):
                check_peer(x_sunday_remote_bridge, x_sunday_remote_peer)
                with lock:
                    session = active(x_sunday_remote_peer, x_sunday_remote_session)
                    lease = rtc_presentation_lease(session, scope.generation)
                    challenge = lease.rtc_challenge(now(), scope.presentationMode)
                    if challenge is None:
                        raise HTTPException(409, "RTC presentation challenge already used or unavailable")
                    return JSONResponse({"challenge": challenge}, headers={"Cache-Control": "no-store"})

            @router.post("/video/rtc-present", include_in_schema=False)
            def rtc_present(proof: RtcPresented,
                            x_sunday_remote_bridge: str = Header(default=""),
                            x_sunday_remote_peer: str = Header(default=""),
                            x_sunday_remote_session: str = Header(default="")):
                check_peer(x_sunday_remote_bridge, x_sunday_remote_peer)
                with lock:
                    session = active(x_sunday_remote_peer, x_sunday_remote_session)
                    lease = rtc_presentation_lease(session, proof.generation)
                    moment = now()
                    ready = lease.confirm_rtc_presentation(
                        proof.generation, proof.challenge, moment, proof.presentationMode,
                    )
                    if ready is None:
                        raise HTTPException(409, "Invalid, expired, or consumed RTC presentation challenge")
                    probe = session.renewal_probe
                    if probe is not None and probe[0] is lease:
                        session.renewal_probe = None
                        if (not 0 <= moment - probe[1] <= RENEWAL_PROOF_SECONDS
                                or moment >= min(session.expires, session.hard_expires)):
                            retire_video(session, lease, "renewal-timeout")
                            raise HTTPException(409, "RTC presentation renewal expired")
                        session.hard_expires = moment + HARD_SECONDS
                    session.saw_video = True
                    touch(session)
                    host_trace(session, "draw-ack", lease, outcome="accepted", epoch=0, first=True)
                    reply = {"ready": True, "inputGeneration": ready.input_generation}
                    if "presentationMode" in proof.model_fields_set:
                        # A legacy SRP1 broker rejects extra fields. Only an
                        # explicit durable proof mode receives the view token.
                        reply["viewGeneration"] = ready.view_generation
                    return JSONResponse(reply, headers={"Cache-Control": "no-store"})

            @router.post("/video/rtc-heartbeat", include_in_schema=False)
            def rtc_heartbeat(heartbeat: RtcPresentationHeartbeat,
                              x_sunday_remote_bridge: str = Header(default=""),
                              x_sunday_remote_peer: str = Header(default=""),
                              x_sunday_remote_session: str = Header(default="")):
                check_peer(x_sunday_remote_bridge, x_sunday_remote_peer)
                with lock:
                    session = active(x_sunday_remote_peer, x_sunday_remote_session)
                    lease = rtc_presentation_lease(session, heartbeat.generation)
                    outcome = lease.rtc_presentation_heartbeat(
                        heartbeat.generation, heartbeat.viewGeneration, heartbeat.presentSeq, now(),
                    )
                    if outcome == "too-soon":
                        raise HTTPException(429, "RTC presentation heartbeat arrived too soon")
                    if outcome != "renewed":
                        raise HTTPException(409, "RTC presentation heartbeat is not fresh and current")
                    # Only existing viewing authorization extends its idle
                    # floor; the hard cap, input fence and first receipt stay
                    # fixed. No automatic new generation is created here.
                    touch(session)
                    return {"renewed": True}

            @router.post("/video/rtc-retire", include_in_schema=False)
            def rtc_retire(scope: RtcVideoGeneration,
                           x_sunday_remote_bridge: str = Header(default=""),
                           x_sunday_remote_peer: str = Header(default=""),
                           x_sunday_remote_session: str = Header(default="")):
                check_peer(x_sunday_remote_bridge, x_sunday_remote_peer)
                with lock:
                    session = active(x_sunday_remote_peer, x_sunday_remote_session)
                    lease = session.video
                    if (lease is None or lease.backend != "minirtc"
                            or not hmac.compare_digest(lease.generation, scope.generation)):
                        return {"retired": False}
                    retire_video(session, lease, "native-detach")
                    session.video = None
                    if session.renewal_probe is not None and session.renewal_probe[0] is lease:
                        session.renewal_probe = None
                    return {"retired": True}

        @router.get("/video/stream", include_in_schema=False)
        def video_stream(x_sunday_remote_bridge: str = Header(default=""),
                         x_sunday_remote_peer: str = Header(default=""),
                         x_sunday_remote_session: str = Header(default="")):
            check_peer(x_sunday_remote_bridge, x_sunday_remote_peer)
            peer = x_sunday_remote_peer
            with lock:
                session = active(peer, x_sunday_remote_session)
                if minirtc_reservations or (session.video is not None and session.video.backend == "minirtc"):
                    raise HTTPException(409, "当前远控已选择原生媒体")
                lease = issue_video_lease(session, "encoded")

            mailbox: queue.Queue[EncodedPicture] = queue.Queue(maxsize=1)
            # Experimental local mailbox credit. This is not an Iroh/Pad ACK or bandwidth signal.
            slots = threading.BoundedSemaphore(1) if (admit_video_before_frames or lease.live is not None) else None
            done = threading.Event()
            producer_end = None

            def receive_with_credit():
                picture = mailbox.get(True, 0.25)
                # Return the credit in the consumer thread even if its awaiting coroutine is cancelled.
                if slots is not None:
                    slots.release()
                return picture

            def current():
                candidate = active(peer, x_sunday_remote_session)
                if candidate is not session or candidate.video is not lease or lease.stop.is_set():
                    raise HTTPException(409, "视频会话已切换")
                return candidate

            def produce():
                nonlocal producer_end
                held = False
                try:
                    while not lease.stop.is_set():
                        held = capture_lock.acquire(timeout=0.05)
                        if held:
                            break
                    if not held or lease.stop.is_set():
                        return
                    # Nothing passes a QA observer from the product router registration.
                    source = video_host.frames
                    if qa_local_metrics is not None:
                        source = qa_local_metrics.bind_frames(peer, session.id, lease.generation, lease.selection, lease.stop)
                    if lease.stage_trace is not None:
                        frames_source = video_host.stage_frames(lease.selection, lease.stop, lease.live, lease.stage_trace)
                    else:
                        frames_source = (video_host.live_frames(lease.selection, lease.stop, lease.live)
                                         if lease.live is not None else source(lease.selection, lease.stop))
                    with closing(frames_source) as frames:
                        if slots is not None:
                            while not lease.stop.is_set():
                                if not slots.acquire(timeout=0.5):
                                    if lease.live is not None:
                                        # Backpressure should stop *capture*, not kill the lease.
                                        # Its actual wire failure/cancellation/expiry still ends it.
                                        with lock:
                                            try:
                                                current()
                                            except HTTPException:
                                                return
                                        continue
                                    producer_end = "encoder-backpressure"
                                    lease.stop.set()
                                    return
                                sent_to_mailbox = False
                                try:
                                    if lease.stop.is_set():
                                        return
                                    # Pulling the producer is what captures, converts and encodes.
                                    picture = next(frames, None)
                                    if picture is None or lease.stop.is_set():
                                        if picture is None:
                                            producer_end = "producer-ended"
                                        return
                                    mailbox.put_nowait(picture)
                                    sent_to_mailbox = True
                                finally:
                                    if not sent_to_mailbox:
                                        slots.release()
                            return
                        for picture in frames:
                            if lease.stop.is_set():
                                break
                            try:
                                mailbox.put(picture, timeout=0.5)
                            except queue.Full:
                                # Do not drop an arbitrary H.264 reference frame.
                                # Let the client reconnect to the same grant.
                                producer_end = "encoder-backpressure"
                                lease.stop.set()
                                break
                        if not lease.stop.is_set():
                            producer_end = "producer-ended"
                except (OSError, RuntimeError, ValueError):
                    producer_end = "producer-error"
                    lease.stop.set()
                finally:
                    if held:
                        capture_lock.release()
                    done.set()

            async def packets():
                with lock:
                    try:
                        current()
                    except HTTPException:
                        return
                worker = threading.Thread(target=produce, daemon=True, name="sunday-authorized-media")
                worker.start()
                stream_end = "consumer-closed"
                try:
                    while not lease.stop.is_set() and (not done.is_set() or not mailbox.empty()):
                        try:
                            if slots is None:
                                picture = await asyncio.to_thread(mailbox.get, True, 0.25)
                            else:
                                picture = await asyncio.to_thread(receive_with_credit)
                        except queue.Empty:
                            with lock:
                                try:
                                    current()
                                except HTTPException:
                                    break
                            continue
                        with lock:
                            try:
                                current()
                                pending_proof = lease.first_receipt is None
                                packet = lease.packet(picture)
                            except HTTPException:
                                break
                            except ValueError:
                                stream_end = "invalid-picture"
                                break
                            if packet is None and lease.stage_trace is not None:
                                lease.stage_trace.dropped(picture.time_us, "lease-filtered")
                            if packet is not None and picture.key:
                                host_trace(session, "keyframe", lease, epoch=picture.recovery_epoch,
                                           bytes=len(picture.data), newProof=pending_proof)
                        if packet is not None:
                            if qa_local_metrics is not None and not lease.stop.is_set():
                                try:
                                    qa_local_metrics.core_emitted(peer, session.id, lease.generation, picture.time_us,
                                                                  time.monotonic_ns() // 1000, len(picture.data))
                                except Exception:
                                    pass  # Metrics are not media authorization or readiness proof.
                            if lease.live is not None:
                                lease.live.note_wire_pts(picture.time_us)
                            if lease.stage_trace is not None:
                                lease.stage_trace.emitted(picture.time_us, host_us(), len(packet))
                            yield packet
                finally:
                    with lock:
                        retire_video(session, lease, producer_end or stream_end)
                        if lease.live is not None and session.diagnostics_id is not None:
                            delivery = lease.live.delivery_summary(now())
                            if delivery is not None:
                                if lease.stage_trace is not None:
                                    host_trace(session, "delivery-admission", lease, flowTag=lease.stage_trace.flow_tag,
                                               summary=delivery)
                                else:
                                    MEDIA_LIFECYCLE_LOG.warning("native_media_delivery_admission run=%s summary=%s",
                                                                session.diagnostics_id,
                                                                json.dumps(delivery, separators=(",", ":")))
                        if sessions.get(peer) is session and session.video is lease:
                            session.video = None
                            session.renewal_probe = None

            headers = {"Cache-Control": "no-store", "X-Sunday-Video-Generation": lease.generation}
            if session.trace_scope is not None:
                # Private loopback P2P metadata, not an authorization token.
                headers["X-Sunday-Media-Diagnostic-Id"] = session.trace_scope.run
                headers["X-Sunday-Media-Diagnostic-Ordinal"] = str(lease.trace_ordinal)
            return StreamingResponse(packets(), media_type=MEDIA_TYPE, headers=headers)

        @router.post("/video/drawn", include_in_schema=False)
        def video_drawn(proof: AcknowledgeVideo,
                        x_sunday_remote_bridge: str = Header(default=""),
                        x_sunday_remote_peer: str = Header(default=""),
                        x_sunday_remote_session: str = Header(default="")):
            check_peer(x_sunday_remote_bridge, x_sunday_remote_peer)
            with lock:
                session = active(x_sunday_remote_peer, x_sunday_remote_session)
                lease = session.video
                if lease is not None and lease.backend == "minirtc":
                    # The encoded protocol's receipt must not prove a MiniRTC frame.
                    raise HTTPException(409, "原生视频需要自己的首绘回执")
                if lease is not None and lease.obsolete_heartbeat(proof.generation, proof.receipt, now()):
                    host_trace(session, "draw-ack", lease, outcome="superseded", epoch=lease.expected_epoch)
                    # Let the already in-flight transport ACK complete. Do not
                    # change input readiness or touch either lifetime.
                    return {"ready": False, "superseded": True}
                first = lease is not None and not lease.rendered
                if lease is None or not lease.confirm(proof.generation, proof.receipt):
                    if lease is not None and hmac.compare_digest(lease.generation, proof.generation):
                        host_trace(session, "draw-ack", lease, outcome="rejected", epoch=lease.expected_epoch)
                    raise HTTPException(409, "视频首帧未确认或已经失效")
                verify_interactive_desktop(session)
                moment = now()
                probe = session.renewal_probe
                if first and probe is not None and probe[0] is lease:
                    session.renewal_probe = None
                    if (not 0 <= moment - probe[1] <= RENEWAL_PROOF_SECONDS
                            or moment >= min(session.expires, session.hard_expires)):
                        retire_video(session, lease, "renewal-timeout")
                        raise HTTPException(409, "视频续期已超时")
                    if not may_control(session.peer):
                        end_session(session.peer, "control_grant_unavailable")
                        raise HTTPException(403, "该设备未获远控权限")
                    # Exact current peer/session, bounded new generation and first
                    # fresh paint. Older receipts and reads only touch the idle cap.
                    session.hard_expires = moment + HARD_SECONDS
                session.saw_video = True
                host_trace(session, "draw-ack", lease, outcome="accepted", epoch=lease.expected_epoch,
                           first=first)
                touch(session)
                if not first and can_stage_renewal(session, moment):
                    # Existing Viewer recovery opens one new generation under
                    # this grant. This old heartbeat never advances the hard cap.
                    retire_video(session, lease, "renewal-required")
            return {"ready": True}

    @router.get("/frame")
    def frame(x_sunday_remote_bridge: str = Header(default=""), x_sunday_remote_peer: str = Header(default=""), x_sunday_remote_session: str = Header(default="")):
        check_peer(x_sunday_remote_bridge, x_sunday_remote_peer)
        if video_host is not None:
            raise HTTPException(404, "此会话只使用视频链路")
        with lock:
            session = active(x_sunday_remote_peer, x_sunday_remote_session)
            if now() - session.last_frame < 0.15 or not capture_lock.acquire(blocking=False):
                raise HTTPException(429, "刷新太快")
            session.last_frame = now()
            selection = (session.monitor, session.preset)
        timing = None
        try:
            try:
                if capture is _capture:
                    body, bounds, timing = _capture(*selection)
                else:
                    body, bounds = capture()
            except (OSError, RuntimeError):
                with lock:
                    if sessions.get(x_sunday_remote_peer) is session:
                        sessions.pop(x_sunday_remote_peer, None)
                raise HTTPException(409, "电脑屏幕不可用，已在电脑上结束本次远控。") from None
            with lock:
                current = active(x_sunday_remote_peer, x_sunday_remote_session)
                if current is not session:
                    raise HTTPException(403, "远控会话已更换")
                if (current.monitor, current.preset) != selection:
                    raise HTTPException(429, "显示设置已更新")
                current.bounds = bounds
                touch(current)
                headers = {"Cache-Control": "no-store"}
                if timing is not None:
                    headers["Server-Timing"] = f"capture;dur={timing[0]:.1f}, encode;dur={timing[1]:.1f}"
                return Response(body, media_type="image/jpeg", headers=headers)
        finally:
            capture_lock.release()

    @router.post("/click")
    def pointer(action: Click | RemoteCommand, x_sunday_remote_bridge: str = Header(default=""),
                x_sunday_remote_peer: str = Header(default=""), x_sunday_remote_session: str = Header(default=""),
                x_sunday_video_generation: str = Header(default="", max_length=32)):
        clock_received = host_us() if isinstance(action, RemoteCommand) and action.op == "viewer-clock-probe" else None
        check_peer(x_sunday_remote_bridge, x_sunday_remote_peer)
        if isinstance(action, RemoteCommand) and action.op in ("clipboard-read", "clipboard-write"):
            return explicit_clipboard(x_sunday_remote_peer, x_sunday_remote_session, x_sunday_video_generation, action)
        report = action.diagnostics if isinstance(action, RemoteCommand) and action.op == "viewer-diagnostics" else None
        if report is not None and report.trace is not None:
            # Queueing for disk cannot hold the router lock. Acquire the
            # receive-only mutex first so queued batches are still authenticated
            # fresh, not admitted in bulk on the basis of an old video proof.
            with recorder.receive_lock:
                with lock:
                    session = active(x_sunday_remote_peer, x_sunday_remote_session)
                    if session.trace_scope is None:
                        raise HTTPException(403, "Viewer trace unavailable")
                    if session.video is None or not session.video.can_input(x_sunday_video_generation):
                        raise HTTPException(409, "Viewer trace requires current painted video")
                    if report.reason is not None or report.windows:
                        raise HTTPException(422, "Do not mix trace and legacy summary")
                    if not session.trace_scope.frame_trace and any(
                        e.kind in FRAME_KINDS for e in report.trace.events
                    ):
                        raise HTTPException(422, "Frame trace unavailable")
                    scope = session.trace_scope
                    moment = now()
                try:
                    return recorder.accept(report.trace, scope, session.peer, session.id, moment)
                except TraceRefused as error:
                    return JSONResponse(error.response, status_code=error.status)
        with lock:
            session = active(x_sunday_remote_peer, x_sunday_remote_session)
            display_request = isinstance(action, RemoteCommand) and action.op in ("display", "displays")
            input_lease = session.video
            if video_host is not None and not display_request and (
                input_lease is None or not input_lease.can_input(x_sunday_video_generation)
                or (input_lease.backend == "minirtc" and (
                    not may_control(session.peer)
                    or current_rtc_lease(session, input_lease.generation) is not input_lease
                ))
            ):
                raise HTTPException(409, "等待本次视频的第一帧画面")
            if clock_received is not None:
                scope = session.trace_scope
                if scope is None or not scope.frame_trace or session.video is None:
                    raise HTTPException(403, "Viewer clock probe unavailable")
                if action.clockSeq is None:
                    raise HTTPException(422, "Clock sample sequence required")
                moment = now()
                if moment - scope.last_clock_probe < 2:
                    raise HTTPException(429, "Viewer clock probe rate limit")
                scope.last_clock_probe = moment
                response = {"ok": True, "clockSeq": action.clockSeq, "t1Us": clock_received, "t2Us": host_us()}
                host_trace(session, "clock-probe", session.video, clockSeq=action.clockSeq,
                           t1Us=response["t1Us"], t2Us=response["t2Us"])
                return response
            if isinstance(action, RemoteCommand) and action.op in ("video-adapt", "video-refresh"):
                lease = session.video
                if not live_video or lease is None or lease.live is None:
                    raise HTTPException(409, "Live video recovery is unavailable")
                # No monitor, geometry, keyboard or other actions share these operations.
                allowed = {"op", "fps", "targetBitrateBps", "delivery"} if action.op == "video-adapt" else {"op"}
                if action.model_fields_set - allowed:
                    raise HTTPException(422, "Unsupported live video control")
                verify_interactive_desktop(session)
                if action.op == "video-refresh":
                    lease.refresh(now())
                    host_trace(session, "refresh", lease, epoch=lease.expected_epoch)
                    return {"ok": True}
                has_rate = bool(action.model_fields_set.intersection({"fps", "targetBitrateBps"}))
                if not has_rate and action.delivery is None:
                    raise HTTPException(422, "No video rate or receiver feedback supplied")
                if "delivery" in action.model_fields_set and action.delivery is None:
                    raise HTTPException(422, "Receiver feedback must not be null")
                if action.delivery is not None and (not live_delivery or lease.first_receipt_pts_us is None):
                    raise HTTPException(409, "Receiver feedback unavailable")
                tune = {"ok": True}
                if has_rate:
                    fps = action.fps if "fps" in action.model_fields_set else session.fps
                    bitrate = (action.targetBitrateBps if "targetBitrateBps" in action.model_fields_set
                               else session.target_bitrate_bps)
                    if fps not in video_host.fps_options:
                        raise HTTPException(422, "Unsupported video rate")
                    selected = DisplaySelection(session.monitor, session.preset, fps, bitrate)
                    lease.live.adapt(selected)
                    lease.selection = selected
                    session.fps, session.target_bitrate_bps = fps, bitrate
                    host_trace(session, "adapt", lease, fps=fps, targetBitrateBps=bitrate)
                    tune.update(fps=fps, targetBitrateOverrideBps=bitrate)
                if action.delivery is not None:
                    window = action.delivery
                    tune["deliveryAccepted"] = lease.live.observe_delivery(
                        VideoDeliveryObservation(window.seq, window.windowMs, window.receivedBytes,
                                                 window.latestPtsUs, window.pressureMs),
                        proof_pts_us=lease.first_receipt_pts_us, moment=now(),
                    )
                    if lease.stage_trace is not None:
                        host_trace(session, "delivery-feedback", lease, flowTag=lease.stage_trace.flow_tag,
                                   accepted=tune["deliveryAccepted"], seq=window.seq, windowMs=window.windowMs,
                                   receivedBytes=window.receivedBytes, latestPtsUs=window.latestPtsUs,
                                   pressureMs=window.pressureMs)
                # Same geometry and wire generation. Receiver-only data never
                # renews this grant, authorizes input, or changes user settings.
                return tune
            if isinstance(action, RemoteCommand) and action.op == "viewer-diagnostics":
                if session.diagnostics_id is None:
                    raise HTTPException(403, "未启用远控诊断同步")
                if action.diagnostics is None or action.diagnostics.reason is not None:
                    raise HTTPException(422, "无效的远控诊断摘要")
                moment = now()
                if moment - session.last_diagnostics >= 3:
                    write_viewer_diagnostics(session.diagnostics_id, action.diagnostics)
                    session.last_diagnostics = moment
                return {"ok": True}
            # 说明：(只在已验证的会话中记录控制端报告的设备类别)。
            if isinstance(action, RemoteCommand) and action.op == "control-source":
                if action.deviceType is None:
                    raise HTTPException(422, "未指定控制端类型")
                session.device_type = action.deviceType
                return {"ok": True}
            # 说明：(系统动作和结束锁屏只接受当前会话的请求)。
            if isinstance(action, RemoteCommand) and action.op in ("system-action", "lock-on-exit", "session-audio"):
                verify_interactive_desktop(session)
                if action.op == "system-action":
                    if action.systemAction is None:
                        raise HTTPException(422, "请选择系统操作")
                    try:
                        system_action(action.systemAction)
                    except (OSError, RuntimeError, subprocess.SubprocessError):
                        raise HTTPException(409, "Windows 未能执行这次系统操作") from None
                    session.lock_on_exit = False
                    end_session(session.peer, "system_action")
                elif action.op == "lock-on-exit":
                    if action.lockOnExit is None:
                        raise HTTPException(422, "请指定是否在远控结束后锁屏")
                    session.lock_on_exit = action.lockOnExit
                    touch(session)
                    update_effects_timer(session)
                else:
                    if action.mute is None or action.restoreSound is None:
                        raise HTTPException(422, "请指定静音和结束后恢复声音的选项")
                    try:
                        if action.mute and session.audio_before_mute is None:
                            session.audio_before_mute = mute_audio(True)
                        elif not action.mute and session.audio_before_mute is not None:
                            mute_audio(False, session.audio_before_mute)
                            session.audio_before_mute = None
                    except (OSError, RuntimeError):
                        raise HTTPException(409, "无法更改被控端的音频输出") from None
                    session.restore_sound = action.restoreSound
                    touch(session)
                    update_effects_timer(session)
                return {"ok": True}
            if isinstance(action, RemoteCommand):
                if action.op == "keys" and (not action.keys or not set(action.keys) <= KEYS
                                            or not set(action.keys) - {"ctrl", "alt", "shift"}
                                            or len(set(action.keys)) != len(action.keys)):
                    raise HTTPException(422, "不支持这个组合键")
                if action.op == "text" and not action.text:
                    raise HTTPException(422, "没有要输入的文字")
                if action.op in POINT_OPERATIONS and action.point is None:
                    raise HTTPException(422, "请指定鼠标位置")
            point = action if isinstance(action, Click) else action.point if action.op in POINT_OPERATIONS else None
            at = None
            if point is not None:
                bounds = session.video.bounds if video_host is not None and session.video else session.bounds
                if bounds is None:
                    raise HTTPException(409, "请等第一帧画面出现")
                x, y, width, height = bounds
                at = (x + round(point.x * (width - 1)), y + round(point.y * (height - 1)))
            try:
                if isinstance(action, Click):
                    click(*at)
                elif action.op in ("display", "displays"):
                    displays = monitors()
                    if action.op == "display":
                        monitor, preset, fps = action.monitor, action.preset, session.fps
                        bitrate = session.target_bitrate_bps
                        if video_host is not None:
                            if video_host.plan_for is not None and "targetBitrateBps" in action.model_fields_set:
                                bitrate = action.targetBitrateBps
                            # A change to one setting must not reset the other settings.
                            if "monitor" not in action.model_fields_set:
                                monitor = session.monitor
                            if "preset" not in action.model_fields_set:
                                preset = session.preset
                            if action.fps is not None:
                                if action.fps not in video_host.fps_options:
                                    raise HTTPException(422, "当前电脑不支持所选帧率")
                                fps = action.fps
                        if monitor is not None and not any(item["id"] == monitor for item in displays):
                            raise HTTPException(409, "该显示器已断开")
                        selected = DisplaySelection(monitor, preset, fps, bitrate)
                        if video_host is not None and video_host.plan_for is not None:
                            display_plan(displays, selected)
                        if monitor != session.monitor:
                            session.bounds = None
                        if session.video is not None and session.video.selection != selected:
                            retire_video(session, session.video, "display-change")
                            session.video = None
                        session.monitor, session.preset, session.fps, session.target_bitrate_bps = selected
                        touch(session)
                    response = {"displays": displays, "monitor": session.monitor, "preset": session.preset}
                    if video_host is not None:
                        response |= {"fps": session.fps, "fpsOptions": list(video_host.fps_options)}
                        if video_host.plan_for is not None:
                            selected = DisplaySelection(session.monitor, session.preset, session.fps, session.target_bitrate_bps)
                            response |= {"targetBitrateOverrideBps": session.target_bitrate_bps,
                                         "captureProfile": display_plan(displays, selected, required=False)}
                    return response
                else:
                    command(action, at)
            except (OSError, RuntimeError):
                end_session(x_sunday_remote_peer, "desktop_unavailable")
                raise HTTPException(409, "电脑桌面不可用，请重新连接") from None
            touch(session)
            return {"ok": True}

    @router.get("/local")
    def host_status(x_sunday_local_host: str = Header(default="")):
        check_secret(x_sunday_local_host)
        with lock:
            prune()
            return {
                "active": next((s.view() | {"peer": s.peer, "deviceType": s.device_type} for s in sessions.values() if s.state == "active"), None),
            }

    @router.post("/local")
    def host_decision(decision: Decision, x_sunday_local_host: str = Header(default="")):
        nonlocal recent_retirement
        check_secret(x_sunday_local_host)
        with lock:
            prune()
            session = next((s for s in sessions.values() if s.id == decision.id), None)
            if session is None:
                if (not decision.allow and recent_retirement is not None
                        and recent_retirement[2] == decision.id):
                    recent_retirement = None  # An explicit local denial overrides elapsed retirement.
                raise HTTPException(404, "该会话已结束")
            if decision.allow:
                raise HTTPException(400, "已配对设备无需单次授权")
            end_session(session.peer, "local_stop")
            return {"state": "ended"}

    if crossdesk_pairing is not None:
        # No old frame renderer, media listener route, or request for legacy
        # input is mounted in this profile. Existing pairing/session UI stays.
        kept = {"request", "state", "stop", "local"}
        if crossdesk_owner is not None:
            kept.update({"crossdesk-native-host", "crossdesk-native-pairs",
                         "crossdesk-native-bound", "crossdesk-native-input-scope"})
        if managed_crossdesk:
            kept.update({"crossdesk-managed-target", "crossdesk-managed-bind"})
        else:
            kept.add("crossdesk-paired-join")
            if crossdesk_owner is not None:
                kept.update({"crossdesk-native-enroll", "crossdesk-native-bind", "crossdesk-verified-intent"})
        router.routes[:] = [route for route in router.routes
                            if route.path.rsplit("/", 1)[-1] in kept]
    return router
