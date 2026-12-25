"""Contract checks for the two production Windows input routes (no live desktop I/O)."""
from types import SimpleNamespace

import pytest

from lamtools_core.computer_use import capture, session, tools, win32
from lamtools_core.tool import ToolCall


@pytest.fixture
def owner(monkeypatch):
    session.clear()
    monkeypatch.setattr(win32, "foreground_window", lambda: 99)
    monkeypatch.setattr(tools, "shared_helper", lambda: SimpleNamespace(invoke_at_point=lambda *args: {"state":"unsupported"}))
    monkeypatch.setattr(win32, "window_keyboard_focus", lambda _hwnd: 0)
    monkeypatch.setattr(win32, "virtual_screen", lambda: (0, 0, 1600, 900))
    task = session.start("input routing")
    yield task
    session.clear()


def invoke(tmp_path, action, **args):
    return tools.handle(ToolCall("route-test", "computer_use", {"action": action, **args}), work_root=tmp_path)


@pytest.mark.asyncio
async def test_moved_window_scales_to_its_current_origin_and_never_calls_real_input(owner, monkeypatch, tmp_path):
    owner.note_frame(capture.Frame(b"", 200, 100, 400, 200, 600, 30, window_id=15))
    monkeypatch.setattr(win32, "window_info", lambda h: SimpleNamespace(x=-500, y=240))
    sent = []
    def click(window, x, y, **kwargs):
        sent.append((window, x, y))
        return 27
    monkeypatch.setattr(win32, "background_click", click)
    monkeypatch.setattr(win32, "mouse_click", lambda *a, **k: pytest.fail("silent foreground fallback"))
    r = await invoke(tmp_path, "click", x=50, y=20)
    assert r.status == "ok" and sent == [(15, -400, 280)]
    assert r.metadata["input_receipt"]["delivery"] == "queued"
    assert r.metadata["input_receipt"]["recipient"] == 27
    assert owner.last_window_click == (15, 27)
    def failed(*a, **k):
        raise win32.Win32Error("PostMessageW failed: 5")
    monkeypatch.setattr(win32, "background_click", failed)
    denied = await invoke(tmp_path, "click", x=50, y=20)
    assert denied.status == "failed" and "failed: 5" in denied.error


@pytest.mark.asyncio
async def test_screen_frame_forgets_old_window_and_routes_to_hit_child(owner, monkeypatch, tmp_path):
    owner.note_target(3)
    owner.note_frame(capture.Frame(b"", 400, 200, 400, 200, 0, 0))
    monkeypatch.setattr(win32, "window_from_point", lambda x, y: 24)
    monkeypatch.setattr(win32, "root_window", lambda h: 20 if h == 24 else h)
    monkeypatch.setattr(win32, "background_click", lambda h, *a, **k: 24)
    r = await invoke(tmp_path, "click", x=52, y=25)
    assert r.metadata["input_receipt"]["window_id"] == 20
    sent = []
    def typed(hwnd, text, **kw):
        sent.append((hwnd, kw["recipient"], text))
        return kw["recipient"]
    monkeypatch.setattr(win32, "background_type", typed)
    r = await invoke(tmp_path, "type", text="中")
    assert r.status == "ok" and sent == [(20, 24, "中")]


@pytest.mark.asyncio
async def test_denied_foreground_never_writes_other_window_or_clipboard(owner, monkeypatch, tmp_path):
    owner.note_target(18)
    monkeypatch.setattr(win32, "foreground_window", lambda: 67)
    monkeypatch.setattr(win32, "window_info", lambda h: SimpleNamespace(hwnd=h))
    monkeypatch.setattr(win32, "activate_window", lambda h: False)
    monkeypatch.setattr(win32, "set_clipboard_text", lambda *_: pytest.fail("clipboard changed"))
    monkeypatch.setattr(win32, "type_text", lambda *_: pytest.fail("other window got text"))
    for action, kw in [("focus", {}), ("type", {"text": "x", "background": False}),
                       ("type", {"text": "x", "mode": "paste", "background": True})]:
        result = await invoke(tmp_path, action, window_id=18, **kw)
        assert result.status == "failed"


@pytest.mark.asyncio
async def test_ref_geometry_never_invokes_and_value_readback_is_explicit(owner, monkeypatch, tmp_path):
    owner.note_target(15)
    seen = []
    class Helper:
        def element(self, hwnd, ref):
            seen.append(("bounds", hwnd, ref))
            return {"bounds": [10, 15, 30, 20]}
        def scroll_target(self, hwnd, x, y, delta, axis, ref):
            return {"state":"unsupported"}
        def write_value(self, hwnd, ref, text):
            seen.append(("write", hwnd, ref))
            return True
    monkeypatch.setattr(tools, "shared_helper", lambda: Helper())
    monkeypatch.setattr(win32, "window_from_point", lambda *p: 15)
    monkeypatch.setattr(win32, "root_window", lambda h: h)
    monkeypatch.setattr(win32, "background_scroll", lambda hwnd, x, y, delta, axis: 19)
    monkeypatch.setattr(win32, "background_drag", lambda hwnd, *args, **kw: 19)
    for action, kw in [("scroll", {"ref": "e1", "delta": 2, "axis": "horizontal"}),
                       ("drag", {"from_ref": "e1", "to_ref": "e2"}),
                       ("type", {"ref": "e2", "text": "", "mode": "set_value"})]:
        res = await invoke(tmp_path, action, **kw)
        assert res.status == "ok", res.error
    assert res.metadata["input_receipt"]["delivery"] == "verified"
    assert seen == [("bounds", 15, "e1"), ("bounds", 15, "e1"), ("bounds", 15, "e2"), ("write", 15, "e2")]


