"""Regression coverage for the live native desktop adapter, not the removed STEP planner."""
from dataclasses import replace
import time
import pytest

from lamtools_core.local_models.realtime_desktop import View


def test_overlay_keeps_exact_frame_size_and_blends_instead_of_replacing_pixels():
    from PIL import Image
    from lamtools_core.local_models.realtime_capture import coordinate_grid

    frame = Image.new("RGB", (800, 450), (0, 0, 0))
    out = coordinate_grid(frame)
    assert out.size == frame.size
    assert frame.getpixel((200, 234)) == (0, 0, 0)
    assert 0 < out.getpixel((200, 234))[2] < 255
    assert out.getpixel((205, 234)) == (0, 0, 0)

@pytest.mark.asyncio
async def test_focus_needs_real_foreground_not_a_success_return(monkeypatch):
    from lamtools_core.local_models import realtime_desktop as desktop
    from lamtools_core.computer_use.win32 import WindowInfo

    candidate = desktop.WindowChoice("w1", 45, 71, "Calculator", "Test")
    this = desktop.NativeDesktop((0, 0, 1440, 800))
    live_window = WindowInfo(45, "Calculator", "Test", 71, 25, 30, 200, 300, 0, False, False)
    other_window = replace(live_window, hwnd=47, pid=81, title="Other app")
    third = replace(live_window, hwnd=34, title="Elevated", elevated=True)
    same_display = [live_window, other_window, third]
    foreground = 47
    effective = False
    called = []
    monkeypatch.setattr(desktop.win32, "list_windows", lambda: same_display)
    monkeypatch.setattr(desktop.win32, "foreground_window", lambda: foreground)
    owner = type("TestOwner", (), {"user_took_over": lambda self: False})()
    monkeypatch.setattr(this, "_require_owner", lambda: owner)
    async def painted(hwnd, **kw):
        return True
    monkeypatch.setattr(this, "_has_painted_content", painted)

    async def input(call, **_):
        nonlocal foreground
        called.append(call.arguments)
        if effective:
            foreground = 45
        return type("Receipt", (), {"status": "ok"})()

    monkeypatch.setattr(desktop.tools, "handle", input)
    assert [r.title for r in desktop.visible_windows(this.bounds)] == ["Calculator", "Other app"]
    assert await this.focus_existing(candidate, lambda: True) is None
    effective = True
    assert await this.focus_existing(candidate, lambda: True) == ("verified", "已打开「Calculator」。")
    assert called == [{"action": "focus", "window_id": 45}]*2
    # The same native window can update its title (for example, a new tab).
    same_display[0] = replace(live_window, title="New document")
    assert await this.focus_existing(candidate, lambda: True) == ("verified", "已经打开「New document」。")

    # A new process reusing the handle is not the app seen by the model.
    same_display[:] = [replace(live_window, pid=88), other_window]
    assert await this.focus_existing(candidate, lambda: True) is None
    assert len(called) == 2
    assert await this.focus_existing(candidate, lambda: False) == ("cancelled", "")

@pytest.mark.asyncio
async def test_minimized_window_on_shared_monitor_must_really_restore(monkeypatch):
    from lamtools_core.local_models import realtime_desktop as desktop
    from lamtools_core.computer_use.win32 import WindowInfo

    box = (0, 0, 1920, 1080)
    target = WindowInfo(45, "Actual main window", "App", 71, -32000, -32000, 199, 34, 0, True, False)
    unrelated = replace(target, hwnd=48, pid=83, title="Minimized off the shared screen")
    rows = [target, unrelated]
    monkeypatch.setattr(desktop.win32, "list_windows", lambda: rows)
    monkeypatch.setattr(
        desktop.win32, "window_monitor_bounds",
        lambda handle: box if handle == target.hwnd else (1920, 0, 1920, 1080),
    )
    monkeypatch.setattr(desktop.win32, "foreground_window", lambda: target.hwnd)
    owner = type("TestOwner", (), {"user_took_over": lambda self: False})()
    native = desktop.NativeDesktop(box)
    monkeypatch.setattr(native, "_require_owner", lambda: owner)
    async def painted(hwnd, **kw):
        return True
    monkeypatch.setattr(native, "_has_painted_content", painted)
    monkeypatch.setattr(desk := desktop.time, "monotonic", desktop.time.monotonic)
    windows = desktop.visible_windows(box)
    assert [(w.hwnd, w.minimized) for w in windows] == [(target.hwnd, True)]
    restore = False
    calls = []

    async def input(call, **_):
        calls.append(call.arguments)
        if restore:
            rows[0] = replace(target, x=20, y=10, width=700, height=600, minimized=False)
        return type("Receipt", (), {"status": "ok"})()

    monkeypatch.setattr(desktop.tools, "handle", input)
    assert (await native.focus_existing(windows[0], lambda: True))[0] == "pending"
    restore = True
    assert (await native.focus_existing(windows[0], lambda: True))[0] == "verified"
    assert calls == [{"action": "focus", "window_id": 45}] * 2

