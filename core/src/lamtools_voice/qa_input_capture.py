"""Source-Dev-only capture of a deliberately armed, time-bounded QA window."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time
import uuid
import wave

_WINDOW_SECONDS = 900


class InputCapture:
    def __init__(self, directory: Path, session: str, arm_identity: tuple[int, int, int]):
        self.directory = directory
        self.session = session
        self.arm = directory / "record-input.arm"
        self.arm_identity = arm_identity
        self.deadline = time.monotonic() + min(
            _WINDOW_SECONDS, max(0, _WINDOW_SECONDS - (time.time_ns() - arm_identity[2]) / 1e9))
        self.segment = session + "-" + uuid.uuid4().hex[:12]
        self.audio = None
        self.timeline = None
        self.samples = 0
        self.rate = 0
        self.closed = False

    @staticmethod
    def _identity(arm: Path) -> tuple[int, int, int]:
        if arm.is_symlink() or not arm.is_file():
            raise OSError("capture not armed")
        stat = arm.stat()
        return stat.st_dev, stat.st_ino, stat.st_mtime_ns

    @classmethod
    def armed(cls, session: str):
        value = os.environ.get("SUNDAY_QA_INPUT_CAPTURE_DIRECTORY")
        if (not value or getattr(sys, "frozen", False)
                or os.environ.get("SUNDAY_QA_DEV_REALTIME") != "1"):
            return None
        try:
            directory = Path(value).resolve(strict=True)
            identity = cls._identity(directory / "record-input.arm")
            age = (time.time_ns() - identity[2]) / 1e9
            if not 0 <= age < _WINDOW_SECONDS:
                return None
            # One explicit arm covers multiple STT restarts within the same
            # bounded user-authorized test window. Removing it stops capture.
            return cls(directory, session, identity)
        except OSError:
            return None

    def _active(self) -> bool:
        if self.closed or time.monotonic() >= self.deadline:
            return False
        try:
            return self._identity(self.arm) == self.arm_identity
        except OSError:
            return False

    def feed(self, pcm: bytes, rate: int, seq: int, chunks) -> None:
        if not self._active() or self.samples + len(pcm) // 2 > rate * _WINDOW_SECONDS:
            self.close()
            return
        try:
            if self.audio is None:
                raw = (self.directory / (self.segment + ".wav")).open("xb")
                try:
                    self.audio = wave.open(raw, "wb")
                    self.audio.setparams((1, 2, rate, 0, "NONE", "not compressed"))
                    self._audio_file = raw
                except Exception:
                    raw.close()
                    raise
                self.timeline = (self.directory / (self.segment + "-pcm.jsonl")).open("x", encoding="utf-8")
                self.rate = rate
            self.timeline.write(json.dumps({"monotonic_ns": time.monotonic_ns(), "seq": seq,
                "session": self.session, "sample_offset": self.samples, "sample_count": len(pcm)//2,
                "rate": rate, "chunks": chunks or [len(pcm)//2]}, separators=(",", ":")) + "\n")
            self.audio.writeframesraw(pcm)
            self.samples += len(pcm)//2
        except (OSError, ValueError, wave.Error):
            self.close()

    def close(self) -> None:
        self.closed = True
        for stream in (self.audio, self.timeline, getattr(self, "_audio_file", None)):
            if stream is not None:
                try:
                    stream.close()
                except (OSError, wave.Error):
                    pass
        self.audio = self.timeline = None
