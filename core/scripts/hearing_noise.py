"""Causal, conservative stationary-noise attenuation for 16 kHz packets."""

import numpy as np

RATE = 16000
PACKET = 2560
STEP = 160

# One-pole low-pass coefficients. Each band is a difference of adjacent
# low-pass outputs; the sum is the original input, with no added delay.
_A = np.exp(-2 * np.pi * np.array([300.0, 1100.0, 3400.0]) / RATE)
_POW = _A[:, None] ** np.arange(1, STEP + 1)[None, :]
_SCALE = (1 - _A[:, None]) / _POW
_FLOOR = np.array([0.70, 0.74, 0.80, 0.87])
_RAMP = np.arange(1, STEP + 1, dtype=np.float64) / STEP


class Frontend:
    """One instance per stream. Input/output are mono float32, 2560 samples."""

    def __init__(self, enabled=True):
        self.enabled = bool(enabled)
        self._reset()

    def _reset(self):
        self._lp = np.zeros(3)
        self._history = np.zeros((80, 4))
        self._count = 0
        self._pos = 0
        self._noise = np.zeros(4)
        self._confidence = np.zeros(4)
        self._gain = np.ones(4)
        self._target = np.ones(4)

    def set_enabled(self, enabled):
        enabled = bool(enabled)
        if enabled != self.enabled:
            self.enabled = enabled
            self._reset()

    def _update(self, energy):
        self._history[self._pos] = energy
        self._pos = (self._pos + 1) % len(self._history)
        self._count += 1
        if self._count < 32:
            return
        # Refresh every 40 ms. Quantiles use past blocks only.
        if self._count % 4 == 0:
            h = self._history[: min(self._count, 80)]
            n = len(h)
            lo, hi = np.partition(
                h, (int(0.20 * (n - 1)), int(0.70 * (n - 1))), axis=0
            )[[int(0.20 * (n - 1)), int(0.70 * (n - 1))]]
            ratio = hi / np.maximum(lo, 1e-12)
            self._noise = 1.15 * lo
            # Reject strongly modulated bands, which are likely speech.
            self._confidence = np.clip((2.8 - ratio) / 1.8, 0, 1)
        sn = self._noise / np.maximum(energy, 1e-12)
        gain = np.sqrt(
            np.maximum(0.0, 1 - 0.90 * self._confidence * np.minimum(sn, 1.0))
        )
        self._target = np.maximum(_FLOOR, gain)

    def process(self, packet):
        x = np.asarray(packet)
        if x.dtype != np.float32 or x.shape != (PACKET,):
            raise ValueError("expected float32 mono packet of 2560 samples")
        if not np.isfinite(x).all():
            raise ValueError("packet contains non-finite samples")
        if not self.enabled:
            return x.copy()
        y = np.empty_like(x)
        for start in range(0, PACKET, STEP):
            block = x[start : start + STEP].astype(np.float64)
            # Analytic causal one-pole recurrences, with carried state.
            lp = _POW * (self._lp[:, None] + np.cumsum(_SCALE * block, axis=1))
            self._lp = lp[:, -1].copy()
            bands = np.empty((4, STEP))
            bands[0] = lp[0]
            bands[1] = lp[1] - lp[0]
            bands[2] = lp[2] - lp[1]
            bands[3] = block - lp[2]
            # The gain for this block was determined before its first sample.
            gains = self._gain[:, None] + (self._target - self._gain)[:, None] * _RAMP
            y[start : start + STEP] = block + np.sum((gains - 1) * bands, axis=0)
            self._gain = self._target.copy()
            self._update(np.mean(bands * bands, axis=1))
        return y
