"""Advisory byte estimates for first-party, version-bound download caches."""
from __future__ import annotations

from functools import lru_cache
import hashlib
from pathlib import Path
import re
import time


def _identity(p: Path):
    s = p.stat()
    return (s.st_size, s.st_mtime_ns, s.st_ctime_ns, s.st_dev, s.st_ino)


def _verify_complete(p: Path, digest: str, identity: tuple) -> bool:
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == digest and _identity(p) == identity


# Avoid caching filesystem timestamps for freshly rewritten files. Some Windows
# volumes report both same-size writes in one clock tick as the same identity.
_stable_verified = lru_cache(maxsize=36)(_verify_complete)


def retained_bytes(part: Path, digest: str, size: int) -> int:
    """A safe, read-only estimate. The downloader revalidates on every use."""
    if (not re.fullmatch(r"[a-f0-9]{64}", digest) or type(size) is not int or size <= 0
            or any(p.is_symlink() or p.is_junction() for p in (part, *part.parents))):
        return 0
    try:
        if not part.is_file():
            return 0
        identity = _identity(part)
        length = identity[0]
        if 0 <= length < size:
            return length
        verify = _stable_verified if time.time_ns() - identity[1] > 2_000_000_000 and not part.name.endswith(".part") else _verify_complete
        return size if length == size and verify(part, digest, identity) else 0
    except OSError:
        # The owner may have moved or replaced the file while status was read.
        return 0


def pinned_installed(path: Path, digest: str, size: int) -> bool:
    return size > 0 and retained_bytes(path, digest, size) == size


def pinned_remaining(root: Path, digest: str, size: int) -> int:
    part = root / "download-parts-v1" / f"{digest}-{size}.part"
    return size - retained_bytes(part, digest, size)