def test_window_frame_pixels_are_not_transparent_padding():
    image = capture.rgba_to_image(2, 1, bytes((4, 120, 255, 0, 7, 8, 9, 255)))
    opaque = image.convert("RGBA")
    assert (opaque.getpixel((0, 0)), opaque.getpixel((1, 0))) == ((255, 120, 4, 255), (9, 8, 7, 255))


def test_background_typing_follows_real_focus_change_but_not_old_foreground_child(owner, monkeypatch):
    owner.last_window_click = (15, 20)
    owner.focus_before_window_click = 19
    monkeypatch.setattr(win32, "window_keyboard_focus", lambda h: 19)
    assert tools._keyboard_target(owner, 15) == 20
    monkeypatch.setattr(win32, "window_keyboard_focus", lambda h: 21)
    assert tools._keyboard_target(owner, 15) == 21
    assert owner.last_window_click == (15, 0)


def test_posted_text_preserves_utf16_and_never_forges_focus(monkeypatch):
    sent = []
    monkeypatch.setattr(win32, "keyboard_recipient", lambda *args, **kwargs: 19)
    monkeypatch.setattr(win32, "_post", lambda *args: sent.append(args))
    assert win32.background_type(15, "你🙂\r\nX") == 19
    assert [(message, char) for _, message, char, _ in sent] == [
        (win32.WM_CHAR, char) for char in (0x4f60, 0xd83d, 0xde42, 0x0d, 0x58)
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("axis,delta,before,after,boundary", [
    ("vertical", -3, 0, 32, False), ("horizontal", 2, 25, 43, False), ("horizontal", -1, 0, 0, True)])
async def test_covered_scroll_changes_only_target_provider(owner, monkeypatch, tmp_path, axis, delta, before, after, boundary):
    owner.note_frame(capture.Frame(b"", 100, 100, 100, 100, 0, 0, window_id=15))
    owner.note_target(15)
    monkeypatch.setattr(win32, "window_info", lambda h: SimpleNamespace(x=10, y=20))
    monkeypatch.setattr(win32, "window_from_point", lambda x, y: 87)
    monkeypatch.setattr(win32, "root_window", lambda h: h)
    def perform(h, x, y, d, a, ref):
        assert (h, x, y, d, a, ref) == (15, 22, 54, delta, axis, "")
        return dict(state="handled", before=before, after=after, boundary=boundary)
    monkeypatch.setattr(tools, "shared_helper", lambda: SimpleNamespace(scroll_target=perform))
    monkeypatch.setattr(win32, "background_scroll", lambda *_a, **_kw: pytest.fail("replayed wheel"))
    res = await invoke(tmp_path, "scroll", x=12, y=34, axis=axis, delta=delta)
    assert res.status == "ok" and res.metadata["input_receipt"]["route"] == "accessibility"
    assert res.metadata["input_receipt"]["delivery"] == "verified"


@pytest.mark.asyncio
async def test_covered_scroll_missing_interface_never_redirects_to_other_app(owner, monkeypatch, tmp_path):
    owner.note_frame(capture.Frame(b"", 100, 100, 100, 100, 0, 0))
    monkeypatch.setattr(win32, "window_from_point", lambda x, y: 87)
    monkeypatch.setattr(win32, "root_window", lambda h: h)
    monkeypatch.setattr(tools, "shared_helper", lambda: SimpleNamespace(scroll_target=lambda *a: {"state":"unsupported"}))
    monkeypatch.setattr(win32, "background_control_scroll", lambda *a, **kw: None)
    monkeypatch.setattr(win32, "background_scroll", lambda *_a, **_kw: pytest.fail("redirectable posted wheel"))
    res=await invoke(tmp_path, "scroll", x=15, y=30, axis="horizontal", delta=2, window_id=15)
    assert res.status=="failed" and "未把滚轮发向前台" in res.error

@pytest.mark.asyncio
@pytest.mark.parametrize("unknown", [False, True])
async def test_inactive_coordinate_click_prefers_scoped_primary_control_without_double_delivery(owner, monkeypatch, tmp_path, unknown):
    owner.note_frame(capture.Frame(b"", 100, 100, 100, 100, 0, 0, window_id=15))
    monkeypatch.setattr(win32, "window_info", lambda hwnd: SimpleNamespace(x=30, y=50))
    def attempt(h, x, y):
        assert (h, x, y) == (15, 35, 58)
        if unknown:
            raise tools.UiaError("provider outcome unknown")
        return {"state": "invoked"}
    monkeypatch.setattr(tools, "shared_helper", lambda: SimpleNamespace(invoke_at_point=attempt))
    monkeypatch.setattr(win32, "background_click", lambda *a, **kw: pytest.fail("unwanted coordinate replay"))
    r=await invoke(tmp_path, "click", x=5, y=8)
    if unknown:
        assert r.status == "failed" and "provider outcome unknown" in r.error
    else:
        assert r.metadata["input_receipt"]["route"] == "accessibility"
        assert r.metadata["input_receipt"]["delivery"] == "dispatched"
        assert owner.last_action_point == (35, 58)


def test_optional_primary_control_route_does_not_disable_click_when_provider_cannot_start(monkeypatch):
    from lamtools_core.computer_use.uia import UiaHelper, UiaError
    helper = UiaHelper()
    def unavailable():
        raise UiaError("Could not start the accessibility provider")
    monkeypatch.setattr(helper, "_ensure", unavailable)
    assert helper.invoke_at_point(15, 2, 4)["state"] == "unsupported"
