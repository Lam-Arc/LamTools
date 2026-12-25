"""Cheap same-open-file identity for reusing a Tide verification, not a trust boundary."""
from __future__ import annotations

import asyncio
import ctypes
from ctypes import wintypes
from functools import lru_cache
import hashlib
import errno
import time
import os
from pathlib import Path
from typing import NamedTuple
from collections.abc import Mapping


class FileStamp(NamedTuple):
    kind: str
    volume: int
    file_id: int
    size: int
    write: int
    change: int

    @property
    def reusable(self) -> bool:
        return self.kind in ("nt-change", "posix") and bool(self.file_id and self.change)


class _BasicInfo(ctypes.Structure):
    _fields_ = [(name, ctypes.c_int64) for name in ("creation", "access", "write", "change")] + [
        ("attributes", wintypes.DWORD),
    ]


class _FileIdInfo(ctypes.Structure):
    _fields_ = [("volume", ctypes.c_uint64), ("file_id", ctypes.c_ubyte * 16)]


@lru_cache(maxsize=1)
def _win_file_info():
    query = ctypes.WinDLL("kernel32", use_last_error=True).GetFileInformationByHandleEx
    query.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    query.restype = wintypes.BOOL
    return query


def stamp_stream(stream) -> FileStamp:
    current = os.fstat(stream.fileno())
    if os.name == "nt":
        import msvcrt
        try:
            query = _win_file_info()
            handle = msvcrt.get_osfhandle(stream.fileno())
            basic = _BasicInfo()
            if query(handle, 0, ctypes.byref(basic), ctypes.sizeof(basic)):
                info = _FileIdInfo()
                if query(handle, 18, ctypes.byref(info), ctypes.sizeof(info)):
                    volume, file_id = info.volume, int.from_bytes(info.file_id, "little")
                    if file_id:
                        return FileStamp("nt-change", volume, file_id, current.st_size, basic.write, basic.change)
                return FileStamp("nt-change", current.st_dev, current.st_ino, current.st_size, basic.write, basic.change)
        except OSError:
            pass
        # Windows stat ctime can be the creation date: meaningful for a
        # same-attempt check, not enough to reuse a past verification.
        return FileStamp("nt-stat", current.st_dev, current.st_ino, current.st_size,
                         current.st_mtime_ns, current.st_ctime_ns)
    return FileStamp("posix", current.st_dev, current.st_ino, current.st_size,
                     current.st_mtime_ns, current.st_ctime_ns)


def open_verification_read(path: Path):
    """Retry only opening an immutable input; do not retry hashing or writes.

    Windows CRT open maps sharing violations to EACCES without winerror.
    A brief scanner/download handle must not abort an otherwise valid deployment.
    Permanent access denial remains an error; neither permissions nor files change.
    """
    for delay in (0.05, 0.10, 0.20, None):
        try:
            return path.open("rb")
        except PermissionError as error:
            if (os.name != "nt" or delay is None or
                    (getattr(error, "winerror", None) not in (5, 32, 33)
                     and error.errno not in (errno.EACCES, errno.EPERM))):
                raise
            time.sleep(delay)


def stamp_path(path: Path) -> FileStamp:
    with open_verification_read(path) as stream:
        return stamp_stream(stream)


_CHANGED = "模型文件在校验或准备期间被修改、替换或移走，请重新选择。"


def unchanged(path: Path, stamp: FileStamp) -> None:
    try:
        if stamp_path(path) == stamp:
            return
    except OSError:
        pass
    raise ValueError(_CHANGED)


class Verification:
    """One run's checked inputs, plus reusable facts from the existing registry."""

    def __init__(self, records=None):
        self.records = dict(records) if isinstance(records, Mapping) else {}
        self.checked: dict[Path, FileStamp] = {}

    @staticmethod
    def _identity(stamp: FileStamp) -> str:
        return f"{stamp.kind}:{stamp.volume:x}:{stamp.file_id:x}"

    def known(self, stamp: FileStamp) -> str | None:
        row = self.records.get(self._identity(stamp)) if stamp.reusable else None
        if isinstance(row, dict) and row.get("stamp") == list(stamp):
            digest = row.get("digest")
            if isinstance(digest, str) and len(digest) == 64:
                try:
                    if len(bytes.fromhex(digest)) == 32:
                        return digest
                except ValueError:
                    pass
        return None

    def remember(self, path: Path, stamp: FileStamp, digest: str) -> None:
        self.checked[path] = stamp
        if stamp.reusable:
            self.records[self._identity(stamp)] = {"stamp": list(stamp), "digest": digest}

    def receipt_after_rename(self, path: Path, before: FileStamp, digest: str) -> None:
        after = stamp_path(path)
        # Publishing a verified freshly written .part changes ChangeTime.
        # The filesystem move must preserve the same object, length and write time.
        if not before.reusable or before[:-1] != after[:-1]:
            return
        self.remember(path, after, digest)

    def confirm_paths(self) -> None:
        for path, stamp in self.checked.items():
            unchanged(path, stamp)


async def verify_file(path: Path, progress, *, verification: Verification,
                      pin=None, header=None) -> tuple[str, FileStamp]:
    """Read once on a miss, hashing bytes from the same object as its stamp."""
    invalid = "模型校验失败。请检查文件或更换模型目录，未覆盖已有文件。"
    with await asyncio.to_thread(open_verification_read, path) as stream:
        before = stamp_stream(stream)
        if pin is not None and before.size != pin.size:
            raise ValueError(invalid)
        digest = verification.known(before)
        if pin is not None and digest is not None and digest != pin.digest:
            raise ValueError(invalid)
        if digest is None:
            hasher = hashlib.sha256()
            if header is not None:
                first = stream.read(4096)
                header(first, before.size)
                hasher.update(first)
            progress("hf_check", 0)
            while chunk := await asyncio.to_thread(stream.read, 4 * 1024 * 1024):
                hasher.update(chunk)
                progress("hf_check", stream.tell() * 100 // max(1, before.size))
            if stream.tell() != before.size:
                raise ValueError(_CHANGED)
            digest = hasher.hexdigest()
            if pin is not None and digest != pin.digest:
                raise ValueError(invalid)
            progress("hf_check", 100)
        elif header is not None:
            # The same content may have been verified earlier as an official
            # download; keep the bounded .strata header check on this entry.
            header(stream.read(4096), before.size)
        if stamp_stream(stream) != before:
            raise ValueError(_CHANGED)
    unchanged(path, before)
    verification.remember(path, before, digest)
    return digest, before
