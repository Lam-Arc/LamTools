"""Product candidate: frame proof inside an already authorized Sunday session.

This module has no listener or trust store. The existing host supplies the
live paired-device authorization and the local media producer. Its proof is
a protocol receipt, not an assertion that a hostile client actually rendered.
"""

from __future__ import annotations

import base64
import hmac
import secrets
import struct
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Literal, NamedTuple, TYPE_CHECKING

if TYPE_CHECKING:
    from .native_media_stage_trace import HostFrameTrace

from .native_frame_admission import FrameDeliveryBudget, VideoDeliveryObservation

MAX_FRAME_BYTES = 2 * 1024 * 1024
FRAME_HEADER = struct.Struct(">4sIQB16s")
MEDIA_TYPE = "application/vnd.sunday.video-v2"
Trim = tuple[int, int, int, int]
VIDEO_FPS_OPTIONS = (15, 30, 60)


class DisplaySelection(NamedTuple):
    monitor: int | None
    preset: str
    fps: int = 30
    target_bitrate_bps: int | None = None


@dataclass(frozen=True)
class RtcCaptureMonitor:
    """Private, immutable monitor geometry issued by the local Core broker."""

    device: str
    left: int
    top: int
    width: int
    height: int
    video_width: int
    video_height: int

    def __post_init__(self):
        i32_min, i32_max = -(1 << 31), (1 << 31) - 1
        if (not isinstance(self.device, str) or not self.device.strip()
                or "\0" in self.device or len(self.device) > 31):
            raise ValueError("invalid monitor device")
        if any(type(v) is not int or not i32_min <= v <= i32_max for v in (self.left, self.top)):
            raise ValueError("invalid monitor origin")
        if any(type(v) is not int or not 0 < v <= i32_max
               for v in (self.width, self.height, self.video_width, self.video_height)):
            raise ValueError("invalid monitor dimensions")
        if (self.left + self.width > i32_max or self.top + self.height > i32_max
                or self.video_width % 2 or self.video_height % 2):
            raise ValueError("invalid monitor extent or video geometry")

    def broker_fields(self) -> dict:
        return {
            "device": self.device, "left": self.left, "top": self.top,
            "width": self.width, "height": self.height,
            "videoWidth": self.video_width, "videoHeight": self.video_height,
        }


@dataclass(frozen=True)
class EncodedPicture:
    data: bytes
    time_us: int
    key: bool
    bounds: Trim
    # Local producer epoch only. Never serialized or accepted from the peer.
    recovery_epoch: int = 0

    def wire(self, receipt: bytes = bytes(16)) -> bytes:
        if not 0 < len(self.data) <= MAX_FRAME_BYTES or not 0 <= self.time_us < (1 << 64):
            raise ValueError("invalid encoded picture")
        return FRAME_HEADER.pack(b"SCV2", len(self.data), self.time_us, self.key, receipt) + self.data


MAX_CLIPBOARD_UTF8 = 1536


@dataclass(frozen=True)
class NativeClipboard:
    authorize: Callable[[str], bool]
    ensure_desktop: Callable[[], None]
    read_text: Callable[[], str | None]
    write_text: Callable[[str, Callable[[], bool]], None]


class LiveVideoControl:
    """One producer and one bounded control slot per authorized media lease."""
    def __init__(self, selection: DisplaySelection, *, delivery_feedback: bool = False):
        self._value = (selection, 0)
        self._lock = threading.Lock()
        self._delivery = FrameDeliveryBudget() if delivery_feedback else None

    def snapshot(self) -> tuple[DisplaySelection, int]:
        with self._lock:
            return self._value

    def adapt(self, selection: DisplaySelection) -> None:
        with self._lock:
            self._value = (selection, self._value[1])

    def refresh(self) -> int:
        with self._lock:
            selection, epoch = self._value
            self._value = (selection, epoch + 1)
            if self._delivery is not None:
                self._delivery.on_refresh()
            return epoch + 1

    @property
    def delivery_enabled(self) -> bool:
        return self._delivery is not None

    def admit_raw(self, moment: float, *, urgent: bool) -> bool:
        if self._delivery is None:
            return True
        with self._lock:
            return self._delivery.admit(moment, urgent=urgent)

    def note_encoded(self, data_bytes: int, key: bool, moment: float):
        if self._delivery is not None:
            with self._lock:
                self._delivery.note_encoded(data_bytes, key=key, moment=moment)

    def note_wire_pts(self, pts_us: int):
        if self._delivery is not None:
            with self._lock:
                self._delivery.note_issued(pts_us)

    def observe_delivery(self, report: VideoDeliveryObservation, *, proof_pts_us: int, moment: float) -> bool:
        if self._delivery is None:
            return False
        with self._lock:
            return self._delivery.observe(report, moment=moment, proof_pts_us=proof_pts_us)

    def delivery_summary(self, moment: float) -> dict | None:
        if self._delivery is None:
            return None
        with self._lock:
            return self._delivery.summary(moment)


