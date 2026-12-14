"""Opt-in Core stage spans for the existing authorized SCV2 stream.

All payload metadata comes from the production capture/encode/output edges.
No new sampler reads a monitor. Only timestamps, dimensions and counts are kept.
"""
from __future__ import annotations

import hashlib
import threading
import time
from collections.abc import Callable

from .native_remote_trace import FRAME_TRACE_ROWS


def host_us() -> int:
    return time.monotonic_ns() // 1_000


def flow_tag(generation: str) -> str:
    return hashlib.sha256(("sunday-trace-flow-v1:" + generation).encode("ascii")).hexdigest()[:24]


class HostFrameTrace:
    """One bounded tracker per physical stream; writer submission is nonblocking.

    Submission provenance is keyed by *input* PTS until an actual encoded AU
    supplies its output PTS. This handles transforms returning a previous
    input's frame or no callback at all without inventing timings.
    """

    def __init__(self, generation: str, write: Callable[..., None]):
        self.flow_tag = flow_tag(generation)
        self.write = write
        self.lock = threading.Lock()
        self.closed = False
        self.current: dict | None = None
        self.pending: dict[int, dict] = {}
        self.ready: dict[int, dict] = {}
        self.rows: list[dict] = []
        self.first_row_us = 0
        self.last_capture_path: tuple | None = None
        self.encoder: str | None = None
        self.last_frame_seq: int | None = None
        self.last_wire_seq: int | None = None
        self.counts = {
            "captures": 0, "submitted": 0, "encoded": 0, "emitted": 0, "wireBytes": 0,
            "discarded": 0, "missingInputSpans": 0, "noOutput": 0, "probeErrors": 0, "rawSkipped": 0,
        }

    def _event(self, kind: str, **fields):
        try:
            self.write(kind, flowTag=self.flow_tag, **fields)
        except Exception:
            # A tracing sink is not part of media readiness.
            self.counts["probeErrors"] += 1

    def skipped_raw(self):
        # No frameSeq exists before capture. Count these policy decisions
        # separately from codec, emission or receiver omissions.
        with self.lock:
            if not self.closed:
                self.counts["rawSkipped"] += 1

    def begin_capture(self):
        with self.lock:
            if self.closed:
                return
            self.counts["captures"] += 1
            self.current = {"captureOrdinal": self.counts["captures"], "captureStartUs": host_us()}

    def capture_path(self, source: str, cached: bool | None = None, reason: str | None = None):
        with self.lock:
            if self.closed:
                return
            if self.current is not None:
                self.current["captureBackend"] = source
                if cached is not None:
                    self.current["captureCached"] = cached
                else:
                    self.current.pop("captureCached", None)
            path = source, reason
            if self.last_capture_path != path:
                self.last_capture_path = path
                self._event("capture-path", backend=source, reason=reason)

    def grabbed(self, width: int, height: int):
        with self.lock:
            if self.current is not None:
                self.current.update(captureEndUs=host_us(), sourceWidth=width, sourceHeight=height)

    def producer_capture_return(self, width: int, height: int):
        """Backstop header for capture fixtures/fallbacks without an internal grab stamp."""
        with self.lock:
            if self.current is not None:
                self.current["captureReturnUs"] = host_us()
                self.current.setdefault("sourceWidth", width)
                self.current.setdefault("sourceHeight", height)

    def wrapped(self):
        with self.lock:
            if self.current is not None:
                self.current["wrapEndUs"] = host_us()

    def plan(self, width: int, height: int, fps: int, bitrate: int, *, gpu: bool, encoder: str,
             ready_us: int, setup_us: int, preprocess_choice: str):
        with self.lock:
            if self.closed:
                return
            self.encoder = encoder
            self._event("encoder-profile", outputWidth=width, outputHeight=height, targetFps=fps,
                        targetBitrateBps=bitrate, preprocessor="d3d11" if gpu else "pillow",
                        encoder=encoder, setupStartUs=setup_us, setupDoneUs=ready_us,
                        preprocessorChoice=preprocess_choice)

    def begin_prepare(self, width: int, height: int, fps: int, bitrate: int, *, gpu: bool):
        with self.lock:
            if self.current is not None:
                self.current.update(prepareStartUs=host_us(), outputWidth=width, outputHeight=height,
                                    targetFps=fps, targetBitrateBps=bitrate,
                                    preprocessor="d3d11" if gpu else "pillow", encoder=self.encoder)

    def finish_prepare(self):
        with self.lock:
            if self.current is not None:
                self.current["prepareDoneUs"] = host_us()

    def submit(self, pts_us: int, request_key: bool):
        with self.lock:
            if self.closed or self.current is None:
                return
            self.counts["submitted"] += 1
            self.current.update(frameSeq=pts_us, encodeCallUs=host_us(), keyRequested=request_key)
            if len(self.pending) >= 64:
                old = next(iter(self.pending))
                self._finalize(self.pending.pop(old), "lost-input-provenance")
            self.pending[pts_us] = self.current
            self.current = None

    def native_submit(self, pts_us: int):
        # Call time at the actual C ABI edge, not time inside an opaque MFT.
        with self.lock:
            row = self.pending.get(pts_us)
            if row is not None:
                row["encoderSubmitUs"] = host_us()

    def native_surface_edges(self, pts_us: int, *, prepared_us: int, submitted_us: int):
        with self.lock:
            row = self.pending.get(pts_us)
            if row is None:
                return
            if prepared_us:
                row.update(prepareDoneUs=prepared_us, prepareDoneEdge="gpu-command-queued")
            if submitted_us:
                row["encoderSubmitUs"] = submitted_us

    def abandon_current(self, reason: str):
        with self.lock:
            if self.current is not None and not self.closed:
                self._finalize(self.current, reason)
                self.current = None

    def encoded(self, pts_us: int, done_us: int, payload_bytes: int, key: bool, epoch: int, *, native_callback: bool):
        with self.lock:
            if self.closed:
                return
            self.counts["encoded"] += 1
            self.last_frame_seq = pts_us
            row = self.pending.pop(pts_us, None)
            if row is None:
                self.counts["missingInputSpans"] += 1
                row = {"frameSeq": pts_us, "missingInputSpan": True}
            row.update(encodeDoneUs=done_us, payloadBytes=payload_bytes, key=key, recoveryEpoch=epoch,
                       encodeDoneEdge="codec-callback" if native_callback else "encoder-call-return")
            if len(self.ready) >= 8:
                old = next(iter(self.ready))
                self._finalize(self.ready.pop(old), "lost-output-provenance")
            self.ready[pts_us] = row

    def retire_pending(self, reason: str):
        with self.lock:
            if self.closed:
                return
            for span in self.pending.values():
                self._finalize(span, reason)
            self.pending.clear()

    def stage_failure(self, stage: str, result: str):
        with self.lock:
            if not self.closed:
                self._event("stage-failure", stage=stage, result=result)
                if self.current is not None:
                    self.current["failedStage"] = stage

    def dropped(self, pts_us: int, reason: str):
        with self.lock:
            if self.closed:
                return
            row = self.ready.pop(pts_us, None)
            if row is not None:
                self._finalize(row, reason)

    def emitted(self, pts_us: int, emitted_us: int, wire_bytes: int):
        with self.lock:
            if self.closed:
                return
            self.counts["emitted"] += 1
            self.counts["wireBytes"] += wire_bytes
            self.last_wire_seq = pts_us
            row = self.ready.pop(pts_us, None)
            if row is None:
                row = {"frameSeq": pts_us, "missingInputSpan": True}
                self.counts["missingInputSpans"] += 1
            row.update(coreEmitUs=emitted_us, wireBytes=wire_bytes)
            self._finalize(row, "emitted")

    def finish(self, reason: str):
        with self.lock:
            if self.closed:
                return
            self.closed = True
            if self.current is not None:
                self._finalize(self.current, "capture-or-prep-not-submitted")
                self.current = None
            for row in self.pending.values():
                self._finalize(row, "codec-not-output-before-end")
            for row in self.ready.values():
                self._finalize(row, "not-emitted-before-end")
            self.pending.clear()
            self.ready.clear()
            self._flush()
            self._event("frame-watermark", reason=reason, final=True, counts=dict(self.counts),
                        lastEncodedFrameSeq=self.last_frame_seq, lastEmittedFrameSeq=self.last_wire_seq)

    def _finalize(self, row, result):
        row["result"] = result
        if result != "emitted":
            self.counts["discarded"] += 1
        if row.get("frameSeq") is not None and row.get("encodeDoneUs") is None:
            self.counts["noOutput"] += 1
        when = host_us()
        if not self.rows:
            self.first_row_us = when
        self.rows.append(row)
        if len(self.rows) >= FRAME_TRACE_ROWS or when - self.first_row_us >= 250_000:
            self._flush()

    def _flush(self):
        if self.rows:
            rows, self.rows = self.rows, []
            self._event("frame-batch", rows=rows, counts=dict(self.counts),
                        lastEncodedFrameSeq=self.last_frame_seq, lastEmittedFrameSeq=self.last_wire_seq)
