"""Scoped Windows change notifications with explicit loss detection.

A single overlapped read stays armed between queries. The kernel buffers events;
there is no polling thread or background filesystem scan. A zero-byte result,
invalid record, renamed root or I/O failure invalidates the snapshot.
"""
from __future__ import annotations

from dataclasses import dataclass
import ctypes as C
from ctypes import wintypes as W
import os
import struct
import stat

from .identity import normalize_path


class ChangesLost(RuntimeError):
    """The caller must reopen the watch and rebuild the scoped snapshot."""


@dataclass(frozen=True)
class Change:
    path: str
    action: int


def _changes(root: str, data: bytes) -> list[Change]:
    """Preserve native path/action order without filesystem I/O per record."""
    if not data:
        raise ChangesLost("notification buffer overflow")
    result = []
    pos = 0
    while True:
        if pos + 12 > len(data):
            raise ChangesLost("truncated notification")
        following, action, length = struct.unpack_from("<III", data, pos)
        if action not in range(1, 6) or not length or length % 2 or pos + 12 + length > len(data):
            raise ChangesLost("invalid notification")
        try:
            name = data[pos+12:pos+12+length].decode("utf-16-le")
            path = os.path.normpath(os.path.join(root, name))
            scope = os.path.normcase(root)
            target = os.path.normcase(path)
            if (not name or "\x00" in name or os.path.isabs(name) or os.path.splitdrive(name)[0]
                    or os.path.commonpath([scope,target]) != scope or target == scope):
                raise ValueError(name)
            result.append(Change(path,action))
        except (ValueError, UnicodeError) as exc:
            raise ChangesLost("notification outside watched directory") from exc
        if not following:
            return result
        if following % 4 or following < 12 + length or pos + following >= len(data):
            raise ChangesLost("invalid notification offset")
        pos += following


def _affected_parents(changes: list[Change]) -> set[str]:
    result = set()
    for change in changes:
        path = normalize_path(change.path)
        affected = os.path.dirname(path)
        # Preserve the existing bounded scoped reconciler's behavior.
        if change.action == 3:
            try:
                info = os.stat(path, follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400:
                    affected = path
            except OSError:
                pass
        result.add(affected)
    return result


def _parents(root: str, data: bytes) -> set[str]:
    return _affected_parents(_changes(root,data))


class _Overlapped(C.Structure):
    _fields_ = [("Internal", C.c_size_t), ("InternalHigh", C.c_size_t),
                ("Offset", W.DWORD), ("OffsetHigh", W.DWORD), ("hEvent", W.HANDLE)]


def _api():
    kernel = C.WinDLL("kernel32", use_last_error=True)
    signatures = {
        "CreateFileW": (W.HANDLE, [W.LPCWSTR, W.DWORD, W.DWORD, W.LPVOID, W.DWORD, W.DWORD, W.HANDLE]),
        "CreateEventW": (W.HANDLE, [W.LPVOID, W.BOOL, W.BOOL, W.LPCWSTR]),
        "CloseHandle": (W.BOOL, [W.HANDLE]),
        "ResetEvent": (W.BOOL, [W.HANDLE]),
        "ReadDirectoryChangesW": (W.BOOL, [W.HANDLE, W.LPVOID, W.DWORD, W.BOOL, W.DWORD,
                                          C.POINTER(W.DWORD), C.POINTER(_Overlapped), W.LPVOID]),
        "WaitForSingleObject": (W.DWORD, [W.HANDLE, W.DWORD]),
        "GetOverlappedResult": (W.BOOL, [W.HANDLE, C.POINTER(_Overlapped), C.POINTER(W.DWORD), W.BOOL]),
        "CancelIoEx": (W.BOOL, [W.HANDLE, C.POINTER(_Overlapped)]),
    }
    for name, (res, args) in signatures.items():
        fn = getattr(kernel, name)
        fn.restype, fn.argtypes = res, args
    return kernel


class DirectoryChanges:
    """One explicitly selected directory. Use from one serialized worker."""
    def __init__(self, root: str, *, buffer_size: int = 65536):
        if os.name != "nt":
            raise ChangesLost("Windows notifications unavailable")
        self.root = normalize_path(root)
        self._id = self._identity()
        self._kernel = _api()
        self._file = self._event = None
        self._pending = False
        self._buffer = C.create_string_buffer(buffer_size)
        self._overlap = _Overlapped()
        try:
            # FILE_LIST_DIRECTORY, share R/W/delete, OPEN_EXISTING,
            # BACKUP_SEMANTICS | OVERLAPPED.
            handle = self._kernel.CreateFileW(self.root, 1, 7, None, 3, 0x42000000, None)
            if handle == C.c_void_p(-1).value or not handle:
                raise C.WinError(C.get_last_error())
            self._file = handle
            self._event = self._kernel.CreateEventW(None, True, False, None)
            if not self._event:
                raise C.WinError(C.get_last_error())
            self._arm()
        except Exception:
            self.close()
            raise

    def _identity(self):
        info = os.stat(self.root, follow_symlinks=False)
        if not os.path.isdir(self.root) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ChangesLost("watched root no longer a plain directory")
        return info.st_dev, info.st_ino

    def _arm(self):
        if not self._kernel.ResetEvent(self._event):
            raise C.WinError(C.get_last_error())
        self._overlap = _Overlapped(hEvent=self._event)
        # Name, directory name, attributes, size, last write, creation.
        accepted = self._kernel.ReadDirectoryChangesW(
            self._file, self._buffer, len(self._buffer), True, 0x5F,
            None, C.byref(self._overlap), None)
        if not accepted and C.get_last_error() != 997:  # ERROR_IO_PENDING
            raise C.WinError(C.get_last_error())
        self._pending = True

    def drain(self) -> set[str]:
        return _affected_parents(self.drain_events())

    def drain_events(self) -> list[Change]:
        if not self._file or self._identity() != self._id:
            raise ChangesLost("watched root replaced")
        changes = []
        for _ in range(64):  # Never starve the caller on a continuously busy tree.
            state = self._kernel.WaitForSingleObject(self._event, 0)
            if state == 258:
                return changes
            if state != 0:
                raise C.WinError(C.get_last_error())
            count = W.DWORD()
            ok = self._kernel.GetOverlappedResult(self._file, C.byref(self._overlap), C.byref(count), False)
            self._pending = False
            if not ok:
                raise ChangesLost(f"notification failed: {C.get_last_error()}")
            data = C.string_at(self._buffer, count.value)
            self._arm()
            changes.extend(_changes(self.root, data))
        raise ChangesLost("notification stream too busy")

    def close(self):
        if self._file:
            if self._pending:
                # Keep overlapped memory alive until cancellation completes.
                self._kernel.CancelIoEx(self._file, C.byref(self._overlap))
                count = W.DWORD()
                self._kernel.GetOverlappedResult(self._file, C.byref(self._overlap), C.byref(count), True)
                self._pending = False
            self._kernel.CloseHandle(self._file)
            self._file = None
        if self._event:
            self._kernel.CloseHandle(self._event)
            self._event = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
