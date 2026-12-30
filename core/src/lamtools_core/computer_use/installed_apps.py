"""Demand-only lookup in Windows' registered application folder.

Neither catalog records nor executable identities go into model context. The
desktop adapter supplies one catalog label; Windows supplies a unique local ID.
"""
from __future__ import annotations

import ctypes as c
import os
import re
import subprocess
import unicodedata
from contextlib import contextmanager
from ctypes import wintypes as w
from dataclasses import dataclass
from pathlib import PureWindowsPath
from typing import Literal
from uuid import UUID

from . import win32


# Native shell identifiers and property keys from the Windows SDK.
_GUID = c.c_ubyte * 16
_PPTR = c.POINTER(c.c_void_p)
_HRESULT = c.c_long


def _guid(value: str) -> _GUID:
    return _GUID.from_buffer_copy(UUID(value).bytes_le)


class _PropertyKey(c.Structure):
    _fields_ = [("fmtid", _GUID), ("id", w.DWORD)]


class _Variant(c.Structure):
    # PROPVARIANT's value union includes pointer + count/pointer members.
    _fields_ = [("vt", c.c_ushort), ("reserved", c.c_ushort * 3),
                ("value", c.c_void_p * 2)]


_APPS = _guid("1e87508d-89c2-42f0-8a7e-645a0f50ca58")
_ITEM = _guid("43826d1e-e718-42ee-bc55-a1e261c37bfe")
_ITEM2 = _guid("7e9fb0d3-919f-4307-ab2e-9b1860310c93")
_ENUM_HANDLER = _guid("94f60519-2850-4924-aa5a-d15e84868039")
_ENUM = _guid("70629033-e363-4a28-a567-0db78006e6d7")
_STORE = _guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99")
_ACTIVATION_CLASS = _guid("45ba127d-10a8-46ea-8ab7-56ea9078943c")
_ACTIVATION = _guid("2e941141-7f97-4756-ba1d-9decde894a3d")
_AUMID = _PropertyKey(_guid("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3"), 5)
_TARGET = _PropertyKey(_guid("b9b4b3fc-2b51-4a42-b5d8-324146afcf25"), 2)
_ARGS = _PropertyKey(_guid("436f2667-14e2-4feb-b30a-146c53b5b674"), 100)
_PACKAGED = re.compile(r"[\w.-]+_[a-z0-9]{13}![a-z0-9_.-]+", re.I | re.ASCII)
_EXEC_BLOCKED = frozenset((
    "cmd.exe", "powershell.exe", "powershell_ise.exe", "pwsh.exe", "wt.exe",
    "windowsterminal.exe", "wscript.exe", "cscript.exe", "mshta.exe", "rundll32.exe",
    "reg.exe", "regedit.exe", "regsvr32.exe", "msiexec.exe", "wsl.exe", "bash.exe",
    "python.exe", "pythonw.exe", "py.exe", "node.exe", "winget.exe", "mmc.exe",
))
_PACKAGES_BLOCKED = ("microsoft.windowsterminal", "microsoft.powershell",
                     "microsoft.desktopappinstaller", "microsoft.sechealthui")


class CatalogUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class InstalledApp:
    label: str
    aumid: str = ""
    executable: str = ""

    @property
    def identity(self) -> tuple[str, str]:
        return ("app", self.aumid.casefold()) if self.aumid else ("exe", os.path.normcase(self.executable))


@dataclass(frozen=True)
class Resolution:
    status: Literal["unique", "missing", "ambiguous", "unavailable"]
    app: InstalledApp | None = None


