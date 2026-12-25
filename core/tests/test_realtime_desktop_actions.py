"""Regression coverage for the live native desktop adapter, not the removed STEP planner."""
from dataclasses import replace
import time
import pytest

from lamtools_core.local_models.realtime_desktop import View


@pytest.mark.asyncio
async def test_explicit_background_window_routes_same_dispatcher_without_foreground_input(monkeypatch):
    from types import SimpleNamespace
    from lamtools_core.local_models import realtime_desktop as d
    from lamtools_core.tool import ToolResult

    box = (-1600, 180, 1600, 900)
    native = d.NativeDesktop(box)
    info = d.win32.WindowInfo(45, "Second window", "RegularEditor", 71,
                              -1300, 350, 700, 500, 0, False, False)
    choice = d.WindowChoice("w2", 45, 71, info.title, info.class_name)
    monkeypatch.setattr(d.win32, "window_info", lambda hwnd: info)
    monkeypatch.setattr(d.win32, "foreground_window",
                        lambda: pytest.fail("background route queried foreground"))
    monkeypatch.setattr(native, "_display_matches", lambda: True)
    owner = SimpleNamespace(note_frame=lambda _: None, windows=SimpleNamespace(bind=lambda _: "native-ref"),
                            remember_frame=lambda *_: None)
    monkeypatch.setattr(native, "_require_owner", lambda: owner)
    calls = []

    async def deliver(call, *, work_root, cancel_before_input, expected_session):
        assert not cancel_before_input()
        calls.append(call.arguments)
        if call.arguments.get("axis") == "horizontal":
            return ToolResult(call.id, call.name, content="target scrolled 0% to 20%",
                              metadata={"input_receipt":{"delivery":"verified"}})
        return ToolResult(call.id, call.name, content="sent")

    monkeypatch.setattr(d.tools, "handle", deliver)
    # Native-resolution shared image: (450,320) maps to (-1150,500)
    # inside the selected window on the negative-origin display.
    assert d.screen.frame_size(*box[2:]) == box[2:]
    assert d.screen.input_frame(box).to_screen(450, 320) == (-1150, 500)
    for command in (
        {"action":"click", "x":450, "y":320},
        {"action":"type", "text":"你好"},
        {"action":"key", "keys":["ctrl","a"]},
        {"action":"scroll", "x":450, "y":320, "delta":-2},
        {"action":"scroll", "x":450, "y":320, "delta":2, "axis":"horizontal"},
        {"action":"drag", "from_x":450, "from_y":320, "to_x":570, "to_y":340},
    ):
        # NativeDesktop already owns the observed frame mapping; no hidden
        # window screenshot or UIA query is needed to route the messages.
        step = d.validate_step(command, None, dimensions=d.screen.frame_size(*box[2:]))
        assert step is not None
        result = await native.act(None, {**step, "_window_choice":choice, "_dispatch_live":lambda:True})
        if command.get("axis") == "horizontal":
            assert result == "target scrolled 0% to 20%"
        else:
            assert "后台投递成功；应用反馈尚未确认" in result
    assert all(c["background"] is True and c["window_id"] == 45 and c["window_ref"] == "native-ref" for c in calls)
    assert calls[4]["axis"] == "horizontal"

    # A legacy downscaled coordinate would hit another window; reject it.
    stale = d.validate_step({"action":"click", "x":250, "y":180}, None,
                            dimensions=d.screen.frame_size(*box[2:]))
    assert stale is not None
    with pytest.raises(d.DesktopStopped, match="坐标不在所选窗口"):
        await native.act(None, {**stale, "_window_choice":choice, "_dispatch_live":lambda:True})
    assert len(calls) == 6


