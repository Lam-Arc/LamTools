"""Opaque application references for windows already bound to one control lease.

No discovery, launching, or filesystem lookup occurs here. The native window
actor owns lifecycle validation and serializes calls to this index.
"""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
import ntpath
from uuid import uuid4

from . import installed_apps, win32


def _aumid(hwnd: int, pid: int) -> str:
    if not win32.IS_WINDOWS or win32._window_pid(hwnd) != pid:
        return ""
    try:
        value = installed_apps._window_aumid(hwnd)
        # HWND might have disappeared while the shell property was fetched.
        return value.casefold() if value and win32._window_pid(hwnd) == pid else ""
    except (installed_apps.CatalogUnavailable, OSError):
        return ""


def _normalize_image(path: str) -> str:
    # QueryFullProcessImageName supplies a Win32 absolute path. Normalize its
    # spelling lexically; do not resolve symlinks or inspect user files.
    if path.startswith("\\\\?\\UNC\\"):
        path = "\\\\" + path[8:]
    elif path.startswith("\\\\?\\"):
        path = path[4:]
    drive, _ = ntpath.splitdrive(path)
    if not drive or not ntpath.isabs(path):
        return ""
    return ntpath.normcase(ntpath.normpath(path))


def _process_image(pid: int, process_start: int) -> str:
    if not win32.IS_WINDOWS or pid <= 0 or process_start <= 0:
        return ""
    try:
        kernel = installed_apps._dll("kernel32")
        api = installed_apps._api
        handle = api(kernel, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)(0x1000, False, pid)
        if not handle:
            return ""
        try:
            created, exited, kernel_time, user_time = (w.FILETIME() for _ in range(4))
            if not api(kernel, "GetProcessTimes", w.BOOL, w.HANDLE, *([c.POINTER(w.FILETIME)] * 4))(
                    handle, c.byref(created), c.byref(exited), c.byref(kernel_time), c.byref(user_time)):
                return ""
            start = (created.dwHighDateTime << 32) | created.dwLowDateTime
            if start != process_start:
                return ""
            buffer = c.create_unicode_buffer(32768)
            size = w.DWORD(len(buffer))
            image = api(kernel, "QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD,
                        w.LPWSTR, c.POINTER(w.DWORD))
            return _normalize_image(buffer.value) if image(handle, 0, buffer, c.byref(size)) else ""
        finally:
            api(kernel, "CloseHandle", w.BOOL, w.HANDLE)(handle)
    except OSError:
        return ""


def _identity(hwnd: int, pid: int, process_start: int) -> tuple:
    if value := _aumid(hwnd, pid):
        return ("aumid", value)
    if value := _process_image(pid, process_start):
        return ("exe", value)
    return ("process", pid, process_start)


class ApplicationObjects:
    """Only returns lease-local app refs and explicitly bound window refs."""
    def __init__(self):
        self._refs: dict[tuple, str] = {}
        self._members: dict[str, dict[str, None]] = {}
        self._by_window: dict[str, str] = {}

    def describe(self, hwnd: int, pid: int, process_start: int, window_ref: str) -> str:
        if window_ref in self._by_window:
            return self._by_window[window_ref]
        identity = _identity(hwnd, pid, process_start)
        app_ref = self._refs.get(identity)
        if app_ref is None:
            app_ref = f"app-{uuid4().hex}"
            self._refs[identity] = app_ref
        self._members.setdefault(app_ref, {})[window_ref] = None
        self._by_window[window_ref] = app_ref
        return app_ref

    def windows(self, app_ref: str) -> tuple[str, ...]:
        return tuple(self._members.get(app_ref, ()))

    def knows(self, app_ref: str) -> bool:
        return app_ref in self._members

    def forget(self, window_ref: str) -> None:
        app_ref = self._by_window.pop(window_ref, None)
        if app_ref is not None:
            self._members[app_ref].pop(window_ref, None)

    def clear(self) -> None:
        self._refs.clear()
        self._members.clear()
        self._by_window.clear()
