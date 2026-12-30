"""Keep the machine awake while Sunday runs.

Setting (设置 → 通用): ``settings.jsonc`` → ``core.keepAwake`` = ``{"enabled": bool}``.

Sleep kills long turns — a multi-minute image/video pipeline or a long tool
run simply stops when Windows suspends.  The state is applied to the process
that owns the event loop (``SetThreadExecutionState``'s ``ES_CONTINUOUS``
request is tied to the calling thread, so a short-lived worker thread would
drop it the moment it exits) and re-applied whenever the setting changes.

Only Windows exposes this switch; elsewhere the setting is reported as
unsupported instead of pretending it took effect.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import logging
import sys
from typing import Any

from lamtools_core.config.settings_store import get_setting

logger = logging.getLogger(__name__)

KEEP_AWAKE_NAMESPACE = "core.keepAwake"
DISPLAY_WHILE_WORKING = "display_while_working"

_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001

_applied = False


def platform_supported() -> bool:
    """True when this platform has a working keep-awake switch."""
    return sys.platform == "win32"


def _set_execution_state(flags: int) -> int | None:
    """Call ``SetThreadExecutionState``; ``None`` when the platform lacks it."""
    if not platform_supported():
        return None
    try:
        import ctypes

        return int(ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(flags)))
    except Exception:  # pragma: no cover - defensive: never break startup on this
        logger.warning("[power] SetThreadExecutionState failed", exc_info=True)
        return 0


def _request_work_display() -> Callable[[], None] | None:
    """A process-owned Windows display request, separate from the manual system-sleep setting."""
    if not platform_supported():
        return None

    import ctypes as c
    from ctypes import wintypes as w

    class DetailedReason(c.Structure):
        _fields_ = (("Module", w.HMODULE), ("ReasonId", w.ULONG), ("StringCount", w.ULONG),
                    ("ReasonStrings", c.POINTER(w.LPWSTR)))

    class Reason(c.Union):
        _fields_ = (("Detailed", DetailedReason), ("SimpleReasonString", w.LPWSTR))

    class ReasonContext(c.Structure):
        _fields_ = (("Version", w.ULONG), ("Flags", w.DWORD), ("Reason", Reason))

    kernel = c.WinDLL("kernel32", use_last_error=True)
    create = kernel.PowerCreateRequest
    create.argtypes, create.restype = (c.POINTER(ReasonContext),), w.HANDLE
    acquire = kernel.PowerSetRequest
    acquire.argtypes, acquire.restype = (w.HANDLE, c.c_int), w.BOOL
    clear = kernel.PowerClearRequest
    clear.argtypes, clear.restype = acquire.argtypes, w.BOOL
    close = kernel.CloseHandle
    close.argtypes, close.restype = (w.HANDLE,), w.BOOL

    # POWER_REQUEST_CONTEXT_VERSION / POWER_REQUEST_CONTEXT_SIMPLE_STRING.
    context = ReasonContext(0, 1, Reason(SimpleReasonString="Sunday 工作中，保持显示器开启"))
    handle = create(c.byref(context))
    if handle in (None, c.c_void_p(-1).value):
        raise c.WinError(c.get_last_error())
    # PowerRequestDisplayRequired only: preserve the separate system-sleep policy.
    display_required = 0
    if not acquire(handle, display_required):
        error = c.WinError(c.get_last_error())
        close(handle)
        raise error

    def release() -> None:
        try:
            clear(handle, display_required)
        finally:
            if not close(handle):
                raise c.WinError(c.get_last_error())

    return release


class WorkDisplay:
    """Combine live tasks and realtime sessions into one optional display request."""

    def __init__(self) -> None:
        setting = get_setting(KEEP_AWAKE_NAMESPACE)
        self._enabled = not isinstance(setting, dict) or setting.get(DISPLAY_WHILE_WORKING) is not False
        self._work: set[object] = set()
        self._release: Callable[[], None] | None = None
        self._closed = False

    def hold(self) -> Callable[[], None]:
        token = object()
        if not self._closed:
            self._work.add(token)
            self._refresh()

        def release() -> None:
            if token in self._work:
                self._work.remove(token)
                self._refresh()

        return release

    def track_task(self, task: asyncio.Task[Any]) -> None:
        if not task.done():
            release = self.hold()
            task.add_done_callback(lambda _: release())

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self._refresh()

    def close(self) -> None:
        self._closed = True
        self._work.clear()
        self._refresh()

    def _refresh(self) -> None:
        if self._enabled and self._work and not self._closed:
            if self._release is None:
                try:
                    self._release = _request_work_display()
                except OSError:
                    logger.warning("[power] Windows display request failed", exc_info=True)
        elif self._release is not None:
            release, self._release = self._release, None
            try:
                release()
            except OSError:
                logger.warning("[power] Windows display request could not be closed", exc_info=True)


def keep_awake_enabled() -> bool:
    stored = get_setting(KEEP_AWAKE_NAMESPACE)
    return bool(isinstance(stored, dict) and stored.get("enabled"))


def merge_keep_awake(current: Any, incoming: dict[str, Any]) -> dict[str, Any] | None:
    """Merge a ``core.keepAwake`` update; ``None`` rejects an invalid value."""
    merged = {**(current if isinstance(current, dict) else {})}
    for key, raw in incoming.items():
        if key not in ("enabled", DISPLAY_WHILE_WORKING):
            # Unknown keys are dropped rather than persisted.
            continue
        if not isinstance(raw, bool):
            return None
        merged[key] = raw
    merged.setdefault("enabled", False)
    return merged


def apply_keep_awake(enabled: bool | None = None) -> bool:
    """Apply the stored (or given) state; returns True while the machine is held awake.

    A failure is not fatal: the app keeps running and the settings page still
    shows the stored preference.
    """
    global _applied
    wanted = keep_awake_enabled() if enabled is None else bool(enabled)
    flags = _ES_CONTINUOUS | _ES_SYSTEM_REQUIRED if wanted else _ES_CONTINUOUS
    result = _set_execution_state(flags)
    if result is None:
        _applied = False
        if wanted:
            logger.info("[power] keep-awake is not supported on %s; setting stored but inactive", sys.platform)
        return _applied
    if wanted and result == 0:
        logger.warning("[power] keep-awake request was refused by the OS")
        _applied = False
        return _applied
    _applied = wanted
    return _applied


def is_applied() -> bool:
    """True when the machine is currently being held awake by this process."""
    return _applied


def keep_awake_status() -> dict[str, Any]:
    return {
        "enabled": keep_awake_enabled(),
        "applied": is_applied(),
        "supported": platform_supported(),
    }


__all__ = [
    "KEEP_AWAKE_NAMESPACE",
    "apply_keep_awake",
    "is_applied",
    "keep_awake_enabled",
    "keep_awake_status",
    "merge_keep_awake",
    "platform_supported",
]
