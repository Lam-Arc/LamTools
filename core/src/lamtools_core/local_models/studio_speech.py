"""Streaming local speech with an isolated, line-oriented Qwen3-TTS CLI."""
# user:“好难听，不自然……按照她的声音调”+(音色不是变调滤镜，合成时保留自然停顿和情绪走势；不上传正文，不启动 HTTP 服务)。
from __future__ import annotations

from collections import deque
import json
import os
from pathlib import Path
import queue
import re
import struct
import subprocess
import threading
import time

from lamtools_voice import sunday_trained_voice as trained_preset

from . import studio_assets as assets
from .device import cuda_playback_device, device_snapshot
from .private_s2 import PRIVATE_S2_MIN_FREE_MIB, PrivateS2Talker

# The CLI's pinned version emits a streaming WAV header for each non-empty
# UTF-8 line. The two placeholder lengths are never used to allocate memory.
_HEADER = struct.pack("<4sI8sIHHIIHH4sI", b"RIFF", 0x7fffffff, b"WAVEfmt ", 16,
                      1, 1, 24000, 48000, 2, 16, b"data", 0x7fffffff)
_HOP = 1920 * 2
_LIMIT = 384
_MAX = len(_HEADER) + _LIMIT * _HOP
_FRAMES = re.compile(rb"\[Perf\] Total [0-9.]+ ms \((\d+) frames,")
_VOICE = ("A young Chinese woman with a clear, light and airy high register. "
          "Native Mandarin, soft breath, a smile in her voice. "
          "Natural, intimate conversation with a close friend. ")
_STYLE = {
    "auto": "Warm, intimate, and softly expressive.",
    "natural": "Warm, natural and relaxed.",
    "bright": "With a spark of delight and a touch of playful laughter.",
    "soft": "Soft, gentle and reassuring. Tender, near-whispered delivery.",
    "serious": "Composed and steady, serious but caring.",
    "curious": "With playful curiosity and a lilting rise at the end of questions.",
}


_SUNNY = ("A young adult Mandarin Chinese woman. A bright and crystal-clear, delicate anime voice. "
          "Soft and youthful high register with warmth and a little air around the consonants. "
          "She talks to a close friend in front of her, smiling and a little playful. "
          "Tiny pauses as she builds excitement, then a curious lilting rise on the question. "
          "Casual, natural, never a broadcast.")


