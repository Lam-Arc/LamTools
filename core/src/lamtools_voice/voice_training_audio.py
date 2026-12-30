"""Bounded, local-only audio conversion shared by STT and training."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import wave


def _popen_flags():
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _environment():
    keys = {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "PROGRAMDATA",
            "PROGRAMFILES", "PROGRAMFILES(X86)", "PATH", "GGML_BACKEND", "OMP_NUM_THREADS"}
    return {k: v for k, v in os.environ.items() if k.upper() in keys}


def _wait(args, *, cwd, cancelled, timeout):
    import time
    end = time.monotonic() + timeout
    child = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, cwd=cwd, env=_environment(),
                             creationflags=_popen_flags())
    try:
        while child.poll() is None:
            if cancelled():
                raise InterruptedError
            if time.monotonic() > end:
                raise ValueError("timeout")
            time.sleep(.045)
        if child.returncode:
            raise ValueError("audio")
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)


def pcm_wave(src: Path, dest: Path, ffmpeg: Path, cancelled, *, cap=50):
    # Native audio decoding is isolated, not imported into the product process.
    _wait([str(ffmpeg), "-nostdin", "-loglevel", "error", "-protocol_whitelist", "file,pipe", "-i", str(src), "-map", "0:a:0",
           "-vn", "-sn", "-dn", "-map_metadata", "-1", "-t", str(cap + 1), "-ac", "1", "-ar", "24000",
           "-c:a", "pcm_s16le", "-f", "wav", str(dest)], cwd=dest.parent, cancelled=cancelled, timeout=80)
    with wave.open(str(dest), "rb") as stream:
        rate, channels, width = stream.getframerate(), stream.getnchannels(), stream.getsampwidth()
        if (rate, channels, width) != (24000, 1, 2):
            raise ValueError("audio")
        return stream.readframes(stream.getnframes())