@pytest.mark.asyncio
async def test_replace_text_uses_native_click_and_key_without_probing_edit_semantics(monkeypatch):
    from lamtools_core.local_models import realtime_desktop as d
    from types import SimpleNamespace

    view = View("pixels", 800, 450, 10, "Desktop", b"a", 50)
    native = d.NativeDesktop((0, 0, 800, 450))
    sample = d.screen.Sample(1, time.monotonic(), 0, d.screen.Display("TEST", native.bounds),1.0,
                             800,450,"pixels", b"a", None, "", False)
    view = replace(view, sample=sample)
    owner = SimpleNamespace(note_frame=lambda _: None, note_target=lambda _: None, user_took_over=lambda: False)
    monkeypatch.setattr(native, "_require_owner", lambda: owner)
    monkeypatch.setattr(native, "_display_matches", lambda:True)
    monkeypatch.setattr(d.win32, "foreground_window", lambda:10)
    monkeypatch.setattr(d, "_has_foreground_on", lambda *_:SimpleNamespace(class_name="Editor"))
    monkeypatch.setattr(d, "shared_helper", lambda:pytest.fail("ordinary replacement queried accessibility"))
    calls = []

    async def tool(call, *, work_root, cancel_before_input):
        assert not cancel_before_input()
        calls.append(call.arguments)
        return SimpleNamespace(status="ok", metadata={})

    monkeypatch.setattr(d.tools, "handle", tool)
    command = {"action":"replace_text","x":40,"y":40,"text":"higher mathematics"}
    action = d.validate_step(command, view)
    assert action and action["action"] == "replace_text"
    result = await native.act(view, action)
    assert [c["action"] for c in calls] == ["click", "key", "type"]
    assert all(c["background"] is False for c in calls)
    assert calls[1]["keys"] == ["ctrl", "a"]
    assert calls[-1]["text"] == "higher mathematics"
    assert "verify" in result

@pytest.mark.asyncio
async def test_a_stopped_session_does_not_send_its_queued_native_click(monkeypatch):
    from lamtools_core.local_models import realtime_desktop as d
    from types import SimpleNamespace
    native = d.NativeDesktop((0, 0, 800, 450))
    monkeypatch.setattr(native, "_require_owner", lambda:
                        SimpleNamespace(note_frame=lambda _:None, note_target=lambda _:None))
    async def tool(call, *, work_root, cancel_before_input):
        assert cancel_before_input(), "user stopped but the click was still sent"
        return SimpleNamespace(status="failed", metadata={"stopped_by_user":True})
    monkeypatch.setattr(d.tools, "handle", tool)
    with pytest.raises(d.DesktopStopped) as failure:
        await native.act(None, {"action":"click","x":40,"y":40,"_dispatch_live":lambda:False})
    assert failure.value.reason == "stopped_by_user"

def test_structured_action_uses_frame_bounds_and_exact_refs():
    from lamtools_core.local_models.realtime_desktop import validate_step
    view=View("pixels",800,450,10,"Desktop",b"a",50,controls=(("e44","Voice"),))
    assert validate_step({"action":"click","x":800,"y":2},view) is None
    assert validate_step({"action":"click","x":801,"y":2},view) is None
    assert validate_step({"action":"click","ref":"e99"},view) is None
    assert validate_step({"action":"click","ref":"e44"},view)["ref"]=="e44"
    assert validate_step({"action":"click","x":29,"y":20,"button":"right"},view)["button"]=="right"
    assert validate_step({"action":"drag","from_x":20,"from_y":30,"to_x":801,"to_y":30},view) is None
    assert validate_step({"action":"drag","from_x":20,"from_y":30,"to_x":41,"to_y":31},view)["action"]=="drag"
