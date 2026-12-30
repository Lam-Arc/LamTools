"""Pinned, compact shared-Base artifacts for Windows voices."""
from array import array
from functools import lru_cache
import hashlib
import math
import os
from pathlib import Path
import stat
import struct
import sys
from threading import Lock

MAGIC = b"SNDLORA1"
BASE_SHA256 = "4b9a33a236908dd9435a42f7a396e38038329d053b704342a6413c08544c4fda"
ADAPTER = "adapter.lora"
SPEAKER = "speaker.spk"
MAX_BYTES = 32 * 1024**2
MAX_EXPANDED = 384 * 1024**2
HEADER = struct.Struct("<8s32sI")
RECORD = struct.Struct("<IIIIIf")


def _metadata(path):
    path = path.absolute()
    for parent in (path, *path.parents):
        if parent.is_symlink() or getattr(parent, "is_junction", lambda: False)():
            raise ValueError("integrity")
    resolved = path.resolve(strict=True)
    info = resolved.stat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("integrity")
    return resolved, info


def _identity(info):
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("integrity")
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


# Discovery, training and reading use the same process-local verified bytes.
# Bounded locks also coalesce simultaneous cold reads when callers use threads.
_DIGEST_LOCKS = tuple(Lock() for _ in range(32))


@lru_cache(maxsize=128)
def _digest_cached(path, identity):
    with path.open("rb") as file:
        opened = _identity(os.fstat(file.fileno()))
        # Windows path stat and descriptor fstat can represent ctime
        # differently. Match the common file/time fields across APIs, and
        # compare the full respective snapshots before and after the read.
        same_file = opened[:4] == identity[:4] if os.name == "nt" else opened == identity
        if not same_file:
            raise ValueError("integrity")
        digest = hashlib.file_digest(file, "sha256").hexdigest()
        if _identity(os.fstat(file.fileno())) != opened:
            raise ValueError("integrity")
    return digest


def verified(path, digest, size):
    path = Path(path)
    node, info = _metadata(path)
    identity = _identity(info)
    if info.st_size != size:
        raise ValueError("integrity")
    with _DIGEST_LOCKS[hash(node) % len(_DIGEST_LOCKS)]:
        if _digest_cached(node, identity) != digest:
            raise ValueError("integrity")
        # Re-check even on a cache hit: a same-size file may have been replaced
        # or a different file may now be at the registered location.
        current, current_info = _metadata(path)
        if current != node or _identity(current_info) != identity:
            raise ValueError("integrity")
    return node


def finite_words(data):
    values = array("f")
    values.frombytes(data)
    if sys.byteorder != "little":
        values.byteswap()
    return all(math.isfinite(v) for v in values)


def validate_speaker(path):
    with path.open("rb") as f:
        data = f.read(8193)
    if len(data) != 8192 or not finite_words(data):
        raise ValueError("speaker")


def _shape(layer, target, width, height, rank, scale):
    if (not 0 <= layer < 28 or target not in (0, 1) or not 0 < width <= 4096 or width % 32
            or not 0 < height <= 4096 or not 0 < rank <= 64 or not math.isfinite(scale)):
        raise ValueError("format")


def read(path, base_digest=BASE_SHA256, *, require_native_shape=False):
    """Validate a complete v1 artifact before registering or handing it to native code."""
    with path.open("rb") as f:
        data = f.read(MAX_BYTES + 1)
    if not HEADER.size <= len(data) <= MAX_BYTES:
        raise ValueError("format")
    magic, digest, count = HEADER.unpack_from(data)
    if magic != MAGIC or digest != bytes.fromhex(base_digest) or not 0 < count <= 56:
        raise ValueError("format")
    size, offset = 0, HEADER.size
    seen = set()
    for _ in range(count):
        if offset + RECORD.size > len(data):
            raise ValueError("format")
        layer, target, width, height, rank, scale = RECORD.unpack_from(data, offset)
        _shape(layer, target, width, height, rank, scale)
        # The pinned Talker Base exposes exactly these q/v projection dimensions.
        if require_native_shape and (width, height) != (2048, 2048 if target == 0 else 1024):
            raise ValueError("format")
        key = layer, target
        if key in seen:
            raise ValueError("format")
        seen.add(key)
        offset += RECORD.size
        end = offset + (width + height) * rank * 4
        size += width * height * 2
        if end > len(data) or size > MAX_EXPANDED or not finite_words(data[offset:end]):
            raise ValueError("format")
        offset = end
    if offset != len(data):
        raise ValueError("format")
    return seen


def write(path, records):
    if not 0 < len(records) <= 56:
        raise ValueError("format")
    with path.open("xb") as f:
        f.write(HEADER.pack(MAGIC, bytes.fromhex(BASE_SHA256), len(records)))
        for layer, target, width, height, rank, scale, a, b in records:
            _shape(layer, target, width, height, rank, scale)
            if len(a) != width * rank * 4 or len(b) != height * rank * 4:
                raise ValueError("format")
            f.write(RECORD.pack(layer, target, width, height, rank, scale))
            f.write(a)
            f.write(b)
    return read(path)
