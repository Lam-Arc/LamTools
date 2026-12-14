"""Receiver-informed admission for the existing raw capture → H.264 pipeline.

Status is driven by actual observations of complete delivered AUs while the
view is demonstrably falling behind. Being able to write a local socket is
not evidence of remote delivery. This class uses only monotonic seconds and
existing SCV2 PTS/byte counts. Its owner supplies serialization and authority.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass


PRESSURE_ENTER_MS = 160
PRESSURE_RELEASE_MS = 90
MIN_REPORT_INTERVAL = 0.25
EVIDENCE_TTL = 2.0
MAX_ADMIT_GAP = 0.320
DELIVERY_HEADROOM = 0.80
EMITTED_LEDGER_MAXLEN = 1024


@dataclass(frozen=True)
class VideoDeliveryObservation:
    seq: int
    window_ms: int
    received_bytes: int
    latest_pts_us: int
    pressure_ms: int | None


class FrameDeliveryBudget:
    def __init__(self):
        self.last_seq = 0
        self.latest_received: int | None = None
        self.last_report_at: float | None = None
        self.issued: set[int] = set()
        self.issued_order: deque[int] = deque()
        self.last_admitted_at: float | None = None
        self.high_sample: tuple[float, float] | None = None  # host observation time, bytes per second
        self.low_streak = 0
        self.rate_bytes_per_s: float | None = None  # bytes per second, not codec configuration bits per second
        self.rate_at: float | None = None
        self.credit_at: float | None = None
        self.credit: float = 0.0
        self.delta_bytes: float | None = None
        self.accepted = 0
        self.ignored = 0
        self.admitted = 0
        self.skipped = 0
        self.liveness = 0
        self.urgent = 0
        self.activated = 0
        self.released = 0

    def note_issued(self, pts_us: int):
        # A bounded exact watermark, not inferred from a peer timestamp. Known
        # old units can still be recent observations when they arrive late.
        if pts_us in self.issued:
            return
        if len(self.issued_order) >= EMITTED_LEDGER_MAXLEN:
            self.issued.remove(self.issued_order.popleft())
        self.issued_order.append(pts_us)
        self.issued.add(pts_us)

    def _disable(self):
        if self.rate_bytes_per_s is not None:
            self.released += 1
        self.rate_bytes_per_s = self.rate_at = self.credit_at = None
        self.credit = 0.0
        self.high_sample = None
        self.low_streak = 0

    def on_refresh(self):
        # A freshly confirmed IDR supplies a new local freshness gate. No
        # pressure/credit from the old proof can suppress it; retain physical
        # wire seq monotonicity and encoded-size estimate for future reports.
        self._disable()

    def _expire(self, moment: float):
        if self.rate_at is not None and moment - self.rate_at >= EVIDENCE_TTL:
            self._disable()
        elif self.high_sample is not None and moment - self.high_sample[0] >= EVIDENCE_TTL:
            self.high_sample = None

    def _refill(self, moment: float):
        if self.rate_bytes_per_s is None or self.delta_bytes is None:
            return
        if self.credit_at is not None:
            elapsed = max(0.0, moment - self.credit_at)
            self.credit = min(self.delta_bytes * 1.5, self.credit + self.rate_bytes_per_s * elapsed)
        self.credit_at = moment

    def observe(self, value: VideoDeliveryObservation, *, moment: float, proof_pts_us: int) -> bool:
        if (
            value.seq <= self.last_seq
            or value.latest_pts_us < proof_pts_us
            or value.latest_pts_us not in self.issued
            or self.last_report_at is not None and moment - self.last_report_at < MIN_REPORT_INTERVAL
            or self.latest_received is not None and (
                value.latest_pts_us < self.latest_received
                or value.received_bytes and value.latest_pts_us == self.latest_received
            )
        ):
            self.ignored += 1
            return False
        self._expire(moment)
        self.accepted += 1
        self.last_seq = value.seq
        self.latest_received = value.latest_pts_us
        self.last_report_at = moment
        lag = value.pressure_ms
        if lag is None or lag < PRESSURE_ENTER_MS or not value.received_bytes:
            # A low-byte static picture says nothing about link capacity. Keep
            # existing validated evidence briefly across unknown/empty windows.
            self.high_sample = None
            self.low_streak = self.low_streak + 1 if lag is not None and lag <= PRESSURE_RELEASE_MS else 0
            if self.low_streak >= 2 and self.rate_bytes_per_s is not None:
                self._disable()
            return True

        self.low_streak = 0
        rate_bytes_per_s = value.received_bytes * 1000.0 / value.window_ms
        previous = self.high_sample
        self.high_sample = (moment, rate_bytes_per_s)
        if previous is None:
            return True  # require two recent, nonzero, high-pressure windows
        rate = min(previous[1], rate_bytes_per_s) * DELIVERY_HEADROOM
        if self.rate_bytes_per_s is None:
            self.activated += 1
            self.credit = min(self.delta_bytes or 0.0, rate * 0.070)
        else:
            self._refill(moment)
        self.rate_bytes_per_s = rate
        self.rate_at = self.credit_at = moment
        return True

    def admit(self, moment: float, *, urgent: bool = False) -> bool:
        self._expire(moment)
        if urgent:
            self.urgent += 1
        elif self.rate_bytes_per_s is not None and self.delta_bytes is not None:
            self._refill(moment)
            if self.credit + 1e-9 < self.delta_bytes:
                # Do not let a pressure response itself trip the independent
                # media no-frame watchdog. This is a liveness cadence, not a
                # guessed link rate and not the user-selected FPS floor.
                if self.last_admitted_at is not None and moment - self.last_admitted_at < MAX_ADMIT_GAP:
                    self.skipped += 1
                    return False
                self.liveness += 1
        self.admitted += 1
        self.last_admitted_at = moment
        return True

    def note_encoded(self, size: int, *, key: bool, moment: float):
        if not key:
            self.delta_bytes = float(size) if self.delta_bytes is None else 0.75 * self.delta_bytes + 0.25 * size
        self._expire(moment)
        if self.rate_bytes_per_s is not None and self.delta_bytes is not None:
            self._refill(moment)
            # Keyframes can incur real debt. Bound the debt so a single large
            # key can neither disable media indefinitely nor fake receiver rate.
            self.credit = max(-8 * self.delta_bytes, self.credit - size)

    def summary(self, moment: float) -> dict:
        self._expire(moment)
        return {
            "active": self.rate_bytes_per_s is not None,
            "delivery_budget_bytes_per_sec": round(self.rate_bytes_per_s) if self.rate_bytes_per_s is not None else None,
            "feedback_accepted": self.accepted, "feedback_ignored": self.ignored,
            "raw_admitted": self.admitted, "raw_skipped": self.skipped,
            "urgent_admitted": self.urgent, "liveness_admitted": self.liveness,
            "activation_count": self.activated, "release_count": self.released,
        }