def _normal(label: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", label).casefold().split())


def _dll(name: str):
    return c.WinDLL(name, use_last_error=True)


def _api(dll, name, returns, *args):
    f = getattr(dll, name)
    f.restype, f.argtypes = returns, args
    return f


def _method(obj, index, returns, *args):
    vtable = c.cast(obj, c.POINTER(c.POINTER(c.c_void_p)))[0]
    return c.WINFUNCTYPE(returns, c.c_void_p, *args)(vtable[index])


@contextmanager
def _com():
    if not win32.IS_WINDOWS:
        raise CatalogUnavailable()
    ole = _dll("ole32")
    status = _api(ole, "CoInitializeEx", _HRESULT, c.c_void_p, w.DWORD)(None, 2)
    # A thread already in MTA may still call the shell through COM proxies.
    if status < 0 and (status & 0xffffffff) != 0x80010106:
        raise CatalogUnavailable()
    try:
        yield ole
    finally:
        if status >= 0:
            ole.CoUninitialize()


@contextmanager
def _interface():
    obj = c.c_void_p()
    try:
        yield obj
    finally:
        if obj:
            _method(obj, 2, w.ULONG)(obj)


def _shell_string(ole, obj, slot, arg_type, argument) -> str:
    out = c.c_void_p()
    try:
        hr = _method(obj, slot, _HRESULT, arg_type, _PPTR)(obj, argument, c.byref(out))
        return c.wstring_at(out) if hr >= 0 and out else ""
    finally:
        if out:
            _api(ole, "CoTaskMemFree", None, c.c_void_p)(out)


def _package_allowed(aumid: str) -> bool:
    return bool(_PACKAGED.fullmatch(aumid)) and not aumid.casefold().startswith(_PACKAGES_BLOCKED)


def _local_exe(path: str) -> str:
    p = PureWindowsPath(path)
    if not (p.is_absolute() and len(p.drive) == 2 and p.drive[1:] == ":" and
            p.drive[0].isascii() and p.drive[0].isalpha() and p.suffix.casefold() == ".exe" and
            p.name.casefold() not in _EXEC_BLOCKED and ".." not in p.parts):
        return ""
    # Do not reach network drives when identifying or launching an app.
    drive = _api(_dll("kernel32"), "GetDriveTypeW", w.UINT, w.LPCWSTR)
    return str(p) if drive(p.anchor) == 3 and os.path.isfile(p) else ""


def _is_start_menu_annotation(arguments: str) -> bool:
    # These registered launch-source annotations do not select a different
    # application/document or carry user data. Never pass shortcut arguments
    # through to the process.
    return arguments.strip() in ("", "--source-shortcut-location=start-menu", "--scene=startmenu")


def _catalog(name: str):
    with _com() as ole, _interface() as folder, _interface() as items:
        shell = _dll("shell32")
        get_folder = _api(shell, "SHGetKnownFolderItem", _HRESULT, c.c_void_p, w.DWORD,
                          w.HANDLE, c.c_void_p, _PPTR)
        if get_folder(c.byref(_APPS), 0, None, c.byref(_ITEM), c.byref(folder)) < 0 or not folder:
            raise CatalogUnavailable()
        bind = _method(folder, 3, _HRESULT, c.c_void_p, c.c_void_p, c.c_void_p, _PPTR)
        if bind(folder, None, c.byref(_ENUM_HANDLER), c.byref(_ENUM), c.byref(items)) < 0 or not items:
            raise CatalogUnavailable()
        query = _normal(name)
        for _ in range(4096):
            with _interface() as item:
                hr = _method(items, 3, _HRESULT, w.ULONG, _PPTR, c.POINTER(w.ULONG))(
                    items, 1, c.byref(item), None)
                if hr == 1 and not item:
                    return
                if hr != 0 or not item:
                    raise CatalogUnavailable()
                # SIGDN_NORMALDISPLAY. Unrelated entries have no properties read.
                label = _shell_string(ole, item, 5, w.DWORD, 0)
                if not label or _normal(label) != query:
                    continue
                with _interface() as details:
                    qi = _method(item, 0, _HRESULT, c.c_void_p, _PPTR)
                    if qi(item, c.byref(_ITEM2), c.byref(details)) < 0 or not details:
                        continue
                    def prop(key):
                        return _shell_string(ole, details, 17, c.c_void_p, c.byref(key))
                    aumid = prop(_AUMID)
                    if _PACKAGED.fullmatch(aumid):
                        if _package_allowed(aumid):
                            yield InstalledApp(label, aumid=aumid)
                        continue
                    # No shortcut arguments are passed to the process; entries
                    # which depend on arguments (e.g. PWAs) are not a match.
                    arguments = prop(_ARGS)
                    if _is_start_menu_annotation(arguments) and (
                            target := _local_exe(prop(_TARGET))):
                        yield InstalledApp(label, executable=target)
        raise CatalogUnavailable()


def resolve(name: str) -> Resolution:
    if (not isinstance(name, str) or not name.strip() or any(ord(ch) < 32 for ch in name)
            or re.match(r"^(?:[A-Za-z]:[\\/]|[\\/]|[A-Za-z][A-Za-z0-9+.-]*://)", name.strip())):
        return Resolution("missing")
    matches: dict[tuple[str, str], InstalledApp] = {}
    try:
        for app in _catalog(name):
            if _normal(app.label) == _normal(name):
                matches.setdefault(app.identity, app)
    except (CatalogUnavailable, OSError):
        return Resolution("unavailable")
    if len(matches) > 1:
        return Resolution("ambiguous")
    return Resolution("unique", next(iter(matches.values()))) if matches else Resolution("missing")


def launch(app: InstalledApp) -> None:
    """Only call with an opaque record from the local lookup, not model fields."""
    if app.aumid:
        if not _package_allowed(app.aumid):
            raise CatalogUnavailable()
        with _com() as ole, _interface() as manager:
            create = _api(ole, "CoCreateInstance", _HRESULT, c.c_void_p, c.c_void_p,
                          w.DWORD, c.c_void_p, _PPTR)
            hr = create(c.byref(_ACTIVATION_CLASS), None, 1, c.byref(_ACTIVATION), c.byref(manager))
            if hr < 0 or not manager:
                raise CatalogUnavailable()
            activate = _method(manager, 3, _HRESULT, w.LPCWSTR, w.LPCWSTR, w.DWORD, c.POINTER(w.DWORD))
            pid = w.DWORD()
            # AO_NONE, no arguments. The returned PID is not a success receipt.
            if activate(manager, app.aumid, None, 0, c.byref(pid)) < 0:
                raise CatalogUnavailable()
        return
    target = _local_exe(app.executable)
    if not target:
        raise CatalogUnavailable()
    # An exact local CreateProcess target; no command interpreter, arguments,
    # special verbs or UAC escalation. Set the app directory as its own cwd.
    subprocess.Popen([target], executable=target, shell=False, cwd=os.path.dirname(target),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _window_aumid(hwnd: int) -> str:
    with _com() as ole, _interface() as prop_store:
        get_store = _api(_dll("shell32"), "SHGetPropertyStoreForWindow", _HRESULT,
                         w.HWND, c.c_void_p, _PPTR)
        if get_store(hwnd, c.byref(_STORE), c.byref(prop_store)) < 0 or not prop_store:
            return ""
        prop = _Variant()
        try:
            get = _method(prop_store, 5, _HRESULT, c.c_void_p, c.POINTER(_Variant))
            # VT_LPWSTR as specified for this key.
            if get(prop_store, c.byref(_AUMID), c.byref(prop)) >= 0 and prop.vt == 31 and prop.value[0]:
                return c.wstring_at(prop.value[0])
            return ""
        finally:
            _api(ole, "PropVariantClear", _HRESULT, c.POINTER(_Variant))(c.byref(prop))


def window_matches(app: InstalledApp, hwnd: int, pid: int) -> bool:
    """Verify package or full process image; a title/launcher PID is not enough."""
    if not win32.IS_WINDOWS or not hwnd or not pid:
        return False
    if app.aumid:
        try:
            if value := _window_aumid(hwnd):
                return value.casefold() == app.aumid.casefold()
        except (CatalogUnavailable, OSError):
            pass
    kernel = _dll("kernel32")
    open_process = _api(kernel, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
    handle = open_process(0x1000, False, pid)
    if not handle:
        return False
    try:
        buffer = c.create_unicode_buffer(32768 if app.executable else 512)
        size = w.DWORD(len(buffer))
        if app.aumid:
            get_aumid = _api(kernel, "GetApplicationUserModelId", w.LONG, w.HANDLE,
                             c.POINTER(w.DWORD), w.LPWSTR)
            return get_aumid(handle, c.byref(size), buffer) == 0 and buffer.value.casefold() == app.aumid.casefold()
        image = _api(kernel, "QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD,
                     w.LPWSTR, c.POINTER(w.DWORD))
        return bool(image(handle, 0, buffer, c.byref(size))) and (
            os.path.normcase(buffer.value) == os.path.normcase(app.executable))
    finally:
        _api(kernel, "CloseHandle", w.BOOL, w.HANDLE)(handle)