@pytest.mark.asyncio
async def test_background_window_uses_existing_scope_and_no_fallback(monkeypatch):
    from types import SimpleNamespace
    from lamtools_core.local_models import realtime_desktop as d
    from lamtools_core.tool import ToolResult
    box = (0, 0, 800, 450)
    native = d.NativeDesktop(box)
    owner = SimpleNamespace(note_frame=lambda _: None, windows=SimpleNamespace(bind=lambda _: "native-ref"),
                            remember_frame=lambda *_: None)
    monkeypatch.setattr(native, "_require_owner", lambda: owner)
    monkeypatch.setattr(native, "_display_matches", lambda: True)
    info = d.win32.WindowInfo(45, "Second window", "RegularEditor", 71, 200, 100, 300, 200, 0, False, False)
    choice = d.WindowChoice("w1", 45, 71, info.title, info.class_name)
    monkeypatch.setattr(d.win32, "window_info", lambda hwnd: info)
    delivered = []

    async def deliver(call, *, work_root, cancel_before_input, expected_session):
        if cancel_before_input():
            return ToolResult(call.id, call.name, "blocked")
        delivered.append(call.arguments)
        return ToolResult(call.id, call.name, "failed", error="PostMessage denied")

    monkeypatch.setattr(d.tools, "handle", deliver)
    command = dict(action="click", x=250, y=200, _window_choice=choice, _dispatch_live=lambda:True)
    with pytest.raises(d.DesktopStopped, match="PostMessage denied"):
        await native.act(None, command)
    assert len(delivered) == 1 and delivered[0]["background"] is True
    with pytest.raises(d.DesktopStopped, match="坐标不在"):
        await native.act(None, {**command, "x":100})
    with pytest.raises(d.DesktopStopped):
        await native.act(None, {**command, "_dispatch_live":lambda:False})
    # Same HWND reused by another app is not the selected recipient.
    info = replace(info, pid=99)
    with pytest.raises(d.DesktopStopped, match="目标窗口"):
        await native.act(None, command)
    assert len(delivered) == 1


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

    async def tool(call, *, work_root, cancel_before_input, expected_session):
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
    assert result == "replace_text delivered successfully"

@pytest.mark.asyncio
async def test_a_stopped_session_does_not_send_its_queued_native_click(monkeypatch):
    from lamtools_core.local_models import realtime_desktop as d
    from types import SimpleNamespace
    native = d.NativeDesktop((0, 0, 800, 450))
    monkeypatch.setattr(native, "_require_owner", lambda:
                        SimpleNamespace(note_frame=lambda _:None, note_target=lambda _:None))
    async def tool(call, *, work_root, cancel_before_input, expected_session):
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


@pytest.mark.asyncio
async def test_realtime_background_windows_keep_distinct_clicked_children(monkeypatch):
    from types import SimpleNamespace
    from lamtools_core.local_models import realtime_desktop as d
    from lamtools_core.computer_use import session as sessions

    monitor = (0, 0, 800, 450)
    native = d.NativeDesktop(monitor)
    owner = sessions.Session(task_id="realtime-two-windows", goal="test")
    references = {"native-a": 41, "native-b": 42}
    owner.windows = SimpleNamespace(
        bind=lambda hwnd: next(r for r, w in references.items() if w == hwnd),
        resolve=references.__getitem__,
    )
    owner.present_target = lambda _hwnd: None
    monkeypatch.setattr(sessions, "_current", owner)
    native.owner = owner
    monkeypatch.setattr(native, "_display_matches", lambda: True)
    one = d.win32.WindowInfo(41, "A", "RegularEditor", 71, 0, 0, 400, 450, 0, False, False)
    two = d.win32.WindowInfo(42, "B", "RegularEditor", 72, 400, 0, 400, 450, 0, False, False)
    info = {41:one,42:two}
    monkeypatch.setattr(d.win32, "window_info", info.__getitem__)
    monkeypatch.setattr(d.win32, "foreground_window", lambda: 999)
    monkeypatch.setattr(d.win32, "window_keyboard_focus", lambda hwnd: hwnd)
    monkeypatch.setattr(d.tools, "shared_helper", lambda: SimpleNamespace(invoke_at_point=lambda *_: {"state":"unsupported"}))
    clicks, typed = [], []
    def click(hwnd, x, y, **kwargs):
        clicks.append((hwnd,x,y))
        return hwnd*10+1
    def type_text(hwnd, text, recipient=0, **kwargs):
        typed.append((hwnd,recipient,text))
        return recipient
    monkeypatch.setattr(d.win32, "background_click", click)
    monkeypatch.setattr(d.win32, "background_type", type_text)
    first = d.WindowChoice("shared-a", 41, 71, "A", "RegularEditor")
    second = d.WindowChoice("shared-b", 42, 72, "B", "RegularEditor")
    for choice, command in [
        (first, {"action":"click","x":100,"y":100}),
        (second, {"action":"click","x":500,"y":100}),
        (first, {"action":"type","text":"A"}),
        (second, {"action":"type","text":"B"}),
    ]:
        await native.act(None, {**command,"_window_choice":choice,"_dispatch_live":lambda:True})
    assert clicks == [(41,100,100),(42,500,100)]
    assert typed == [(41,411,"A"),(42,421,"B")]