class FrameBuffer:
    """Accept either the sample count or the bytes first; never scan PCM for RIFF."""
    def __init__(self):
        self.data = bytearray()
        self.sent = 0
        self.expected = 0

    def accept(self, packet: bytes | int):
        if isinstance(packet, int):
            if self.expected or not 0 < packet < _LIMIT:
                raise ValueError("engine")
            self.expected = len(_HEADER) + packet * _HOP
        else:
            if not packet:
                raise ValueError("engine")
            self.data.extend(packet)
        if len(self.data) > (self.expected or _MAX):
            raise ValueError("engine")
        if not self.sent and len(self.data) >= len(_HEADER):
            if not self.data.startswith(_HEADER):
                raise ValueError("engine")
            self.sent = len(_HEADER)

    def pop(self):
        if not self.sent:
            return None
        final = len(self.data) == self.expected
        n = len(self.data) - self.sent
        if not final:
            # Keep one frame until the exact frame count arrives, so the last
            # packet always contains audio and carries the end-of-line marker.
            n = (n // _HOP - 1) * _HOP
            if n < 5 * _HOP:
                return None
        pcm = bytes(self.data[self.sent:self.sent + n])
        self.sent += n
        return pcm, final


def _read_pcm(pipe, events):
    try:
        while block := pipe.read(65536):
            events.put(block)
    except (ValueError, OSError):
        pass
    finally:
        events.put(b"")


def _read_lengths(pipe, events):
    # Never persist CLI diagnostics, which can contain reply text.
    try:
        while line := pipe.readline(4096):
            match = _FRAMES.search(line)
            if match:
                events.put(int(match[1]))
    except (ValueError, OSError):
        pass
    finally:
        events.put(b"")


def _shared_key(config):
    if config and config.get("backend") == "shared-base-v1":
        return (*tuple(config[k] for k in ("binary", "model", "codec")), config.get("device", "CPU"))
    return None


def _shared_command(config, text):
    # Plain speech can never become a control record: it is always JSON data.
    return json.dumps({"adapter": str(config["adapter"]), "speaker": str(config["speaker"]),
                       "key": ":".join(config["config_key"]), "text": text},
                      ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"


class _Talker:
    def __init__(self, pack, style, rate, voice_config=None):
        self.events = queue.SimpleQueue()
        self.shared_key = _shared_key(voice_config)
        self.voice_config = voice_config
        if voice_config is None and not assets.ready(pack):
            raise ValueError("integrity")
        if not self.shared_key and pack.backend == "cuda" and device_snapshot().get("vramFreeMiB", 0) < PRIVATE_S2_MIN_FREE_MIB:
            raise ValueError("memory")
        speed = " Slower and unhurried." if rate < 1 else " Quick and clear." if rate > 1 else ""
        env = {k: v for k, v in os.environ.items() if k.upper() in {
            "SYSTEMROOT", "WINDIR", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)",
            "USERPROFILE", "LOCALAPPDATA", "TEMP", "TMP",
        }}
        env["GGML_BACKEND"] = "CUDA0" if pack.backend == "cuda" else "Vulkan0"
        binary = Path(voice_config["binary"]) if voice_config else pack.bin / "qwen-tts.exe"
        model = Path(voice_config["model"]) if voice_config else pack.path(assets.TALKER)
        codec = Path(voice_config["codec"]) if voice_config else pack.path(assets.CODEC)
        voice_args = ["--ref-spk", str(voice_config["speaker"])] if voice_config else [
            "--instruct", (_SUNNY if style == "auto" else _VOICE + _STYLE[style]) + speed,
        ]
        if self.shared_key:
            device = voice_config.get("device", "CPU")
            if device == "CUDA0":
                spec = trained_preset.release()
                if spec is None or trained_preset.native_files(binary.parent, spec)["qwen-tts.exe"] != binary:
                    raise ValueError("integrity")
                if cuda_playback_device().get("vramFreeMiB", 0) < trained_preset.MIN_FREE_GPU_MIB:
                    raise ValueError("memory")
                env["CUDA_DEVICE_ORDER"] = "PCI_BUS_ID"
            env.update(GGML_BACKEND=device)
            if device == "CPU":
                env["QWEN_N_THREADS"] = "2"
            voice_args = ["--sunday-worker"]
        args = [
            str(binary), "--model", str(model), "--codec", str(codec), "--lang", "chinese",
            *voice_args, "--seed", "42",
            "--temp", "0.80", "--sub-temp", "0.85", "--max-new", str(_LIMIT - 1 if self.shared_key else _LIMIT),
            "--codec-chunk-dur", "0.8", "--codec-left-dur", "2",
            "--stream-by-line", "-o", "-",
        ]
        self.child = subprocess.Popen(
            args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            cwd=binary.parent, env=env, bufsize=0, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        threading.Thread(target=_read_pcm, args=(self.child.stdout, self.events), daemon=True).start()
        threading.Thread(target=_read_lengths, args=(self.child.stderr, self.events), daemon=True).start()
        self.buffer = None

    def switch_shared_voice(self, config):
        if not self.shared_key or self.shared_key != _shared_key(config) or self.buffer is not None:
            raise ValueError("engine")
        self.voice_config = config

    def take(self, text: str):
        if self.buffer is None:
            self.buffer = FrameBuffer()
            payload = _shared_command(self.voice_config, text) if self.shared_key else text.encode("utf-8") + b"\n"
            if self.shared_key:
                if len(payload) > 65536:
                    raise ValueError("format")
                remaining = memoryview(payload)
                while remaining:
                    wrote = self.child.stdin.write(remaining)
                    if not wrote:
                        raise ValueError("engine")
                    remaining = remaining[wrote:]
            else:
                self.child.stdin.write(payload)
            self.child.stdin.flush()
        # An uncached first CUDA load can take longer on an active external HDD.
        deadline = time.monotonic() + (240 if self.shared_key else 90 if not self.buffer.sent else 30)
        while not (packet := self.buffer.pop()):
            try:
                self.buffer.accept(self.events.get(timeout=max(0., deadline - time.monotonic())))
            except queue.Empty:
                raise ValueError("timeout") from None
        if packet[1]:
            self.buffer = None
        return packet

    def close(self):
        # TerminateProcess is asynchronous on Windows. CUDA driver teardown
        # must not block a click, or convert a completed reply into a timeout.
        child = self.child
        child.stdin.close()
        if child.poll() is None:
            child.terminate()

        def reap():
            child.wait()
            child.stdout.close()
            child.stderr.close()

        try:
            child.wait(timeout=.25)
        except subprocess.TimeoutExpired:
            threading.Thread(target=reap, daemon=True).start()
        else:
            reap()


class Studio:
    def __init__(self, root):
        self.root = root / "reading" / "studio"
        self.pack = assets.Pack(self.root)
        self.available = None
        self._lock = threading.Lock()
        self._key = None
        self._talker = None
        self._running = None
        self._private_session = None
        self._closed = False
        self._timer = None
        self._until = 0.
        self._tail = deque()
        self._failed = None

    def status(self):
        if self.available is None:
            info = device_snapshot()
            if info.get("vramMiB", 0) >= 4096:
                self.available = True
            elif not info.get("gpu") and info.get("vulkan"):
                self.pack = assets.Pack(self.root, "vulkan")
                self.available = True
            else:
                self.available = False
        needs = assets.missing(self.pack, quick=True) if self.available else []
        return {"available": self.available, "ready": self.available and not needs,
                "bytes": sum(item.size for item in needs)}

    def _release(self):
        if self._timer:
            self._timer.cancel()
            self._timer = None
        if self._talker:
            old, self._talker = self._talker, None
            old.close()
        self._running = None
        self._private_session = None

    def release_idle(self):
        # Do not wait behind a live render; training must not compete with it.
        if not self._lock.acquire(blocking=False):
            return False
        try:
            if self._running is not None:
                return False
            self._release()
            return True
        finally:
            self._lock.release()

    def _arm(self):
        if self._timer is not None:
            return
        timer = threading.Timer(max(.01, self._until - time.monotonic()), lambda: self._idle(timer, tick=True))
        timer.daemon = True
        self._timer = timer
        timer.start()

    def _idle(self, stamp, *, tick=False):
        with self._lock:
            if self._timer is not stamp:
                return
            stamp.cancel()
            self._timer = None
            if tick and time.monotonic() < self._until:
                self._arm()
                return
            # The UI deliberately fetches no additional audio while paused.
            # Retain only the already-started line (bounded by _MAX), not the
            # GPU context, so resume cannot repeat a partially spoken line.
            saved = self._running
            if saved is not None:
                try:
                    size = 0
                    while True:
                        packet = self._talker.take("")
                        size += len(packet[0])
                        if size > _MAX:
                            raise ValueError("engine")
                        self._tail.append(packet)
                        if packet[1]:
                            break
                except Exception:
                    self._tail.clear()
                    self._failed = saved
            self._release()
            if self._tail:
                self._running = saved

    def release_finished_private(self, session):
        # The next pipeline stage may need this GPU immediately. Only release
        # the matching private worker, never a newer or default voice.
        with self._lock:
            if self._private_session is session and self._running is None:
                self._release()

    def cancel(self, session):
        with self._lock:
            if self._failed is session:
                self._failed = None
            if self._running is session or self._private_session is session:
                self._tail.clear()
                self._release()

    def render(self, session, clause):
        with self._lock:
            if self._closed or session.cancelled:
                raise ValueError("stale")
            if self._failed is session:
                self._failed = None
                raise ValueError("engine")
            config = session.voice_config
            key = (session.voice, clause.style, session.rate, config and config.get("config_key"))
            if self._key != key or (self._running is not None and self._running is not session):
                self._tail.clear()
                shared_key = _shared_key(config)
                if (shared_key and self._running is None and isinstance(self._talker, _Talker)
                        and self._talker.shared_key == shared_key):
                    self._talker.switch_shared_voice(config)
                    self._key = key
                else:
                    self._release()
            if self._tail:
                packet = self._tail.popleft()
                if packet[1]:
                    self._running = None
                return packet
            if self._talker is None:
                if config and config.get("backend") == "private-s2":
                    if device_snapshot().get("vramFreeMiB", 0) < PRIVATE_S2_MIN_FREE_MIB:
                        raise ValueError("memory")
                    self._talker = PrivateS2Talker(config)
                elif config:
                    self._talker = _Talker(self.pack, clause.style, session.rate, config)
                else:
                    self._talker = _Talker(self.pack, clause.style, session.rate)
                self._key = key
            if config and config.get("backend") == "private-s2":
                self._private_session = session
            try:
                if session.cancelled:
                    raise ValueError("stale")
                pcm, done = self._talker.take(clause.text)
            except Exception:
                self._release()
                raise
            self._running = None if done else session
            self._until = time.monotonic() + 60
            self._arm()
            return pcm, done

    def close(self):
        with self._lock:
            self._closed = True
            self._failed = None
            self._tail.clear()
            self._release()
