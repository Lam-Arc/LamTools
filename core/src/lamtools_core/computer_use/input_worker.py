"""Task-lifetime keyboard/button endpoint. Its stdin EOF is a cleanup signal.

No background service, global hook, or privilege elevation. Only explicit holds
are delegated here; short compound operations use the same per-action ledger
in Core. The endpoint independently owns actual successful down deliveries.
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
from typing import Any

from . import input_lifecycle as life, win32


def _stdio(name: str, number: int, mode: str):
    stream = getattr(sys, name, None)
    if stream is not None:
        return stream
    # PyInstaller --windowed uses None for sys.stdin/stdout, even with
    # redirected Win32 standard handles. Open the inherited pipe explicitly.
    import ctypes
    import msvcrt
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetStdHandle.argtypes = [wintypes.DWORD]
    kernel.GetStdHandle.restype = wintypes.HANDLE
    handle = kernel.GetStdHandle(number & 0xffffffff)
    if not handle or handle == ctypes.c_void_p(-1).value:
        raise OSError("Input worker has no redirected pipe")
    fd = msvcrt.open_osfhandle(handle, os.O_RDONLY if mode == "r" else os.O_WRONLY)
    return os.fdopen(fd, mode, encoding="utf-8", buffering=1)


def serve(desktop: str = "") -> int:
    if desktop:
        attach_thread_desktop(desktop)
    stdin = _stdio("stdin", -10, "r")
    stdout = _stdio("stdout", -11, "w")
    ledger = life.Ledger()
    code = 0
    def answer(obj):
        stdout.write(json.dumps(obj, ensure_ascii=True) + "\n")
        stdout.flush()
    try:
        for line in stdin:
            try:
                req = json.loads(line)
                op = req["op"]
                route = req.get("route")
                kind = req.get("kind")
                if op == "down":
                    hwnd = int(req["hwnd"])
                    name = req["name"]
                    if route == "window_message":
                        if kind == "key":
                            item = win32.window_key_down(ledger, hwnd, name, recipient=req["recipient"])
                        elif kind == "button":
                            item = win32.window_button_down(ledger, hwnd, req["x"], req["y"], name)
                        else:
                            raise ValueError("Unknown input kind")
                    elif route == "system_input":
                        if kind == "key":
                            win32.system_key_down(ledger, name, hwnd=hwnd)
                            item = ledger.get(route, kind, win32.VK_NAMES[name])
                        elif kind == "button":
                            win32.system_button_down(ledger, name, req["x"], req["y"], hwnd=hwnd)
                            item = ledger.get(route, kind, win32._SYSTEM_BUTTONS[name][0])
                        else:
                            raise ValueError("Unknown input kind")
                    else:
                        raise ValueError("Unknown route")
                    result = {"route": item.route, "kind": item.kind, "code": item.code,
                              "window_id": item.window, "recipient": item.recipient}
                elif op == "up":
                    item = ledger.release(route, kind, int(req["code"]))
                    result = {"delivery": item.release_delivery}
                elif op == "close":
                    result = {"cleanup": ledger.release_all()}
                    answer({"ok": not ledger.snapshot(), **result})
                    break
                else:
                    raise ValueError("Unknown input operation")
                answer({"ok": True, **result})
            except Exception as exc:
                answer({"ok": False, "error": str(exc), "held": ledger.snapshot()})
    except (BrokenPipeError, OSError):
        # Parent vanished while a reply was in flight; cleanup still occurs.
        pass
    finally:
        cleanup = ledger.release_all()
        if ledger.snapshot():
            code = 2
            # stdout may already be gone; try to communicate a failed cleanup
            # to a still-connected parent, then exit with nonzero status.
            try:
                answer({"ok": False, "cleanup": cleanup, "held": ledger.snapshot()})
            except (BrokenPipeError, OSError):
                pass
    return code


def desktop_name():
    """Spawn on the calling thread's actual desktop, never switch desktops."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes as w
    u = ctypes.WinDLL("user32", use_last_error=True)
    k = ctypes.WinDLL("kernel32")
    u.GetThreadDesktop.argtypes = [w.DWORD]
    u.GetThreadDesktop.restype = w.HANDLE
    u.GetProcessWindowStation.restype = w.HANDLE
    u.GetUserObjectInformationW.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD)]
    u.GetUserObjectInformationW.restype = w.BOOL
    def name(handle):
        needed = w.DWORD()
        u.GetUserObjectInformationW(handle, 2, None, 0, ctypes.byref(needed))
        if not needed.value:
            raise ctypes.WinError(ctypes.get_last_error())
        buf = ctypes.create_unicode_buffer(needed.value // ctypes.sizeof(ctypes.c_wchar) + 1)
        if not u.GetUserObjectInformationW(handle, 2, buf, ctypes.sizeof(buf), ctypes.byref(needed)):
            raise ctypes.WinError(ctypes.get_last_error())
        return buf.value
    return name(u.GetThreadDesktop(k.GetCurrentThreadId()))


def attach_thread_desktop(desktop: str):
    """Attach this fresh worker thread to the parent's desktop, never activate it."""
    if os.name != "nt" or desktop_name() == desktop:
        return
    import ctypes
    from ctypes import wintypes as w
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.OpenDesktopW.argtypes = [w.LPCWSTR, w.DWORD, w.BOOL, w.DWORD]
    u.OpenDesktopW.restype = w.HANDLE
    u.SetThreadDesktop.argtypes = [w.HANDLE]
    u.SetThreadDesktop.restype = w.BOOL
    handle = u.OpenDesktopW(desktop, 0, False, 0x0041)  # readobjects, enumerate
    if not handle or not u.SetThreadDesktop(handle):
        raise ctypes.WinError(ctypes.get_last_error())
    # The desktop remains attached throughout this child process. Windows
    # closes the process-owned handle on exit.


class InputWorker:
    def __init__(self):
        args = ([sys.executable, "--sunday-input-worker"] if getattr(sys, "frozen", False)
                else [sys.executable, "-m", __name__])
        desktop = desktop_name()
        if desktop:
            args.append(desktop)
        self.process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                                        close_fds=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self._answers: queue.Queue = queue.Queue()
        self._closed = False
        def read():
            assert self.process.stdout is not None
            try:
                for row in self.process.stdout:
                    self._answers.put(json.loads(row))
            except Exception as exc:
                self._answers.put({"ok": False, "error": f"Input worker pipe: {exc}"})
            finally:
                self._answers.put({"ok": False, "error": "Input worker pipe EOF"})
        threading.Thread(target=read, daemon=True).start()

    def request(self, **req: Any) -> dict:
        if self._closed or self.process.poll() is not None:
            raise life.InputLifecycleError("Input worker exited; held input release outcome unknown.")
        try:
            assert self.process.stdin is not None
            self.process.stdin.write(json.dumps(req) + "\n")
            self.process.stdin.flush()
            response = self._answers.get(timeout=5)
        except (OSError, queue.Empty) as exc:
            # Don't hard kill the endpoint: closing its pipe gives its ledger
            # a chance to release every successfully delivered down.
            self.close_pipe()
            raise life.InputLifecycleError("Input worker reply unavailable; EOF cleanup requested, delivery unknown.") from exc
        if not response.get("ok"):
            raise life.InputLifecycleError(str(response.get("error") or response))
        return response

    def down(self, ledger: life.Ledger, *, route, kind, name, hwnd, recipient=0, x=0, y=0):
        code = win32.VK_NAMES[name] if kind == "key" else win32._SYSTEM_BUTTONS[name][0]
        if ledger.get(route, kind, code):
            raise life.InputLifecycleError("Input is already owned by this session.")
        reply = self.request(op="down", route=route, kind=kind, name=name, hwnd=hwnd,
                             recipient=recipient, x=x, y=y)
        item = life.Held(route, kind, code, reply["window_id"], reply["recipient"],
                        lambda: self.request(op="up", route=route, kind=kind, code=code)["delivery"])
        ledger.acquire(item, lambda: None)
        return item

    def close_pipe(self):
        if not self._closed:
            self._closed = True
            try:
                if self.process.stdin:
                    self.process.stdin.close()
            except OSError:
                pass

    def close(self):
        self.close_pipe()
        try:
            return self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            return None  # EOF cleanup remains requested; never kill held worker.


if __name__ == "__main__":
    raise SystemExit(serve(sys.argv[1] if len(sys.argv) > 1 else ""))
