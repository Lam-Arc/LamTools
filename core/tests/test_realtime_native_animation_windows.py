"""Opt-in physical Windows regression; never run in unattended test suites."""
import asyncio
import os
import time
from types import SimpleNamespace

import pytest

from lamtools_core.computer_use import win32
from lamtools_core.local_models import realtime_capture as screen, realtime_desktop as desktop
from lamtools_core.local_models.realtime_agent import _Message, _RealtimeTools
from lamtools_core.tool import ToolCall


@pytest.mark.asyncio
@pytest.mark.skipif(not win32.IS_WINDOWS or os.environ.get("SUNDAY_TEST_PHYSICAL_REALTIME") != "1",
                    reason="Requires an authorized interactive Windows desktop")
async def test_static_button_receives_native_click_while_neighboring_pixels_animate():
    import tkinter as tk

    root = tk.Tk()
    root.title("Sunday regression — local animation and static button")
    root.geometry("640x360+280+160")
    root.attributes("-topmost", True)
    panel = tk.Canvas(root, width=320, height=250, highlightthickness=0)
    panel.place(x=22, y=36)
    tile = panel.create_rectangle(10, 20, 70, 90, fill="#79bcff")
    effects = {"frames": 0, "clicks": 0, "keys": 0}

    def animate():
        effects["frames"] += 1
        step = (effects["frames"] * 7) % 255
        panel.configure(background=f"#{step:02x}5fb0")
        panel.coords(tile, step, 20, step + 60, 90)

    def press():
        effects["clicks"] += 1
        button.configure(text=f"Received: {effects['clicks']}")

    def record_keypress(event):
        if event.keysym.casefold() == "t" and event.state & 5 == 5:
            effects["keys"] += 1

    button = tk.Button(root, text="Press once", command=press)
    button.place(x=405, y=160, width=154, height=60)
    root.bind_all("<KeyPress>", record_keypress)
    root.update()
    hwnd = win32.root_window(root.winfo_id())
    assert win32.activate_window(hwnd)
    root.focus_force()
    root.update()
    bounds = win32.window_monitor_bounds(hwnd)
    physical = next(m for m in win32.monitors() if screen.rect(m) == bounds)
    display = screen.Display(physical.id, bounds)
    source = screen.NativeScreen(display, lambda: True, lambda _: None)
    convo = SimpleNamespace(error=None, monitor=bounds, frame=None, screen=source)
    service = SimpleNamespace(session=convo, desktop_factory=desktop.NativeDesktop)
    tools = _RealtimeTools(service, convo)
    tools.append_user_messages([_Message("local", "点击本地静止按钮，然后发出 Ctrl Shift T。", {})])
    animate()

    async def keep_painting():
        while True:
            animate()
            root.update()
            await asyncio.sleep(.036)

    painter = asyncio.create_task(keep_painting())
    try:
        assert await tools.automatic_shared_message([]) is not None
        seen = tools._round_view
        assert seen is not None and seen.hwnd == hwnd
        # Only the test observes later pixels. The input tool receives the first
        # real frame coordinates as usual, above the prior 8-second cutoff.
        await asyncio.sleep(max(0, seen.sample.started_at+screen.MAX_FRAME_AGE+1.15-time.monotonic()))
        latest = await source.fresh()
        assert latest is not None and latest.window.hwnd == hwnd
        assert latest.digest != seen.digest and effects["frames"] >= 90
        x = button.winfo_rootx() + button.winfo_width() // 2
        y = button.winfo_rooty() + button.winfo_height() // 2
        transform = seen.sample.input_frame()
        x = round((x-transform.origin_x) / transform.scale_x)
        y = round((y-transform.origin_y) / transform.scale_y)
        elapsed = time.monotonic() - seen.sample.started_at
        action = ToolCall("real-click", "realtime_desktop",
                          {"action": "click", "frame_id": "a noncurrent label", "x": x, "y": y})
        result = await tools.execute(action)
        await asyncio.sleep(.35)
        assert result.status == "ok", result.content
        assert effects["clicks"] == 1
        # No new frame is supplied as an input password, only the real focus.
        chord = await tools.execute(ToolCall("real-key", "realtime_desktop",
                                    {"action": "key", "keys": ["T", "Ctrl", "Shift"]}))
        await asyncio.sleep(.35)
        assert chord.status == "ok", chord.content
        assert effects["keys"] == 1
        print(f"Real Windows: after {elapsed:.2f}s and {effects['frames']} animation ticks, "
              "the static button observed one click and the focused app observed one Ctrl+Shift+T.")
    finally:
        painter.cancel()
        await asyncio.gather(painter, return_exceptions=True)
        tools.release()
        source.stop()
        root.destroy()
