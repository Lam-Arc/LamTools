"""Extract file-specific Windows icons without launching the file."""

import ctypes
from ctypes import wintypes as win
from functools import lru_cache
import io
import os
import stat
from pathlib import Path


ICON_EXTENSIONS = frozenset({".exe", ".dll", ".cpl", ".scr", ".ico", ".lnk", ".url", ".pyd", ".ocx", ".icl", ".cur"})
ICON_SIZE = 48


LOCAL_DRIVES = frozenset({"fixed", "removable", "ram"})


def drive_type(path: str) -> str:
    if os.name != "nt":
        return "fixed"
    root = Path(path).anchor
    if len(root) != 3 or root[1:] != ":\\" or not root[0].isascii() or not root[0].isalpha():
        return "unknown"
    kind = ctypes.windll.kernel32.GetDriveTypeW(root)
    return {2: "removable", 3: "fixed", 4: "network", 5: "optical", 6: "ram"}.get(kind, "unknown")


# (只从本地常规文件读取图标资源，跳过网络映射和重解析点)。
def local_icon_source(path: str) -> bool:
    target = Path(path)
    if not target.is_absolute() or drive_type(path) not in LOCAL_DRIVES or ".." in target.parts or ":" in path[2:]:
        return False
    try:
        for part in (*reversed(target.parents), target):
            info = part.lstat()
            if getattr(info, "st_file_attributes", 0) & 0x400 or stat.S_ISLNK(info.st_mode):
                return False
        return stat.S_ISREG(info.st_mode)
    except (OSError, ValueError):
        return False


class ShellFileInfo(ctypes.Structure):
    _fields_ = [
        ("icon", win.HANDLE), ("index", ctypes.c_int), ("attributes", win.DWORD),
        ("name", win.WCHAR * 260), ("type", win.WCHAR * 80),
    ]


class BitmapHeader(ctypes.Structure):
    _fields_ = [
        ("size", win.DWORD), ("width", win.LONG), ("height", win.LONG),
        ("planes", win.WORD), ("bits", win.WORD), ("compression", win.DWORD),
        ("image_size", win.DWORD), ("x", win.LONG), ("y", win.LONG),
        ("colors", win.DWORD), ("important", win.DWORD),
    ]


@lru_cache(maxsize=1)
def _windows_libraries():
    shell, user, gdi, com = (ctypes.WinDLL(name) for name in ("shell32", "user32", "gdi32", "ole32"))
    handle = win.HANDLE
    pointer = ctypes.POINTER
    for library, name, result, arguments in (
        (shell, "SHDefExtractIconW", win.LONG, [win.LPCWSTR, ctypes.c_int, win.UINT, pointer(handle), pointer(handle), win.UINT]),
        (shell, "SHGetFileInfoW", ctypes.c_size_t, [win.LPCWSTR, win.DWORD, pointer(ShellFileInfo), win.UINT, win.UINT]),
        (user, "DrawIconEx", win.BOOL, [handle, ctypes.c_int, ctypes.c_int, handle, ctypes.c_int, ctypes.c_int, win.UINT, handle, win.UINT]),
        (user, "DestroyIcon", win.BOOL, [handle]),
        (gdi, "CreateCompatibleDC", handle, [handle]),
        (gdi, "CreateDIBSection", handle, [handle, pointer(BitmapHeader), win.UINT, pointer(ctypes.c_void_p), handle, win.DWORD]),
        (gdi, "SelectObject", handle, [handle, handle]),
        (gdi, "GdiFlush", win.BOOL, []),
        (gdi, "DeleteObject", win.BOOL, [handle]),
        (gdi, "DeleteDC", win.BOOL, [handle]),
        (com, "CoInitialize", win.LONG, [ctypes.c_void_p]),
        (com, "CoUninitialize", None, []),
    ):
        function = getattr(library, name)
        function.restype = result
        function.argtypes = arguments
    return shell, user, gdi, com


def _extract_icon(shell, user, com, path: str, suffix: str) -> int | None:
    if suffix in {".lnk", ".url"}:
        # Resolve shortcut-specific artwork through the Windows shell.
        initialized = com.CoInitialize(None) >= 0
        try:
            info, generic = ShellFileInfo(), ShellFileInfo()
            has_icon = shell.SHGetFileInfoW(path, 0, ctypes.byref(info), ctypes.sizeof(info), 0x4100)
            # A different name bypasses the shell's cache for this shortcut.
            generic_name = f"sunday-icon-placeholder{suffix}"
            has_generic = shell.SHGetFileInfoW(generic_name, 0x80, ctypes.byref(generic), ctypes.sizeof(generic), 0x4010)
            if has_icon and (not has_generic or info.index != generic.index):
                return info.icon
            if info.icon:
                user.DestroyIcon(info.icon)
            return None
        finally:
            if initialized:
                com.CoUninitialize()
    icon = win.HANDLE()
    shell.SHDefExtractIconW(path, 0, 0, ctypes.byref(icon), None, ICON_SIZE)
    return icon.value


def _draw_icon(user, gdi, icon: int) -> bytes:
    from PIL import Image

    size = ICON_SIZE
    dc = gdi.CreateCompatibleDC(None)
    if not dc:
        return b""
    bits = ctypes.c_void_p()
    header = BitmapHeader(ctypes.sizeof(BitmapHeader), size, -size, 1, 32)
    bitmap = gdi.CreateDIBSection(dc, ctypes.byref(header), 0, ctypes.byref(bits), None, 0)
    if not bitmap:
        gdi.DeleteDC(dc)
        return b""
    previous = gdi.SelectObject(dc, bitmap)
    try:
        # Two matte colors recover both modern ARGB and legacy masked icons.
        layers = []
        length = size * size * 4
        for background in (0, 255):
            ctypes.memset(bits, background, length)
            if not user.DrawIconEx(dc, 0, 0, icon, size, size, 0, None, 3):
                return b""
            gdi.GdiFlush()
            layers.append(ctypes.string_at(bits, length))
        rgba = Image.new("RGBA", (size, size))
        pixels = []
        for offset in range(0, length, 4):
            blue, green, red = layers[0][offset:offset + 3]
            light_blue, light_green, light_red = layers[1][offset:offset + 3]
            alpha = 255 - max(0, light_blue - blue, light_green - green, light_red - red)
            color = [min(255, (value * 255 + alpha // 2) // alpha) if alpha else 0 for value in (red, green, blue)]
            pixels.append((*color, alpha))
        rgba.putdata(pixels)
        output = io.BytesIO()
        rgba.save(output, format="PNG")
        return output.getvalue()
    finally:
        gdi.SelectObject(dc, previous)
        gdi.DeleteObject(bitmap)
        gdi.DeleteDC(dc)


# (只读取文件的 Windows 图标资源，不启动文件)。
def read_native_icon(path: str) -> bytes:
    suffix = Path(path).suffix.lower()
    if os.name != "nt" or suffix not in ICON_EXTENSIONS or not local_icon_source(path):
        return b""
    shell, user, gdi, com = _windows_libraries()
    icon = _extract_icon(shell, user, com, path, suffix)
    if not icon:
        return b""
    try:
        return _draw_icon(user, gdi, icon)
    finally:
        user.DestroyIcon(icon)
