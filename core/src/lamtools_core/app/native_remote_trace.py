"""Bounded, optional diagnostics for an already-authorized native media grant.

Nothing in this module grants control, renews an authorization, or reads user
content. The caller runs it under the existing router lock after its checks.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import queue
import re
import threading
import time
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from lamtools_core import __version__ as CORE_PACKAGE_VERSION

TRACE_VERSION = 1
FRAME_TRACE_VERSION = 1
MAX_SAFE_INTEGER = 9_007_199_254_740_991
FRAME_TRACE_ROWS = 16
TRACE_BYTES = 8 * 1024
TRACE_RESUME_WINDOW = 600.0
TRACE_RETAINED = 32
TRACE_HOST_QUEUE = 1024
TRACE_ROLL_BYTES = 24 * 1024 * 1024
TRACE_ROLL_FILES = 3
TRACE_BURST = 4.0
TRACE_RATE = 2.0

TraceKind = Literal[
    "session-open", "session-close", "stream-open", "stream-close",
    "first-frame-decoded", "first-frame-drawn", "draw-ack", "pressure",
    "adapt-request", "adapt-result", "refresh-request", "refresh-result",
    "stale-frame-drop", "refresh-keyframe-drawn", "recovery-wait",
    "recovery-state", "input-gate", "notice", "decode-error", "transport-error", "metrics", "buffer-loss",
    "frame-batch", "clock-sync", "native-recv-batch", "native-clock", "media-route", "render-size",
]


def core_build_metadata() -> dict[str, str]:
    # Use the version of this source package, not ambient pip metadata from a
    # differently installed SDK. The release/candidate launcher may additionally
    # pin a verified commit/content digest distinct from the nominal version.
    build = {"coreVersion": CORE_PACKAGE_VERSION}
    revision = os.environ.get("SUNDAY_BUILD_REVISION", "")
    if re.fullmatch(r"[0-9a-fA-F]{7,64}", revision):
        build["coreRevision"] = revision.lower()
    return build


def utc_milliseconds() -> int:
    return time.time_ns() // 1_000_000


class ViewerDiagnosticWindow(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    sequence: int = Field(ge=1, le=100_000)
    windowMs: int = Field(ge=1, le=60_000)
    received: int = Field(ge=0, le=6000)
    decoded: int = Field(ge=0, le=6000)
    drawn: int = Field(ge=0, le=6000)
    bytes: int = Field(ge=0, le=1_000_000_000)
    arrivalLagP95Ms: int | None = Field(default=None, ge=0, le=60_000)
    decodeP95Ms: int | None = Field(default=None, ge=0, le=60_000)
    drawP95Ms: int | None = Field(default=None, ge=0, le=60_000)
    frameLagP95Ms: int | None = Field(default=None, ge=0, le=60_000)
    roundTripMs: int | None = Field(default=None, ge=0, le=60_000)


class ViewerTraceBuild(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    name: str | None = Field(
        default=None, max_length=48,
        pattern=r"^(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})(-[A-Za-z0-9]+([.-][A-Za-z0-9]+)*)?(\+[A-Za-z0-9]+([.-][A-Za-z0-9]+)*)?$",
    )
    code: int | None = Field(default=None, ge=0, le=2_147_483_647)


ClockTick = Annotated[int, Field(ge=0, le=MAX_SAFE_INTEGER)]
FrameByteCount = Annotated[int, Field(ge=0, le=2 * 1024 * 1024)]
FrameFlags = Annotated[int, Field(ge=0, le=65_535)]
ViewerFrameRow = tuple[ClockTick, ClockTick | None, ClockTick | None, ClockTick | None,
                       ClockTick | None, FrameByteCount | None, FrameFlags]
ViewerClock = tuple[ClockTick, ClockTick, ClockTick, ClockTick]
NativeReceiveRow = tuple[ClockTick, ClockTick, FrameByteCount]
FRAME_KINDS = frozenset({"frame-batch", "clock-sync", "native-recv-batch", "native-clock", "media-route", "render-size"})


class ViewerTraceEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    seq: int = Field(ge=1, le=2_147_483_647)
    tMs: int = Field(ge=0, le=604_800_000)
    stream: int = Field(ge=0, le=4_294_967_295)
    kind: TraceKind
    code: int | None = Field(default=None, ge=0, le=65_535)
    ms: int | None = Field(default=None, ge=0, le=86_400_000)
    value: int | None = Field(default=None, ge=-2_147_483_647, le=2_147_483_647)
    aux: int | None = Field(default=None, ge=-2_147_483_647, le=2_147_483_647)
    window: ViewerDiagnosticWindow | None = None

    flowTag: str | None = Field(default=None, pattern=r"^[a-f0-9]{24}$")
    # JSON arrays become immutable fixed column tuples after validation.
    rows: list[ViewerFrameRow] | None = Field(default=None, max_length=FRAME_TRACE_ROWS)
    nativeRows: list[NativeReceiveRow] | None = Field(default=None, max_length=FRAME_TRACE_ROWS)
    clock: ViewerClock | None = None

    @model_validator(mode="before")
    @classmethod
    def fixed_json_arrays(cls, value):
        if not isinstance(value, dict):
            return value
        data = dict(value)
        for field in ("rows", "nativeRows"):
            rows = data.get(field)
            if isinstance(rows, list) and len(rows) <= FRAME_TRACE_ROWS:
                data[field] = [tuple(row) if isinstance(row, list) else row for row in rows]
        if isinstance(data.get("clock"), list):
            data["clock"] = tuple(data["clock"])
        return data

    @model_validator(mode="after")
    def validate_kind_payload(self):
        if self.window is not None and self.kind != "metrics":
            raise ValueError("only metrics can contain a metric window")
        needs_flow = self.kind in ("frame-batch", "native-recv-batch", "native-clock", "media-route")
        if (needs_flow and self.flowTag is None) or (
            self.flowTag is not None and not (needs_flow or self.kind in ("render-size", "clock-sync"))
        ):
            raise ValueError("flow tag required on native/video event only")
        if self.kind == "frame-batch":
            if not self.rows:
                raise ValueError("frame batches require a flow tag and frame rows")
            if len({row[0] for row in self.rows}) != len(self.rows):
                raise ValueError("duplicate frame trace row")
            for row in self.rows:
                observed = [t for t in row[1:5] if t is not None]
                if any(a > b for a, b in zip(observed, observed[1:])):
                    raise ValueError("viewer frame stages not chronological")
        elif self.rows is not None:
            raise ValueError("frame fields on non-frame event")
        if self.kind == "native-recv-batch":
            if not self.nativeRows or len({row[0] for row in self.nativeRows}) != len(self.nativeRows):
                raise ValueError("invalid native receive rows")
        elif self.nativeRows is not None:
            raise ValueError("native receive rows on other event")
        if self.kind in ("clock-sync", "native-clock"):
            if self.clock is None or self.clock[0] > self.clock[3] or self.clock[1] > self.clock[2]:
                raise ValueError("invalid four-timestamp clock probe")
            if self.kind == "native-clock" and self.clock[1] != self.clock[2]:
                raise ValueError("native clock event uses one sample")
        elif self.clock is not None:
            raise ValueError("clock fields on non-clock event")
        if self.kind == "media-route" and (self.code not in (0,1,2,3) or (self.value is not None and self.value < 0)):
            raise ValueError("invalid media route")
        if self.kind == "render-size" and not (0 < (self.value or 0) <= 16_384 and 0 < (self.aux or 0) <= 16_384):
            raise ValueError("invalid rendered frame dimensions")
        return self


class ViewerTrace(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    version: Literal[1]
    traceId: str = Field(pattern=r"^[0-9a-f]{32}$")
    clientBuild: ViewerTraceBuild | None = None
    events: list[ViewerTraceEvent] = Field(max_length=32)
    lostBefore: int | None = Field(default=None, ge=1, le=2_147_483_647)
    final: Literal[True] | None = None
    resume: Literal[True] | None = None

    @model_validator(mode="before")
    @classmethod
    def validate_payload_size(cls, value):
        # Only this typed envelope counts toward the trace batch budget. The
        # authenticated bridge independently caps its entire JSON RPC body.
        if isinstance(value, dict):
            if type(value.get("version")) is not int:
                raise ValueError("version must be an integer")
            for key in ("final", "resume"):
                if key in value and value[key] is not True:
                    raise ValueError("optional trace flags must be true")
            if (len(json.dumps(value, ensure_ascii=True, separators=(",", ":"))) > TRACE_BYTES):
                raise ValueError("trace batch too large")
        return value

    @model_validator(mode="after")
    def validate_order(self):
        if not self.events and self.final is not True:
            raise ValueError("empty trace batch")
        if self.events and self.lostBefore is not None and self.lostBefore > self.events[0].seq:
            raise ValueError("invalid trace loss boundary")
        for previous, event in zip(self.events, self.events[1:]):
            if event.seq != previous.seq + 1 or event.tMs < previous.tMs:
                raise ValueError("noncontiguous trace batch")
        return self


@dataclass
class TraceScope:
    run: str
    opened: float
    stream: int = 0
    primary: str | None = None
    credits: float = TRACE_BURST
    credit_time: float | None = None
    closed: float | None = None
    revoked: bool = False
    frame_trace: bool = False
    last_clock_probe: float = float("-inf")

    def consume(self, moment: float) -> bool:
        if self.credit_time is not None:
            self.credits = min(TRACE_BURST, self.credits + TRACE_RATE * max(0.0, moment - self.credit_time))
        self.credit_time = moment
        if self.credits < 1.0:
            return False
        self.credits -= 1.0
        return True


@dataclass
class _Report:
    owner: str
    grant: str
    scope: TraceScope
    highest: int = 0
    last_time_ms: int = 0
    final: bool = False


class TraceRefused(Exception):
    def __init__(self, status: int, reason: str, **data):
        self.status = status
        self.response = {"ok": False, "traceError": reason, **data}


class DiagnosticRecorder:
    """Grant-local recording and narrowly scoped resume; no persistent credentials."""

    def __init__(self, log: logging.Logger, append_path: Path | None = None):
        self._reports: dict[str, _Report] = {}
        self._log = log
        self._append_path = append_path
        self.receive_lock = threading.Lock()  # serialize viewer batches, never acquired by the media path
        self._writer_lock = threading.Lock()
        self._host_records: queue.Queue[dict] = queue.Queue(TRACE_HOST_QUEUE)
        self._worker: threading.Thread | None = None
        self._overflow_lock = threading.Lock()
        self._losses: dict[str, dict] = {}
        self._loss_overflow = 0

    def _emit(self, record: dict):
        body = json.dumps(record, ensure_ascii=True, separators=(",", ":"))
        if self._append_path is None:
            self._log.warning("native_media_%s_trace %s", record["source"], body)
            return
        path = self._append_path
        with self._writer_lock:
            # Only this diagnostics writer rotates these files. Disk I/O never
            # runs under the media/router lock or on the media producer thread.
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size + len(body) + 1 > TRACE_ROLL_BYTES:
                for index in range(TRACE_ROLL_FILES - 1, 0, -1):
                    previous = path if index == 1 else path.with_suffix(f".{index-1}.jsonl")
                    if previous.exists():
                        previous.replace(path.with_suffix(f".{index}.jsonl"))
            # Close and flush before ACK; failure keeps the sequence uncommitted.
            with path.open("a", encoding="ascii", newline="\n") as output:
                output.write(body + "\n")
                output.flush()

    def _emit_host(self, record: dict, failed_count: int) -> int:
        try:
            if failed_count:
                record["droppedHostRecordsOnStorageFailure"] = failed_count
            self._emit(record)
            return 0
        except OSError:
            # Do not hold media for a failed storage device. Record the
            # boundary using the local fallback logger at most once per outage.
            if failed_count == 0:
                self._log.warning("native_media_host_trace_storage_unavailable")
            missed = record.get("value", 1) if record["kind"] == "buffer-loss" else 1
            return failed_count + missed

    def _drain(self):
        failed = 0
        while True:
            try:
                record = self._host_records.get(timeout=0.25)
            except queue.Empty:
                # This is separately bounded and drains even if the final
                # host event of a grant had no room in the normal host queue.
                with self._overflow_lock:
                    losses, self._losses = self._losses, {}
                    overflow, self._loss_overflow = self._loss_overflow, 0
                for loss in losses.values():
                    failed = self._emit_host(loss, failed)
                if overflow:
                    failed = self._emit_host({"source": "host", "version": TRACE_VERSION, "stream": 0,
                                              "kind": "buffer-loss", "value": overflow, "utcMs": utc_milliseconds(),
                                              "reason": "host-overflow-not-correlated"}, failed)
                continue
            try:
                failed = self._emit_host(record, failed)
            finally:
                self._host_records.task_done()

    def host(self, scope: TraceScope | None, moment: float, kind: str, *, stream: int = 0, **fields):
        if scope is None:
            return
        if self._worker is None:
            self._worker = threading.Thread(target=self._drain, daemon=True, name="sunday-host-video-trace")
            self._worker.start()
        record = {"source": "host", "version": TRACE_VERSION, "run": scope.run,
                  "utcMs": utc_milliseconds(), "hostUs": time.monotonic_ns() // 1_000, "tMs": max(0, round((moment - scope.opened) * 1000)),
                  "stream": stream, "kind": kind, **fields}
        # Opt-in capture does not intentionally sample any defined stage. Mark
        # overload explicitly rather than freezing video if storage falls behind.
        try:
            self._host_records.put_nowait(record)
        except queue.Full:
            with self._overflow_lock:
                loss = self._losses.get(scope.run)
                if loss is not None:
                    loss["value"] += 1
                    loss["lostFrames"] += len(record.get("rows", ()))
                    loss["lastTMs"] = record["tMs"]
                elif len(self._losses) < TRACE_RETAINED:
                    self._losses[scope.run] = {
                        "source": "host", "version": TRACE_VERSION, "run": scope.run,
                        "stream": 0, "utcMs": record["utcMs"], "tMs": record["tMs"], "lastTMs": record["tMs"],
                        "kind": "buffer-loss", "value": 1, "reason": "host-queue-full",
                        "lostFrames": len(record.get("rows", ())),
                    }
                else:
                    self._loss_overflow += 1

    def _prune(self, moment: float):
        for trace_id, item in list(self._reports.items()):
            closed = item.scope.closed
            if item.scope.revoked or (closed is not None and moment - closed >= TRACE_RESUME_WINDOW):
                self._reports.pop(trace_id, None)

    @staticmethod
    def close(scope: TraceScope | None, moment: float, *, revoke: bool):
        if scope is not None:
            scope.closed = moment
            scope.revoked = revoke

    def accept(self, trace: ViewerTrace, scope: TraceScope, owner: str, grant: str, moment: float) -> dict:
        self._prune(moment)
        item = self._reports.get(trace.traceId)
        new = item is None
        if new:
            if trace.resume or scope.primary is not None:
                raise TraceRefused(409, "trace-unavailable")
            item = _Report(owner, grant, scope)
            if not trace.events or (
                trace.events[0].seq == 1 and trace.events[0].kind != "session-open"
            ):
                raise TraceRefused(409, "trace-opening-required")
        elif item.owner != owner or (
            (item.grant != grant) != (trace.resume is True)
        ) or (item.grant != grant and item.scope.closed is None):
            raise TraceRefused(409, "trace-unavailable")

        acknowledged = item.highest
        events = [event for event in trace.events if event.seq > acknowledged]
        # Process a lost prefix, never infer a loss from an out-of-order delivery.
        first = events[0].seq if events else acknowledged + 1
        gap = None
        if first > acknowledged + 1:
            if trace.lostBefore != first:
                raise TraceRefused(409, "sequence-gap", traceAck=acknowledged, traceNeed=acknowledged + 1)
            gap = {"from": acknowledged + 1, "to": first - 1}
        if not events and trace.lostBefore is not None and trace.lostBefore > acknowledged + 1:
            raise TraceRefused(409, "sequence-gap", traceAck=acknowledged, traceNeed=acknowledged + 1)
        if events and events[0].tMs < item.last_time_ms:
            raise TraceRefused(409, "trace-time-order", traceAck=acknowledged)
        if trace.final and trace.events and trace.events[-1].seq < acknowledged and not item.final:
            raise TraceRefused(409, "trace-final-order", traceAck=acknowledged)
        if events and item.final:
            raise TraceRefused(409, "trace-finalized", traceAck=acknowledged)
        result = {"ok": True, "traceAck": acknowledged, "traceRun": item.scope.run}
        if not events and (not trace.final or item.final):
            return result
        if not scope.consume(moment):
            raise TraceRefused(429, "trace-rate", traceAck=acknowledged)
        record = {"source": "viewer", "version": TRACE_VERSION, "run": item.scope.run,
                  "acceptedRun": scope.run, "traceIdHash": sha256(trace.traceId.encode("ascii")).hexdigest()[:16],
                  "utcMs": utc_milliseconds(), "tMs": max(0, round((moment - scope.opened) * 1000)),
                  "events": [event.model_dump(exclude_none=True) for event in events]}
        if trace.clientBuild is not None:
            record["clientBuild"] = trace.clientBuild.model_dump(exclude_none=True)
        if gap is not None:
            record["lost"] = gap
            result["traceLost"] = gap
        if trace.final is not None:
            record["final"] = True
        try:
            self._emit(record)
        except OSError:
            raise TraceRefused(503, "trace-storage", traceAck=acknowledged) from None
        if new:
            if len(self._reports) >= TRACE_RETAINED:
                oldest = min(
                    ((key, previous.scope.closed) for key, previous in self._reports.items() if previous.scope.closed is not None),
                    key=lambda entry: entry[1], default=None,
                )
                if oldest is not None:
                    self._reports.pop(oldest[0], None)
            self._reports[trace.traceId] = item
            scope.primary = trace.traceId
        if events:
            item.highest = events[-1].seq
            item.last_time_ms = events[-1].tMs
            result["traceAck"] = item.highest
        item.final |= trace.final is True
        return result
