from contextlib import ExitStack
import ctypes
from ctypes import wintypes
import sys
from uuid import UUID


def _guid(text: str):
    return (ctypes.c_ubyte * 16).from_buffer_copy(UUID(text).bytes_le)


def _check(result: int) -> None:
    if result < 0:
        raise OSError(f"Windows audio returned HRESULT 0x{result & 0xffffffff:08x}")


def _call(interface, slot, result, types, *args):
    vtable = ctypes.cast(interface, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    method = ctypes.WINFUNCTYPE(result, ctypes.c_void_p, *types)(vtable[slot])
    return method(interface, *args)


def set_session_mute(mute: bool, previous: tuple[str, bool] | None = None) -> tuple[str, bool] | None:
    """Mute the default render endpoint, or restore the original endpoint by ID."""
    if sys.platform != "win32":
        raise OSError("Windows audio is unavailable")
    ole = ctypes.OleDLL("ole32")
    pointer = ctypes.c_void_p
    out_pointer = ctypes.POINTER(pointer)
    device_enumerator_class = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
    device_enumerator_interface = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
    endpoint_interface = _guid("5CDF2C82-841E-4546-9722-0CF74078229A")
    clsctx_all = 23
    ole.CoInitializeEx.argtypes = (pointer, wintypes.DWORD)
    ole.CoCreateInstance.argtypes = (pointer, pointer, wintypes.DWORD, pointer, out_pointer)
    ole.CoTaskMemFree.argtypes = (pointer,)
    ole.CoTaskMemFree.restype = None
    ole.CoUninitialize.restype = None

    with ExitStack() as resources:
        ole.CoInitializeEx(None, 0)
        resources.callback(ole.CoUninitialize)
        enumerator, device, endpoint = pointer(), pointer(), pointer()
        ole.CoCreateInstance(device_enumerator_class, None, clsctx_all, device_enumerator_interface, ctypes.byref(enumerator))
        resources.callback(_call, enumerator, 2, wintypes.ULONG, ())  # IUnknown::Release

        if previous is None:
            # IMMDeviceEnumerator::GetDefaultAudioEndpoint, render / multimedia.
            _check(_call(enumerator, 4, ctypes.c_long, (ctypes.c_int, ctypes.c_int, out_pointer), 0, 1, ctypes.byref(device)))
        else:
            _check(_call(enumerator, 5, ctypes.c_long, (wintypes.LPCWSTR, out_pointer), previous[0], ctypes.byref(device)))
        resources.callback(_call, device, 2, wintypes.ULONG, ())

        # IMMDevice::Activate -> IAudioEndpointVolume.
        _check(_call(device, 3, ctypes.c_long, (pointer, wintypes.DWORD, pointer, out_pointer),
                     endpoint_interface, clsctx_all, None, ctypes.byref(endpoint)))
        resources.callback(_call, endpoint, 2, wintypes.ULONG, ())

        if mute:
            device_id = pointer()
            _check(_call(device, 5, ctypes.c_long, (out_pointer,), ctypes.byref(device_id)))
            resources.callback(ole.CoTaskMemFree, device_id)
            was_muted = wintypes.BOOL()
            _check(_call(endpoint, 15, ctypes.c_long, (ctypes.POINTER(wintypes.BOOL),), ctypes.byref(was_muted)))
            previous = (ctypes.wstring_at(device_id), bool(was_muted.value))
        if previous is not None:
            _check(_call(endpoint, 14, ctypes.c_long, (wintypes.BOOL, pointer), mute or previous[1], None))
        return previous if mute else None
