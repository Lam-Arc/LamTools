"""Live references for *selected* windows, scoped to an existing desktop task.

Neither a reference nor a script is an authority to open a control session.
No input hook, titles, screen capture, focus changes or foreign window properties.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes as w
from dataclasses import dataclass
from queue import Queue, Empty
import sys
import threading
import uuid
from typing import Callable

from . import window_highlight
from .application_objects import ApplicationObjects


class WindowReferenceError(ValueError):
    """The original window no longer exists or belongs to another control lease."""


@dataclass(frozen=True)
class Identity:
    hwnd: int
    thread: int
    pid: int
    process_start: int


class _IdentitySource:
    # Event hooks here receive only HWND destruction for threads of
    # explicitly bound windows. We never inject a DLL or hook user input.
    def __init__(self, destroyed: Callable[[int], None]):
        if sys.platform != "win32":
            raise WindowReferenceError("Windows window references are unavailable on this platform.")
        self.destroyed = destroyed
        self.u = ctypes.WinDLL("user32", use_last_error=True)
        self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        proto = window_highlight._proto
        cb = ctypes.WINFUNCTYPE(None, w.HANDLE, w.DWORD, w.HWND, w.LONG, w.LONG, w.DWORD, w.DWORD)
        self.install = proto(self.u, "SetWinEventHook", w.HANDLE, w.DWORD, w.DWORD, w.HMODULE, cb,
                             w.DWORD, w.DWORD, w.DWORD)
        self.unhook = proto(self.u, "UnhookWinEvent", w.BOOL, w.HANDLE)
        self.peek = proto(self.u, "PeekMessageW", w.BOOL, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT)
        self.dispatch = proto(self.u, "DispatchMessageW", w.LPARAM, ctypes.POINTER(w.MSG))
        self.is_window = proto(self.u, "IsWindow", w.BOOL, w.HWND)
        self.thread_pid = proto(self.u, "GetWindowThreadProcessId", w.DWORD, w.HWND, ctypes.POINTER(w.DWORD))
        self.open = proto(self.k, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
        self.times = proto(self.k, "GetProcessTimes", w.BOOL, w.HANDLE, *([ctypes.POINTER(w.FILETIME)]*4))
        self.close_handle = proto(self.k, "CloseHandle", w.BOOL, w.HANDLE)
        self.hooks: dict[tuple[int, int, int], int] = {}
        self.callback = cb(self._event)

    def _event(self, hook, event, hwnd, obj, child, tid, stamp):
        if hwnd and obj == 0 and child == 0:  # OBJID_WINDOW / CHILDID_SELF
            self.destroyed(int(hwnd))

    def pump(self):
        msg = w.MSG()
        while self.peek(ctypes.byref(msg), None, 0, 0, 1):
            self.dispatch(ctypes.byref(msg))

    def identify(self, hwnd: int) -> Identity | None:
        target = window_highlight.identify(hwnd)
        if not target or target.hwnd != hwnd:
            return None
        return self._process_identity(hwnd, target.thread, target.pid)

    def identify_exact(self, hwnd: int) -> Identity | None:
        """Exact HWND, including child controls, without inspecting window contents."""
        if not self.is_window(hwnd):
            return None
        pid = w.DWORD()
        tid = self.thread_pid(hwnd, ctypes.byref(pid))
        if not tid or not pid.value:
            if not self.is_window(hwnd):
                return None
            raise WindowReferenceError("Windows could not identify the selected input recipient.")
        return self._process_identity(hwnd, int(tid), int(pid.value))

    def _process_identity(self, hwnd: int, tid: int, pid: int) -> Identity:
        handle = self.open(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            raise WindowReferenceError("Windows did not expose the process instance for this window; no reusable reference was issued.")
        try:
            a, b, c, d = (w.FILETIME() for _ in range(4))
            if not self.times(handle, *(ctypes.byref(x) for x in (a,b,c,d))):
                raise WindowReferenceError("Windows could not identify this window's process instance.")
            stamp = int(a.dwHighDateTime) << 32 | int(a.dwLowDateTime)
        finally:
            self.close_handle(handle)
        return Identity(hwnd, tid, pid, stamp)

    def watch(self, who: Identity):
        key = (who.pid, who.thread, who.process_start)
        if key not in self.hooks:
            # Out-of-context, non-injected delivery on this thread. The filter
            # applies inside Windows, not after collecting all desktop events.
            hook = self.install(0x8001, 0x8001, None, self.callback, who.pid, who.thread, 0)
            if not hook:
                raise WindowReferenceError("Windows did not provide destruction notifications for this window.")
            self.hooks[key] = hook

    def close(self):
        for hook in self.hooks.values():
            self.unhook(hook)
        self.hooks.clear()


class WindowObjects:
    """A small lazy actor owns the WinEvent queue; all its reads are serialized."""

    def __init__(self, *, source_factory=None, held_desktop=None):
        self._factory = source_factory or _IdentitySource
        self._held_desktop = held_desktop
        self._queue: Queue = Queue()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._closed = False

    def _call(self, op: str, arg):
        ready, answer = threading.Event(), []
        with self._lock:
            if self._closed:
                raise WindowReferenceError("This window reference belongs to an ended desktop task.")
            if not self._thread:
                self._thread = threading.Thread(target=self._loop, name="sunday-window-references", daemon=True)
                self._thread.start()
            self._queue.put((op, arg, answer, ready))
        while not ready.wait(.12):
            if self._closed or not self._thread.is_alive():
                raise WindowReferenceError("The window identity service ended before it could answer.")
        if isinstance(answer[0], BaseException):
            raise answer[0]
        return answer[0]

    def bind(self, hwnd: int) -> str:
        return self._call("bind", int(hwnd))

    def bind_held(self, hwnd: int) -> str:
        return self._call("bind_held", int(hwnd))

    def held_alive(self, ref: str) -> bool:
        return self._call("held_alive", ref)

    def resolve(self, ref: str) -> int:
        return self._call("resolve", ref)

    def app_for(self, ref: str) -> str:
        return self._call("app", ref)

    def windows_for_app(self, ref: str) -> tuple[str, ...]:
        return self._call("app_windows", ref)

    def close(self):
        with self._lock:
            if not self._closed:
                self._closed = True
                if self._thread:
                    self._queue.put(None)

    def _loop(self):
        if self._held_desktop:
            from .input_worker import attach_thread_desktop
            attach_thread_desktop(self._held_desktop)
        forward: dict[str, Identity] = {}
        held: dict[str, Identity | None] = {}
        reverse: dict[int, str] = {}
        apps = ApplicationObjects()
        selected_apps: dict[str, str] = {}
        def invalidate(hwnd: int):
            for key, who in held.items():
                if who is not None and who.hwnd == hwnd:
                    held[key] = None
            ref = reverse.pop(hwnd, None)
            if ref:
                forward.pop(ref, None)
                selected_apps.pop(ref, None)
                apps.forget(ref)
        source = None
        try:
            while True:
                try:
                    item = self._queue.get(timeout=.12) if source is not None else self._queue.get()
                except Empty:
                    source.pump()
                    continue
                if item is None:
                    break
                op, arg, result, ready = item
                try:
                    if source is None:
                        source = self._factory(invalidate)
                    source.pump()
                    if op == "bind_held":
                        who = source.identify_exact(arg)
                        if who is None:
                            raise WindowReferenceError("The selected input recipient no longer exists.")
                        ref = "h" + uuid.uuid4().hex
                        held[ref] = who
                        source.watch(who)
                        source.pump()
                        # A destruction while binding invalidates this generation
                        # even if the numeric HWND has already been reused.
                        if held[ref] is None or source.identify_exact(arg) != who:
                            held[ref] = None
                            raise WindowReferenceError("The input recipient closed while being bound.")
                        result.append(ref)
                    elif op == "held_alive":
                        if arg not in held:
                            raise WindowReferenceError("Unknown input recipient binding.")
                        who = held[arg]
                        if who is None:
                            result.append(False)
                        else:
                            current = source.identify_exact(who.hwnd)
                            source.pump()
                            if held[arg] is None or current != who:
                                held[arg] = None
                                result.append(False)
                            else:
                                result.append(True)
                    elif op == "bind":
                        who = source.identify(arg)
                        if who is None:
                            invalidate(arg)
                            raise WindowReferenceError("The selected window no longer exists.")
                        source.watch(who)
                        # Close the race between acquiring identity and subscribing.
                        source.pump()
                        if source.identify(arg) != who:
                            invalidate(arg)
                            raise WindowReferenceError("The selected window closed while being bound.")
                        ref = reverse.get(arg)
                        if not ref or forward.get(ref) != who:
                            invalidate(arg)
                            ref = "w" + uuid.uuid4().hex
                            reverse[arg], forward[ref] = ref, who
                            selected_apps[ref] = apps.describe(who.hwnd, who.pid, who.process_start, ref)
                        result.append(ref)
                    elif op == "app_windows":
                        # An application reference is not permission to discover
                        # or acquire new windows, or to start an application.
                        if not apps.knows(arg):
                            raise WindowReferenceError("This application reference is not part of the current desktop task.")
                        members = []
                        for ref in apps.windows(arg):
                            who = forward.get(ref)
                            if who and source.identify(who.hwnd) == who:
                                members.append(ref)
                            elif who:
                                invalidate(who.hwnd)
                        result.append(tuple(members))
                    else:
                        who = forward.get(arg)
                        if who is None or source.identify(who.hwnd) != who:
                            if who: invalidate(who.hwnd)
                            raise WindowReferenceError("The original window closed, was replaced, or belongs to another desktop task.")
                        result.append(selected_apps[arg] if op == "app" else who.hwnd)
                except Exception as exc:
                    result.append(exc)
                finally:
                    ready.set()
        finally:
            if source is not None:
                source.close()
