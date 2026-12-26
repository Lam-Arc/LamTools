
"""Voice turn timing. Acoustic silence is measured on the incoming audio clock."""
# user:“这条消息什么时候 done 发出？”+(识别器可多次定段，但话没说完不发交易；只在实际停说后交付一轮文本)。
from __future__ import annotations

import re
from collections import deque
from collections.abc import Sequence
from statistics import median

SAMPLE_RATE = 16_000
WINDOW = 512
WINDOW_MS = 32
REGULAR_GAP_MS = 1320
CONTINUATION_GAP_MS = 1880
EMPTY_TIMEOUT_MS = 2360

_TRAILING = re.compile(r"[\s，、。？！；：,.:;!?…]+$")
_END_ZH = (
    "其实", "原来", "因为", "因为说", "虽然", "但", "但是", "而且", "比如", "例如", "要是", "如果",
    "所以", "还有", "然后", "或者", "关于", "之所以", "好像", "同时", "我的意思是",
    "结果是", "意味着", "我想要", "我想说", "我觉得", "请帮我", "就是", "的是",
    "可以", "有没有", "会不会", "改成", "换成", "我打算", "第一", "第二", "第三", "不对",
)
_END_EN = {"and", "or", "but", "because", "like", "with", "for", "of", "to", "that", "if", "then",
           "the", "a", "an", "my", "your", "our", "this", "some", "whether", "which", "about", "into"}
_FILLERS = re.compile(r"(?:[嗯呃额唔啊]+|(?:\b(?:uhm?|um)+\b))$", re.IGNORECASE)


def is_continued(text: str) -> bool:
    """A small lookahead allowance for clearly unfinished words, not sentence parsing."""
    s = _TRAILING.sub("", text.casefold())
    if s.endswith(("-", "－", "—")):
        return True
    if len(s) < 3:
        return False  # Standalone “嗯” and “对” are valid replies.
    bare = _TRAILING.sub("", _FILLERS.sub("", s))
    if bare and bare != s:
        return True  # A hesitation after content: keep listening for a correction.
    last = s.rsplit(" ", 1)[-1]
    return s.endswith(_END_ZH) or last in _END_EN


class TurnCompletion:
    __slots__ = ("quiet_ms", "ever_spoke", "speaking", "quiet_power", "ambient_power", "weak_onset_ms")

    def __init__(self):
        self.advance()

    def advance(self):
        self.quiet_ms = 0
        self.ever_spoke = self.speaking = False
        self.quiet_power: deque[float] = deque(maxlen=6)
        self.ambient_power: list[float] = []
        self.weak_onset_ms = -1_000_000

    def note(self, voiced: bool, power: float = 0.0):
        self.speaking = voiced
        if voiced:
            self.ever_spoke = True
            self.quiet_ms = 0
            self.quiet_power.clear()
            self.ambient_power.clear()
            self.weak_onset_ms = -1_000_000
        elif self.ever_spoke:
            self.quiet_ms += WINDOW_MS
            self.quiet_power.append(power)
            # Remember the early pause floor before a soft "um" has time
            # to become the new ambient level.
            if 160 <= self.quiet_ms <= 608:
                self.ambient_power.append(power)

    def ready(self, transcript: str) -> bool:
        if not self.ever_spoke or not any(ch.isalnum() for ch in transcript):
            return False
        gap = CONTINUATION_GAP_MS if is_continued(transcript) else REGULAR_GAP_MS
        if self.quiet_ms < gap:
            return False
        if self.quiet_ms <= gap + 832 and self.ambient_power:
            ambient = median(self.ambient_power)
            cutoff = max(ambient * 3.2, 0.000003)
            # Quiet syllables can start before the neural detector latches.
            # Briefly give a new onset evidence window; isolated background
            # bursts without confirmed speech cannot keep a turn alive forever.
            if sum(power > cutoff for power in self.quiet_power) >= 2:
                self.weak_onset_ms = self.quiet_ms
            if self.quiet_ms - self.weak_onset_ms < 256:
                return False
        return True

    @property
    def empty_timeout(self):
        return self.ever_spoke and self.quiet_ms >= EMPTY_TIMEOUT_MS


class StreamVAD:
    """Streaming box resampler to the fixed 16 kHz detector; no cross-chunk drift."""
    __slots__ = ("model", "pcm", "rate", "pending_span", "pending_sum")

    def __init__(self, model):
        self.model = model
        self.pcm: list[float] = []
        self.rate = self.pending_span = 0
        self.pending_sum = 0.0

    @property
    def buffered_size(self) -> int:
        return len(self.pcm)

    def reset(self):
        self.pcm.clear()
        self.rate = self.pending_span = 0
        self.pending_sum = 0.0
        self.model.reset()

    def push(self, samples: Sequence[float], rate: int, on_pcm=None) -> list[tuple[bool, float]]:
        if rate < 8000 or rate > 96000 or self.rate not in (0, rate):
            raise ValueError("invalid")
        self.rate = rate
        pcm = self.pcm
        if rate == SAMPLE_RATE:
            pcm.extend(samples)
        else:
            filled, total = self.pending_span, self.pending_sum
            for s in samples:
                span = SAMPLE_RATE
                while span:
                    take = min(span, rate - filled)
                    total += s * take
                    filled += take
                    span -= take
                    if filled == rate:
                        pcm.append(total / rate)
                        filled, total = 0, 0.0
            self.pending_span, self.pending_sum = filled, total
        size = len(pcm) // WINDOW * WINDOW
        active = []
        for i in range(0, size, WINDOW):
            chunk = pcm[i:i + WINDOW]
            # user:“需考虑‘实时’模式的延迟”+(让声纹复用这一次采样率转换)
            if on_pcm is not None:
                on_pcm(chunk)
            active.append((bool(self.model and self.model.is_speech(chunk)), sum(s * s for s in chunk) / WINDOW))
        if size:
            del pcm[:size]
        return active
