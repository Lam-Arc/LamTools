"""Passive presentation of the existing, explicitly routed Computer Use target.

The border is its own non-activating layered ring, immediately *behind* the
target in Windows Z-order. It cannot paint on a window in front of the target.
This module never reads input, changes the target style or moves another window.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes as w
from dataclasses import dataclass
from functools import lru_cache
from math import cos, hypot, pi, sin
import sys
import threading
from typing import Callable

COLOR_RGB = (123, 98, 201)  # Sunday computer-use violet
OPACITY = 224
_LOGICAL_STROKE = 2
Rect = tuple[int, int, int, int]
Color = bytes


def _scaled(logical: int, dpi: int) -> int:
    return (logical * dpi + 48) // 96


def _corner_size(preference: int | None, style: int, *, maximized: bool, tiled: bool,
                 custom_shape: bool) -> int:
    # DWM exposes the choice, not a geometrical radius. Only predict the
    # conventional Windows 11 corners; unknown/custom silhouettes stay square.
    if maximized or tiled or custom_shape or preference in (None, 1):
        return 0
    if preference == 3:  # DWMWCP_ROUNDSMALL
        return 4
    if preference == 2 or (preference == 0 and style & (0x00400000 | 0x00040000)):
        return 8  # DWMWCP_ROUND, or the normal Windows 11 framed default
    return 0


def _tiles_area(rect: Rect, area: Rect, dpi: int) -> bool:
    # No public DWM snap flag for another application's window. Use only
    # monitor/work-area edge alignment for the unmistakable common layouts.
    left, top, right, bottom = rect
    x0, y0, x1, y1 = area
    tolerance = max(1, _scaled(2, dpi))
    hits = tuple(abs(a-b) <= tolerance for a, b in zip(rect, area))
    vertical = hits[1] and hits[3]
    horizontal = hits[0] and hits[2]
    width, height = right-left, bottom-top
    if vertical and (hits[0] or hits[2]) and width >= (x1-x0)//4:
        return True
    if horizontal and (hits[1] or hits[3]) and height >= (y1-y0)//4:
        return True
    return ((hits[0] or hits[2]) and (hits[1] or hits[3])
            and abs(2*width-(x1-x0)) <= 2*tolerance
            and abs(2*height-(y1-y0)) <= 2*tolerance)


@dataclass(frozen=True)
class Target:
    hwnd: int
    thread: int
    pid: int


@dataclass(frozen=True)
class Placement:
    x: int
    y: int
    width: int
    height: int
    stroke: int
    corner: int


def placement(rect: Rect, dpi: int, corner_logical: int = 0) -> Placement | None:
    left, top, right, bottom = rect
    if right <= left or bottom <= top or dpi <= 0:
        return None
    stroke = max(1, _scaled(_LOGICAL_STROKE, dpi))
    corner = min(_scaled(corner_logical, dpi), min(right-left, bottom-top)//2)
    return Placement(left-stroke, top-stroke, right-left+2*stroke,
                     bottom-top+2*stroke, stroke, corner)


def _pixel(alpha: int) -> Color:
    r, g, b = COLOR_RGB
    return bytes(((b*alpha+127)//255, (g*alpha+127)//255, (r*alpha+127)//255, alpha))


_INK = _pixel(OPACITY)


def _offset_left(y: float, radius: int, stroke: int) -> float:
    # A quartic superellipse has zero curvature where it joins its straight
    # edges. Its outward parallel curve keeps those G2 joins and the same
    # normal stroke thickness, rather than shrinking a second unrelated corner.
    center = radius + stroke
    if y >= center:
        return 0
    lo, hi = 0.0, pi/2
    for _ in range(20):
        angle = (lo+hi)/2
        a, b = cos(angle)**.5, sin(angle)**.5
        an, bn = a**3, b**3
        normal = hypot(an, bn)
        if center-radius*b-stroke*bn/normal > y:
            lo = angle
        else:
            hi = angle
    a, b = cos((lo+hi)/2)**.5, sin((lo+hi)/2)**.5
    return center-radius*a-stroke*a**3/hypot(a**3, b**3)


@lru_cache(maxsize=64)
def _corner_rows(radius: int, stroke: int) -> tuple[tuple[Color, Color], ...]:
    side = radius + stroke
    samples = 8
    rows = []
    for row in range(side):
        coverage = [0.] * side
        for sub in range(samples):
            y = row + (sub+.5)/samples
            left = _offset_left(y, radius, stroke)
            inner = side if y < stroke else side-radius*(1-((side-y)/radius)**4)**.25
            for x in range(side):
                coverage[x] += max(0., min(x+1., inner)-max(x, left))
        pixels = [_pixel(round(OPACITY*a/samples)) for a in coverage]
        rows.append((b"".join(pixels), b"".join(reversed(pixels))))
    return tuple(rows)


def _paint_pixels(address: int, width: int, height: int, stroke: int, radius: int) -> None:
    # Top-down premultiplied BGRA. No repeated allocation of full-frame Python
    # buffers: straight rails are copied in bulk, AA is limited to the corners.
    row_bytes = 4*width
    ctypes.memset(address, 0, row_bytes*height)
    rail = _INK * width
    for row in range(stroke):
        ctypes.memmove(address + row*row_bytes, rail, row_bytes)
        ctypes.memmove(address + (height-1-row)*row_bytes, rail, row_bytes)
    edge = _INK * stroke
    for row in range(stroke, height-stroke):
        start = address + row*row_bytes
        ctypes.memmove(start, edge, len(edge))
        ctypes.memmove(start + row_bytes-len(edge), edge, len(edge))
    if radius:
        for y, (left, right) in enumerate(_corner_rows(radius, stroke)):
            for row in (y, height-1-y):
                start = address + row*row_bytes
                ctypes.memmove(start, left, len(left))
                ctypes.memmove(start + row_bytes-len(right), right, len(right))


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("monitor", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]


class _BitmapInfo(ctypes.Structure):
    _fields_ = [
        ("size", w.DWORD), ("width", w.LONG), ("height", w.LONG),
        ("planes", w.WORD), ("bpp", w.WORD), ("compression", w.DWORD),
        ("image_size", w.DWORD), ("x_pixels", w.LONG), ("y_pixels", w.LONG),
        ("colors_used", w.DWORD), ("important", w.DWORD), ("rgb", w.DWORD),
    ]


class _Blend(ctypes.Structure):
    _fields_ = [("operation", w.BYTE), ("flags", w.BYTE), ("constant", w.BYTE), ("format", w.BYTE)]


def _rect_tuple(rect: w.RECT) -> Rect:
    return rect.left, rect.top, rect.right, rect.bottom


def _proto(dll, name, returns, *args):
    call = getattr(dll, name)
    call.restype = returns
    call.argtypes = args
    return call


@lru_cache(maxsize=1)
def _identity_functions():
    user = ctypes.WinDLL("user32", use_last_error=True)
    return (_proto(user, "GetAncestor", w.HWND, w.HWND, w.UINT),
            _proto(user, "GetWindowThreadProcessId", w.DWORD, w.HWND, ctypes.POINTER(w.DWORD)))


def identify(hwnd: int) -> Target | None:
    if sys.platform != "win32" or not hwnd:
        return None
    try:
        get_root, get_owner = _identity_functions()
        root = get_root(hwnd, 2)
        pid = w.DWORD()
        thread = get_owner(root, ctypes.byref(pid)) if root else 0
        return Target(int(root), int(thread), int(pid.value)) if thread and pid.value else None
    except (OSError, ValueError, OverflowError, ctypes.ArgumentError):
        return None


class _NativeRing:
    def __init__(self) -> None:
        self.user = u = ctypes.WinDLL("user32", use_last_error=True)
        self.gdi = g = ctypes.WinDLL("gdi32", use_last_error=True)
        dwm = ctypes.WinDLL("dwmapi")
        kernel = ctypes.WinDLL("kernel32")
        _proto(u, "SetThreadDpiAwarenessContext", w.HANDLE, w.HANDLE)(ctypes.c_void_p(-4))
        self.module = _proto(kernel, "GetModuleHandleW", w.HMODULE, w.LPCWSTR)(None)
        self.rect = _proto(dwm, "DwmGetWindowAttribute", w.LONG, w.HWND, w.DWORD, w.LPVOID, w.DWORD)
        self.visible = _proto(u, "IsWindowVisible", w.BOOL, w.HWND)
        self.minimized = _proto(u, "IsIconic", w.BOOL, w.HWND)
        self.maximized = _proto(u, "IsZoomed", w.BOOL, w.HWND)
        self.monitor = _proto(u, "MonitorFromRect", w.HANDLE, ctypes.POINTER(w.RECT), w.DWORD)
        self.monitor_info = _proto(u, "GetMonitorInfoW", w.BOOL, w.HANDLE, ctypes.POINTER(_MonitorInfo))
        self.dpi = _proto(u, "GetDpiForWindow", w.UINT, w.HWND)
        # The target can be DPI-unaware. Its reported 96 does not mean that the
        # physical DWM frame is rendered at 100% on the current display.
        self.scale = _proto(ctypes.WinDLL("shcore"),"GetScaleFactorForMonitor",w.LONG,w.HANDLE,ctypes.POINTER(ctypes.c_int))
        self.window_region_box = _proto(u,"GetWindowRgnBox",ctypes.c_int,w.HWND,ctypes.POINTER(w.RECT))
        self.neighbor = _proto(u, "GetWindow", w.HWND, w.HWND, w.UINT)
        self.move = _proto(u, "SetWindowPos", w.BOOL, w.HWND, w.HWND, ctypes.c_int, ctypes.c_int,
                           ctypes.c_int, ctypes.c_int, w.UINT)
        self.show = _proto(u, "ShowWindow", w.BOOL, w.HWND, ctypes.c_int)
        self.region = _proto(u, "SetWindowRgn", ctypes.c_int, w.HWND, w.HANDLE, w.BOOL)
        self.rectangle = _proto(g, "CreateRectRgn", w.HANDLE, *([ctypes.c_int] * 4))
        self.style = _proto(u, "GetWindowLongW", w.LONG, w.HWND, ctypes.c_int)
        self.diff = _proto(g, "CombineRgn", ctypes.c_int, w.HANDLE, w.HANDLE, w.HANDLE, ctypes.c_int)
        self.delete = _proto(g, "DeleteObject", w.BOOL, w.HANDLE)
        self.dc_create = _proto(g,"CreateCompatibleDC",w.HDC,w.HDC)
        self.dc_delete = _proto(g,"DeleteDC",w.BOOL,w.HDC)
        self.select = _proto(g,"SelectObject",w.HANDLE,w.HDC,w.HANDLE)
        self.dib = _proto(g,"CreateDIBSection",w.HANDLE,w.HDC,ctypes.POINTER(_BitmapInfo),
                          w.UINT,ctypes.POINTER(w.LPVOID),w.HANDLE,w.DWORD)
        self.update = _proto(u,"UpdateLayeredWindow",w.BOOL,w.HWND,w.HDC,ctypes.POINTER(w.POINT),
                             ctypes.POINTER(w.SIZE),w.HDC,ctypes.POINTER(w.POINT),w.DWORD,
                             ctypes.POINTER(_Blend),w.DWORD)
        self.peek = _proto(u, "PeekMessageW", w.BOOL, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT)
        self.dispatch = _proto(u, "DispatchMessageW", ctypes.c_ssize_t, ctypes.POINTER(w.MSG))
        self.destroy = _proto(u, "DestroyWindow", w.BOOL, w.HWND)
        self.unregister = _proto(u, "UnregisterClassW", w.BOOL, w.LPCWSTR, w.HINSTANCE)
        self.class_name = "SundayComputerUseWindowOutline"
        self.hwnd = None
        self.current: Placement | None = None
        self.rendered: tuple[int, int, int, int] | None = None
        self.clipping: tuple[Rect, ...] = ()
        self.bound: Target | None = None
        self.onscreen = False

        proc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        default = _proto(u, "DefWindowProcW", ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        def proc(hwnd, message, wp, lp):
            if message == 0x0084:   # WM_NCHITTEST
                return -1          # HTTRANSPARENT (the layered WS_EX_TRANSPARENT also passes clicks)
            if message == 0x0021:  # WM_MOUSEACTIVATE
                return 3           # MA_NOACTIVATE
            return default(hwnd, message, wp, lp)
        self.proc = proc_type(proc)
        class WindowClass(ctypes.Structure):
            _fields_ = [("style", w.UINT), ("proc", proc_type), ("class_extra", ctypes.c_int),
                        ("window_extra", ctypes.c_int), ("module", w.HINSTANCE), ("icon", w.HICON),
                        ("cursor", w.HANDLE), ("brush", w.HBRUSH), ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]
        wc = WindowClass(0,self.proc,0,0,self.module,None,None,None,None,self.class_name)
        self.class_id = _proto(u, "RegisterClassW", w.ATOM, ctypes.POINTER(WindowClass))(ctypes.byref(wc))
        if not self.class_id:
            raise OSError("Could not register the passive Computer Use outline")
        create = _proto(u, "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
                        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                        w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID)
        self.hwnd = create(0x080800A0, self.class_name, "", 0x80000000, 0, 0, 1, 1,
                           None,None,self.module,None)  # NOACTIVATE | LAYERED | TOOLWINDOW | TRANSPARENT
        if not self.hwnd:
            self.close()
            raise OSError("Could not initialize the passive Computer Use outline")

    def close(self) -> None:
        if self.hwnd:
            self.destroy(self.hwnd)
            self.hwnd = None
        if self.class_id:
            self.unregister(self.class_name,self.module)
            self.class_id = 0

    def hide(self) -> None:
        if self.onscreen:
            self.show(self.hwnd,0)
            self.onscreen = False
        self.bound = None

    def pump(self) -> None:
        message = w.MSG()
        while self.peek(ctypes.byref(message),None,0,0,1):
            self.dispatch(ctypes.byref(message))

    def _position(self, target: Target) -> Placement | None:
        if identify(target.hwnd) != target or not self.visible(target.hwnd) or self.minimized(target.hwnd):
            return None
        cloaked = w.DWORD()
        if self.rect(target.hwnd,14,ctypes.byref(cloaked),ctypes.sizeof(cloaked)) != 0 or cloaked.value:
            return None
        bounds = w.RECT()
        if self.rect(target.hwnd,9,ctypes.byref(bounds),ctypes.sizeof(bounds)) != 0:
            return None
        monitor = self.monitor(ctypes.byref(bounds),0)
        if not monitor:
            return None
        scale = ctypes.c_int()
        dpi = self.dpi(target.hwnd)
        if self.scale(monitor,ctypes.byref(scale)) == 0 and scale.value > 0:
            dpi = (96*scale.value+50)//100
        monitor_info = _MonitorInfo(ctypes.sizeof(_MonitorInfo))
        rect = _rect_tuple(bounds)
        tiled = bool(self.monitor_info(monitor,ctypes.byref(monitor_info))) and any(
            _tiles_area(rect,_rect_tuple(area),dpi) for area in (monitor_info.monitor,monitor_info.work))
        preference = w.DWORD()
        dwm_choice = (preference.value if self.rect(target.hwnd,33,ctypes.byref(preference),
                      ctypes.sizeof(preference)) == 0 else None)
        custom_shape = bool(self.style(target.hwnd,-20)&0x80000 or
                            self.window_region_box(target.hwnd,ctypes.byref(w.RECT())))
        corner = _corner_size(dwm_choice,self.style(target.hwnd,-16),maximized=bool(self.maximized(target.hwnd)),
                              tiled=tiled,custom_shape=custom_shape)
        return placement(rect,dpi,corner)

    def _occlusions(self, target: Target, p: Placement) -> tuple[tuple[int, int, int, int], ...]:
        # The native Z order masks real overlap. Expand opaque occluders by one
        # stroke as well so an outline cannot ring a fully covered target
        # (e.g. a second window of the same dimensions directly in front).
        covered = set()
        seen = set()
        hwnd = self.neighbor(target.hwnd, 3)  # GW_HWNDPREV, the window above
        while hwnd and hwnd not in seen:
            seen.add(hwnd)
            # A layered surface may have clear holes. Let the compositor clip
            # those surfaces rather than treating their rectangular extent as solid.
            if hwnd != self.hwnd and self.visible(hwnd) and not self.minimized(hwnd) and not (self.style(hwnd,-20) & 0x80000):
                cloak = w.DWORD()
                bounds = w.RECT()
                if (self.rect(hwnd,14,ctypes.byref(cloak),ctypes.sizeof(cloak)) == 0 and not cloak.value
                        and self.rect(hwnd,9,ctypes.byref(bounds),ctypes.sizeof(bounds)) == 0):
                    x0 = max(0,bounds.left-p.x-p.stroke)
                    y0 = max(0,bounds.top-p.y-p.stroke)
                    x1 = min(p.width,bounds.right-p.x+p.stroke)
                    y1 = min(p.height,bounds.bottom-p.y+p.stroke)
                    if x0 < x1 and y0 < y1:
                        covered.add((x0,y0,x1,y1))
            hwnd = self.neighbor(hwnd,3)
        return tuple(sorted(covered))

    def _paint(self, p: Placement) -> bool:
        dc = self.dc_create(None)
        if not dc:
            return False
        bits, dib, previous = w.LPVOID(), None, None
        try:
            info = _BitmapInfo()
            info.size = _BitmapInfo.rgb.offset  # sizeof(BITMAPINFOHEADER), no palette for BGRA
            info.width, info.height = p.width, -p.height
            info.planes, info.bpp = 1, 32
            dib = self.dib(dc,ctypes.byref(info),0,ctypes.byref(bits),None,0)
            if not dib or not bits:
                return False
            previous = self.select(dc,dib)
            if not previous:
                return False
            _paint_pixels(bits.value,p.width,p.height,p.stroke,p.corner)
            return bool(self.update(self.hwnd,None,None,ctypes.byref(w.SIZE(p.width,p.height)),
                        dc,ctypes.byref(w.POINT(0,0)),0,ctypes.byref(_Blend(0,0,255,1)),2))
        finally:
            if previous:
                self.select(dc,previous)
            if dib:
                self.delete(dib)
            self.dc_delete(dc)

    def _clip(self, p: Placement, covered: tuple[Rect, ...]) -> bool:
        # The optional native clip handles occlusion independently from the
        # supersampled alpha. A coarse central cut keeps the hollow hit region
        # without shaving the antialiased pixels off a corner.
        inset = p.stroke+p.corner
        outer = self.rectangle(0,0,p.width,p.height)
        transferred = False
        try:
            if not outer:
                return False
            if p.width > 2*inset and p.height > 2*inset:
                inner = self.rectangle(inset,inset,p.width-inset,p.height-inset)
                if not inner:
                    return False
                try:
                    if self.diff(outer,outer,inner,4) == 0:
                        return False
                finally:
                    self.delete(inner)
            for rect in covered:
                cut = self.rectangle(*rect)
                if not cut:
                    return False
                try:
                    if self.diff(outer,outer,cut,4) == 0:
                        return False
                finally:
                    self.delete(cut)
            transferred = bool(self.region(self.hwnd,outer,True))
            return transferred
        finally:
            if outer and not transferred:
                self.delete(outer)

    def sync(self, target: Target | None) -> None:
        p = self._position(target) if target is not None else None
        if p is None or target is None:
            self.hide()
            return
        if self.bound != target:
            self.hide()
        old = self.current
        covered = self._occlusions(target,p)
        geometry = p.width,p.height,p.stroke,p.corner
        changed = geometry != self.rendered
        if changed and not self._paint(p):
            self.hide()
            return
        if changed or covered != self.clipping:
            if not self._clip(p,covered):
                self.hide()
                return
            self.rendered = geometry
            self.clipping = covered
        # Only position our own ring, with the target's HWND as the insertion point.
        # Windows composes anything above the target over the ring automatically.
        if not self.onscreen or not self.visible(self.hwnd) or p != old or self.neighbor(target.hwnd,2) != self.hwnd:
            if not self.move(self.hwnd,target.hwnd,p.x,p.y,p.width,p.height,0x0210):  # NOOWNERZORDER | NOACTIVATE
                self.hide()
                return
            if self.neighbor(target.hwnd,2) != self.hwnd:
                self.hide()
                return
            # Reveal without promoting the ring in Z-order or activating it.
            if not self.move(self.hwnd,None,0,0,0,0,0x0257):
                self.hide()
                return
            self.onscreen = True
        self.current = p
        self.bound = target


_worker_lock = threading.Lock()
_worker: threading.Thread | None = None
_wake = threading.Event()


def wake(read_target: Callable[[], Target | None]) -> None:
    """No worker until a real target exists. Closing/rescoping wakes the same worker."""
    global _worker
    if sys.platform != "win32":
        return
    with _worker_lock:
        if _worker is None or not _worker.is_alive():
            if read_target() is None:
                return
            _worker = threading.Thread(target=_run,args=(read_target,),name="Sunday target outline",daemon=True)
            try:
                _worker.start()
            except RuntimeError:
                _worker = None
                return
        _wake.set()


def _run(read_target: Callable[[], Target | None]) -> None:
    ring = None
    try:
        ring = _NativeRing()
        while True:
            target = read_target()
            ring.sync(target)
            ring.pump()
            _wake.wait(.030 if target is not None else .25)
            _wake.clear()
    except (OSError, ValueError, OverflowError, ctypes.ArgumentError):
        # A visual effect never changes or blocks the underlying input session.
        pass
    finally:
        if ring is not None:
            ring.close()
