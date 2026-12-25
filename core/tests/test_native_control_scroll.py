"""Native-control scrollbar routing contract; never touches the real desktop."""
from types import SimpleNamespace

import pytest

from lamtools_core.computer_use import win32


def fixture(monkeypatch, *, position=5, style=0x00300000, changes=True, child_style=0):
    positions = {1: 55, 2: position, 3: position}
    styles = {1: 0x00300000, 2: style, 3: child_style}
    calls = []
    parents = {3: 2, 2: 1}

    def send(target, message, direction, lparam, flags, timeout, result):
        calls.append((target, message, direction, lparam))
        if changes:
            positions[target] += 1 if direction else -1
        return 1

    monkeypatch.setattr(win32, "_require_windows", lambda: None)
    monkeypatch.setattr(win32, "pointer_recipient", lambda *_: 3)
    monkeypatch.setattr(win32, "_window_pid", lambda _: 99)
    monkeypatch.setattr(win32, "_class_name", lambda _: "fixture")
    monkeypatch.setattr(win32, "_native_scroll_info", lambda h, b: (positions[h], 0, 100))
    monkeypatch.setattr(win32, "user32", SimpleNamespace(
        IsWindow=lambda h: h in positions,
        IsChild=lambda p, c: p == 1 and c in (2,3),
        GetWindowLongW=lambda h, _: styles[h],
        GetAncestor=lambda h, _: parents.get(h,0),
        SendMessageTimeoutW=send,
    ))
    return calls, positions


@pytest.mark.parametrize(("axis","delta","message","direction","end"), [
    ("vertical",-2,0x0115,1,7), ("vertical",2,0x0115,0,3),
    ("horizontal",2,0x0114,1,7), ("horizontal",-2,0x0114,0,3),
])
def test_nearest_standard_owner_only(monkeypatch, axis, delta, message, direction, end):
    calls, positions = fixture(monkeypatch)
    receipt = win32.background_control_scroll(1,400,200,delta,axis=axis)
    assert calls == [(2,message,direction,0)]*2
    assert receipt == {"recipient":2,"before":5,"after":end,"observed":True,
                       "at_boundary":False,"status":"observed"}
    assert positions[1] == 55


def test_boundary_does_not_scroll_ancestor(monkeypatch):
    calls, _ = fixture(monkeypatch, position=100)
    result = win32.background_control_scroll(1,400,200,-2)
    assert calls == []
    assert result["recipient"] == 2 and result["at_boundary"] and not result["observed"]


def test_nearest_scrollable_child_wins(monkeypatch):
    calls, _ = fixture(monkeypatch, child_style=0x00200000)
    assert win32.background_control_scroll(1,400,200,-1)["recipient"] == 3
    assert calls == [(3,0x0115,1,0)]


def test_no_readback_before_dispatch_is_unavailable(monkeypatch):
    calls, _ = fixture(monkeypatch)
    monkeypatch.setattr(win32,"_native_scroll_info",lambda *_:None)
    assert win32.background_control_scroll(1,400,200,-2) is None
    assert calls == []


def test_unverified_effect_after_send_stops_without_retry(monkeypatch):
    calls, _ = fixture(monkeypatch, changes=False)
    with pytest.raises(win32.Win32Error, match="do not replay"):
        win32.background_control_scroll(1,400,200,-10)
    assert calls == [(2,0x0115,1,0)]


def test_native_scrollinfo_effective_bounds(monkeypatch):
    def get_info(hwnd, bar, pointer):
        info = pointer._obj
        info.nMin, info.nMax, info.nPage, info.nPos = 0, 100, 20, 81
        return 1
    monkeypatch.setattr(win32,"user32",SimpleNamespace(GetScrollInfo=get_info))
    assert win32._native_scroll_info(2,1)==(81,0,81)
