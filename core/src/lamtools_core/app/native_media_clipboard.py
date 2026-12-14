"""One-shot Unicode text adapters for an explicitly authorized remote action."""
from __future__ import annotations

import ctypes as C
from ctypes import wintypes as W

from .native_media_lease import MAX_CLIPBOARD_UTF8


def read_windows_text() -> str | None:
    from lamtools_core.computer_use import win32

    win32._require_windows()
    user32 = win32.user32
    kernel32 = win32.kernel32
    # These are immediate calls; no listener, worker timer or delayed rendering.
    user32.IsClipboardFormatAvailable.argtypes = (W.UINT,)
    user32.IsClipboardFormatAvailable.restype = W.BOOL
    user32.GetClipboardData.argtypes = (W.UINT,)
    user32.GetClipboardData.restype = W.HANDLE
    kernel32.GlobalSize.argtypes = (W.HGLOBAL,)
    kernel32.GlobalSize.restype = C.c_size_t
    if not user32.OpenClipboard(None):
        raise OSError(str(win32._last_error("OpenClipboard")))
    try:
        if not user32.IsClipboardFormatAvailable(win32.CF_UNICODETEXT):
            return None
        handle = user32.GetClipboardData(win32.CF_UNICODETEXT)
        if not handle:
            raise OSError(str(win32._last_error("GetClipboardData")))
        length = min(kernel32.GlobalSize(handle), (MAX_CLIPBOARD_UTF8 + 1) * 2)
        if length < 2:
            raise ValueError("clipboard has no terminated text")
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            raise OSError(str(win32._last_error("GlobalLock")))
        try:
            raw = C.string_at(pointer, length)
            for i in range(0, length - 1, 2):
                if raw[i:i+2] == b"\x00\x00":
                    return raw[:i].decode("utf-16-le")
            raise ValueError("clipboard text is too large or unterminated")
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def write_windows_text(text: str, permit) -> None:
    from lamtools_core.computer_use import win32

    win32._require_windows()
    user32 = win32.user32
    # EmptyClipboard needs a real owner for SetClipboardData. This message-only
    # window is invisible and immediately destroyed on the same calling thread.
    user32.CreateWindowExW.argtypes = (W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD,
                                       C.c_int, C.c_int, C.c_int, C.c_int,
                                       W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID)
    user32.CreateWindowExW.restype = W.HWND
    user32.DestroyWindow.argtypes = (W.HWND,)
    user32.DestroyWindow.restype = W.BOOL
    owner = user32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, W.HWND(-3), None, None, None)
    if not owner:
        raise OSError(str(win32._last_error("CreateWindowExW")))
    try:
        try:
            win32.set_clipboard_text(text, owner_window=owner, permit=permit)
        except win32.Win32Error as error:
            raise OSError("clipboard unavailable") from error
    finally:
        user32.DestroyWindow(owner)
