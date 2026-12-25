"""Input ownership for a single serialized session, never shared between agents."""
from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Callable
from contextlib import contextmanager
import threading

class InputLifecycleError(RuntimeError):
    pass

@dataclass
class Held:
    route: str
    kind: str
    code: int
    window: int
    recipient: int
    release: Callable[[], object]
    release_delivery: str = ""

class Ledger:
    def __init__(self):
        self._held: dict[tuple[str, str, int], Held] = {}
        self._lock = threading.RLock()
        self.last_cleanup: list[dict] = []

    def get(self, route, kind, code):
        with self._lock:
            return self._held.get((route, kind, code))

    def acquire(self, held: Held, send: Callable[[], None]):
        with self._lock:
            key = (held.route, held.kind, held.code)
            if key in self._held:
                raise InputLifecycleError("Input already held by this session; no duplicate down dispatched.")
            send()
            self._held[key] = held

    def release(self, route, kind, code):
        with self._lock:
            key = (route, kind, code)
            held = self._held.get(key)
            if held is None:
                raise InputLifecycleError("Input is not owned by this session; no up dispatched.")
            result = held.release()
            held.release_delivery = result if held.route == "window_message" and result == "target_gone" else (
                "queued" if held.route == "window_message" else "dispatched")
            del self._held[key]
            return held

    def snapshot(self):
        with self._lock:
            return [{"route": h.route, "kind": h.kind, "code": h.code,
                     "window_id": h.window, "recipient": h.recipient} for h in self._held.values()]

    def release_all(self):
        with self._lock:
            results = []
            for key in reversed(list(self._held)):
                h = self._held[key]
                record = {"route": h.route, "kind": h.kind, "code": h.code,
                          "window_id": h.window, "recipient": h.recipient}
                try:
                    released = self.release(*key)
                    record["delivery"] = released.release_delivery
                except Exception as exc:
                    record.update(delivery="failed", error=str(exc))
                results.append(record)
            self.last_cleanup = results
            return results

_local = threading.local()

@contextmanager
def action_scope(ledger: Ledger, cancelled: Callable[[], bool] | None = None):
    previous = getattr(_local, "scope", None)
    _local.scope = (ledger, cancelled)
    try:
        yield
    finally:
        _local.scope = previous

def current_ledger():
    scope = getattr(_local, "scope", None)
    return scope[0] if scope else None

def check_cancelled():
    scope = getattr(_local, "scope", None)
    if scope and scope[1] and scope[1]():
        raise InputLifecycleError("Input cancelled during action; releasing owned inputs.")

def cancellable_sleep(seconds):
    import time
    deadline = time.monotonic() + max(0, seconds)
    while True:
        check_cancelled()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(.025, remaining))

@contextmanager
def temporary():
    """Existing explicit holds are reused, never released by a temporary action."""
    ledger = current_ledger() or Ledger()
    before = {(h["route"], h["kind"], h["code"]) for h in ledger.snapshot()}
    error = None
    try:
        yield ledger
    except BaseException as exc:
        error = exc
        raise
    finally:
        failures = []
        for h in reversed(ledger.snapshot()):
            key = h["route"], h["kind"], h["code"]
            if key in before:
                continue
            try:
                ledger.release(*key)
            except Exception as exc:
                failures.append(f"{key}: {exc}")
        if failures:
            cleanup = "Input release failed: " + "; ".join(failures)
            if error is None:
                raise InputLifecycleError(cleanup)
            error.add_note(cleanup)
