"""Cheap and conservative stable-prefix detection for continuous recognition."""
# user:“做好 stt 的实时落盘，与落盘信号，落盘项不能被二次修改”+
# (用重复可见的前缀，不等待整轮停顿；已经交付的字符不接受解码器回改。)
from __future__ import annotations

from bisect import bisect_right
from difflib import SequenceMatcher
import re

# The current streaming packs decode fresh after roughly 0.48 or 0.64 s.
STABLE_MS = 370
GROUP_WAIT_MS = 1080
_WORD = r"[A-Za-z0-9]+(?:[.'’_+-][A-Za-z0-9]+)*"
_LATIN_RUN = re.compile(rf"{_WORD}(?: +{_WORD})*")
_LATIN_WORD = re.compile(_WORD)


class StableTranscript:
    def __init__(self):
        self._draft = ""
        self._seen: list[int] = []
        self._cursor = 0
        self._pieces: list[str] = []

    @property
    def text(self) -> str:
        return "".join(self._pieces)

    def _replace(self, draft: str, audio_ms: int):
        old = self._draft
        common = 0
        for a, b in zip(old, draft):
            if a != b:
                break
            common += 1
        if common < self._cursor:
            # Punctuation, normalization, and spelling may change behind the
            # committed cursor. Move only the source cursor, never the output.
            for operation, start, stop, new_start, new_stop in SequenceMatcher(
                    None, old, draft, autojunk=False).get_opcodes():
                if start < self._cursor <= stop:
                    self._cursor = new_start + (self._cursor - start) if operation == "equal" else new_stop
                    break
        self._draft = draft
        self._seen[common:] = [audio_ms] * (len(draft) - common)

    def _append(self, boundary: int, *, final: bool) -> str:
        fragment = self._draft[self._cursor:boundary]
        if not fragment or (not (final and self._pieces) and not any(c.isalnum() for c in fragment)):
            return ""
        self._cursor = boundary
        self._pieces.append(fragment)
        return fragment

    def observe(self, draft: str, audio_ms: int) -> str:
        """Call once for each newly decoded snapshot, not on unchanged audio polls."""
        self._replace(draft, audio_ms)
        boundary = bisect_right(self._seen, audio_ms - STABLE_MS)
        if boundary <= self._cursor:
            return ""
        for run in _LATIN_RUN.finditer(draft, self._cursor):
            if run.start() >= boundary:
                break
            # Prefer an intact short phrase. When English keeps going, close at
            # a complete word with a visible delimiter rather than stalling the
            # stream or persisting subword fragments. Never treat a delimiter
            # as a semantic command boundary.
            if run.end() > boundary or run.end() == len(draft):
                end = run.start()
                for word in _LATIN_WORD.finditer(draft, run.start(), run.end()):
                    if (word.end() > boundary or word.end() == len(draft)
                            or self._seen[word.end() - 1] > audio_ms - GROUP_WAIT_MS):
                        break
                    end = word.end()
                boundary = end
                break
        return self._append(boundary, final=False)

    def finish(self, draft: str) -> str:
        # Final flush may add the last syllable and punctuation. A late rewrite
        # is still confined to the not-yet-committed suffix.
        self._replace(draft, self._seen[-1] if self._seen else 0)
        return self._append(len(draft), final=True)