@dataclass(frozen=True)
class NativeMediaHost:
    # This must check the live remote-control capability in the existing trust
    # boundary; being recognized for messaging/file transfer is not sufficient.
    authorize_control: Callable[[str], bool]
    frames: Callable[[DisplaySelection, threading.Event], Iterator[EncodedPicture]]
    fps_options: tuple[int, ...] = (30,)
    plan_for: Callable[[int, int, DisplaySelection], dict] | None = None
    clipboard: NativeClipboard | None = None
    ensure_desktop: Callable[[], None] | None = None
    live_frames: Callable[[DisplaySelection, threading.Event, LiveVideoControl], Iterator[EncodedPicture]] | None = None
    stage_frames: Callable[[DisplaySelection, threading.Event, LiveVideoControl | None, HostFrameTrace],
                           Iterator[EncodedPicture]] | None = None
    delivery_feedback: bool = False

    def __post_init__(self):
        if (not self.fps_options or len(set(self.fps_options)) != len(self.fps_options)
                or any(fps not in VIDEO_FPS_OPTIONS for fps in self.fps_options)):
            raise ValueError("invalid host video frame-rate options")

    @property
    def default_fps(self) -> int:
        return 30 if 30 in self.fps_options else self.fps_options[0]


RtcPresentationMode = Literal["view", "control"]


@dataclass(frozen=True)
class RtcPresentationReady:
    view_generation: str
    input_generation: str | None


