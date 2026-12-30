"""Additive bridge to the native standalone usage writer."""
from __future__ import annotations

import atexit
import ctypes
import json
from functools import lru_cache


@lru_cache(maxsize=1)
def _library():
    from lamtools_core.app.rust_db import _load_native_library
    lib = _load_native_library()
    if lib is None or not hasattr(lib, "sunday_core_usage_record"):
        return None
    lib.sunday_core_usage_record.argtypes = [ctypes.c_void_p, ctypes.c_size_t,
                                             ctypes.POINTER(ctypes.c_size_t)]
    lib.sunday_core_usage_record.restype = ctypes.c_void_p
    lib.sunday_core_usage_close.argtypes = []
    lib.sunday_core_usage_close.restype = None
    atexit.register(lib.sunday_core_usage_close)
    return lib


def record(path, row) -> bool:
    """False means native support absent; never retry an ambiguous native write."""
    lib = _library()
    if lib is None:
        return False
    fields = ("ts", "day", "model_record_id", "model_id", "provider_id", "provider_name",
              "session_id", "input_tokens", "output_tokens", "cached_tokens", "calls", "usage_available")
    data = dict(zip(fields, row))
    data.pop("calls")
    data["usage_available"] = bool(data["usage_available"])
    payload = json.dumps({"path": str(path.resolve()), "row": data}, ensure_ascii=False).encode("utf-8")
    length = ctypes.c_size_t()
    ptr = lib.sunday_core_usage_record(payload, len(payload), ctypes.byref(length))
    if not ptr:
        raise RuntimeError("native usage writer returned no response")
    try:
        result = json.loads(ctypes.string_at(ptr, length.value))
    finally:
        lib.sunday_core_db_free(ptr, length.value)
    if not result.get("ok"):
        raise RuntimeError(result.get("message") or "native usage write failed")
    return True
