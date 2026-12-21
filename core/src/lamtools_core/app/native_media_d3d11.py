"""Optional D3D11 preprocessor for Windows native remote desktop."""
from __future__ import annotations
from contextlib import contextmanager
import ctypes as C
from pathlib import Path
import os

GPU_PREPROCESS_ENGINE = "sunday_d3d11_nv12.dll"
GPU_PREPROCESS_FLAG = "SUNDAY_ENABLE_D3D11_NV12_CANDIDATE"
P = C.POINTER(C.c_uint8)

class GpuMediaRetired(RuntimeError):
    """A GPU generation failed and must end before switching to CPU."""

class RawBgra:
    def __init__(self, width, height, pixels):
        self.size = (int(width), int(height))
        self.pixels = pixels
        if min(self.size) < 1 or not isinstance(pixels, bytes) or len(pixels) != width * height * 4:
            raise RuntimeError("Unexpected native desktop buffer")

    def original_rgb(self):
        # Retain the existing CPU transform when GPU preprocessing is unavailable.
        from lamtools_core.computer_use.capture import rgba_to_image
        return rgba_to_image(*self.size, self.pixels).convert("RGB")

class GpuSlice:
    def __init__(self, dll, handle, shape):
        self.dll, self.handle, self.shape = dll, handle, shape

    @contextmanager
    def mapped(self, raw: RawBgra):
        iw, ih, ow, oh = self.shape
        if raw.size != (iw, ih):
            raise GpuMediaRetired("GPU desktop geometry changed")
        if not self.handle:
            raise GpuMediaRetired("GPU generation is already closed")
        source = C.cast(C.c_char_p(raw.pixels), P)  # immutable bytes are live for the whole synchronous call
        ptr = P()
        length = C.c_size_t()
        hr = self.dll.sunday_d3d11_nv12_prepare(
            self.handle, source, len(raw.pixels), iw * 4, C.byref(ptr), C.byref(length),
        )
        if hr != 0:
            raise GpuMediaRetired("GPU preprocessing could not complete")
        try:
            if not ptr or length.value != ow * oh * 3 // 2:
                raise GpuMediaRetired("GPU NV12 layout is invalid")
            # The same existing synchronous WMF call finishes before the mapping goes away.
            yield ptr, length.value
        finally:
            self.dll.sunday_d3d11_nv12_unmap(self.handle)

    def close(self):
        if self.handle:
            handle, self.handle = self.handle, None
            self.dll.sunday_d3d11_nv12_destroy(handle)

class GpuCandidate:
    def __init__(self, dll):
        self.dll = dll
        self.retired = False
        self.unsupported = set()

    def open(self, iw, ih, ow, oh) -> GpuSlice | None:
        shape = (iw, ih, ow, oh)
        if self.retired or shape in self.unsupported:
            return None
        handle = self.dll.sunday_d3d11_nv12_create(*shape)
        if not handle:
            if len(self.unsupported) < 16:
                self.unsupported.add(shape)
            return None
        return GpuSlice(self.dll, handle, shape)

    def retire(self):
        self.retired = True

def candidate(path: Path) -> GpuCandidate | None:
    # user:“默认改为GPU”+(Windows 默认尝试 D3D11，保留显式关闭以便性能对照)。
    if os.environ.get(GPU_PREPROCESS_FLAG, "1") != "1" or os.name != "nt":
        return None
    if not path.is_absolute() or path.name != GPU_PREPROCESS_ENGINE:
        return None
    try:
        real = path.resolve(strict=True)
        if real != path or not real.is_file():
            return None
        dll = C.CDLL(str(real), winmode=0x00000100 | 0x00000800)
        dll.sunday_d3d11_nv12_abi.argtypes = []
        dll.sunday_d3d11_nv12_abi.restype = C.c_int
        if dll.sunday_d3d11_nv12_abi() != 1:
            return None
        dll.sunday_d3d11_nv12_create.argtypes = [C.c_uint32] * 4
        dll.sunday_d3d11_nv12_create.restype = C.c_void_p
        dll.sunday_d3d11_nv12_prepare.argtypes = [
            C.c_void_p, P, C.c_size_t, C.c_uint32, C.POINTER(P), C.POINTER(C.c_size_t)]
        dll.sunday_d3d11_nv12_prepare.restype = C.c_long
        for cleanup in (dll.sunday_d3d11_nv12_unmap, dll.sunday_d3d11_nv12_destroy):
            cleanup.argtypes = [C.c_void_p]
            cleanup.restype = None
        return GpuCandidate(dll)
    except (AttributeError, OSError, RuntimeError, ValueError):
        return None
