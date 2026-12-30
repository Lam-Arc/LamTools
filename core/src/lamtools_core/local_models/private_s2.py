"""Optional local-only S2 narration: registered files, isolated native worker."""
from __future__ import annotations

from array import array
import ctypes as c
from dataclasses import dataclass
import hashlib
import json
import math
import multiprocessing
from pathlib import Path
import re
import struct
import sys
from typing import Callable

from . import studio_assets

_ID = re.compile(r"user_[0-9a-f]{32}\Z")
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_MAX_SAMPLES = 384 * 1920
_MAX_BLOCK = 32_000
PRIVATE_S2_MIN_FREE_MIB = 3500
_CALLBACK = c.CFUNCTYPE(c.c_bool, c.POINTER(c.c_float), c.c_int, c.c_void_p)
_CANCEL = c.CFUNCTYPE(c.c_bool, c.c_void_p)


def _local(value: str) -> Path:
    if not isinstance(value, str) or not value or len(value) > 1024:
        raise ValueError("integrity")
    p = Path(value)
    if not p.is_absolute() or p.drive.startswith("\\\\") or ":" in str(p)[len(p.drive):]:
        raise ValueError("integrity")
    if any(x.is_symlink() or x.is_junction() for x in (p, *p.parents)):
        raise ValueError("integrity")
    return p.resolve(strict=True)


def _pin(p: Path, digest: str, shape: tuple[int, int], cache: dict):
    st = p.stat()
    if not p.is_file() or not shape[0] <= st.st_size <= shape[1] or not _SHA.fullmatch(digest):
        raise ValueError("integrity")
    key = st.st_size, st.st_mtime_ns, digest
    if cache.get(p) != key:
        with p.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                raise ValueError("integrity")
        cache[p] = key
        if len(cache) > 64:
            cache.pop(next(iter(cache)))


class Registry:
    """Read one private app profile preset, never from HTTP request paths."""
    def __init__(self, folder: Path, name_check: Callable[[object], str]):
        self._file = folder / "private-s2.json"
        self._name_check = name_check
        self._pins: dict = {}

    def _read(self):
        p = _local(str(self._file))
        if not p.is_file():
            raise ValueError("integrity")
        with p.open("rb") as f:
            raw = f.read(8193)
        if len(raw) > 8192:
            raise ValueError("integrity")
        data = json.loads(raw)
        if not isinstance(data, dict) or set(data) != {"version", "id", "label", "runtime", "files"}:
            raise ValueError("integrity")
        if type(data["version"]) is not int or data["version"] != 1 or not _ID.fullmatch(data["id"]):
            raise ValueError("integrity")
        if self._name_check(data["label"]) != data["label"]:
            raise ValueError("integrity")
        return data

    def entry(self):
        if sys.platform != "win32":
            return None
        try:
            row = self._read()
            return {"id": row["id"], "label": row["label"]}
        except (KeyError, OSError, TypeError, ValueError, RecursionError):
            return None

    def select(self, voice):
        if sys.platform != "win32":
            return None
        try:
            row = self._read()
            if row["id"] != voice:
                return None
            files = row["files"]
            limits = {"model": (1024, 4_000_000_000), "speaker": (8192, 8192),
                      "native": (1024, 16_000_000),
                      "codec": (studio_assets.CODEC.size, studio_assets.CODEC.size)}
            suffixes = {"model": ".gguf", "speaker": ".spk", "native": ".dll", "codec": ".gguf"}
            if not isinstance(files, dict) or set(files) != set(limits):
                return None
            paths = {}
            sums = []
            for role, shape in limits.items():
                asset = files[role]
                if not isinstance(asset, dict) or set(asset) != {"path", "sha256"}:
                    return None
                obj = _local(asset["path"])
                if obj.suffix.lower() != suffixes[role]:
                    return None
                if role == "codec" and asset["sha256"] != studio_assets.CODEC.digest:
                    return None
                _pin(obj, asset["sha256"], shape, self._pins)
                paths[role] = str(obj)
                sums.append(asset["sha256"])
            with Path(paths["model"]).open("rb") as f:
                if f.read(4) != b"GGUF":
                    return None
            runtime = _local(row["runtime"])
            spec = studio_assets.CUDA
            if not runtime.is_dir() or {x.name for x in runtime.iterdir()} != {m.filename for m in spec.members}:
                return None
            for m in spec.members:
                _pin(_local(str(runtime / m.filename)), m.digest, (m.size, m.size), self._pins)
            return {"backend": "private-s2", "config_key": tuple(sums), "runtime": str(runtime), **paths}
        except (AttributeError, KeyError, OSError, TypeError, ValueError, RecursionError):
            return None


def _samples(raw, n):
    if n < 1 or n > _MAX_BLOCK or n % 480:
        raise ValueError("engine")
    pcm = array("h")
    speech = 0
    for i in range(0, n, 480):
        energy = 0.0
        for j in range(i, i + 480):
            x = raw[j]
            if not math.isfinite(x):
                raise ValueError("engine")
            energy += x * x
            pcm.append(max(-32768, min(32767, round(x * 32768))))
        if energy >= 480 * .00316**2:
            speech = i + 480
    if sys.byteorder != "little":
        pcm.byteswap()
    return pcm.tobytes(), speech


