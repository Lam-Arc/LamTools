"""Two synthetic target windows. Nothing here inspects or operates the live desktop."""
from types import SimpleNamespace

import pytest

from lamtools_core.computer_use import application_objects, capture, session, tools
from lamtools_core.computer_use.window_objects import Identity, WindowObjects, WindowReferenceError


def test_window_close_and_handle_reuse_never_rebind_an_old_ref(monkeypatch):
    identities = {10: Identity(10, 1, 2, 3), 20: Identity(20, 1, 2, 3)}
    notifications = []

    class Source:
        def __init__(self, invalidate):
            self.invalidate = invalidate

        def identify(self, hwnd):
            return identities.get(hwnd)

        def pump(self):
            while notifications:
                self.invalidate(notifications.pop(0))

        def watch(self, who): pass
        def close(self): pass

    monkeypatch.setattr(application_objects, "_identity", lambda *a: ("test-app",))
    lease = WindowObjects(source_factory=Source)
    other = WindowObjects(source_factory=Source)
    try:
        a, b = lease.bind(10), lease.bind(20)
        app = lease.app_for(a)
        assert a != b and lease.app_for(b) == app
        assert lease.windows_for_app(app) == (a, b)
        with pytest.raises(WindowReferenceError):
            other.windows_for_app(app)
        # Same numerical HWND, PID, TID and process birth time after replacement.
        notifications.append(10)
        with pytest.raises(WindowReferenceError):
            lease.resolve(a)
        replacement = lease.bind(10)
        assert replacement != a and lease.windows_for_app(app) == (b, replacement)
        assert lease.resolve(b) == 20
    finally:
        lease.close()
        other.close()
    with pytest.raises(WindowReferenceError):
        lease.resolve(b)


def test_window_coordinates_and_receiving_children_stay_with_the_original_ref(monkeypatch):
    lease = session.Session("task", "window fixture")
    first = capture.Frame(b"never cache pixels", 50, 40, 100, 80, 100, 200, 10)
    second = capture.Frame(b"never cache pixels", 10, 20, 10, 20, -500, 30, 20)
    lease.remember_frame("wa", first)
    lease.remember_frame("wb", second)
    lease.last_frame = capture.Frame(b"", 1024, 768, 1024, 768, 0, 0)
    geometry = {10: (400, 300), 20: (-500, 30)}
    monkeypatch.setattr(tools.win32, "window_info", lambda hwnd: SimpleNamespace(
        x=geometry[hwnd][0], y=geometry[hwnd][1]))
    for token, hwnd, point in (("wa", 10, (414, 308)), ("wb", 20, (-493, 34))):
        args = {"x": 7, "y": 4, "window_ref": token}
        assert tools._window_frame(args, lease)
        assert tools._resolve_point(args, lease, hwnd=hwnd) == point
        assert lease.frame_for(token).png == b""
    assert not tools._window_frame({}, lease)
    for token, hwnd, child in (("wa", 10, 101), ("wb", 20, 201)):
        lease.restore_window_input_target(token, hwnd)
        assert lease.last_window_click is None
        lease.last_window_click = hwnd, child
        lease.focus_before_window_click = child + 1
        lease.remember_window_input_target(token)
    lease.restore_window_input_target("wa", 10)
    assert (lease.last_window_click, lease.focus_before_window_click) == ((10, 101), 102)


def test_held_child_generation_retires_only_confirmed_destroy():
    root = Identity(100, 7, 8, 9)
    child = Identity(101, 7, 8, 9)
    identities = {100: root, 101: child}
    events = []
    fail = set()
    class Source:
        def __init__(self, invalidate): self.invalidate = invalidate
        def identify_exact(self, hwnd):
            if hwnd in fail: raise WindowReferenceError("identity unavailable")
            return identities.get(hwnd)
        def watch(self, who): pass
        def pump(self):
            while events: self.invalidate(events.pop(0))
        def close(self): pass
    lease = WindowObjects(source_factory=Source)
    try:
        r = lease.bind_held(100)
        a = lease.bind_held(101)
        assert lease.held_alive(a)
        fail.add(101)
        with pytest.raises(WindowReferenceError, match="unavailable"):
            lease.held_alive(a)
        fail.clear()
        # Same numerical HWND, same process/thread/birth, synthetic DESTROY.
        events.append(101)
        assert lease.held_alive(r)
        assert not lease.held_alive(a)
        b = lease.bind_held(101)
        assert lease.held_alive(b) and not lease.held_alive(a)
    finally:
        lease.close()
