"""Desktop Duplication capture for the Windows dev performance comparison."""

from contextlib import contextmanager
from dataclasses import dataclass
import ctypes as C
import os
import time


ENGINE = "sunday_dxgi_capture.dll"
FLAG = "SUNDAY_REMOTE_CAPTURE_DXGI"


class DxgiCaptureError(RuntimeError):
    pass


class DxgiProtectedSurface(DxgiCaptureError):
    """Do not try another source when capture reports a protected/denied desktop."""


class SurfaceFramePending(RuntimeError):
    """A short native capture-pending interval, with no image or proof to emit."""


def _protected(status):
    return (status & 0xffffffff) in (0x887A002B, 0x80070005)


@dataclass(frozen=True)
class DxgiTexture:
    width: int
    height: int
    pointer: int  # borrowed, capture-owned, only for this worker until next read/close
    cached: bool = False

    @property
    def size(self):
        return self.width, self.height


class DxgiCapture:
    def __init__(self, dll, *, surface=False, wgc=False, checked_cpu=False):
        self.dll = dll
        self.surface = surface
        self.wgc = wgc
        self.checked_cpu = checked_cpu
        self.failed_outputs = set()
        self.failed_surfaces = set()

    @contextmanager
    def open(self, monitor, trace_path=None, *, prefer_surface=False):
        shape = (monitor.id, monitor.x, monitor.y, monitor.width, monitor.height)
        handle = None
        backend = "dxgi"
        read_surface = None
        release = self.dll.sunday_dxgi_close
        if prefer_surface:
            alternatives = []
            if self.surface:
                alternatives.append(("dxgi-surface", self.dll.sunday_dxgi_open_surface,
                                     self.dll.sunday_dxgi_read_surface, release))
            if self.wgc:
                alternatives.append(("wgc-surface", self.dll.sunday_wgc_open_surface,
                                     self.dll.sunday_wgc_read_surface, self.dll.sunday_wgc_close_surface))
            for name, opening, reading, closing in alternatives:
                if (name, shape) in self.failed_surfaces:
                    continue
                status = C.c_long()
                handle = opening(*shape, C.byref(status))
                if _protected(status.value):
                    if handle:
                        closing(handle)
                    if trace_path is not None:
                        trace_path(name, reason="protected-or-denied")
                    raise DxgiProtectedSurface("Protected or inaccessible capture source")
                if handle:
                    backend, read_surface, release = name, reading, closing
                    break
                if trace_path is not None:
                    trace_path(name, reason="surface-open-unavailable")
        if not handle and shape not in self.failed_outputs:
            if self.checked_cpu:
                status = C.c_long()
                handle = self.dll.sunday_dxgi_open_checked(*shape,C.byref(status))
                if _protected(status.value):
                    if handle:
                        release(handle)
                    if trace_path is not None:
                        trace_path("dxgi", reason="protected-or-denied")
                    raise DxgiProtectedSurface("Protected or inaccessible DXGI source")
            else:
                handle = self.dll.sunday_dxgi_open(*shape)
        if not handle:
            if trace_path is not None:
                trace_path(backend, reason="open-unavailable")
            yield None
            return

        latest = None
        pending_since = None

        def grab_surface():
            nonlocal latest, pending_since
            pointer = C.c_void_p()
            result = read_surface(handle, 35 if latest is None else 10, C.byref(pointer))
            if result in (0, 1) and pointer.value:
                pending_since = None
                latest = (monitor.width, monitor.height,
                          DxgiTexture(monitor.width, monitor.height, pointer.value, cached=result == 1))
                if trace_path is not None:
                    trace_path(backend, cached=result == 1)
                return latest
            if _protected(result):
                if trace_path is not None:
                    trace_path(backend, reason="protected-or-denied")
                raise DxgiProtectedSurface("Protected or inaccessible capture surface")
            latest = None  # never use an image across a native recreation
            if result == 1:
                moment = time.monotonic()
                pending_since = moment if pending_since is None else pending_since
                if moment - pending_since < 0.48:
                    if trace_path is not None:
                        trace_path(backend, reason="awaiting-present-or-local-rebuild")
                    raise SurfaceFramePending("Waiting for a new captured surface")
            if trace_path is not None:
                trace_path(backend, reason="surface-read-unavailable")
            self.failed_surfaces.add((backend,shape))
            raise DxgiCaptureError("GPU desktop frame unavailable")

        def grab():
            nonlocal latest
            pixels = C.c_void_p()
            size = C.c_size_t()
            wait_ms = 35 if latest is None else 10
            result = self.dll.sunday_dxgi_read(handle, wait_ms, C.byref(pixels), C.byref(size))
            if result == 1 and latest is not None:
                if trace_path is not None:
                    trace_path("dxgi", cached=True)
                return latest
            if _protected(result):
                if trace_path is not None:
                    trace_path("dxgi", reason="protected-or-denied")
                raise DxgiProtectedSurface("Protected or inaccessible DXGI surface")
            if result != 0:
                if trace_path is not None:
                    trace_path("dxgi", reason="read-unavailable")
                self.failed_outputs.add(shape)
                raise DxgiCaptureError("DXGI desktop frame unavailable")
            try:
                if not pixels.value or size.value != monitor.width * monitor.height * 4:
                    self.failed_outputs.add(shape)
                    raise DxgiCaptureError("invalid DXGI desktop frame")
                latest = (monitor.width, monitor.height, C.string_at(pixels, size.value))
                if trace_path is not None:
                    trace_path("dxgi", cached=False)
                return latest
            finally:
                self.dll.sunday_dxgi_unmap(handle)

        try:
            yield grab_surface if read_surface is not None else grab
        finally:
            release(handle)