@dataclass(frozen=True)
class _Native:
    dll: object
    context: int
    speaker: object

    def play(self, text, pipe):
        pending = b""
        emitted = 0
        latest_voice = 0
        quiet_cut = False
        failed = False

        @_CANCEL
        def cancel(_):
            return failed or quiet_cut

        @_CALLBACK
        def on_audio(raw, n, _):
            nonlocal pending, emitted, latest_voice, quiet_cut, failed
            try:
                if n <= 0:
                    return True
                data, voice = _samples(raw, n)
                if voice:
                    latest_voice = emitted + voice
                if emitted + n > _MAX_SAMPLES:
                    raise ValueError("engine")
                if emitted + n - latest_voice > 57_600:
                    quiet_cut = True
                    return False
                if pending:
                    pipe.send_bytes(b"+" + pending)
                pending = data
                emitted += n
                return True
            except (ValueError, OSError, OverflowError):
                failed = True
                return False

        code = self.dll.s2_say(self.context, text, self.speaker, 2048, 42, .8, .85,
                               384, .8, 3, on_audio, cancel, None)
        if failed or not pending or latest_voice < 1920 or (code and not quiet_cut):
            raise ValueError("engine")
        pipe.send_bytes(b"=" + pending)


def _worker(pipe, config):
    native = None
    ctx = None
    dll_dirs = []
    preloaded = []
    try:
        import os
        os.environ["SUNDAY_GGML_PATH"] = config["runtime"]
        os.environ["GGML_BACKEND"] = "CUDA0"
        runtime = Path(config["runtime"])
        dll_dirs.append(os.add_dll_directory(str(runtime)))
        for component in ("cudart64_12", "cublasLt64_12", "cublas64_12", "ggml-cuda"):
            preloaded.append(c.CDLL(str(runtime / (component + ".dll"))))
        native = c.CDLL(config["native"])
        ptr, char, integer, scalar = c.c_void_p, c.c_char_p, c.c_int, c.c_float
        native.s2_open.restype, native.s2_open.argtypes = ptr, [char, char]
        native.qt_has_gpu.restype, native.qt_has_gpu.argtypes = integer, [ptr]
        native.qt_free.restype, native.qt_free.argtypes = None, [ptr]
        native.s2_say.restype = integer
        native.s2_say.argtypes = [ptr, char, c.POINTER(scalar), integer, integer, scalar, scalar,
                                  integer, scalar, integer, _CALLBACK, _CANCEL, ptr]
        values = struct.unpack("<2048f", Path(config["speaker"]).read_bytes())
        if not all(map(math.isfinite, values)):
            raise ValueError("integrity")
        speaker = (scalar * 2048)(*values)
        ctx = native.s2_open(config["model"].encode("utf-8"), config["codec"].encode("utf-8"))
        if not ctx or not native.qt_has_gpu(ctx):
            raise ValueError("engine")
        talker = _Native(native, ctx, speaker)
        pipe.send_bytes(b"R")
        while (raw := pipe.recv_bytes(4096)):
            text = raw.decode("utf-8")
            if not text.strip() or len(text) >= 550 or "\0" in text:
                raise ValueError("invalid")
            talker.play(raw, pipe)
    except (EOFError, BrokenPipeError):
        pass
    except Exception:
        try:
            pipe.send_bytes(b"!")
        except (EOFError, OSError):
            pass
    finally:
        if ctx:
            native.qt_free(ctx)
        pipe.close()
        for entry in dll_dirs:
            entry.close()


class PrivateS2Talker:
    """Same (pcm, done) reader interface as installed TTS studio engines."""
    def __init__(self, config):
        ctx = multiprocessing.get_context("spawn")
        local, remote = ctx.Pipe()
        child = ctx.Process(target=_worker, args=(remote, config), daemon=True)
        try:
            child.start()
        except BaseException:
            local.close()
            raise
        finally:
            remote.close()
        self._child, self._pipe, self._inflight = child, local, False
        try:
            if self._recv(80, 1) != b"R":
                raise ValueError("engine")
        except BaseException:
            self.close()
            raise

    def _recv(self, timeout, capacity):
        if not self._pipe.poll(timeout):
            raise ValueError("timeout")
        try:
            return self._pipe.recv_bytes(capacity)
        except (EOFError, OSError):
            raise ValueError("engine") from None

    def take(self, text):
        if not self._inflight:
            self._pipe.send_bytes(text.encode("utf-8"))
            self._inflight = True
        packet = self._recv(30, _MAX_BLOCK * 2 + 1)
        if packet[:1] not in (b"+", b"=") or len(packet) < 3 or len(packet) % 2 != 1:
            raise ValueError("engine")
        done = packet.startswith(b"=")
        self._inflight = not done
        return packet[1:], done

    def close(self):
        try:
            self._pipe.close()
            self._child.join(.15)
            if self._child.is_alive():
                self._child.terminate()
                self._child.join(.8)
            if self._child.is_alive():
                self._child.kill()
                self._child.join(.5)
            if not self._child.is_alive():
                self._child.close()
        except (OSError, ValueError):
            pass