@dataclass
class VideoLease:
    selection: DisplaySelection
    generation: str = field(default_factory=lambda: secrets.token_urlsafe(16))
    stop: threading.Event = field(default_factory=threading.Event)
    first_receipt: bytes | None = None
    rendered: bool = False
    bounds: Trim | None = None
    live: LiveVideoControl | None = None
    expected_epoch: int = 0
    previous_receipt: tuple[bytes, float] | None = None
    input_generation: str | None = None
    first_receipt_pts_us: int | None = None
    # Local diagnostics metadata, never encoded or used as proof.
    trace_ordinal: int = 0
    trace_closed: bool = False
    stage_trace: HostFrameTrace | None = None
    backend: Literal["encoded", "minirtc"] = "encoded"
    rtc_capture_monitor: RtcCaptureMonitor | None = None
    # Native presentation is independent of the encoded first-frame token.
    rtc_challenge_sent: bool = False
    rtc_presentation_challenge: tuple[bytes, float, RtcPresentationMode] | None = None
    rtc_view_generation: str | None = None
    rtc_input_generation: str | None = None
    rtc_present_seq: int = 0
    rtc_present_at: float | None = None

    def rtc_challenge(self, moment: float, mode: RtcPresentationMode) -> str | None:
        if (self.backend != "minirtc" or self.stop.is_set()
                or self.rtc_capture_monitor is None or self.rtc_challenge_sent):
            return None
        nonce = secrets.token_bytes(16)
        if not any(nonce):
            return None
        self.rtc_challenge_sent = True
        self.rtc_presentation_challenge = nonce, moment, mode
        return nonce.hex()

    def confirm_rtc_presentation(
        self, generation: str, challenge: str, moment: float, mode: RtcPresentationMode,
    ) -> RtcPresentationReady | None:
        # Only the broker's typed, authenticated same-connection proof lane
        # calls this, after Android's current native Surface witness. This
        # authenticates the current lease, not the eyes of a hostile client.
        pending = self.rtc_presentation_challenge
        monitor = self.rtc_capture_monitor
        if (self.backend != "minirtc" or self.stop.is_set() or self.rendered
                or monitor is None or pending is None
                or not hmac.compare_digest(self.generation, generation)):
            return None
        nonce, issued, approved_mode = pending
        if not 0 <= moment - issued <= 5:
            self.rtc_presentation_challenge = None
            return None
        if mode != approved_mode or not hmac.compare_digest(nonce.hex(), challenge):
            return None
        view_generation = secrets.token_urlsafe(16)
        control_generation = secrets.token_urlsafe(16) if mode == "control" else None
        if self.generation in (view_generation, control_generation) or view_generation == control_generation:
            return None
        self.rtc_presentation_challenge = None
        self.rtc_view_generation = view_generation
        self.rtc_input_generation = control_generation
        self.rtc_present_seq = 1  # The first Surface witness is already consumed.
        self.rtc_present_at = moment
        self.bounds = (monitor.left, monitor.top, monitor.width, monitor.height)
        self.rendered = True
        return RtcPresentationReady(view_generation, control_generation)

    def rtc_presentation_heartbeat(
        self, generation: str, view_generation: str, sequence: int, moment: float,
    ) -> Literal["renewed", "invalid", "too-soon"]:
        # Only a NEW trusted Surface witness on the same broker receipt lane
        # can reach here. No playback timer, input, or network IO mints it.
        previous = self.rtc_present_at
        if (self.backend != "minirtc" or self.stop.is_set() or not self.rendered
                or self.rtc_view_generation is None or previous is None
                or not hmac.compare_digest(self.generation, generation)
                or not hmac.compare_digest(self.rtc_view_generation, view_generation)
                or sequence <= self.rtc_present_seq or moment < previous):
            return "invalid"
        if moment - previous < 1:
            return "too-soon"
        self.rtc_present_seq = sequence
        self.rtc_present_at = moment
        return "renewed"

    def refresh(self, moment: float) -> None:
        if self.live is None or not self.rendered or self.first_receipt is None or self.stop.is_set():
            raise ValueError("no active verified video")
        self.expected_epoch = self.live.refresh()
        # An already in-flight heartbeat may arrive after this RPC. It gets no
        # authorization, progress, idle extension or hard-expiry side effect.
        self.previous_receipt = self.first_receipt, moment + 8.0
        self.first_receipt = None
        self.first_receipt_pts_us = None
        self.rendered = False

    def obsolete_heartbeat(self, generation: str, receipt: str, moment: float) -> bool:
        old = self.previous_receipt
        return bool(not self.stop.is_set() and old and moment <= old[1]
                    and hmac.compare_digest(self.generation.encode(), generation.encode())
                    and hmac.compare_digest(old[0].hex(), receipt))

    def packet(self, picture: EncodedPicture) -> bytes | None:
        if self.backend != "encoded":
            return None
        # Never unite input against two desktop coordinate spaces.
        if self.bounds is not None and self.bounds != picture.bounds:
            raise ValueError("display geometry changed")
        # A keyframe already buffered before refresh is not a fresh proof.
        if self.live is not None and picture.recovery_epoch != self.expected_epoch:
            return None
        if self.first_receipt is None:
            if not picture.key:
                return None
            token = secrets.token_bytes(16)
            packet = picture.wire(token)
            self.first_receipt = token
            self.first_receipt_pts_us = picture.time_us
            self.bounds = picture.bounds
            return packet
        return picture.wire()

    def confirm(self, generation: str, receipt: str) -> bool:
        if (self.backend != "encoded" or self.stop.is_set()
                or not hmac.compare_digest(self.generation.encode(), generation.encode())):
            return False
        token = self.first_receipt
        if token is None or not hmac.compare_digest(token.hex(), receipt):
            return False
        if self.expected_epoch and not self.rendered:
            # Old clicks may have been in flight when input was paused. Reuse
            # the current 22-character header, not the wire generation, as the
            # per-fresh-paint fence. This proof never authorizes another lease.
            self.input_generation = base64.urlsafe_b64encode(token).rstrip(b"=").decode("ascii")
        self.rendered = True
        return True

    def can_input(self, generation: str) -> bool:
        if self.backend == "minirtc":
            token = self.rtc_input_generation
            return (self.rendered and not self.stop.is_set() and token is not None
                    and hmac.compare_digest(token.encode(), generation.encode()))
        return self.rendered and not self.stop.is_set() and hmac.compare_digest((self.input_generation or self.generation).encode(), generation.encode())

    def retire(self) -> None:
        self.stop.set()
        self.rendered = False
        self.rtc_presentation_challenge = None
        self.rtc_view_generation = None
        self.rtc_input_generation = None
        self.rtc_present_at = None