def candidate(path):
    # user:“先在电脑上测，把这个延迟给压下去”+(本机显式开启 DXGI，方便同环境切回 GDI 对照)。
    if os.name != "nt" or os.environ.get(FLAG) != "1" or not path.is_absolute() or path.name != ENGINE:
        return None
    try:
        if path.resolve(strict=True) != path or not path.is_file():
            return None
        dll = C.CDLL(str(path), winmode=0x00000100 | 0x00000800)
        dll.sunday_dxgi_abi.argtypes = []
        dll.sunday_dxgi_abi.restype = C.c_int
        if dll.sunday_dxgi_abi() != 1:
            return None
        dll.sunday_dxgi_open.argtypes = [C.c_wchar_p, C.c_long, C.c_long, C.c_uint, C.c_uint]
        dll.sunday_dxgi_open.restype = C.c_void_p
        dll.sunday_dxgi_read.argtypes = [C.c_void_p, C.c_uint, C.POINTER(C.c_void_p), C.POINTER(C.c_size_t)]
        dll.sunday_dxgi_read.restype = C.c_long
        for release in (dll.sunday_dxgi_unmap, dll.sunday_dxgi_close):
            release.argtypes = [C.c_void_p]
            release.restype = None
        surface = False
        try:
            dll.sunday_dxgi_surface_abi.argtypes = []
            dll.sunday_dxgi_surface_abi.restype = C.c_int
            if dll.sunday_dxgi_surface_abi() == 2:
                dll.sunday_dxgi_open_surface.argtypes = [*dll.sunday_dxgi_open.argtypes, C.POINTER(C.c_long)]
                dll.sunday_dxgi_open_surface.restype = C.c_void_p
                dll.sunday_dxgi_read_surface.argtypes = [C.c_void_p, C.c_uint, C.POINTER(C.c_void_p)]
                dll.sunday_dxgi_read_surface.restype = C.c_long
                surface = True
        except (AttributeError, OSError, ValueError):
            pass
        wgc = False
        try:
            dll.sunday_wgc_surface_abi.argtypes = []
            dll.sunday_wgc_surface_abi.restype = C.c_int
            if dll.sunday_wgc_surface_abi() == 1:
                dll.sunday_wgc_open_surface.argtypes = [*dll.sunday_dxgi_open.argtypes, C.POINTER(C.c_long)]
                dll.sunday_wgc_open_surface.restype = C.c_void_p
                dll.sunday_wgc_read_surface.argtypes = [C.c_void_p, C.c_uint, C.POINTER(C.c_void_p)]
                dll.sunday_wgc_read_surface.restype = C.c_long
                dll.sunday_wgc_close_surface.argtypes = [C.c_void_p]
                dll.sunday_wgc_close_surface.restype = None
                wgc = True
        except (AttributeError, OSError, ValueError):
            pass
        checked = False
        try:
            dll.sunday_dxgi_open_checked.argtypes = [*dll.sunday_dxgi_open.argtypes,C.POINTER(C.c_long)]
            dll.sunday_dxgi_open_checked.restype = C.c_void_p
            checked = True
        except (AttributeError, OSError, ValueError):
            pass
        return DxgiCapture(dll, surface=surface, wgc=wgc, checked_cpu=checked)
    except (AttributeError, OSError, RuntimeError, ValueError):
        return None
