"""Pinned, compact shared-Base artifacts for Windows voices."""
from array import array
from functools import lru_cache
import hashlib
import math
from pathlib import Path
import struct
import sys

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
    stat = resolved.stat()
    if not resolved.is_file():
        raise ValueError("integrity")
    return resolved, stat


@lru_cache(maxsize=128)
def _digest_cached(path, size, modified, inode, ctime):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def verified(path, digest, size):
    node, st = _metadata(Path(path))
    if st.st_size != size or _digest_cached(node, st.st_size, st.st_mtime_ns, st.st_ino, st.st_ctime_ns) != digest:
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
